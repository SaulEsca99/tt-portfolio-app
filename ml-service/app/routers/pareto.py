"""
Router de optimización multiobjetivo (frontera de Pareto retorno-riesgo).

  POST /optimize/pareto            calcula el frente (NSGA-II o barrido de λ con GA/PSO/DE),
                                   lo guarda y devuelve el punto elegido por el perfil de riesgo ρ.
  GET  /optimize/pareto/{run_id}   recupera el frente guardado y elige otro punto con ρ,
                                   SIN recalcular.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Annotated, Literal

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.schemas import CamelModel
from app.core.security import verify_api_key
from app.db.models import (
    Asset,
    OptimizationResult,
    OptimizationRun,
    Portfolio,
    PortfolioCandidate,
)
from app.db.session import get_db
from app.optimization import nsga2
from app.optimization.pareto import (
    ParetoFront,
    hypervolume,
    lambda_sweep,
    select_by_risk_profile,
)
from app.optimization.portfolio_math import historical_mean_return, ledoit_wolf_cov
from app.optimization.runner import ParamError, validate_params
from app.services.lstm_service import latest_predictor, lstm_expected_returns
from app.services.market_data import MIN_OBSERVATIONS, load_price_matrix, prepare_universe

logger = logging.getLogger(__name__)
router = APIRouter(dependencies=[Depends(verify_api_key)])

MIN_WEIGHT_REPORTED = 1e-6
MAX_FRONT_POINTS = 100
MAX_NSGA2_EVALUATIONS = 100_000       # población × generaciones
MAX_SWEEP_EVALUATIONS = 150_000       # puntos × población × iteraciones
SWEEP_DEFAULTS = {
    "ga": {"population_size": 40, "generations": 60},
    "pso": {"num_particles": 40, "max_iterations": 60},
    "de": {"population_size": 40, "max_generations": 60},
}
_SWEEP_SIZE_KEYS = {"ga": ("population_size", "generations"),
                    "pso": ("num_particles", "max_iterations"),
                    "de": ("population_size", "max_generations")}


class ParetoRequest(BaseModel):
    portfolio_id: str
    method: Literal["nsga2", "sweep_ga", "sweep_pso", "sweep_de"] = "nsga2"
    mu_source: Literal["historical", "lstm", "blend"] = "historical"
    risk_profile: float = Field(0.5, ge=0.0, le=1.0)   # ρ: 0 = mín. varianza, 1 = máx. retorno
    n_points: int = Field(25, ge=5, le=50)             # solo barridos de λ
    params: dict = Field(default_factory=dict)


class WeightResult(CamelModel):
    ticker: str
    weight: float


class ParetoPoint(CamelModel):
    expected_return: float
    expected_risk: float
    sharpe_ratio: float
    weights: list[WeightResult]


class ParetoResponse(CamelModel):
    optimization_run_id: str
    method: str
    mu_source: str
    risk_profile: float
    selected_index: int
    front: list[ParetoPoint]
    hypervolume: float
    n_observations: int = 0
    excluded: dict[str, str] = Field(default_factory=dict)


def _validate(body: ParetoRequest) -> dict:
    """Valida los hiperparámetros ANTES de tocar la BD (422 si son inválidos)."""
    p = body.params or {}
    if body.method == "nsga2":
        pop, gens = p.get("population_size", 100), p.get("generations", 150)
        for name, v, lo, hi in (("population_size", pop, 20, 300), ("generations", gens, 10, 500)):
            if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
                raise ParamError(f"'{name}' debe ser un entero entre {lo} y {hi}.")
        if pop * gens > MAX_NSGA2_EVALUATIONS:
            raise ParamError(f"'population_size' × 'generations' = {pop * gens:,} supera el máximo "
                             f"({MAX_NSGA2_EVALUATIONS:,}).")
        seed = p.get("seed", 42)
        if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < 2**32:
            raise ParamError("'seed' debe ser un entero entre 0 y 2^32-1.")
        return {"population_size": pop, "generations": gens, "seed": seed}

    algo = body.method.removeprefix("sweep_")
    merged = {**SWEEP_DEFAULTS[algo], **p}
    clean = validate_params(algo, merged)
    pk, ik = _SWEEP_SIZE_KEYS[algo]
    total = body.n_points * clean.get(pk, 100) * clean.get(ik, 200)
    if total > MAX_SWEEP_EVALUATIONS:
        raise ParamError(f"'n_points' × población × iteraciones = {total:,} supera el máximo "
                         f"({MAX_SWEEP_EVALUATIONS:,}).")
    return clean


def _front_to_points(front: ParetoFront, reported: list[int] | None = None) -> list[ParetoPoint]:
    sharpe = front.sharpe()
    idxs = reported if reported is not None else range(len(front))
    return [
        ParetoPoint(
            expected_return=float(front.expected_return[i]),
            expected_risk=float(front.expected_risk[i]),
            sharpe_ratio=float(sharpe[i]),
            weights=[WeightResult(ticker=t, weight=float(w))
                     for t, w in sorted(zip(front.tickers, front.weights[i]), key=lambda kv: -kv[1])
                     if w > MIN_WEIGHT_REPORTED],
        )
        for i in idxs
    ]


def _thin(front: ParetoFront, limit: int = MAX_FRONT_POINTS) -> ParetoFront:
    """Si hay más de `limit` puntos, conserva `limit` repartidos de forma uniforme por riesgo."""
    if len(front) <= limit:
        return front
    keep = np.unique(np.linspace(0, len(front) - 1, limit).round().astype(int))
    return ParetoFront(front.tickers, front.weights[keep], front.expected_return[keep],
                       front.expected_risk[keep], front.method, front.history)


def _hv(front: ParetoFront) -> float:
    ref_risk = float(front.expected_risk.max()) * 1.05 + 1e-9
    ref_ret = float(front.expected_return.min()) - 1e-9
    return hypervolume(front.expected_return, front.expected_risk, ref_risk, ref_ret)


@router.post("", response_model=ParetoResponse)
async def run_pareto(body: ParetoRequest, db: Annotated[AsyncSession, Depends(get_db)]):
    try:
        portfolio_id = uuid.UUID(body.portfolio_id)
    except ValueError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "portfolio_id inválido.")
    try:
        params = _validate(body)
    except ParamError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc))

    portfolio = (await db.execute(select(Portfolio).where(Portfolio.id == portfolio_id))
                 ).scalar_one_or_none()
    if portfolio is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Portfolio not found.")

    cand_rows = (await db.execute(
        select(PortfolioCandidate, Asset)
        .join(Asset, Asset.id == PortfolioCandidate.asset_id)
        .where(PortfolioCandidate.portfolio_id == portfolio_id)
        .order_by(Asset.ticker))).all()
    if len(cand_rows) < 2:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            "La cartera necesita al menos 2 activos candidatos.")

    tickers = [a.ticker for _, a in cand_rows]
    asset_by_ticker = {a.ticker: a for _, a in cand_rows}
    wide = await load_price_matrix(db, [a.id for _, a in cand_rows], align=False)
    prices, excluded = prepare_universe(wide, tickers)
    if prices.empty or prices.shape[1] < 2 or len(prices) < MIN_OBSERVATIONS + 1:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Historial de precios insuficiente. Descarga los datos con /assets/fetch."
            + (f" Excluidos: {excluded}" if excluded else ""))

    tickers = list(prices.columns)
    cand_by_ticker = {a.ticker: c for c, a in cand_rows}
    P = prices.to_numpy(dtype=float)
    try:
        mu = historical_mean_return(P)
        sigma = ledoit_wolf_cov(P)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Datos de precios inválidos: {exc}")

    mu_source = "historical"
    if body.mu_source != "historical":
        found = await latest_predictor(db)
        if found is None:
            raise HTTPException(status.HTTP_409_CONFLICT,
                                "No hay un modelo LSTM entrenado; usa mu_source='historical'.")
        model, predictor = found
        try:
            mu_lstm = lstm_expected_returns(predictor, prices, mu)
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc))
        mu = mu_lstm if body.mu_source == "lstm" else 0.5 * mu_lstm + 0.5 * mu
        mu_source = f"{body.mu_source}:{model.version}"

    n = len(tickers)
    w_min = np.array([float(cand_by_ticker[t].min_weight or 0.0) for t in tickers])
    w_max = np.array([float(cand_by_ticker[t].max_weight
                            if cand_by_ticker[t].max_weight is not None else 1.0) for t in tickers])
    max_assets = portfolio.max_assets if portfolio.max_assets and portfolio.max_assets < n else None

    def compute() -> ParetoFront:
        if body.method == "nsga2":
            return nsga2.optimize(tickers, mu, sigma, w_min, w_max,
                                  nsga2.NSGA2Config(**params), max_assets)
        lambdas = list(np.geomspace(0.5, 200.0, body.n_points))
        return lambda_sweep(body.method.removeprefix("sweep_"), tickers, mu, sigma, lambdas,
                            w_min, w_max, max_assets, params)

    try:
        front = await run_in_threadpool(compute)
    except ValueError as exc:                       # restricciones infactibles
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc))
    except Exception:
        logger.exception("Fallo inesperado en la optimización multiobjetivo")
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Error interno en la optimización.")

    front = _thin(front)
    sel = select_by_risk_profile(front, body.risk_profile)
    points = _front_to_points(front)

    run = OptimizationRun(
        id=uuid.uuid4(), portfolio_id=portfolio_id, algorithm=body.method, status="done",
        requested_at=datetime.now(timezone.utc), completed_at=datetime.now(timezone.utc),
        params={
            "objective": "pareto", "mu_source": mu_source, "max_assets": max_assets,
            "excluded": excluded, "n_observations": int(len(prices)),
            "risk_profile": body.risk_profile, "hyperparams": params,
            "front": [{"r": p.expected_return, "s": p.expected_risk,
                       "w": {w.ticker: round(w.weight, 6) for w in p.weights}} for p in points],
        },
    )
    db.add(run)
    await db.flush()
    # La cartera elegida se guarda como resultado normal para que el backtesting la reutilice.
    for w in points[sel].weights:
        db.add(OptimizationResult(id=uuid.uuid4(), optimization_run_id=run.id,
                                  asset_id=asset_by_ticker[w.ticker].id, weight=round(w.weight, 6)))

    return ParetoResponse(
        optimization_run_id=str(run.id), method=body.method, mu_source=mu_source,
        risk_profile=body.risk_profile, selected_index=sel, front=points,
        hypervolume=_hv(front), n_observations=int(len(prices)), excluded=excluded)


@router.get("/{run_id}", response_model=ParetoResponse)
async def get_pareto(
    run_id: str,
    db: Annotated[AsyncSession, Depends(get_db)],
    risk_profile: float = Query(0.5, ge=0.0, le=1.0),
):
    """Elige otro punto del frente YA guardado según ρ (sin recalcular)."""
    try:
        rid = uuid.UUID(run_id)
    except ValueError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "run_id inválido.")
    run = (await db.execute(select(OptimizationRun).where(OptimizationRun.id == rid))
           ).scalar_one_or_none()
    if run is None or not (run.params or {}).get("front"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Corrida Pareto no encontrada.")

    stored = run.params["front"]
    tickers = sorted({t for p in stored for t in p["w"]})
    W = np.array([[p["w"].get(t, 0.0) for t in tickers] for p in stored])
    front = ParetoFront(tickers, W, np.array([p["r"] for p in stored]),
                        np.array([p["s"] for p in stored]), run.algorithm)
    sel = select_by_risk_profile(front, risk_profile)
    return ParetoResponse(
        optimization_run_id=str(run.id), method=run.algorithm,
        mu_source=run.params.get("mu_source", "historical"), risk_profile=risk_profile,
        selected_index=sel, front=_front_to_points(front), hypervolume=_hv(front),
        n_observations=run.params.get("n_observations", 0),
        excluded=run.params.get("excluded", {}))


VECTOR_FEATURES = ["expected_return", "expected_risk", "sharpe_ratio", "n_assets", "risk_profile"]


@router.get("/{run_id}/vector")
async def get_pareto_vector(
    run_id: str,
    db: Annotated[AsyncSession, Depends(get_db)],
    risk_profile: float = Query(0.5, ge=0.0, le=1.0),
    format: Literal["json", "csv"] = "json",
):
    """
    Salida de la corrida como VECTOR de forma fija, pensada como entrada de un modelo posterior
    (p. ej. una red neuronal que elija la mejor cartera; trabajo futuro).

    Orden fijo: [w_<ticker> en orden alfabético…, expected_return, expected_risk, sharpe_ratio,
    n_assets, risk_profile]. Los pesos suman 1.
    """
    resp = await get_pareto(run_id, db, risk_profile)
    point = resp.front[resp.selected_index]
    weights = {w.ticker: w.weight for w in point.weights}
    tickers = sorted({w.ticker for p in resp.front for w in p.weights})
    names = [f"w_{t}" for t in tickers] + VECTOR_FEATURES
    values = [weights.get(t, 0.0) for t in tickers] + [
        point.expected_return, point.expected_risk, point.sharpe_ratio,
        float(sum(1 for t in tickers if weights.get(t, 0.0) > MIN_WEIGHT_REPORTED)), risk_profile,
    ]
    if format == "csv":
        csv = ",".join(names) + "\n" + ",".join(f"{v:.8g}" for v in values) + "\n"
        return Response(csv, media_type="text/csv")
    return {"optimizationRunId": resp.optimization_run_id, "method": resp.method,
            "names": names, "vector": values}

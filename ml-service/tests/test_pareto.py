"""Pruebas del motor multiobjetivo (NSGA-II, barrido de λ) y del router /optimize/pareto."""
import uuid

import numpy as np
import pytest
from scipy.optimize import minimize
from sqlalchemy import select

from app.db.models import OptimizationResult, OptimizationRun
from app.optimization import nsga2
from app.optimization.pareto import (
    build_front,
    hypervolume,
    lambda_sweep,
    non_dominated_mask,
    select_by_risk_profile,
)
from app.optimization.portfolio_math import ledoit_wolf_cov

N = 8
TICKERS = [f"T{i}" for i in range(N)]


@pytest.fixture(scope="module")
def market():
    rng = np.random.default_rng(7)
    drift = np.linspace(0.0002, 0.001, N)
    vol = np.linspace(0.008, 0.02, N)
    prices = 100 * np.exp(np.cumsum(rng.normal(drift, vol, size=(750, N)), axis=0))
    prices = np.vstack([np.full(N, 100.0), prices])
    mu = np.log(prices[1:] / prices[:-1]).mean(axis=0) * 252
    return mu, ledoit_wolf_cov(prices)


FAST = nsga2.NSGA2Config(population_size=60, generations=80, seed=1)


# --- dominancia -------------------------------------------------------------------------------

def test_non_dominated_mask_basic():
    ret = np.array([0.10, 0.12, 0.08, 0.12])
    risk = np.array([0.10, 0.10, 0.12, 0.15])
    # (0.12, 0.10) domina a los demás
    assert non_dominated_mask(ret, risk).tolist() == [False, True, False, False]


def test_equal_points_do_not_dominate_each_other():
    assert non_dominated_mask(np.array([0.1, 0.1]), np.array([0.2, 0.2])).all()


def test_hypervolume_rectangle_and_monotonic():
    # un único punto (riesgo 1, retorno 3) con referencia (riesgo 3, retorno 0) → área 2×3 = 6
    assert hypervolume(np.array([3.0]), np.array([1.0]), 3.0, 0.0) == pytest.approx(6.0)
    a = hypervolume(np.array([3.0]), np.array([1.0]), 3.0, 0.0)
    b = hypervolume(np.array([3.0, 4.0]), np.array([1.0, 2.0]), 3.0, 0.0)
    assert b > a


# --- NSGA-II ----------------------------------------------------------------------------------

def test_front_is_nondominated_feasible_and_ordered(market):
    mu, sigma = market
    cap = np.full(N, 0.4)
    front = nsga2.optimize(TICKERS, mu, sigma, max_weights=cap, config=FAST)
    assert len(front) >= 20
    assert non_dominated_mask(front.expected_return, front.expected_risk).all()
    assert (np.diff(front.expected_risk) >= 0).all()
    assert (np.diff(front.expected_return) >= -1e-12).all()      # más riesgo → ≥ retorno
    assert np.allclose(front.weights.sum(axis=1), 1.0, atol=1e-9)
    assert (front.weights >= -1e-12).all() and (front.weights <= cap + 1e-9).all()


def test_cardinality_respected(market):
    mu, sigma = market
    front = nsga2.optimize(TICKERS, mu, sigma, max_assets=3, config=FAST)
    assert ((front.weights > 1e-9).sum(axis=1) <= 3).all()


def test_reproducible_with_seed(market):
    mu, sigma = market
    a = nsga2.optimize(TICKERS, mu, sigma, config=FAST)
    b = nsga2.optimize(TICKERS, mu, sigma, config=FAST)
    assert np.allclose(a.weights, b.weights)


def test_front_close_to_slsqp_efficient_frontier(market):
    """El frente de NSGA-II debe aproximar la frontera eficiente exacta (long-only, sin K)."""
    mu, sigma = market
    front = nsga2.optimize(TICKERS, mu, sigma, config=nsga2.NSGA2Config(100, 150, seed=3))

    def min_risk_for(target):
        cons = [{"type": "eq", "fun": lambda w: w.sum() - 1},
                {"type": "ineq", "fun": lambda w: w @ mu - target}]
        r = minimize(lambda w: np.sqrt(w @ sigma @ w), np.full(N, 1 / N), bounds=[(0, 1)] * N,
                     constraints=cons, method="SLSQP")
        return r.fun

    for i in np.linspace(5, len(front) - 6, 5).astype(int):
        exact = min_risk_for(front.expected_return[i])
        assert front.expected_risk[i] <= exact * 1.05      # a menos del 5 % del riesgo mínimo


def test_infeasible_bounds_raise(market):
    mu, sigma = market
    with pytest.raises(ValueError):
        nsga2.optimize(TICKERS, mu, sigma, max_weights=np.full(N, 0.05), config=FAST)


# --- selección por perfil de riesgo -----------------------------------------------------------

def test_select_by_risk_profile_extremes_and_monotonic(market):
    mu, sigma = market
    front = nsga2.optimize(TICKERS, mu, sigma, config=FAST)
    assert select_by_risk_profile(front, 0.0) == 0
    assert select_by_risk_profile(front, 1.0) == len(front) - 1
    idx = [select_by_risk_profile(front, r) for r in (0.0, 0.3, 0.6, 1.0)]
    assert idx == sorted(idx)
    with pytest.raises(ValueError):
        select_by_risk_profile(front, 1.2)


# --- barrido de λ -----------------------------------------------------------------------------

@pytest.mark.parametrize("algo", ["ga", "pso", "de"])
def test_lambda_sweep_gives_feasible_front(algo, market):
    mu, sigma = market
    params = {"ga": {"population_size": 30, "generations": 40},
              "pso": {"num_particles": 30, "max_iterations": 40},
              "de": {"population_size": 30, "max_generations": 40}}[algo]
    front = lambda_sweep(algo, TICKERS, mu, sigma, lambdas=[0.5, 2, 8, 30, 120], params=params,
                         max_weights=np.full(N, 0.5))
    assert len(front) >= 3
    assert np.allclose(front.weights.sum(axis=1), 1.0, atol=1e-9)
    assert non_dominated_mask(front.expected_return, front.expected_risk).all()


def test_nsga2_hypervolume_not_worse_than_sweep(market):
    mu, sigma = market
    nf = nsga2.optimize(TICKERS, mu, sigma, config=nsga2.NSGA2Config(100, 150, seed=5))
    sf = lambda_sweep("de", TICKERS, mu, sigma, lambdas=list(np.geomspace(0.5, 200, 15)),
                      params={"population_size": 40, "max_generations": 60})
    ref_risk = max(nf.expected_risk.max(), sf.expected_risk.max()) * 1.05
    ref_ret = min(nf.expected_return.min(), sf.expected_return.min()) - 1e-9
    hv_n = hypervolume(nf.expected_return, nf.expected_risk, ref_risk, ref_ret)
    hv_s = hypervolume(sf.expected_return, sf.expected_risk, ref_risk, ref_ret)
    assert hv_n >= 0.95 * hv_s


# --- router -----------------------------------------------------------------------------------

FAST_BODY = {"population_size": 40, "generations": 30}


async def test_router_nsga2_persists_and_respects_constraints(client, session_factory):
    r = await client.post("/optimize/pareto", json={
        "portfolio_id": client.portfolio_id, "method": "nsga2",
        "risk_profile": 0.6, "params": FAST_BODY})
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["front"]) >= 10
    sel = body["front"][body["selectedIndex"]]
    ws = [w["weight"] for w in sel["weights"]]
    assert sum(ws) == pytest.approx(1.0, abs=1e-4)
    assert max(ws) <= 0.6 + 1e-6 and len(ws) <= 3          # cotas y max_assets del portafolio
    assert body["hypervolume"] > 0

    async with session_factory() as db:
        run = (await db.execute(select(OptimizationRun).where(
            OptimizationRun.id == uuid.UUID(body["optimizationRunId"])))).scalar_one()
        assert run.status == "done" and run.algorithm == "nsga2"
        rows = (await db.execute(select(OptimizationResult).where(
            OptimizationResult.optimization_run_id == run.id))).scalars().all()
        assert len(rows) == len(ws)                         # la elegida queda lista para backtest


async def test_router_reselect_without_recompute(client):
    r = await client.post("/optimize/pareto", json={
        "portfolio_id": client.portfolio_id, "params": FAST_BODY, "risk_profile": 0.0})
    run_id = r.json()["optimizationRunId"]
    lo = (await client.get(f"/optimize/pareto/{run_id}", params={"risk_profile": 0.0})).json()
    hi = (await client.get(f"/optimize/pareto/{run_id}", params={"risk_profile": 1.0})).json()
    assert lo["selectedIndex"] == 0 and hi["selectedIndex"] == len(hi["front"]) - 1
    assert len(lo["front"]) == len(r.json()["front"])
    assert lo["front"][0]["expectedRisk"] <= hi["front"][-1]["expectedRisk"]


@pytest.mark.parametrize("algo", ["ga", "pso", "de"])
async def test_router_sweep(client, algo):
    r = await client.post("/optimize/pareto", json={
        "portfolio_id": client.portfolio_id, "method": f"sweep_{algo}", "n_points": 8})
    assert r.status_code == 200, r.text
    assert r.json()["method"] == f"sweep_{algo}"


@pytest.mark.parametrize("params", [{"population_size": 5}, {"generations": 9999},
                                    {"population_size": 300, "generations": 500}, {"seed": -1}])
async def test_router_validates_params(client, params):
    r = await client.post("/optimize/pareto", json={
        "portfolio_id": client.portfolio_id, "params": params})
    assert r.status_code == 422


async def test_router_errors_and_auth(client):
    assert (await client.post("/optimize/pareto", json={
        "portfolio_id": str(uuid.uuid4())})).status_code == 404
    assert (await client.post("/optimize/pareto", json={"portfolio_id": "x"})).status_code == 422
    assert (await client.post("/optimize/pareto", json={"portfolio_id": client.portfolio_id},
                              headers={"Authorization": "Bearer wrong"})).status_code == 401
    assert (await client.get(f"/optimize/pareto/{uuid.uuid4()}")).status_code == 404
    assert (await client.post("/optimize/pareto", json={
        "portfolio_id": client.portfolio_id, "risk_profile": 1.5})).status_code == 422


async def test_vector_fixed_order_and_csv(client):
    r = await client.post("/optimize/pareto", json={
        "portfolio_id": client.portfolio_id, "params": FAST_BODY})
    run_id = r.json()["optimizationRunId"]
    v = (await client.get(f"/optimize/pareto/{run_id}/vector", params={"risk_profile": 0.3})).json()
    assert len(v["names"]) == len(v["vector"])
    wnames = [n for n in v["names"] if n.startswith("w_")]
    assert wnames == sorted(wnames)
    assert sum(v["vector"][: len(wnames)]) == pytest.approx(1.0, abs=1e-4)
    assert v["names"][-1] == "risk_profile" and v["vector"][-1] == pytest.approx(0.3)
    c = await client.get(f"/optimize/pareto/{run_id}/vector", params={"format": "csv"})
    assert c.headers["content-type"].startswith("text/csv")
    assert c.text.splitlines()[0].split(",") == v["names"]
    assert (await client.get(f"/optimize/pareto/{uuid.uuid4()}/vector")).status_code == 404

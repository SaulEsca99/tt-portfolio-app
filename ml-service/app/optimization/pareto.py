"""
Utilidades de optimización multiobjetivo (retorno ↑, riesgo ↓).

Convención: un punto del frente es (retorno esperado, riesgo = desviación estándar).
Un punto A DOMINA a B si A tiene retorno ≥ y riesgo ≤ que B, con al menos una desigualdad estricta.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from app.optimization.portfolio_math import portfolio_return, portfolio_std, sharpe_ratio


@dataclass
class ParetoFront:
    """Frente no dominado, ordenado de menor a mayor riesgo."""
    tickers: list[str]
    weights: np.ndarray            # (m, n)
    expected_return: np.ndarray    # (m,)
    expected_risk: np.ndarray      # (m,)
    method: str = "nsga2"
    history: list[float] = field(default_factory=list)   # hipervolumen por generación

    def __len__(self) -> int:
        return len(self.expected_return)

    def sharpe(self, risk_free: float = 0.0) -> np.ndarray:
        risk = np.where(self.expected_risk < 1e-10, np.inf, self.expected_risk)
        return (self.expected_return - risk_free) / risk


def non_dominated_mask(returns: np.ndarray, risks: np.ndarray) -> np.ndarray:
    """Máscara de los puntos no dominados (O(m²), suficiente para m ≤ ~1000)."""
    r = np.asarray(returns, dtype=float)
    s = np.asarray(risks, dtype=float)
    ge_ret = r[:, None] >= r[None, :]          # i tiene retorno ≥ j
    le_risk = s[:, None] <= s[None, :]         # i tiene riesgo ≤ j
    strict = (r[:, None] > r[None, :]) | (s[:, None] < s[None, :])
    dominates = ge_ret & le_risk & strict      # dominates[i, j]: i domina a j
    return ~dominates.any(axis=0)


def build_front(
    tickers: list[str],
    weights: np.ndarray,
    mu: np.ndarray,
    sigma: np.ndarray,
    method: str,
    history: list[float] | None = None,
    dedup_tol: float = 1e-6,
) -> ParetoFront:
    """Evalúa, filtra los no dominados, elimina duplicados y ordena por riesgo."""
    w = np.atleast_2d(np.asarray(weights, dtype=float))
    ret = w @ mu
    risk = np.sqrt(np.einsum("ij,jk,ik->i", w, sigma, w).clip(min=0.0))
    keep = non_dominated_mask(ret, risk)
    w, ret, risk = w[keep], ret[keep], risk[keep]

    order = np.argsort(risk, kind="stable")
    w, ret, risk = w[order], ret[order], risk[order]

    unique = [0]
    for i in range(1, len(risk)):
        j = unique[-1]
        if abs(risk[i] - risk[j]) > dedup_tol or abs(ret[i] - ret[j]) > dedup_tol:
            unique.append(i)
    idx = np.array(unique)
    return ParetoFront(tickers, w[idx], ret[idx], risk[idx], method, history or [])


def hypervolume(returns: np.ndarray, risks: np.ndarray, ref_risk: float, ref_return: float) -> float:
    """
    Hipervolumen 2D respecto a un punto de referencia (ref_risk, ref_return) dominado por el frente.
    Área entre el frente y la referencia; mayor es mejor.
    """
    r = np.asarray(returns, dtype=float)
    s = np.asarray(risks, dtype=float)
    mask = (s < ref_risk) & (r > ref_return)
    if not mask.any():
        return 0.0
    r, s = r[mask], s[mask]
    nd = non_dominated_mask(r, s)
    r, s = r[nd], s[nd]
    order = np.argsort(s)
    r, s = r[order], s[order]
    area, best_ret = 0.0, ref_return
    # barrido por riesgo creciente: cada punto aporta el rectángulo hasta el siguiente riesgo
    for i in range(len(s)):
        best_ret = max(best_ret, r[i])
        next_s = s[i + 1] if i + 1 < len(s) else ref_risk
        area += (next_s - s[i]) * (best_ret - ref_return)
    return float(area)


def select_by_risk_profile(front: ParetoFront, rho: float) -> int:
    """
    Índice del punto del frente para un perfil de riesgo ρ ∈ [0, 1].

    ρ = 0 → cartera de mínima varianza; ρ = 1 → cartera de máximo retorno del frente.
    El riesgo objetivo es σ_min + ρ·(σ_max − σ_min); se elige el punto más cercano.
    No requiere recalcular el frente.
    """
    if not 0.0 <= rho <= 1.0:
        raise ValueError("El perfil de riesgo debe estar entre 0 y 1.")
    if len(front) == 0:
        raise ValueError("Frente vacío.")
    lo, hi = float(front.expected_risk.min()), float(front.expected_risk.max())
    target = lo + rho * (hi - lo)
    return int(np.argmin(np.abs(front.expected_risk - target)))


def lambda_sweep(
    algorithm: str,
    tickers: list[str],
    mu: np.ndarray,
    sigma: np.ndarray,
    lambdas: list[float] | None = None,
    min_weights: np.ndarray | None = None,
    max_weights: np.ndarray | None = None,
    max_assets: int | None = None,
    params: dict | None = None,
) -> ParetoFront:
    """
    Frente por escalarización: para cada λ maximiza U = μp − (λ/2)σ²p con GA, PSO o DE.
    En media-varianza el frente es convexo, por lo que la suma ponderada lo recupera completo.
    """
    from app.optimization.runner import run_algorithm  # import local: evita ciclos

    lambdas = lambdas or list(np.geomspace(0.5, 200.0, 25))
    ws = []
    for lam in lambdas:
        res = run_algorithm(
            algorithm, tickers, mu, sigma, risk_aversion=float(lam),
            min_weights=min_weights, max_weights=max_weights, max_assets=max_assets,
            params=params, objective="utility",
        )
        ws.append([res.weights[t] for t in tickers])
    return build_front(tickers, np.array(ws), mu, sigma, method=f"sweep_{algorithm}")


def point_metrics(w: np.ndarray, mu: np.ndarray, sigma: np.ndarray) -> tuple[float, float, float]:
    return portfolio_return(w, mu), portfolio_std(w, sigma), float(sharpe_ratio(w, mu, sigma, 0.0))

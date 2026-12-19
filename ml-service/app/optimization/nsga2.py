"""
NSGA-II para optimización multiobjetivo de carteras (Deb et al., 2002).

Objetivos (ambos se minimizan internamente): −retorno esperado y riesgo (desviación estándar).
Codificación real (vector de pesos) con los mismos operadores y la misma reparación que el GA:
cotas por activo, cardinalidad K y suma 1.

Ciclo: ordenamiento no dominado rápido + distancia de apiñamiento; torneo binario por
(rango, apiñamiento); cruce aritmético; mutación gaussiana; supervivencia (μ+λ).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np

from app.optimization.common import prepare_bounds
from app.optimization.pareto import ParetoFront, build_front, hypervolume
from app.optimization.portfolio_math import repair

logger = logging.getLogger(__name__)


@dataclass
class NSGA2Config:
    population_size: int = 100
    generations: int = 150
    crossover_rate: float = 0.9
    mutation_rate: float = 0.1
    mutation_sigma: float = 0.1
    seed: int | None = 42            # semilla fija por defecto (RNF-07)


def _evaluate(pop: np.ndarray, mu: np.ndarray, sigma: np.ndarray) -> np.ndarray:
    """Matriz (m, 2) de objetivos a minimizar: [−retorno, riesgo]."""
    ret = pop @ mu
    risk = np.sqrt(np.einsum("ij,jk,ik->i", pop, sigma, pop).clip(min=0.0))
    return np.column_stack([-ret, risk])


def _ranks(F: np.ndarray) -> np.ndarray:
    """Rango de no dominancia (0 = primer frente) por eliminación sucesiva."""
    le = (F[:, None, :] <= F[None, :, :]).all(axis=2)
    lt = (F[:, None, :] < F[None, :, :]).any(axis=2)
    dom = le & lt                                   # dom[i, j]: i domina a j
    n_dominators = dom.sum(axis=0)
    rank = np.full(len(F), -1, dtype=int)
    current = np.where(n_dominators == 0)[0]
    r = 0
    while len(current):
        rank[current] = r
        n_dominators = n_dominators - dom[current].sum(axis=0)
        n_dominators[rank >= 0] = -1
        current = np.where(n_dominators == 0)[0]
        r += 1
    return rank


def _crowding(F: np.ndarray, rank: np.ndarray) -> np.ndarray:
    """Distancia de apiñamiento dentro de cada frente; los extremos reciben ∞."""
    crowd = np.zeros(len(F))
    for r in np.unique(rank):
        idx = np.where(rank == r)[0]
        if len(idx) <= 2:
            crowd[idx] = np.inf
            continue
        for k in range(F.shape[1]):
            order = idx[np.argsort(F[idx, k])]
            span = F[order[-1], k] - F[order[0], k]
            crowd[order[0]] = crowd[order[-1]] = np.inf
            if span < 1e-15:
                continue
            crowd[order[1:-1]] += (F[order[2:], k] - F[order[:-2], k]) / span
    return crowd


def optimize(
    tickers: list[str],
    expected_returns: np.ndarray,
    cov_matrix: np.ndarray,
    min_weights: np.ndarray | None = None,
    max_weights: np.ndarray | None = None,
    config: NSGA2Config | None = None,
    max_assets: int | None = None,
) -> ParetoFront:
    """Aproxima el frente de Pareto retorno-riesgo. Devuelve los puntos no dominados."""
    config = config or NSGA2Config()
    n = len(tickers)
    mu = np.asarray(expected_returns, dtype=float)
    sigma = np.asarray(cov_matrix, dtype=float)
    w_min, w_max = prepare_bounds(n, min_weights, max_weights, max_assets)
    rng = np.random.default_rng(config.seed)
    P = config.population_size

    def fix(w: np.ndarray) -> np.ndarray:
        return repair(w, w_min, w_max, max_assets)

    # Población inicial: Dirichlet con distintas concentraciones (diversidad) + extremos
    pop = []
    for i in range(P):
        alpha = (0.2, 1.0, 5.0)[i % 3]
        pop.append(fix(rng.dirichlet(np.full(n, alpha))))
    pop[0] = fix(np.eye(n)[int(np.argmax(mu))] + 1e-9)          # máximo retorno
    pop[1] = fix(1.0 / np.maximum(np.diag(sigma), 1e-12))        # ≈ mínima varianza (inversa de σ²)
    pop = np.array(pop)
    F = _evaluate(pop, mu, sigma)

    ref_risk = float(F[:, 1].max()) * 1.05 + 1e-9
    ref_ret = float((-F[:, 0]).min()) - 1e-9
    history: list[float] = []

    for gen in range(config.generations):
        rank = _ranks(F)
        crowd = _crowding(F, rank)

        # torneo binario: menor rango; a igualdad, mayor apiñamiento
        def pick() -> int:
            a, b = rng.integers(0, P, size=2)
            if rank[a] != rank[b]:
                return a if rank[a] < rank[b] else b
            return a if crowd[a] >= crowd[b] else b

        children = np.empty((P, n))
        for c in range(P):
            p1, p2 = pop[pick()], pop[pick()]
            if rng.random() < config.crossover_rate:
                a = rng.random()
                child = a * p1 + (1.0 - a) * p2
            else:
                child = p1.copy()
            mask = rng.random(n) < config.mutation_rate
            if mask.any():
                child = child + mask * rng.normal(0.0, config.mutation_sigma, size=n)
            children[c] = fix(child)

        # supervivencia (μ+λ)
        union = np.vstack([pop, children])
        Fu = np.vstack([F, _evaluate(children, mu, sigma)])
        ru = _ranks(Fu)
        cu = _crowding(Fu, ru)
        order = np.lexsort((-cu, ru))[:P]       # rango asc., apiñamiento desc.
        pop, F = union[order], Fu[order]

        first = F[_ranks(F) == 0]
        history.append(hypervolume(-first[:, 0], first[:, 1], ref_risk, ref_ret))

    logger.info("NSGA-II terminó: hipervolumen=%.6f", history[-1] if history else 0.0)
    return build_front(tickers, pop, mu, sigma, method="nsga2", history=history)

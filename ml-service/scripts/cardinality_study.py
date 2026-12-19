"""
Estudio de cardinalidad: ¿cuántos activos (K) conviene permitir en la cartera?

Para cada K = 2..N calcula el frente de Pareto con NSGA-II restringido a #{w_i > 0} ≤ K y mide:
  - hipervolumen común (mayor = frente mejor),
  - Sharpe máximo del frente,
  - mejora marginal respecto a K-1.
Recomienda el menor K cuya mejora marginal del hipervolumen sea < `--threshold` (por defecto 1 %).

No usa la BD. Descarga de Yahoo (o `--offline` con datos simulados, solo para verificar el script).

    cd ml-service
    python -m scripts.cardinality_study --universes etf_sectores acciones_grandes
    python -m scripts.cardinality_study --offline --universes etf_sectores

Escribe `cardinality_study.md` (tabla lista para el capítulo de diseño experimental).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from app.optimization import nsga2  # noqa: E402
from app.optimization.pareto import hypervolume  # noqa: E402
from app.optimization.portfolio_math import historical_mean_return, ledoit_wolf_cov  # noqa: E402
from scripts.universe_study import UNIVERSES, load_prices  # noqa: E402


def study(tickers, prices, cap, pop, gens, threshold, seed=42):
    P = prices[tickers].to_numpy(dtype=float)
    mu, sigma = historical_mean_return(P), ledoit_wolf_cov(P)
    n = len(tickers)
    fronts = {}
    for k in range(2, n + 1):
        if cap * k < 1.0 - 1e-9:      # con tope `cap` por activo, K activos deben poder sumar 1
            continue
        fronts[k] = nsga2.optimize(
            tickers, mu, sigma, max_weights=np.full(n, cap),
            config=nsga2.NSGA2Config(pop, gens, seed=seed), max_assets=k if k < n else None)
    ref_risk = max(f.expected_risk.max() for f in fronts.values()) * 1.05
    ref_ret = min(f.expected_return.min() for f in fronts.values()) - 1e-9
    rows, prev = [], None
    for k, f in fronts.items():
        hv = hypervolume(f.expected_return, f.expected_risk, ref_risk, ref_ret)
        gain = None if prev is None else (hv - prev) / max(prev, 1e-12)
        rows.append((k, hv, float(f.sharpe().max()), gain))
        prev = hv
    rec = next((k for k, _, _, g in rows if g is not None and g < threshold), rows[-1][0])
    return rows, rec


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--universes", nargs="+", default=list(UNIVERSES))
    ap.add_argument("--years", type=int, default=5)
    ap.add_argument("--cap", type=float, default=0.4, help="tope de peso por activo")
    ap.add_argument("--pop", type=int, default=80)
    ap.add_argument("--gens", type=int, default=100)
    ap.add_argument("--threshold", type=float, default=0.01)
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--out", default=str(ROOT / "cardinality_study.md"))
    a = ap.parse_args()

    lines = ["# Estudio de cardinalidad (K)", "",
             f"Datos: {'SIMULADOS (solo verificación del script; NO reportar)' if a.offline else f'Yahoo Finance, {a.years} años'}. "
             f"NSGA-II pop={a.pop}, gens={a.gens}, tope por activo={a.cap:.0%}, umbral de mejora marginal={a.threshold:.0%}.", ""]
    for name in a.universes:
        tickers = [t for t in UNIVERSES[name]]
        prices = load_prices(tickers, a.years, a.offline).dropna()
        tickers = [t for t in tickers if t in prices.columns]
        if len(tickers) < 3 or len(prices) < 300:
            lines += [f"## {name}", "", "Datos insuficientes.", ""]
            continue
        rows, rec = study(tickers, prices, a.cap, a.pop, a.gens, a.threshold)
        lines += [f"## {name} (N={len(tickers)}, {len(prices)} observaciones)", "",
                  "| K | Hipervolumen | Sharpe máx. | Mejora marginal |", "|---|---|---|---|"]
        for k, hv, sh, g in rows:
            lines.append(f"| {k} | {hv:.6f} | {sh:.3f} | {'—' if g is None else f'{g:+.2%}'} |")
        lines += ["", f"**K recomendado:** {rec} (menor K con mejora marginal < {a.threshold:.0%}).", ""]
        print(f"{name}: K recomendado = {rec}")
    Path(a.out).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("Escrito", a.out)


if __name__ == "__main__":
    main()

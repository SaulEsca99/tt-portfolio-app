# Diseño experimental y definición de datos

Documento de apoyo para la sección de diseño experimental del reporte. Todo lo que aquí aparece
está implementado en el repositorio; lo que depende de datos reales se marca **por reportar**.

## 1. Datos
| Elemento | Definición | Dónde está en el código |
|---|---|---|
| Fuente | Yahoo Finance (`yfinance`), respaldo Alpha Vantage | `ml-service/app/data/` |
| Frecuencia | Diaria, precio de cierre ajustado | `fetch_yfinance.py` |
| Ventana | 5 años de historia por activo | `routers/optimize.py`, `scripts/universe_study.py` |
| Mínimo de observaciones | `MIN_OBSERVATIONS` por activo; los que no lo cumplen se excluyen y se informa | `services/market_data.py` |
| Universos de estudio | `acciones_grandes` (10), `etf_sectores` (9), `defensivo` (10) | `scripts/universe_study.py` |
| Retornos | Logarítmicos, anualizados ×252 | `portfolio_math.py` |
| Covarianza | Ledoit-Wolf (encogimiento), anualizada ×252 | `portfolio_math.py` |
| Tasa libre de riesgo | 0 en el optimizador (se documenta; el Sharpe es comparable entre carteras) | `portfolio_math.sharpe_ratio` |

## 2. Dominio y escalas
- Pesos: 0 ≤ w_i ≤ 1, Σ w_i = 1, sin ventas en corto. Cotas por activo configurables (`min_weight`, `max_weight`).
- Retorno y riesgo en forma decimal anualizada (0.12 = 12 %); la interfaz los muestra en %.
- Cardinalidad: #{w_i > 0} ≤ K (`max_assets`). Con el tope por activo c debe cumplirse K·c ≥ 1.
- Perfil de riesgo ρ ∈ [0, 1] sobre el frente: σ_objetivo = σ_min + ρ(σ_max − σ_min).
- Hiperparámetros con rangos validados (`runner.LIMITS`, `routers/pareto.py`); la semilla por defecto
  es fija (RNF-07), por lo que cada corrida es reproducible.

## 3. Justificación analítica (para el marco teórico)
1. **Problema multiobjetivo.** min_w (−μᵀw, √(wᵀΣw)) sujeto a Σw=1, l ≤ w ≤ u, ‖w‖₀ ≤ K. Una solución
   domina a otra si no es peor en ningún objetivo y es mejor en alguno; el conjunto de soluciones no
   dominadas es el frente de Pareto.
2. **Por qué NSGA-II.** Con la restricción de cardinalidad el problema es mixto-entero (CCPOP, NP-difícil),
   donde la programación cuadrática clásica deja de ser exacta. NSGA-II (Deb et al., 2002) aproxima el
   frente completo en una sola corrida mediante ordenamiento no dominado y distancia de apiñamiento, y
   reutiliza el operador de reparación del GA.
3. **Barrido de λ como contraste.** Maximizar U = μp − (λ/2)σ²p para varios λ con GA, PSO y DE recupera el
   frente porque en media-varianza es convexo. Se compara con NSGA-II mediante hipervolumen.
4. **Validación.** El frente de NSGA-II se compara contra la frontera eficiente exacta de SLSQP
   (prueba `test_front_close_to_slsqp_efficient_frontier`: riesgo a menos del 5 % del óptimo exacto).

## 4. Diseño de experimentos
| Experimento | Factores | Respuesta | Script |
|---|---|---|---|
| E1. Calidad del frente | método (NSGA-II, barrido GA/PSO/DE) × universo | hipervolumen, # puntos, tiempo | `pytest tests/test_pareto.py` (sintético) y por correr con datos reales |
| E2. Cardinalidad | K = 2..N × universo × tope por activo | hipervolumen, Sharpe máx., mejora marginal | `python -m scripts.cardinality_study` |
| E3. Robustez fuera de muestra | universo × tope × algoritmo | Sharpe, Sortino, MDD, rotación | `python -m scripts.universe_study` (ya existe; resultados en `universe_study.md`) |
| E4. Usabilidad | tareas guiadas | éxito, tiempo, SUS | `docs/PRUEBAS_USUARIOS.md` |

**Criterio de cardinalidad:** K recomendado = menor K cuya mejora marginal del hipervolumen respecto a K−1
sea < 1 % (umbral configurable `--threshold`).

## 5. Estado de los resultados
- E1 y la validación contra SLSQP: **hechos con datos sintéticos** (pruebas automáticas).
- E2: script verificado con datos simulados; **por reportar con datos reales de Yahoo** (se corre en una
  máquina con red: `python -m scripts.cardinality_study`). No se reporta ninguna cifra simulada.
- E3: ya hay resultados en `ml-service/universe_study.md`.
- E4: **por reportar** (requiere participantes).

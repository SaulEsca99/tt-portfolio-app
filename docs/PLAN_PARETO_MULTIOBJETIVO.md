# Plan: observaciones del profesor (18-dic-2026) → implementación

Rama de trabajo: `feat/pareto-multiobjetivo` (creada desde `main`; `feat/ml-algorithms` NO se usa
como base porque su `web/` es anterior al i18n y a Better Auth).

## 1. Observaciones y qué cambia en el sistema

| # | Observación (transcripción) | Estado actual del repo | Cambio |
|---|---|---|---|
| O1 | Pasar de un objetivo a **multiobjetivo: frontera de Pareto**; poder "subir el riesgo a 0.6" y recalcular; **múltiples corridas** para elegir la mejor | `runner.py` optimiza un solo escalar (`sharpe`, `min_variance`, `utility`) | Nuevo motor Pareto (NSGA-II) + barrido de λ con GA/PSO/DE; selector de perfil de riesgo; corridas comparables |
| O2 | **Justificar métodos analíticos** con más teoría; **restringir dominio, escalas y diseño experimental**; justificar la **cardinalidad** | `max_assets` existe pero sin estudio que lo justifique | Estudio de cardinalidad K, escalas documentadas, diseño experimental escrito (informe + LaTeX) |
| O3 | **Definición de datos**: qué activos, qué histórico, qué ventana | `universe_study.md` y `universo_activos.json` sueltos | Universo, frecuencia y ventana fijados en un documento y en configuración (`ml-service/app/core/config.py`) |
| O4 | **Usuarios de prueba** (finanzas / ciencias sociales) con una lista de tareas ya definida | No existe | Guía de pruebas, tareas, cuestionario (SUS) y registro de resultados |
| O5 | **Visualización**: gráfica del frente, seleccionar una región, agrandarla y ver las carteras de esa región | `/optimize` muestra una sola cartera | Gráfica interactiva riesgo-retorno con selección de región y tabla de carteras |
| O6 | **Asistente conversacional con el contexto de las corridas** (que "recuerde" lo corrido y explique la región elegida) | `/assistant` es un mock estático | Contexto estructurado de corridas + endpoint del asistente |
| O7 | **A futuro**: salidas como **vector** que pueda entrar a una red neuronal | No existe | Exportar cada corrida como vector de forma fija (JSON/CSV); la red queda como trabajo futuro |

## 2. Decisiones de diseño (para validar con el director)

1. **NSGA-II propio en NumPy**, sin `pymoo`: reutiliza `repair()` (cotas, cardinalidad, suma 1),
   evita una dependencia pesada en Render (512 MB) y mantiene la línea bioinspirada del TT.
2. **Dos objetivos base**: maximizar retorno esperado μp y minimizar riesgo σp. Tercer objetivo
   opcional (nº de activos) para estudiar la cardinalidad.
3. **Segunda vía de comparación**: barrido de λ con GA, PSO y DE ya existentes
   (`objective="utility"`). Es la escalarización ponderada; en media-varianza el frente es convexo,
   así que es válida. Se compara contra NSGA-II con hipervolumen y distancia al frente SLSQP.
4. **Sin migración de BD por ahora**: la corrida Pareto se guarda en `optimization_run`
   (`algorithm="nsga2"`, `params` JSONB con el frente y los pesos). Si el JSON crece demasiado, se
   migra a una tabla propia en la fase 3.
5. **"Subir el riesgo a 0.6"** se interpreta como un perfil de riesgo ρ ∈ [0,1] sobre el frente
   (0 = mínima varianza, 1 = máximo retorno). Moverlo NO recalcula: elige otro punto del frente
   ya calculado. Recalcular se reserva para cambiar datos, cotas, K o μ (histórico/LSTM).
   *Pendiente de confirmar con el profesor si 0.6 es ρ o λ.*

## 3. Fases

### F1: Motor Pareto (`ml-service`) ✅ implementada (23 pruebas nuevas; suite: 105 pasan)
- `app/optimization/nsga2.py`: ordenamiento no dominado, distancia de apiñamiento, torneo binario,
  cruce aritmético, mutación gaussiana, `repair`. Semilla fija (RNF-07).
- `app/optimization/pareto.py`: `select_by_risk_profile(front, rho)`, hipervolumen, barrido de λ
  con GA/PSO/DE.
- Router `POST /optimize/pareto` con el mismo esquema de seguridad y validación de parámetros.
- Pruebas: dominancia, frente no dominado, cumplimiento de restricciones, reproducibilidad,
  comparación contra SLSQP, casos límite (N=2, K=N, cotas ajustadas).
- Criterio de aceptación: frente de ≥30 puntos no dominados, todos factibles, en < 10 s con 10
  activos; hipervolumen ≥ 95 % del barrido SLSQP.

### F2: Datos, cardinalidad y diseño experimental (O2, O3) ✅ scripts y documento listos; resultados reales por reportar
- `scripts/cardinality_study.py`: frente por K ∈ {3,…,N}; informa el K a partir del cual la mejora
  marginal del Sharpe/hipervolumen es menor que un umbral.
- `docs/DISENO_EXPERIMENTAL.md`: universo, frecuencia, ventana, escalas (μ y σ anualizados ×252),
  dominio de cada parámetro y justificación.
- Resultados con datos reales de Yahoo vía `export_prices.py`; si no hay red, se deja marcado como
  "por reportar" (no se inventan cifras).

### F3: API web y gráfica interactiva (O1, O5) ✅ pestaña "Frontera de Pareto" en el detalle de cartera
- `web/src/app/api/optimize/pareto/route.ts` (proxy servidor→`ml-service`, la clave nunca sale al
  navegador).
- `/optimize`: gráfica Recharts riesgo-retorno, slider ρ, selección de región por arrastre con zoom
  y tabla de carteras de la región, comparación de corridas guardadas.
- i18n ES/EN para todo texto nuevo.

### F4: Asistente con contexto de corridas (O6) ✅ (requiere ANTHROPIC_API_KEY; proveedor elegido: API de Anthropic)
- Armar un contexto compacto: universo, parámetros, frente resumido, punto elegido, región
  seleccionada, últimas N corridas.
- `web/src/app/api/assistant/route.ts` + `ml-gateway` → LLM. **Falta decidir el proveedor y la
  clave** (ver preguntas abiertas).
- `/assistant` deja de ser un mock; botón "Explicar esta región" desde la gráfica.

### F5: Vector de salida (O7) ✅ GET /optimize/pareto/{id}/vector (JSON/CSV)
- `GET /optimize/runs/{id}/vector`: orden fijo de tickers, pesos, μ, σ, Sharpe, K, ρ, semilla.
  JSON y CSV. Se documenta como insumo de la red de selección (trabajo futuro).

### F6: Pruebas con usuarios (O4) ✅ guía lista; falta reclutar participantes
- `docs/PRUEBAS_USUARIOS.md`: 5-8 participantes de finanzas, 4-5 tareas guiadas, cuestionario SUS,
  registro de tiempos y errores.

### F7: Documentación
- Actualizar el LaTeX (teoría de Pareto/NSGA-II, diseño experimental, datos, pruebas con usuarios).
  Se hace en la conversación del LaTeX.

## 4. Orden y control de cambios
- Un commit por unidad lógica; mensajes `feat(ml)`, `feat(web)`, `docs`, `test`.
- Las pruebas de `ml-service` deben pasar en cada commit (`pytest -q`).
- PR a `main` al cerrar F3; F4-F6 en PRs aparte.

## 5. Preguntas abiertas
1. ~~Proveedor de LLM~~ → se eligió la API de Anthropic (`ANTHROPIC_API_KEY`, solo servidor). Falta crear la clave y ponerla en Vercel.
2. ¿"0.6" del profesor es un perfil de riesgo normalizado o el λ de la utilidad?
3. ~~Universo~~ → se mantienen los 3 universos de estudio de `universe_study.py` y el catálogo libre en la app.
4. ¿Quién consigue a los usuarios de finanzas y para qué fecha?

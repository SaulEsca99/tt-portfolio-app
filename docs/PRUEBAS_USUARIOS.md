# Guía de pruebas con usuarios

Objetivo: comprobar con usuarios de finanzas / ciencias sociales que la plataforma se entiende y
permite elegir una cartera de la frontera de Pareto sin ayuda.

## Participantes
5 a 8 personas con conocimientos básicos de inversión (docentes o alumnos de finanzas). Sesión de 20-30 min.
**Pendiente:** definir quién los contacta y la fecha.

## Preparación
1. Cuenta de prueba por participante y una cartera con 8-10 activos con historial cargado.
2. Pantalla compartida o grabación con consentimiento; no se recogen datos personales.

## Tareas (sin explicar la interfaz de antemano)
| # | Tarea | Éxito si… |
|---|---|---|
| T1 | Crear una cartera y agregar al menos 5 activos | La cartera queda guardada con ≥ 5 candidatos |
| T2 | Calcular la frontera de Pareto | Aparece la gráfica con el frente |
| T3 | Elegir una cartera de **riesgo bajo** y otra de **riesgo alto** con el control de perfil de riesgo | Las dos selecciones difieren en riesgo y retorno |
| T4 | Seleccionar una región de la gráfica, agrandarla y decir qué carteras contiene | Identifica el rango de riesgo y los activos dominantes |
| T5 | Pedir al asistente que explique esa región | Obtiene una respuesta y la entiende (1-5) |
| T6 | Evaluar la cartera elegida con el backtesting | Llega a los resultados del backtest |

## Medidas
- Éxito por tarea (sí / con ayuda / no), tiempo y errores observados.
- Cuestionario SUS (10 reactivos, escala 1-5; puntaje 0-100).
- Preguntas abiertas: ¿qué fue confuso?, ¿qué información faltó?, ¿confiaría en la explicación del asistente?

## Registro
Una fila por participante y tarea (CSV): `participante, tarea, resultado, segundos, errores, comentario`.
Los resultados se resumen en el reporte (**por reportar**; aún no hay datos).

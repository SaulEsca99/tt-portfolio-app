/**
 * ml-gateway — cliente HTTP interno hacia el servicio FastAPI (Python).
 *
 * REGLA DE FRONTERA: este módulo vive en `server/` y NUNCA es importado
 * desde `client/`. Solo las API routes de Next.js lo llaman.
 *
 * Autenticación: Bearer token con ML_SERVICE_API_KEY (variable server-only,
 * nunca en el cliente ni en NEXT_PUBLIC_*).
 */
import { env } from "@/env";

type HttpMethod = "GET" | "POST" | "PUT" | "DELETE";

interface RequestOptions {
  method?: HttpMethod;
  body?: unknown;
  /** Tiempo máximo de espera en ms (por defecto 55 s: menos que maxDuration de la ruta). */
  timeoutMs?: number;
}

class MlGatewayError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "MlGatewayError";
  }
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const url = `${env.ML_SERVICE_URL}${path}`;
  const { method = "GET", body, timeoutMs = 55_000 } = options;

  const res = await fetch(url, {
    method,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${env.ML_SERVICE_API_KEY}`,
    },
    body: body ? JSON.stringify(body) : undefined,
    // Sin caché — siempre queremos datos frescos del ml-service
    cache: "no-store",
    signal: AbortSignal.timeout(timeoutMs),
  });

  if (!res.ok) {
    const detail = await res.text().catch(() => res.statusText);
    throw new MlGatewayError(res.status, `ML Service error (${res.status}): ${detail}`);
  }

  return res.json() as Promise<T>;
}

// ---------------------------------------------------------------------------
// Tipado de respuestas del ml-service (espejo de los Pydantic models de FastAPI)
// ---------------------------------------------------------------------------

export interface AssetResponse {
  id: string;
  ticker: string;
  name: string | null;
  assetType: string | null;
  exchange: string | null;
  currency: string | null;
}

export interface OptimizeResponse {
  optimizationRunId: string;
  algorithm: string;
  objective: string;
  /** "historical" | "lstm:<versión>" | "blend:<versión>" */
  muSource: string;
  weights: { ticker: string; weight: number }[];
  expectedReturn: number;
  expectedRisk: number;
  sharpeRatio: number;
  convergenceHistory: number[];
  /** Activos descartados por historial insuficiente. */
  excluded?: string[];
  nObservations?: number;
  /** Motivo si el objetivo efectivo difiere del solicitado (p. ej. retornos esperados ≤ 0). */
  objectiveFallback?: string | null;
}

export interface BacktestResponse {
  backtestId: string;
  sharpe: number;
  sortino: number;
  maxDrawdown: number;
  cumulativeReturn: number;
  /** Rotación media por rebalanceo (Σ|Δw|; 1.0 = compra inicial). */
  avgTurnover: number;
  costBps: number;
  /** Hiperparámetros realmente usados por ventana (presupuesto ligero). */
  paramsUsed: Record<string, unknown>;
  muSource: string;
  equityCurve: { date: string; portfolioValue: number }[];
  /** Benchmark evaluado sobre el mismo periodo fuera de muestra. */
  benchmark: {
    name: string;
    sharpe: number;
    sortino: number;
    maxDrawdown: number;
    cumulativeReturn: number;
    avgTurnover: number;
    equityCurve: { date: string; portfolioValue: number }[];
  };
  /** Pesos y fechas de cada ventana del walk-forward. */
  windows: { trainStart: string; testStart: string; testEnd: string; weights: Record<string, number>; turnover: number }[];
}

export interface PredictResponse {
  ticker: string;
  modelVersion: string;
  predictionDate: string;
  horizonDays: number;
  predictedReturn: number;
  predictedRisk: number;
}

export interface ParetoPoint {
  expectedReturn: number;
  expectedRisk: number;
  sharpeRatio: number;
  weights: { ticker: string; weight: number }[];
}

export interface ParetoResponse {
  optimizationRunId: string;
  /** "nsga2" | "sweep_ga" | "sweep_pso" | "sweep_de" */
  method: string;
  muSource: string;
  /** Perfil de riesgo ρ ∈ [0, 1]: 0 = mínima varianza, 1 = máximo retorno del frente. */
  riskProfile: number;
  selectedIndex: number;
  /** Frente no dominado, ordenado de menor a mayor riesgo. */
  front: ParetoPoint[];
  hypervolume: number;
  nObservations: number;
  excluded: Record<string, string>;
}

// ---------------------------------------------------------------------------
// Funciones públicas del gateway
// ---------------------------------------------------------------------------

export const mlGateway = {
  /** Registra un ticker nuevo y descarga su historial (RF-01). */
  fetchAsset: (ticker: string, forceFullHistory = false) =>
    request<AssetResponse>("/assets/fetch", {
      method: "POST",
      body: { ticker, force_full_history: forceFullHistory },
    }),

  /** Ejecuta el algoritmo de optimización (RF-04, RF-05). */
  optimize: (
    portfolioId: string,
    algorithm: "ga" | "pso" | "de",
    params?: Record<string, unknown>,
    options?: {
      objective?: "sharpe" | "min_variance" | "utility";
      muSource?: "historical" | "lstm" | "blend";
    },
  ) =>
    request<OptimizeResponse>("/optimize", {
      method: "POST",
      body: {
        portfolio_id: portfolioId,
        algorithm,
        params: params ?? {},
        objective: options?.objective ?? "sharpe",
        mu_source: options?.muSource ?? "historical",
      },
    }),

  /** Frontera de Pareto retorno-riesgo (NSGA-II o barrido de λ con GA/PSO/DE). */
  pareto: (
    portfolioId: string,
    options?: {
      method?: "nsga2" | "sweep_ga" | "sweep_pso" | "sweep_de";
      muSource?: "historical" | "lstm" | "blend";
      riskProfile?: number;
      nPoints?: number;
      params?: Record<string, unknown>;
    },
  ) =>
    request<ParetoResponse>("/optimize/pareto", {
      method: "POST",
      body: {
        portfolio_id: portfolioId,
        method: options?.method ?? "nsga2",
        mu_source: options?.muSource ?? "historical",
        risk_profile: options?.riskProfile ?? 0.5,
        n_points: options?.nPoints ?? 25,
        params: options?.params ?? {},
      },
    }),

  /** Recupera un frente guardado y elige otro punto con ρ, sin recalcular. */
  getPareto: (runId: string, riskProfile = 0.5) =>
    request<ParetoResponse>(
      `/optimize/pareto/${encodeURIComponent(runId)}?risk_profile=${riskProfile}`,
    ),

  /** Ejecuta Walk-Forward backtesting (RF-07, RF-08). */
  backtest: (
    optimizationRunId: string,
    benchmark = "equal_weight",
    startDate?: string,
    endDate?: string,
    costBps = 0,
  ) =>
    request<BacktestResponse>("/backtest", {
      method: "POST",
      body: {
        optimization_run_id: optimizationRunId,
        benchmark,
        start_date: startDate,
        end_date: endDate,
        cost_bps: costBps,
      },
    }),

  /** Predicción LSTM para un activo (RF-03). */
  predict: (ticker: string, horizonDays = 21) =>
    request<PredictResponse>("/predict", {
      method: "POST",
      body: { ticker, horizon_days: horizonDays },
    }),
};

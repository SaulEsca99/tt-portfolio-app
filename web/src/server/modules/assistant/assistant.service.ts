/**
 * Asistente conversacional — contexto de corridas + llamada al LLM (API de Anthropic).
 *
 * REGLA DE FRONTERA: solo se importa desde API routes (server). La clave ANTHROPIC_API_KEY
 * nunca llega al cliente. El asistente SOLO explica los datos que recibe en el contexto.
 */
import { and, desc, eq } from "drizzle-orm";
import { env } from "@/env";
import { db } from "@/server/db";
import { chatMessageTable, optimizationRunTable, portfolioTable } from "@/server/db/domain.schema";
import { indicesInRiskRange, summarizeRegion, type FrontPoint } from "@/shared/pareto";

export interface RegionSelection {
  runId: string;
  riskMin: number;
  riskMax: number;
}

interface StoredPoint {
  r: number;
  s: number;
  w: Record<string, number>;
}

const MAX_RUNS_IN_CONTEXT = 5;
const MAX_HISTORY = 10;

function storedToFront(stored: StoredPoint[]): FrontPoint[] {
  return stored.map((p) => ({
    expectedReturn: p.r,
    expectedRisk: p.s,
    sharpeRatio: p.s > 1e-10 ? p.r / p.s : 0,
    weights: Object.entries(p.w)
      .map(([ticker, weight]) => ({ ticker, weight }))
      .sort((a, b) => b.weight - a.weight),
  }));
}

const pct = (x: number) => `${(x * 100).toFixed(2)}%`;

/** Resumen compacto (≈ 1 KB por corrida) de las últimas corridas del usuario. */
export async function buildRunsContext(userId: string, selection?: RegionSelection) {
  const rows = await db
    .select({ run: optimizationRunTable, portfolioName: portfolioTable.name })
    .from(optimizationRunTable)
    .innerJoin(portfolioTable, eq(portfolioTable.id, optimizationRunTable.portfolioId))
    .where(and(eq(portfolioTable.userId, userId), eq(optimizationRunTable.status, "done")))
    .orderBy(desc(optimizationRunTable.requestedAt))
    .limit(MAX_RUNS_IN_CONTEXT);

  const runs = rows.map(({ run, portfolioName }) => {
    const params = (run.params ?? {}) as Record<string, unknown>;
    const stored = (params.front as StoredPoint[] | undefined) ?? [];
    const front = storedToFront(stored);
    return {
      runId: run.id,
      portfolio: portfolioName,
      method: run.algorithm,
      date: run.requestedAt.toISOString().slice(0, 10),
      muSource: params.mu_source,
      maxAssets: params.max_assets,
      riskProfile: params.risk_profile,
      nObservations: params.n_observations,
      front: front.length
        ? {
            nPoints: front.length,
            risk: [pct(front[0].expectedRisk), pct(front[front.length - 1].expectedRisk)],
            return: [pct(front[0].expectedReturn), pct(front[front.length - 1].expectedReturn)],
          }
        : null,
    };
  });

  let region: unknown = null;
  if (selection) {
    const match = rows.find((r) => r.run.id === selection.runId);
    const front = storedToFront(((match?.run.params ?? {}) as { front?: StoredPoint[] }).front ?? []);
    const summary = summarizeRegion(front, indicesInRiskRange(front, selection.riskMin, selection.riskMax));
    if (summary) {
      region = {
        runId: selection.runId,
        nPoints: summary.nPoints,
        riskRange: summary.riskRange.map(pct),
        returnRange: summary.returnRange.map(pct),
        bestSharpe: {
          return: pct(summary.bestSharpe.expectedReturn),
          risk: pct(summary.bestSharpe.expectedRisk),
          sharpe: summary.bestSharpe.sharpeRatio.toFixed(3),
          weights: summary.bestSharpe.weights.map((w) => `${w.ticker} ${pct(w.weight)}`),
        },
        averageWeights: summary.averageWeights.slice(0, 8).map((w) => `${w.ticker} ${pct(w.weight)}`),
      };
    }
  }
  return { runs, selectedRegion: region };
}

const SYSTEM_PROMPT = `Eres el asistente de Bionvest, una plataforma educativa de optimización de carteras con algoritmos bioinspirados (GA, PSO, DE, NSGA-II).
Reglas:
- Responde en español, con claridad y sin jerga innecesaria; el usuario puede ser estudiante o inversionista individual.
- Explica ÚNICAMENTE con los datos del CONTEXTO (corridas del usuario y, si existe, la región seleccionada del frente de Pareto). Si falta un dato, dilo; no inventes cifras.
- Retorno y riesgo son esperados y anualizados, estimados con datos históricos (o LSTM si muSource lo indica); no son garantía de rendimiento futuro.
- Si hay región seleccionada, describe qué tipo de carteras contiene (rango de riesgo y retorno, activos dominantes, mejor Sharpe) y qué se sacrifica al moverse hacia mayor o menor riesgo.
- No des asesoría financiera personalizada ni recomiendes comprar o vender; ayuda a interpretar resultados.`;

export class AssistantUnavailableError extends Error {}

export async function askAssistant(userId: string, message: string, selection?: RegionSelection) {
  if (!env.ANTHROPIC_API_KEY) throw new AssistantUnavailableError("ANTHROPIC_API_KEY no configurada.");

  const context = await buildRunsContext(userId, selection);
  const history = await db
    .select({ role: chatMessageTable.role, content: chatMessageTable.content })
    .from(chatMessageTable)
    .where(eq(chatMessageTable.userId, userId))
    .orderBy(desc(chatMessageTable.createdAt))
    .limit(MAX_HISTORY);

  // La API de Anthropic exige que la conversación empiece con un mensaje del usuario.
  const past = history.reverse().map((m) => ({ role: m.role as "user" | "assistant", content: m.content }));
  while (past.length && past[0].role !== "user") past.shift();

  const messages = [
    ...past,
    {
      role: "user" as const,
      content: `CONTEXTO (JSON):\n${JSON.stringify(context)}\n\nPREGUNTA:\n${message}`,
    },
  ];

  const res = await fetch("https://api.anthropic.com/v1/messages", {
    method: "POST",
    headers: {
      "content-type": "application/json",
      "x-api-key": env.ANTHROPIC_API_KEY,
      "anthropic-version": "2023-06-01",
    },
    body: JSON.stringify({
      model: env.ANTHROPIC_MODEL,
      max_tokens: 900,
      system: SYSTEM_PROMPT,
      messages,
    }),
    cache: "no-store",
    signal: AbortSignal.timeout(50_000),
  });
  if (!res.ok) throw new Error(`Anthropic API error (${res.status})`);
  const data = (await res.json()) as { content?: { type: string; text?: string }[] };
  const answer = (data.content ?? []).filter((b) => b.type === "text").map((b) => b.text ?? "").join("\n").trim();
  if (!answer) throw new Error("Respuesta vacía del modelo.");

  // Marcas de tiempo explícitas y distintas: con defaultNow() las dos filas del mismo INSERT
  // comparten timestamp y el orden del historial quedaría indeterminado.
  const now = Date.now();
  await db.insert(chatMessageTable).values([
    { userId, role: "user", content: message, contextSnapshot: context, createdAt: new Date(now) },
    { userId, role: "assistant", content: answer, createdAt: new Date(now + 1) },
  ]);
  return { answer, context };
}

// Utilidades puras para trabajar con frentes de Pareto (sin dependencias de cliente ni de servidor).

export interface FrontPoint {
  expectedReturn: number;
  expectedRisk: number;
  sharpeRatio: number;
  weights: { ticker: string; weight: number }[];
}

/** Índices de los puntos cuyo riesgo cae en [riskMin, riskMax] (inclusive). */
export function indicesInRiskRange(front: FrontPoint[], riskMin: number, riskMax: number): number[] {
  const out: number[] = [];
  front.forEach((p, i) => {
    if (p.expectedRisk >= riskMin - 1e-12 && p.expectedRisk <= riskMax + 1e-12) out.push(i);
  });
  return out;
}

/** Resumen compacto de una región: rangos, mejor Sharpe y peso medio por activo. */
export function summarizeRegion(front: FrontPoint[], indices: number[]) {
  if (indices.length === 0) return null;
  const pts = indices.map((i) => front[i]);
  const best = pts.reduce((a, b) => (b.sharpeRatio > a.sharpeRatio ? b : a));
  const sum = new Map<string, number>();
  for (const p of pts) for (const w of p.weights) sum.set(w.ticker, (sum.get(w.ticker) ?? 0) + w.weight);
  const avgWeights = [...sum.entries()]
    .map(([ticker, total]) => ({ ticker, weight: total / pts.length }))
    .sort((a, b) => b.weight - a.weight);
  return {
    nPoints: pts.length,
    riskRange: [pts[0].expectedRisk, pts[pts.length - 1].expectedRisk] as [number, number],
    returnRange: [
      Math.min(...pts.map((p) => p.expectedReturn)),
      Math.max(...pts.map((p) => p.expectedReturn)),
    ] as [number, number],
    bestSharpe: {
      expectedReturn: best.expectedReturn,
      expectedRisk: best.expectedRisk,
      sharpeRatio: best.sharpeRatio,
      weights: best.weights,
    },
    averageWeights: avgWeights,
  };
}

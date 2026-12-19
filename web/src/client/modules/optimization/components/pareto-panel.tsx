"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import {
  CartesianGrid,
  ResponsiveContainer,
  ReferenceArea,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from "recharts";
import { Button } from "@/client/components/ui/button";
import { Badge } from "@/client/components/ui/badge";
import { Slider } from "@/client/components/ui/slider";
import { Separator } from "@/client/components/ui/separator";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/client/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/client/components/ui/select";
import { indicesInRiskRange, summarizeRegion, type FrontPoint } from "@/shared/pareto";

interface ParetoResult {
  optimizationRunId: string;
  method: string;
  riskProfile: number;
  selectedIndex: number;
  front: FrontPoint[];
  hypervolume: number;
}

type Method = "nsga2" | "sweep_ga" | "sweep_pso" | "sweep_de";

const METHOD_LABEL: Record<Method, string> = {
  nsga2: "NSGA-II (multiobjetivo nativo)",
  sweep_ga: "Barrido de λ con GA",
  sweep_pso: "Barrido de λ con PSO",
  sweep_de: "Barrido de λ con DE",
};
const pct = (x: number, d = 2) => `${(x * 100).toFixed(d)}%`;

export function ParetoPanel({ portfolioId }: { portfolioId: string }) {
  const [method, setMethod] = useState<Method>("nsga2");
  const [result, setResult] = useState<ParetoResult | null>(null);
  const [rho, setRho] = useState(0.5);
  const [selected, setSelected] = useState(0);
  const [range, setRange] = useState<[number, number]>([0, 100]); // % del rango de riesgo
  const [zoom, setZoom] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const front = useMemo(() => result?.front ?? [], [result]);
  const riskMin = front[0]?.expectedRisk ?? 0;
  const riskMax = front[front.length - 1]?.expectedRisk ?? 0;
  const regionRisk: [number, number] = [
    riskMin + (range[0] / 100) * (riskMax - riskMin),
    riskMin + (range[1] / 100) * (riskMax - riskMin),
  ];
  const regionIdx = useMemo(
    () => indicesInRiskRange(front, regionRisk[0], regionRisk[1]),
    [front, regionRisk[0], regionRisk[1]], // eslint-disable-line react-hooks/exhaustive-deps
  );
  const summary = useMemo(() => summarizeRegion(front, regionIdx), [front, regionIdx]);
  const inRegion = new Set(regionIdx);
  const chosen = front[selected];

  async function run() {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch("/api/optimize/pareto", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ portfolioId, method, riskProfile: rho }),
      });
      if (!res.ok) throw new Error();
      const data: ParetoResult = await res.json();
      setResult(data);
      setSelected(data.selectedIndex);
      setRange([0, 100]);
      setZoom(false);
    } catch {
      setError("No se pudo calcular el frente. Revisa que los activos tengan historial de precios.");
    } finally {
      setLoading(false);
    }
  }

  // Mover ρ elige otro punto del frente YA calculado: no recalcula.
  function changeRho(v: number) {
    setRho(v);
    if (!front.length) return;
    const target = riskMin + v * (riskMax - riskMin);
    let best = 0;
    front.forEach((p, i) => {
      if (Math.abs(p.expectedRisk - target) < Math.abs(front[best].expectedRisk - target)) best = i;
    });
    setSelected(best);
  }

  const data = front.map((p, i) => ({
    risk: +(p.expectedRisk * 100).toFixed(3),
    ret: +(p.expectedReturn * 100).toFixed(3),
    sharpe: +p.sharpeRatio.toFixed(3),
    i,
  }));
  const visible = zoom && regionIdx.length ? data.filter((d) => inRegion.has(d.i)) : data;
  const xDomain: [number | string, number | string] =
    zoom && regionIdx.length
      ? [Math.floor(regionRisk[0] * 1000) / 10, Math.ceil(regionRisk[1] * 1000) / 10]
      : ["dataMin", "dataMax"];

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <CardTitle>Frontera de Pareto (riesgo-retorno)</CardTitle>
          <CardDescription>
            Calcula todas las carteras eficientes de una vez. Elige tu perfil de riesgo sobre el frente
            sin recalcular, o selecciona una región de la gráfica para ver las carteras que contiene.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="flex flex-wrap items-center gap-4">
            <Select value={method} onValueChange={(v) => setMethod(v as Method)}>
              <SelectTrigger className="w-72">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {(Object.keys(METHOD_LABEL) as Method[]).map((m) => (
                  <SelectItem key={m} value={m}>
                    {METHOD_LABEL[m]}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <Button onClick={run} disabled={loading} className="w-44">
              {loading ? "Calculando…" : "Calcular frente"}
            </Button>
          </div>
          {error && <p className="text-sm text-destructive">{error}</p>}
        </CardContent>
      </Card>

      {result && chosen && (
        <>
          <Card>
            <CardHeader>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <CardTitle>Frente calculado ({front.length} carteras)</CardTitle>
                <div className="flex gap-2">
                  <Badge variant="outline">Hipervolumen: {result.hypervolume.toFixed(5)}</Badge>
                  <Badge variant="outline">{METHOD_LABEL[result.method as Method] ?? result.method}</Badge>
                </div>
              </div>
            </CardHeader>
            <CardContent className="space-y-5">
              <ResponsiveContainer width="100%" height={340}>
                <ScatterChart margin={{ top: 8, right: 16, left: 0, bottom: 16 }}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis
                    type="number"
                    dataKey="risk"
                    name="Riesgo"
                    unit="%"
                    domain={xDomain}
                    tick={{ fontSize: 12 }}
                    label={{ value: "Riesgo (σ anualizada)", position: "insideBottom", offset: -8, fontSize: 12 }}
                  />
                  <YAxis
                    type="number"
                    dataKey="ret"
                    name="Retorno"
                    unit="%"
                    domain={["auto", "auto"]}
                    tick={{ fontSize: 12 }}
                  />
                  <ZAxis range={[40, 40]} />
                  {!zoom && regionIdx.length > 0 && (
                    <ReferenceArea
                      x1={+(regionRisk[0] * 100).toFixed(3)}
                      x2={+(regionRisk[1] * 100).toFixed(3)}
                      fill="hsl(var(--primary))"
                      fillOpacity={0.1}
                    />
                  )}
                  <Tooltip
                    cursor={{ strokeDasharray: "3 3" }}
                    formatter={(v: number, n: string) => (n === "Sharpe" ? v : `${v}%`)}
                  />
                  <Scatter
                    name="Cartera"
                    data={visible}
                    fill="hsl(var(--primary))"
                    fillOpacity={0.55}
                    onClick={(d: { i?: number }) => typeof d?.i === "number" && setSelected(d.i)}
                  />
                  <Scatter
                    name="Elegida"
                    data={data.filter((d) => d.i === selected)}
                    fill="hsl(var(--destructive))"
                    shape="diamond"
                  />
                </ScatterChart>
              </ResponsiveContainer>

              <div className="grid gap-5 md:grid-cols-2">
                <div className="space-y-2">
                  <p className="text-sm font-medium">
                    Perfil de riesgo ρ = {rho.toFixed(2)}{" "}
                    <span className="font-normal text-muted-foreground">(0 = mínima varianza · 1 = máximo retorno)</span>
                  </p>
                  <Slider min={0} max={1} step={0.01} value={[rho]} onValueChange={([v]) => changeRho(v)} />
                </div>
                <div className="space-y-2">
                  <p className="text-sm font-medium">
                    Región seleccionada: riesgo {pct(regionRisk[0])} – {pct(regionRisk[1])}{" "}
                    <span className="font-normal text-muted-foreground">({regionIdx.length} carteras)</span>
                  </p>
                  <Slider
                    min={0}
                    max={100}
                    step={1}
                    value={range}
                    onValueChange={(v) => setRange([v[0], v[1]])}
                  />
                  <div className="flex flex-wrap gap-2">
                    <Button size="sm" variant="outline" onClick={() => setZoom((z) => !z)}>
                      {zoom ? "Ver todo el frente" : "Agrandar región"}
                    </Button>
                    <Button size="sm" variant="outline" asChild>
                      <Link
                        href={`/assistant?runId=${result.optimizationRunId}&riskMin=${regionRisk[0].toFixed(6)}&riskMax=${regionRisk[1].toFixed(6)}`}
                      >
                        Explicar esta región
                      </Link>
                    </Button>
                  </div>
                </div>
              </div>

              <Separator />
              <div>
                <p className="mb-2 text-sm font-medium">Cartera elegida</p>
                <div className="mb-2 flex flex-wrap gap-2">
                  <Badge>Retorno: {pct(chosen.expectedReturn)}</Badge>
                  <Badge>Riesgo: {pct(chosen.expectedRisk)}</Badge>
                  <Badge>Sharpe: {chosen.sharpeRatio.toFixed(3)}</Badge>
                </div>
                <p className="text-sm text-muted-foreground">
                  {chosen.weights.map((w) => `${w.ticker} ${pct(w.weight, 1)}`).join(" · ")}
                </p>
              </div>
            </CardContent>
          </Card>

          {summary && (
            <Card>
              <CardHeader>
                <CardTitle>Carteras de la región ({summary.nPoints})</CardTitle>
                <CardDescription>
                  Retorno {pct(summary.returnRange[0])} – {pct(summary.returnRange[1])}. Mejor Sharpe en la
                  región: {summary.bestSharpe.sharpeRatio.toFixed(3)} (
                  {summary.bestSharpe.weights.map((w) => `${w.ticker} ${pct(w.weight, 1)}`).join(", ")}).
                </CardDescription>
              </CardHeader>
              <CardContent>
                <div className="max-h-72 overflow-auto text-sm">
                  <table className="w-full">
                    <thead className="sticky top-0 bg-card text-left text-muted-foreground">
                      <tr>
                        <th className="py-1 pr-3">Riesgo</th>
                        <th className="pr-3">Retorno</th>
                        <th className="pr-3">Sharpe</th>
                        <th>Pesos</th>
                      </tr>
                    </thead>
                    <tbody>
                      {regionIdx.map((i) => (
                        <tr
                          key={i}
                          onClick={() => setSelected(i)}
                          className={`cursor-pointer border-t ${i === selected ? "bg-primary/10" : "hover:bg-muted/50"}`}
                        >
                          <td className="py-1 pr-3">{pct(front[i].expectedRisk)}</td>
                          <td className="pr-3">{pct(front[i].expectedReturn)}</td>
                          <td className="pr-3">{front[i].sharpeRatio.toFixed(3)}</td>
                          <td>{front[i].weights.map((w) => `${w.ticker} ${pct(w.weight, 0)}`).join(" · ")}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </CardContent>
            </Card>
          )}
        </>
      )}
    </div>
  );
}

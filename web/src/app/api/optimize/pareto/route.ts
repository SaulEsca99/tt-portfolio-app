// API route: POST /api/optimize/pareto — frontera de Pareto retorno-riesgo.
// Llama al ml-service vía ml-gateway. NUNCA expone ML_SERVICE_API_KEY al cliente.

import { NextRequest, NextResponse } from "next/server";
import { auth } from "@/app/lib/auth";
import { mlGateway } from "@/server/modules/ml-gateway/ml-gateway.client";
import { db } from "@/server/db";
import { portfolioTable } from "@/server/db/domain.schema";
import { and, eq } from "drizzle-orm";
import { z } from "zod";

const ParetoSchema = z.object({
  portfolioId: z.string().uuid(),
  method: z.enum(["nsga2", "sweep_ga", "sweep_pso", "sweep_de"]).default("nsga2"),
  muSource: z.enum(["historical", "lstm", "blend"]).default("historical"),
  riskProfile: z.number().min(0).max(1).default(0.5),
  nPoints: z.number().int().min(5).max(50).default(25),
  params: z.record(z.string(), z.unknown()).optional(),
});

export const maxDuration = 60;

export async function POST(req: NextRequest) {
  const session = await auth.api.getSession({ headers: req.headers });
  if (!session?.user) return NextResponse.json({ error: "Unauthorized" }, { status: 401 });

  const parsed = ParetoSchema.safeParse(await req.json().catch(() => null));
  if (!parsed.success) return NextResponse.json({ error: parsed.error.flatten() }, { status: 400 });

  const [owned] = await db
    .select({ id: portfolioTable.id })
    .from(portfolioTable)
    .where(
      and(eq(portfolioTable.id, parsed.data.portfolioId), eq(portfolioTable.userId, session.user.id)),
    );
  if (!owned) return NextResponse.json({ error: "Not found" }, { status: 404 });

  try {
    const { portfolioId, ...options } = parsed.data;
    return NextResponse.json(await mlGateway.pareto(portfolioId, options));
  } catch (err: unknown) {
    console.error("[/api/optimize/pareto]", err);
    const status = err instanceof Error && "status" in err ? (err as { status: number }).status : 502;
    return NextResponse.json({ error: "Optimization service unavailable." }, { status });
  }
}

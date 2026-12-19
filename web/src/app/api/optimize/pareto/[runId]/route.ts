// API route: GET /api/optimize/pareto/:runId?riskProfile=0.6
// Elige otro punto de un frente ya calculado (sin recalcular).

import { NextRequest, NextResponse } from "next/server";
import { auth } from "@/app/lib/auth";
import { mlGateway } from "@/server/modules/ml-gateway/ml-gateway.client";
import { db } from "@/server/db";
import { optimizationRunTable, portfolioTable } from "@/server/db/domain.schema";
import { and, eq } from "drizzle-orm";
import { z } from "zod";

const Params = z.object({ runId: z.string().uuid(), riskProfile: z.coerce.number().min(0).max(1).default(0.5) });

export async function GET(req: NextRequest, ctx: { params: Promise<{ runId: string }> }) {
  const session = await auth.api.getSession({ headers: req.headers });
  if (!session?.user) return NextResponse.json({ error: "Unauthorized" }, { status: 401 });

  const { runId } = await ctx.params;
  const parsed = Params.safeParse({
    runId,
    riskProfile: req.nextUrl.searchParams.get("riskProfile") ?? undefined,
  });
  if (!parsed.success) return NextResponse.json({ error: parsed.error.flatten() }, { status: 400 });

  // La corrida debe pertenecer a una cartera del usuario autenticado
  const [owned] = await db
    .select({ id: optimizationRunTable.id })
    .from(optimizationRunTable)
    .innerJoin(portfolioTable, eq(portfolioTable.id, optimizationRunTable.portfolioId))
    .where(and(eq(optimizationRunTable.id, parsed.data.runId), eq(portfolioTable.userId, session.user.id)));
  if (!owned) return NextResponse.json({ error: "Not found" }, { status: 404 });

  try {
    return NextResponse.json(await mlGateway.getPareto(parsed.data.runId, parsed.data.riskProfile));
  } catch (err: unknown) {
    console.error("[/api/optimize/pareto/:runId]", err);
    const status = err instanceof Error && "status" in err ? (err as { status: number }).status : 502;
    return NextResponse.json({ error: "Optimization service unavailable." }, { status });
  }
}

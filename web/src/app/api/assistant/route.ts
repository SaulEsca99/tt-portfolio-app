// API route: POST /api/assistant — asistente con el contexto de las corridas del usuario.

import { NextRequest, NextResponse } from "next/server";
import { auth } from "@/app/lib/auth";
import { z } from "zod";
import { askAssistant, AssistantUnavailableError } from "@/server/modules/assistant/assistant.service";

const Schema = z.object({
  message: z.string().trim().min(1).max(2000),
  selection: z
    .object({ runId: z.string().uuid(), riskMin: z.number().min(0), riskMax: z.number().min(0) })
    .refine((s) => s.riskMin <= s.riskMax, "riskMin debe ser ≤ riskMax")
    .optional(),
});

export const maxDuration = 60;

export async function POST(req: NextRequest) {
  const session = await auth.api.getSession({ headers: req.headers });
  if (!session?.user) return NextResponse.json({ error: "Unauthorized" }, { status: 401 });

  const parsed = Schema.safeParse(await req.json().catch(() => null));
  if (!parsed.success) return NextResponse.json({ error: parsed.error.flatten() }, { status: 400 });

  try {
    const { answer } = await askAssistant(session.user.id, parsed.data.message, parsed.data.selection);
    return NextResponse.json({ answer });
  } catch (err) {
    if (err instanceof AssistantUnavailableError) {
      return NextResponse.json({ error: "Assistant not configured." }, { status: 503 });
    }
    console.error("[/api/assistant]", err);
    return NextResponse.json({ error: "Assistant unavailable." }, { status: 502 });
  }
}

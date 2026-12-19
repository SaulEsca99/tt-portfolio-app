"use client";

import { useEffect, useRef, useState } from 'react';
import { Bot, Sparkles } from 'lucide-react';
import { Button } from '@/client/components/ui/button';
import { Card, CardContent } from '@/client/components/ui/card';
import { Textarea } from '@/client/components/ui/textarea';
import { PageIntro } from '@/client/components/ui/dashboard-widgets';
import { useT } from '@/client/lib/i18n/i18n-context';

interface Selection {
  runId: string;
  riskMin: number;
  riskMax: number;
}
interface ChatMsg {
  role: 'user' | 'assistant' | 'error';
  content: string;
}

export default function AssistantPage() {
  const [message, setMessage] = useState('');
  const [chat, setChat] = useState<ChatMsg[]>([]);
  const [loading, setLoading] = useState(false);
  const [selection, setSelection] = useState<Selection | null>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const { t } = useT();
  const a = t.assistant;

  // Región seleccionada en la gráfica de Pareto: llega por la URL (?runId&riskMin&riskMax)
  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    const runId = q.get('runId');
    const riskMin = Number(q.get('riskMin'));
    const riskMax = Number(q.get('riskMax'));
    if (runId && Number.isFinite(riskMin) && Number.isFinite(riskMax)) {
      setSelection({ runId, riskMin, riskMax });
      setMessage(a.regionPrompt);
    }
  }, [a.regionPrompt]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [chat, loading]);

  async function send() {
    const text = message.trim();
    if (!text || loading) return;
    setChat((c) => [...c, { role: 'user', content: text }]);
    setMessage('');
    setLoading(true);
    try {
      const res = await fetch('/api/assistant', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message: text, selection: selection ?? undefined }),
      });
      if (res.status === 503) throw new Error(a.unavailable);
      if (!res.ok) throw new Error(a.error);
      const { answer } = await res.json();
      setChat((c) => [...c, { role: 'assistant', content: answer }]);
    } catch (e) {
      setChat((c) => [...c, { role: 'error', content: e instanceof Error ? e.message : a.error }]);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="mx-auto max-w-3xl">
      <PageIntro eyebrow={a.eyebrow} title={a.title} description={a.description} />

      {selection && (
        <p className="mb-3 rounded-md border border-primary/30 bg-primary/5 px-3 py-2 text-xs">
          {a.regionBanner}: {(selection.riskMin * 100).toFixed(2)}% – {(selection.riskMax * 100).toFixed(2)}%
        </p>
      )}

      <div className="mb-4 space-y-3">
        {chat.map((m, i) => (
          <Card
            key={i}
            className={
              m.role === 'user'
                ? 'border-border/70 bg-card/70 shadow-none'
                : m.role === 'error'
                  ? 'border-destructive/40 bg-destructive/5 shadow-none'
                  : 'border-primary/20 bg-primary/5 shadow-none'
            }
          >
            <CardContent className="p-4 text-sm leading-relaxed">
              <p className="mb-1 font-medium">{m.role === 'user' ? a.you : a.aiName}</p>
              <p className="whitespace-pre-wrap text-muted-foreground">{m.content}</p>
            </CardContent>
          </Card>
        ))}
        {loading && <p className="text-xs text-muted-foreground">{a.thinking}</p>}
        <div ref={endRef} />
      </div>

      <Card className="border-border/70 bg-card/70 shadow-none">
        <CardContent className="p-4">
          <Textarea
            value={message}
            onChange={(e) => setMessage(e.target.value)}
            placeholder={a.placeholder}
            className="min-h-32 resize-none border-0 bg-transparent p-2 shadow-none focus-visible:ring-0"
          />
          <div className="mt-3 flex items-center justify-between gap-3">
            <span className="text-xs text-muted-foreground">{a.disclaimer}</span>
            <Button onClick={send} disabled={!message.trim() || loading}>
              <Bot data-icon="inline-start" className="mr-2 h-4 w-4" />
              {a.askBtn}
            </Button>
          </div>
        </CardContent>
      </Card>

      <div className="mt-8 grid gap-3 sm:grid-cols-3">
        {a.suggestions.map((prompt) => (
          <button
            key={prompt}
            onClick={() => setMessage(prompt)}
            className="rounded-xl border border-border/70 bg-card/40 p-4 text-left text-xs font-medium transition-colors hover:border-primary/50 hover:bg-primary/5"
          >
            <Sparkles className="mb-3 size-4 text-primary" />
            {prompt}
          </button>
        ))}
      </div>
    </div>
  );
}

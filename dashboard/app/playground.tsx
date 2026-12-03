"use client";

import { FormEvent, KeyboardEvent, useEffect, useRef, useState } from "react";

import { authHeaders, Credentials, errorMessage, failureMessage, gatewayUrl } from "./gateway";

type Meta = {
  provider: string | null;
  model: string | null;
  tier: string | null;
  cache: string | null;
  latencyMs: string | null;
  saved: string | null;
  flags: string[];
  trace: string | null;
};

type Entry =
  | { id: number; kind: "user"; content: string; failed?: boolean }
  | { id: number; kind: "assistant"; content: string; meta: Meta }
  | { id: number; kind: "error"; content: string };

const cachePolicies = [
  { value: "semantic", label: "Semantic cache" },
  { value: "exact", label: "Exact cache only" },
  { value: "bypass", label: "No cache" },
];

function readMeta(headers: Headers): Meta {
  return {
    provider: headers.get("X-Provider-Used"),
    model: headers.get("X-Model-Used"),
    tier: headers.get("X-Route-Tier"),
    cache: headers.get("X-Cache-Status"),
    latencyMs: headers.get("X-Latency-Ms"),
    saved: headers.get("X-Simulated-Cost-Saved"),
    flags: (headers.get("X-Guardrail-Flags") ?? "").split(",").filter(Boolean),
    trace: headers.get("X-Trace-ID"),
  };
}

function Chip({ children, tone = "slate" }: { children: string; tone?: "slate" | "emerald" | "amber" }) {
  const tones = {
    slate: "border-slate-700 text-slate-300",
    emerald: "border-emerald-700 text-emerald-300",
    amber: "border-amber-700 text-amber-300",
  };
  return <span className={`rounded-full border px-2 py-0.5 text-[11px] ${tones[tone]}`}>{children}</span>;
}

function MetaChips({ meta }: { meta: Meta }) {
  const cached = meta.cache?.startsWith("HIT");
  return (
    <div className="mt-3 flex flex-wrap gap-1.5">
      {meta.provider && <Chip>{`${meta.provider} · ${meta.model ?? "?"}`}</Chip>}
      {meta.tier && <Chip>{`tier: ${meta.tier}`}</Chip>}
      {meta.tier === "fallback" && <Chip tone="amber">failover</Chip>}
      {meta.cache && <Chip tone={cached ? "emerald" : "slate"}>{`cache: ${meta.cache}`}</Chip>}
      {meta.latencyMs && <Chip>{`${Number(meta.latencyMs).toFixed(0)} ms`}</Chip>}
      {cached && meta.saved && <Chip tone="emerald">{`saved $${Number(meta.saved).toFixed(6)}`}</Chip>}
      {meta.flags.map((flag) => (
        <Chip key={flag} tone="amber">
          {flag}
        </Chip>
      ))}
    </div>
  );
}

export default function Playground({ credentials }: { credentials: Credentials }) {
  const [entries, setEntries] = useState<Entry[]>([]);
  const [input, setInput] = useState("");
  const [model, setModel] = useState("auto");
  const [cachePolicy, setCachePolicy] = useState("semantic");
  const [sending, setSending] = useState(false);
  const nextId = useRef(0);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    end.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [entries, sending]);

  async function send(event?: FormEvent<HTMLFormElement>) {
    event?.preventDefault();
    const text = input.trim();
    if (!text || sending) return;
    const userEntry: Entry = { id: nextId.current++, kind: "user", content: text };
    const history = [...entries, userEntry]
      .filter((entry) => entry.kind !== "error" && !(entry.kind === "user" && entry.failed))
      .map((entry) => ({ role: entry.kind, content: entry.content }));
    setEntries((current) => [...current, userEntry]);
    setInput("");
    setSending(true);
    try {
      const response = await fetch(`${gatewayUrl}/v1/chat/completions`, {
        method: "POST",
        headers: {
          ...authHeaders(credentials),
          "Content-Type": "application/json",
          "X-Cache-Policy": cachePolicy,
        },
        body: JSON.stringify({ model: model.trim() || "auto", messages: history }),
        cache: "no-store",
      });
      if (!response.ok) throw new Error(await errorMessage(response));
      const body = (await response.json()) as {
        choices?: { message?: { content?: string | null } }[];
      };
      const content = body.choices?.[0]?.message?.content ?? "";
      setEntries((current) => [
        ...current,
        {
          id: nextId.current++,
          kind: "assistant",
          content: content || "(empty response)",
          meta: readMeta(response.headers),
        },
      ]);
    } catch (reason) {
      setEntries((current) => [
        ...current.map((entry) =>
          entry.id === userEntry.id && entry.kind === "user" ? { ...entry, failed: true } : entry,
        ),
        { id: nextId.current++, kind: "error", content: failureMessage(reason) },
      ]);
    } finally {
      setSending(false);
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      void send();
    }
  }

  return (
    <section aria-label="Chat playground" className="mt-8">
      <div className="flex flex-wrap items-end gap-3">
        <label className="text-xs text-slate-400">
          Model
          <input
            value={model}
            onChange={(event) => setModel(event.target.value)}
            placeholder="auto"
            className="mt-1 block w-64 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
          />
        </label>
        <label className="text-xs text-slate-400">
          Cache
          <select
            value={cachePolicy}
            onChange={(event) => setCachePolicy(event.target.value)}
            className="mt-1 block rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
          >
            {cachePolicies.map((policy) => (
              <option key={policy.value} value={policy.value}>
                {policy.label}
              </option>
            ))}
          </select>
        </label>
        <button
          type="button"
          onClick={() => setEntries([])}
          disabled={sending || entries.length === 0}
          className="rounded-lg border border-slate-700 px-4 py-2 text-sm text-slate-300 disabled:opacity-40"
        >
          New conversation
        </button>
      </div>
      <p className="mt-2 text-xs text-slate-500">
        “auto” routes by complexity; you can also enter a model configured in a gateway tier. Prompts
        pass through the gateway’s guardrails, which are best-effort; don’t send sensitive data.
      </p>

      <div
        aria-live="polite"
        className="mt-6 h-[28rem] overflow-y-auto rounded-2xl border border-slate-700/70 bg-slate-900/60 p-4"
      >
        {entries.length === 0 && !sending && (
          <p className="text-sm text-slate-500">
            Send a message to see the answer with its provider, cache status, latency and guardrail
            flags.
          </p>
        )}
        <ol className="space-y-4">
          {entries.map((entry) => (
            <li
              key={entry.id}
              className={entry.kind === "user" ? "flex justify-end" : "flex justify-start"}
            >
              <div
                className={
                  entry.kind === "user"
                    ? `max-w-[80%] whitespace-pre-wrap rounded-2xl bg-emerald-500/15 px-4 py-3 text-sm text-emerald-50 ${entry.failed ? "opacity-60" : ""}`
                    : entry.kind === "error"
                      ? "max-w-[80%] rounded-2xl bg-red-950 px-4 py-3 text-sm text-red-200"
                      : "max-w-[80%] whitespace-pre-wrap rounded-2xl bg-slate-800 px-4 py-3 text-sm text-slate-100"
                }
              >
                {entry.kind === "error" && <span className="sr-only">Error: </span>}
                {entry.content}
                {entry.kind === "assistant" && <MetaChips meta={entry.meta} />}
              </div>
            </li>
          ))}
          {sending && (
            <li className="text-sm text-slate-400">
              Waiting for the gateway… the first request after the server sleeps can take a minute.
            </li>
          )}
        </ol>
        <div ref={end} />
      </div>

      <form onSubmit={send} className="mt-4 flex items-end gap-3">
        <label className="sr-only" htmlFor="prompt">
          Message
        </label>
        <textarea
          id="prompt"
          rows={3}
          value={input}
          onChange={(event) => setInput(event.target.value)}
          onKeyDown={onKeyDown}
          placeholder="Ask something… (Enter to send, Shift+Enter for a new line)"
          className="flex-1 resize-y rounded-xl border border-slate-700 bg-slate-900 px-4 py-3 text-sm text-white"
        />
        <button
          disabled={sending || !input.trim()}
          className="rounded-lg bg-emerald-400 px-5 py-3 text-sm font-semibold text-slate-950 disabled:opacity-50"
        >
          {sending ? "Sending…" : "Send"}
        </button>
      </form>
    </section>
  );
}

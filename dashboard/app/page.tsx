"use client";

import { FormEvent, useState } from "react";

type Summary = {
  tenant_id: string;
  total_requests: number;
  error_requests: number;
  failover_count: number;
  cache: { hit_rate: number; hit_exact: number; hit_semantic: number; miss: number };
  cost: { simulated_cost_saved_usd: number; benchmark_model: string };
  latency: { p50_ms: number | null; p95_ms: number | null };
  guardrails: { blocked: number; masked: number; flagged: number };
  providers: Record<string, { requests: number; errors: number }>;
  evals: {
    latest_run_id: string | null;
    latest_scores: Record<string, number | null>;
    regression_detected: boolean;
  };
};

const gatewayUrl = (process.env.NEXT_PUBLIC_GATEWAY_URL ?? "http://127.0.0.1:8000").replace(
  /\/$/,
  "",
);

function Card({ label, value, note }: { label: string; value: string; note: string }) {
  return (
    <article className="rounded-2xl border border-slate-700/70 bg-slate-900 p-5">
      <p className="text-sm text-slate-400">{label}</p>
      <p className="mt-3 text-3xl font-semibold tracking-tight text-white">{value}</p>
      <p className="mt-2 text-xs text-slate-400">{note}</p>
    </article>
  );
}

function milliseconds(value: number | null): string {
  return value == null ? "—" : `${value.toFixed(1)} ms`;
}

export default function Dashboard() {
  const [key, setKey] = useState("");
  const [tenant, setTenant] = useState("");
  const [summary, setSummary] = useState<Summary | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function refresh(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setLoading(true);
    setSummary(null);
    try {
      const headers: Record<string, string> = {};
      if (key) headers.Authorization = `Bearer ${key}`;
      if (tenant) headers["X-Tenant-ID"] = tenant;
      const response = await fetch(`${gatewayUrl}/v1/metrics/summary`, {
        headers,
        cache: "no-store",
      });
      if (!response.ok) {
        const body = await response.json().catch(() => null);
        throw new Error(body?.error?.message ?? `Gateway returned HTTP ${response.status}`);
      }
      setSummary((await response.json()) as Summary);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not reach gateway.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="mx-auto max-w-7xl px-6 py-10 md:px-10">
      <header className="flex flex-wrap items-end justify-between gap-6">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.3em] text-emerald-400">
            TrellisLLM
          </p>
          <h1 className="mt-2 text-3xl font-semibold text-white">Gateway overview</h1>
          <p className="mt-2 text-sm text-slate-400">Last 24 hours · {gatewayUrl}</p>
        </div>
        <span className="rounded-full border border-emerald-700 px-3 py-1 text-xs text-emerald-300">
          Local-first observability
        </span>
      </header>

      <form onSubmit={refresh} className="mt-8 flex flex-wrap items-end gap-3">
        <label className="text-xs text-slate-400">
          Tenant ID (optional)
          <input
            value={tenant}
            onChange={(event) => setTenant(event.target.value)}
            className="mt-1 block w-48 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
          />
        </label>
        <label className="text-xs text-slate-400">
          Gateway key
          <input
            type="password"
            autoComplete="off"
            value={key}
            onChange={(event) => setKey(event.target.value)}
            className="mt-1 block w-56 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
          />
        </label>
        <button
          disabled={loading}
          className="rounded-lg bg-emerald-400 px-5 py-2 text-sm font-semibold text-slate-950 disabled:opacity-50"
        >
          {loading ? "Loading…" : "Load metrics"}
        </button>
      </form>
      <p className="mt-3 text-xs text-slate-500">The key stays in this page’s memory.</p>
      {error && <p role="alert" className="mt-6 rounded-lg bg-red-950 p-4 text-red-200">{error}</p>}
      {!summary && !error && (
        <p className="mt-12 text-slate-400">Enter your credentials and load metrics.</p>
      )}
      {summary && (
        <>
          <section className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Card label="Requests" value={summary.total_requests.toLocaleString()} note={`${summary.error_requests} errors`} />
            <Card label="Cache hit rate" value={`${(summary.cache.hit_rate * 100).toFixed(1)}%`} note={`${summary.cache.hit_exact} exact · ${summary.cache.hit_semantic} semantic`} />
            <Card label="Simulated savings" value={`$${summary.cost.simulated_cost_saved_usd.toFixed(4)}`} note={`Benchmark: ${summary.cost.benchmark_model}; not actual billing`} />
            <Card label="P95 latency" value={milliseconds(summary.latency.p95_ms)} note={`P50 ${milliseconds(summary.latency.p50_ms)}`} />
          </section>
          <section className="mt-6 grid gap-4 md:grid-cols-3">
            <Card label="Guardrail blocks" value={`${summary.guardrails.blocked}`} note={`${summary.guardrails.masked} masked · ${summary.guardrails.flagged} flagged`} />
            <Card label="Provider failovers" value={`${summary.failover_count}`} note={Object.entries(summary.providers).map(([name, value]) => `${name}: ${value.requests}`).join(" · ") || "No provider traffic"} />
            <Card label="Evaluation" value={summary.evals.latest_run_id ? (summary.evals.regression_detected ? "Regression" : "No regression") : "No runs"} note={Object.entries(summary.evals.latest_scores).filter(([, value]) => value != null).map(([name, value]) => `${name.replaceAll("_", " ")}: ${value?.toFixed(2)}`).join(" · ") || "Run an evaluation to see scores"} />
          </section>
        </>
      )}
    </main>
  );
}

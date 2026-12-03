"use client";

import { useState } from "react";

import { authHeaders, Credentials, errorMessage, failureMessage, gatewayUrl } from "./gateway";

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

export default function Metrics({ credentials }: { credentials: Credentials }) {
  const [summary, setSummary] = useState<Summary | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function refresh() {
    setError("");
    setLoading(true);
    setSummary(null);
    try {
      const response = await fetch(`${gatewayUrl}/v1/metrics/summary`, {
        headers: authHeaders(credentials),
        cache: "no-store",
      });
      if (!response.ok) throw new Error(await errorMessage(response));
      setSummary((await response.json()) as Summary);
    } catch (reason) {
      setError(failureMessage(reason));
    } finally {
      setLoading(false);
    }
  }

  return (
    <section aria-label="Metrics" className="mt-8">
      <div className="flex flex-wrap items-center gap-4">
        <button
          type="button"
          onClick={() => void refresh()}
          disabled={loading}
          className="rounded-lg bg-emerald-400 px-5 py-2 text-sm font-semibold text-slate-950 disabled:opacity-50"
        >
          {loading ? "Loading…" : summary ? "Refresh metrics" : "Load metrics"}
        </button>
        <p className="text-sm text-slate-400">Last 24 hours for your tenant.</p>
      </div>
      {error && <p role="alert" className="mt-6 rounded-lg bg-red-950 p-4 text-red-200">{error}</p>}
      {!summary && !error && !loading && (
        <p className="mt-12 text-slate-400">Enter your gateway key and load metrics.</p>
      )}
      {summary && (
        <>
          <div className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Card label="Requests" value={summary.total_requests.toLocaleString()} note={`${summary.error_requests} errors`} />
            <Card label="Cache hit rate" value={`${(summary.cache.hit_rate * 100).toFixed(1)}%`} note={`${summary.cache.hit_exact} exact · ${summary.cache.hit_semantic} semantic`} />
            <Card label="Simulated savings" value={`$${summary.cost.simulated_cost_saved_usd.toFixed(4)}`} note={`Benchmark: ${summary.cost.benchmark_model}; not actual billing`} />
            <Card label="P95 latency" value={milliseconds(summary.latency.p95_ms)} note={`P50 ${milliseconds(summary.latency.p50_ms)}`} />
          </div>
          <div className="mt-6 grid gap-4 md:grid-cols-3">
            <Card label="Guardrail blocks" value={`${summary.guardrails.blocked}`} note={`${summary.guardrails.masked} masked · ${summary.guardrails.flagged} flagged`} />
            <Card label="Provider failovers" value={`${summary.failover_count}`} note={Object.entries(summary.providers).map(([name, value]) => `${name}: ${value.requests}`).join(" · ") || "No provider traffic"} />
            <Card label="Evaluation" value={summary.evals.latest_run_id ? (summary.evals.regression_detected ? "Regression" : "No regression") : "No runs"} note={Object.entries(summary.evals.latest_scores).filter(([, value]) => value != null).map(([name, value]) => `${name.replaceAll("_", " ")}: ${value?.toFixed(2)}`).join(" · ") || "Run an evaluation to see scores"} />
          </div>
        </>
      )}
    </section>
  );
}

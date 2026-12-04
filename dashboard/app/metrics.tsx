"use client";

import { type ReactNode, useCallback, useEffect, useState } from "react";

import { KeyActions } from "./access";

import { authHeaders, Credentials, errorMessage, failureMessage, gatewayUrl } from "./gateway";
import { KeyIcon, RefreshIcon } from "./icons";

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

function duration(value: number | null): string {
  if (value == null) return "—";
  return value < 1000 ? `${value.toFixed(0)} ms` : `${(value / 1000).toFixed(2)} s`;
}

function Stat({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="rounded-2xl border border-zinc-200 p-5 dark:border-zinc-800">
      <p className="text-sm text-zinc-500">{label}</p>
      <p className="mt-2 text-3xl font-semibold tracking-tight">{value}</p>
      {note && <p className="mt-1.5 text-xs text-zinc-500">{note}</p>}
    </div>
  );
}

function Panel({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="rounded-2xl border border-zinc-200 p-5 dark:border-zinc-800">
      <h2 className="text-sm font-medium text-zinc-500">{title}</h2>
      <div className="mt-4">{children}</div>
    </section>
  );
}

function Bar({ label, value, total, detail }: { label: string; value: number; total: number; detail?: string }) {
  const share = total > 0 ? (value / total) * 100 : 0;
  return (
    <div>
      <div className="flex items-baseline justify-between text-sm">
        <span className="font-medium capitalize">{label}</span>
        <span className="text-zinc-500">
          {value.toLocaleString()}
          {detail ? ` · ${detail}` : ""}
        </span>
      </div>
      <div className="mt-1.5 h-2 overflow-hidden rounded-full bg-zinc-100 dark:bg-zinc-800">
        <div className="h-full rounded-full bg-linear-to-r from-blue-600 to-teal-400" style={{ width: `${share}%` }} />
      </div>
    </div>
  );
}

export default function Metrics({
  credentials,
  active,
  onOpenSettings,
  onStartDemo,
  headerExtras,
}: {
  credentials: Credentials;
  active: boolean;
  onOpenSettings: () => void;
  onStartDemo: () => boolean;
  headerExtras?: ReactNode;
}) {
  const [summary, setSummary] = useState<Summary | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [updated, setUpdated] = useState<Date | null>(null);

  const refresh = useCallback(async () => {
    setError("");
    setLoading(true);
    try {
      const response = await fetch(`${gatewayUrl}/v1/metrics/summary`, {
        headers: authHeaders(credentials),
        cache: "no-store",
      });
      if (!response.ok) throw new Error(await errorMessage(response));
      setSummary((await response.json()) as Summary);
      setUpdated(new Date());
    } catch (reason) {
      setError(failureMessage(reason));
    } finally {
      setLoading(false);
    }
  }, [credentials]);

  // A different key can mean a different tenant, so drop metrics loaded for the previous one.
  useEffect(() => {
    setSummary(null);
    setError("");
    setUpdated(null);
  }, [credentials.key, credentials.tenant]);

  useEffect(() => {
    if (active && credentials.key && !summary && !loading && !error) void refresh();
  }, [active, credentials.key, summary, loading, error, refresh]);

  const providers = summary ? Object.entries(summary.providers) : [];
  const providerTotal = providers.reduce((sum, [, value]) => sum + value.requests, 0);
  const cacheTotal = summary
    ? summary.cache.hit_exact + summary.cache.hit_semantic + summary.cache.miss
    : 0;
  const scores = summary
    ? Object.entries(summary.evals.latest_scores).filter(
        (item): item is [string, number] => item[1] != null,
      )
    : [];

  return (
    <div className="flex h-full flex-col">
      <header className="flex items-center gap-3 border-b border-zinc-200 px-4 py-3 md:px-6 dark:border-zinc-800">
        <h1 className="mr-auto text-base font-semibold">Metrics</h1>
        {updated && <span className="hidden text-xs text-zinc-500 sm:inline">Updated {updated.toLocaleTimeString()}</span>}
        <button
          type="button"
          onClick={() => void refresh()}
          disabled={loading || !credentials.key}
          className="flex items-center gap-1.5 rounded-lg border border-zinc-200 px-2.5 py-1.5 text-sm hover:bg-zinc-50 disabled:opacity-40 dark:border-zinc-800 dark:hover:bg-zinc-900"
        >
          <RefreshIcon width={15} height={15} className={loading ? "animate-spin" : ""} />
          {loading ? "Loading" : "Refresh"}
        </button>
        {headerExtras}
      </header>

      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-6xl px-4 py-6 md:px-6">
          <p className="text-sm text-zinc-500">
            Last 24 hours{summary ? ` · tenant ${summary.tenant_id}` : ""}
          </p>

          {!credentials.key && (
            <div className="mt-6 flex flex-col items-center rounded-2xl border border-dashed border-zinc-300 px-6 py-14 text-center dark:border-zinc-700">
              <KeyIcon width={22} height={22} className="text-zinc-400" />
              <p className="mt-3 font-medium">Add your gateway key to see metrics</p>
              <p className="mt-1 text-sm text-zinc-500">Or try the live demo to see the shared demo tenant’s metrics.</p>
              <div className="mt-5">
                <KeyActions onOpenSettings={onOpenSettings} onStartDemo={onStartDemo} align="center" />
              </div>
            </div>
          )}

          {error && (
            <p role="alert" className="mt-6 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800 dark:border-red-500/20 dark:bg-red-500/10 dark:text-red-300">
              {error}
            </p>
          )}

          {loading && !summary && (
            <div className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4" aria-hidden="true">
              {[0, 1, 2, 3].map((item) => (
                <div key={item} className="h-28 animate-pulse rounded-2xl bg-zinc-100 dark:bg-zinc-900" />
              ))}
            </div>
          )}

          {summary && (
            <>
              <div className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                <Stat
                  label="Requests"
                  value={summary.total_requests.toLocaleString()}
                  note={`${summary.error_requests.toLocaleString()} errors (includes blocked prompts)`}
                />
                <Stat
                  label="Cache hit rate"
                  value={`${(summary.cache.hit_rate * 100).toFixed(1)}%`}
                  note={`${summary.cache.hit_exact} exact · ${summary.cache.hit_semantic} semantic`}
                />
                <Stat
                  label="Simulated savings"
                  value={`$${summary.cost.simulated_cost_saved_usd.toFixed(4)}`}
                  note={`vs ${summary.cost.benchmark_model} pricing · not real billing`}
                />
                <Stat
                  label="Latency (p95)"
                  value={duration(summary.latency.p95_ms)}
                  note={`Median ${duration(summary.latency.p50_ms)}`}
                />
              </div>

              <div className="mt-4 grid gap-4 lg:grid-cols-3">
                <Panel title="Providers">
                  {providers.length === 0 ? (
                    <p className="text-sm text-zinc-500">No provider traffic yet.</p>
                  ) : (
                    <div className="space-y-4">
                      {providers.map(([name, value]) => (
                        <Bar
                          key={name}
                          label={name}
                          value={value.requests}
                          total={providerTotal}
                          detail={value.errors ? `${value.errors} errors` : undefined}
                        />
                      ))}
                      <p className="text-xs text-zinc-500">
                        {summary.failover_count} failover{summary.failover_count === 1 ? "" : "s"} to the backup provider
                      </p>
                    </div>
                  )}
                </Panel>

                <Panel title="Cache">
                  <div className="space-y-4">
                    <Bar label="Exact hits" value={summary.cache.hit_exact} total={cacheTotal} />
                    <Bar label="Semantic hits" value={summary.cache.hit_semantic} total={cacheTotal} />
                    <Bar label="Misses" value={summary.cache.miss} total={cacheTotal} />
                  </div>
                </Panel>

                <Panel title="Guardrails">
                  <dl className="grid grid-cols-3 gap-3 text-center">
                    {[
                      ["Blocked", summary.guardrails.blocked],
                      ["Masked", summary.guardrails.masked],
                      ["Flagged", summary.guardrails.flagged],
                    ].map(([label, value]) => (
                      <div key={label} className="rounded-xl bg-zinc-50 py-3 dark:bg-zinc-900">
                        <dd className="text-2xl font-semibold">{value}</dd>
                        <dt className="mt-0.5 text-xs text-zinc-500">{label}</dt>
                      </div>
                    ))}
                  </dl>
                </Panel>
              </div>

              <div className="mt-4">
                <Panel title="Latest evaluation">
                  {!summary.evals.latest_run_id ? (
                    <p className="text-sm text-zinc-500">No evaluation runs yet.</p>
                  ) : (
                    <div className="flex flex-wrap items-center gap-x-8 gap-y-4">
                      <span
                        className={`rounded-md px-2.5 py-1 text-sm font-medium ${
                          summary.evals.regression_detected
                            ? "bg-red-50 text-red-700 dark:bg-red-500/10 dark:text-red-400"
                            : "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-400"
                        }`}
                      >
                        {summary.evals.regression_detected ? "Regression detected" : "No regression"}
                      </span>
                      {scores.map(([name, value]) => (
                        <div key={name}>
                          <p className="text-xs capitalize text-zinc-500">{name.replaceAll("_", " ")}</p>
                          <p className="text-xl font-semibold">{value.toFixed(2)}</p>
                        </div>
                      ))}
                    </div>
                  )}
                </Panel>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

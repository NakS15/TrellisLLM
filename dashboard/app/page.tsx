"use client";

import { useState } from "react";

import { gatewayUrl } from "./gateway";
import Metrics from "./metrics";
import Playground from "./playground";

const tabs = [
  { id: "playground", label: "Playground" },
  { id: "metrics", label: "Metrics" },
] as const;

type Tab = (typeof tabs)[number]["id"];

export default function Dashboard() {
  const [key, setKey] = useState("");
  const [tenant, setTenant] = useState("");
  const [tab, setTab] = useState<Tab>("playground");
  const credentials = { key, tenant };

  return (
    <main className="mx-auto max-w-7xl px-6 py-10 md:px-10">
      <header className="flex flex-wrap items-end justify-between gap-6">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.3em] text-emerald-400">
            TrellisLLM
          </p>
          <h1 className="mt-2 text-3xl font-semibold text-white">Gateway console</h1>
          <p className="mt-2 text-sm text-slate-400">{gatewayUrl}</p>
        </div>
        <span className="rounded-full border border-emerald-700 px-3 py-1 text-xs text-emerald-300">
          Free-tier LLM gateway
        </span>
      </header>

      <div className="mt-8 flex flex-wrap items-end gap-3">
        <label className="text-xs text-slate-400">
          Gateway key
          <input
            type="password"
            autoComplete="off"
            value={key}
            onChange={(event) => setKey(event.target.value)}
            className="mt-1 block w-72 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
          />
        </label>
        <label className="text-xs text-slate-400">
          Tenant ID (optional)
          <input
            value={tenant}
            onChange={(event) => setTenant(event.target.value)}
            className="mt-1 block w-48 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
          />
        </label>
      </div>
      <p className="mt-2 text-xs text-slate-500">
        The key stays in this page’s memory and is cleared on reload.
      </p>

      <div role="tablist" aria-label="Console sections" className="mt-8 flex gap-2 border-b border-slate-800">
        {tabs.map((item) => (
          <button
            key={item.id}
            id={`tab-${item.id}`}
            role="tab"
            type="button"
            aria-selected={tab === item.id}
            aria-controls={`panel-${item.id}`}
            onClick={() => setTab(item.id)}
            className={`-mb-px border-b-2 px-4 py-2 text-sm ${
              tab === item.id
                ? "border-emerald-400 text-white"
                : "border-transparent text-slate-400 hover:text-slate-200"
            }`}
          >
            {item.label}
          </button>
        ))}
      </div>

      {/* Both panels stay mounted so switching tabs keeps the conversation and metrics. */}
      <div id="panel-playground" role="tabpanel" aria-labelledby="tab-playground" hidden={tab !== "playground"}>
        <Playground credentials={credentials} />
      </div>
      <div id="panel-metrics" role="tabpanel" aria-labelledby="tab-metrics" hidden={tab !== "metrics"}>
        <Metrics credentials={credentials} />
      </div>
    </main>
  );
}

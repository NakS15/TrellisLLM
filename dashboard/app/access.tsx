"use client";

import { useState } from "react";

import { repoUrl } from "./gateway";
import { BeakerIcon, GitHubIcon } from "./icons";

export const DEMO_LABEL = "Demo key (rate limited)";

/** "Open settings" and "Try Live Demo" actions for screens that need a gateway key. */
export function KeyActions({
  onOpenSettings,
  onStartDemo,
  align = "start",
}: {
  onOpenSettings: () => void;
  onStartDemo: () => boolean;
  align?: "start" | "center";
}) {
  const [notConfigured, setNotConfigured] = useState(false);
  return (
    <div className={`flex flex-col gap-3 ${align === "center" ? "items-center" : "items-start"}`}>
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={onOpenSettings}
          className="rounded-lg bg-linear-to-br from-blue-600 to-teal-500 px-4 py-2 text-sm font-medium text-white hover:from-blue-700 hover:to-teal-600"
        >
          Open settings
        </button>
        <button
          type="button"
          onClick={() => setNotConfigured(!onStartDemo())}
          className="flex items-center gap-1.5 rounded-lg border border-zinc-300 px-4 py-2 text-sm font-medium hover:bg-zinc-50 dark:border-zinc-700 dark:hover:bg-zinc-900"
        >
          <BeakerIcon width={16} height={16} /> Try Live Demo
        </button>
      </div>
      {notConfigured && <DemoSetupHelp />}
    </div>
  );
}

export function DemoSetupHelp() {
  return (
    <div
      role="status"
      className="max-w-xl rounded-xl border border-zinc-200 bg-zinc-50 px-4 py-3 text-left text-sm text-zinc-600 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-400"
    >
      <p className="font-medium text-zinc-900 dark:text-zinc-100">The live demo isn’t configured yet.</p>
      <ol className="mt-2 list-decimal space-y-1 pl-5">
        <li>
          On the API, add a separate tenant for the demo to <code className="font-mono text-xs">TENANT_API_KEYS</code>
          , limit it with <code className="font-mono text-xs">TENANT_RATE_LIMITS</code>, and disable its evaluations with{" "}
          <code className="font-mono text-xs">EVAL_DISABLED_TENANTS</code>.
        </li>
        <li>
          On the dashboard host, set <code className="font-mono text-xs">NEXT_PUBLIC_DEMO_GATEWAY_KEY</code> to that
          demo key and redeploy.
        </li>
      </ol>
      <p className="mt-2 text-xs">The demo key is public once deployed; never use a real tenant’s key.</p>
    </div>
  );
}

export function DemoBadge({ compact = false }: { compact?: boolean }) {
  return (
    <span
      title="You’re using the shared public demo key. It has a low rate limit and evaluations are disabled."
      className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2 py-0.5 text-xs font-medium whitespace-nowrap text-amber-700 ring-1 ring-amber-200 dark:bg-amber-500/10 dark:text-amber-300 dark:ring-amber-500/20"
    >
      <BeakerIcon width={12} height={12} />
      {compact ? "Demo" : DEMO_LABEL}
    </span>
  );
}

export function GitHubLink() {
  return (
    <a
      href={repoUrl}
      target="_blank"
      rel="noopener noreferrer"
      aria-label="View source on GitHub"
      title="View source on GitHub"
      className="rounded-lg p-1.5 text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900 dark:hover:bg-zinc-800 dark:hover:text-zinc-100"
    >
      <GitHubIcon />
    </a>
  );
}


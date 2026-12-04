"use client";

import { type ReactNode, useState } from "react";

import { DemoBadge, DemoSetupHelp } from "./access";

import { authHeaders, Credentials, errorMessage, failureMessage, gatewayUrl } from "./gateway";
import { BeakerIcon, EyeIcon, EyeOffIcon, MonitorIcon, MoonIcon, SunIcon } from "./icons";
import type { ThemePreference } from "./preferences";

const themes: { value: ThemePreference; label: string; Icon: typeof SunIcon }[] = [
  { value: "system", label: "System", Icon: MonitorIcon },
  { value: "light", label: "Light", Icon: SunIcon },
  { value: "dark", label: "Dark", Icon: MoonIcon },
];

function Section({ title, description, children }: { title: string; description: string; children: React.ReactNode }) {
  return (
    <section className="grid gap-4 border-b border-zinc-200 py-8 first:pt-2 last:border-0 md:grid-cols-[220px_1fr] dark:border-zinc-800">
      <div>
        <h2 className="font-medium">{title}</h2>
        <p className="mt-1 text-sm text-zinc-500">{description}</p>
      </div>
      <div className="space-y-4">{children}</div>
    </section>
  );
}

const inputClass =
  "w-full rounded-lg border border-zinc-200 bg-transparent px-3 py-2 text-sm outline-none focus:border-zinc-400 dark:border-zinc-800 dark:focus:border-zinc-600";

export default function Settings({
  credentials,
  onCredentials,
  remember,
  onRemember,
  theme,
  onTheme,
  demo,
  onStartDemo,
  headerExtras,
}: {
  credentials: Credentials;
  onCredentials: (value: Credentials) => void;
  remember: boolean;
  onRemember: (value: boolean) => void;
  theme: ThemePreference;
  onTheme: (value: ThemePreference) => void;
  demo: boolean;
  onStartDemo: () => boolean;
  headerExtras?: ReactNode;
}) {
  const [show, setShow] = useState(false);
  const [demoHelp, setDemoHelp] = useState(false);
  const [status, setStatus] = useState<{ ok: boolean; text: string } | null>(null);
  const [verifying, setVerifying] = useState(false);

  async function verify() {
    setVerifying(true);
    setStatus(null);
    try {
      const response = await fetch(`${gatewayUrl}/v1/metrics/summary`, {
        headers: authHeaders(credentials),
        cache: "no-store",
      });
      if (!response.ok) throw new Error(await errorMessage(response));
      const body = (await response.json()) as { tenant_id?: string };
      setStatus({ ok: true, text: `Connected as tenant “${body.tenant_id ?? "unknown"}”.` });
    } catch (reason) {
      setStatus({ ok: false, text: failureMessage(reason) });
    } finally {
      setVerifying(false);
    }
  }

  return (
    <div className="flex h-full flex-col">
      <header className="flex items-center gap-3 border-b border-zinc-200 px-4 py-3 md:px-6 dark:border-zinc-800">
        <h1 className="mr-auto text-base font-semibold">Settings</h1>
        {headerExtras}
      </header>
      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-4xl px-4 py-6 md:px-6">
          <Section
            title="Gateway access"
            description="Your TrellisLLM tenant key. Provider keys (Groq, Gemini, OpenRouter) stay on the server and are never entered here."
          >
            {demo && (
              <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900 dark:border-amber-500/20 dark:bg-amber-500/10 dark:text-amber-200">
                <DemoBadge />
                <p className="mt-2">
                  You’re using the shared public demo key. It has a low rate limit, evaluations are disabled, and it’s
                  never saved. Paste your own key below to replace it.
                </p>
              </div>
            )}
            <label className="block text-sm">
              <span className="font-medium">Gateway key</span>
              <div className="mt-1.5 flex gap-2">
                <input
                  type={show ? "text" : "password"}
                  autoComplete="off"
                  spellCheck={false}
                  value={credentials.key}
                  onChange={(event) => {
                    setStatus(null);
                    onCredentials({ ...credentials, key: event.target.value.trim() });
                  }}
                  placeholder="Paste your tenant key"
                  className={`${inputClass} font-mono`}
                />
                <button
                  type="button"
                  onClick={() => setShow((value) => !value)}
                  aria-label={show ? "Hide key" : "Show key"}
                  className="rounded-lg border border-zinc-200 px-3 text-zinc-500 hover:bg-zinc-50 dark:border-zinc-800 dark:hover:bg-zinc-900"
                >
                  {show ? <EyeOffIcon /> : <EyeIcon />}
                </button>
              </div>
            </label>
            <label className="block text-sm">
              <span className="font-medium">Tenant ID</span>
              <span className="ml-2 text-zinc-500">optional; the key already identifies your tenant</span>
              <input
                value={credentials.tenant}
                onChange={(event) => {
                  setStatus(null);
                  onCredentials({ ...credentials, tenant: event.target.value.trim() });
                }}
                placeholder="team-a"
                className={`${inputClass} mt-1.5`}
              />
            </label>
            <label className="flex items-start gap-3 text-sm">
              <input
                type="checkbox"
                checked={remember}
                onChange={(event) => onRemember(event.target.checked)}
                className="mt-0.5 size-4 accent-blue-600"
              />
              <span>
                <span className="font-medium">Remember in this tab</span>
                <span className="block text-zinc-500">
                  Keeps the key after a reload until you close the tab (sessionStorage). Off by default; leave
                  it off on shared computers. The demo key is never saved.
                </span>
              </span>
            </label>
            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                onClick={() => void verify()}
                disabled={verifying || !credentials.key}
                className="rounded-lg bg-linear-to-br from-blue-600 to-teal-500 text-white hover:from-blue-700 hover:to-teal-600 px-4 py-2 text-sm font-medium disabled:opacity-50"
              >
                {verifying ? "Checking…" : "Verify key"}
              </button>
              {credentials.key && (
                <button
                  type="button"
                  onClick={() => {
                    setStatus(null);
                    onCredentials({ key: "", tenant: "" });
                  }}
                  className="rounded-lg border border-zinc-200 px-4 py-2 text-sm hover:bg-zinc-50 dark:border-zinc-800 dark:hover:bg-zinc-900"
                >
                  Clear
                </button>
              )}
              {!demo && (
                <button
                  type="button"
                  onClick={() => {
                    setStatus(null);
                    setDemoHelp(!onStartDemo());
                  }}
                  className="flex items-center gap-1.5 rounded-lg border border-zinc-200 px-4 py-2 text-sm hover:bg-zinc-50 dark:border-zinc-800 dark:hover:bg-zinc-900"
                >
                  <BeakerIcon width={16} height={16} /> Try Live Demo
                </button>
              )}
            </div>
            {demoHelp && !demo && <DemoSetupHelp />}
            {status && (
              <p
                role="status"
                className={`rounded-lg px-3 py-2 text-sm ${
                  status.ok
                    ? "bg-emerald-50 text-emerald-800 dark:bg-emerald-500/10 dark:text-emerald-300"
                    : "bg-red-50 text-red-800 dark:bg-red-500/10 dark:text-red-300"
                }`}
              >
                {status.text}
              </p>
            )}
          </Section>

          <Section title="Appearance" description="System follows your device's light or dark setting.">
            <div role="radiogroup" aria-label="Theme" className="inline-flex rounded-xl border border-zinc-200 p-1 dark:border-zinc-800">
              {themes.map(({ value, label, Icon }) => (
                <button
                  key={value}
                  type="button"
                  role="radio"
                  aria-checked={theme === value}
                  onClick={() => onTheme(value)}
                  className={`flex items-center gap-2 rounded-lg px-3 py-1.5 text-sm ${
                    theme === value
                      ? "bg-zinc-900 text-white dark:bg-zinc-100 dark:text-zinc-900"
                      : "text-zinc-600 hover:bg-zinc-50 dark:text-zinc-400 dark:hover:bg-zinc-900"
                  }`}
                >
                  <Icon width={15} height={15} /> {label}
                </button>
              ))}
            </div>
          </Section>

          <Section title="Gateway" description="Set at build time with NEXT_PUBLIC_GATEWAY_URL.">
            <p className="break-all rounded-lg bg-zinc-50 px-3 py-2 font-mono text-sm dark:bg-zinc-900">{gatewayUrl}</p>
          </Section>
        </div>
      </div>
    </div>
  );
}

"use client";

import { useEffect, useState } from "react";

import { checkHealth, gatewayUrl, type Health } from "./gateway";
import About from "./about";
import { DEMO_LABEL, DemoBadge, GitHubLink } from "./access";
import { BrandMark } from "./brand";
import Credit from "./credit";
import { ChartIcon, ChatIcon, InfoIcon, KeyIcon, MonitorIcon, MoonIcon, SettingsIcon, SunIcon } from "./icons";
import Metrics from "./metrics";
import Playground from "./playground";
import { type ThemePreference, useCredentials, useTheme } from "./preferences";
import Settings from "./settings";

type View = "playground" | "metrics" | "settings" | "about";

const nav: { id: View; label: string; Icon: typeof ChatIcon }[] = [
  { id: "playground", label: "Playground", Icon: ChatIcon },
  { id: "metrics", label: "Metrics", Icon: ChartIcon },
  { id: "settings", label: "Settings", Icon: SettingsIcon },
  { id: "about", label: "About", Icon: InfoIcon },
];

const nextTheme: Record<ThemePreference, ThemePreference> = {
  system: "light",
  light: "dark",
  dark: "system",
};

const healthLabel: Record<Health, string> = {
  checking: "Checking gateway…",
  waking: "Waking gateway…",
  online: "Gateway online",
  offline: "Gateway unreachable",
};

const healthDot: Record<Health, string> = {
  checking: "bg-zinc-400",
  waking: "bg-amber-400 animate-pulse",
  online: "bg-emerald-500",
  offline: "bg-red-500",
};

const COLD_START_NOTE =
  "The API runs on Render's free tier, which sleeps when idle; waking it can take a few seconds to about a minute.";

function healthTitle(health: Health): string {
  return health === "checking" || health === "waking"
    ? `${healthLabel[health]} ${COLD_START_NOTE}`
    : `${healthLabel[health]} · click to recheck`;
}

export default function Console() {
  const [view, setView] = useState<View>("playground");
  const [health, setHealth] = useState<Health>("checking");
  const [theme, setTheme] = useTheme();
  const { credentials, setCredentials, remember, setRemember, demo, startDemo } = useCredentials();

  async function probe() {
    setHealth("checking");
    setHealth(await checkHealth(() => setHealth("waking")));
  }

  useEffect(() => {
    void probe();
  }, []);

  const headerExtras = (
    <div className="flex items-center gap-2">
      {demo && <DemoBadge />}
      <GitHubLink />
    </div>
  );

  const ThemeIcon = theme === "light" ? SunIcon : theme === "dark" ? MoonIcon : MonitorIcon;
  const host = gatewayUrl.replace(/^https?:\/\//, "");
  const sideButton =
    "flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-sm text-zinc-600 hover:bg-zinc-100 dark:text-zinc-400 dark:hover:bg-zinc-800/60";

  return (
    <div className="flex h-dvh flex-col md:flex-row">
      <aside className="hidden w-64 shrink-0 flex-col border-r border-zinc-200 bg-zinc-50/60 md:flex dark:border-zinc-800 dark:bg-zinc-900/40">
        <div className="flex items-center gap-2.5 px-5 py-5">
          <BrandMark size={32} />
          <div>
            <p className="font-semibold leading-tight">TrellisLLM</p>
            <p className="text-xs text-zinc-500">LLM gateway console</p>
          </div>
        </div>
        <nav aria-label="Main" className="flex flex-col gap-1 px-3">
          {nav.map(({ id, label, Icon }) => (
            <button
              key={id}
              type="button"
              onClick={() => setView(id)}
              aria-current={view === id ? "page" : undefined}
              className={`flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition ${
                view === id
                  ? "bg-white font-medium text-zinc-900 shadow-sm ring-1 ring-zinc-200 dark:bg-zinc-800 dark:text-white dark:ring-zinc-700"
                  : "text-zinc-600 hover:bg-zinc-100 hover:text-zinc-900 dark:text-zinc-400 dark:hover:bg-zinc-800/60 dark:hover:text-zinc-100"
              }`}
            >
              <Icon /> {label}
            </button>
          ))}
        </nav>

        <div className="mt-auto space-y-1 border-t border-zinc-200 p-3 dark:border-zinc-800">
          <button type="button" onClick={() => setView("settings")} className={sideButton}>
            <KeyIcon width={16} height={16} />
            {demo ? DEMO_LABEL : credentials.key ? "Key added" : "No key yet"}
            <span className={`ml-auto size-2 shrink-0 rounded-full ${demo ? "bg-amber-400" : credentials.key ? "bg-emerald-500" : "bg-zinc-400"}`} />
          </button>
          <button
            type="button"
            onClick={() => void probe()}
            title={healthTitle(health)}
            className={sideButton}
          >
            <span className={`ml-1 mr-1 size-2 shrink-0 rounded-full ${healthDot[health]}`} />
            <span className="min-w-0">
              <span className="block">{healthLabel[health]}</span>
              <span className="block truncate text-xs text-zinc-400">{host}</span>
            </span>
          </button>
          <button
            type="button"
            onClick={() => setTheme(nextTheme[theme])}
            aria-label={`Theme: ${theme}. Click to change.`}
            className={`${sideButton} capitalize`}
          >
            <ThemeIcon width={16} height={16} /> {theme} theme
          </button>
          <Credit className="px-2 pt-2" />
        </div>
      </aside>

      <header className="flex items-center gap-2 border-b border-zinc-200 px-3 py-2 md:hidden dark:border-zinc-800">
        <BrandMark size={28} />
        <span className="mr-auto font-semibold">TrellisLLM</span>
        {demo && <DemoBadge compact />}
        <span className={`size-2 rounded-full ${healthDot[health]}`} title={healthTitle(health)} />
        <GitHubLink />
        <nav aria-label="Main" className="flex gap-1">
          {nav.map(({ id, label, Icon }) => (
            <button
              key={id}
              type="button"
              onClick={() => setView(id)}
              aria-label={label}
              aria-current={view === id ? "page" : undefined}
              className={`rounded-lg p-2 ${view === id ? "bg-zinc-100 text-zinc-900 dark:bg-zinc-800 dark:text-white" : "text-zinc-500"}`}
            >
              <Icon />
            </button>
          ))}
        </nav>
      </header>

      {/* Views stay mounted so switching keeps the conversation and loaded metrics. */}
      <main className="min-h-0 min-w-0 flex-1">
        <div className="h-full" hidden={view !== "playground"}>
          <Playground
            credentials={credentials}
            onOpenSettings={() => setView("settings")}
            onStartDemo={startDemo}
            headerExtras={headerExtras}
          />
        </div>
        <div className="h-full" hidden={view !== "metrics"}>
          <Metrics
            credentials={credentials}
            active={view === "metrics"}
            onOpenSettings={() => setView("settings")}
            onStartDemo={startDemo}
            headerExtras={headerExtras}
          />
        </div>
        <div className="h-full" hidden={view !== "settings"}>
          <Settings
            credentials={credentials}
            onCredentials={setCredentials}
            remember={remember}
            onRemember={setRemember}
            theme={theme}
            onTheme={setTheme}
            demo={demo}
            onStartDemo={startDemo}
            headerExtras={headerExtras}
          />
        </div>
        <div className="h-full" hidden={view !== "about"}>
          <About headerExtras={headerExtras} />
        </div>
      </main>
    </div>
  );
}

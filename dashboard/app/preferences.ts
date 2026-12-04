"use client";

import { useCallback, useEffect, useState } from "react";

import { type Credentials, demoKey } from "./gateway";

export type ThemePreference = "system" | "light" | "dark";

const THEME_KEY = "trellis.theme";
const CREDENTIALS_KEY = "trellis.credentials";

function applyTheme(preference: ThemePreference) {
  const dark =
    preference === "dark" ||
    (preference === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.classList.toggle("dark", dark);
  document.documentElement.style.colorScheme = dark ? "dark" : "light";
  // Favicon follows the in-app theme rather than only the device setting.
  let favicon = document.getElementById("theme-favicon") as HTMLLinkElement | null;
  if (!favicon) {
    favicon = document.createElement("link");
    favicon.id = "theme-favicon";
    favicon.rel = "icon";
    favicon.type = "image/png";
    document.head.appendChild(favicon);
  }
  favicon.href = dark ? "/icon-dark.png" : "/icon-light.png";
}

export function useTheme(): [ThemePreference, (value: ThemePreference) => void] {
  const [preference, setPreference] = useState<ThemePreference>("system");

  useEffect(() => {
    const saved = localStorage.getItem(THEME_KEY);
    if (saved === "light" || saved === "dark" || saved === "system") setPreference(saved);
  }, []);

  useEffect(() => {
    applyTheme(preference);
    if (preference !== "system") return;
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const listener = () => applyTheme("system");
    media.addEventListener("change", listener);
    return () => media.removeEventListener("change", listener);
  }, [preference]);

  const update = useCallback((value: ThemePreference) => {
    localStorage.setItem(THEME_KEY, value);
    setPreference(value);
  }, []);

  return [preference, update];
}

/**
 * Credentials live in memory; when "remember" is on, a user's own key is mirrored to
 * sessionStorage only. The public demo key is never persisted.
 */
export function useCredentials() {
  const [credentials, setStoredCredentials] = useState<Credentials>({ key: "", tenant: "" });
  const [remember, setRemember] = useState(false);
  const [demo, setDemo] = useState(false);

  const setCredentials = useCallback((value: Credentials) => {
    setDemo(false);
    setStoredCredentials(value);
  }, []);

  const startDemo = useCallback((): boolean => {
    if (!demoKey) return false;
    setStoredCredentials({ key: demoKey, tenant: "" });
    setDemo(true);
    return true;
  }, []);

  useEffect(() => {
    try {
      const saved = sessionStorage.getItem(CREDENTIALS_KEY);
      if (saved) {
        const parsed = JSON.parse(saved) as Partial<Credentials>;
        setStoredCredentials({ key: parsed.key ?? "", tenant: parsed.tenant ?? "" });
        setRemember(true);
      }
    } catch {
      sessionStorage.removeItem(CREDENTIALS_KEY);
    }
  }, []);

  useEffect(() => {
    if (remember && credentials.key && !demo) {
      sessionStorage.setItem(CREDENTIALS_KEY, JSON.stringify(credentials));
    } else {
      sessionStorage.removeItem(CREDENTIALS_KEY);
    }
  }, [credentials, remember, demo]);

  return { credentials, setCredentials, remember, setRemember, demo, startDemo };
}

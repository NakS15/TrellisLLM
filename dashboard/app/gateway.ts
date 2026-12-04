export const gatewayUrl = (process.env.NEXT_PUBLIC_GATEWAY_URL ?? "http://127.0.0.1:8000").replace(
  /\/$/,
  "",
);

// Public by design: NEXT_PUBLIC_ values are embedded in the browser bundle. Use a key for a
// dedicated, rate-limited demo tenant only.
export const demoKey = (process.env.NEXT_PUBLIC_DEMO_GATEWAY_KEY ?? "").trim();

export const repoUrl = process.env.NEXT_PUBLIC_REPO_URL || "https://github.com/NakS15/trellisllm";

export type Credentials = { key: string; tenant: string };

export function authHeaders({ key, tenant }: Credentials): Record<string, string> {
  const headers: Record<string, string> = {};
  if (key) headers.Authorization = `Bearer ${key}`;
  if (tenant) headers["X-Tenant-ID"] = tenant;
  return headers;
}

export async function errorMessage(response: Response): Promise<string> {
  const body = (await response.json().catch(() => null)) as {
    error?: { message?: string };
  } | null;
  let message = body?.error?.message ?? `Gateway returned HTTP ${response.status}`;
  const retryAfter = response.headers.get("Retry-After");
  if (response.status === 429 && retryAfter && /^\d+$/.test(retryAfter)) {
    message += ` Try again in ${retryAfter}s.`;
  }
  const trace = response.headers.get("X-Trace-ID");
  return trace ? `${message} (trace ${trace})` : message;
}

export function failureMessage(reason: unknown): string {
  if (reason instanceof DOMException && reason.name === "AbortError") return "Request stopped.";
  if (reason instanceof TypeError) {
    return `Could not reach ${gatewayUrl}. Check that it is running and that its CORS_ALLOW_ORIGINS includes this page's origin.`;
  }
  return reason instanceof Error ? reason.message : "Could not reach the gateway.";
}

export type Health = "checking" | "waking" | "online" | "offline";

export async function checkHealth(onWaking: () => void): Promise<Health> {
  const slow = setTimeout(onWaking, 3000);
  try {
    const response = await fetch(`${gatewayUrl}/healthz`, {
      cache: "no-store",
      signal: AbortSignal.timeout(90_000),
    });
    return response.ok ? "online" : "offline";
  } catch {
    return "offline";
  } finally {
    clearTimeout(slow);
  }
}

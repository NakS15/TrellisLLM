import type { ReactNode } from "react";

import { ColorLogo } from "./brand";
import Credit, { LINKEDIN_URL } from "./credit";

const steps = [
  {
    title: "Authenticate",
    body: "Every request carries a tenant key, so only you can spend your free-tier quota, and each tenant sees only its own data.",
  },
  {
    title: "Guard the prompt",
    body: "Local checks block known prompt-injection patterns and mask emails, phone numbers, card numbers and ID numbers before anything leaves the gateway.",
  },
  {
    title: "Check the cache",
    body: "An identical request is answered from Redis. A closely similar one can be answered from a local-embedding cache in pgvector. Cache hits are instant and cost nothing.",
  },
  {
    title: "Route to a model",
    body: "Short, simple prompts go to a fast model; complex ones go to a reasoning model. If a provider is rate-limited, overloaded or slow, the request fails over once to a backup provider.",
  },
  {
    title: "Guard the answer",
    body: "Responses are scanned for leaked secrets before they are returned.",
  },
  {
    title: "Record it",
    body: "Latency, tokens, cache status, provider, failovers and guardrail actions are saved, so the Metrics page can show what happened and what the cache saved.",
  },
];

const features = [
  ["Playground", "Chat through the gateway and see which provider answered, whether the cache was used, latency and any guardrail action."],
  ["Metrics", "Requests, cache hit rate, simulated savings, latency, provider split, failovers, guardrail counts and evaluation scores for the last 24 hours."],
  ["Evaluations", "An LLM-as-a-judge job scores answers for faithfulness, relevance and context recall and flags regressions. It is available through the API."],
  ["OpenAI-compatible API", "Point existing OpenAI clients at the gateway's /v1 URL and use your tenant key as the API key."],
];

const stack = [
  ["Providers", "Groq (fast), Google Gemini (reasoning), OpenRouter free models (fallback)"],
  ["Backend", "Python, FastAPI, httpx"],
  ["Storage", "PostgreSQL with pgvector, Redis"],
  ["Embeddings", "fastembed (BAAI/bge-small-en-v1.5), running locally on CPU"],
  ["Console", "Next.js, React, Tailwind CSS"],
];

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="rounded-2xl border border-zinc-200 p-6 dark:border-zinc-800">
      <h2 className="text-lg font-semibold">{title}</h2>
      <div className="mt-4">{children}</div>
    </section>
  );
}

export default function About({ headerExtras }: { headerExtras?: ReactNode }) {
  return (
    <div className="flex h-full flex-col">
      <header className="flex items-center gap-3 border-b border-zinc-200 px-4 py-3 md:px-6 dark:border-zinc-800">
        <h1 className="mr-auto text-base font-semibold">About</h1>
        {headerExtras}
      </header>
      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-4xl space-y-6 px-4 py-8 md:px-6">
          <div className="flex items-start gap-4">
            <ColorLogo size={56} />
            <div>
              <h2 className="text-2xl font-semibold tracking-tight">TrellisLLM</h2>
              <p className="mt-2 leading-7 text-zinc-600 dark:text-zinc-400">
                A zero-cost gateway between your apps and free-tier AI models. Instead of calling Groq,
                Gemini or OpenRouter directly, apps call TrellisLLM, which adds authentication,
                guardrails, caching, smart routing with failover, and observability, using only free
                APIs and open-source tools.
              </p>
            </div>
          </div>

          <Card title="What happens to each request">
            <ol className="space-y-4">
              {steps.map((step, index) => (
                <li key={step.title} className="flex gap-4">
                  <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-linear-to-br from-blue-600 to-teal-500 text-sm font-semibold text-white">
                    {index + 1}
                  </span>
                  <div>
                    <p className="font-medium">{step.title}</p>
                    <p className="mt-1 text-sm leading-6 text-zinc-600 dark:text-zinc-400">{step.body}</p>
                  </div>
                </li>
              ))}
            </ol>
          </Card>

          <div className="grid gap-6 md:grid-cols-2">
            <Card title="What you can do here">
              <dl className="space-y-4">
                {features.map(([name, text]) => (
                  <div key={name}>
                    <dt className="font-medium">{name}</dt>
                    <dd className="mt-1 text-sm leading-6 text-zinc-600 dark:text-zinc-400">{text}</dd>
                  </div>
                ))}
              </dl>
            </Card>
            <Card title="Built with">
              <dl className="space-y-3">
                {stack.map(([name, text]) => (
                  <div key={name} className="grid grid-cols-[100px_1fr] gap-3 text-sm">
                    <dt className="text-zinc-500">{name}</dt>
                    <dd>{text}</dd>
                  </div>
                ))}
              </dl>
            </Card>
          </div>

          <Card title="Good to know">
            <ul className="list-disc space-y-2 pl-5 text-sm leading-6 text-zinc-600 dark:text-zinc-400">
              <li>Guardrails are best-effort pattern and similarity checks, not a guarantee. Don’t send sensitive data.</li>
              <li>Savings are simulated against a paid benchmark model’s token prices; they are not real billing.</li>
              <li>Free tiers have rate limits, and free models can change or become busy. The free server sleeps when idle, so the first request after a pause can take up to a minute.</li>
              <li>Your gateway key stays in this page’s memory unless you choose to remember it for the tab. Provider keys never reach the browser.</li>
            </ul>
          </Card>

          <footer className="flex flex-col items-center gap-2 border-t border-zinc-200 pt-6 text-center dark:border-zinc-800">
            <Credit className="text-sm" />
            <a
              href={LINKEDIN_URL}
              target="_blank"
              rel="noopener noreferrer"
              className="text-xs text-zinc-500 hover:text-blue-600 dark:hover:text-sky-400"
            >
              Connect on LinkedIn →
            </a>
          </footer>
        </div>
      </div>
    </div>
  );
}

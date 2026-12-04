import "./globals.css";
import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";

export const metadata: Metadata = {
  title: "TrellisLLM",
  description: "Free-tier LLM gateway: playground and observability",
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#ffffff" },
    { media: "(prefers-color-scheme: dark)", color: "#09090b" },
  ],
};

// Applies the saved theme and matching favicon before first paint. The favicon <link> is managed
// here and in preferences.ts, outside React, so hydration never resets it.
const themeScript = `(()=>{try{var p=localStorage.getItem("trellis.theme")||"system";var d=p==="dark"||(p==="system"&&matchMedia("(prefers-color-scheme: dark)").matches);var e=document.documentElement;e.classList.toggle("dark",d);e.style.colorScheme=d?"dark":"light";var l=document.getElementById("theme-favicon")||document.createElement("link");l.id="theme-favicon";l.rel="icon";l.type="image/png";l.href=d?"/icon-dark.png":"/icon-light.png";if(!l.parentNode)document.head.appendChild(l)}catch(_){}})()`;

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body>{children}</body>
    </html>
  );
}

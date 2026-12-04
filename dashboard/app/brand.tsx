/* eslint-disable @next/next/no-img-element */

/**
 * Theme-aware brand mark. Both images are rendered with fixed dimensions and toggled by the
 * `dark` class on <html>, so switching themes never shifts layout or waits on JavaScript.
 */
export function BrandMark({ size = 32 }: { size?: 28 | 32 }) {
  const className = "shrink-0 rounded-md object-contain";
  return (
    <span className="inline-flex shrink-0" style={{ width: size, height: size }}>
      <img src="/brand/logo-light.png" alt="TrellisLLM" width={size} height={size} className={`${className} dark:hidden`} />
      <img src="/brand/logo-dark.png" alt="TrellisLLM" width={size} height={size} className={`${className} hidden dark:block`} />
    </span>
  );
}

/** Primary blue-to-cyan mark. */
export function ColorLogo({ size, className = "" }: { size: number; className?: string }) {
  return (
    <img
      src="/brand/logo-color.png"
      alt=""
      width={size}
      height={size}
      className={`shrink-0 rounded-md object-contain ${className}`}
      style={{ width: size, height: size }}
    />
  );
}

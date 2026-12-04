export const LINKEDIN_URL = "https://www.linkedin.com/in/nakul-bukkawar/";

export default function Credit({ className = "" }: { className?: string }) {
  return (
    <p className={`text-xs text-zinc-500 ${className}`}>
      Made with{" "}
      <span role="img" aria-label="love">
        ❤️
      </span>{" "}
      by{" "}
      <a
        href={LINKEDIN_URL}
        target="_blank"
        rel="noopener noreferrer"
        className="font-medium text-zinc-700 underline-offset-2 hover:text-blue-600 hover:underline dark:text-zinc-300 dark:hover:text-sky-400"
      >
        Nakul
      </a>
    </p>
  );
}

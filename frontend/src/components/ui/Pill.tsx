import clsx from "clsx";

export function Pill({
  children,
  tone = "muted",
  className,
  title
}: {
  children: React.ReactNode;
  tone?: "muted" | "accent" | "warm" | "hot";
  className?: string;
  title?: string;
}) {
  return (
    <span
      title={title}
      className={clsx(
        "inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium tracking-wide",
        {
          "bg-ink-muted text-slate-300": tone === "muted",
          "bg-accent/15 text-accent": tone === "accent",
          "bg-accent-warm/15 text-accent-warm": tone === "warm",
          "bg-accent-hot/15 text-accent-hot": tone === "hot"
        },
        className
      )}
    >
      {children}
    </span>
  );
}

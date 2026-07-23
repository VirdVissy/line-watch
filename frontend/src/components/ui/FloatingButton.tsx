"use client";

import clsx from "clsx";
import type { ButtonHTMLAttributes, ReactNode } from "react";

interface Props extends ButtonHTMLAttributes<HTMLButtonElement> {
  icon: ReactNode;
  label: string;
  active?: boolean;
  size?: "md" | "lg";
}

export function FloatingButton({
  icon,
  label,
  active,
  size = "md",
  className,
  ...rest
}: Props) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      className={clsx(
        "group relative inline-flex items-center justify-center rounded-full border backdrop-blur-xl transition-all duration-200",
        "bg-ink/80 border-ink-muted text-slate-200 shadow-glass",
        "hover:border-accent/60 hover:text-accent hover:shadow-accent-glow",
        "active:scale-95",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/60",
        active && "border-accent text-accent shadow-accent-glow",
        size === "lg" ? "h-12 w-12" : "h-10 w-10",
        className
      )}
      {...rest}
    >
      {icon}
    </button>
  );
}

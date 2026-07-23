"use client";

import clsx from "clsx";
import { useEffect, useRef } from "react";

import { CloseIcon } from "@/components/ui/Icon";
import { MAX_RADIUS_KM, type MapStyle, type Settings } from "@/hooks/useSettings";

interface Props {
  open: boolean;
  onClose: () => void;
  settings: Settings;
  onUpdate: <K extends keyof Settings>(key: K, value: Settings[K]) => void;
  onReset: () => void;
}

const MAP_STYLES: { value: MapStyle; label: string }[] = [
  { value: "dark", label: "Dark" },
  { value: "light", label: "Light" },
  { value: "streets", label: "Streets" },
  { value: "satellite", label: "Satellite" }
];

export function SettingsPanel({ open, onClose, settings, onUpdate, onReset }: Props) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    const onClick = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) onClose();
    };
    window.addEventListener("keydown", onKey);
    // Defer click listener so the opening click doesn't immediately close us.
    const t = window.setTimeout(
      () => window.addEventListener("mousedown", onClick),
      0
    );
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("mousedown", onClick);
      window.clearTimeout(t);
    };
  }, [open, onClose]);

  return (
    <div
      ref={ref}
      role="dialog"
      aria-label="settings"
      // inert keeps the invisible popover out of the tab order when closed.
      inert={!open}
      className={clsx(
        "fixed bottom-20 right-3 z-30 w-[300px] max-w-[92vw] origin-bottom-right rounded-2xl border border-ink-muted bg-ink/95 p-4 shadow-panel backdrop-blur-xl transition-all duration-200",
        open
          ? "scale-100 opacity-100"
          : "pointer-events-none scale-95 opacity-0"
      )}
    >
      <header className="flex items-center justify-between pb-2">
        <div className="text-sm font-semibold tracking-tight text-slate-100">
          Settings
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="close settings"
          className="rounded-md p-1 text-slate-400 transition hover:bg-ink-muted hover:text-slate-100"
        >
          <CloseIcon size={14} />
        </button>
      </header>

      <div className="space-y-4">
        <Field label="Map style">
          <div className="grid grid-cols-2 gap-1">
            {MAP_STYLES.map((s) => (
              <button
                key={s.value}
                type="button"
                onClick={() => onUpdate("mapStyle", s.value)}
                className={clsx(
                  "rounded-md border px-2 py-1.5 text-xs transition",
                  settings.mapStyle === s.value
                    ? "border-accent bg-accent/10 text-accent"
                    : "border-ink-muted bg-ink-soft text-slate-300 hover:border-slate-500"
                )}
              >
                {s.label}
              </button>
            ))}
          </div>
        </Field>

        <Field
          label="Search radius"
          value={`${settings.radiusKm.toFixed(1)} km`}
        >
          <input
            type="range"
            min={1}
            max={MAX_RADIUS_KM}
            step={0.5}
            value={settings.radiusKm}
            onChange={(e) => onUpdate("radiusKm", Number(e.target.value))}
            className="w-full accent-accent"
          />
        </Field>

        <Toggle
          label="Auto-refresh"
          hint="Poll live wait times every 30s"
          value={settings.autoRefresh}
          onChange={(v) => onUpdate("autoRefresh", v)}
        />
        <Toggle
          label="Show legend"
          hint="Color scale in the map corner"
          value={settings.showLegend}
          onChange={(v) => onUpdate("showLegend", v)}
        />
        <Toggle
          label="Reduce motion"
          hint="Minimize marker + panel animations"
          value={settings.reducedMotion}
          onChange={(v) => onUpdate("reducedMotion", v)}
        />
      </div>

      <footer className="mt-4 flex items-center justify-between border-t border-ink-muted pt-3 text-[11px] text-slate-500">
        <span>saved locally</span>
        <button
          type="button"
          onClick={onReset}
          className="text-slate-400 underline-offset-2 transition hover:text-slate-200 hover:underline"
        >
          reset
        </button>
      </footer>
    </div>
  );
}

function Field({
  label,
  value,
  children
}: {
  label: string;
  value?: string;
  children: React.ReactNode;
}) {
  return (
    <div>
      <div className="mb-1.5 flex items-baseline justify-between">
        <span className="text-[11px] uppercase tracking-wider text-slate-400">
          {label}
        </span>
        {value && <span className="text-[11px] text-slate-300">{value}</span>}
      </div>
      {children}
    </div>
  );
}

function Toggle({
  label,
  hint,
  value,
  onChange
}: {
  label: string;
  hint?: string;
  value: boolean;
  onChange: (v: boolean) => void;
}) {
  return (
    <label className="flex cursor-pointer items-start justify-between gap-3">
      <span>
        <span className="block text-xs font-medium text-slate-200">{label}</span>
        {hint && (
          <span className="mt-0.5 block text-[10px] text-slate-500">{hint}</span>
        )}
      </span>
      <button
        type="button"
        role="switch"
        aria-checked={value}
        onClick={() => onChange(!value)}
        className={clsx(
          "relative mt-0.5 h-5 w-9 shrink-0 rounded-full border transition",
          value
            ? "border-accent/60 bg-accent/30"
            : "border-ink-muted bg-ink-soft"
        )}
      >
        <span
          className={clsx(
            "absolute top-1/2 h-3.5 w-3.5 -translate-y-1/2 rounded-full transition-all",
            value ? "left-[18px] bg-accent" : "left-[2px] bg-slate-500"
          )}
        />
      </button>
    </label>
  );
}

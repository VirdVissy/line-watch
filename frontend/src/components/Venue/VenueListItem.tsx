"use client";

import clsx from "clsx";

import { Pill } from "@/components/ui/Pill";
import { distanceLabel, priceTier, relativeTime, waitColor, waitLabel } from "@/lib/format";
import { CATEGORY_LABELS, type Venue } from "@/types";

interface Props {
  venue: Venue;
  selected: boolean;
  onSelect: (v: Venue) => void;
}

const TREND_GLYPH: Record<NonNullable<Venue["trend"]>, { glyph: string; tone: "hot" | "accent" | "muted"; label: string }> = {
  rising: { glyph: "▲", tone: "hot", label: "rising" },
  falling: { glyph: "▼", tone: "accent", label: "falling" },
  steady: { glyph: "·", tone: "muted", label: "steady" }
};

export function VenueListItem({ venue, selected, onSelect }: Props) {
  const wait = venue.live_wait_minutes;
  const color = waitColor(wait ?? venue.predicted_wait_minutes);
  const isLive = venue.live_report_count > 0;
  const trend = venue.trend ? TREND_GLYPH[venue.trend] : null;

  return (
    <button
      type="button"
      onClick={() => onSelect(venue)}
      className={clsx(
        "w-full rounded-xl border px-3 py-3 text-left transition",
        "bg-ink-soft border-ink-muted hover:border-slate-500",
        selected && "border-accent/70 ring-1 ring-accent/40"
      )}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span
              className="inline-block h-2.5 w-2.5 shrink-0 rounded-full"
              style={{ background: color }}
            />
            <div className="truncate text-sm font-semibold text-slate-100">
              {venue.name}
            </div>
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-slate-400">
            <span>{CATEGORY_LABELS[venue.category]}</span>
            {venue.neighborhood && <span>· {venue.neighborhood}</span>}
            <span>· {priceTier(venue.price_tier)}</span>
            {venue.distance_m != null && (
              <span>· {distanceLabel(venue.distance_m)}</span>
            )}
          </div>
        </div>
        <div className="text-right">
          <div
            className="flex items-baseline justify-end gap-1 text-base font-semibold tabular-nums"
            style={{ color }}
          >
            {trend && isLive && (
              <Pill tone={trend.tone} className="text-[10px]">
                {trend.glyph} {trend.label}
              </Pill>
            )}
            <span>{waitLabel(wait)}</span>
          </div>
          <div className="mt-0.5 text-[10px] text-slate-500">
            {isLive
              ? `${venue.live_report_count} live · ${relativeTime(venue.last_report_at)}`
              : "no live data"}
          </div>
        </div>
      </div>
      {!isLive && venue.predicted_wait_minutes != null && (
        <div className="mt-2">
          <Pill tone="warm">predicted ≈ {Math.round(venue.predicted_wait_minutes)} min</Pill>
        </div>
      )}
    </button>
  );
}

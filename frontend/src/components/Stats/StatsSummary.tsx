"use client";

import useSWR from "swr";

import { Pill } from "@/components/ui/Pill";
import { api } from "@/lib/api";
import { waitColor } from "@/lib/format";
import type { StatsSummary as StatsSummaryData } from "@/types";

export function StatsSummary() {
  const { data } = useSWR<StatsSummaryData>("stats:summary", () => api.statsSummary(), {
    refreshInterval: 60_000,
    keepPreviousData: true
  });

  if (!data) return null;

  const { totals, busiest, fastest, window_minutes } = data;

  return (
    <div className="space-y-3 border-b border-ink-muted px-4 py-3">
      <div className="grid grid-cols-3 gap-2 text-center">
        <Stat label="venues" value={totals.venue_count} />
        <Stat label={`reports/${window_minutes}m`} value={totals.reports_live} />
        <Stat label="reports/24h" value={totals.reports_24h} />
      </div>
      {busiest.length > 0 && (
        <div>
          <div className="mb-1 text-[10px] uppercase tracking-wider text-slate-500">
            busiest right now
          </div>
          <ul className="space-y-1">
            {busiest.slice(0, 3).map((v) => (
              <li key={v.id} className="flex items-center justify-between gap-2 text-xs">
                <span className="truncate text-slate-300">{v.name}</span>
                <Pill tone="hot" className="shrink-0 text-[10px]">
                  <span style={{ color: waitColor(v.median_wait) }}>
                    {Math.round(v.median_wait)}m
                  </span>
                </Pill>
              </li>
            ))}
          </ul>
        </div>
      )}
      {fastest.length > 0 && (
        <div>
          <div className="mb-1 text-[10px] uppercase tracking-wider text-slate-500">
            walk right in
          </div>
          <ul className="space-y-1">
            {fastest.slice(0, 3).map((v) => (
              <li key={v.id} className="flex items-center justify-between gap-2 text-xs">
                <span className="truncate text-slate-300">{v.name}</span>
                <Pill tone="accent" className="shrink-0 text-[10px]">
                  {Math.round(v.median_wait)}m
                </Pill>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-lg border border-ink-muted bg-ink-soft p-2">
      <div className="text-sm font-semibold tabular-nums text-slate-100">{value}</div>
      <div className="text-[9px] uppercase tracking-wider text-slate-500">{label}</div>
    </div>
  );
}

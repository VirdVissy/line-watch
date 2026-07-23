"use client";

import clsx from "clsx";

import { Pill } from "@/components/ui/Pill";
import { relativeTime, waitColor } from "@/lib/format";
import type { WaitReport } from "@/types";

interface Props {
  reports: WaitReport[];
}

export function RecentReports({ reports }: Props) {
  if (reports.length === 0) {
    return (
      <div className="rounded-lg border border-dashed border-ink-muted bg-ink-soft/40 p-3 text-center text-xs text-slate-500">
        No recent reports. Be the first to log a wait.
      </div>
    );
  }

  return (
    <ul className="divide-y divide-ink-muted overflow-hidden rounded-lg border border-ink-muted bg-ink-soft">
      {reports.map((r) => (
        <li
          key={r.id}
          className={clsx(
            "flex items-start gap-3 px-3 py-2 text-xs",
            r.is_outlier && "opacity-60"
          )}
        >
          <span
            className="mt-1 inline-block h-2 w-2 shrink-0 rounded-full"
            style={{ background: waitColor(r.wait_minutes) }}
          />
          <div className="min-w-0 flex-1">
            <div className="flex items-baseline justify-between gap-2">
              <span className="flex items-center gap-1.5 font-semibold text-slate-100">
                {r.wait_minutes} min
                {r.is_outlier && (
                  <Pill
                    tone="hot"
                    className="text-[9px]"
                    title="Far off other recent reports — excluded from the live median"
                  >
                    outlier
                  </Pill>
                )}
              </span>
              <span className="text-[10px] text-slate-500">
                {relativeTime(r.reported_at)}
              </span>
            </div>
            <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] text-slate-400">
              {r.user_handle && <span>@{r.user_handle}</span>}
              {r.crowd_level != null && <span>crowd {r.crowd_level}/5</span>}
              {r.cover_charge != null && r.cover_charge > 0 && (
                <span>${r.cover_charge.toFixed(0)} cover</span>
              )}
            </div>
            {r.note && (
              <div className="mt-1 text-[11px] italic text-slate-300">“{r.note}”</div>
            )}
          </div>
        </li>
      ))}
    </ul>
  );
}

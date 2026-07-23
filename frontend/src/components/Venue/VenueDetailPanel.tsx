"use client";

import useSWR from "swr";

import { PredictionChart } from "@/components/Venue/PredictionChart";
import { RecentReports } from "@/components/Report/RecentReports";
import { ReportForm } from "@/components/Report/ReportForm";
import { Pill } from "@/components/ui/Pill";
import { Spinner } from "@/components/ui/Spinner";
import { api } from "@/lib/api";
import { priceTier, relativeTime, waitColor, waitLabel } from "@/lib/format";
import { CATEGORY_LABELS, type Venue } from "@/types";

interface Props {
  venue: Venue;
  onClose: () => void;
}

export function VenueDetailPanel({ venue, onClose }: Props) {
  const reportsKey = `reports/${venue.id}`;
  const predictionKey = `prediction/${venue.id}`;

  const reports = useSWR(reportsKey, () => api.recentReports(venue.id, 25), {
    refreshInterval: 30_000
  });
  const prediction = useSWR(predictionKey, () => api.prediction(venue.id, 12), {
    refreshInterval: 60_000
  });

  const live = venue.live_wait_minutes;
  const color = waitColor(live ?? prediction.data?.now_predicted_wait_minutes ?? null);

  return (
    <div className="flex h-full w-full flex-col overflow-hidden bg-ink">
      <div className="flex items-start justify-between gap-3 border-b border-ink-muted px-4 py-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <span
              className="inline-block h-3 w-3 rounded-full"
              style={{ background: color }}
            />
            <h2 className="truncate text-base font-semibold text-slate-100">
              {venue.name}
            </h2>
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-slate-400">
            <Pill tone="muted">{CATEGORY_LABELS[venue.category]}</Pill>
            {venue.neighborhood && <span>· {venue.neighborhood}</span>}
            <span>· {priceTier(venue.price_tier)}</span>
            {venue.capacity && <span>· cap {venue.capacity}</span>}
          </div>
          {venue.description && (
            <p className="mt-2 text-xs leading-relaxed text-slate-400">
              {venue.description}
            </p>
          )}
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="close"
          className="shrink-0 rounded-md border border-ink-muted px-2 py-1 text-xs text-slate-400 hover:border-slate-500 hover:text-slate-100"
        >
          ✕
        </button>
      </div>

      <div className="flex-1 overflow-y-auto px-4 py-4">
        <section className="mb-5 grid grid-cols-2 gap-3">
          <div className="rounded-xl border border-ink-muted bg-ink-soft p-3">
            <div className="text-[10px] uppercase tracking-wide text-slate-500">
              live wait
            </div>
            <div className="mt-1 text-2xl font-bold tabular-nums" style={{ color }}>
              {waitLabel(live)}
            </div>
            <div className="text-[10px] text-slate-500">
              {venue.live_report_count} report{venue.live_report_count === 1 ? "" : "s"} ·{" "}
              {relativeTime(venue.last_report_at)}
            </div>
          </div>
          <div className="rounded-xl border border-ink-muted bg-ink-soft p-3">
            <div className="text-[10px] uppercase tracking-wide text-slate-500">
              ML prediction (now)
            </div>
            <div className="mt-1 text-2xl font-bold tabular-nums text-accent-warm">
              {prediction.data
                ? `${Math.round(prediction.data.now_predicted_wait_minutes)} min`
                : prediction.isLoading
                  ? "…"
                  : "—"}
            </div>
            {prediction.data?.now_p10 != null && prediction.data?.now_p90 != null ? (
              <div className="text-[10px] text-slate-500">
                P10–P90: {Math.round(prediction.data.now_p10)}–
                {Math.round(prediction.data.now_p90)} min
              </div>
            ) : (
              <div className="text-[10px] text-slate-500">
                model: {prediction.data?.model_version || "loading"}
              </div>
            )}
          </div>
        </section>

        <section className="mb-5">
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-400">
            12-hour forecast
          </h3>
          {prediction.data ? (
            <PredictionChart
              forecast={prediction.data.hourly}
              historical={prediction.data.historical_24h}
            />
          ) : (
            <div className="flex h-32 items-center justify-center text-slate-500">
              <Spinner /> <span className="ml-2 text-xs">computing…</span>
            </div>
          )}
        </section>

        <section className="mb-5">
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-400">
            report a wait
          </h3>
          <ReportForm
            venueId={venue.id}
            onSubmitted={() => {
              reports.mutate();
              prediction.mutate();
            }}
          />
        </section>

        <section>
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-400">
            recent reports (24h)
          </h3>
          <RecentReports reports={reports.data?.items || []} />
        </section>
      </div>
    </div>
  );
}

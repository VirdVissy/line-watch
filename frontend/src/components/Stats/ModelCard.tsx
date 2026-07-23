"use client";

import { useState } from "react";
import useSWR from "swr";

import { api } from "@/lib/api";
import type { ModelReportResponse } from "@/types";

/** Compact walk-forward backtest summary for the menu panel. Hidden until a
 * backtest has been run (`python -m app.ml.backtest`). */
export function ModelCard() {
  const [expanded, setExpanded] = useState(false);
  const { data } = useSWR<ModelReportResponse>("stats:model", () => api.modelReport(), {
    refreshInterval: 300_000,
    keepPreviousData: true,
    revalidateOnFocus: false
  });

  const report = data?.available ? data.report : null;
  if (!report) return null;

  const { overall, calibration, by_horizon } = report;
  const skill = overall.skill_vs.persistence;

  return (
    <div className="border-b border-ink-muted px-4 py-3">
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        aria-expanded={expanded}
        className="flex w-full items-center justify-between text-left"
      >
        <span className="text-[10px] uppercase tracking-wider text-slate-500">
          forecast model · walk-forward backtest
        </span>
        <span className="text-[10px] text-slate-500">{expanded ? "−" : "+"}</span>
      </button>

      <div className="mt-2 grid grid-cols-3 gap-2 text-center">
        <MiniStat label="MAE" value={`${overall.model.mae.toFixed(1)}m`} />
        <MiniStat
          label="vs no-model"
          value={skill != null ? `${skill >= 0 ? "−" : "+"}${Math.abs(skill * 100).toFixed(0)}%` : "—"}
          hint="error vs persistence baseline"
        />
        <MiniStat
          label="P10–P90 hit"
          value={`${Math.round(calibration.coverage * 100)}%`}
          hint={`target ${Math.round(calibration.nominal * 100)}%`}
        />
      </div>

      {expanded && (
        <div className="mt-2 space-y-1">
          <div className="grid grid-cols-[1fr_auto_auto] gap-x-3 text-[10px] uppercase tracking-wider text-slate-500">
            <span>horizon</span>
            <span className="text-right">model</span>
            <span className="text-right">persist</span>
          </div>
          {by_horizon.map((row) => (
            <div
              key={row.bucket}
              className="grid grid-cols-[1fr_auto_auto] gap-x-3 text-[11px] tabular-nums text-slate-300"
            >
              <span className="text-slate-400">{row.bucket}</span>
              <span className="text-right text-accent">{row.model_mae.toFixed(1)}m</span>
              <span className="text-right text-slate-400">
                {row.persistence_mae.toFixed(1)}m
              </span>
            </div>
          ))}
          <p className="pt-1 text-[10px] leading-relaxed text-slate-500">
            {overall.n_eval.toLocaleString()} out-of-sample reports across{" "}
            {report.folds.length} retrained folds, each predicting the next{" "}
            {report.config.eval_hours}h using only information available at its
            origin.
          </p>
        </div>
      )}
    </div>
  );
}

function MiniStat({
  label,
  value,
  hint
}: {
  label: string;
  value: string;
  hint?: string;
}) {
  return (
    <div className="rounded-lg border border-ink-muted bg-ink-soft p-2" title={hint}>
      <div className="text-sm font-semibold tabular-nums text-slate-100">{value}</div>
      <div className="text-[9px] uppercase tracking-wider text-slate-500">{label}</div>
    </div>
  );
}

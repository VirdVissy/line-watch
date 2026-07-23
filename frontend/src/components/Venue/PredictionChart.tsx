"use client";

import { format, parseISO } from "date-fns";
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis
} from "recharts";

import type { HistoricalHourlyActual, HourlyPrediction } from "@/types";

interface Props {
  forecast: HourlyPrediction[];
  historical: HistoricalHourlyActual[];
}

interface Row {
  offset: number;
  label: string;
  forecast?: number;
  band?: [number, number] | null; // [p10, p90] for Recharts Area
  actual?: number | null;
}

function formatLabel(ts: string) {
  return format(parseISO(ts), "EEE ha");
}

export function PredictionChart({ forecast, historical }: Props) {
  // Merge forecast and historical on hour_offset. Historical is negative offsets
  // (past 24h), forecast is 0..horizon.
  const byOffset = new Map<number, Row>();

  for (const h of historical) {
    byOffset.set(h.hour_offset, {
      offset: h.hour_offset,
      label: formatLabel(h.timestamp),
      actual: h.avg_wait_minutes
    });
  }

  for (const p of forecast) {
    const existing = byOffset.get(p.hour_offset);
    const row: Row = existing ?? {
      offset: p.hour_offset,
      label: formatLabel(p.timestamp)
    };
    row.forecast = p.predicted_wait_minutes;
    if (p.p10_wait_minutes != null && p.p90_wait_minutes != null) {
      row.band = [p.p10_wait_minutes, p.p90_wait_minutes];
    }
    byOffset.set(p.hour_offset, row);
  }

  const data = Array.from(byOffset.values()).sort((a, b) => a.offset - b.offset);

  return (
    <div className="h-56 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <ComposedChart data={data} margin={{ top: 8, right: 8, left: -16, bottom: 0 }}>
          <defs>
            <linearGradient id="bandGradient" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#7cf2c1" stopOpacity={0.28} />
              <stop offset="100%" stopColor="#7cf2c1" stopOpacity={0.05} />
            </linearGradient>
          </defs>
          <CartesianGrid strokeDasharray="3 3" stroke="#1a1f2b" />
          <XAxis
            dataKey="label"
            stroke="#5b6477"
            fontSize={10}
            tickLine={false}
            interval="preserveStartEnd"
            minTickGap={18}
          />
          <YAxis
            stroke="#5b6477"
            fontSize={10}
            tickLine={false}
            axisLine={false}
            width={40}
            tickFormatter={(v) => `${v}m`}
          />
          <Tooltip
            contentStyle={{
              background: "#11141b",
              border: "1px solid #1a1f2b",
              borderRadius: 8,
              fontSize: 12
            }}
            labelStyle={{ color: "#9aa4b8" }}
            formatter={(value, name) => {
              if (name === "band") {
                const v = value as [number, number];
                return [`${Math.round(v[0])}–${Math.round(v[1])} min`, "P10–P90"];
              }
              return [`${Math.round(value as number)} min`, name];
            }}
          />
          <Legend
            iconSize={10}
            wrapperStyle={{ fontSize: 11, color: "#9aa4b8" }}
          />
          {/* Confidence band (rendered as Area from p10 to p90) */}
          <Area
            type="monotone"
            dataKey="band"
            stroke="none"
            fill="url(#bandGradient)"
            name="band"
            isAnimationActive={false}
            connectNulls
          />
          {/* Median forecast */}
          <Line
            type="monotone"
            dataKey="forecast"
            stroke="#7cf2c1"
            strokeWidth={2}
            dot={false}
            name="forecast"
            isAnimationActive={false}
            connectNulls
          />
          {/* Historical actuals — dashed line + dots */}
          <Line
            type="monotone"
            dataKey="actual"
            stroke="#ffb259"
            strokeWidth={1.5}
            strokeDasharray="4 4"
            dot={{ r: 2, fill: "#ffb259", stroke: "#ffb259" }}
            name="actual"
            isAnimationActive={false}
            connectNulls={false}
          />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}

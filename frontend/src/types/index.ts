export type VenueCategory =
  | "bar"
  | "club"
  | "restaurant"
  | "cafe"
  | "bakery"
  | "music_venue"
  | "speakeasy"
  | "rooftop";

export interface Venue {
  id: string;
  name: string;
  category: VenueCategory;
  address: string | null;
  neighborhood: string | null;
  description: string | null;
  capacity: number | null;
  price_tier: number;
  popularity_score: number;
  lat: number;
  lng: number;
  live_wait_minutes: number | null;
  live_report_count: number;
  last_report_at: string | null;
  distance_m: number | null;
  predicted_wait_minutes: number | null;
  trend: "rising" | "falling" | "steady" | null;
}

export interface VenueListResponse {
  items: Venue[];
  count: number;
  center: { lat: number; lng: number };
  radius_m: number;
}

export interface WaitReport {
  id: string;
  venue_id: string;
  wait_minutes: number;
  crowd_level: number | null;
  cover_charge: number | null;
  note: string | null;
  reported_at: string;
  user_handle: string | null;
  /** Flagged at ingest as inconsistent with recent consensus; shown in the
   * feed but excluded from live medians and model training. */
  is_outlier: boolean;
}

export interface ReportListResponse {
  items: WaitReport[];
  count: number;
}

export interface HourlyPrediction {
  timestamp: string;
  hour_offset: number;
  predicted_wait_minutes: number;
  p10_wait_minutes: number | null;
  p90_wait_minutes: number | null;
}

export interface HistoricalHourlyActual {
  timestamp: string;
  hour_offset: number;
  avg_wait_minutes: number;
  report_count: number;
}

export interface PredictionResponse {
  venue_id: string;
  venue_name: string;
  generated_at: string;
  horizon_hours: number;
  model_version: string;
  now_predicted_wait_minutes: number;
  now_p10: number | null;
  now_p90: number | null;
  hourly: HourlyPrediction[];
  historical_24h: HistoricalHourlyActual[];
  feature_summary: {
    recent_report_count_6h: number;
    live_wait_minutes: number | null;
    category: string;
    price_tier: number;
    popularity_score: number;
    has_quantile_bands: boolean;
  };
}

export interface StatsSummary {
  generated_at: string;
  totals: {
    venue_count: number;
    report_count_all: number;
    reports_24h: number;
    reports_live: number;
  };
  busiest: Array<{ id: string; name: string; median_wait: number; report_count: number }>;
  fastest: Array<{ id: string; name: string; median_wait: number; report_count: number }>;
  window_minutes: number;
}

export interface BacktestMetrics {
  mae: number;
  rmse: number;
  bias: number;
}

export interface ModelReport {
  schema_version: number;
  generated_at: string;
  config: { folds: number; eval_hours: number; span_days: number };
  overall: {
    n_eval: number;
    model: BacktestMetrics;
    baselines: Record<"persistence" | "heuristic" | "climatology", BacktestMetrics>;
    skill_vs: Record<"persistence" | "heuristic" | "climatology", number | null>;
  };
  by_horizon: Array<{
    bucket: string;
    n: number;
    model_mae: number;
    persistence_mae: number;
    coverage: number;
  }>;
  calibration: {
    nominal: number;
    coverage: number;
    below_p10_rate: number;
    above_p90_rate: number;
    mean_band_width: number;
  };
  folds: Array<{ origin: string; n_train: number; n_eval: number; mae: number }>;
}

export interface ModelReportResponse {
  available: boolean;
  report: ModelReport | null;
}

/** Pushed over `/events/stream` (SSE) the moment a report is accepted. */
export interface LiveReportEvent {
  type: "report";
  venue_id: string;
  wait_minutes: number;
  crowd_level: number | null;
  is_outlier: boolean;
  user_handle: string | null;
  reported_at: string;
  live_wait_minutes: number | null;
  live_report_count: number;
}

export const CATEGORY_LABELS: Record<VenueCategory, string> = {
  bar: "Bar",
  club: "Club",
  restaurant: "Restaurant",
  cafe: "Cafe",
  bakery: "Bakery",
  music_venue: "Music Venue",
  speakeasy: "Speakeasy",
  rooftop: "Rooftop"
};

import { formatDistanceToNowStrict, parseISO } from "date-fns";

/** Wait-time color scale — single source of truth for markers, pills, and
 * the map legend. Bands are half-open: wait < upTo. */
export const WAIT_BANDS = [
  { upTo: 5, color: "#7cf2c1", label: "<5" },
  { upTo: 15, color: "#a8e870", label: "5–15" },
  { upTo: 30, color: "#ffd166", label: "15–30" },
  { upTo: 50, color: "#ffb259", label: "30–50" },
  { upTo: Infinity, color: "#ff5e7e", label: "50+" }
] as const;

const NO_DATA_COLOR = "#3a4252";

export function waitColor(wait: number | null | undefined): string {
  if (wait == null) return NO_DATA_COLOR;
  return (WAIT_BANDS.find((b) => wait < b.upTo) ?? WAIT_BANDS[WAIT_BANDS.length - 1]).color;
}

export function waitLabel(wait: number | null | undefined): string {
  if (wait == null) return "—";
  const m = Math.round(wait);
  return `${m} min`;
}

export function distanceLabel(meters: number | null | undefined): string {
  if (meters == null) return "";
  if (meters < 1000) return `${Math.round(meters)} m`;
  return `${(meters / 1000).toFixed(1)} km`;
}

export function relativeTime(iso: string | null | undefined): string {
  if (!iso) return "no recent report";
  try {
    return `${formatDistanceToNowStrict(parseISO(iso))} ago`;
  } catch {
    return iso;
  }
}

export function priceTier(tier: number): string {
  return "$".repeat(Math.max(1, Math.min(4, tier)));
}

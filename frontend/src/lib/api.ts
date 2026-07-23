import type {
  ModelReportResponse,
  PredictionResponse,
  ReportListResponse,
  StatsSummary,
  Venue,
  VenueListResponse,
  WaitReport
} from "@/types";

export const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
const BASE = API_BASE;
const DEFAULT_TIMEOUT_MS = 8000;

export class ApiError extends Error {
  readonly status: number;
  readonly body: string;
  constructor(status: number, body: string) {
    super(`API ${status}: ${body || "(empty body)"}`);
    this.name = "ApiError";
    this.status = status;
    this.body = body;
  }
}

export class NetworkError extends Error {
  constructor(message: string, readonly cause?: unknown) {
    super(message);
    this.name = "NetworkError";
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), DEFAULT_TIMEOUT_MS);
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, {
      ...init,
      headers: {
        // Only declare a JSON body when there is one — a Content-Type header
        // on GETs forces a CORS preflight round-trip for every request.
        ...(init?.body ? { "Content-Type": "application/json" } : {}),
        ...(init?.headers || {})
      },
      cache: "no-store",
      signal: controller.signal
    });
  } catch (err) {
    if ((err as Error)?.name === "AbortError") {
      throw new NetworkError(`Request timed out after ${DEFAULT_TIMEOUT_MS}ms`, err);
    }
    throw new NetworkError("Network request failed", err);
  } finally {
    clearTimeout(timer);
  }
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new ApiError(res.status, text);
  }
  try {
    return (await res.json()) as T;
  } catch {
    throw new ApiError(res.status, "Malformed JSON response");
  }
}

export const api = {
  venuesNearby: (params: {
    lat: number;
    lng: number;
    radius_m?: number;
    category?: string[];
    limit?: number;
  }) => {
    const usp = new URLSearchParams();
    usp.set("lat", params.lat.toString());
    usp.set("lng", params.lng.toString());
    usp.set("radius_m", String(params.radius_m ?? 2500));
    if (params.limit) usp.set("limit", String(params.limit));
    (params.category || []).forEach((c) => usp.append("category", c));
    return request<VenueListResponse>(`/venues?${usp.toString()}`);
  },

  venue: (id: string) => request<Venue>(`/venues/${id}`),

  recentReports: (venueId: string, limit = 25) =>
    request<ReportListResponse>(`/reports/venue/${venueId}?limit=${limit}`),

  submitReport: (payload: {
    venue_id: string;
    wait_minutes: number;
    crowd_level?: number;
    cover_charge?: number;
    note?: string;
    user_handle?: string;
  }) =>
    request<WaitReport>(`/reports`, {
      method: "POST",
      body: JSON.stringify(payload)
    }),

  prediction: (venueId: string, horizon = 12) =>
    request<PredictionResponse>(
      `/predictions/venue/${venueId}?horizon_hours=${horizon}`
    ),

  statsSummary: () => request<StatsSummary>(`/stats/summary`),

  modelReport: () => request<ModelReportResponse>(`/stats/model`)
};

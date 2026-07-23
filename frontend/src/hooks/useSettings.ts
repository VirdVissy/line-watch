"use client";

import { useCallback, useEffect, useState } from "react";

export type MapStyle = "dark" | "streets" | "satellite" | "light";

export interface Settings {
  mapStyle: MapStyle;
  radiusKm: number;
  autoRefresh: boolean;
  showLegend: boolean;
  reducedMotion: boolean;
}

export const DEFAULT_SETTINGS: Settings = {
  mapStyle: "dark",
  radiusKm: 8,
  autoRefresh: true,
  showLegend: true,
  reducedMotion: false
};

const STORAGE_KEY = "linewatch:settings:v1";

// Matches the backend's nearby_max_radius_m cap — anything larger is clamped
// server-side anyway, so don't let persisted settings pretend otherwise.
export const MAX_RADIUS_KM = 10;

function load(): Settings {
  if (typeof window === "undefined") return DEFAULT_SETTINGS;
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return DEFAULT_SETTINGS;
    const merged = { ...DEFAULT_SETTINGS, ...(JSON.parse(raw) as Partial<Settings>) };
    merged.radiusKm = Math.min(Math.max(merged.radiusKm, 1), MAX_RADIUS_KM);
    return merged;
  } catch {
    return DEFAULT_SETTINGS;
  }
}

export function useSettings() {
  const [settings, setSettings] = useState<Settings>(DEFAULT_SETTINGS);
  const [hydrated, setHydrated] = useState(false);

  useEffect(() => {
    setSettings(load());
    setHydrated(true);
  }, []);

  useEffect(() => {
    if (!hydrated) return;
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(settings));
    } catch {
      // ignore storage quota / private-mode errors
    }
  }, [settings, hydrated]);

  const update = useCallback(<K extends keyof Settings>(key: K, value: Settings[K]) => {
    setSettings((prev) => ({ ...prev, [key]: value }));
  }, []);

  const reset = useCallback(() => setSettings(DEFAULT_SETTINGS), []);

  return { settings, update, reset, hydrated };
}

export const MAP_STYLE_URLS: Record<MapStyle, string> = {
  dark: "mapbox://styles/mapbox/dark-v11",
  light: "mapbox://styles/mapbox/light-v11",
  streets: "mapbox://styles/mapbox/streets-v12",
  satellite: "mapbox://styles/mapbox/satellite-streets-v12"
};

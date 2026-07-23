"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import useSWR, { mutate as globalMutate } from "swr";

import { Legend } from "@/components/Map/Legend";
import { MapView } from "@/components/Map/MapView";
import { MenuPanel } from "@/components/Overlay/MenuPanel";
import { SettingsPanel } from "@/components/Overlay/SettingsPanel";
import { VenueDetailOverlay } from "@/components/Overlay/VenueDetailOverlay";
import { FloatingButton } from "@/components/ui/FloatingButton";
import { MenuIcon, SettingsIcon } from "@/components/ui/Icon";
import { useEventStream } from "@/hooks/useEventStream";
import { useSettings } from "@/hooks/useSettings";
import { api } from "@/lib/api";
import type { LiveReportEvent, Venue, VenueCategory, VenueListResponse } from "@/types";

// Manhattan / Brooklyn pivot — picked so seeded venues all land on screen.
const DEFAULT_CENTER = { lat: 40.7295, lng: -73.9876 };

function haversineKm(lat1: number, lng1: number, lat2: number, lng2: number): number {
  const R = 6371;
  const toRad = (d: number) => (d * Math.PI) / 180;
  const dLat = toRad(lat2 - lat1);
  const dLng = toRad(lng2 - lng1);
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLng / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(a));
}

export default function HomePage() {
  const { settings, update, reset, hydrated } = useSettings();

  const [center, setCenter] = useState(DEFAULT_CENTER);
  const [categories, setCategories] = useState<Set<VenueCategory>>(new Set());
  const [selected, setSelected] = useState<Venue | null>(null);
  const [search, setSearch] = useState("");
  const [menuOpen, setMenuOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [flyTo, setFlyTo] = useState<{ lat: number; lng: number; zoom?: number } | null>(
    null
  );

  // One-shot geolocation. Only trust the fix if it's close enough to NYC so the
  // seeded demo venues actually land on screen.
  useEffect(() => {
    if (typeof navigator === "undefined" || !navigator.geolocation) return;
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        const { latitude, longitude } = pos.coords;
        if (haversineKm(latitude, longitude, DEFAULT_CENTER.lat, DEFAULT_CENTER.lng) < 80) {
          setCenter({ lat: latitude, lng: longitude });
          setFlyTo({ lat: latitude, lng: longitude });
        }
      },
      () => undefined,
      { timeout: 4000, maximumAge: 60_000 }
    );
  }, []);

  const radiusM = Math.round(settings.radiusKm * 1000);
  const catKey = useMemo(() => Array.from(categories).sort().join(","), [categories]);
  const swrKey = `venues:${center.lat.toFixed(3)}:${center.lng.toFixed(3)}:${radiusM}:${catKey}`;

  const { data, error, isLoading, mutate } = useSWR<VenueListResponse>(
    swrKey,
    () =>
      api.venuesNearby({
        lat: center.lat,
        lng: center.lng,
        radius_m: radiusM,
        category: Array.from(categories)
      }),
    {
      refreshInterval: settings.autoRefresh ? 30_000 : 0,
      keepPreviousData: true,
      revalidateOnFocus: false
    }
  );

  // Live report events: patch the venue list in place (markers recolor
  // instantly), pulse the marker, and refresh the open detail panel's feed.
  const [pulse, setPulse] = useState<{ venueId: string; at: number } | null>(null);
  const onLiveReport = useCallback(
    (event: LiveReportEvent) => {
      mutate(
        (current) =>
          current
            ? {
                ...current,
                items: current.items.map((v) =>
                  v.id === event.venue_id
                    ? {
                        ...v,
                        live_wait_minutes: event.live_wait_minutes,
                        live_report_count: event.live_report_count,
                        last_report_at: event.reported_at
                      }
                    : v
                )
              }
            : current,
        { revalidate: false }
      );
      setPulse({ venueId: event.venue_id, at: Date.now() });
      // Server-side caches for this venue were invalidated on submit; pull
      // fresh detail data for whoever is looking at it.
      globalMutate(`reports/${event.venue_id}`);
      globalMutate(`prediction/${event.venue_id}`);
    },
    [mutate]
  );
  const streamStatus = useEventStream(onLiveReport);

  // Keep the selected venue's payload fresh as the list refreshes.
  useEffect(() => {
    if (!selected || !data) return;
    const fresh = data.items.find((v) => v.id === selected.id);
    if (fresh && fresh !== selected) setSelected(fresh);
  }, [data, selected]);

  const filtered = useMemo(() => {
    if (!data) return [];
    if (!search.trim()) return data.items;
    const q = search.toLowerCase();
    return data.items.filter(
      (v) =>
        v.name.toLowerCase().includes(q) ||
        (v.neighborhood?.toLowerCase().includes(q) ?? false)
    );
  }, [data, search]);

  const toggleCategory = useCallback((cat: VenueCategory) => {
    setCategories((prev) => {
      const next = new Set(prev);
      if (next.has(cat)) {
        next.delete(cat);
      } else {
        next.add(cat);
      }
      return next;
    });
  }, []);

  const handleSelect = useCallback((venue: Venue) => {
    setSelected(venue);
    setFlyTo({ lat: venue.lat, lng: venue.lng, zoom: 15 });
    setMenuOpen(false);
  }, []);

  // Keyboard: `m` toggles menu, `,` toggles settings — both ignore input focus.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA")) return;
      if (e.key === "m" || e.key === "M") {
        e.preventDefault();
        setMenuOpen((v) => !v);
      } else if (e.key === ",") {
        e.preventDefault();
        setSettingsOpen((v) => !v);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <main className="relative h-screen w-screen overflow-hidden bg-ink">
      {/* Map fills the entire viewport. */}
      <MapView
        venues={data?.items || []}
        center={center}
        selectedVenueId={selected?.id || null}
        onVenueSelect={handleSelect}
        onMoveEnd={(c) => setCenter(c)}
        mapStyle={hydrated ? settings.mapStyle : "dark"}
        reducedMotion={settings.reducedMotion}
        flyTo={flyTo}
        pulse={pulse}
      />

      {/* Top-left cluster: menu + brand badge */}
      <div className="pointer-events-none absolute left-3 top-3 z-10 flex items-center gap-2">
        <div className="pointer-events-auto">
          <FloatingButton
            icon={<MenuIcon size={18} />}
            label="Open menu (m)"
            active={menuOpen}
            onClick={() => setMenuOpen((v) => !v)}
          />
        </div>
        <div className="pointer-events-auto hidden items-center gap-2 rounded-full border border-ink-muted bg-ink/70 px-3 py-1.5 text-xs text-slate-300 shadow-glass backdrop-blur-xl sm:inline-flex">
          <span
            title={
              streamStatus === "live"
                ? "live — updates stream in as reports land"
                : "connecting to live updates (polling continues)"
            }
            className={
              streamStatus === "live"
                ? "inline-block h-2 w-2 rounded-full bg-accent shadow-accent-glow"
                : "inline-block h-2 w-2 rounded-full bg-slate-500"
            }
          />
          <span className="font-semibold tracking-tight text-slate-100">Line Watch</span>
          <span className="text-slate-500">·</span>
          <span className="uppercase tracking-wider text-slate-500 text-[10px]">
            NYC · live + ML
          </span>
        </div>
      </div>

      {/* Bottom-right: settings control */}
      <div className="pointer-events-auto absolute bottom-3 right-3 z-10">
        <FloatingButton
          icon={<SettingsIcon size={18} />}
          label="Settings (,)"
          active={settingsOpen}
          onClick={() => setSettingsOpen((v) => !v)}
        />
      </div>

      {/* Legend sits in the corner, hidden by setting. */}
      {settings.showLegend && (
        <div className="pointer-events-none absolute bottom-3 left-3 z-10">
          <Legend />
        </div>
      )}

      {/* Slide-out menu (search / filter / list) */}
      <MenuPanel
        open={menuOpen}
        onClose={() => setMenuOpen(false)}
        search={search}
        onSearch={setSearch}
        categories={categories}
        onToggleCategory={toggleCategory}
        onClearCategories={() => setCategories(new Set())}
        venues={filtered}
        selectedId={selected?.id || null}
        onSelect={handleSelect}
        isLoading={isLoading}
        error={error}
        radiusM={data?.radius_m ?? radiusM}
        onRefresh={() => mutate()}
      />

      {/* Settings popover */}
      <SettingsPanel
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        settings={settings}
        onUpdate={update}
        onReset={reset}
      />

      {/* Right-side venue detail overlay */}
      <VenueDetailOverlay venue={selected} onClose={() => setSelected(null)} />
    </main>
  );
}

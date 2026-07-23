"use client";

import mapboxgl from "mapbox-gl";
import { useEffect, useRef } from "react";

import { MAP_STYLE_URLS, type MapStyle } from "@/hooks/useSettings";
import { waitColor } from "@/lib/format";
import type { Venue } from "@/types";

const MAPBOX_TOKEN = process.env.NEXT_PUBLIC_MAPBOX_TOKEN || "";

interface MapViewProps {
  venues: Venue[];
  center: { lat: number; lng: number };
  selectedVenueId?: string | null;
  onVenueSelect: (venue: Venue) => void;
  onMoveEnd?: (center: { lat: number; lng: number }, zoom: number) => void;
  mapStyle?: MapStyle;
  reducedMotion?: boolean;
  flyTo?: { lat: number; lng: number; zoom?: number } | null;
  /** Briefly ring a marker when a live report lands for it. */
  pulse?: { venueId: string; at: number } | null;
}

export function MapView({
  venues,
  center,
  selectedVenueId,
  onVenueSelect,
  onMoveEnd,
  mapStyle = "dark",
  reducedMotion = false,
  flyTo,
  pulse
}: MapViewProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<mapboxgl.Map | null>(null);
  const markersRef = useRef<Record<string, mapboxgl.Marker>>({});
  // Latest payload per venue id. Marker click handlers read from here so a
  // marker created on an earlier refresh never selects stale venue data.
  const venueByIdRef = useRef<Record<string, Venue>>({});

  // Callback refs keep us from re-creating the map on every parent render.
  const onSelectRef = useRef(onVenueSelect);
  const onMoveRef = useRef(onMoveEnd);
  useEffect(() => {
    onSelectRef.current = onVenueSelect;
  }, [onVenueSelect]);
  useEffect(() => {
    onMoveRef.current = onMoveEnd;
  }, [onMoveEnd]);

  // Init map once.
  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;
    if (!MAPBOX_TOKEN) {
      containerRef.current.innerHTML = `
        <div style="display:flex;height:100%;align-items:center;justify-content:center;flex-direction:column;gap:8px;color:#9aa4b8;padding:24px;text-align:center;background:#0b0d12;">
          <div style="font-weight:600;color:#e7ecf3;">Mapbox token missing</div>
          <div style="font-size:13px;max-width:340px;">
            Set <code>NEXT_PUBLIC_MAPBOX_TOKEN</code> in <code>.env.local</code> to display the map.
          </div>
        </div>`;
      return;
    }

    mapboxgl.accessToken = MAPBOX_TOKEN;
    const map = new mapboxgl.Map({
      container: containerRef.current,
      style: MAP_STYLE_URLS[mapStyle],
      center: [center.lng, center.lat],
      zoom: 12.5,
      attributionControl: false
    });
    map.addControl(new mapboxgl.AttributionControl({ compact: true }), "bottom-right");
    map.addControl(new mapboxgl.NavigationControl({ showCompass: false }), "top-right");
    map.addControl(
      new mapboxgl.GeolocateControl({
        positionOptions: { enableHighAccuracy: true },
        trackUserLocation: false
      }),
      "top-right"
    );

    map.on("moveend", () => {
      const c = map.getCenter();
      onMoveRef.current?.({ lat: c.lat, lng: c.lng }, map.getZoom());
    });

    mapRef.current = map;

    return () => {
      map.remove();
      mapRef.current = null;
      markersRef.current = {};
      venueByIdRef.current = {};
    };
    // Intentionally init-only; center/style are managed by separate effects below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // React to map-style changes without losing marker state.
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    map.setStyle(MAP_STYLE_URLS[mapStyle]);
  }, [mapStyle]);

  // Fly to an explicit target (e.g. when a user taps a venue in the list).
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !flyTo) return;
    if (reducedMotion) {
      map.jumpTo({ center: [flyTo.lng, flyTo.lat], zoom: flyTo.zoom ?? map.getZoom() });
    } else {
      map.flyTo({
        center: [flyTo.lng, flyTo.lat],
        zoom: flyTo.zoom ?? Math.max(map.getZoom(), 14),
        duration: 700,
        essential: true
      });
    }
  }, [flyTo, reducedMotion]);

  // Ring the marker of a venue that just received a live report.
  useEffect(() => {
    if (!pulse || reducedMotion) return;
    const el = markersRef.current[pulse.venueId]?.getElement();
    if (!el) return;
    el.classList.remove("pulse-once");
    // Force a reflow so back-to-back pulses on the same marker restart.
    void el.offsetWidth;
    el.classList.add("pulse-once");
    const timer = window.setTimeout(() => el.classList.remove("pulse-once"), 1600);
    return () => window.clearTimeout(timer);
  }, [pulse, reducedMotion]);

  // Sync markers on every venue list change.
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    const existingIds = new Set(Object.keys(markersRef.current));
    const incomingIds = new Set(venues.map((v) => v.id));

    for (const id of existingIds) {
      if (!incomingIds.has(id)) {
        markersRef.current[id].remove();
        delete markersRef.current[id];
        delete venueByIdRef.current[id];
      }
    }

    for (const venue of venues) {
      venueByIdRef.current[venue.id] = venue;
      const color = waitColor(venue.live_wait_minutes ?? venue.predicted_wait_minutes);
      const isSelected = venue.id === selectedVenueId;

      let marker = markersRef.current[venue.id];
      if (!marker) {
        const el = document.createElement("div");
        el.className = "venue-marker";
        el.style.background = color;
        el.title = venue.name;
        const id = venue.id;
        el.addEventListener("click", (e) => {
          e.stopPropagation();
          const current = venueByIdRef.current[id];
          if (current) onSelectRef.current(current);
        });
        marker = new mapboxgl.Marker({ element: el })
          .setLngLat([venue.lng, venue.lat])
          .addTo(map);
        markersRef.current[venue.id] = marker;
      } else {
        marker.setLngLat([venue.lng, venue.lat]);
        marker.getElement().style.background = color;
        marker.getElement().title = venue.name;
      }
      marker.getElement().classList.toggle("selected", isSelected);
    }
  }, [venues, selectedVenueId]);

  return <div ref={containerRef} className="absolute inset-0 h-full w-full" />;
}

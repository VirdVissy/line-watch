"use client";

import { useEffect, useRef, useState } from "react";

import { API_BASE } from "@/lib/api";
import type { LiveReportEvent } from "@/types";

export type StreamStatus = "live" | "connecting" | "off";

/** Subscribe to the server's report stream (`/events/stream`, SSE).
 *
 * EventSource reconnects on its own and resends `Last-Event-ID`, so missed
 * events replay after a drop. Polling stays on as the source of truth — this
 * only makes the UI react instantly.
 */
export function useEventStream(onReport: (event: LiveReportEvent) => void): StreamStatus {
  const [status, setStatus] = useState<StreamStatus>("connecting");
  const callbackRef = useRef(onReport);
  useEffect(() => {
    callbackRef.current = onReport;
  }, [onReport]);

  useEffect(() => {
    if (typeof window === "undefined" || !("EventSource" in window)) {
      setStatus("off");
      return;
    }
    const source = new EventSource(`${API_BASE}/events/stream`);
    source.onopen = () => setStatus("live");
    source.onerror = () => setStatus("connecting"); // auto-retry is built in

    const handleReport = (message: MessageEvent<string>) => {
      try {
        const parsed = JSON.parse(message.data) as LiveReportEvent;
        if (parsed.type === "report") callbackRef.current(parsed);
      } catch {
        // Malformed event — ignore; polling will reconcile.
      }
    };
    source.addEventListener("report", handleReport);

    return () => {
      source.removeEventListener("report", handleReport);
      source.close();
    };
  }, []);

  return status;
}

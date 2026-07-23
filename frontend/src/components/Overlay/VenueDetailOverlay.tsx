"use client";

import clsx from "clsx";

import { VenueDetailPanel } from "@/components/Venue/VenueDetailPanel";
import type { Venue } from "@/types";

interface Props {
  venue: Venue | null;
  onClose: () => void;
}

export function VenueDetailOverlay({ venue, onClose }: Props) {
  const open = venue !== null;
  return (
    <aside
      aria-hidden={!open}
      className={clsx(
        "fixed right-3 top-3 bottom-3 z-30 w-[400px] max-w-[92vw] overflow-hidden rounded-2xl border border-ink-muted bg-ink/90 shadow-panel backdrop-blur-xl transition-transform duration-300 ease-[cubic-bezier(0.2,0.8,0.2,1)]",
        open ? "translate-x-0" : "translate-x-[calc(100%+20px)]"
      )}
    >
      {venue && <VenueDetailPanel venue={venue} onClose={onClose} />}
    </aside>
  );
}

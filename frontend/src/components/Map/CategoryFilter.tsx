"use client";

import clsx from "clsx";

import { CATEGORY_LABELS, type VenueCategory } from "@/types";

const ORDER: VenueCategory[] = [
  "bar",
  "club",
  "speakeasy",
  "rooftop",
  "music_venue",
  "restaurant",
  "cafe",
  "bakery"
];

interface Props {
  selected: Set<VenueCategory>;
  onToggle: (cat: VenueCategory) => void;
  onClear: () => void;
}

export function CategoryFilter({ selected, onToggle, onClear }: Props) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      {ORDER.map((cat) => {
        const active = selected.has(cat);
        return (
          <button
            key={cat}
            type="button"
            onClick={() => onToggle(cat)}
            className={clsx(
              "rounded-full px-3 py-1 text-xs transition border",
              active
                ? "bg-accent text-ink border-accent"
                : "bg-ink-soft text-slate-300 border-ink-muted hover:border-slate-500"
            )}
          >
            {CATEGORY_LABELS[cat]}
          </button>
        );
      })}
      {selected.size > 0 && (
        <button
          type="button"
          onClick={onClear}
          className="text-xs text-slate-400 hover:text-slate-200 underline-offset-2 hover:underline"
        >
          clear
        </button>
      )}
    </div>
  );
}

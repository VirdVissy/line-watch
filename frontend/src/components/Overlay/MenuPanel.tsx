"use client";

import clsx from "clsx";
import { useEffect, useRef } from "react";

import { CategoryFilter } from "@/components/Map/CategoryFilter";
import { ModelCard } from "@/components/Stats/ModelCard";
import { StatsSummary } from "@/components/Stats/StatsSummary";
import { CloseIcon, SearchIcon } from "@/components/ui/Icon";
import { Spinner } from "@/components/ui/Spinner";
import { VenueListItem } from "@/components/Venue/VenueListItem";
import type { Venue, VenueCategory } from "@/types";

interface Props {
  open: boolean;
  onClose: () => void;
  search: string;
  onSearch: (q: string) => void;
  categories: Set<VenueCategory>;
  onToggleCategory: (c: VenueCategory) => void;
  onClearCategories: () => void;
  venues: Venue[];
  selectedId: string | null;
  onSelect: (v: Venue) => void;
  isLoading: boolean;
  error: unknown;
  radiusM: number;
  onRefresh: () => void;
}

export function MenuPanel({
  open,
  onClose,
  search,
  onSearch,
  categories,
  onToggleCategory,
  onClearCategories,
  venues,
  selectedId,
  onSelect,
  isLoading,
  error,
  radiusM,
  onRefresh
}: Props) {
  const inputRef = useRef<HTMLInputElement>(null);

  // When the panel opens, send focus to the search box so keyboard flows are clean.
  useEffect(() => {
    if (open) {
      const t = window.setTimeout(() => inputRef.current?.focus(), 180);
      return () => window.clearTimeout(t);
    }
  }, [open]);

  // Close on Escape.
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  return (
    <>
      {/* Backdrop — dims the map without fully obscuring it. */}
      <div
        onClick={onClose}
        aria-hidden
        className={clsx(
          "fixed inset-0 z-20 bg-black/40 backdrop-blur-[2px] transition-opacity duration-200",
          open ? "opacity-100" : "pointer-events-none opacity-0"
        )}
      />

      <aside
        role="dialog"
        aria-label="venue menu"
        // inert removes the off-screen panel from tab order and click targets.
        inert={!open}
        className={clsx(
          "fixed left-3 top-3 bottom-3 z-30 flex w-[360px] max-w-[92vw] flex-col overflow-hidden rounded-2xl border border-ink-muted bg-ink/90 shadow-panel backdrop-blur-xl transition-transform duration-300 ease-[cubic-bezier(0.2,0.8,0.2,1)]",
          open ? "translate-x-0" : "-translate-x-[calc(100%+20px)]"
        )}
      >
        <header className="flex items-start justify-between gap-3 border-b border-ink-muted px-4 pb-3 pt-4">
          <div>
            <h1 className="text-base font-bold tracking-tight text-slate-50">
              Line Watch
            </h1>
            <p className="mt-0.5 text-[11px] text-slate-400">
              NYC wait times · live + ML forecast
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="close menu"
            className="rounded-md p-1 text-slate-400 transition hover:bg-ink-muted hover:text-slate-100"
          >
            <CloseIcon size={16} />
          </button>
        </header>

        <div className="border-b border-ink-muted px-4 py-3">
          <label className="relative block">
            <SearchIcon
              size={14}
              className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-500"
            />
            <input
              ref={inputRef}
              type="text"
              placeholder="search venue or neighborhood"
              value={search}
              onChange={(e) => onSearch(e.target.value)}
              className="w-full rounded-lg border border-ink-muted bg-ink-soft py-2 pl-9 pr-3 text-sm text-slate-100 placeholder:text-slate-500 transition focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/30"
            />
          </label>
          <div className="mt-3">
            <CategoryFilter
              selected={categories}
              onToggle={onToggleCategory}
              onClear={onClearCategories}
            />
          </div>
        </div>

        <StatsSummary />
        <ModelCard />

        <div className="flex items-center justify-between border-b border-ink-muted px-4 py-2 text-[11px] text-slate-400">
          <span>
            {isLoading && venues.length === 0 ? (
              <span className="inline-flex items-center gap-1.5">
                <Spinner size={10} /> loading
              </span>
            ) : (
              <>
                {venues.length} venue{venues.length === 1 ? "" : "s"}
                {radiusM > 0 && ` · ${(radiusM / 1000).toFixed(1)} km`}
              </>
            )}
          </span>
          <button
            type="button"
            onClick={onRefresh}
            className="text-slate-400 underline-offset-2 transition hover:text-slate-200 hover:underline"
          >
            refresh
          </button>
        </div>

        <div className="flex-1 space-y-2 overflow-y-auto px-3 py-3">
          {error ? (
            <div className="rounded-md border border-accent-hot/40 bg-accent-hot/10 px-3 py-2 text-xs text-accent-hot">
              Failed to load venues. Is the API running?
            </div>
          ) : null}
          {venues.map((v) => (
            <VenueListItem
              key={v.id}
              venue={v}
              selected={selectedId === v.id}
              onSelect={onSelect}
            />
          ))}
          {!isLoading && venues.length === 0 && !error && (
            <div className="rounded-lg border border-dashed border-ink-muted p-4 text-center text-xs text-slate-500">
              No venues match this filter.
            </div>
          )}
        </div>
      </aside>
    </>
  );
}

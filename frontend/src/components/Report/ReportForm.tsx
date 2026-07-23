"use client";

import { useState } from "react";

import { api, ApiError, NetworkError } from "@/lib/api";
import { Spinner } from "@/components/ui/Spinner";

function submitErrorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 429) return "Easy there — max 10 reports a minute. Try again shortly.";
    if (err.status === 404) return "This venue no longer exists. Refresh and try again.";
    if (err.status === 422) return "That report looks invalid — check the values and retry.";
    return `Submission failed (HTTP ${err.status}).`;
  }
  if (err instanceof NetworkError) return "Can't reach the API — is it running?";
  return "Submission failed. Please try again.";
}

interface Props {
  venueId: string;
  onSubmitted: () => void;
}

export function ReportForm({ venueId, onSubmitted }: Props) {
  const [waitMinutes, setWaitMinutes] = useState<number>(10);
  const [crowd, setCrowd] = useState<number>(3);
  const [cover, setCover] = useState<string>("");
  const [note, setNote] = useState<string>("");
  const [handle, setHandle] = useState<string>("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [okFlash, setOkFlash] = useState(false);
  const [flaggedNotice, setFlaggedNotice] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setFlaggedNotice(false);
    setSubmitting(true);
    try {
      const created = await api.submitReport({
        venue_id: venueId,
        wait_minutes: waitMinutes,
        crowd_level: crowd,
        cover_charge: cover ? Number(cover) : undefined,
        note: note || undefined,
        user_handle: handle || undefined
      });
      setOkFlash(true);
      setFlaggedNotice(created.is_outlier);
      setNote("");
      setCover("");
      onSubmitted();
      setTimeout(() => setOkFlash(false), 1600);
    } catch (err) {
      setError(submitErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-3">
      <div>
        <label className="mb-1 block text-[11px] uppercase tracking-wide text-slate-400">
          wait time: <span className="text-slate-200">{waitMinutes} min</span>
        </label>
        <input
          type="range"
          min={0}
          max={120}
          step={1}
          value={waitMinutes}
          onChange={(e) => setWaitMinutes(Number(e.target.value))}
          className="w-full accent-accent"
        />
        <div className="mt-1 flex justify-between text-[10px] text-slate-500">
          <span>0</span>
          <span>30</span>
          <span>60</span>
          <span>90</span>
          <span>120+</span>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3">
        <div>
          <label className="mb-1 block text-[11px] uppercase tracking-wide text-slate-400">
            crowd
          </label>
          <div className="flex gap-1">
            {[1, 2, 3, 4, 5].map((n) => (
              <button
                key={n}
                type="button"
                onClick={() => setCrowd(n)}
                className={`flex-1 rounded-md border py-1 text-xs ${
                  crowd === n
                    ? "border-accent bg-accent/10 text-accent"
                    : "border-ink-muted text-slate-300 hover:border-slate-500"
                }`}
              >
                {n}
              </button>
            ))}
          </div>
        </div>
        <div>
          <label className="mb-1 block text-[11px] uppercase tracking-wide text-slate-400">
            cover ($)
          </label>
          <input
            type="number"
            min={0}
            step={1}
            placeholder="optional"
            value={cover}
            onChange={(e) => setCover(e.target.value)}
            className="w-full rounded-md border border-ink-muted bg-ink-soft px-2 py-1.5 text-sm focus:border-accent focus:outline-none"
          />
        </div>
      </div>

      <div>
        <label className="mb-1 block text-[11px] uppercase tracking-wide text-slate-400">
          handle (optional)
        </label>
        <input
          type="text"
          maxLength={50}
          placeholder="e.g. eastvillager"
          value={handle}
          onChange={(e) => setHandle(e.target.value)}
          className="w-full rounded-md border border-ink-muted bg-ink-soft px-2 py-1.5 text-sm focus:border-accent focus:outline-none"
        />
      </div>

      <div>
        <label className="mb-1 block text-[11px] uppercase tracking-wide text-slate-400">
          note
        </label>
        <input
          type="text"
          maxLength={280}
          placeholder="line wraps the corner, moving fast"
          value={note}
          onChange={(e) => setNote(e.target.value)}
          className="w-full rounded-md border border-ink-muted bg-ink-soft px-2 py-1.5 text-sm focus:border-accent focus:outline-none"
        />
      </div>

      {error && <div className="text-xs text-accent-hot">{error}</div>}
      {flaggedNotice && (
        <div className="rounded-md border border-accent-warm/40 bg-accent-warm/10 px-2.5 py-1.5 text-[11px] text-accent-warm">
          Logged — but it&apos;s far off other recent reports, so it&apos;s excluded
          from the live median for now.
        </div>
      )}

      <button
        type="submit"
        disabled={submitting}
        className="flex w-full items-center justify-center gap-2 rounded-md bg-accent px-3 py-2 text-sm font-semibold text-ink transition hover:brightness-110 disabled:opacity-60"
      >
        {submitting && <Spinner size={12} />}
        {okFlash ? "thanks!" : "submit report"}
      </button>
    </form>
  );
}

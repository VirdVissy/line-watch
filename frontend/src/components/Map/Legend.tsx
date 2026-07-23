import { WAIT_BANDS } from "@/lib/format";

export function Legend() {
  return (
    <div className="rounded-full border border-ink-muted bg-ink/70 px-3 py-1.5 text-[11px] text-slate-300 shadow-glass backdrop-blur-xl">
      <div className="flex items-center gap-2.5">
        <span className="text-[10px] uppercase tracking-wider text-slate-500">
          wait min
        </span>
        <div className="flex items-center gap-2">
          {WAIT_BANDS.map((s) => (
            <div key={s.label} className="flex items-center gap-1">
              <span
                className="inline-block h-2 w-2 rounded-full"
                style={{ background: s.color, boxShadow: `0 0 6px ${s.color}80` }}
              />
              <span>{s.label}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

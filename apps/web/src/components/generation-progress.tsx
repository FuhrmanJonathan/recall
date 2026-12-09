"use client";

export type GenerationJob = {
  id: string;
  status: "running" | "done" | "failed";
  stage: "reading" | "generating" | "tagging" | "saving";
  elapsed_seconds: number;
  estimate_seconds: number;
  result: Record<string, unknown> | null;
  error: string | null;
  error_status: number | null;
};

const STAGES: { key: GenerationJob["stage"]; label: string }[] = [
  { key: "reading", label: "Reading your notes" },
  { key: "generating", label: "Writing flashcards" },
  { key: "tagging", label: "Grouping cards into tags" },
  { key: "saving", label: "Saving your deck and notes" },
];

function formatSeconds(seconds: number) {
  const s = Math.max(0, Math.round(seconds));
  return s < 60 ? `${s} sec` : `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, "0")} sec`;
}

export function GenerationProgress({ job, tagging }: { job: GenerationJob; tagging: boolean }) {
  const stages = STAGES.filter(stage => tagging || stage.key !== "tagging");
  const current = Math.max(0, stages.findIndex(stage => stage.key === job.stage));
  const { elapsed_seconds: elapsed, estimate_seconds: estimate } = job;
  const overdue = elapsed > estimate;
  // Time-based bar, never full until the deck is actually saved.
  const percent = job.status === "done" ? 100 : Math.min(95, Math.max(3, (elapsed / Math.max(estimate, 1)) * 100));

  return (
    <div role="status" aria-live="polite" className="rounded-xl border border-blue-200 bg-blue-50/60 p-5">
      <div className="flex items-baseline justify-between gap-4">
        <h3 className="text-lg font-semibold">Generating your deck…</h3>
        <span className="text-sm tabular-nums text-gray-600">{formatSeconds(elapsed)} elapsed</span>
      </div>
      <div className="mt-3 h-2.5 w-full overflow-hidden rounded-full bg-blue-100" aria-hidden="true">
        <div className="h-full rounded-full bg-accent transition-[width] duration-700 ease-out" style={{ width: `${percent}%` }} />
      </div>
      <p className="mt-2 text-sm text-gray-700">
        {overdue
          ? "Taking a little longer than usual. Still working, so there's no need to retry."
          : `About ${formatSeconds(estimate - elapsed)} left (estimated from your file size).`}
      </p>
      <ol className="mt-4 space-y-2">
        {stages.map((stage, index) => {
          const done = index < current || job.status === "done";
          const active = index === current && job.status === "running";
          return (
            <li key={stage.key} className={`flex items-center gap-2 text-sm ${done ? "text-emerald-800" : active ? "font-semibold text-gray-900" : "text-gray-500"}`}>
              <span aria-hidden="true" className={`inline-flex h-5 w-5 items-center justify-center rounded-full text-xs ${done ? "bg-emerald-100" : active ? "bg-blue-100" : "bg-gray-100"}`}>
                {done ? "✓" : active ? <span className="h-2 w-2 animate-pulse rounded-full bg-accent" /> : index + 1}
              </span>
              {stage.label}
            </li>
          );
        })}
      </ol>
      <p className="mt-4 text-sm text-gray-600">Keep this page open and your deck will open when it&apos;s ready. If you leave, generation keeps going and the deck will show up in My Decks.</p>
    </div>
  );
}

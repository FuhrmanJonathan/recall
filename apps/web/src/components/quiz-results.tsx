"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Card, btnPrimary, btnSecondary } from "@/components/ui";
import type { QuizRun } from "@/lib/quiz-session";
import { SourceButton } from "@/components/card-source";

function OriginalCard({ cardId }: { cardId: number }) {
  const [card, setCard] = useState<{ card_question: string; card_answer: string } | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  async function open() {
    setLoading(true);
    setError("");
    try {
      const response = await fetch(`/api/quiz/cards/${cardId}/question`, { cache: "no-store" });
      if (response.status === 404) {
        setError("The original card is no longer available.");
      } else if (!response.ok) {
        setError("Could not load the original card. Try again.");
      } else {
        setCard(await response.json());
      }
    } catch {
      setError("Could not load the original card. Try again.");
    } finally {
      setLoading(false);
    }
  }
  return <div className="mt-4">
    <div className="flex flex-wrap items-center gap-3">
      <button type="button" aria-expanded={!!card} disabled={loading} className={btnSecondary}
        onClick={() => card ? setCard(null) : void open()}>
        {loading ? "Loading flashcard…" : card ? "Hide flashcard" : "View flashcard"}
      </button>
      <SourceButton cardId={cardId} />
    </div>
    {error && <p role="status" className="mt-2 text-sm text-gray-600">{error}</p>}
    {card && <div className="mt-3 rounded-lg bg-gray-50 p-4 whitespace-pre-wrap break-words">
      <p className="font-semibold">{card.card_question}</p>
      <p className="mt-2">{card.card_answer}</p>
    </div>}
  </div>;
}

export default function QuizResults({ run }: { run: QuizRun }) {
  const router = useRouter();
  const [missedOnly, setMissedOnly] = useState(false);
  const [tag, setTag] = useState("");
  const [label, setLabel] = useState("");
  if (!run.summary || !run.attempts) return <p>This quiz has not been completed yet.</p>;
  const missed = run.summary.incorrect + run.summary.unanswered;
  const missedQuestions = run.exercises.filter((_, i) => run.attempts![i].result !== "correct");
  const tags = new Map<string, { deckId: number; deckTitle: string; name: string }>();
  for (const q of missedQuestions) {
    if (q.source_deck_id === undefined) continue;
    for (const name of q.tags ?? []) {
      tags.set(JSON.stringify([q.source_deck_id, name]), {
        deckId: q.source_deck_id, deckTitle: q.source_deck_title ?? "Deck", name,
      });
    }
  }
  const selectedTag = tags.get(tag);
  const labels = [...new Set(missedQuestions.flatMap(q => q.labels ?? []))].sort();
  const filtered = !!(tag || label);
  const matches = (q: QuizRun["exercises"][number]) =>
    (!selectedTag || (q.source_deck_id === selectedTag.deckId && q.tags?.includes(selectedTag.name)))
    && (!label || q.labels?.includes(label));
  const retryCount = missedQuestions.filter(matches).length;
  return <>
    <Card className="mt-6 p-6">
      <h2 className="text-2xl font-semibold">{run.mode === "missed" ? "Missed-question practice" : "Quiz results"}</h2>
      <p className="mt-2 text-sm text-gray-600">{new Date(run.completed_at!).toLocaleString()} · {run.question_count} questions</p>
      <p className="mt-4 text-3xl font-semibold">{run.summary.accuracy}% accuracy</p>
      <div className="mt-5 grid grid-cols-3 gap-3 text-center">
        {(["correct", "incorrect", "unanswered"] as const).map(key => <div key={key} className="rounded-lg bg-gray-50 p-3"><p className="text-2xl font-semibold">{run.summary![key]}</p><p className="capitalize">{key}</p></div>)}
      </div>
      <p className="mt-4 text-sm text-gray-600">Accuracy includes self-marked answers. Revealing an answer without answering counts as unanswered. Your SM-2 schedule is unchanged.</p>
      <div className="mt-5 flex flex-wrap gap-3">
        {missed > 0 && <button className={btnPrimary} disabled={!retryCount} onClick={() => {
          const params = new URLSearchParams({ retry: run.id, attempt: crypto.randomUUID() });
          if (selectedTag) {
            params.set("tag", selectedTag.name);
            params.set("tag_deck_id", String(selectedTag.deckId));
          }
          if (label) params.set("label", label);
          router.push(`/quiz?${params}`);
        }}>Retry missed questions ({retryCount})</button>}
        <button className={btnSecondary} onClick={() => router.push(`/quiz?repeat=${run.id}&attempt=${crypto.randomUUID()}`)}>Practice all again</button>
        {run.parent_id && <Link className={btnSecondary} href={`/quiz/history/${run.parent_id}`}>View previous attempt</Link>}
      </div>
      {run.parent_id && <p className="mt-3 text-sm text-gray-600">This is a separate attempt. Your previous score has not changed.</p>}
      {missed === 0 && <p className="mt-4 text-green-800">No missed questions in this attempt.</p>}
    </Card>
    <div className="mt-8 flex flex-wrap items-center justify-between gap-3"><h2 className="text-xl font-semibold">Answer review</h2><label className="flex items-center gap-2"><input type="checkbox" checked={missedOnly} onChange={e => setMissedOnly(e.target.checked)} />Only missed questions</label></div>
    <p className="mt-2 text-sm text-gray-600">These are the questions as they appeared in this attempt, even if the source cards change later.</p>
    {(tags.size > 0 || labels.length > 0) && <div className="mt-4 flex flex-wrap gap-4">
      {tags.size > 0 && <label>Card tag <select className="rounded border p-2" value={tag} onChange={e => setTag(e.target.value)}>
        <option value="">All tags</option>{[...tags].map(([key, item]) =>
          <option key={key} value={key}>{item.name} ({item.deckTitle}{[...tags.values()].some(other =>
            other.deckId !== item.deckId && other.deckTitle === item.deckTitle && other.name === item.name)
            ? ` #${item.deckId}` : ""})</option>)}
      </select></label>}
      {labels.length > 0 && <label>Deck label <select className="rounded border p-2" value={label} onChange={e => setLabel(e.target.value)}>
        <option value="">All labels</option>{labels.map(name => <option key={name}>{name}</option>)}
      </select></label>}
    </div>}
    <div className="mt-4 space-y-4">{run.exercises.map((q, i) => {
      const a = run.attempts![i];
      if ((missedOnly || filtered) && a.result === "correct") return null;
      if (!matches(q)) return null;
      return <Card key={i} className="p-6">
        <p className={`font-semibold ${a.result === "correct" ? "text-green-800" : a.result === "incorrect" ? "text-red-700" : "text-amber-800"}`}>Question {i + 1} · {a.result}{a.markedCorrect && a.result === "correct" ? " (self-marked)" : ""}</p>
        <p className="mt-3 whitespace-pre-wrap break-words font-medium">{q.context}</p>
        <p className="mt-2 whitespace-pre-wrap break-words">{q.before}<strong>________</strong>{q.after}</p>
        {q.options && <ol aria-label="Answer choices" className="mt-4 list-[upper-alpha] space-y-1 pl-7">
          {q.options.map(option => <li key={option} className="whitespace-pre-wrap break-words">
            {option}{option === q.answer && <strong> (Correct)</strong>}
            {option === a.text && <span> (Your choice)</span>}
          </li>)}
        </ol>}
        <p className="mt-4 whitespace-pre-wrap break-words">Your answer: {a.text.trim() || "No answer"}</p>
        <p className="mt-2 whitespace-pre-wrap break-words">Correct answer: <strong>{q.answer}</strong></p>
        {a.result !== "correct" && <OriginalCard cardId={q.source_card_id} />}
      </Card>;
    })}</div>
    {(missedOnly || filtered) && retryCount === 0 && <p className="mt-4">No missed questions match these filters.</p>}
  </>;
}

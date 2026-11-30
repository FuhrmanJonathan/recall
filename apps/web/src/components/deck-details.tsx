"use client";

import DeckCommunity from "@/components/deck-community";
import Link from "next/link";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { RequireAuth } from "@/components/auth";
import { Card, btnPrimary, btnSecondary } from "@/components/ui";
import type { CardImage } from "@/components/card-image";

type Flashcard = { id: number; question: string; answer: string; needs_review: boolean; images?: CardImage[] };
type Deck = { id: number; title: string; flashcards: Flashcard[] };

function Thumbs({ images, side }: { images?: CardImage[]; side: CardImage["side"] }) {
  const list = (images ?? []).filter((i) => i.side === side);
  if (!list.length) return null;
  return <div className="mt-4 flex flex-wrap gap-3">
    {list.map((i) => /* eslint-disable-next-line @next/next/no-img-element */
      <img key={i.id} src={`/api/images/${i.id}`} alt="" className="max-h-48 max-w-full rounded-lg border border-gray-200 object-contain" />)}
  </div>;
}

function Details({ deckId }: { deckId: string }) {
  const [deck, setDeck] = useState<Deck | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [flaggedOnly, setFlaggedOnly] = useState(false);
  const [revision, setRevision] = useState(0);
  const [isPublic, setIsPublic] = useState(false);
  const [description, setDescription] = useState("");
  const [subject, setSubject] = useState("");
  const [sharingLoading, setSharingLoading] = useState(true);
  const [savingSharing, setSavingSharing] = useState(false);
  const [published, setPublished] = useState(false);
  const [sharingMessage, setSharingMessage] = useState("");
  const [sharingError, setSharingError] = useState("");
  const router = useRouter();
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState("");

  async function deleteDeck() {
    setDeleting(true); setDeleteError("");
    try {
      const res = await fetch(`/api/decks/${encodeURIComponent(deckId)}`, { method: "DELETE", credentials: "include" });
      if (!res.ok && res.status !== 404) throw new Error("Could not delete this deck. Please try again.");
      router.push("/decks");
    } catch (e) {
      setDeleteError(e instanceof Error ? e.message : "Could not delete this deck.");
      setDeleting(false);
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setError("");
    fetch(`/api/decks/${encodeURIComponent(deckId)}`, { signal: controller.signal, cache: "no-store" })
      .then(async (res) => {
        if (!res.ok) throw new Error(res.status === 404 ? "This deck could not be found." : "Could not open this deck. Please try again.");
        const data: Deck = await res.json();
        if (!controller.signal.aborted) setDeck(data);
      })
      .catch((e) => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : "Could not open this deck."); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [deckId, revision]);
  useEffect(() => {
    const controller = new AbortController();

    setSharingLoading(true);
    setSharingError("");

    async function loadSharing() {
      try {
        const response = await fetch(
          `/api/decks/${encodeURIComponent(deckId)}/sharing`,
          {
            signal: controller.signal,
            credentials: "include",
          }
        );

        if (!response.ok) {
          throw new Error("Could not load sharing settings.");
        }

        const data = await response.json();

        if (!controller.signal.aborted) {
          setIsPublic(data.is_public); setPublished(data.is_public);
          setDescription(data.description);
          setSubject(data.subject);
        }
      } catch {
        if (!controller.signal.aborted) {
          setSharingError("Could not load sharing settings.");
        }
      } finally {
        if (!controller.signal.aborted) {
          setSharingLoading(false);
        }
      }
    }

    void loadSharing();
    return () => controller.abort();
  }, [deckId, revision]);

  async function saveSharing() {
    setSavingSharing(true);
    setSharingMessage("");
    setSharingError("");

    try {
      const response = await fetch(
        `/api/decks/${encodeURIComponent(deckId)}/sharing`,
        {
          method: "PUT",
          credentials: "include",
          headers: {
            "Content-Type": "application/json",
          },
          body: JSON.stringify({
            is_public: isPublic,
            description,
            subject,
          }),
        }
      );

      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Error(
          typeof data.detail === "string"
            ? data.detail
            : "Could not save sharing settings."
        );
      }

      setPublished(isPublic);
      setSharingMessage("Sharing settings saved!");
    } catch (e) {
      setSharingError(
        e instanceof Error ? e.message : "Could not save settings."
      );
    } finally {
      setSavingSharing(false);
    }
  }

  if (loading) return <p role="status" className="py-20 text-center text-gray-600">Opening your deck…</p>;
  if (!deck || error) return <Card className="p-8"><p role="alert" className="text-red-800">{error}</p><div className="mt-5 flex gap-3"><button onClick={() => setRevision((v) => v + 1)} className={btnPrimary}>Try again</button><Link href="/decks" className={btnSecondary}>My Decks</Link></div></Card>;

  const flagged = deck.flashcards.filter((card) => card.needs_review).length;
  const cards = deck.flashcards.map((card, index) => ({ ...card, index })).filter((card) =>
    (!flaggedOnly || card.needs_review) && `${card.question} ${card.answer}`.toLowerCase().includes(query.trim().toLowerCase())
  );
  return <section>
    <Link href="/decks" className="text-sm font-medium text-gray-600 hover:text-accent">← All decks</Link>
    <div className="mt-6 rounded-2xl border border-blue-100 bg-feature p-6 sm:p-9">
      <div className="flex flex-wrap items-start justify-between gap-6">
        <div className="min-w-0 max-w-2xl"><h1 className="mt-3 break-words text-3xl font-semibold leading-tight tracking-tight sm:text-4xl">{deck.title}</h1><p className="mt-4 text-base text-gray-700">{deck.flashcards.length} flashcards {flagged > 0 && <><span className="mx-2 text-gray-500">·</span>{flagged} need checking</>}</p></div>
        <div className="flex flex-wrap gap-3"><Link href={`/decks?add_notes=${deck.id}`} className={btnSecondary}>Add notes to this deck</Link><a href={`/api/csv/decks/${deck.id}/export`} className={btnSecondary}>Export CSV</a><Link href={`/decks/${deck.id}/edit`} className={btnSecondary}>Edit deck</Link>{deck.flashcards.length > 0 && <Link href={`/cards?deck=${deck.id}`} className={btnPrimary}>Study this deck →</Link>}</div>
      </div>
    </div>

  <Card className="mt-6 p-6">
    <h2 className="text-xl font-semibold">Sharing Settings</h2>
    <p className="mt-2 text-sm text-gray-600">
      Choose whether other students can discover and copy this deck.
    </p>

    {sharingLoading ? (
      <p className="mt-4 text-sm text-gray-600">
        Loading sharing settings…
      </p>
    ) : (
      <div className="mt-5 space-y-4">
        <label className="flex items-center gap-3">
          <input
            type="checkbox"
            checked={isPublic}
            onChange={(e) => {
              setIsPublic(e.target.checked);
              setSharingMessage("");
            }}
            className="h-4 w-4"
          />
          <span>Make this deck public</span>
        </label>

        <label className="block">
          <span className="text-sm font-medium">Subject</span>
          <input
            type="text"
            maxLength={100}
            value={subject}
            onChange={(e) => setSubject(e.target.value)}
            placeholder="e.g. Economics"
            className="mt-2 w-full rounded-lg border border-gray-300 p-3"
          />
        </label>

        <label className="block">
          <span className="text-sm font-medium">Description</span>
          <textarea
            maxLength={1000}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="What is this deck about?"
            className="mt-2 w-full rounded-lg border border-gray-300 p-3"
            rows={3}
          />
        </label>

        <button
          type="button"
          onClick={saveSharing}
          disabled={savingSharing}
          className={btnPrimary}
        >
          {savingSharing ? "Saving…" : "Save Sharing Settings"}
        </button>
      </div>
    )}

    {sharingMessage && (
      <p role="status" className="mt-3 text-sm text-green-700">
        {sharingMessage}
      </p>
    )}

    {sharingError && (
      <p role="alert" className="mt-3 text-sm text-red-700">
        {sharingError}
      </p>
    )}
  </Card>

    {published && <Card className="mt-6 p-6"><DeckCommunity key={deck.id} deckId={deck.id} /></Card>}

  <Card className="mt-6 p-6">
    <h2 className="text-xl font-semibold">Delete deck</h2>
    {!confirmDelete ? <>
      <p className="mt-2 text-sm text-gray-600">Removes this deck, its cards, and their review history.</p>
      <button onClick={() => { setConfirmDelete(true); setDeleteError(""); }} className="mt-4 rounded-xl border border-red-200 px-4 py-2.5 text-sm font-semibold text-red-700 hover:bg-red-50">Delete deck</button>
    </> : <div role="alert" className="mt-3 rounded-xl border border-red-200 bg-red-50 p-4">
      <p className="text-sm text-red-900">Delete “{deck.title}” and its {deck.flashcards.length} {deck.flashcards.length === 1 ? "card" : "cards"}? This can’t be undone.</p>
      <div className="mt-3 flex flex-wrap gap-3">
        <button disabled={deleting} onClick={() => void deleteDeck()} className="rounded-xl bg-red-700 px-4 py-2.5 text-sm font-semibold text-white hover:bg-red-800 disabled:opacity-60">{deleting ? "Deleting…" : "Yes, delete it"}</button>
        <button disabled={deleting} onClick={() => setConfirmDelete(false)} className={btnSecondary}>Cancel</button>
      </div>
    </div>}
    {deleteError && <p role="alert" className="mt-3 text-sm text-red-700">{deleteError}</p>}
  </Card>

    <div className="mb-5 mt-10 flex flex-wrap items-end justify-between gap-4">
      <div><h2 className="text-2xl font-semibold tracking-tight">Cards in this deck</h2></div>
      <Link href={`/decks/${deck.id}/edit?add=1`} className={btnSecondary}>+ Add a card</Link>
    </div>
    <div className="mb-6 flex flex-wrap items-center justify-between gap-4">
      <label className="w-full sm:max-w-sm"><span className="sr-only">Search this deck</span><input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search questions and answers" className="w-full rounded-xl border border-gray-300 bg-white px-4 py-3 text-base" /></label>
      <label className="flex items-center gap-2 text-sm text-gray-700"><input type="checkbox" checked={flaggedOnly} onChange={(e) => setFlaggedOnly(e.target.checked)} className="h-4 w-4 accent-blue-700" />Needs checking ({flagged})</label>
    </div>
    <div className="space-y-4">
      {cards.map((card) => <article key={card.id} className="rounded-2xl border border-gray-200 bg-white p-5 sm:p-7">
        <div className="mb-5 flex items-center justify-between gap-3"><span className="text-sm font-semibold text-gray-600">Card {String(card.index + 1).padStart(2, "0")}</span>{card.needs_review && <span className="rounded-full bg-amber-50 px-3 py-1 text-sm font-medium text-amber-900">Needs checking</span>}</div>
        <div className="grid gap-6 md:grid-cols-2 md:gap-10">
          <div><p className="mb-2 text-sm font-semibold text-accent">Question</p><h3 className="whitespace-pre-wrap break-words text-lg font-semibold leading-8">{card.question}</h3><Thumbs images={card.images} side="question" /></div>
          <div className="border-t border-gray-100 pt-5 md:border-l md:border-t-0 md:pl-8 md:pt-0"><p className="mb-2 text-sm font-semibold text-gray-600">Answer</p><p className="whitespace-pre-wrap break-words text-base leading-8 text-gray-700">{card.answer}</p><Thumbs images={card.images} side="answer" /></div>
        </div>
        <div className="mt-5 border-t border-gray-100 pt-4"><Link aria-label={`Edit card ${card.index + 1}`} href={`/decks/${deck.id}/edit?card=${card.id}`} className="inline-flex items-center gap-2 text-sm font-semibold text-accent hover:underline">Edit card <span aria-hidden="true">↗</span></Link></div>
      </article>)}
      {!cards.length && <Card className="p-10 text-center"><h3 className="text-lg font-semibold">{deck.flashcards.length ? "No matching cards" : "This deck is ready for its first card"}</h3><p className="mt-2 text-gray-600">{deck.flashcards.length ? "Try another search or turn off the review filter." : "Add a question and answer to get started."}</p></Card>}
    </div>
  </section>;
}

export default function DeckDetails({ deckId }: { deckId: string }) {
  return <RequireAuth><Details key={deckId} deckId={deckId} /></RequireAuth>;
}
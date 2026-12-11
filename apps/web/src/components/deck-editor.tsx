"use client";

import Link from "next/link";
import Yogo from "@/components/yogo";
import { useEffect, useRef, useState } from "react";
import { useLeaveGuard } from "@/components/use-leave-guard";
import { RequireAuth, useAuth } from "@/components/auth";
import { Card, btnPrimary, btnSecondary } from "@/components/ui";
import { ImageAttach, validateImage, uploadCardImage, deleteCardImage, pastedImage, type CardImage } from "@/components/card-image";
import { ChipInput } from "@/components/chip-input";
import { LabelChip, ColorPicker, PALETTE, defaultColor, type LabelInfo } from "@/components/card-labels";

const field = "w-full rounded-xl border border-gray-200 bg-white px-4 py-3 text-base text-ink placeholder:text-gray-500";

type Flashcard = { id?: number; question: string; answer: string; needs_review: boolean; tags: LabelInfo[]; images?: CardImage[] };
type Deck = { id: number; title: string; version: number; labels: LabelInfo[]; flashcards: Flashcard[] };
type PaletteTarget = { kind: "labels" | "tags"; name: string } | null;

const blankCard = (): Flashcard => ({ question: "", answer: "", needs_review: false, tags: [], images: [] });

// Accepts plain strings (old drafts, old /api/labels) or {name, color} objects.
const asInfo = (v: string | LabelInfo): LabelInfo => (typeof v === "string" ? { name: v, color: defaultColor(v) } : v);

// Fills in anything missing so the rest of the editor can rely on the new shape.
const normalizeDeck = (d: Deck): Deck => ({
  ...d,
  labels: (d.labels ?? []).map(asInfo),
  flashcards: (d.flashcards ?? []).map((c) => ({ ...c, tags: (c.tags ?? []).map(asInfo), images: c.images ?? [] })),
});

function Editor({ deckId }: { deckId: string }) {
  const { user } = useAuth();
  const draftKey = `recall:deck-draft:${user?.id}:${deckId}`;
  const [fromStudy, setFromStudy] = useState(false);
  const [conflict, setConflict] = useState(false);
  const [deck, setDeck] = useState<Deck | null>(null);
  const [saved, setSaved] = useState("");
  const [active, setActive] = useState(0);
  const [query, setQuery] = useState("");
  const [flaggedOnly, setFlaggedOnly] = useState(false);
  const [preview, setPreview] = useState(false);
  const [flipped, setFlipped] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [draftStored, setDraftStored] = useState(false);
  const [revision, setRevision] = useState(0);
  const [removed, setRemoved] = useState<{ card: Flashcard; index: number } | null>(null);
  const [imageBusy, setImageBusy] = useState(false);
  const [imageError, setImageError] = useState("");
  const [allLabels, setAllLabels] = useState<LabelInfo[]>([]);
  const [paletteFor, setPaletteFor] = useState<PaletteTarget>(null);
  const [colorError, setColorError] = useState("");
  const [tagFilter, setTagFilter] = useState("");
  // Bulk tag editing: pick several cards, then add or remove a tag on all of them.
  const [selecting, setSelecting] = useState(false);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [bulkTag, setBulkTag] = useState("");
  // Chat with AI about the cards. Its changes land as unsaved edits the student reviews.
  const [aiOpen, setAiOpen] = useState(false);
  const [aiInput, setAiInput] = useState("");
  const [aiBusy, setAiBusy] = useState(false);
  const [aiError, setAiError] = useState("");
  const [aiLog, setAiLog] = useState<{ role: "student" | "assistant"; text: string }[]>([]);
  const [aiUndo, setAiUndo] = useState<{ deck: Deck; active: number } | null>(null);
  const [aiScope, setAiScope] = useState<"deck" | "card" | "picked">("deck");
  const lock = useRef(false);
  const questionRef = useRef<HTMLTextAreaElement>(null);
  const dirty = !!deck && JSON.stringify(deck) !== saved;
  useLeaveGuard(dirty, saving);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setError("");
    fetch(`/api/decks/${encodeURIComponent(deckId)}`, { signal: controller.signal, cache: "no-store" })
      .then(async (res) => {
        if (!res.ok) throw new Error(res.status === 404 ? "This deck could not be found." : "Could not load this deck. Please try again.");
        const next = normalizeDeck(await res.json());
        if (!controller.signal.aborted) {
          setSaved(JSON.stringify(next));
          const params = new URLSearchParams(window.location.search);
          setFromStudy(params.get("from") === "study");
          let working = next;
          let fallbackActive = 0;
          let restored: { deck: Deck; active: number } | null = null;
          try { restored = JSON.parse(sessionStorage.getItem(draftKey) ?? "null"); } catch { /* Storage may be unavailable. */ }
          if (restored?.deck?.id === next.id && Array.isArray(restored.deck.flashcards) && typeof restored.deck.version === "number") {
            // Images change on the server immediately, so always take them from the fresh load.
            const fresh = new Map<number | undefined, CardImage[]>(
              next.flashcards.map((c) => [c.id, c.images ?? []] as [number | undefined, CardImage[]]));
            const draft = normalizeDeck(restored.deck);
            working = { ...draft, flashcards: draft.flashcards.map((c) => ({ ...c, images: c.id ? fresh.get(c.id) ?? [] : [] })) };
            fallbackActive = Math.max(0, Math.min(restored.active || 0, working.flashcards.length - 1));
            setMessage("Unsaved draft restored.");
            if (working.version !== next.version) {
              setConflict(true); setError("This deck changed while you were away. Your draft is still here. Copy anything you need, then reload the latest deck.");
            }
          }
          // Explicit card/add links take priority over the last card in a restored draft.
          if (params.get("add") === "1" && working.flashcards.length < 1000) {
            setDeck({ ...working, flashcards: [...working.flashcards, blankCard()] });
            setActive(working.flashcards.length);
            const nextUrl = new URL(window.location.href); nextUrl.searchParams.delete("add");
            window.history.replaceState(window.history.state, "", nextUrl.pathname + nextUrl.search);
            requestAnimationFrame(() => questionRef.current?.focus());
          } else {
            setDeck(working);
            const selected = Number(params.get("card"));
            const selectedIndex = working.flashcards.findIndex((card) => card.id === selected);
            setActive(selectedIndex < 0 ? fallbackActive : selectedIndex);
          }
        }
      })
      .catch((e) => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : "Could not load deck."); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [deckId, revision, draftKey]);

  useEffect(() => {
    if (!deck || loading || !saved) return;
    try {
      if (dirty) { sessionStorage.setItem(draftKey, JSON.stringify({ deck, active })); setDraftStored(true); }
      else { sessionStorage.removeItem(draftKey); setDraftStored(false); }
    } catch { setDraftStored(false); }
  }, [deck, active, dirty, loading, saved, draftKey]);

  // The user's known label names and colors, for autocomplete. Accepts strings or objects.
  useEffect(() => {
    fetch("/api/labels", { cache: "no-store" })
      .then((r) => (r.ok ? r.json() : []))
      .then((list: (string | LabelInfo)[]) => setAllLabels(Array.isArray(list) ? list.map(asInfo) : []))
      .catch(() => {});
  }, [revision]);

  function reloadLatest() {
    if (dirty && !window.confirm("Reload the latest saved deck and discard your unsaved draft?")) return;
    try { sessionStorage.removeItem(draftKey); } catch { /* Storage may be unavailable. */ }
    setConflict(false); setDeck(null); setRemoved(null); setMessage(""); setRevision((value) => value + 1);
  }

  function updateCard(changes: Partial<Flashcard>) {
    if (!deck || saving) return;
    setDeck({ ...deck, flashcards: deck.flashcards.map((card, i) => i === active ? { ...card, ...changes } : card) });
    setMessage("");
  }
  function selectCard(index: number) { setActive(index); setFlipped(false); setImageError(""); }
  function addCard() {
    if (!deck || deck.flashcards.length >= 1000) return;
    setDeck({ ...deck, flashcards: [...deck.flashcards, blankCard()] });
    setPicked(new Set());
    selectCard(deck.flashcards.length); setQuery(""); setFlaggedOnly(false); setTagFilter(""); setPreview(false); setMessage("");
    requestAnimationFrame(() => questionRef.current?.focus());
  }
  function removeCard() {
    if (!deck) return;
    setRemoved({ card: deck.flashcards[active], index: active }); setPicked(new Set());
    setDeck({ ...deck, flashcards: deck.flashcards.filter((_, i) => i !== active) });
    selectCard(Math.max(0, Math.min(active, deck.flashcards.length - 2))); setMessage("");
  }
  function undoRemove() {
    if (!deck || !removed) return;
    const cards = [...deck.flashcards]; cards.splice(removed.index, 0, removed.card);
    setDeck({ ...deck, flashcards: cards }); selectCard(removed.index); setRemoved(null); setPicked(new Set());
  }
  function reset() {
    if (!dirty || window.confirm("Discard all unsaved edits, including added and removed cards?")) {
      setDeck(JSON.parse(saved)); selectCard(0); setRemoved(null); setConflict(false); setError(""); setMessage("");
    }
  }

  // Images save immediately, so patch BOTH `deck` and `saved`. Otherwise "dirty" would flip.
  function patchImages(cardId: number, update: (imgs: CardImage[]) => CardImage[]) {
    const apply = (d: Deck): Deck => ({ ...d, flashcards: d.flashcards.map((c) => c.id === cardId ? { ...c, images: update(c.images ?? []) } : c) });
    setDeck((d) => (d ? apply(d) : d));
    setSaved((s) => JSON.stringify(apply(JSON.parse(s))));
  }
  async function attach(side: CardImage["side"], file: File) {
    const target = deck?.flashcards[active];
    if (!target?.id) { setImageError("Save the deck first, then add images to this new card."); return; }
    const problem = validateImage(file);
    if (problem) { setImageError(problem); return; }
    setImageBusy(true); setImageError("");
    try { const img = await uploadCardImage(target.id, side, file); patchImages(target.id, (imgs) => [...imgs, img]); }
    catch (e) { setImageError(e instanceof Error ? e.message : "Could not upload image."); }
    finally { setImageBusy(false); }
  }
  async function detach(id: number) {
    const cardId = deck?.flashcards[active]?.id;
    if (!cardId) return;
    setImageBusy(true); setImageError("");
    try { await deleteCardImage(id); patchImages(cardId, (imgs) => imgs.filter((i) => i.id !== id)); }
    catch (e) { setImageError(e instanceof Error ? e.message : "Could not remove image."); }
    finally { setImageBusy(false); }
  }

  async function save() {
    if (!deck || lock.current || conflict) return;
    if (!deck.title.trim()) { setError("Give your deck a title before saving."); return; }
    const invalid = deck.flashcards.findIndex((card) => !card.question.trim() || !card.answer.trim());
    if (invalid !== -1) {
      selectCard(invalid); setQuery(""); setFlaggedOnly(false); setTagFilter(""); setPreview(false);
      setError(`Card ${invalid + 1} needs both a question and an answer.`); return;
    }
    lock.current = true; setSaving(true); setError(""); setMessage("");
    try {
      const res = await fetch(`/api/decks/${deck.id}`, {
        method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title: deck.title, version: deck.version, labels: deck.labels, flashcards: deck.flashcards }),
      });
      const body = await res.json().catch(() => ({}));
      if (res.status === 409) setConflict(true);
      if (!res.ok) throw new Error(typeof body.detail === "string" ? body.detail : "Could not save your changes. Your edits are still here; please try again.");
      const next = normalizeDeck(body);
      setDeck(next); setSaved(JSON.stringify(next)); setRemoved(null); setConflict(false); setMessage("All changes saved.");
      try { sessionStorage.removeItem(draftKey); } catch { /* Storage may be unavailable. */ }
    } catch (e) { setError(e instanceof Error ? e.message : "Could not save your changes."); }
    finally { lock.current = false; setSaving(false); }
  }

  if (loading) return <Card className="p-12 text-center"><p role="status" className="text-gray-500">Opening your deck…</p></Card>;
  if (!deck) return <Card className="mx-auto max-w-lg p-8"><h1 className="text-xl font-semibold">Let’s try that again</h1><p role="alert" className="mt-3 text-red-700">{error}</p><div className="mt-6 flex gap-3"><button onClick={() => setRevision((v) => v + 1)} className={btnPrimary}>Try again</button><Link href="/decks" className={btnSecondary}>My decks</Link></div></Card>;

  const card = deck.flashcards[active];

  // Tags only exist inside this deck, so suggestions and colors come from this deck's own cards.
  const tagColors = new Map(deck.flashcards.flatMap((c) => c.tags).map((t) => [t.name, t.color]));
  const deckTags = [...tagColors.keys()].sort();
  const activeTag = deckTags.includes(tagFilter) ? tagFilter : "";
  const labelColor = (n: string) => deck.labels.find((l) => l.name === n)?.color || allLabels.find((l) => l.name === n)?.color || defaultColor(n);
  const tagColor = (n: string) => tagColors.get(n) || defaultColor(n);

  const cleanTag = (raw: string) => raw.trim().replace(/^#/, "").toLowerCase().replace(/\s+/g, " ").replace(/,/g, " ").slice(0, 40).trim();
  function togglePick(index: number) {
    setPicked((p) => { const next = new Set(p); if (next.has(index)) next.delete(index); else next.add(index); return next; });
  }
  function applyBulkTag(action: "add" | "remove") {
    if (!deck || saving || !picked.size) return;
    const name = cleanTag(bulkTag);
    if (!name) { setError("Type a tag name first."); return; }
    let changed = 0; let full = 0;
    const flashcards = deck.flashcards.map((c, i) => {
      if (!picked.has(i)) return c;
      const has = c.tags.some((t) => t.name === name);
      if (action === "remove") { if (has) changed++; return has ? { ...c, tags: c.tags.filter((t) => t.name !== name) } : c; }
      if (has) return c;
      if (c.tags.length >= 10) { full++; return c; }
      changed++; return { ...c, tags: [...c.tags, { name, color: tagColor(name) }] };
    });
    setDeck({ ...deck, flashcards }); setError("");
    setMessage(`${action === "add" ? "Added" : "Removed"} #${name} ${action === "add" ? "to" : "from"} ${changed} card${changed === 1 ? "" : "s"}${full ? ` (${full} already had 10 tags)` : ""}. Save to keep it.`);
  }

  async function askAi(text?: string) {
    const instruction = (text ?? aiInput).trim();
    if (!deck || aiBusy || saving || !instruction) return;
    const focus = aiScope === "card" ? [active] : aiScope === "picked" ? [...picked] : [];
    setAiBusy(true); setAiError("");
    setAiLog((log) => [...log, { role: "student", text: instruction }]); setAiInput("");
    try {
      const res = await fetch(`/api/decks/${deck.id}/ai-edit`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          instruction, focus, history: aiLog.slice(-10),
          cards: deck.flashcards.slice(0, 400).map((c, ref) => ({ ref, question: c.question.slice(0, 5000), answer: c.answer.slice(0, 5000), tags: c.tags.map((t) => t.name).slice(0, 10) })),
        }),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(typeof body.detail === "string" ? body.detail : "The AI could not edit your cards. Please try again.");
      const edits = new Map<number, { question: string; answer: string; tags: string[] }>((body.edits ?? []).map((e: { ref: number; question: string; answer: string; tags: string[] }) => [e.ref, e]));
      const deletes = new Set<number>(body.deletes ?? []);
      const asTags = (names: string[], old: LabelInfo[]) => names.map((n) => old.find((t) => t.name === n) ?? { name: n, color: tagColor(n) });
      const kept = deck.flashcards.map((c, i) => {
        const e = edits.get(i);
        return e ? { ...c, question: e.question, answer: e.answer, tags: asTags(e.tags, c.tags) } : c;
      }).filter((_, i) => !deletes.has(i));
      const added: Flashcard[] = (body.new_cards ?? []).map((c: { question: string; answer: string; tags: string[] }) => ({ ...blankCard(), question: c.question, answer: c.answer, tags: asTags(c.tags, []) }));
      const flashcards = [...kept, ...added].slice(0, 1000);
      const counts = [edits.size && `${edits.size} edited`, added.length && `${added.length} added`, deletes.size && `${deletes.size} removed`].filter(Boolean).join(", ");
      if (edits.size || added.length || deletes.size) {
        setAiUndo({ deck, active });
        setDeck({ ...deck, flashcards });
        const firstEdited = [...edits.keys()].filter((i) => !deletes.has(i)).sort((a, b) => a - b)[0];
        // Jump to the first changed card so the student sees the edit right away.
        const nextActive = firstEdited !== undefined ? firstEdited - [...deletes].filter((d) => d < firstEdited).length
          : added.length ? kept.length : Math.min(active, flashcards.length - 1);
        selectCard(Math.max(0, nextActive)); setPicked(new Set()); setRemoved(null);
        setMessage(`AI changes: ${counts}. Review them, then save.`);
      }
      setAiLog((log) => [...log, { role: "assistant", text: `${body.reply ?? "Done."}${counts ? ` (${counts})` : ""}` }]);
    } catch (e) {
      setAiError(e instanceof Error ? e.message : "The AI could not edit your cards.");
    } finally { setAiBusy(false); }
  }
  function undoAi() {
    if (!aiUndo) return;
    setDeck(aiUndo.deck); selectCard(aiUndo.active); setAiUndo(null); setPicked(new Set());
    setAiLog((log) => [...log, { role: "assistant", text: "Undid my last change." }]);
    setMessage("");
  }

  const recolor = (list: LabelInfo[], name: string, color: string) => list.map((x) => (x.name === name ? { ...x, color } : x));
  function applyColor(d: Deck, kind: "labels" | "tags", name: string, color: string): Deck {
    return kind === "labels"
      ? { ...d, labels: recolor(d.labels, name, color) }
      : { ...d, flashcards: d.flashcards.map((c) => ({ ...c, tags: recolor(c.tags, name, color) })) };
  }
  // Color saves immediately, so patch BOTH deck and saved to keep "dirty" honest.
  async function changeColor(kind: "labels" | "tags", name: string, color: string) {
    const prev = kind === "labels" ? labelColor(name) : tagColor(name);
    const apply = (c: string) => {
      setDeck((d) => (d ? applyColor(d, kind, name, c) : d));
      setSaved((s) => JSON.stringify(applyColor(JSON.parse(s), kind, name, c)));
      if (kind === "labels") setAllLabels((l) => l.some((x) => x.name === name) ? recolor(l, name, c) : [...l, { name, color: c }]);
    };
    apply(color); setPaletteFor(null); setColorError("");
    try {
      const url = kind === "labels" ? "/api/labels/color" : `/api/decks/${deck!.id}/tags/color`;
      const res = await fetch(url, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name, color }) });
      if (!res.ok) throw new Error();
    } catch { apply(prev); setColorError("Could not change that color. Please try again."); }
  }
  const chip = (kind: "labels" | "tags", name: string, color: string, remove: () => void) =>
    <LabelChip name={kind === "tags" ? `#${name}` : name} color={color}>
      <button type="button" aria-label={`Change color of ${name}`} onClick={() => setPaletteFor(paletteFor?.name === name && paletteFor.kind === kind ? null : { kind, name })}
        className="h-3 w-3 rounded-full border border-black/20" style={{ backgroundColor: PALETTE[color]?.fg }} />
      <button type="button" aria-label={`Remove ${name}`} onClick={remove} className="leading-none">×</button>
    </LabelChip>;

  const flagged = deck.flashcards.filter((c) => c.needs_review).length;
  const visible = deck.flashcards.map((c, index) => ({ ...c, index })).filter((c) =>
    (!flaggedOnly || c.needs_review) &&
    (!activeTag || c.tags.some((t) => t.name === activeTag)) &&
    `${c.question} ${c.answer} ${c.tags.map((t) => t.name).join(" ")}`.toLowerCase().includes(query.toLowerCase()));
  const shownSide = flipped ? "answer" : "question";
  const shownImages = (card?.images ?? []).filter((i) => i.side === shownSide);

  return <section>
    <div className="mb-8 flex flex-wrap items-center justify-between gap-5">
      <div>
        <nav aria-label="Breadcrumb" className="mb-4 flex items-center gap-2 text-sm text-gray-600"><Link href="/decks" className="hover:text-accent">My Decks</Link><span>/</span><Link href={`/decks/${deck.id}`} className="hover:text-accent">Deck details</Link><span>/</span><span className="font-medium text-ink">Edit</span></nav>
        <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">Edit your deck</h1>
        <p className="mt-2 text-base text-gray-600">Choose a card to edit its question and answer.</p>
      </div>
      <div className="flex items-center gap-3"><Link href={fromStudy ? "/cards?resume=1" : `/decks/${deck.id}`} className={btnSecondary}>{fromStudy ? "Return to study" : "Back to deck"}</Link><button onClick={() => void save()} disabled={saving || !dirty || conflict} className={btnPrimary}>{saving ? "Saving…" : "Save changes"}</button></div>
    </div>
    <Card className="mb-6 p-5 sm:p-6">
      <div className="grid items-center gap-4 sm:grid-cols-[1fr_auto]">
        <div><label htmlFor="deck-title" className="text-sm font-semibold  text-gray-500">Deck title</label><input id="deck-title" value={deck.title} maxLength={200} disabled={saving} onChange={(e) => { setDeck({ ...deck, title: e.target.value }); setMessage(""); }} className="mt-2 block w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-lg font-semibold" /></div>
        <div className="flex flex-wrap gap-2 text-sm"><span className="rounded-full bg-blue-50 px-3 py-2 font-medium text-accent">{deck.flashcards.length} cards</span>{flagged > 0 && <span className="rounded-full bg-amber-50 px-3 py-2 text-amber-900">{flagged} to check</span>}</div>
      </div>
      <div className="mt-5 border-t border-gray-100 pt-5">
        <ChipInput id="deck-labels" label="Deck labels" value={deck.labels.map((l) => l.name)} disabled={saving}
          onChange={(names) => { setDeck({ ...deck, labels: names.map((n) => deck.labels.find((l) => l.name === n) ?? { name: n, color: labelColor(n) }) }); setMessage(""); }}
          suggestions={allLabels.map((l) => l.name)} placeholder="biology, science…"
          renderChip={(n, remove) => chip("labels", n, labelColor(n), remove)} />
        {paletteFor?.kind === "labels" && <div className="mt-3"><ColorPicker title={`${paletteFor.name} (every deck with this label)`}
          current={labelColor(paletteFor.name)} onPick={(k) => void changeColor("labels", paletteFor.name, k)} /></div>}
      </div>
    </Card>
    {error && <div role="alert" className="mb-4 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800"><p>{error}</p>{conflict && <button disabled={saving} onClick={reloadLatest} className={`mt-3 ${btnSecondary}`}>Reload latest deck</button>}</div>}
    {colorError && <div role="alert" className="mb-4 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800">{colorError}</div>}
    {removed && <div role="status" className="mb-4 flex items-center justify-between gap-3 rounded-xl border border-blue-100 bg-blue-50 p-4 text-sm"><span>Card removed. Save to apply this change; its review history will also be deleted.</span><button disabled={saving} onClick={undoRemove} className="font-semibold text-accent">Undo</button></div>}
    <div className="grid items-start gap-6 lg:grid-cols-[300px_minmax(0,1fr)]">
      <aside className="hidden lg:block min-w-0 rounded-2xl border border-gray-200 bg-white p-5 lg:sticky lg:top-6">
        <div className="flex items-center justify-between gap-2"><h2 className="font-semibold">Your cards</h2><div className="flex gap-2"><button disabled={saving || !deck.flashcards.length} aria-pressed={selecting} onClick={() => { setSelecting(!selecting); setPicked(new Set()); }} className={`rounded-lg px-3 py-2 text-sm font-semibold ${selecting ? "bg-accent text-white" : "border border-gray-300 text-gray-700 hover:bg-gray-50"}`}>{selecting ? "Done" : "Select"}</button><button disabled={saving || deck.flashcards.length >= 1000} onClick={addCard} className="rounded-lg bg-blue-50 px-3 py-2 text-sm font-semibold text-accent">+ Add</button></div></div>
        {selecting && <div className="mt-4 rounded-xl border border-blue-100 bg-blue-50/60 p-3">
          <div className="flex items-center justify-between text-sm"><span className="font-semibold">{picked.size} selected</span><span className="flex gap-3"><button onClick={() => setPicked(new Set(visible.map((c) => c.index)))} className="font-medium text-accent">Select all shown</button>{picked.size > 0 && <button onClick={() => setPicked(new Set())} className="text-gray-600">Clear</button>}</span></div>
          <label htmlFor="bulk-tag" className="mt-3 block text-sm font-medium text-gray-700">Tag for selected cards</label>
          <input id="bulk-tag" list="bulk-tag-options" value={bulkTag} onChange={(e) => setBulkTag(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); applyBulkTag("add"); } }} placeholder="midterm 2" maxLength={41} className="mt-1 w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm" />
          <datalist id="bulk-tag-options">{deckTags.map((t) => <option key={t} value={t} />)}</datalist>
          <div className="mt-2 grid grid-cols-2 gap-2"><button disabled={!picked.size || !bulkTag.trim() || saving} onClick={() => applyBulkTag("add")} className="rounded-lg bg-accent px-3 py-2 text-sm font-semibold text-white disabled:opacity-50">Add tag</button><button disabled={!picked.size || !bulkTag.trim() || saving} onClick={() => applyBulkTag("remove")} className="rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm font-medium disabled:opacity-50">Remove tag</button></div>
        </div>}
        <label htmlFor="card-search" className="sr-only">Search cards</label><input id="card-search" type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Find a card…" className={`${field} mt-4 bg-gray-50`} />
        <label className="my-4 flex items-center gap-2 text-sm text-gray-600"><input type="checkbox" checked={flaggedOnly} onChange={(e) => setFlaggedOnly(e.target.checked)} className="accent-blue-600" />Only cards to check ({flagged})</label>
        {deckTags.length > 0 && <label className="mb-4 block text-sm text-gray-600">Tag
          <select value={activeTag} onChange={(e) => setTagFilter(e.target.value)} className="mt-1 block w-full rounded-lg border border-gray-300 bg-white px-2 py-2 text-sm">
            <option value="">All tags</option>{deckTags.map((t) => <option key={t} value={t}>#{t}</option>)}
          </select></label>}
        <div className="max-h-40 space-y-1 overflow-y-auto lg:max-h-[560px]">{visible.map((c) => <button key={c.id ?? `new-${c.index}`} disabled={saving} aria-current={active === c.index ? "true" : undefined} aria-pressed={selecting ? picked.has(c.index) : undefined} onClick={() => selecting ? togglePick(c.index) : selectCard(c.index)} className={`flex w-full items-start gap-3 rounded-xl px-3 py-3 text-left text-base leading-6 ${selecting ? picked.has(c.index) ? "bg-blue-50 text-ink ring-1 ring-inset ring-blue-200" : "text-gray-600 hover:bg-gray-50" : active === c.index ? "bg-blue-50 text-accent ring-1 ring-inset ring-blue-100" : "text-gray-600 hover:bg-gray-50"}`}>{selecting && <span aria-hidden="true" className={`mt-1 flex h-4 w-4 shrink-0 items-center justify-center rounded border text-[10px] leading-none ${picked.has(c.index) ? "border-accent bg-accent text-white" : "border-gray-400 bg-white"}`}>{picked.has(c.index) ? "✓" : ""}</span>}<span className="pt-0.5 text-sm tabular-nums opacity-60">{String(c.index + 1).padStart(2, "0")}</span><span className="min-w-0 flex-1"><span className="line-clamp-3 break-words font-medium">{c.question || "Untitled card"}</span>{c.tags.length > 0 && <span className="mt-1 block truncate text-sm opacity-70">{c.tags.map((t) => `#${t.name}`).join(" ")}</span>}{c.needs_review && <span className="mt-1 block text-sm text-amber-800">Needs a check</span>}</span></button>)}{!visible.length && <p className="py-6 text-center text-sm text-gray-500">{deck.flashcards.length ? "No matching cards." : "Your first card starts here."}</p>}</div>
      </aside>
      <div className="min-w-0">
        <Card className="mb-5 overflow-hidden">
          <button onClick={() => setAiOpen(!aiOpen)} aria-expanded={aiOpen} className="flex w-full items-center justify-between gap-3 px-5 py-4 text-left sm:px-7"><span><span className="block font-semibold">Ask AI to edit your cards</span><span className="block text-sm text-gray-600">Describe a change in your own words. You review it before saving.</span></span><span className="text-sm font-medium text-accent">{aiOpen ? "Hide" : "Open"}</span></button>
          {aiOpen && <div className="border-t border-gray-100 px-5 py-4 sm:px-7">
            {aiLog.length > 0 && <div className="mb-4 max-h-64 space-y-2 overflow-y-auto" aria-live="polite">{aiLog.map((m, i) => <p key={i} className={`max-w-[85%] whitespace-pre-wrap rounded-xl px-3 py-2 text-sm ${m.role === "student" ? "ml-auto bg-accent text-white" : "bg-gray-100 text-ink"}`}>{m.text}</p>)}{aiBusy && <p className="max-w-[85%] rounded-xl bg-gray-100 px-3 py-2 text-sm text-gray-500">Working on it…</p>}</div>}
            {!aiLog.length && <div className="mb-3 flex flex-wrap gap-2">{["Make the answers shorter", "Fix spelling and grammar", "Tag every card by topic", "Split long cards into smaller ones"].map((t) => <button key={t} disabled={aiBusy || saving || !deck.flashcards.length} onClick={() => void askAi(t)} className="rounded-full border border-gray-300 px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-50">{t}</button>)}</div>}
            <form onSubmit={(e) => { e.preventDefault(); void askAi(); }} className="flex flex-wrap items-center gap-2">
              <label htmlFor="ai-scope" className="sr-only">Which cards</label>
              <select id="ai-scope" value={aiScope === "picked" && !picked.size ? "deck" : aiScope} onChange={(e) => setAiScope(e.target.value as typeof aiScope)} disabled={aiBusy} className="rounded-lg border border-gray-300 bg-white px-2 py-2.5 text-sm"><option value="deck">Whole deck</option><option value="card" disabled={!card}>This card ({active + 1})</option><option value="picked" disabled={!picked.size}>Selected cards ({picked.size})</option></select>
              <label htmlFor="ai-input" className="sr-only">Your request</label>
              <input id="ai-input" value={aiInput} onChange={(e) => setAiInput(e.target.value)} maxLength={1000} disabled={aiBusy || saving} placeholder={aiLog.length ? "Anything else to change?" : "e.g. Add an example to each answer"} className="min-w-0 flex-1 rounded-lg border border-gray-300 bg-white px-3 py-2.5 text-sm" />
              <button type="submit" disabled={aiBusy || saving || !aiInput.trim()} className="rounded-lg bg-accent px-4 py-2.5 text-sm font-semibold text-white disabled:opacity-50">{aiBusy ? "Working…" : "Send"}</button>
            </form>
            {aiError && <p role="alert" className="mt-2 text-sm text-red-700">{aiError}</p>}
            {aiUndo && !aiBusy && <button onClick={undoAi} className="mt-2 text-sm font-medium text-accent">Undo last AI change</button>}
          </div>}
        </Card>
        <div className="mb-5 flex items-end gap-3 lg:hidden">
          <label className="min-w-0 flex-1 text-sm font-semibold" htmlFor="mobile-card">Choose a card<select id="mobile-card" aria-label="Choose a card" value={active} disabled={saving || !deck.flashcards.length} onChange={(e) => selectCard(Number(e.target.value))} className="mt-2 block w-full rounded-xl border border-gray-300 bg-white px-3 py-3 text-base font-normal">{deck.flashcards.map((card, index) => <option key={card.id ?? `new-${index}`} value={index}>{index + 1}. {card.question || "Untitled card"}</option>)}</select></label>
          <button disabled={saving || deck.flashcards.length >= 1000} onClick={addCard} className={btnSecondary}>+ Add</button>
        </div>
        {card ? <Card className="overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-gray-100 px-5 py-4 sm:px-7"><h2 className="text-sm font-semibold">Card {active + 1}<span className="ml-2 font-normal text-gray-500">/ {deck.flashcards.length}</span></h2><div className="flex rounded-lg bg-gray-100 p-1 text-sm"><button aria-pressed={!preview} onClick={() => setPreview(false)} className={`rounded-md px-3 py-2 ${!preview ? "bg-white font-semibold shadow-sm" : "text-gray-500"}`}>Edit content</button><button aria-pressed={preview} onClick={() => { setPreview(true); setFlipped(false); }} className={`rounded-md px-3 py-2 ${preview ? "bg-white font-semibold shadow-sm" : "text-gray-500"}`}>Preview</button></div></div>
          <div className="p-5 sm:p-7">
            {card.needs_review && <div className="mb-6 rounded-xl bg-amber-50 p-4 text-sm text-amber-900"><p className="font-medium">Check this card against your notes</p><p className="mt-1 text-sm leading-5">The source may have been difficult to read. Check the question and answer against your notes, then mark it checked below.</p></div>}
            {preview ? <button onClick={() => setFlipped(!flipped)} aria-label={flipped ? "Show question" : "Show answer"} className="flex min-h-80 w-full flex-col items-center justify-between rounded-2xl border border-blue-100 bg-blue-50/40 p-7 text-center"><span className="flex w-full items-center justify-between gap-3"><span className="text-sm font-semibold text-accent">{flipped ? "Answer" : "Question"}</span><Yogo expression={flipped ? "encouraging" : "thinking"} size={48} /></span><span className="my-8 whitespace-pre-wrap break-words text-2xl leading-relaxed">{(flipped ? card.answer : card.question) || "Your text will appear here"}</span>{shownImages.length > 0 && <span className="flex flex-wrap justify-center gap-3 pb-6">{shownImages.map((i) => /* eslint-disable-next-line @next/next/no-img-element */ <img key={i.id} src={`/api/images/${i.id}`} alt="" className="max-h-48 max-w-full rounded-lg border border-gray-200 object-contain" />)}</span>}<span className="text-sm text-gray-500">Click to flip the card ↻</span></button> : <div className="space-y-6"><div><div className="mb-2 flex justify-between gap-2"><label htmlFor="question" className="text-sm font-semibold">Question</label></div><textarea ref={questionRef} id="question" value={card.question} maxLength={2000} disabled={saving} onChange={(e) => updateCard({ question: e.target.value })} onPaste={(e) => { const f = pastedImage(e); if (f) { e.preventDefault(); void attach("question", f); } }} placeholder="What do you want to remember?" className={`${field} min-h-36 resize-y text-lg leading-8`} /><p className="mt-1 text-right text-sm text-gray-500">{card.question.length} / 2,000</p></div><div><div className="mb-2 flex justify-between gap-2"><label htmlFor="answer" className="text-sm font-semibold">Answer</label></div><textarea id="answer" value={card.answer} maxLength={5000} disabled={saving} onChange={(e) => updateCard({ answer: e.target.value })} onPaste={(e) => { const f = pastedImage(e); if (f) { e.preventDefault(); void attach("answer", f); } }} placeholder="Keep it clear and focused on one idea." className={`${field} min-h-44 resize-y text-lg leading-8`} /><p className="mt-1 text-right text-sm text-gray-500">{card.answer.length} / 5,000</p></div></div>}
            <div className="mt-6 border-t border-gray-100 pt-5">
              <ChipInput id="card-tags" label={`Tags in “${deck.title || "this deck"}”`} value={card.tags.map((t) => t.name)} disabled={saving}
                onChange={(names) => updateCard({ tags: names.map((n) => card.tags.find((t) => t.name === n) ?? { name: n, color: tagColor(n) }) })}
                suggestions={deckTags} placeholder="ch.3, midterm…"
                renderChip={(n, remove) => chip("tags", n, tagColor(n), remove)} />
              {paletteFor?.kind === "tags" && <div className="mt-3"><ColorPicker title={`#${paletteFor.name} (this deck only)`}
                current={tagColor(paletteFor.name)} onPick={(k) => void changeColor("tags", paletteFor.name, k)} /></div>}
            </div>
            <details key={active} className="mt-6 border-t border-gray-100 pt-5">
              <summary className="cursor-pointer text-sm font-semibold">Images{(card.images?.length ?? 0) > 0 && ` (${card.images!.length})`} <span className="font-normal text-gray-500">· optional</span></summary>
              {card.id === undefined
                ? <p className="mt-3 text-sm text-gray-500">Save the deck first, then you can add images to this card.</p>
                : <div className="mt-3 space-y-4">
                    {(["question", "answer"] as const).map((side) => <div key={side}>
                      <p className="text-sm font-semibold capitalize">{side} image</p>
                      <ImageAttach side={side} images={(card.images ?? []).filter((i) => i.side === side)}
                        disabled={saving || imageBusy} onAdd={(f) => void attach(side, f)} onRemove={(id) => void detach(id)} />
                    </div>)}
                    {imageError && <p role="alert" className="text-sm text-red-700">{imageError}</p>}
                  </div>}
            </details>
            <div className="mt-6 flex flex-wrap items-center justify-between gap-4 border-t border-gray-100 pt-5"><label className="flex items-center gap-2 text-sm text-gray-600"><input type="checkbox" checked={card.needs_review} disabled={saving} onChange={(e) => updateCard({ needs_review: e.target.checked })} className="h-4 w-4 accent-blue-600" />Needs checking</label><button disabled={saving} onClick={removeCard} className="rounded-lg px-2 py-2 text-sm font-medium text-red-700 hover:bg-red-50">Remove card</button></div>
          </div>
        </Card> : <Card className="p-12 text-center"><p className="text-3xl text-accent" aria-hidden="true">▤</p><h2 className="mt-4 text-xl font-semibold">A fresh start</h2><p className="mt-2 text-sm text-gray-500">Add a question and answer to start building this deck.</p><button disabled={saving} onClick={addCard} className={`mt-6 ${btnPrimary}`}>+ Add your first card</button></Card>}
        {card && <div className="mt-4 flex items-center justify-between"><button disabled={saving || active === 0} onClick={() => selectCard(active - 1)} className={btnSecondary}>← Previous</button><button disabled={saving || active === deck.flashcards.length - 1} onClick={() => selectCard(active + 1)} className={btnSecondary}>Next card →</button></div>}
        <div className="mt-6 flex flex-wrap items-center justify-between gap-4 border-t border-gray-200 pt-5"><p role="status" aria-live="polite" className={`text-sm ${message ? "text-emerald-700" : "text-gray-500"}`}>{saving ? "Saving your deck…" : message || (dirty ? draftStored ? "Unsaved changes · Draft kept in this tab" : "Unsaved changes" : "All changes saved")}</p><div className="flex items-center gap-3"><button disabled={!dirty || saving} onClick={reset} className="rounded-lg px-2 py-2 text-sm font-medium text-gray-500 hover:text-ink">Discard changes</button><button disabled={!dirty || saving || conflict} onClick={() => void save()} className={btnPrimary}>{saving ? "Saving…" : "Save deck"}</button></div></div>
      </div>
    </div>
  </section>;
}

export default function DeckEditor({ deckId }: { deckId: string }) {
  return <RequireAuth><Editor key={deckId} deckId={deckId} /></RequireAuth>;
}
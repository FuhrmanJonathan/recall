"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useLeaveGuard } from "@/components/use-leave-guard";
import { RequireAuth } from "@/components/auth";
import { Card, btnPrimary, btnSecondary } from "@/components/ui";
import { GenerationProgress, type GenerationJob } from "@/components/generation-progress";
import { csvActionLabel, csvFileError, type CsvPreview } from "@/lib/csv-transfer";

import { groupStudyHref } from "@/lib/study-selection";
type Group = { id: number; name: string };

type Item = { id: number; title: string; created_at: string; card_count: number; flagged_count: number; group_id: number | null };
type Mode = "manual" | "generate" | "notes" | "csv";
type GenerationStatus = { configured: boolean; images_available: boolean };
const field = "mt-2 block w-full rounded-xl border border-gray-300 bg-white px-4 py-3 text-base";

function Library() {
  const router = useRouter();
  const [mode, setMode] = useState<Mode>("manual");
  const [decks, setDecks] = useState<Item[]>([]);
  const [notes, setNotes] = useState<Item[]>([]);
  const [groups, setGroups] = useState<Group[]>([]);
  const [groupName, setGroupName] = useState("");
  const [groupBusy, setGroupBusy] = useState(false);
  const [groupError, setGroupError] = useState("");
  const groupLock = useRef(false);
  const [targetDeck, setTargetDeck] = useState("");
  const [newDeckGroup, setNewDeckGroup] = useState("");
  const [updatedDeck, setUpdatedDeck] = useState<number | null>(null);
  const [generation, setGeneration] = useState<GenerationStatus | null>(null);
  const [generationError, setGenerationError] = useState(false);
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  const [createError, setCreateError] = useState("");
  const [message, setMessage] = useState("");
  const [csvPreview, setCsvPreview] = useState<CsvPreview | null>(null);
  const [job, setJob] = useState<GenerationJob | null>(null);
  const [jobTagging, setJobTagging] = useState(false);
  useLeaveGuard(false, busy || groupBusy);
  const lock = useRef(false);
  const titleRef = useRef<HTMLInputElement>(null);

  async function loadGeneration() {
    setGenerationError(false);
    try {
      const response = await fetch("/api/flashcards/status", { cache: "no-store" });
      if (!response.ok) throw new Error();
      setGeneration(await response.json());
    } catch { setGenerationError(true); }
  }
  async function load() {
    setLoading(true); setError("");
    try {
      const [deckRes, noteRes, groupRes] = await Promise.all([fetch("/api/decks", { cache: "no-store" }), fetch("/api/notes", { cache: "no-store" }), fetch("/api/deck-groups", { cache: "no-store" })]);
      if (!deckRes.ok || !noteRes.ok || !groupRes.ok) throw new Error("Could not load your library. Your saved decks are safe. Please try again.");
      const [nextDecks, nextNotes, nextGroups] = await Promise.all([deckRes.json(), noteRes.json(), groupRes.json()]);
      setDecks(nextDecks); setNotes(nextNotes); setGroups(nextGroups);
    } catch (e) { setError(e instanceof Error ? e.message : "Could not load your library."); }
    finally { setLoading(false); }
  }
  useEffect(() => { void load(); void loadGeneration(); }, []);
  useEffect(() => {
    const id = new URLSearchParams(window.location.search).get("add_notes");
    if (id && /^[1-9]\d*$/.test(id)) { setTargetDeck(id); setMode("generate"); setOpen(true); }
  }, []);
  useEffect(() => {
    if (open) { titleRef.current?.focus(); titleRef.current?.scrollIntoView({ block: "center" }); }
  }, [open]);

  function addDeckToGroup(groupId: number | null) {
    setNewDeckGroup(groupId === null ? "" : String(groupId));
    setTargetDeck(""); setMode("manual"); setOpen(true); setCreateError("");
    titleRef.current?.focus(); titleRef.current?.scrollIntoView({ block: "center" });
  }

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (lock.current) return;
    const form = event.currentTarget;
    const body = new FormData(form);
    const existing = mode === "generate" && targetDeck ? decks.find(deck => String(deck.id) === targetDeck) : null;
    if (mode === "generate" && targetDeck && !existing) { setCreateError("Choose an available deck before uploading."); return; }
    const title = existing?.title ?? String(body.get("title") ?? "").trim();
    if (existing) body.set("deck_id", String(existing.id));
    else if (mode === "generate" && newDeckGroup) body.set("group_id", newDeckGroup);
    if (!title) { setCreateError("Enter a title for your deck or notes."); titleRef.current?.focus(); return; }
    if (mode === "generate" && !generation?.configured) return;
    if (mode !== "manual") {
      const file = body.get("file") as File;
      if (mode === "csv") {
        const csvError = csvFileError(file);
        if (csvError) { setCreateError(csvError); return; }
      } else {
        const limit = mode === "notes" ? 5 * 1024 * 1024 : /\.(pdf|docx)$/i.test(file?.name ?? "") ? 20_000_000 : /\.(txt|md)$/i.test(file?.name ?? "") ? 1_000_000 : 10_000_000;
        if (!file?.size || file.size > limit) { setCreateError("Choose a nonempty file within the size limit shown below."); return; }
      }
    }
    lock.current = true; setBusy(true); setCreateError(""); setMessage(""); setUpdatedDeck(null);
    const generationFailed = existing ? "Could not generate cards right now. Your existing deck is unchanged and your file is still selected. Try again." : "Could not generate cards right now. Your file is still selected. Try again, or choose Write cards to create your deck yourself.";
    try {
      const endpoint = mode === "manual" ? "/api/decks" : mode === "generate" ? "/api/flashcards/generate/jobs" : mode === "notes" ? "/api/notes" : csvPreview ? "/api/csv/import" : "/api/csv/preview";
      const res = await fetch(endpoint, mode === "manual" ? {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ title, group_id: newDeckGroup ? Number(newDeckGroup) : null }),
      } : { method: "POST", body });
      let result = await res.json().catch(() => ({}));
      if (!res.ok) {
        if (res.status === 401) throw new Error("Your session expired. Log in again in another tab, then retry; your form is still here.");
        if (mode === "generate" && res.status >= 500) throw new Error(generationFailed);
        throw new Error(typeof result.detail === "string" ? result.detail : "Could not save. Your form is still here; please try again.");
      }
      if (mode === "generate") {
        result = await waitForGeneration(result as GenerationJob, body.get("tag_mode") ? true : false, generationFailed);
        if (existing) void refreshNotes();
      }
      if (mode === "csv" && !csvPreview) { setCsvPreview(result); return; }
      if (mode === "csv") { router.push(`/decks/${result.id}`); return; }
      if (existing) {
        setDecks(current => current.map(deck => deck.id === existing.id ? { ...deck, card_count: result.flashcards.length, flagged_count: result.flashcards.filter((card: { needs_review: boolean }) => card.needs_review).length } : deck));
        setMessage(`Added ${result.added_count} ${result.added_count === 1 ? "card" : "cards"} to “${result.title}”. ${result.skipped_count ? `Skipped ${result.skipped_count} repeated ${result.skipped_count === 1 ? "question" : "questions"}.` : "Your existing cards and study progress are preserved."}`);
        setUpdatedDeck(result.id); form.reset(); setOpen(false); return;
      }
      if (mode !== "notes") { router.push(`/decks/${result.id}/edit${mode === "manual" ? "?add=1" : ""}`); return; }
      setNotes((current) => [result, ...current]); form.reset(); setOpen(false);
      setMessage("Notes saved. This keeps the original file; it does not create flashcards.");
    } catch (e) { setCreateError(e instanceof Error ? e.message : "Could not save. Please try again."); }
    finally { lock.current = false; setBusy(false); setJob(null); }
  }

  // Generation runs as a background job on the API; poll it so long decks never time out.
  async function waitForGeneration(started: GenerationJob, tagging: boolean, failedMessage: string) {
    let current = started;
    let misses = 0;
    setJobTagging(tagging); setJob(current);
    while (current.status === "running") {
      await new Promise(resolve => setTimeout(resolve, 1500));
      let res: Response | null = null;
      try { res = await fetch(`/api/flashcards/generate/jobs/${current.id}`, { cache: "no-store" }); } catch { res = null; }
      if (res?.status === 401) throw new Error("Your session expired. Log in again in another tab; your deck will still appear in My Decks when it's done.");
      if (res?.status === 404) throw new Error("Lost track of this generation (the server may have restarted). Refresh My Decks in a minute to check for your deck, or try again.");
      if (!res?.ok) {
        if (++misses >= 20) throw new Error("Lost connection while generating. Your deck may still appear in My Decks shortly; refresh to check.");
        continue;
      }
      misses = 0;
      current = await res.json();
      setJob(current);
    }
    if (current.status === "failed") throw new Error((current.error_status ?? 500) >= 500 ? failedMessage : current.error ?? failedMessage);
    return current.result ?? {};
  }

  async function refreshNotes() {
    try {
      const res = await fetch("/api/notes", { cache: "no-store" });
      if (res.ok) setNotes(await res.json());
    } catch { /* the list refreshes on the next load */ }
  }

  async function changeGroup(deckId?: number, value?: string) {
    if (groupLock.current) return;
    groupLock.current = true; setGroupBusy(true); setGroupError("");
    try {
      const response = await fetch(deckId ? `/api/decks/${deckId}/group` : "/api/deck-groups", {
        method: deckId ? "PATCH" : "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(deckId ? { group_id: value ? Number(value) : null } : { name: groupName.trim() }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Could not save this group. Try again.");
      if (deckId) setDecks(current => current.map(deck => deck.id === deckId ? { ...deck, group_id: data.group_id } : deck));
      else { setGroups(current => [...current, data].sort((a, b) => a.name.localeCompare(b.name))); setGroupName(""); }
    } catch (error) { setGroupError(error instanceof Error ? error.message : "Could not save this group."); }
    finally { groupLock.current = false; setGroupBusy(false); }
  }

  const matches = (item: Item) => item.title.toLowerCase().includes(query.trim().toLowerCase());
  const term = query.trim().toLowerCase();
  const sections = [
    ...groups.map(group => ({ id: group.id as number | null, name: group.name })),
    { id: null, name: "Ungrouped decks" },
  ].map(group => ({
    ...group,
    decks: decks.filter(deck => deck.group_id === group.id && (matches(deck) || group.name.toLowerCase().includes(term))),
  })).filter(group => (group.id !== null || group.decks.length > 0 || !groups.length)
    && (!term || group.decks.length > 0 || group.name.toLowerCase().includes(term)));
  function renderDeck(deck: Item) {
    return <Card key={deck.id} className="flex flex-col overflow-hidden">
      <Link href={`/decks/${deck.id}`} className="group block flex-1 p-5 hover:bg-blue-50/40">
        <span aria-hidden="true" className="mb-4 flex h-10 w-10 items-center justify-center rounded-lg bg-blue-50 text-xl text-accent">▤</span>
        <h3 className="break-words text-lg font-semibold leading-7 group-hover:text-accent">{deck.title}</h3>
        <p className="mt-2 text-sm text-gray-600">{deck.card_count} {deck.card_count === 1 ? "card" : "cards"}{deck.flagged_count > 0 && ` · ${deck.flagged_count} need checking`}</p>
        <p className="mt-4 text-sm font-semibold text-accent">Open deck →</p>
      </Link>
      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-gray-100 px-5 py-3">
        {deck.card_count > 0 && <Link href={`/cards?deck=${deck.id}`} className="text-sm font-semibold text-gray-700 hover:text-accent">Study →</Link>}
        <details className="max-w-full text-sm text-gray-600"><summary className="cursor-pointer">Move to group</summary><label className="mt-2 block">Group for {deck.title}<select value={deck.group_id ?? ""} disabled={groupBusy} onChange={event => void changeGroup(deck.id, event.target.value)} className="mt-2 block max-w-full rounded-lg border border-gray-300 bg-white px-3 py-2"><option value="">Ungrouped</option>{groups.map(group => <option key={group.id} value={group.id}>{group.name}</option>)}</select></label></details>
      </div>
    </Card>;
  }
  const visibleNotes = notes.filter(matches);
  return <section>
    <div className="flex flex-wrap items-center justify-between gap-4"><h1 className="text-4xl font-semibold tracking-tight">My Decks</h1><button disabled={busy} type="button" onClick={() => { setOpen(!open); setCreateError(""); }} aria-expanded={open} aria-controls="create-deck" className={open ? btnSecondary : btnPrimary}>{open ? "Cancel" : "+ Create a deck"}</button></div>
    {open && <Card className="mt-6 p-5 sm:p-7">
      <form id="create-deck" onSubmit={create} className="space-y-5">
        <div className="flex flex-wrap gap-2" role="group" aria-label="How to create cards">{([{ value: "manual", label: "Write cards" }, { value: "generate", label: "Generate from notes" }, { value: "csv", label: "Import CSV" }, { value: "notes", label: "Save notes only" }] as { value: Mode; label: string }[]).map((option) => <button key={option.value} type="button" disabled={busy} aria-pressed={mode === option.value} onClick={() => { setMode(option.value); setCreateError(""); setCsvPreview(null); }} className={mode === option.value ? btnPrimary : btnSecondary}>{option.label}</button>)}</div>
        {mode === "manual" ? <p className="text-base text-gray-600">Name your deck, then add questions and answers in the editor.</p> : mode === "notes" ? <p className="text-base text-gray-600">Keep the original file in your library. This does not create flashcards.</p> : mode === "csv" ? <p className="text-base text-gray-600">Import question and answer columns, with an optional tags column. You’ll preview every valid row count before saving.</p> : generationError ? <div role="alert" className="rounded-xl bg-amber-50 p-4 text-amber-900">Could not check whether generation is available. <button type="button" onClick={() => void loadGeneration()} className="font-semibold underline">Check again</button>. You can still write cards yourself.</div> : !generation ? <p role="status" className="text-gray-600">Checking generation availability…</p> : !generation.configured ? <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-amber-900">AI generation isn’t configured on this server yet. Choose <button type="button" onClick={() => setMode("manual")} className="font-semibold underline">Write cards</button> to make a deck now, or save your notes for later.</div> : <p className="text-base text-gray-600">Upload notes to generate a deck. You’ll review and edit the cards before studying.</p>}
        {mode === "generate" && <div><label htmlFor="target-deck" className="text-sm font-semibold">Where should the new cards go?</label><select id="target-deck" value={targetDeck} onChange={event => setTargetDeck(event.target.value)} disabled={busy || loading || !!error} className={field}><option value="">Create a new deck</option>{decks.map(deck => <option key={deck.id} value={deck.id}>Add to {deck.title}</option>)}</select>{targetDeck && <p className="mt-2 text-sm text-gray-600">New cards are added to this deck. Existing cards, edits, and study progress are kept. Repeated questions are skipped.</p>}</div>}
        {(mode === "manual" || mode === "generate") && !(mode === "generate" && targetDeck) && <label className="block text-sm font-semibold">Save new deck in group<select value={newDeckGroup} disabled={busy || loading || !!error} onChange={event => setNewDeckGroup(event.target.value)} className={field}><option value="">Ungrouped</option>{groups.map(group => <option key={group.id} value={group.id}>{group.name}</option>)}</select></label>}
        {!(mode === "generate" && targetDeck) && <div><label htmlFor="note-title" className="text-sm font-semibold">{mode === "notes" ? "Notes title" : "Deck title"}</label><input ref={titleRef} id="note-title" name="title" required maxLength={200} disabled={busy} placeholder="e.g. Biology — Chapter 4" className={field} /></div>}
        {mode !== "manual" && (mode === "notes" || mode === "csv" || generation?.configured) && <>
          <div className="rounded-xl border border-dashed border-gray-300 bg-gray-50 p-5"><label htmlFor="note-file" className="block text-sm font-semibold">{mode === "csv" ? "Choose a CSV file" : "Choose your notes"}</label><p id="file-help" className="mt-2 text-sm text-gray-600">{mode === "csv" ? "UTF-8 CSV · question and answer required · tags optional · Up to 2 MB / 1,000 rows" : mode === "notes" ? "PDF, DOCX, or TXT · Up to 5 MB" : `PDF/DOCX up to 20 MB · TXT/MD up to 1 MB${generation?.images_available ? " · JPG/PNG/WEBP up to 10 MB" : " · Photos aren’t enabled here"}`}</p><input id="note-file" name="file" type="file" accept={mode === "csv" ? ".csv,text/csv" : mode === "notes" ? ".pdf,.docx,.txt" : generation?.images_available ? ".pdf,.docx,.txt,.md,.jpg,.jpeg,.png,.webp" : ".pdf,.docx,.txt,.md"} required disabled={busy} aria-describedby="file-help" onChange={() => { if (mode === "csv") setCsvPreview(null); }} className="mt-3 block w-full text-sm" /></div>
          {mode === "generate" && <div><label htmlFor="generation-focus" className="text-sm font-semibold">Topic to focus on (optional)</label><input id="generation-focus" name="focus" maxLength={300} disabled={busy} placeholder="e.g. DNA replication" className={field} /></div>}
          {mode === "generate" && <fieldset disabled={busy}><legend className="text-sm font-semibold">Auto-tag cards (optional)</legend><p id="tag-help" className="mt-1 text-sm text-gray-600">Tags let you group cards and study one group at a time. You’ll see them on each card in Study, and you can edit them there.</p><div className="mt-2 space-y-2" aria-describedby="tag-help">{[{ value: "", label: "No tags" }, { value: "general", label: "General tags", hint: "A few section-level topics, like “thyroid hormones” · up to 2 per card · more tags for bigger decks" }, { value: "specific", label: "Specific tags", hint: "More, narrower concepts, like “sodium-potassium pump” · up to 3 per card · each tag covers 3+ cards" }].map((option) => <label key={option.value} className="flex items-start gap-2 text-base"><input type="radio" name="tag_mode" value={option.value} defaultChecked={option.value === ""} className="mt-1.5" /><span>{option.label}{option.hint && <span className="block text-sm text-gray-600">{option.hint}</span>}</span></label>)}</div></fieldset>}
        </>}
        {mode === "csv" && csvPreview && <div className="rounded-xl border border-blue-200 bg-blue-50/60 p-5">
          <h3 className="text-lg font-semibold">Ready to import</h3>
          <p className="mt-2 text-sm text-gray-700"><strong>{csvPreview.valid_count}</strong> valid cards{csvPreview.skipped_count ? <> · <strong>{csvPreview.skipped_count}</strong> skipped rows</> : null}</p>
          <div className="mt-4 max-h-64 space-y-3 overflow-y-auto">{csvPreview.cards.map((card) => <div key={card.row} className="rounded-lg bg-white p-3 text-sm"><p className="font-semibold">Row {card.row}: {card.question}</p><p className="mt-1 text-gray-700">{card.answer}</p>{card.tags.length > 0 && <p className="mt-1 text-gray-500">Tags: {card.tags.join(", ")}</p>}</div>)}</div>
          {csvPreview.valid_count > csvPreview.cards.length && <p className="mt-3 text-sm text-gray-600">Showing the first {csvPreview.cards.length} valid cards.</p>}
          {csvPreview.issues.length > 0 && <div className="mt-4 rounded-lg bg-amber-50 p-3 text-sm text-amber-950"><p className="font-semibold">Rows that will be skipped</p><ul className="mt-2 list-disc space-y-1 pl-5">{csvPreview.issues.map((issue) => <li key={issue}>{issue}</li>)}</ul>{csvPreview.issues_truncated && <p className="mt-2">Additional issues are not shown.</p>}</div>}
        </div>}
        {createError && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-800">{createError}</p>}
        <button disabled={busy || (mode === "generate" && (!generation?.configured || loading || !!error))} className={btnPrimary}>{mode === "csv" ? csvActionLabel(csvPreview, busy) : busy ? mode === "generate" ? "Generating your cards…" : "Saving…" : mode === "manual" ? "Create deck & add cards →" : mode === "notes" ? "Save notes" : targetDeck ? "Generate & add cards →" : "Generate & review cards →"}</button>
        {busy && mode === "generate" && job && <GenerationProgress job={job} tagging={jobTagging} />}
        {busy && !(mode === "generate" && job) && <p role="status" className="text-sm text-gray-600">{mode === "generate" ? "Uploading your notes…" : "Keep this page open while your changes are saved."}</p>}
      </form>
    </Card>}
    {message && <p role="status" className="mt-5 rounded-xl bg-emerald-50 p-4 text-sm text-emerald-900">{message}{updatedDeck && <Link href={`/decks/${updatedDeck}/edit`} className="ml-2 font-semibold underline">Review cards →</Link>}</p>}
    <label htmlFor="deck-search" className="sr-only">Search decks and notes</label><input id="deck-search" type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search groups, decks, and notes…" className="mt-7 w-full rounded-xl border border-gray-300 bg-white px-4 py-3 text-base" />
    {loading ? <p role="status" className="mt-8 text-gray-600">Loading your library…</p> : error ? <Card className="mt-6 p-6"><p role="alert" className="text-red-800">{error}</p><button onClick={load} className={`mt-4 ${btnSecondary}`}>Try again</button></Card> : <>
      <div className="mb-5 mt-8 flex flex-wrap items-end justify-between gap-5">
        <div><h2 className="text-xl font-semibold">Your groups</h2><p className="mt-1 text-sm text-gray-600">Open a group to see the decks inside.</p></div>
        <form onSubmit={event => { event.preventDefault(); void changeGroup(); }} className="flex w-full items-end gap-2 sm:w-auto">
          <label className="min-w-0 flex-1 text-sm font-semibold">New group<input value={groupName} onChange={event => setGroupName(event.target.value)} required maxLength={100} disabled={groupBusy} placeholder="e.g. Biology" className={field} /></label>
          <button className={btnSecondary} disabled={groupBusy || !groupName.trim()}>Create group</button>
        </form>
      </div>
      {groupError && <p role="alert" className="mb-4 text-sm text-red-700">{groupError}</p>}
      <div className="space-y-5">
        {sections.map(group => <details key={group.id ?? "ungrouped"} open className="group/folder overflow-hidden rounded-2xl border border-blue-100 bg-[#edf2ff]/50">
          <summary className="flex cursor-pointer list-none flex-wrap items-center gap-4 p-5 sm:p-6 [&::-webkit-details-marker]:hidden">
            <span aria-hidden="true" className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl border border-blue-100 bg-white text-accent"><svg width="25" height="25" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round"><path d="M3 7V5a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z" /><path d="M3 8h18" /></svg></span>
            <div className="min-w-0 flex-1"><h2 className="break-words text-xl font-semibold">{group.name}</h2><p className="mt-1 text-sm text-gray-600">{group.decks.length} {group.decks.length === 1 ? "deck" : "decks"} · {group.decks.reduce((sum, deck) => sum + deck.card_count, 0)} cards</p></div>
            <span aria-hidden="true" className="text-xl text-accent transition-transform group-open/folder:rotate-180">⌄</span>
          </summary>
          <div className="border-t border-blue-100 p-4 sm:p-6">
            <div className="mb-4 flex items-center justify-between gap-3"><p className="text-sm font-medium text-gray-600">Decks inside {group.name}</p><div className="flex shrink-0 flex-wrap justify-end gap-2">{(() => { const studyIds = decks.filter(deck => deck.group_id === group.id && deck.card_count > 0).map(deck => deck.id); return studyIds.length > 0 && <Link href={groupStudyHref(studyIds)} aria-label={`Study all decks in ${group.name}`} className="rounded-lg bg-accent px-3 py-2 text-sm font-semibold text-white hover:bg-accent-dark">Study group</Link>; })()}<button type="button" disabled={busy} aria-label={`Add a deck to ${group.name}`} onClick={() => addDeckToGroup(group.id)} className="rounded-lg border border-blue-200 bg-white px-3 py-2 text-sm font-semibold text-accent hover:bg-blue-50 disabled:opacity-55">+ Add a deck</button></div></div>
            {group.decks.length ? <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">{group.decks.map(renderDeck)}</div> : <p className="rounded-xl bg-white p-5 text-sm text-gray-600">No decks here yet. Use a deck’s Move to group action to put it here.</p>}
          </div>
        </details>)}
      </div>
      {!sections.length && <Card className="p-7"><p className="text-gray-600">No groups or decks match this search.</p><button onClick={() => setQuery("")} className={`mt-4 ${btnSecondary}`}>Clear search</button></Card>}
      <h2 className="mb-4 mt-9 text-xl font-semibold">Saved notes <span className="font-normal text-gray-600">({visibleNotes.length})</span></h2>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">{visibleNotes.map((note) => <Card key={note.id} className="p-6"><h3 className="break-words text-lg font-semibold">{note.title}</h3><p className="mt-2 text-sm text-gray-600">Original file · {new Date(note.created_at).toLocaleDateString()}</p><a href={`/api/notes/${note.id}/download`} className="mt-5 block border-t border-gray-100 pt-4 text-sm font-semibold text-accent hover:underline">Download notes →</a></Card>)}</div>
      {!visibleNotes.length && <p className="text-base text-gray-600">{query ? "No notes match this search." : "No saved notes yet. Notes you generate a deck from, or save with Save notes only, appear here."}</p>}
    </>}
  </section>;
}

export default function DecksPage() { return <RequireAuth><Library /></RequireAuth>; }

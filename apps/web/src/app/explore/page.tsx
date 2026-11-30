"use client";

import { Suspense, useEffect, useState } from "react";
import { useSearchParams, useRouter } from "next/navigation";
import Link from "next/link";
import { RequireAuth } from "@/components/auth";
import { Card, btnPrimary } from "@/components/ui";
import DeckCommunity from "@/components/deck-community";
import { apiError } from "@/lib/profiles";

type DiscoverDeck = {
  id: number; title: string; description: string; subject: string; card_count: number;
  upvote_count: number; comment_count: number;
  creator_username: string | null; creator_display_name: string | null; creator_avatar_url: string | null;
};
type UserResult = {
  username: string; display_name: string; bio: string; avatar_url: string | null; public_deck_count: number;
};
type Detail = { id: number; title: string; flashcards: { question: string; answer: string }[] };

function Avatar({ name, src, size = "sm" }: { name: string; src: string | null; size?: "sm" | "lg" }) {
  return <span className={`inline-flex shrink-0 items-center justify-center overflow-hidden rounded-full bg-blue-100 font-semibold text-accent ${size === "lg" ? "h-12 w-12 text-lg" : "h-7 w-7 text-xs"}`}>
    {src ? <img alt="" src={src} referrerPolicy="no-referrer" className="h-full w-full object-cover" /> : name.slice(0, 1).toUpperCase()}
  </span>;
}

function Explore() {
  const params = useSearchParams();
  const router = useRouter();
  const q = params.get("q") || "";
  const sort = params.get("sort") === "upvotes" ? "upvotes" : "newest";
  const selectedId = params.get("deck");
  const tab = params.get("tab") === "users" ? "users" : "decks";
  const [text, setText] = useState(q);
  const [decks, setDecks] = useState<DiscoverDeck[]>([]);
  const [users, setUsers] = useState<UserResult[]>([]);
  const [selected, setSelected] = useState<Detail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [listRevision, setListRevision] = useState(0);

  useEffect(() => { setText(q); }, [q]);
  useEffect(() => {
    const controller = new AbortController();
    setError(""); setLoading(true); setMessage("");
    const url = tab === "users" ? "/api/discover/users" : "/api/discover/decks";
    fetch(`${url}?q=${encodeURIComponent(q)}&sort=${sort}`, { signal: controller.signal, cache: "no-store" })
      .then(async r => { if (!r.ok) throw new Error(await apiError(r, "Could not load Explore results.")); return r.json(); })
      .then(data => { if (!controller.signal.aborted) { if (tab === "users") setUsers(data as UserResult[]); else setDecks(data as DiscoverDeck[]); } })
      .catch(e => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : "Could not search."); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [q, tab, sort, listRevision]);

  function navigate(nextTab: "decks" | "users", term = q) {
    const next = new URLSearchParams();
    if (term.trim()) next.set("q", term.trim());
    if (nextTab === "users") next.set("tab", "users");
    if (sort !== "newest" && nextTab === "decks") next.set("sort", sort);
    router.push(`/explore${next.size ? `?${next.toString()}` : ""}`);
  }
  useEffect(() => {
    const controller = new AbortController();
    setSelected(null); setMessage("");
    if (!selectedId || tab !== "decks") return;
    fetch(`/api/public/decks/${encodeURIComponent(selectedId)}`, { signal: controller.signal, cache: "no-store" })
      .then(async response => { if (!response.ok) throw new Error(await apiError(response, "This deck is no longer public.")); return response.json(); })
      .then(data => { if (!controller.signal.aborted) setSelected(data); })
      .catch(e => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : "Could not preview deck."); });
    return () => controller.abort();
  }, [selectedId, tab]);
  function preview(id: number) {
    const next = new URLSearchParams(params.toString());
    next.set("deck", String(id));
    router.push(`/explore?${next}`);
  }
  async function copy() {
    if (!selected || busy) return;
    setBusy(true); setError("");
    try {
      const res = await fetch(`/api/public/decks/${selected.id}/copy`, { method: "POST" });
      if (!res.ok) throw new Error(await apiError(res, "Could not copy this deck."));
      setMessage("Deck copied to My Decks as a private copy.");
    } catch (e) { setError(e instanceof Error ? e.message : "Could not copy deck."); }
    finally { setBusy(false); }
  }

  return <section className="space-y-6">
    <div><h1 className="text-3xl font-semibold tracking-tight">Explore</h1>
      <p className="mt-1 text-sm text-gray-600">Discover flashcards and the people who share them.</p></div>
    <form onSubmit={e => { e.preventDefault(); navigate(tab, text); }} role="search" className="flex gap-2">
      <input value={text} onChange={e => setText(e.target.value)} type="search" maxLength={100}
        placeholder="Search subjects, decks, or users…" aria-label="Search Explore"
        className="min-w-0 flex-1 rounded-lg border border-gray-300 bg-white px-4 py-3" />
      <button type="submit" className={btnPrimary}>Search</button>
    </form>
    <div role="tablist" aria-label="Explore categories" className="flex gap-5 border-b border-gray-200">
      <button role="tab" aria-selected={tab === "decks"} onClick={() => navigate("decks")}
        className={`border-b-2 px-2 pb-3 text-sm font-semibold ${tab === "decks" ? "border-accent text-accent" : "border-transparent text-gray-600"}`}>Flashcard decks</button>
      <button role="tab" aria-selected={tab === "users"} onClick={() => navigate("users")}
        className={`border-b-2 px-2 pb-3 text-sm font-semibold ${tab === "users" ? "border-accent text-accent" : "border-transparent text-gray-600"}`}>Users</button>
    </div>
    {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}
    {message && <p role="status" className="rounded-lg bg-green-50 p-3 text-sm text-green-800">{message} <Link href="/decks" className="underline">View My Decks</Link></p>}
    {tab === "decks" && <label className="flex items-center gap-3 text-sm font-medium">Sort decks<select aria-label="Sort decks" value={sort} onChange={event => {
      const next = new URLSearchParams(params.toString()); next.set("sort", event.target.value);
      router.push(`/explore?${next}`);
    }} className="rounded-lg border border-gray-300 bg-white px-3 py-2"><option value="newest">Newest</option><option value="upvotes">Most upvoted</option></select></label>}
    {selected && tab === "decks" && <Card className="space-y-4 p-5 sm:p-7">
      <div className="flex items-start justify-between gap-3"><h2 className="break-words text-xl font-semibold">{selected.title}</h2><button type="button" onClick={() => { const next = new URLSearchParams(params.toString()); next.delete("deck"); router.push(`/explore?${next}`); }} className="shrink-0 text-sm text-gray-600 hover:underline">Close preview</button></div>
      {selected.flashcards.slice(0, 5).map((c, i) => <div key={i} className="rounded-lg border border-gray-200 p-3 text-sm"><p className="font-semibold">{c.question}</p><p className="mt-1 text-gray-700">{c.answer}</p></div>)}
      {selected.flashcards.length > 5 && <p className="text-xs text-gray-600">Showing 5 of {selected.flashcards.length} cards</p>}
      <button onClick={() => void copy()} disabled={busy} className={btnPrimary}>{busy ? "Copying…" : "Copy to My Decks"}</button>
      <DeckCommunity key={selected.id} deckId={selected.id} onStats={stats => {
        setDecks(current => current.map(deck => deck.id === selected.id ? { ...deck, ...stats } : deck));
        if (sort === "upvotes") setListRevision(value => value + 1);
      }} />
    </Card>}
    {loading ? <p role="status" className="text-sm text-gray-600">Searching…</p>
      : tab === "users" ? <>
        {users.length === 0 && <p className="text-sm text-gray-600">No users found.</p>}
        <div className="grid gap-3 sm:grid-cols-2">{users.map(u => <Link key={u.username} href={`/users/${encodeURIComponent(u.username)}`}>
          <Card className="flex h-full items-start gap-4 p-5 transition hover:border-blue-200 hover:shadow-sm">
            <Avatar name={u.display_name || u.username} src={u.avatar_url} size="lg" />
            <div className="min-w-0"><p className="break-words font-semibold">{u.display_name}</p>
              <p className="text-sm text-gray-600">@{u.username}</p>
              {u.bio && <p className="mt-2 line-clamp-2 text-sm text-gray-700">{u.bio}</p>}
              <p className="mt-2 text-xs text-gray-500">{u.public_deck_count} public decks</p></div>
          </Card></Link>)}</div>
      </> : <>
        {decks.length === 0 && <p className="text-sm text-gray-600">No public decks found.</p>}
        <div className="grid gap-4 sm:grid-cols-2">{decks.map(d => <Card key={d.id} className="flex flex-col p-5">
          <h2 className="break-words text-lg font-semibold">{d.title}</h2>
          <p className="mt-1 text-sm text-gray-600">{d.subject || "General"} · {d.card_count} cards</p>
          {d.description && <p className="mt-2 flex-1 break-words text-sm text-gray-700">{d.description}</p>}
          <div className="mt-4 flex items-center gap-2 border-t border-gray-100 pt-4">
            <Avatar name={d.creator_display_name || d.creator_username || "?"} src={d.creator_avatar_url} />
            {d.creator_username ? <Link href={`/users/${encodeURIComponent(d.creator_username)}`} className="break-all text-sm font-medium text-accent hover:underline">@{d.creator_username}</Link>
              : <span className="text-sm text-gray-500">Recall member</span>}
          </div>
          <div className="mt-4 flex items-center gap-4 text-sm text-gray-600"><span>↑ {d.upvote_count} {d.upvote_count === 1 ? "upvote" : "upvotes"}</span><button type="button" onClick={() => preview(d.id)} className="hover:text-accent hover:underline">{d.comment_count} {d.comment_count === 1 ? "comment" : "comments"}</button></div>
          <button type="button" className="mt-4 self-start text-sm font-semibold text-accent hover:underline" onClick={() => preview(d.id)}>Cards & discussion →</button>
        </Card>)}</div>

      </>}
  </section>;
}

export default function ExplorePage() { return <RequireAuth><Suspense fallback={<p>Loading Explore…</p>}><Explore /></Suspense></RequireAuth>; }

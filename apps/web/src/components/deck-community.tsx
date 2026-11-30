"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { btnPrimary, btnSecondary } from "@/components/ui";
import { apiError } from "@/lib/profiles";

export type CommunityStats = { upvote_count: number; comment_count: number; upvoted: boolean; can_moderate: boolean; is_public: boolean };
type Comment = { id: number; body: string; created_at: string; username: string | null; display_name: string; avatar_url: string | null; can_delete: boolean };
type CommentPage = { comments: Comment[]; total: number; has_more: boolean };

async function read<T>(response: Response): Promise<T> {
  if (!response.ok) throw new Error(await apiError(response, "Could not update the discussion. Please try again."));
  return response.json();
}

export default function DeckCommunity({ deckId, onStats }: { deckId: number; onStats?: (stats: CommunityStats) => void }) {
  const [stats, setStats] = useState<CommunityStats | null>(null);
  const [page, setPage] = useState<CommentPage>({ comments: [], total: 0, has_more: false });
  const [draft, setDraft] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [revision, setRevision] = useState(0);
  const lock = useRef(false);
  const statsCallback = useRef(onStats);
  statsCallback.current = onStats;
  const base = `/api/decks/${deckId}`;

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setError("");
    Promise.all([
      fetch(`${base}/community`, { signal: controller.signal, cache: "no-store" }).then(read<CommunityStats>),
      fetch(`${base}/comments`, { signal: controller.signal, cache: "no-store" }).then(read<CommentPage>),
    ]).then(([nextStats, nextPage]) => {
      if (controller.signal.aborted) return;
      setStats(nextStats); setPage(nextPage); statsCallback.current?.(nextStats);
    }).catch(e => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : "Could not load discussion."); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [base, revision]);

  async function mutate(action: () => Promise<void>) {
    if (lock.current) return;
    lock.current = true; setBusy(true); setError("");
    try { await action(); }
    catch (e) { setError(e instanceof Error ? e.message : "Could not save. Please try again."); }
    finally { lock.current = false; setBusy(false); }
  }
  function publishStats(next: CommunityStats) { setStats(next); statsCallback.current?.(next); }
  function vote() {
    if (!stats) return;
    void mutate(async () => {
      publishStats(await read<CommunityStats>(await fetch(`${base}/upvote`, { method: stats.upvoted ? "DELETE" : "PUT" })));
    });
  }
  function post(event: FormEvent) {
    event.preventDefault();
    if (!draft.trim()) return;
    void mutate(async () => {
      const comment = await read<Comment>(await fetch(`${base}/comments`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ body: draft }),
      }));
      setDraft("");
      // Reload the first page so another student's recent comments also appear.
      setRevision(value => value + 1);
      setPage(current => ({ ...current, comments: [comment, ...current.comments] }));
    });
  }
  function remove(id: number) {
    void mutate(async () => {
      const response = await fetch(`${base}/comments/${id}`, { method: "DELETE" });
      if (!response.ok) throw new Error(await apiError(response, "Could not remove comment."));
      setRevision(value => value + 1);
    });
  }
  function loadMore() {
    void mutate(async () => {
      const next = await read<CommentPage>(await fetch(`${base}/comments?offset=${page.comments.length}`, { cache: "no-store" }));
      setPage(current => ({ ...next, comments: [...current.comments, ...next.comments.filter(c => !current.comments.some(existing => existing.id === c.id))] }));
    });
  }

  return <section aria-label="Deck discussion" className="space-y-5 border-t border-gray-200 pt-5">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h3 className="text-lg font-semibold">Discussion{stats ? ` (${stats.comment_count})` : ""}</h3>
      <div className="flex items-center gap-3">
        {stats && <button type="button" onClick={vote} disabled={loading || busy || !stats.is_public} aria-pressed={stats.upvoted} aria-label={stats.upvoted ? "Remove upvote" : "Upvote this deck"}
          className={`rounded-lg border px-3 py-2 text-sm font-semibold disabled:opacity-50 ${stats.upvoted ? "border-accent bg-blue-50 text-accent" : "border-gray-300 text-gray-700 hover:border-accent"}`}>
          <span aria-hidden="true">↑ </span>{stats.upvote_count} {stats.upvoted ? "Upvoted" : "Upvote"}
        </button>}
        <button type="button" disabled={busy || loading} onClick={() => setRevision(value => value + 1)} className="text-sm font-medium text-accent hover:underline disabled:opacity-50">Refresh</button>
      </div>
    </div>
    {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-800">{error} <button type="button" disabled={busy || loading} onClick={() => setRevision(value => value + 1)} className="font-semibold underline">Retry</button></p>}
    {loading && !stats ? <p role="status" className="text-sm text-gray-600">Loading discussion…</p> : stats && <>
      {stats.is_public ? <form onSubmit={post} className="space-y-2">
        <label htmlFor={`comment-${deckId}`} className="block text-sm font-medium">Ask a question or share a correction</label>
        <textarea id={`comment-${deckId}`} value={draft} onChange={event => setDraft(event.target.value)} maxLength={1000} required disabled={busy || loading} rows={3}
          placeholder="What would help someone studying this deck?" className="block w-full rounded-xl border border-gray-300 bg-white p-3 text-sm" />
        <div className="flex items-center justify-between gap-3"><span className="text-xs text-gray-500">{draft.length}/1,000</span><button type="submit" disabled={busy || loading || !draft.trim()} className={`${btnPrimary} disabled:opacity-50`}>{busy ? "Saving…" : "Post comment"}</button></div>
      </form> : <p className="text-sm text-gray-600">This deck is private. Publish it to reopen the discussion.</p>}
      {!page.comments.length && <p className="py-3 text-sm text-gray-600">No comments yet. Start the conversation.</p>}
      <div className="divide-y divide-gray-100">{page.comments.map(comment => {
        const date = new Date(comment.created_at.endsWith("Z") || /[+-]\d\d:\d\d$/.test(comment.created_at) ? comment.created_at : `${comment.created_at}Z`);
        return <article key={comment.id} className="py-4">
          <div className="flex items-start justify-between gap-3">
            <div className="flex min-w-0 items-center gap-2">
              {comment.avatar_url && <img src={comment.avatar_url} alt="" className="h-7 w-7 rounded-full object-cover" referrerPolicy="no-referrer" />}
              <div className="min-w-0 text-sm">{comment.username ? <Link href={`/users/${encodeURIComponent(comment.username)}`} className="break-words font-semibold text-accent hover:underline">{comment.display_name}</Link> : <span className="font-semibold">{comment.display_name}</span>}
                <time dateTime={date.toISOString()} className="ml-2 inline-block text-xs text-gray-500">{date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}</time>
              </div>
            </div>
            {comment.can_delete && <button type="button" disabled={busy || loading} onClick={() => remove(comment.id)} aria-label={`Delete comment by ${comment.display_name}`} className="shrink-0 text-xs text-gray-500 hover:text-red-700 disabled:opacity-50">Delete</button>}
          </div>
          <p className="mt-2 whitespace-pre-wrap break-words text-sm leading-6 text-gray-700">{comment.body}</p>
        </article>;
      })}</div>
      {page.has_more && <button type="button" onClick={loadMore} disabled={busy || loading} className={`${btnSecondary} disabled:opacity-50`}>{busy ? "Loading…" : "Load more comments"}</button>}
    </>}
  </section>;
}

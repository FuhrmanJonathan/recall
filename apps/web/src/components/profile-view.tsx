"use client";

import Link from "next/link";
import { useState } from "react";
import { Card, btnPrimary } from "@/components/ui";
import type { UserProfile } from "@/lib/profiles";
import { apiError } from "@/lib/profiles";

export default function ProfileView({ profile, isOwner = false }: { profile: UserProfile; isOwner?: boolean }) {
  const [copying, setCopying] = useState<number | null>(null);
  const [copied, setCopied] = useState<number[]>([]);
  const [error, setError] = useState("");

  async function copyDeck(id: number) {
    setError(""); setCopying(id);
    try {
      const response = await fetch(`/api/public/decks/${id}/copy`, { method: "POST", credentials: "include" });
      if (!response.ok) throw new Error(await apiError(response, "Could not copy this deck."));
      setCopied(previous => [...previous, id]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not copy deck.");
    } finally { setCopying(null); }
  }

  const initials = (profile.display_name || profile.username).trim().slice(0, 2).toUpperCase();
  return <div className="space-y-6">
    <Card className="p-6 sm:p-8">
      <div className="flex flex-wrap items-start gap-5">
        <div className="flex h-20 w-20 shrink-0 items-center justify-center rounded-full bg-blue-100 text-2xl font-semibold text-accent" aria-label="Profile avatar">
          {profile.avatar_url ? <img src={profile.avatar_url} alt="" className="h-full w-full rounded-full object-cover" referrerPolicy="no-referrer" /> : initials}
        </div>
        <div className="min-w-0 flex-1">
          <h1 className="break-words text-3xl font-semibold">{profile.display_name}</h1>
          <p className="mt-1 text-sm text-gray-600">@{profile.username}</p>
          <p className="mt-4 whitespace-pre-wrap break-words text-gray-700">{profile.bio || "No bio yet."}</p>
        </div>
        {isOwner && <Link href="/profile#edit" className="rounded-lg border border-gray-300 px-4 py-2 text-sm font-semibold hover:bg-gray-50">Edit profile</Link>}
      </div>
    </Card>
    <div className="flex items-center justify-between gap-3"><h2 className="text-2xl font-semibold">Public flashcard decks</h2><span className="text-sm text-gray-600">{profile.public_decks.length} decks</span></div>
    {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}
    {profile.public_decks.length ? <div className="grid gap-4 sm:grid-cols-2">
      {profile.public_decks.map(deck => <Card key={deck.id} className="flex flex-col p-5">
        <h3 className="break-words text-lg font-semibold">{deck.title}</h3>
        <p className="mt-1 text-sm text-gray-600">{deck.subject || "General"} · {deck.card_count} cards</p>
        {deck.description && <p className="mt-3 flex-1 break-words text-sm text-gray-700">{deck.description}</p>}
        <div className="mt-4 flex items-center gap-3">
          <Link href={`/explore?deck=${deck.id}`} className="text-sm font-semibold text-accent hover:underline">Cards & discussion →</Link>
          {isOwner ? <Link href={`/decks/${deck.id}`} className="text-sm font-semibold text-accent">Open deck →</Link> : <button type="button" onClick={() => void copyDeck(deck.id)} disabled={copying !== null || copied.includes(deck.id)} className={btnPrimary}>{copied.includes(deck.id) ? "Added to My Decks" : copying === deck.id ? "Copying…" : "Copy to My Decks"}</button>}
        </div>
      </Card>)}
    </div> : <Card className="p-6 text-gray-600">No public decks yet. Only decks marked public will appear here.</Card>}
  </div>;
}

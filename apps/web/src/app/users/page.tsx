"use client";

import { useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import { RequireAuth } from "@/components/auth";
import { Card, btnPrimary } from "@/components/ui";

function FindUsers() {
  const router = useRouter();
  const [username, setUsername] = useState("");
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = username.trim().toLowerCase().replace(/^@/, "");
    if (/^[a-z0-9_]{3,30}$/.test(value)) router.push(`/users/${encodeURIComponent(value)}`);
  }
  return <section className="mx-auto max-w-2xl space-y-6">
    <div><h1 className="text-3xl font-semibold">Find Recall users</h1><p className="mt-2 text-gray-600">Look up someone by their exact username and browse their shared flashcard decks.</p></div>
    <Card className="p-6"><form onSubmit={submit} className="space-y-4">
      <label htmlFor="find-username" className="block text-sm font-semibold">Username</label>
      <input id="find-username" value={username} onChange={event => setUsername(event.target.value)} placeholder="e.g. studybuddy" required className="w-full rounded-lg border border-gray-300 px-4 py-3" />
      <button className={btnPrimary} type="submit">View profile</button>
      <p className="text-xs text-gray-600">Full user search isn't available in the backend yet; this looks up an exact username.</p>
    </form></Card>
  </section>;
}

export default function UsersPage() { return <RequireAuth><FindUsers /></RequireAuth>; }

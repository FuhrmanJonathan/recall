"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { RequireAuth } from "@/components/auth";
import ProfileView from "@/components/profile-view";
import { apiError, type UserProfile } from "@/lib/profiles";

function PublicProfile() {
  const params = useParams<{ username: string }>();
  const username = params.username;
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setError(""); setProfile(null);
    fetch(`/api/users/${encodeURIComponent(username)}`, { signal: controller.signal, cache: "no-store" })
      .then(async response => {
        if (!response.ok) throw new Error(await apiError(response, "Could not load this user."));
        return response.json() as Promise<UserProfile>;
      })
      .then(data => { if (!controller.signal.aborted) setProfile(data); })
      .catch(err => { if (!controller.signal.aborted) setError(err instanceof Error ? err.message : "Could not load this user."); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [username]);
  return <section className="space-y-6">
    <Link href="/explore?tab=users" className="text-sm font-semibold text-accent">← Explore users</Link>
    {loading && <p role="status">Loading profile…</p>}
    {error && <p role="alert" className="rounded-lg bg-red-50 p-4 text-red-700">{error}</p>}
    {profile && <ProfileView profile={profile} />}
  </section>;
}

export default function PublicProfilePage() { return <RequireAuth><PublicProfile /></RequireAuth>; }

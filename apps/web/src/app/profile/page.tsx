"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { RequireAuth } from "@/components/auth";
import ProfileView from "@/components/profile-view";
import { Card, btnPrimary } from "@/components/ui";
import { apiError, type UserProfile } from "@/lib/profiles";

type FormValues = { username: string; display_name: string; bio: string };

function MyProfile() {
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [form, setForm] = useState<FormValues>({ username: "", display_name: "", bio: "" });
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const load = useCallback(async () => {
    setError(""); setLoading(true);
    try {
      const response = await fetch("/api/me/profile", { credentials: "include", cache: "no-store" });
      if (!response.ok) throw new Error(await apiError(response, "Could not load your profile."));
      const data: UserProfile = await response.json();
      setProfile(data);
      setForm({ username: data.username, display_name: data.display_name, bio: data.bio });
    } catch (err) { setError(err instanceof Error ? err.message : "Could not load your profile."); }
    finally { setLoading(false); }
  }, []);

  useEffect(() => { void load(); }, [load]);async function uploadAvatar(file: File) {
  setError("");
  setMessage("");
  setUploading(true);

  try {
    const formData = new FormData();
    formData.append("file", file);

    const response = await fetch("/api/me/avatar", {
      method: "POST",
      credentials: "include",
      body: formData,
    });

    if (!response.ok) {
      throw new Error(
        await apiError(response, "Could not upload picture.")
      );
    }

    setProfile(await response.json());
    setMessage("Profile picture updated.");
    window.dispatchEvent(new Event("profile-updated"));
  } catch (err) {
    setError(
      err instanceof Error ? err.message : "Upload failed."
    );
  } finally {
    setUploading(false);
  }
}

async function removeAvatar() {
  setError("");
  setMessage("");
  setUploading(true);

  try {
    const response = await fetch("/api/me/avatar", {
      method: "DELETE",
      credentials: "include",
    });

    if (!response.ok) {
      throw new Error(
        await apiError(response, "Could not remove picture.")
      );
    }

    setProfile(await response.json());
    setMessage("Profile picture removed.");
    window.dispatchEvent(new Event("profile-updated"));
  } catch (err) {
    setError(
      err instanceof Error ? err.message : "Removal failed."
    );
  } finally {
    setUploading(false);
  }
}
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving) return;
    setError(""); setMessage(""); setSaving(true);
    try {
      const response = await fetch("/api/me/profile", {
        method: "PATCH", credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: form.username.trim().toLowerCase(), display_name: form.display_name.trim(), bio: form.bio.trim() }),
      });
      if (!response.ok) throw new Error(await apiError(response, "Could not save your profile."));
      const data: UserProfile = await response.json();
      setProfile(data);
      setForm({ username: data.username, display_name: data.display_name, bio: data.bio });
      setMessage("Your profile has been saved.");
    } catch (err) { setError(err instanceof Error ? err.message : "Could not save your profile."); }
    finally { setSaving(false); }
  }

  if (loading) return <p role="status" className="text-gray-600">Loading your profile…</p>;
  return <section className="space-y-8">
    {profile && <ProfileView profile={profile} isOwner />}
    <Card className="p-6 sm:p-8">
      <h2 id="edit" className="text-2xl font-semibold">Edit profile</h2>
      <p className="mt-1 text-sm text-gray-600">Your username and bio will be visible to other Recall users.</p>
      {error && <div role="alert" className="mt-4 rounded-lg bg-red-50 p-3 text-sm text-red-700">{error} <button type="button" onClick={() => void load()} className="ml-2 underline">Retry</button></div>}
      {message && <p role="status" className="mt-4 text-sm text-green-700">{message}</p>}
      <form onSubmit={save} className="mt-6 max-w-xl space-y-5">
        <div className="space-y-3">
          <label className="block text-sm font-semibold">
            Profile picture
          </label>

          <div className="flex flex-wrap items-center gap-4">
            <div className="flex h-20 w-20 items-center justify-center overflow-hidden rounded-full bg-blue-100 text-xl font-semibold text-accent">
              {profile?.avatar_url ? (
                <img
                  src={profile.avatar_url}
                  alt="Profile picture"
                  className="h-full w-full object-cover"
                />
              ) : (
                (profile?.display_name || "U")
                  .slice(0, 2)
                  .toUpperCase()
              )}
            </div>

            <div className="space-y-2">
              <label
                className={`inline-block rounded-lg border border-gray-300 px-4 py-2 text-sm font-semibold ${
                  uploading
                    ? "cursor-not-allowed opacity-50"
                    : "cursor-pointer hover:bg-gray-50"
                }`}
              >
                {uploading
                  ? "Updating..."
                  : profile?.avatar_url
                    ? "Change picture"
                    : "Upload picture"}

                <input
                  type="file"
                  accept="image/png,image/jpeg,image/webp"
                  disabled={uploading || saving || !profile}
                  className="hidden"
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    if (file) void uploadAvatar(file);
                    e.target.value = "";
                  }}
                />
              </label>

              {profile?.avatar_url && (
                <button
                  type="button"
                  disabled={uploading || saving}
                  onClick={() => void removeAvatar()}
                  className="block text-sm text-red-600 hover:underline"
                >
                  Remove picture
                </button>
              )}

              <p className="text-xs text-gray-500">
                PNG, JPG or WEBP. Maximum 5 MB.
              </p>
            </div>
          </div>
        </div>
        <div><label htmlFor="profile-username" className="mb-1 block text-sm font-semibold">Username</label>
          <input id="profile-username" required minLength={3} maxLength={30} pattern="[a-z0-9_]{3,30}" title="3–30 lowercase letters, numbers, or underscores" value={form.username} onChange={e => setForm(f => ({ ...f, username: e.target.value.toLowerCase() }))} className="w-full rounded-lg border border-gray-300 px-3 py-2" />
          <p className="mt-1 text-xs text-gray-600">3–30 lowercase letters, numbers, or underscores. Changing it changes your public profile URL.</p></div>
        <div><label htmlFor="profile-display" className="mb-1 block text-sm font-semibold">Display name</label>
          <input id="profile-display" required maxLength={100} value={form.display_name} onChange={e => setForm(f => ({ ...f, display_name: e.target.value }))} className="w-full rounded-lg border border-gray-300 px-3 py-2" /></div>
        <div><label htmlFor="profile-bio" className="mb-1 block text-sm font-semibold">Bio</label>
          <textarea id="profile-bio" rows={4} maxLength={300} value={form.bio} onChange={e => setForm(f => ({ ...f, bio: e.target.value }))} className="w-full rounded-lg border border-gray-300 px-3 py-2" />
          <p className="mt-1 text-right text-xs text-gray-600">{form.bio.length}/300</p></div>
        <button type="submit" disabled={saving || !profile} className={btnPrimary}>{saving ? "Saving…" : "Save changes"}</button>
      </form>
    </Card>
  </section>;
}

export default function ProfilePage() { return <RequireAuth><MyProfile /></RequireAuth>; }

"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type SubmitEvent } from "react";
import { canLeavePage } from "@/components/use-leave-guard";
import { usePathname, useRouter } from "next/navigation";
import { useAuth } from "@/components/auth";
import { Wordmark } from "@/components/ui";
import ThemeToggle from "@/components/theme-toggle";

const appLinks = [
  { href: "/decks", label: "My Decks" },
  { href: "/explore", label: "Explore" },
  { href: "/cards", label: "Study" },
];

type ProfileHeader = { username: string; display_name: string; avatar_url: string | null };

export default function Navbar() {
  const { user, loading, logout } = useAuth();
  const pathname = usePathname();
  const router = useRouter();
  const [search, setSearch] = useState("");
  const [profile, setProfile] = useState<ProfileHeader | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);
  const [logoutError, setLogoutError] = useState("");
  const [profileVersion, setProfileVersion] = useState(0);
  useEffect(() => {
    const refresh = () => setProfileVersion(v => v + 1);
    window.addEventListener("profile-updated", refresh);
    return () => {
      window.removeEventListener("profile-updated", refresh);
    };
  }, []);

  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => { setLogoutError(""); setMenuOpen(false); }, [pathname]);
  useEffect(() => {
    if (!user) return;
    const controller = new AbortController();
    fetch("/api/me/profile", { signal: controller.signal, cache: "no-store" })
      .then(r => r.ok ? r.json() as Promise<ProfileHeader> : null)
      .then(p => { if (!controller.signal.aborted) setProfile(p); })
      .catch(() => { if (!controller.signal.aborted) setProfile(null); });
    return () => controller.abort();
  }, [user?.id, pathname, profileVersion]);  useEffect(() => {
    if (!menuOpen) return;
    const closeOutside = (event: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) setMenuOpen(false);
    };
    const closeEscape = (event: KeyboardEvent) => { if (event.key === "Escape") setMenuOpen(false); };
    document.addEventListener("mousedown", closeOutside);
    document.addEventListener("keydown", closeEscape);
    return () => { document.removeEventListener("mousedown", closeOutside); document.removeEventListener("keydown", closeEscape); };
  }, [menuOpen]);

  async function onLogout() {
    if (loggingOut || !canLeavePage()) return;
    setLoggingOut(true); setLogoutError("");
    try { await logout(); setProfile(null); router.replace("/"); }
    catch { setLogoutError("Could not log out. Please try again."); }
    finally { setLoggingOut(false); }
  }

  function handleSearch(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    const q = search.trim();
    if (q) router.push(`/explore?q=${encodeURIComponent(q)}`);
  }

  const linkClass = (href: string) =>
    `whitespace-nowrap rounded-md px-2 py-1.5 transition sm:px-3 ${
      (pathname === href || pathname.startsWith(`${href}/`))
        ? "bg-blue-50 font-medium text-accent"
        : "text-gray-600 hover:bg-gray-50 hover:text-ink"
    }`;

  return <header className="relative border-b border-gray-200/80 bg-white">
    <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-3 px-4 py-4 sm:px-6">
      <Link href={user ? "/dashboard" : "/"} className="shrink-0"><Wordmark /></Link>
      {!loading && user && <form onSubmit={handleSearch} role="search" className="order-3 w-full sm:order-none sm:ml-auto sm:w-60">
        <input type="search" value={search} onChange={e => setSearch(e.target.value)}
          aria-label="Search flashcards" placeholder="Search flashcards"
          className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm focus:border-blue-500 focus:outline-none" />
      </form>}
      {!loading && <nav className="flex flex-wrap items-center justify-end gap-1 text-sm sm:gap-2" aria-label="Main navigation">
        <ThemeToggle />
        {user ? <>
          {appLinks.map(link => <Link key={link.href} href={link.href} className={linkClass(link.href)}
            aria-current={(pathname === link.href || pathname.startsWith(`${link.href}/`)) ? "page" : undefined}>{link.label}</Link>)}
          <div className="relative ml-1 shrink-0" ref={menuRef}>
            <button type="button" onClick={() => setMenuOpen(v => !v)} aria-expanded={menuOpen}
              aria-haspopup="menu" aria-label="Account menu"
              className="flex h-9 w-9 items-center justify-center overflow-hidden rounded-full border-2 border-blue-200 bg-blue-100 text-sm font-semibold text-accent hover:border-accent">
              {profile?.avatar_url ? <img src={profile.avatar_url} alt="" className="h-full w-full object-cover" referrerPolicy="no-referrer" />
                : (profile?.display_name || user.email).slice(0, 1).toUpperCase()}
            </button>
            {menuOpen && <div role="menu" className="absolute right-0 z-50 mt-2 w-56 rounded-xl border border-gray-200 bg-white p-2 shadow-lg">
              <div className="border-b border-gray-100 px-3 py-2">
                <p className="truncate text-sm font-semibold">{profile?.display_name || "My account"}</p>
                <p className="truncate text-xs text-gray-600">{profile ? `@${profile.username}` : user.email}</p>
              </div>
              <Link role="menuitem" href="/profile" onClick={() => setMenuOpen(false)} className="mt-1 block rounded-md px-3 py-2 text-sm hover:bg-gray-50">My profile</Link>
              <Link role="menuitem" href="/dashboard" onClick={() => setMenuOpen(false)} className="block rounded-md px-3 py-2 text-sm hover:bg-gray-50">Dashboard</Link>
              <Link role="menuitem" href="/schedule" onClick={() => setMenuOpen(false)} className="block rounded-md px-3 py-2 text-sm hover:bg-gray-50">Reminders</Link>              <button role="menuitem" type="button" onClick={() => void onLogout()} disabled={loggingOut}
                className="w-full rounded-md px-3 py-2 text-left text-sm hover:bg-gray-50">{loggingOut ? "Logging out…" : "Log out"}</button>
            </div>}
          </div>
        </> : <>
          <Link href="/login" className={linkClass("/login")}>Log in</Link>
          <Link href="/signup" className="rounded-md bg-accent px-3 py-1.5 font-medium text-white hover:bg-accent-dark">Sign up</Link>
        </>}
      </nav>}
    </div>
    {logoutError && <p role="alert" className="mx-auto max-w-6xl px-4 pb-3 text-sm text-red-700">{logoutError}</p>}
  </header>;
}

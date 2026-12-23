"use client";
import { useState, type FormEvent } from "react";
import { api } from "@/lib/api";
import { Mark, Strips } from "@/components/mark";

export default function Login() {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    setBusy(true);
    setError("");
    try {
      await api("/login", { json: { email: f.get("email"), password: f.get("password") } });
      const next = new URLSearchParams(location.search).get("next") ?? "/";
      // Only ever go to a page of this site.
      location.href = new URL(next, location.origin).origin === location.origin ? next : "/";
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  return (
    <main className="login">
      <title>Sign in | Rightshelf</title>
      <form onSubmit={submit}>
        <Mark />
        <h1>Every file, and what it says.</h1>
        <label>
          Email
          <input name="email" type="email" autoComplete="username" required autoFocus />
        </label>
        <label>
          Password
          <input name="password" type="password" autoComplete="current-password" required />
        </label>
        {error && <p className="error" role="alert">{error}</p>}
        <button className="primary" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
        <p className="hint">No account? Ask whoever runs your agency&apos;s library.</p>
      </form>
      <Strips />
    </main>
  );
}

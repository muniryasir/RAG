"use client";
import { useState, type FormEvent } from "react";
import { useDesk } from "../layout";
import { api } from "@/lib/api";

export default function Account() {
  const { me } = useDesk();
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  async function change(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const f = new FormData(form);
    setNote("");
    setError("");
    try {
      await api("/me/password", { json: { current: f.get("current"), new: f.get("new") } });
      form.reset();
      setNote("Password changed. Your other devices are signed out.");
    } catch (err) {
      setError((err as Error).message);
    }
  }
  return (
    <div className="account">
      <title>Your account | Rightshelf</title>
      <h1>{me.name}</h1>
      <p className="lead">{me.email}</p>
      <form onSubmit={change}>
        <h2>Change password</h2>
        <label>Current password<input name="current" type="password" autoComplete="current-password" required /></label>
        <label>New password, at least 10 characters<input name="new" type="password" autoComplete="new-password" minLength={10} required /></label>
        {error && <p className="error" role="alert">{error}</p>}
        {note && <p role="status">{note}</p>}
        <button className="primary">Change password</button>
      </form>
      <button onClick={async () => { await api("/logout", { method: "POST" }).catch(() => {}); location.href = "/login"; }}>Sign out</button>
    </div>
  );
}

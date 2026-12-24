"use client";
import Link from "next/link";
import { useState, type FormEvent } from "react";
import { api, type Asset } from "@/lib/api";
import { MarkLine } from "@/components/rights";

/** Shown while choosing files: makes a link that opens them without an account. */
export function ShareBar({ picked, clear }: { picked: Asset[]; clear: () => void }) {
  const [link, setLink] = useState("");
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const doubtful = picked.filter((a) => a.rights && !["active", "soon"].includes(a.rights.state));
  const names = (list: Asset[]) => list.map((a) => a.title).join(", ");
  const pdfs = picked.filter((a) => a.mime === "application/pdf");
  const texts = picked.filter((a) => a.kind === "document" && a.mime !== "application/pdf");
  const recordings = picked.filter((a) => a.kind === "video" || a.kind === "audio");

  async function make(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    setBusy(true);
    setError("");
    try {
      const { token } = await api<{ token: string }>("/shares", { json: { title: f.get("title"), days: Number(f.get("days")), download: f.get("download") === "on", asset_ids: picked.map((a) => a.id) } });
      setLink(`${location.origin}/s/${token}`);
    } catch (err) {
      setError((err as Error).message);
    }
    setBusy(false);
  }

  if (link) {
    return (
      <div className="sharebar" role="status">
        <p><b>The link is ready.</b> Copy it now: it can&apos;t be shown again. You can end it under <Link href="/shares">Shared links</Link>.</p>
        <div className="line"><input readOnly value={link} aria-label="Link" onFocus={(e) => e.target.select()} />
          <button className="primary" onClick={() => navigator.clipboard.writeText(link).then(() => setCopied(true), () => setError("Copying didn't work. Select the link and copy it."))}>{copied ? "Copied" : "Copy link"}</button>
          <button onClick={clear}>Done</button></div>
        {error && <p className="error" role="alert">{error}</p>}
      </div>
    );
  }
  return (
    <form className="sharebar" onSubmit={make}>
      <p><b>{picked.length === 0 ? "Choose the files to share" : `${picked.length} ${picked.length === 1 ? "file" : "files"} chosen`}</b> Anyone with the link sees their titles and previews, without an account. It keeps showing the version you share now. Cards and rights records stay inside.</p>
      {pdfs.length > 0 && <p className="warn">{names(pdfs)}: every page can be read through the link.</p>}
      {texts.length > 0 && <p className="warn">{names(texts)}: no preview, so only the title shows unless you allow downloads.</p>}
      {recordings.length > 0 && <p className="warn">{names(recordings)}: playing a recording sends the whole file, so a skilled person can save it even without downloads.</p>}
      {doubtful.length > 0 && <ul className="contracts">{doubtful.map((a) => <li key={a.id}>{a.title} <small><MarkLine mark={a.rights!} /></small></li>)}</ul>}
      <div className="line">
        <label>Title they will see<input name="title" required maxLength={120} placeholder="Spring shortlist" /></label>
        <label>Works for<select name="days" defaultValue="14"><option value="1">1 day</option><option value="7">7 days</option><option value="14">14 days</option><option value="30">30 days</option><option value="90">90 days</option></select></label>
        <label className="tick"><input type="checkbox" name="download" /> Allow downloads</label>
        <button className="primary" disabled={busy || picked.length === 0}>Make link</button>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
    </form>
  );
}

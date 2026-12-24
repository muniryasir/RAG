"use client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { useDesk } from "./layout";
import { MarkLine } from "@/components/rights";
import { Upload } from "@/components/upload";
import { Chat, isQuestion, useChat, type Subject } from "@/components/chat";
import { ShareBar } from "@/components/share";
import { api, clock, preview, type Asset } from "@/lib/api";

export default function Page() {
  return <Suspense><Files /></Suspense>;
}

type Result = { items: Asset[]; total: number };

/** Lists seen since the page was opened, so that going back shows them at once. They are refreshed right after. */
const seen = new Map<string, Result>();

function Files() {
  const { me, places, reload } = useDesk();
  const params = useSearchParams();
  const router = useRouter();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [text, setText] = useState(params.get("q") ?? "");
  const query = params.toString();
  const key = `${me.id}?${query}`;
  const [found, setFound] = useState<{ key: string; result: Result }>();
  const result = found?.key === key ? found.result : seen.get(key); // never the list of another search
  const [slow, setSlow] = useState(false);
  const q = params.get("q") ?? "";
  const latest = useRef(0);
  const [picked, setPicked] = useState<Asset[] | null>(null); // null while not choosing files

  const go = useCallback((change: Record<string, string | null>, replace = false) => {
    const next = new URLSearchParams(query);
    for (const [k, v] of Object.entries(change)) if (v) next.set(k, v); else next.delete(k);
    router[replace ? "replace" : "push"](`/${next.size ? `?${next}` : ""}`, { scroll: false });
  }, [query, router]);

  const load = useCallback(async (more = 0) => {
    const ticket = ++latest.current;
    setBusy(true);
    try {
      const r = await api<Result>(`/assets?${query}${query ? "&" : ""}offset=${more}`);
      if (ticket !== latest.current) return; // an older search finished late
      const old = more ? seen.get(key) : undefined;
      const now = old ? { items: [...old.items, ...r.items], total: r.total } : r;
      seen.set(key, now);
      setFound({ key, result: now });
      setError("");
    } catch (e) {
      if (ticket === latest.current) setError((e as Error).message);
    }
    if (ticket === latest.current) setBusy(false);
  }, [query, key]);

  useEffect(() => { void load(); }, [load]);

  // Search while typing, after a short pause. `sent` tells our own searches from Back and links, which fill the box.
  const sent = useRef(q);
  const search = useCallback((words: string) => {
    if (words === q) return;
    sent.current = words;
    go({ q: words || null }, !!q && !!words); // one step in the history for one search, not one for each letter
  }, [go, q]);
  useEffect(() => {
    if (q !== sent.current) { sent.current = q; setText(q); }
  }, [q]);
  useEffect(() => {
    const words = text.trim();
    if (words === sent.current || words.length === 1) return;
    const t = setTimeout(() => search(words), 350);
    return () => clearTimeout(t);
  }, [text, search]);

  useEffect(() => {
    setSlow(false);
    if (!busy) return;
    const t = setTimeout(() => setSlow(true), 3000);
    return () => clearTimeout(t);
  }, [busy, key]);

  // While files are being read, look again every few seconds.
  const waiting = result?.items.some((a) => a.status === "queued" || a.status === "processing");
  useEffect(() => {
    if (!waiting || (result?.items.length ?? 0) > 60) return;
    const t = setTimeout(() => load(), 2500);
    return () => clearTimeout(t);
  }, [waiting, result, load]);

  const client = places.find((p) => p.id === params.get("client_id"));
  const project = client?.projects.find((p) => p.id === params.get("project_id"));
  const canAdd = places.some((p) => p.role === "editor" || p.projects.some((x) => x.role === "editor"));
  const kind = params.get("kind");
  const tag = params.get("tag");

  const [asking, showChat] = useChat();
  const [question, setQuestion] = useState<{ text: string; n: number }>();
  const matches = q && result && !busy && result.items.length > 0 && result.items.length <= 20 ? result.items : [];
  const files = (list: Asset[]) => list.map((a) => ({ id: a.id, kind: a.kind }));
  const subjects: Subject[] = [
    ...(picked?.length ? [{ key: `picked ${picked.map((a) => a.id)}`, name: picked.length === 1 ? picked[0].title : `${picked.length} chosen files`, files: files(picked) }] : []),
    ...(project && client ? [{ key: project.id, name: `${client.name}: ${project.name}`, project_id: project.id }] : []),
    ...(client ? [{ key: client.id, name: client.name, client_id: client.id }] : []),
    { key: "all", name: "All files" },
    ...(matches.length ? [{ key: `matches ${matches.map((a) => a.id)}`, name: `${matches.length === 1 ? "The match" : `The ${matches.length} matches`} for “${q}”`, files: files(matches) }] : []),
  ];

  return (
    <div className="desk" data-chat={asking}>
    <div className="page"><div className="files">
      <title>{`${project?.name ?? client?.name ?? "Files"} | Rightshelf`}</title>
      <aside aria-label="Clients">
        <button className="place" aria-pressed={!client} onClick={() => go({ client_id: null, project_id: null })}>
          All clients <span>{places.reduce((n, p) => n + p.files, 0)}</span>
        </button>
        {places.map((p) => (
          <div key={p.id}>
            <button className="place" aria-pressed={client?.id === p.id && !project} onClick={() => go({ client_id: p.id, project_id: null })}>{p.name} <span>{p.files}</span></button>
            {client?.id === p.id && p.projects.map((x) => (
              <button key={x.id} className="place inner" aria-pressed={project?.id === x.id} onClick={() => go({ client_id: p.id, project_id: x.id })}>{x.name} <span>{x.files}</span></button>
            ))}
          </div>
        ))}
      </aside>

      <section>
        <form className="search" role="search" onSubmit={(e) => { e.preventDefault(); search(text.trim()); }}>
          <input type="search" value={text} onChange={(e) => setText(e.target.value)} placeholder="A bay from above, LT-207, no television…" aria-label="Search files by what they show or say" maxLength={300} />
          <button className="primary">Search</button>
        </form>
        <div className="bar">
          <div className="choice" role="group" aria-label="Kind of file">
            {([[null, "Everything"], ["image", "Images"], ["document", "Documents"], ["video", "Video"], ["audio", "Audio"]] as const).map(([v, name]) => (
              <button key={name} aria-pressed={kind === v} onClick={() => go({ kind: v })}>{name}</button>
            ))}
          </div>
          {tag && <button className="tag on" onClick={() => go({ tag: null })} aria-label={`Remove the tag ${tag}`}>{tag} ×</button>}
          <p className="count" role="status">
            {result && !busy ? (q ? `${result.total} ${result.total === 1 ? "match" : "matches"} for “${q}”` : `${result.total} ${result.total === 1 ? "file" : "files"}`) : result || error ? "" : q ? `Searching for “${q}”…${slow ? " The first search after a start takes longer." : ""}` : "Loading files…"}
          </p>
          <button className="add" aria-expanded={asking} onClick={() => showChat(!asking)}>Ask</button>
          <button className="add" aria-pressed={!!picked} onClick={() => setPicked(picked ? null : [])}>{picked ? "Stop choosing" : "Choose files"}</button>
          {canAdd && <Upload client={client?.id} project={project?.id} onAdded={() => { void load(); void reload(); }} />}
        </div>
        {isQuestion(text) && <p className="hint suggest">This reads like a question. <button onClick={() => { showChat(true); setQuestion({ text: text.trim(), n: Date.now() }); }}>Ask this question</button></p>}
        {picked && !canAdd && <p className="hint suggest">{picked.length ? `${picked.length} chosen.` : "Tick the files you want to ask about."}{picked.length > 0 && !asking && <> <button onClick={() => showChat(true)}>Ask about them</button></>}</p>}
        {picked && canAdd && <ShareBar picked={picked} clear={() => setPicked(null)} />}
        {error && <p className="error" role="alert">{error}</p>}
        {result?.items.length === 0 && (
          <div className="empty">
            {q ? <><h2>Nothing matches “{q}”</h2><p>Describe what the picture shows, or use a word from the document. {client && "You are searching one client only."}</p></>
              : places.length === 0 ? <><h2>No clients yet</h2><p>You can&apos;t open any client&apos;s files yet. An admin can give you access.</p></>
              : <><h2>No files here yet</h2><p>{canAdd ? "Add images, video, audio, PDFs, Word files or notes, and they become searchable. Most take a few seconds, long recordings some minutes." : "Files will show up here when your agency adds them."}</p></>}
          </div>
        )}
        {/* The last list stays faintly visible, and can't be opened, until the new one is there. */}
        <Sheet items={(result ?? found?.result)?.items ?? []} stale={!result} searching={!!q} picked={picked} toggle={(a) => setPicked((p) => p && (p.some((x) => x.id === a.id) ? p.filter((x) => x.id !== a.id) : [...p, a]))} />
        {result && !q && result.items.length < result.total && <button className="more" disabled={busy} onClick={() => load(result.items.length)}>Show more</button>}
      </section>
    </div></div>
    {asking && <Chat subjects={subjects} question={question} close={() => { showChat(false); setQuestion(undefined); if (params.get("chat")) go({ chat: null }, true); }} />}
    </div>
  );
}

/** A contact sheet: rows of frames at their own proportions, with the caption on the film edge. */
function Sheet({ items, stale, searching, picked, toggle }: { items: Asset[]; stale: boolean; searching: boolean; picked: Asset[] | null; toggle: (a: Asset) => void }) {
  return (
    <ul className="sheet" inert={stale} aria-busy={stale}>
      {items.map((a, i) => {
        const ratio = a.width ? Math.min(2.2, Math.max(0.62, a.width / (a.height ?? 1))) : a.kind === "audio" ? 1.3 : 0.95;
        const ready = a.status === "ready";
        const chosen = !!picked?.some((x) => x.id === a.id);
        return (
          <li key={a.id} style={{ "--r": ratio } as React.CSSProperties} className={a.kind} data-chosen={chosen}>
            {picked && <label className="pick"><input type="checkbox" checked={chosen} onChange={() => toggle(a)} /><span className="hidden">Choose {a.title}</span></label>}
            <Link href={`/files/${a.id}${a.match?.at ? `?t=${Math.floor(a.match.at)}` : ""}`} onClick={(e) => { if (picked) { e.preventDefault(); toggle(a); } }}>
              <span className="frame">
                {ready && (a.kind === "image" || a.kind === "video" || a.mime === "application/pdf") ? <img src={preview(a.id)} alt="" loading="lazy" />
                  : <span className="paper">{a.status === "failed" ? "Couldn't be read" : ready ? a.title : "Reading…"}</span>}
                {a.duration && <span className="length">{clock(a.duration)}</span>}
                {searching && !stale && i === 0 && <svg className="ring" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"><path pathLength="1" d="M10 58C1 18 40 4 66 6c34 3 33 48 20 70C74 97 28 98 12 78 4 66 6 44 22 26" /></svg>}
              </span>
              <span className="edge"><b>{a.title}</b><small>{a.client}</small>{a.rights && ready && <MarkLine mark={a.rights} />}</span>
              {searching && a.match && a.match.source === "document" && (
                <q>{a.match.heading && <b>{a.match.heading} </b>}{a.match.body.replace(/\s+/g, " ").slice(0, 110)}{a.match.body.length > 110 && "…"}</q>
              )}
            </Link>
          </li>
        );
      })}
    </ul>
  );
}

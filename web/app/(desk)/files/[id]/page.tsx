"use client";
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { useDesk } from "../../layout";
import { ContractRights, ImageRights } from "@/components/rights";
import { Chat, useChat } from "@/components/chat";
import { Player } from "@/components/player";
import { api, clock, day, fileSize, preview, type AssetDetail } from "@/lib/api";
import { Markdown, cardBody } from "@/lib/markdown";

export default function Page() {
  return <Suspense><File /></Suspense>;
}

function File() {
  const { id } = useParams<{ id: string }>();
  const params = useSearchParams();
  const wanted = Number(params.get("page")) || 1;
  const at = Number(params.get("t")) || 0;
  const player = useRef<HTMLVideoElement & HTMLAudioElement>(null);
  const { places, reload } = useDesk();
  const router = useRouter();
  const [a, setA] = useState<AssetDetail>();
  const [page, setPage] = useState(wanted);
  const [draft, setDraft] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [missing, setMissing] = useState("");
  const [busy, setBusy] = useState(false);
  const [place, setPlace] = useState<string | null>(null); // where to move it, once chosen

  const [asking, showChat] = useChat();

  const load = useCallback(() => api<AssetDetail>(`/assets/${id}`).then(setA, (e) => setMissing(e.message)), [id]);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => setPage(wanted), [wanted]);
  const waiting = a?.status === "queued" || a?.status === "processing";
  useEffect(() => {
    if (!waiting) return;
    const t = setInterval(load, 2000);
    return () => clearInterval(t);
  }, [waiting, load]);

  if (missing) return <div className="empty"><h1>{missing}</h1><p>It may have been deleted, or you may not have access to its client.</p><Link href="/">Back to files</Link></div>;
  if (!a) return <div className="blank" aria-busy="true" />;

  async function run(what: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await what();
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  }
  const save = () => run(async () => { await api(`/assets/${id}/card`, { method: "PUT", json: { card: draft } }); await load(); setDraft(null); });
  const again = () => run(async () => { await api(`/assets/${id}/reprocess`, { method: "POST" }); await load(); });
  const remove = async () => {
    if (confirm(`Delete “${a.title}”? The file, its card and its search entries are removed for good.`) && (await run(() => api(`/assets/${id}`, { method: "DELETE" })))) {
      void reload();
      router.push("/");
    }
  };
  const here = a.project_id ? `${a.client_id}/${a.project_id}` : a.client_id;
  const move = () => {
    const [client_id, project_id] = place!.split("/");
    const client = places.find((p) => p.id === client_id)?.name;
    if (client_id !== a.client_id && !confirm(`Move “${a.title}” from ${a.client} to ${client}? People with access to ${client} will be able to open it, and people with access only to ${a.client} will not.`)) return;
    void run(async () => {
      await api(`/assets/${id}/move`, { json: { client_id, project_id: project_id ?? null } });
      setPlace(null);
      await Promise.all([load(), reload()]);
    });
  };
  const pdf = a.mime === "application/pdf";
  const recording = a.kind === "video" || a.kind === "audio";
  const seek = (t: number) => { if (player.current) { player.current.currentTime = t; void player.current.play(); } };
  const source = `/api/assets/${id}/file?inline=true&v=${a.version}`;

  return (
    <div className="desk" data-chat={asking}>
    <div className="page"><div className="file">
      <title>{`${a.title} | Rightshelf`}</title>
      <div className="view">
        {a.status === "ready" && (a.kind === "image" || pdf) ? (
          <a href={`/api/assets/${id}/file?inline=true&v=${a.version}${pdf ? `#page=${page}` : ""}`} target="_blank" rel="noreferrer" title="Open the original">
            <img src={preview(id, `?size=large&page=${pdf ? page : 1}&v=${a.version}`)} alt={a.kind === "image" ? a.title : `Page ${page} of ${a.title}`} />
          </a>
        ) : a.status === "ready" && recording ? (
          <div className="player">
            <Player ref={player} key={a.version} kind={a.kind} src={source} at={at} poster={preview(id, `?v=${a.version}`)} help={<>Your browser can&apos;t play this format. <a href={`/api/assets/${id}/file?v=${a.version}`}>Download it</a> to watch or listen to it.</>} />
            {a.passages.length > 0 ? <><h2>Transcript</h2><p className="hint">Written automatically. Names are often wrong.</p>
              <ol className="transcript">{a.passages.map((p) => <li key={p.id}><button onClick={() => seek(p.at_seconds ?? 0)} aria-label={`Play from ${clock(p.at_seconds ?? 0)}`}>{clock(p.at_seconds ?? 0)}</button><p>{p.body}</p></li>)}</ol></> : <p className="hint">No speech was found.</p>}
          </div>
        ) : waiting ? <p className="note">Reading this file. {recording ? "A long recording takes some minutes." : "It will be searchable in a few seconds."}</p>
          : a.status === "failed" ? <p className="note">{a.error}</p>
          : <article className="reading">{a.passages.map((p) => <section key={p.id}>{p.heading && <h3>{p.heading}</h3>}<Markdown text={p.body} /></section>)}</article>}
        {pdf && (a.pages ?? 1) > 1 && (
          <div className="pager"><button disabled={page < 2} onClick={() => setPage(page - 1)}>Previous</button> Page {page} of {a.pages} <button disabled={page >= a.pages!} onClick={() => setPage(page + 1)}>Next</button></div>
        )}
      </div>

      <div className="card">
        <div className="row between"><h1>{a.title}</h1><button className="ask-it" aria-expanded={asking} onClick={() => showChat(!asking)}>Ask</button></div>
        <p className="path"><Link href={`/?client_id=${a.client_id}`}>{a.client}</Link>{a.project && <> / <Link href={`/?client_id=${a.client_id}&project_id=${a.project_id}`}>{a.project}</Link></>}</p>
        {error && <p className="error" role="alert">{error}</p>}
        {draft !== null ? (
          <div className="editing">
            <label htmlFor="card">Card, in Markdown. You can change the title, the tags and everything below the second line of dashes.</label>
            <textarea id="card" value={draft} onChange={(e) => setDraft(e.target.value)} rows={20} spellCheck />
            <div className="row"><button className="primary" onClick={save} disabled={busy}>{busy ? "Saving…" : "Save card"}</button><button onClick={() => { setDraft(null); setError(""); }}>Cancel</button></div>
          </div>
        ) : (
          <>
            {a.tags.length > 0 && <p className="tags">{a.tags.map((t) => <Link key={t} className="tag" href={`/?tag=${encodeURIComponent(t)}`}>{t}</Link>)}</p>}
            {a.card_edited && a.card_version < a.version && <p className="warn">This card was written for an earlier version. Check that it still fits, then save it.</p>}
            <div className="prose"><Markdown text={cardBody(a.card_md)} /></div>
            {a.can_edit && !waiting && a.card_md && <button onClick={() => setDraft(a.card_md)}>Edit card</button>}
          </>
        )}
        {a.status === "ready" && (a.kind === "image" || a.kind === "video" ? <ImageRights id={id} version={a.updated_at} /> : a.kind === "audio" ? null : <ContractRights id={id} version={a.updated_at} canEdit={a.can_edit} />)}
        <dl className="facts">
          <dt>File</dt><dd><a href={`/api/assets/${id}/file?v=${a.version}`}>{a.filename}</a>, {fileSize(a.size)}</dd>
          {a.width && <><dt>Size</dt><dd>{a.width} × {a.height} pixels</dd></>}
          {a.duration && <><dt>Length</dt><dd>{clock(a.duration)}</dd></>}
          {a.alike.length > 0 && <><dt>Looks like</dt><dd>{a.alike.map((x, i) => <span key={x.id}>{i > 0 && ", "}<Link href={`/files/${x.id}`}>{x.title}</Link>{x.same ? " (the same file)" : ""}</span>)}</dd></>}
          {a.pages && <><dt>Pages</dt><dd>{a.pages}{a.ocr_pages > 0 && `, ${a.ocr_pages === a.pages ? "all" : a.ocr_pages} read from a scan`}</dd></>}
          <dt>Added</dt><dd>{day(a.created_at)}{a.uploaded_by && ` by ${a.uploaded_by}`}</dd>
          {a.can_edit && !waiting && (
            <><dt><label htmlFor="move">Belongs to</label></dt><dd>
              <select id="move" disabled={busy} value={place ?? here} onChange={(e) => setPlace(e.target.value)}>
                {places.flatMap((p) => [
                  <option key={p.id} value={p.id} disabled={p.role !== "editor"}>{p.name}</option>,
                  ...p.projects.map((x) => <option key={x.id} value={`${p.id}/${x.id}`} disabled={x.role !== "editor"}>{p.name}: {x.name}</option>),
                ])}
              </select>
              {place && place !== here && <span className="row under"><button className="primary" onClick={move} disabled={busy}>Move file</button><button onClick={() => setPlace(null)}>Cancel</button></span>}</dd></>
          )}
        </dl>
        {a.can_edit && !waiting && <div className="row"><button onClick={again} disabled={busy}>Read the file again</button><button className="danger" onClick={remove} disabled={busy}>Delete file</button></div>}
        {!waiting && <Versions a={a} busy={busy} run={run} load={load} />}
        {pdf && a.passages.length > 0 && (
          <details><summary>Text found in this file</summary><div className="reading">{a.passages.map((p) => <section key={p.id}>{p.heading && <h3>{p.heading}</h3>}<Markdown text={p.body} /></section>)}</div></details>
        )}
      </div>
    </div></div>
    {asking && <Chat close={() => { showChat(false); if (params.get("chat")) router.replace(`/files/${id}${params.get("page") ? `?page=${params.get("page")}` : ""}`, { scroll: false }); }}
      subjects={[{ key: a.id, name: a.title, files: [{ id: a.id, kind: a.kind }] }, { key: a.client_id, name: a.client, client_id: a.client_id }]} />}
    </div>
  );
}

function Versions({ a, busy, run, load }: { a: AssetDetail; busy: boolean; run: (what: () => Promise<unknown>) => Promise<boolean>; load: () => Promise<void> }) {
  if (!a.can_edit && a.versions.length === 0) return null;
  const add = (files: FileList | null) => {
    if (!files?.[0]) return;
    const body = new FormData();
    body.set("file", files[0]);
    void run(async () => { await api(`/assets/${a.id}/versions`, { body }); await load(); });
  };
  return (
    <section className="rights" aria-labelledby="versions-title">
      <h2 id="versions-title">Versions</h2>
      <ul className="contracts">
        <li><b>Version {a.version}</b><small>{a.filename}, now</small></li>
        {a.versions.map((v) => (
          <li key={v.version}><a href={`/api/assets/${a.id}/versions/${v.version}/file`}>Version {v.version}</a><small>{v.filename}, replaced {day(v.replaced_at)}{v.uploaded_by && `, added by ${v.uploaded_by}`}</small>
            {a.can_edit && <button className="quiet" disabled={busy} onClick={() => run(async () => { await api(`/assets/${a.id}/versions/${v.version}/restore`, { method: "POST" }); await load(); })}>Bring back</button>}
            {a.can_edit && <button className="quiet" disabled={busy} onClick={() => { if (confirm(`Delete version ${v.version} (${v.filename}) for good?${v.links ? ` ${v.links} shared ${v.links === 1 ? "link shows" : "links show"} this version and will no longer show it.` : ""}`)) void run(async () => { await api(`/assets/${a.id}/versions/${v.version}`, { method: "DELETE" }); await load(); }); }}>Delete<span className="hidden"> version {v.version}</span></button>}</li>
        ))}
      </ul>
      {a.can_edit && <label className="button">Add a new version<input type="file" className="hidden" disabled={busy} onChange={(e) => { add(e.target.files); e.target.value = ""; }} /></label>}
    </section>
  );
}

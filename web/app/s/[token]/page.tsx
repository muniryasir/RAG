"use client";
import { useParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { Player } from "@/components/player";
import { Mark } from "@/components/mark";
import { api, clock, day, fileSize } from "@/lib/api";

type Shown = { id: string; title: string; kind: string; mime: string; size: number; width: number | null; height: number | null; pages: number | null; duration: number | null };
type Share = { title: string; by: string; until: string; download: boolean; files: Shown[] };

/** What someone without an account sees. */
export default function Shared() {
  const { token } = useParams<{ token: string }>();
  const [s, setS] = useState<Share>();
  const [error, setError] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  const [page, setPage] = useState(1);
  const dialog = useRef<HTMLDialogElement>(null);
  const asked = useRef(false);
  useEffect(() => {
    if (asked.current) return; // counted once per visit
    asked.current = true;
    api<Share>(`/share/${token}`).then(setS, (e) => setError(e.message));
  }, [token]);

  const base = `/api/share/${token}`;
  const f = open === null ? undefined : s?.files[open];
  const show = (i: number) => { setOpen(i); setPage(1); if (!dialog.current?.open) dialog.current?.showModal(); };
  const seen = (x: Shown) => x.kind === "image" || x.kind === "video" || x.mime === "application/pdf";

  return (
    <main className="shared">
      <title>{s ? `${s.title} | Rightshelf` : "Shared files"}</title>
      <meta name="robots" content="noindex" />
      <header><Mark />{s && <p>From {s.by}, until {day(s.until)}</p>}</header>
      {error && <div className="empty"><h1>This link doesn&apos;t work</h1><p>{error}</p></div>}
      {s && <>
        <h1>{s.title}</h1>
        <ul className="sheet">
          {s.files.map((x, i) => (
            <li key={x.id} style={{ "--r": x.width ? Math.min(2.2, Math.max(0.62, x.width / (x.height ?? 1))) : 0.95 } as React.CSSProperties} className={x.kind}>
              <button className="plainframe" onClick={() => show(i)}>
                <span className="frame">{seen(x) ? <img src={`${base}/${x.id}/preview`} alt="" loading="lazy" /> : <span className="paper">{x.title}</span>}{x.duration && <span className="length">{clock(x.duration)}</span>}</span>
                <span className="edge"><b>{x.title}</b></span>
              </button>
            </li>
          ))}
        </ul>
      </>}
      <dialog ref={dialog} className="big" aria-label={f?.title} onClick={(e) => e.target === dialog.current && dialog.current?.close()} onClose={() => { setOpen(null); setPage(1); }}
        onKeyDown={(e) => { if (!s || open === null || ["VIDEO", "AUDIO"].includes((e.target as HTMLElement).tagName)) return; if (e.key === "ArrowRight" && open < s.files.length - 1) show(open + 1); if (e.key === "ArrowLeft" && open > 0) show(open - 1); }}>
        {s && f && open !== null && <div className="inside">
          <div className="row between"><h2>{f.title}</h2><button onClick={() => dialog.current?.close()}>Close</button></div>
          {f.kind === "video" || f.kind === "audio" ? <Player key={f.id} kind={f.kind} src={`${base}/${f.id}/file?inline=true`} keep={!s.download} help={<>Your browser can&apos;t play this format.{s.download && " Download the file to watch or listen to it."}</>} />
            : seen(f) ? <img key={`${f.id}${page}`} src={`${base}/${f.id}/preview?size=large&page=${page}`} alt={f.pages ? `Page ${page} of ${f.title}` : f.title} /> : <p>This file has no preview.{s.download && " Download it to read it."}</p>}
          <div className="row">
            {s.files.length > 1 && <><button disabled={open === 0} onClick={() => show(open - 1)}>Previous file</button><button disabled={open === s.files.length - 1} onClick={() => show(open + 1)}>Next file</button></>}
            {(f.pages ?? 1) > 1 && <><button disabled={page < 2} onClick={() => setPage(page - 1)}>Page back</button>Page {page} of {f.pages}<button disabled={page >= f.pages!} onClick={() => setPage(page + 1)}>Page on</button></>}
            {s.download && <a className="button" href={`${base}/${f.id}/file`}>Download, {fileSize(f.size)}</a>}
          </div>
        </div>}
      </dialog>
    </main>
  );
}

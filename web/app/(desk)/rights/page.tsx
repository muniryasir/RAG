"use client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { useDesk } from "../layout";
import { ImageRights, Pencil } from "@/components/rights";
import { api, day, preview, type Mark } from "@/lib/api";

type Img = { id: string; title: string; client: string; width: number | null; height: number | null; rights: Mark; contracts: { id: string; title: string }[] };
type Draft = { id: string; title: string; client: string; kind: string; licensor: string | null; ends: string | null; perpetual: boolean };

// The most urgent first: this is also the order of the table until a column is chosen.
const GROUPS: { key: string; name: string; what: string; states: Mark["state"][] }[] = [
  { key: "ended", name: "Ended", what: "Take these down, or renew the licence.", states: ["expired"] },
  { key: "soon", name: "Ending soon", what: "These end in the next 60 days. Renew now, or plan a replacement.", states: ["soon"] },
  { key: "none", name: "No licence", what: "Don't use these until you have one.", states: ["none"] },
  { key: "waiting", name: "Waiting", what: "The contract or its link isn't confirmed, is unclear, hasn't started, or is in a place you can't open.", states: ["draft", "unclear", "upcoming", "hidden"] },
  { key: "licensed", name: "Licensed", what: "Each contract still limits where and how. Choose an image to check a use.", states: ["active"] },
];
const urgency = (i: Img) => GROUPS.findIndex((g) => g.states.includes(i.rights.state));

const STATUS: Record<Mark["state"], string> = {
  active: "Licensed", soon: "Ending soon", expired: "Ended", none: "No licence",
  draft: "Not confirmed yet", unclear: "Check the contract", upcoming: "Not started", hidden: "Ask about rights",
};
const statusText = (m: Mark) => (m.state === "upcoming" && m.until ? `Starts ${day(m.until)}` : STATUS[m.state]);
// For a licence that hasn't started, the date in the mark is its first day.
const ends = (m: Mark) => (m.state === "upcoming" ? null : m.until);
const endsText = (m: Mark) => { const d = ends(m); return d ? day(d) : m.state === "active" ? "No end date" : "–"; };

const byText = (a: string, b: string) => a.localeCompare(b);
const COLUMNS: { key: string; name: string; order: (a: Img, b: Img) => number }[] = [
  { key: "image", name: "Image", order: (a, b) => byText(a.title, b.title) },
  { key: "client", name: "Client", order: (a, b) => byText(a.client, b.client) },
  { key: "status", name: "Status", order: (a, b) => urgency(a) - urgency(b) },
  { key: "ends", name: "Ends", order: (a, b) => byText(ends(a.rights) ?? "9999", ends(b.rights) ?? "9999") },
  { key: "contract", name: "Contract", order: (a, b) => byText(a.contracts[0]?.title ?? "\uffff", b.contracts[0]?.title ?? "\uffff") },
];

export default function Page() {
  return <Suspense><Rights /></Suspense>;
}

function Rights() {
  const { places } = useDesk();
  const params = useSearchParams();
  const router = useRouter();
  const client = params.get("client") ?? "";
  const show = GROUPS.find((g) => g.key === params.get("show"));
  const [sort, down] = [(params.get("sort") ?? "").replace("-", ""), params.get("sort")?.startsWith("-")];
  const [d, setD] = useState<{ images: Img[]; drafts: Draft[] }>();
  const [error, setError] = useState("");
  useEffect(() => {
    let current = true;
    api<typeof d>(`/rights${client ? `?client_id=${client}` : ""}`).then((r) => { if (current) { setD(r); setError(""); } }, (e) => current && setError(e.message));
    return () => { current = false; };
  }, [client]);

  // Everything chosen here is in the address, so Back from a file returns to the same rows and the same open image.
  const go = useCallback((change: Record<string, string | null>, push = false) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(change)) if (v) next.set(k, v); else next.delete(k);
    router[push ? "push" : "replace"](`/rights${next.size ? `?${next}` : ""}`, { scroll: false });
  }, [params, router]);

  const all = d?.images ?? [];
  const column = COLUMNS.find((c) => c.key === sort);
  const urgent = (a: Img, b: Img) => urgency(a) - urgency(b) || COLUMNS[3].order(a, b) || byText(a.title, b.title);
  const list = all.filter((i) => !show || show.states.includes(i.rights.state))
    .sort((a, b) => (column ? column.order(a, b) * (down ? -1 : 1) : 0) || urgent(a, b));
  const open = list.find((i) => i.id === params.get("file"));
  const pick = (id: string) => go({ file: id === open?.id ? null : id }, !open);

  return (
    <div className="desk" data-look={!!open}>
      <div className="page"><div className="rightspage">
        <title>Rights | Rightshelf</title>
        <div className="row between"><h1>What may be used</h1>
          <select aria-label="Client" value={client} onChange={(e) => go({ client: e.target.value, file: null })}><option value="">All clients</option>{places.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></div>
        {error && <p className="error" role="alert">{error}</p>}
        {d && d.drafts.length > 0 && (
          <details className="todo"><summary>{d.drafts.length === 1 ? "1 contract to confirm" : `${d.drafts.length} contracts to confirm`}</summary>
            <p className="lead">These were read automatically. Nothing counts as licensed until someone compares the reading with the contract.</p>
            <ul className="contracts">{d.drafts.map((x) => <li key={x.id}><Link href={`/files/${x.id}`}>{x.title}</Link><small>{x.client}{x.licensor && `, from ${x.licensor}`}{x.ends && `, ends ${day(x.ends)}`}</small></li>)}</ul></details>
        )}
        {all.length > 0 && (
          <section>
            <div className="choice" role="group" aria-label="Show">
              <button aria-pressed={!show} onClick={() => go({ show: null })}>All <small>{all.length}</small></button>
              {GROUPS.map((g) => <button key={g.key} aria-pressed={show === g} onClick={() => go({ show: g.key })}>{g.name} <small>{all.filter((i) => g.states.includes(i.rights.state)).length}</small></button>)}
            </div>
            {show && <p className="lead">{show.what}</p>}
            {list.length === 0 ? <p>No images here.</p> : (
              <table className="marks">
                <thead><tr><th className="thumb"><span className="hidden">Picture</span></th>{COLUMNS.map((c) => (
                  <th key={c.key} className={`c-${c.key}`} aria-sort={column === c ? (down ? "descending" : "ascending") : undefined}>
                    <button onClick={() => go({ sort: column !== c ? c.key : down ? null : `-${c.key}` })}>{c.name}<span aria-hidden="true">{column === c ? (down ? " ↓" : " ↑") : ""}</span></button></th>
                ))}</tr></thead>
                <tbody>{list.map((i) => (
                  <tr key={i.id} data-open={i === open} onClick={(e) => { if (!(e.target as Element).closest("a, button")) pick(i.id); }}>
                    <td className="thumb"><img src={preview(i.id)} alt="" loading="lazy" /></td>
                    <th scope="row"><button aria-expanded={i === open} onClick={() => pick(i.id)}>{i.title}</button></th>
                    <td className="c-client">{i.client}</td>
                    <td className="c-status"><span className="markline"><Pencil state={i.rights.state} /><span>{statusText(i.rights)}</span></span></td>
                    <td className="c-ends">{endsText(i.rights)}</td>
                    <td className="c-contract">{i.contracts.length === 0 ? "–" : i.contracts.map((x) => <Link key={x.id} href={`/files/${x.id}`}>{x.title}</Link>)}</td>
                  </tr>
                ))}</tbody>
              </table>
            )}
          </section>
        )}
        {d && all.length === 0 && <div className="empty"><h2>No images yet</h2><p>Images and their contracts show up here once they are added.</p></div>}
      </div></div>
      {open && <Look key={open.id} image={open} close={() => go({ file: null })} />}
    </div>
  );
}

/** The chosen image beside the table: larger, with its contracts and the check, and the way to its own page. */
function Look({ image, close }: { image: Img; close: () => void }) {
  const title = useRef<HTMLHeadingElement>(null);
  useEffect(() => { title.current?.focus({ preventScroll: true }); }, []);
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") close(); };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, [close]);
  return (
    <aside className="look" aria-labelledby="look-title">
      <header><h2 id="look-title" ref={title} tabIndex={-1}>{image.title}</h2><button className="shut" onClick={close} aria-label="Close">×</button></header>
      <div className="inner">
        <Link href={`/files/${image.id}`} tabIndex={-1} aria-hidden="true"><img src={preview(image.id, "?size=large")} alt="" width={image.width ?? 4} height={image.height ?? 3} /></Link>
        <div className="row between"><span className="hint">{image.client}</span><Link className="button strong" href={`/files/${image.id}`}>Open details</Link></div>
        <ImageRights id={image.id} version="" />
      </div>
    </aside>
  );
}

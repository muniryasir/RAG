"use client";
import Link from "next/link";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, CHANNELS, day, type Allow, type Clause, type Licence, type Mark, type Verdict } from "@/lib/api";

const WORDS: Record<Mark["state"], (until: string) => string> = {
  active: (d) => (d ? `Licensed until ${d}` : "Licensed, no end date"),
  soon: (d) => `Ends ${d}`,
  expired: (d) => `Ended ${d}`,
  upcoming: (d) => `Starts ${d}`,
  draft: () => "Not confirmed yet",
  unclear: (d) => (d ? `Check the contract, ends ${d}` : "Check the contract"),
  hidden: () => "Ask about rights",
  none: () => "No licence on file",
};
export const markText = (m: Mark) => WORDS[m.state](m.until ? day(m.until) : "");

/** The picture editor's pencil: a tick, a cross, or a question mark, drawn by hand. */
export function Pencil({ state }: { state: Mark["state"] | Allow }) {
  const kind = { active: "yes", yes: "yes", soon: "soon", expired: "no", none: "no", no: "no", upcoming: "ask", draft: "ask", unclear: "ask", hidden: "ask", ask: "ask" }[state];
  const d = {
    yes: "M4 13C6 15 8 18 9 20 12 13 16 7 21 3",
    soon: "M12 3C5 3 2 9 4 15 6 21 16 22 20 16 23 10 19 3 11 3M12 8 12 13 16 15",
    no: "M4 4C9 9 15 15 20 21M20 3C15 9 9 15 4 20",
    ask: "M6 8C6 2 18 1 18 8 18 13 12 12 12 17M12 21.5 12 22",
  }[kind]!;
  return <svg className={`pencil p-${kind}`} viewBox="0 0 24 24" aria-hidden="true"><path d={d} /></svg>;
}

export function MarkLine({ mark }: { mark: Mark }) {
  return <span className="markline"><Pencil state={mark.state} /><span>{markText(mark)}</span></span>;
}

function Proof({ c, doc, title }: { c: Clause | null; doc: string | null; title?: string | null }) {
  if (!c?.quote) return doc && title ? <small><Link href={`/files/${doc}`}>{title}</Link></small> : null;
  return (
    <small className="proof">
      <q>{c.quote}</q> <Link href={`/files/${doc}${c.page ? `?page=${c.page}` : ""}`}>{title ? `${title}, ` : ""}{c.heading ?? (c.page ? `page ${c.page}` : "in the contract")}</Link>
    </small>
  );
}

const HEAD: Record<Verdict["verdict"], string> = {
  yes: "Yes, under the contracts on file",
  ask: "Check first",
  no: "No, not under the contracts on file",
  none: "No licence is on file",
};

/** On an image: its mark, the contracts behind it, and a form to check a planned use. */
export function ImageRights({ id, version }: { id: string; version: string }) {
  const [r, setR] = useState<{ status: Mark; licences: Licence[]; hidden: number }>();
  const [answer, setAnswer] = useState<Verdict>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { setAnswer(undefined); api<typeof r>(`/assets/${id}/rights`).then(setR, (e) => setError(e.message)); }, [id, version]);

  async function check(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    setBusy(true);
    setError("");
    try {
      setAnswer(await api<Verdict>(`/assets/${id}/rights/check`, { json: Object.fromEntries(["channel", "territory", "start", "end"].map((k) => [k, f.get(k) || null])) }));
    } catch (err) {
      setAnswer(undefined);
      setError((err as Error).message);
    }
    setBusy(false);
  }

  if (!r) return error ? <p className="error" role="alert">{error}</p> : null;
  return (
    <section className="rights" aria-labelledby="rights-title">
      <h2 id="rights-title">Where it may be used</h2>
      <p className="state"><MarkLine mark={r.status} /></p>
      {r.licences.length > 0 && <ul className="contracts">{r.licences.map((l) => (
        <li key={l.document_id}><Link href={`/files/${l.document_id}`}>{l.title}</Link><small>{l.kind === "release" ? "Release" : "Licence"}{l.licensor && ` from ${l.licensor}`}{l.ends ? `, ends ${day(l.ends)}` : l.perpetual ? ", no end date" : ""}{!l.confirmed ? ", not confirmed" : !l.approved ? ", link not confirmed" : ""}</small></li>
      ))}</ul>}
      {r.hidden > 0 && <p className="hint">{r.hidden === 1 ? "One contract" : `${r.hidden} contracts`} for this image can only be opened by others on this client.</p>}
      {r.status.state === "none" && <p className="hint">Add the contract as a document. If it names this file, the link is proposed by itself.</p>}
      <form onSubmit={check} onChange={() => setAnswer(undefined)}>
        <label>Planned use<select name="channel" required defaultValue=""><option value="" disabled>Choose</option>{Object.entries(CHANNELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
        <label>Countries<input name="territory" list="countries" placeholder="United Kingdom, Ireland" maxLength={200} /></label>
        <Countries />
        <label>First day<input name="start" type="date" /></label>
        <label>Last day<input name="end" type="date" /></label>
        <button className="primary" disabled={busy}>Check this use</button>
      </form>
      {error && <p className="error" role="alert">{error}</p>}
      <div aria-live="polite">
        {answer && (
          <div className="verdict">
            <h3><Pencil state={answer.verdict} />{HEAD[answer.verdict]}</h3>
            <ul>{answer.reasons.map((x, i) => <li key={i}><Pencil state={x.verdict} /><span>{x.text}<Proof c={x.clause} doc={x.document_id} title={x.title} /></span></li>)}</ul>
            {answer.verdict !== "no" && answer.notes.length > 0 && <><h4>These conditions apply too</h4><ul className="plain">{answer.notes.map((n, i) => <li key={i}>{n.text}</li>)}</ul></>}
            <p className="hint">This compares your plan with the recorded contracts. It isn&apos;t legal advice.</p>
          </div>
        )}
      </div>
    </section>
  );
}

function Countries() {
  return <datalist id="countries">{["Worldwide", "United Kingdom", "Ireland", "European Union", "United States", "Canada", "Germany", "France", "Spain", "Italy", "Netherlands", "Australia", "India", "Pakistan", "United Arab Emirates"].map((c) => <option key={c} value={c} />)}</datalist>;
}

type Img = { id: string; title: string; approved: boolean };
type Doc = { licence: Licence | null; images: Img[]; others: Img[] };

/** On a document: what was read from the contract, next to the words that say so, for a person to confirm. */
export function ContractRights({ id, version, canEdit }: { id: string; version: string; canEdit: boolean }) {
  const [d, setD] = useState<Doc>();
  const [edit, setEdit] = useState<Licence | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => api<Doc>(`/assets/${id}/rights`).then(setD, (e) => setError(e.message)), [id]);
  useEffect(() => { setEdit(null); void load(); }, [load, version]);

  async function run(what: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await what();
      await load();
      setEdit(null);
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  }
  if (!d) return error ? <p className="error" role="alert">{error}</p> : null;
  const read = () => run(() => api(`/assets/${id}/licence/read`, { method: "POST" }));
  const l = d.licence && !d.licence.dismissed ? d.licence : null;
  if (!l) {
    return canEdit ? <section className="rights"><h2>Usage rights</h2><p className="hint">This doesn&apos;t look like a licence or a release.</p>{error && <p className="error" role="alert">{error}</p>}<button onClick={read} disabled={busy}>Read it as a contract</button></section> : null;
  }
  const save = (x: Licence) => run(() => {
    const { kind, licensor, starts, ends, perpetual, exclusive, credit, channels, territories, excluded, restrictions, updated_at } = x;
    const list = (names: string[]) => names.map((t) => t.trim()).filter(Boolean);
    return api(`/assets/${id}/licence`, { method: "PUT", json: { kind, licensor: licensor || null, starts: starts || null, ends: ends || null, perpetual, exclusive, credit: credit || null, channels, territories: list(territories), excluded: list(excluded), restrictions, updated_at, images: d.images.map((i) => i.id) } });
  });
  const x = edit ?? l;
  const set = (change: Partial<Licence>) => setEdit({ ...x, ...change });
  const ev = (k: string) => <Proof c={l.evidence[k] ?? null} doc={id} />;

  return (
    <section className="rights" aria-labelledby="rights-title">
      <h2 id="rights-title">Usage rights in this contract</h2>
      <p className="state">{l.confirmed ? <span className="markline"><Pencil state="yes" />Confirmed{l.confirmed_by && ` by ${l.confirmed_by}`}{l.confirmed_at && ` on ${day(l.confirmed_at)}`}</span>
        : <span className="markline"><Pencil state="ask" />Read automatically. {canEdit ? "Compare it with the contract and look at the images below, then confirm." : "Nobody has confirmed it yet."}</span>}</p>
      {error && <p className="error" role="alert">{error}</p>}
      {edit ? (
        <div className="record editing">
          <label>Type<select value={x.kind} onChange={(e) => set({ kind: e.target.value as Licence["kind"] })}><option value="licence">Licence from the photographer or library</option><option value="release">Release from an owner or a person shown</option></select></label>
          <label>From<input value={x.licensor ?? ""} maxLength={200} onChange={(e) => set({ licensor: e.target.value })} /></label>
          <div className="two">
            <label>First day<input type="date" value={x.starts ?? ""} onChange={(e) => set({ starts: e.target.value || null })} /></label>
            <label>Last day<input type="date" value={x.ends ?? ""} disabled={x.perpetual} onChange={(e) => set({ ends: e.target.value || null })} /></label>
          </div>
          <label className="tick"><input type="checkbox" checked={x.perpetual} onChange={(e) => set({ perpetual: e.target.checked, ...(e.target.checked && { ends: null }) })} /> No end date</label>
          {ev("term")}
          <label>Countries, separated by commas<input value={x.territories.join(",")} onChange={(e) => set({ territories: e.target.value.split(",") })} /></label>
          <label>Except in<input value={x.excluded.join(",")} onChange={(e) => set({ excluded: e.target.value.split(",") })} /></label>
          {ev("territories")}
          <fieldset><legend>Uses</legend>{Object.entries(CHANNELS).map(([k, v]) => (
            <label key={k}>{v}<select value={x.channels[k] ?? "ask"} onChange={(e) => set({ channels: { ...x.channels, [k]: e.target.value as Allow } })}><option value="yes">Allowed</option><option value="no">Not allowed</option><option value="ask">Ask first</option></select></label>
          ))}</fieldset>
          <label>Credit line<input value={x.credit ?? ""} maxLength={200} onChange={(e) => set({ credit: e.target.value })} /></label>
          <label>Exclusive<select value={x.exclusive === null ? "" : String(x.exclusive)} onChange={(e) => set({ exclusive: e.target.value === "" ? null : e.target.value === "true" })}><option value="">Not stated</option><option value="true">Yes</option><option value="false">No</option></select></label>
          <label>Conditions, one per line<textarea rows={5} value={x.restrictions} maxLength={4000} onChange={(e) => set({ restrictions: e.target.value })} /></label>
          <div className="row"><button className="primary" disabled={busy} onClick={() => save(x)}>Confirm these rights</button><button onClick={() => { setEdit(null); setError(""); }}>Cancel</button></div>
        </div>
      ) : (
        <>
          <dl className="record">
            <dt>Type</dt><dd>{l.kind === "release" ? "Release" : "Licence"}{l.licensor && ` from ${l.licensor}`}</dd>
            <dt>Term</dt><dd>{l.perpetual ? "No end date" : l.starts || l.ends ? `${l.starts ? day(l.starts) : "Start not stated"} to ${l.ends ? day(l.ends) : "an end date that isn't stated"}` : "Not found"}{ev("term")}</dd>
            <dt>Where</dt><dd>{l.territories.join(", ") || "Not found"}{l.excluded.length > 0 && `, except ${l.excluded.join(", ")}`}{ev(l.excluded.length ? "excluded" : "territories")}</dd>
            <dt>Uses</dt><dd><ul className="uses">{Object.entries(CHANNELS).map(([k, v]) => <li key={k} title={l.evidence[`channel:${k}`]?.quote}><Pencil state={l.channels[k] ?? "ask"} />{v}<span className="hidden">: {{ yes: "allowed", no: "not allowed", ask: "needs permission or unclear" }[l.channels[k] ?? "ask"]}</span></li>)}</ul>{ev("channels")}</dd>
            {l.credit && <><dt>Credit</dt><dd>{l.credit}</dd></>}
            {l.exclusive !== null && <><dt>Exclusive</dt><dd>{l.exclusive ? "Yes" : "No"}{ev("exclusive")}</dd></>}
            {l.restrictions && <><dt>Conditions</dt><dd><ul className="plain">{l.restrictions.split("\n").map((t, i) => <li key={i}>{t}</li>)}</ul></dd></>}
          </dl>
          {canEdit && <div className="row">
            {!l.confirmed && <button className="primary" disabled={busy} onClick={() => save(l)}>Confirm these rights</button>}
            <button onClick={() => setEdit({ ...l, territories: [l.territories.join(", ")], excluded: [l.excluded.join(", ")] })}>Correct them</button>
            <button disabled={busy} onClick={() => (!l.confirmed || confirm("Read the contract again? The confirmed record is replaced by a new draft.")) && read()}>Read the contract again</button>
            <button disabled={busy} onClick={() => (!l.confirmed || confirm("Mark this as not a contract? Its images lose this licence.")) && run(() => api(`/assets/${id}/licence`, { method: "DELETE" }))}>Not a contract</button>
          </div>}
        </>
      )}
      <h3>Images it covers</h3>
      {d.images.length === 0 && <p className="hint">None yet. Images are proposed when the contract names their file or title.</p>}
      <ul className="contracts">{d.images.map((i) => <li key={i.id}><Link href={`/files/${i.id}`}>{i.title}</Link>{!i.approved && l.confirmed && <small>Proposed, because the contract names it</small>}{!i.approved && l.confirmed && canEdit && <button className="quiet" disabled={busy} onClick={() => run(() => api(`/assets/${id}/licence/images`, { json: { asset_id: i.id, linked: true } }))}>Confirm</button>}{canEdit && <button className="quiet" disabled={busy} onClick={() => run(() => api(`/assets/${id}/licence/images`, { json: { asset_id: i.id, linked: false } }))}>Unlink</button>}</li>)}</ul>
      {canEdit && d.others.length > 0 && (
        <form className="line" onSubmit={(e) => { e.preventDefault(); const asset_id = new FormData(e.currentTarget).get("image"); if (asset_id) void run(() => api(`/assets/${id}/licence/images`, { json: { asset_id, linked: true } })); }}>
          <select name="image" aria-label="Another image of this client" defaultValue=""><option value="" disabled>Another image of this client</option>{d.others.map((i) => <option key={i.id} value={i.id}>{i.title}</option>)}</select><button disabled={busy}>Link image</button>
        </form>
      )}
    </section>
  );
}

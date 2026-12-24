"use client";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Fragment, useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { useDesk } from "@/app/(desk)/layout";
import { api, ask, clock, day, preview, type Message, type Source, type Trace } from "@/lib/api";
import { Markdown } from "@/lib/markdown";

/** What a new conversation can be about. A page offers its own subject first and wider ones after it. */
export type Subject = { key: string; name: string; files?: { id: string; kind: string }[]; client_id?: string; project_id?: string };
type Row = { id: string; title: string; updated_at: string; client: string | null; project: string | null; about_files: boolean; closed: boolean; files: { id: string; title: string; kind: string; changed: boolean }[] };

const EVERYTHING: Subject = { key: "all", name: "All files" };

function about(c: Row) {
  if (c.closed) return "Files you can no longer open";
  if (c.about_files) return c.files.length > 2 ? `${c.files[0].title} and ${c.files.length - 1} more` : c.files.map((f) => f.title).join(" and ");
  return c.project ? `${c.client}: ${c.project}` : c.client ?? "All files";
}

function ideas(s: Subject, general: string[]) {
  if (!s.files) return general;
  const many = s.files.length > 1;
  if (s.files.every((f) => f.kind === "image" || f.kind === "video")) return many ? ["Can we use these on social media?", "Until when are these licensed?"] : ["Can we use this on social media?", "Until when is this licensed?", "Who took this?"];
  return many ? ["What are the key points?", "Which dates matter here?"] : ["What are the key points?", "Which dates matter in this?"];
}

/**
 * The chat beside the files. A file shows its last conversation, others start empty, and `?chat=` keeps one open while
 * its sources are followed.
 */
export function Chat({ subjects, question, close }: { subjects: Subject[]; question?: { text: string; n: number }; close: () => void }) {
  const { me } = useDesk();
  const linked = useSearchParams().get("chat");
  const all = subjects.some((s) => s.key === "all") ? subjects : [...subjects, EVERYTHING];
  const [chosen, setChosen] = useState<string>(); // a subject picked by hand
  const subject = all.find((s) => s.key === chosen) ?? all[0];
  const [current, setCurrent] = useState<Row | null>(null);
  const [rows, setRows] = useState<Row[]>([]);
  const [listing, setListing] = useState(false);
  const [messages, setMessages] = useState<Message[]>([]);
  const [text, setText] = useState("");
  const [writing, setWriting] = useState(false);
  const [error, setError] = useState("");
  const [general, setGeneral] = useState<string[]>([]);
  const [lit, setLit] = useState<string | null>(null);
  const ticket = useRef(0); // the newest thing asked to be on screen
  const id = useRef<string | null>(null);
  const stop = useRef<AbortController | null>(null);
  const end = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLTextAreaElement>(null);

  const list = useCallback(() => api<Row[]>("/conversations").then(setRows).catch(() => {}), []);
  useEffect(() => { void list(); api<string[]>("/suggestions").then(setGeneral).catch(() => {}); return () => stop.current?.abort(); }, [list]);
  useEffect(() => { end.current?.scrollIntoView({ block: "nearest" }); }, [messages.length]);

  const fresh = useCallback(() => {
    stop.current?.abort();
    id.current = null;
    setCurrent(null);
    setMessages([]);
    setError("");
    setWriting(false);
    setListing(false);
    return ++ticket.current;
  }, []);
  const open = useCallback(async (cv: string) => {
    const t = fresh();
    try {
      const c = await api<Row & { messages: Message[] }>(`/conversations/${cv}`);
      if (t !== ticket.current) return;
      id.current = cv;
      setCurrent(c);
      setMessages(c.messages);
    } catch (e) {
      if (t === ticket.current) setError((e as Error).message);
    }
  }, [fresh]);

  // Another file, client or choice on the page: show what belongs to it.
  const only = subject.files?.length === 1 ? subject.files[0].id : null;
  const waiting = useRef<string | null>(null); // a question from the search box, sent once the panel is ready
  useEffect(() => {
    if (linked) { void open(linked); return; }
    const t = fresh();
    if (waiting.current || !only) return;
    api<Row[]>(`/conversations?asset_id=${only}`).then((r) => { if (t === ticket.current && r[0]) void open(r[0].id); }).catch(() => {});
  }, [linked, subject.key, only, open, fresh]);

  async function send(words: string) {
    words = words.trim();
    if (!words || writing) return;
    ticket.current++;
    const control = (stop.current = new AbortController());
    const update = (f: (m: Message) => Message) => !control.signal.aborted && setMessages((m) => [...m.slice(0, -1), f(m[m.length - 1])]);
    setText("");
    setError("");
    setWriting(true);
    setListing(false);
    setMessages((m) => {
      const last = m.at(-1);
      const kept = last?.role === "user" && last.content === words ? m.slice(0, -1) : last?.error && !last.content && m.at(-2)?.content === words ? m.slice(0, -2) : m;
      return [...kept, { role: "user", content: words, sources: [] }, { role: "assistant", content: "", sources: [] }];
    });
    const topic = id.current ? {} : { asset_ids: subject.files?.map((f) => f.id) ?? [], client_id: subject.client_id, project_id: subject.project_id };
    try {
      await ask({ question: words, conversation_id: id.current, ...topic }, (e) => {
        if (control.signal.aborted) return;
        if (e.type === "start") {
          if (!id.current) api<Row>(`/conversations/${e.conversation_id}`).then((c) => { if (id.current === c.id) setCurrent(c); }).catch(() => {});
          id.current = e.conversation_id;
        } else if (e.type === "sources") update((m) => ({ ...m, sources: e.sources, trace: e.trace }));
        else if (e.type === "text") update((m) => ({ ...m, content: m.content + e.text }));
        else if (e.type === "done") update((m) => ({ ...m, content: e.text, engine: e.engine, unsupported: e.unsupported, state: "done" }));
        else if (e.type === "error") update((m) => ({ ...m, error: e.message }));
      }, control.signal);
    } catch (e) {
      if ((e as Error).name !== "AbortError") update((m) => ({ ...m, error: (e as Error).message }));
    }
    if (stop.current === control) setWriting(false);
    void list();
  }

  // A question from the search box always starts its own conversation.
  const sender = useRef(send);
  useEffect(() => { sender.current = send; });
  useEffect(() => {
    if (!question) return;
    waiting.current = question.text;
    const t = setTimeout(() => { fresh(); waiting.current = null; void sender.current(question.text); }, 0);
    return () => clearTimeout(t);
  }, [question, fresh]);

  async function forget(c: Row) {
    if (!confirm(`Delete the conversation “${c.title}”?`)) return;
    await api(`/conversations/${c.id}`, { method: "DELETE" }).catch((e) => setError(e.message));
    void list();
    if (c.id === id.current) { fresh(); setListing(true); }
  }

  const began = messages.length > 0;
  const changed = current?.files.filter((f) => f.changed) ?? [];
  return (
    <aside className="chat" aria-label="Ask">
      <header>
        <h2>{listing ? "Conversations" : "Ask"}</h2>
        <button className="quiet" aria-expanded={listing} onClick={() => setListing(!listing)}>{listing ? "Back" : `Conversations${rows.length ? ` (${rows.length})` : ""}`}</button>
        {!listing && began && <button className="quiet" onClick={() => { fresh(); box.current?.focus(); }}>New conversation</button>}
        <button className="shut" onClick={close} aria-label="Close the chat">×</button>
      </header>
      {listing ? (
        <ul className="talks">
          {rows.length === 0 && <li>No conversations yet.</li>}
          {rows.map((c) => <li key={c.id}><button onClick={() => open(c.id)} aria-current={c.id === current?.id}><b>{c.title}</b><small>{about(c)}, {day(c.updated_at)}</small></button><button className="shut" onClick={() => forget(c)} aria-label={`Delete ${c.title}`}>×</button></li>)}
        </ul>
      ) : (
        <>
          <p className="about">Asking about{" "}
            {began ? <b>{current ? about(current) : subject.name}</b>
              : all.length === 1 ? <b>{subject.name}</b>
              : <select aria-label="What to ask about" value={subject.key} onChange={(e) => setChosen(e.target.value)}>{all.map((s) => <option key={s.key} value={s.key}>{s.name}</option>)}</select>}
          </p>
          <div className="talk" aria-live="polite" aria-busy={writing}>
            {!began && !error && <div className="opening"><p>Answers come only from {subject.files ? "these files and their contracts" : "files you can open"}, and each point links to its source.</p>
              <ul>{ideas(subject, general).map((s) => <li key={s}><button onClick={() => send(s)}>{s}</button></li>)}</ul></div>}
            {messages.map((m, i) => m.role === "user" ? <Fragment key={i}><h3>{m.content}</h3>{!writing && i === messages.length - 1 && <p className="warn">This question has no answer yet. <button className="quiet" onClick={() => send(m.content)}>Ask again</button></p>}</Fragment>
              : <Answer key={i} id={id.current} m={m} writing={writing && i === messages.length - 1} lit={lit} at={i} setLit={setLit} retry={() => send(messages[i - 1].content)} />)}
            {changed.length > 0 && !writing && <p className="warn">{changed.map((f) => f.title).join(", ")} changed after this conversation. Ask again to use the new version.</p>}
            {error && <p className="error" role="alert">{error}</p>}
            <div ref={end} />
          </div>
          {current?.closed ? <p className="warn">The files of this conversation were deleted, or you can no longer open them.</p> : (
            <form className="question" onSubmit={(e: FormEvent) => { e.preventDefault(); void send(text); }}>
              <textarea ref={box} value={text} onChange={(e) => setText(e.target.value)} rows={2} maxLength={2000} aria-label="Your question" placeholder={began ? "Ask more about this" : "Type a question"}
                onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void send(text); } }} />
              <div className="row">
                {me.engine === "offline" ? <span className="hint">No language model is connected, so answers are quotes from the files.</span> : <span />}
                {writing ? <button type="button" onClick={() => { stop.current?.abort(); setWriting(false); setMessages((m) => [...m.slice(0, -1), { ...m[m.length - 1], state: "stopped" }]); }}>Stop</button> : <button className="primary" disabled={!text.trim()}>Ask</button>}
              </div>
            </form>
          )}
        </>
      )}
    </aside>
  );
}

const KEEP = "rightshelf.chat";

/** Whether the panel is open. It stays that way from page to page in this tab, and a linked conversation opens it. */
export function useChat() {
  const linked = useSearchParams().get("chat");
  const [shown, setShown] = useState(false);
  useEffect(() => { try { setShown(!!linked || sessionStorage.getItem(KEEP) === "1"); } catch { setShown(!!linked); } }, [linked]);
  const show = useCallback((on: boolean) => { setShown(on); try { sessionStorage.setItem(KEEP, on ? "1" : ""); } catch { /* it just isn't remembered */ } }, []);
  return [shown, show] as const;
}

/** Reads like a question rather than a search: "can we use the teapot on tv", "Who took the bay photo?" */
export const isQuestion = (t: string) => /\?\s*$/.test(t) || (/^(?:can|could|may|who|what|when|where|which|why|how|is|are|do|does|did|should|until when)\b/i.test(t.trim()) && t.trim().split(/\s+/).length > 2);

function Answer({ id, m, writing, lit, at, setLit, retry }: { id: string | null; m: Message; writing: boolean; lit: string | null; at: number; setLit: (s: string | null) => void; retry: () => void }) {
  const [inspect, setInspect] = useState(false);
  const used = new Set([...m.content.matchAll(/(?<!\\)\[(\d{1,2})\]/g)].map((x) => Number(x[1])));
  const cited = m.sources.filter((s) => used.has(s.n));
  const others = m.sources.length - cited.length;
  // The conversation goes along to the file it points to.
  const href = (s: Source) => `/files/${s.asset_id}?${s.page ? `page=${s.page}&` : s.at != null ? `t=${Math.floor(s.at)}&` : ""}chat=${id}`;
  return (
    <article className="answer">
      <div className="prose">
        <Markdown text={m.content} cite={(n, key) => {
          const s = m.sources.find((x) => x.n === n);
          return s ? <Link key={key} href={href(s)} className="cite" aria-label={`Source ${n}: ${s.title}`} onMouseEnter={() => setLit(`${at}-${n}`)} onMouseLeave={() => setLit(null)} onFocus={() => setLit(`${at}-${n}`)} onBlur={() => setLit(null)}>{n}</Link> : null;
        }} />
        {writing && !m.content && <p className="wait">{m.sources.length ? "Writing the answer…" : "Looking through your files…"}</p>}
        {m.error && <p className="error" role="alert">{m.error} {!writing && <button onClick={retry}>Ask again</button>}</p>}
        {!writing && !m.error && m.state === "stopped" && <p className="warn">Stopped before the end. <button className="quiet" onClick={retry}>Ask again</button></p>}
        {!writing && !m.error && m.state === "failed" && <p className="warn">The answer engine failed part-way, so this is incomplete. <button className="quiet" onClick={retry}>Ask again</button></p>}
        {m.unsupported && <p className="warn">This answer doesn&apos;t point to a source. Check it before you use it.</p>}
        {!writing && m.trace && <button className="quiet" aria-expanded={inspect} onClick={() => setInspect(!inspect)}>{inspect ? "Hide the search" : "How this was found"}</button>}
      </div>
      {cited.length > 0 && (
        <ol className="sources" aria-label="Sources">
          {cited.map((s) => (
            <li key={s.n} className={lit === `${at}-${s.n}` ? "lit" : ""}>
              <Link href={href(s)}>
                <Thumb s={s} />
                <span><b><i>{s.n}</i> {s.title}</b><small>{s.client}{s.page && `, page ${s.page}`}{s.at != null && `, at ${clock(s.at)}`}</small>
                  {s.source === "document" && s.body && <q>{s.heading && <b>{s.heading} </b>}{s.body.replace(/\s+/g, " ").slice(0, 180)}{s.body.length > 180 && "…"}</q>}</span>
              </Link>
            </li>
          ))}
        </ol>
      )}
      {inspect && m.trace && <Inspect t={m.trace} others={others} />}
    </article>
  );
}

function Thumb({ s }: { s: Source }) {
  const [gone, setGone] = useState(false);
  if (s.kind === "audio") return <span className="paper sound">Audio</span>;
  return gone ? <span className="paper" /> : <img src={preview(s.asset_id, s.page && s.page > 1 ? `?page=${s.page}` : "")} alt="" onError={() => setGone(true)} />;
}

function Inspect({ t, others }: { t: Trace; others: number }) {
  return (
    <div className="inspect">
      <p>Searched for “{t.query}”, by meaning and by keyword. A re-ranker then read the best passages and scored how well each one answers the question. Passages in grey were not relevant enough to answer from.{others > 0 && ` ${others} more ${others === 1 ? "source was" : "sources were"} read but not cited.`}</p>
      {t.passages.length > 0 && (
        <div className="scroll"><table>
          <thead><tr><th>Passage</th><th>By meaning</th><th>By keyword</th><th>Score</th></tr></thead>
          <tbody>{t.passages.map((p, i) => (
            <tr key={i} className={p.relevant ? "" : "weak"}>
              <td><Link href={`/files/${p.asset_id}`}>{p.title}</Link> {p.heading}<small>{p.text.replace(/\s+/g, " ").slice(0, 120)}</small></td>
              <td>{p.meaning ? `#${p.meaning}` : "no"}</td><td>{p.keyword ? `#${p.keyword}` : "no"}</td><td>{(p.score * 100).toFixed(p.score < 0.01 ? 2 : 0)}%</td>
            </tr>
          ))}</tbody>
        </table></div>
      )}
    </div>
  );
}

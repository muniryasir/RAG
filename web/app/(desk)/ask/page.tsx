"use client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Fragment, Suspense, useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { useDesk } from "../layout";
import { api, ask, clock, preview, type Message, type Source, type Trace } from "@/lib/api";
import { Markdown } from "@/lib/markdown";

export default function Page() {
  return <Suspense><Ask /></Suspense>;
}

type Row = { id: string; title: string };

function Ask() {
  const { me, places } = useDesk();
  const router = useRouter();
  const id = useSearchParams().get("c");
  const [rows, setRows] = useState<Row[]>([]);
  const [messages, setMessages] = useState<Message[]>([]);
  const [scope, setScope] = useState<string | null>(null);
  const [client, setClient] = useState("");
  const [text, setText] = useState("");
  const [writing, setWriting] = useState(false);
  const [error, setError] = useState("");
  const [ideas, setIdeas] = useState<string[]>([]);
  const [lit, setLit] = useState<string | null>(null);
  const shown = useRef<string | null>(null); // the conversation whose messages are on screen
  const stop = useRef<AbortController | null>(null);
  const end = useRef<HTMLDivElement>(null);

  const list = useCallback(() => api<Row[]>("/conversations").then(setRows).catch(() => {}), []);
  useEffect(() => { void list(); api<string[]>("/suggestions").then(setIdeas).catch(() => {}); return () => stop.current?.abort(); }, [list]);
  useEffect(() => {
    if (id === shown.current) return;
    stop.current?.abort();
    shown.current = id;
    setMessages([]);
    setScope(null);
    setError("");
    if (id) api<{ client: string | null; messages: Message[] }>(`/conversations/${id}`)
      .then((c) => { if (shown.current === id) { setMessages(c.messages); setScope(c.client ?? "All clients"); } })
      .catch((e) => setError(e.message));
  }, [id]);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [messages.length]);

  async function send(question: string) {
    question = question.trim();
    if (!question || writing) return;
    const control = (stop.current = new AbortController());
    const update = (f: (m: Message) => Message) => !control.signal.aborted && setMessages((all) => [...all.slice(0, -1), f(all[all.length - 1])]);
    setText("");
    setError("");
    setWriting(true);
    setMessages((m) => {
      const last = m.at(-1);
      const kept = last?.role === "user" && last.content === question ? m.slice(0, -1) : last?.error && !last.content && m.at(-2)?.content === question ? m.slice(0, -2) : m;
      return [...kept, { role: "user", content: question, sources: [] }, { role: "assistant", content: "", sources: [] }];
    });
    try {
      await ask({ question, conversation_id: shown.current, client_id: shown.current ? null : client || null }, (e) => {
        if (e.type === "start" && !shown.current) {
          shown.current = e.conversation_id;
          setScope(places.find((p) => p.id === client)?.name ?? "All clients");
          router.replace(`/ask?c=${e.conversation_id}`, { scroll: false });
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

  async function forget(c: Row) {
    if (!confirm(`Delete the conversation “${c.title}”?`)) return;
    await api(`/conversations/${c.id}`, { method: "DELETE" }).catch((e) => setError(e.message));
    void list();
    if (c.id === id) router.push("/ask");
  }

  return (
    <div className="ask">
      <title>Ask | Rightshelf</title>
      <aside aria-label="Conversations">
        <Link href="/ask" className="new">New question</Link>
        <ul>{rows.map((c) => <li key={c.id}><Link href={`/ask?c=${c.id}`} aria-current={c.id === id ? "page" : undefined}>{c.title}</Link><button onClick={() => forget(c)} aria-label={`Delete ${c.title}`}>×</button></li>)}</ul>
      </aside>
      <section>
        {messages.length === 0 && !id && (
          <div className="opening">
            <h1>Ask your files</h1>
            <p>Answers come only from files you can open. Every point links to the page it came from.</p>
            {ideas.length > 0 && <ul>{ideas.map((s) => <li key={s}><button onClick={() => send(s)}>{s}</button></li>)}</ul>}
          </div>
        )}
        <div className="talk" aria-live="polite" aria-busy={writing}>
          {messages.map((m, i) => m.role === "user" ? <Fragment key={i}><h2>{m.content}</h2>{!writing && i === messages.length - 1 && <p className="warn">This question has no answer yet. <button className="quiet" onClick={() => send(m.content)}>Ask again</button></p>}</Fragment>
            : <Answer key={i} m={m} writing={writing && i === messages.length - 1} lit={lit} at={i} setLit={setLit} retry={() => send(messages[i - 1].content)} />)}
          {error && <p className="error" role="alert">{error}</p>}
          <div ref={end} />
        </div>
        <form className="question" onSubmit={(e: FormEvent) => { e.preventDefault(); void send(text); }}>
          <textarea value={text} onChange={(e) => setText(e.target.value)} rows={2} maxLength={2000} aria-label="Your question" placeholder="Which colour do we use for buttons?"
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void send(text); } }} />
          <div className="row">
            {scope ? <span className="scope">Searching {scope}</span> : (
              <label>Search in <select value={client} onChange={(e) => setClient(e.target.value)}><option value="">All clients</option>{places.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
            )}
            {writing ? <button type="button" onClick={() => { stop.current?.abort(); setWriting(false); setMessages((all) => [...all.slice(0, -1), { ...all[all.length - 1], state: "stopped" }]); }}>Stop</button> : <button className="primary" disabled={!text.trim()}>Ask</button>}
          </div>
          {me.engine === "offline" && <p className="hint">No language model is connected, so answers are direct quotes from the files.</p>}
        </form>
      </section>
    </div>
  );
}

function Answer({ m, writing, lit, at, setLit, retry }: { m: Message; writing: boolean; lit: string | null; at: number; setLit: (s: string | null) => void; retry: () => void }) {
  const [inspect, setInspect] = useState(false);
  const used = new Set([...m.content.matchAll(/(?<!\\)\[(\d{1,2})\]/g)].map((x) => Number(x[1])));
  const cited = m.sources.filter((s) => used.has(s.n));
  const others = m.sources.length - cited.length;
  const href = (s: Source) => `/files/${s.asset_id}${s.page ? `?page=${s.page}` : s.at != null ? `?t=${Math.floor(s.at)}` : ""}`;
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

"use client";
import { useEffect, useRef, useState } from "react";
import { useDesk } from "@/app/(desk)/layout";
import { api } from "@/lib/api";

type Row = { name: string; state: "waiting" | "sending" | "added" | "failed"; error?: string };

export function Upload({ client, project, onAdded }: { client?: string; project?: string; onAdded: () => void }) {
  const { me, places } = useDesk();
  const dialog = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [where, setWhere] = useState("");
  const [rows, setRows] = useState<Row[]>([]);
  const [over, setOver] = useState(false);
  const busy = rows.some((r) => r.state === "waiting" || r.state === "sending");

  const spots = places.flatMap((p) => [
    ...(p.role === "editor" ? [{ value: p.id, name: p.name }] : []),
    ...p.projects.filter((x) => x.role === "editor").map((x) => ({ value: `${p.id}/${x.id}`, name: `${p.name}: ${x.name}` })),
  ]);
  const here = project ? `${client}/${project}` : client;

  function open() {
    setRows([]);
    setWhere(spots.find((s) => s.value === here)?.value ?? spots[0]?.value ?? "");
    dialog.current?.showModal();
  }

  // Without this, a file dropped just outside the box would replace the page.
  useEffect(() => {
    const stop = (e: DragEvent) => e.preventDefault();
    addEventListener("dragover", stop);
    addEventListener("drop", stop);
    return () => { removeEventListener("dragover", stop); removeEventListener("drop", stop); };
  }, []);

  async function send(files: FileList | null) {
    if (!files?.length || busy) return;
    const list = [...files];
    const [c, p] = where.split("/");
    setRows(list.map((f) => ({ name: f.name, state: "waiting" })));
    const set = (i: number, r: Partial<Row>) => setRows((old) => old.map((x, j) => (j === i ? { ...x, ...r } : x)));
    for (const [i, f] of list.entries()) {
      if (f.size > me.max_upload_mb * 1024 * 1024) {
        set(i, { state: "failed", error: `Larger than ${me.max_upload_mb} MB` });
        continue;
      }
      set(i, { state: "sending" });
      const body = new FormData();
      body.set("file", f);
      body.set("client_id", c);
      if (p) body.set("project_id", p);
      try {
        const r = await api<{ same_as: { title: string }[] }>("/assets", { body });
        set(i, { state: "added", error: r.same_as.length ? `Added. The same file is already here as “${r.same_as[0].title}”` : undefined });
      } catch (e) {
        set(i, { state: "failed", error: (e as Error).message });
      }
    }
    onAdded();
    if (input.current) input.current.value = "";
  }

  return (
    <>
      <button onClick={open} className="add">Add files</button>
      <dialog ref={dialog} aria-labelledby="add-title" onClick={(e) => e.target === dialog.current && !busy && dialog.current?.close()}>
        <div className="inside">
          <h2 id="add-title">Add files</h2>
          <label>Where they belong
            <select value={where} onChange={(e) => setWhere(e.target.value)} disabled={busy}>
              {spots.map((s) => <option key={s.value} value={s.value}>{s.name}</option>)}
            </select>
          </label>
          <label className={`drop ${over ? "over" : ""}`} onDragOver={() => setOver(true)} onDragLeave={() => setOver(false)}
            onDrop={(e) => { e.preventDefault(); setOver(false); void send(e.dataTransfer.files); }}>
            <input ref={input} type="file" multiple disabled={busy} accept="image/jpeg,image/png,image/webp,image/gif,image/tiff,video/*,audio/*,.mkv,.pdf,.docx,.md,.txt,.csv" onChange={(e) => send(e.target.files)} />
            <b>Drop files here, or choose them</b>
            Images, video, audio, PDF (scans too), Word, Markdown and text
          </label>
          {rows.length > 0 && (
            <ul className="sending" aria-live="polite">
              {rows.map((r, i) => <li key={i} data-state={r.state}><span>{r.name}</span><span>{{ waiting: "Waiting", sending: "Sending…", added: r.error ?? "Added", failed: r.error }[r.state]}</span></li>)}
            </ul>
          )}
          <button onClick={() => dialog.current?.close()} disabled={busy}>Done</button>
        </div>
      </dialog>
    </>
  );
}

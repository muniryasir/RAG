"use client";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useDesk } from "../layout";
import { api, day } from "@/lib/api";

type Share = { id: string; title: string; download: boolean; created_at: string; expires_at: string; ended: boolean; views: number; viewed_at: string | null; by: string; files: number };

export default function Shares() {
  const { me } = useDesk();
  const [list, setList] = useState<Share[]>();
  const [error, setError] = useState("");
  const load = useCallback(() => api<Share[]>("/shares").then(setList, (e) => setError(e.message)), []);
  useEffect(() => { void load(); }, [load]);
  const end = async (s: Share) => {
    if (!s.ended && !confirm(`End the link “${s.title}”? It stops working at once.`)) return;
    await api(`/shares/${s.id}`, { method: "DELETE" }).catch((e) => setError(e.message));
    void load();
  };
  return (
    <div className="people shares">
      <title>Shared links | Rightshelf</title>
      <section>
        <h1>Shared links</h1>
        <p className="lead">{me.is_admin ? "Every link that shows files to people without an account." : "Your links that show files to people without an account."} A link also ends when its maker can no longer edit a file.</p>
        {error && <p className="error" role="alert">{error}</p>}
        {list?.length === 0 && <p>No links yet. Choose “Share files” on the <Link href="/">Files</Link> page to make one.</p>}
        {!!list?.length && (
          <div className="scroll"><table>
            <thead><tr><th>Title</th><th>Files</th>{me.is_admin && <th>Made by</th>}<th>Works until</th><th>Opened</th><th>Downloads</th><th><span className="hidden">Actions</span></th></tr></thead>
            <tbody>{list.map((s) => (
              <tr key={s.id} className={s.ended ? "weak" : ""}><th scope="row">{s.title}</th><td>{s.files}</td>{me.is_admin && <td>{s.by}</td>}<td>{s.ended ? "Ended" : day(s.expires_at)}</td>
                <td>{s.views === 0 ? "Not yet" : `${s.views} ${s.views === 1 ? "time" : "times"}, last on ${day(s.viewed_at!)}`}</td><td>{s.download ? "Allowed" : "Off"}</td>
                <td><button onClick={() => end(s)}>{s.ended ? "Remove" : "End link"}</button></td></tr>
            ))}</tbody>
          </table></div>
        )}
      </section>
    </div>
  );
}

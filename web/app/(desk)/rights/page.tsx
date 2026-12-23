"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { useDesk } from "../layout";
import { MarkLine } from "@/components/rights";
import { api, day, preview, type Mark } from "@/lib/api";

type Img = { id: string; title: string; client: string; rights: Mark; contracts: { id: string; title: string }[] };
type Draft = { id: string; title: string; client: string; kind: string; licensor: string | null; ends: string | null; perpetual: boolean };

const GROUPS: [string, string, Mark["state"][]][] = [
  ["Ended", "Take these down, or renew the licence.", ["expired"]],
  ["Ending in the next 60 days", "Renew now, or plan a replacement.", ["soon"]],
  ["No licence on file", "Don't use these until you have one.", ["none"]],
  ["Waiting for someone", "The contract or its link isn't confirmed, is unclear, hasn't started, or is in a place you can't open.", ["draft", "unclear", "upcoming", "hidden"]],
  ["Licensed", "Each contract still limits where and how. Open the image to check a use.", ["active"]],
];

export default function Rights() {
  const { places } = useDesk();
  const [client, setClient] = useState("");
  const [d, setD] = useState<{ images: Img[]; drafts: Draft[] }>();
  const [error, setError] = useState("");
  useEffect(() => {
    let current = true;
    api<typeof d>(`/rights${client ? `?client_id=${client}` : ""}`).then((r) => current && setD(r), (e) => current && setError(e.message));
    return () => { current = false; };
  }, [client]);

  return (
    <div className="rightspage">
      <title>Rights | Rightshelf</title>
      <div className="row between"><h1>What may be used</h1>
        <select aria-label="Client" value={client} onChange={(e) => setClient(e.target.value)}><option value="">All clients</option>{places.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></div>
      {error && <p className="error" role="alert">{error}</p>}
      {d && d.drafts.length > 0 && (
        <section><h2>Contracts to confirm</h2><p className="lead">These were read automatically. Nothing counts as licensed until someone compares the reading with the contract.</p>
          <ul className="contracts">{d.drafts.map((x) => <li key={x.id}><Link href={`/files/${x.id}`}>{x.title}</Link><small>{x.client}{x.licensor && `, from ${x.licensor}`}{x.ends && `, ends ${day(x.ends)}`}</small></li>)}</ul></section>
      )}
      {d && GROUPS.map(([name, what, states]) => {
        const list = d.images.filter((i) => states.includes(i.rights.state));
        return list.length > 0 && (
          <section key={name}><h2>{name} <small>{list.length}</small></h2><p className="lead">{what}</p>
            <ul className="strip-list">{list.map((i) => (
              <li key={i.id}><Link href={`/files/${i.id}`}><img src={preview(i.id)} alt="" loading="lazy" /><span className="edge"><b>{i.title}</b><small>{i.client}</small><MarkLine mark={i.rights} /></span></Link></li>
            ))}</ul></section>
        );
      })}
      {d && d.images.length === 0 && <div className="empty"><h2>No images yet</h2><p>Images and their contracts show up here once they are added.</p></div>}
    </div>
  );
}

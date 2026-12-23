"use client";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useDesk } from "../layout";
import { api, type Place } from "@/lib/api";

type Grant = { client_id: string; project_id: string | null; role: "viewer" | "editor" };
type Person = { id: string; name: string; email: string; is_admin: boolean; disabled: boolean; grants: Grant[] };

export default function People() {
  const { me, places, reload } = useDesk();
  const [people, setPeople] = useState<Person[]>();
  const [error, setError] = useState("");
  const [adding, setAdding] = useState(false);
  const load = useCallback(() => api<Person[]>("/admin/users").then(setPeople).catch((e) => setError(e.message)), []);
  useEffect(() => { void load(); }, [load]);

  async function run(what: () => Promise<unknown>) {
    setError("");
    try {
      await what();
      await Promise.all([load(), reload()]);
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    }
  }
  const patch = (p: Person, json: object) => run(() => api(`/admin/users/${p.id}`, { method: "PATCH", json }));

  // Choices wait here until they are saved, so a stray key press never changes who can open what.
  const [drafts, setDrafts] = useState<Record<string, Grant[]>>({});
  const drop = (id: string) => setDrafts(({ [id]: _, ...rest }) => rest);
  function setAccess(p: Person, client_id: string, project_id: string | null, role: string) {
    const rest = p.grants.filter((g) => !(g.client_id === client_id && g.project_id === project_id)).map(({ client_id, project_id, role }) => ({ client_id, project_id, role }));
    setDrafts((d) => ({ ...d, [p.id]: role ? [...rest, { client_id, project_id, role: role as "viewer" | "editor" }] : rest }));
  }

  async function add(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    if (await run(() => api("/admin/users", { json: { name: f.get("name"), email: f.get("email"), password: f.get("password"), is_admin: f.get("admin") === "on" } }))) setAdding(false);
  }

  return (
    <div className="people">
      <title>Clients and people | Rightshelf</title>
      {error && <p className="error" role="alert">{error}</p>}
      <section>
        <h1>Who can open what</h1>
        <p className="lead">Access to a client covers all its projects. Access to one project covers only that project&apos;s files.</p>
        <div className="scroll">
          <table className="access">
            <thead><tr><th>Person</th>{places.map((c) => <th key={c.id}>{c.name}</th>)}<th><span className="hidden">Actions</span></th></tr></thead>
            <tbody>
              {people?.map((saved) => ({ ...saved, grants: drafts[saved.id] ?? saved.grants })).map((p) => (
                <tr key={p.id} className={p.disabled ? "off" : ""}>
                  <th scope="row">{p.name}<small>{p.email}</small></th>
                  {p.is_admin ? <td colSpan={places.length || 1}>Admin: opens and changes everything</td> : places.map((c) => <td key={c.id}><Access p={p} c={c} set={setAccess} /></td>)}
                  <td className="acts">
                    {drafts[p.id] ? <>
                      <button className="primary" onClick={async () => { if (await patch(p, { grants: drafts[p.id] })) drop(p.id); }}>Save access</button>
                      <button onClick={() => drop(p.id)}>Cancel</button>
                    </> :                     p.id !== me.id && <>
                      <button onClick={() => (p.is_admin || confirm(`Make ${p.name} an admin? Admins can open, change and delete everything.`)) && patch(p, { is_admin: !p.is_admin })}>{p.is_admin ? "Remove admin" : "Make admin"}</button>
                      <button onClick={() => { const password = prompt(`New password for ${p.name} (at least 10 characters). They will be signed out.`); if (password) void patch(p, { password }); }}>Reset password</button>
                      <button onClick={() => patch(p, { disabled: !p.disabled })}>{p.disabled ? "Let back in" : "Block"}</button>
                    </>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {adding ? (
          <form className="line" onSubmit={add}>
            <label>Name<input name="name" required maxLength={120} autoFocus /></label>
            <label>Email<input name="email" type="email" required /></label>
            <label>First password<input name="password" type="text" minLength={10} required autoComplete="off" /></label>
            <label className="tick"><input name="admin" type="checkbox" /> Admin</label>
            <button className="primary">Add person</button><button type="button" onClick={() => setAdding(false)}>Cancel</button>
          </form>
        ) : <button onClick={() => setAdding(true)}>Add a person</button>}
      </section>
      <section>
        <h2>Clients and projects</h2>
        <ul className="clients">
          {places.map((c) => (
            <li key={c.id}>
              <h3>{c.name} <small>{c.files} {c.files === 1 ? "file" : "files"}</small>{c.files === 0 && <button className="quiet" onClick={() => confirm(`Remove ${c.name} and its projects?`) && run(() => api(`/admin/clients/${c.id}`, { method: "DELETE" }))}>Remove</button>}</h3>
              <ul>{c.projects.map((x) => <li key={x.id}>{x.name} <small>{x.files}</small>{x.files === 0 && <button className="quiet" onClick={() => run(() => api(`/admin/projects/${x.id}`, { method: "DELETE" }))}>Remove</button>}</li>)}</ul>
              <NewName label={`New project for ${c.name}`} button="Add project" add={(name) => run(() => api(`/admin/clients/${c.id}/projects`, { json: { name } }))} />
            </li>
          ))}
        </ul>
        <NewName label="New client" button="Add client" add={(name) => run(() => api("/admin/clients", { json: { name } }))} />
      </section>
    </div>
  );
}

function Access({ p, c, set }: { p: Person; c: Place; set: (p: Person, client: string, project: string | null, role: string) => void }) {
  const whole = p.grants.find((g) => g.client_id === c.id && !g.project_id)?.role ?? "";
  const pick = (label: string, value: string, project: string | null, none: string) => (
    <select key={project ?? "all"} aria-label={`${p.name}: ${label}`} value={value} onChange={(e) => set(p, c.id, project, e.target.value)} data-on={!!value}>
      <option value="">{none}</option><option value="viewer">Can view</option><option value="editor">Can edit</option>
    </select>
  );
  return (
    <>
      {pick(c.name, whole, null, "No access")}
      {whole !== "editor" && c.projects.map((x) => {
        const role = p.grants.find((g) => g.project_id === x.id)?.role ?? "";
        return <label key={x.id} className="sub">{x.name}{pick(x.name, role, x.id, whole ? "Same" : "No access")}</label>;
      })}
    </>
  );
}

function NewName({ label, button, add }: { label: string; button: string; add: (name: string) => Promise<boolean> }) {
  const [name, setName] = useState("");
  return (
    <form className="line" onSubmit={async (e) => { e.preventDefault(); if (name.trim() && (await add(name))) setName(""); }}>
      <input aria-label={label} placeholder={label} value={name} onChange={(e) => setName(e.target.value)} maxLength={120} /><button disabled={!name.trim()}>{button}</button>
    </form>
  );
}

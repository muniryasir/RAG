export type Me = { id: string; email: string; name: string; is_admin: boolean; engine: string; max_upload_mb: number };
export type Role = "viewer" | "editor" | null;
export type Project = { id: string; name: string; role: Role; files: number };
export type Place = { id: string; name: string; role: Role; files: number; projects: Project[] };
export type Mark = { state: "none" | "hidden" | "draft" | "upcoming" | "expired" | "soon" | "active" | "unclear"; until: string | null };
export type Clause = { page: number | null; heading: string | null; quote: string };
export type Allow = "yes" | "no" | "ask";
export type Licence = {
  document_id: string; title?: string; kind: "licence" | "release"; licensor: string | null; starts: string | null; ends: string | null;
  perpetual: boolean; exclusive: boolean | null; credit: string | null; channels: Record<string, Allow>; territories: string[]; excluded: string[]; updated_at: string; approved?: boolean;
  restrictions: string; evidence: Record<string, Clause>; engine: string; dismissed: boolean; confirmed: boolean; confirmed_at: string | null; confirmed_by?: string | null;
};
export type Reason = { verdict: Allow; text: string; document_id: string | null; title: string | null; clause: Clause | null };
export type Verdict = { verdict: Allow | "none"; reasons: Reason[]; notes: Reason[] };
export const CHANNELS: Record<string, string> = {
  website: "Website", social: "Social media", email: "Email", online_ads: "Online ads and video", print: "Print", packaging: "Packaging",
  outdoor: "Billboards and posters", tv: "Television", cinema: "Cinema", radio: "Radio", editorial: "Editorial",
};
export type Asset = {
  id: string; title: string; filename: string; kind: "image" | "document" | "video" | "audio"; mime: string; size: number;
  width: number | null; height: number | null; pages: number | null; duration: number | null; version: number; ocr_pages: number; tags: string[];
  card_version: number; status: "queued" | "processing" | "ready" | "failed"; error: string | null;
  client_id: string; project_id: string | null; client: string; project: string | null; created_at: string; updated_at: string;
  rights?: Mark | null;
  match?: { page: number | null; heading: string | null; body: string; source: string; at?: number | null } | null; looks_like?: boolean;
};
export type Passage = { id: number; page: number | null; heading: string | null; body: string; at_seconds: number | null };
export type Version = { version: number; filename: string; size: number; replaced_at: string; uploaded_by: string | null; links: number };
export type AssetDetail = Asset & {
  versions: Version[]; alike: { id: string; title: string; client: string; same: boolean }[]; card_md: string; card_edited: boolean; can_edit: boolean; passages: Passage[]; uploaded_by: string | null };
export type Source = { n: number; asset_id: string; title: string; kind: string; client: string; page: number | null; heading: string | null; body: string; why: string; source?: string; at?: number | null };
export type Trace = {
  query: string; cutoff: number;
  passages: { asset_id: string; title: string; heading: string | null; page: number | null; source: string; meaning: number | null; keyword: number | null; score: number; relevant: boolean; text: string }[];
  images: { asset_id: string; score: number }[];
};
export type Message = { id?: number; role: "user" | "assistant"; content: string; sources: Source[]; trace?: Trace | null; engine?: string | null; hidden?: boolean; unsupported?: boolean; state?: "done" | "stopped" | "failed"; error?: string };

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

const HEAD = { "X-Requested-With": "rightshelf" };

async function fail(r: Response): Promise<never> {
  let text = r.status >= 500 ? "The server had a problem. Try again in a moment." : "That didn't work.";
  try {
    const d = (await r.json()).detail;
    if (typeof d === "string") text = d;
    else if (Array.isArray(d) && d[0]) text = `Check the ${d[0].loc?.at(-1) ?? "form"}: ${String(d[0].msg).toLowerCase()}.`;
  } catch {}
  if (r.status === 401 && location.pathname !== "/login") {
    location.href = `/login?next=${encodeURIComponent(location.pathname + location.search)}`;
  }
  throw new ApiError(r.status, text);
}

export async function api<T = unknown>(path: string, options: { method?: string; json?: unknown; body?: FormData; signal?: AbortSignal } = {}): Promise<T> {
  let r: Response;
  try {
    r = await fetch(`/api${path}`, {
      method: options.method ?? (options.json || options.body ? "POST" : "GET"),
      headers: options.json ? { ...HEAD, "Content-Type": "application/json" } : HEAD,
      body: options.json ? JSON.stringify(options.json) : options.body,
      signal: options.signal,
    });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new ApiError(0, "The server can't be reached. Check your connection.");
  }
  return r.ok ? r.json() : fail(r);
}

/** Sends a question and calls `on` for each event while the answer is written. */
export async function ask(json: object, on: (e: any) => void, signal: AbortSignal) {
  const r = await fetch("/api/ask", { method: "POST", headers: { ...HEAD, "Content-Type": "application/json" }, body: JSON.stringify(json), signal });
  if (!r.ok || !r.body) return fail(r);
  const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    buffer += value;
    const parts = buffer.split("\n\n");
    buffer = parts.pop()!;
    for (const p of parts) if (p.startsWith("data: ")) on(JSON.parse(p.slice(6)));
  }
}

export const preview = (id: string, options = "") => `/api/assets/${id}/preview${options}`;

export function fileSize(n: number) {
  return n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`;
}
export function clock(seconds: number) {
  const s = Math.floor(seconds);
  const mm = String(Math.floor((s % 3600) / 60)).padStart(s >= 3600 ? 2 : 1, "0");
  return `${s >= 3600 ? `${Math.floor(s / 3600)}:` : ""}${mm}:${String(s % 60).padStart(2, "0")}`;
}
export function day(iso: string) {
  return new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

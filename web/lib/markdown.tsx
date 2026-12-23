import { Fragment, type ReactNode } from "react";

/** The little Markdown that cards and answers use. Builds elements, never raw HTML, so a file can't inject a script. */
export function Markdown({ text, cite }: { text: string; cite?: (n: number, key: string) => ReactNode }) {
  const out: ReactNode[] = [];
  let list: ReactNode[] = [];
  let ordered = false;
  let para: string[] = [];
  const endPara = () => {
    if (para.length) out.push(<p key={out.length}>{para.flatMap((l, i) => (i ? [<br key={`b${i}`} />, <Fragment key={i}>{inline(l, cite)}</Fragment>] : [<Fragment key={i}>{inline(l, cite)}</Fragment>]))}</p>);
    para = [];
  };
  const endList = () => {
    if (list.length) out.push(ordered ? <ol key={out.length}>{list}</ol> : <ul key={out.length}>{list}</ul>);
    list = [];
  };
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    const h = /^(#{1,6})\s+(.*)$/.exec(line);
    const li = /^(?:([-*])|(\d+)[.)])\s+(.*)$/.exec(line);
    if (h) {
      endPara();
      endList();
      out.push(<h3 key={out.length}>{inline(h[2], cite)}</h3>);
    } else if (li) {
      endPara();
      if (list.length && ordered !== !!li[2]) endList();
      ordered = !!li[2];
      list.push(<li key={list.length}>{inline(li[3], cite)}</li>);
    } else if (!line) {
      endPara();
      endList();
    } else {
      endList();
      para.push(line);
    }
  }
  endPara();
  endList();
  return <>{out}</>;
}

function inline(text: string, cite?: (n: number, key: string) => ReactNode): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*|(?<!\\)\[\d{1,2}\])/).map((p, i) => {
    if (p.startsWith("**") && p.endsWith("**") && p.length > 4) return <strong key={i}>{p.slice(2, -2)}</strong>;
    const m = /^\[(\d{1,2})\]$/.exec(p);
    return m && cite ? cite(Number(m[1]), String(i)) : p.replace(/\\\[/g, "[");
  });
}

/** Splits a card into its front matter lines and its body. */
export function cardBody(card: string) {
  return card.replace(/^---\n[\s\S]*?\n---\n?/, "").trim();
}

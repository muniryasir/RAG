"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { Mark } from "@/components/mark";
import { api, type Me, type Place } from "@/lib/api";

type Desk = { me: Me; places: Place[]; reload: () => Promise<void> };
const Context = createContext<Desk | null>(null);
export const useDesk = () => useContext(Context)!;

export default function DeskLayout({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me>();
  const [places, setPlaces] = useState<Place[]>();
  const [error, setError] = useState("");
  const path = usePathname();
  const reload = useCallback(async () => setPlaces(await api<Place[]>("/places")), []);

  useEffect(() => {
    Promise.all([api<Me>("/me").then(setMe), reload()]).catch((e) => e.status !== 401 && setError(e.message));
  }, [reload]);

  if (error) return <main className="blank"><p className="error" role="alert">{error}</p><button onClick={() => location.reload()}>Try again</button></main>;
  if (!me || !places) return <main className="blank" aria-busy="true" />;

  const tabs: [string, string][] = [["/", "Files"], ["/rights", "Rights"], ["/ask", "Ask"], ["/shares", "Shared links"], ...(me.is_admin ? ([["/people", "Clients and people"]] as [string, string][]) : [])];
  return (
    <Context value={{ me, places, reload }}>
      <a className="skip" href="#main">Skip to content</a>
      <header className="top">
        <Link href="/" className="home"><Mark /></Link>
        <nav aria-label="Main">
          {tabs.map(([href, name]) => (
            <Link key={href} href={href} aria-current={(href === "/" ? path === "/" || path.startsWith("/files") : path.startsWith(href)) ? "page" : undefined}>{name}</Link>
          ))}
        </nav>
        <Link href="/account" className="who" aria-current={path === "/account" ? "page" : undefined}>{me.name}</Link>
      </header>
      <main id="main">{children}</main>
    </Context>
  );
}

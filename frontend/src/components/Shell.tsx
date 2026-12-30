import { Search } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";
import { APP_NAME, DISCLAIMER } from "@/lib/constants";
import { cn } from "@/lib/utils";

/** The page: a band in the verdict's colour, the content, the footer. */
export function Shell({ tone = "", band, children, foot, lookUp = true, bare = false }: {
  tone?: string; band?: ReactNode; children: ReactNode; foot?: ReactNode; lookUp?: boolean; bare?: boolean;
}) {
  return (
    <div className="app">
      <div className={cn("band", tone)}>
        <header className="top wrap">
          <Link className="word" to="/">{APP_NAME}</Link>
          {lookUp && <Link className="btn plain" to="/"><Search size={20} aria-hidden /><span>Look up<span className="bz"> a business</span></span></Link>}
        </header>
        {band}
      </div>
      <main id="main" tabIndex={-1} className={bare ? "bare" : undefined}>{children}</main>
      <footer className="foot"><div className="wrap"><p>{DISCLAIMER}</p>{foot && <p>{foot}</p>}</div></footer>
    </div>
  );
}

/** A page that has one thing to say and the way on from it. */
export function Lone({ title, children, actions }: { title: string; children: ReactNode; actions: ReactNode }) {
  return (
    <Shell>
      <div className="wrap"><div className="lone"><h1>{title}</h1><p>{children}</p><div className="flex flex-wrap gap-2.5">{actions}</div></div></div>
    </Shell>
  );
}

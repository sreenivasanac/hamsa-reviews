/** Small pieces shared by every screen. */
import { ChevronLeft, ChevronRight, CircleAlert, KeyRound, Lock, Search, Star, TriangleAlert } from "lucide-react";
import type { ComponentProps, ReactNode } from "react";
import { cn } from "@/lib/utils";
import { Button } from "./button";

/** A placeholder of the size of what is coming, so nothing moves when it arrives. */
export const Skeleton = ({ h, w = "100%", mt = 0 }: { h: number; w?: number | string; mt?: number }) => <span className="sk" style={{ height: h, width: w, marginTop: mt }} />;

export function Stars({ n }: { n: number }) {
  return (
    <span className="stars" role="img" aria-label={`${n} ${n === 1 ? "star" : "stars"}`}>
      {[1, 2, 3, 4, 5].map((i) => <Star key={i} size={16} fill="currentColor" className={i > n ? "o" : undefined} aria-hidden />)}
    </span>
  );
}

const NOTE_ICONS = { warn: CircleAlert, bad: TriangleAlert, blue: Lock };

export function Note({ tone = "warn", title, children, action }: { tone?: keyof typeof NOTE_ICONS; title: string; children?: ReactNode; action?: ReactNode }) {
  const Icon = NOTE_ICONS[tone];
  return (
    <div className={cn("note", tone !== "warn" && tone)} role="status">
      <Icon size={20} className="ic" aria-hidden />
      <div className="grow"><b>{title}</b> {children}</div>
      {action}
    </div>
  );
}

export const FieldError = ({ id, children }: { id?: string; children: ReactNode }) => (
  <p className="err" id={id} role="alert"><CircleAlert size={18} className="ic mt-0.5" aria-hidden /><span>{children}</span></p>
);

export const SearchField = ({ className, ...props }: ComponentProps<"input">) => (
  <div className={cn("in", className)}><Search size={20} className="ic" aria-hidden /><input type="search" {...props} /></div>
);

export type Option = readonly [value: string, label: string];

export const Select = ({ options, value, onChange, className, ...props }: Omit<ComponentProps<"select">, "onChange" | "value"> & { options: readonly Option[]; value: string; onChange: (value: string) => void }) => (
  <select className={cn("in", className)} value={value} onChange={(e) => onChange(e.target.value)} {...props}>
    {options.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
  </select>
);

/** A key for one run. It lives in the state of the form that shows it, and password managers are asked to leave it alone. */
export function KeyField({ id, label, value, onChange, error, onBlur }: { id: string; label: string; value: string; onChange: (value: string) => void; error?: ReactNode; onBlur?: () => void }) {
  return (
    <div className="field">
      <label htmlFor={id}>{label} API key</label>
      <div className={cn("in", !!error && "bad")}>
        <KeyRound size={20} className="ic" aria-hidden />
        <input id={id} type="password" autoComplete="off" data-1p-ignore data-lpignore="true" data-bwignore spellCheck={false} placeholder="Paste your key" value={value}
          onChange={(e) => onChange(e.target.value)} onBlur={onBlur} aria-invalid={!!error} aria-describedby={error ? `${id}-error` : undefined} />
      </div>
      {error && <FieldError id={`${id}-error`}>{error}</FieldError>}
    </div>
  );
}

export function Pager({ page, pages, onPage }: { page: number; pages: number; onPage: (page: number) => void }) {
  if (pages < 2) return null;
  return (
    <nav className="pager" aria-label="Pages">
      <Button disabled={page <= 1} onClick={() => onPage(page - 1)}><ChevronLeft size={18} aria-hidden />Previous</Button>
      <span>Page {page} of {pages}</span>
      <Button disabled={page >= pages} onClick={() => onPage(page + 1)}>Next<ChevronRight size={18} aria-hidden /></Button>
    </nav>
  );
}

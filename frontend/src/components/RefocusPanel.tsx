import { LoaderCircle } from "lucide-react";
import { useState } from "react";
import { type VerdictProvider, api } from "@/lib/api";
import { PROVIDERS, WRITERS } from "@/lib/constants";
import { duration } from "@/lib/format";
import { useQuery } from "@/lib/useQuery";
import { PriceNote, PriceTotal } from "./PriceTotal";
import { FieldError, KeyField, Select, Skeleton } from "./ui/bits";
import { Button } from "./ui/button";

const MIN_PURPOSE = 2;

/** A brief asked for on this page: being written while `refusal` is null. The report keeps it, because this panel goes away with the Brief tab. */
export interface Asked { purpose: string; writer: VerdictProvider; seconds: number; refusal: string | null }

/** One more brief from the reviews already stored, for this visitor's own visit. */
export function RefocusPanel({ placeKey, job, hasPublic, asked, onAsk, onForget }: {
  placeKey: string; job: string | null; hasPublic: boolean; asked: Asked | null; onAsk: (ask: Omit<Asked, "refusal">, key: string) => void; onForget: () => void;
}) {
  const [purpose, setPurpose] = useState(asked?.purpose ?? "");
  const [open, setOpen] = useState(!!asked);
  const [writer, setWriter] = useState<VerdictProvider>(asked?.writer ?? "grok");
  const [key, setKey] = useState("");
  const busy = asked?.refusal === null;
  const refusal = asked?.refusal;
  // A stored brief is priced as if the Gemini key is a paid one: the higher figure of the two
  const price = useQuery(open ? writer : null, (signal) => api.estimate({ place_key: placeKey, ...(job ? { job } : {}), verdict_provider: writer, gemini_tier: "paid" }, signal));

  const enough = purpose.trim().length >= MIN_PURPOSE;
  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!open) return setOpen(true);
    if (busy || !enough || !key.trim() || !price.data) return;
    onAsk({ purpose: purpose.trim(), writer, seconds: price.data.seconds }, key.trim());
    setKey("");
  };
  const keyRefused = refusal?.includes(PROVIDERS[writer]) ? refusal : undefined;

  return (
    <section className="sheet">
      <h2 className="h-small"><label htmlFor="visit">What are you going there for?</label></h2>
      <form onSubmit={submit} autoComplete="off">
        <div className="field mt-3"><input className="in" id="visit" placeholder="Buying a used car" value={purpose} maxLength={200} disabled={busy} onChange={(e) => setPurpose(e.target.value)} /></div>
        {open && !busy && (
          <>
            <div className="field mt-3.5"><label htmlFor="written-by">Written by</label>
              <Select id="written-by" value={writer} options={WRITERS.map((w) => [w.id, `${w.name} (${w.model})`])} onChange={(v) => { setWriter(v as VerdictProvider); setKey(""); onForget(); }} /></div>
            <div className="mt-3.5"><KeyField id="visit-key" label={PROVIDERS[writer]} value={key} onChange={(v) => { setKey(v); onForget(); }} error={keyRefused} /><p className="sm muted mt-1.5">Used for this one answer, then forgotten.</p></div>
            {price.error ? <div className="mt-3"><FieldError>{price.error.message}</FieldError><Button className="mt-2" onClick={price.retry}>Try again</Button></div>
              : price.data ? <><div className="bill mt-2"><PriceTotal price={price.data} /></div><PriceNote price={price.data} writer={writer} /></> : <div className="py-3"><Skeleton h={30} /><Skeleton h={60} mt={12} /></div>}
          </>
        )}
        {refusal && !keyRefused && <div className="mt-3"><FieldError>{refusal}</FieldError></div>}
        <div className="mt-3 grid gap-2">
          <Button type="submit" disabled={!enough || busy || (open && (!key.trim() || !price.data))}>
            {busy ? <><LoaderCircle size={20} className="spin" aria-hidden />Writing, {duration(asked!.seconds)}</> : open ? "Write a brief for this visit" : "Price a brief for this visit"}
          </Button>
          {open && !busy && <Button variant="plain" onClick={() => { setOpen(false); setKey(""); onForget(); }}>Cancel</Button>}
        </div>
        {open && <p className="sm muted mt-2">It stays on this page and is not published.{hasPublic && " The public brief stays as it is."}</p>}
      </form>
    </section>
  );
}

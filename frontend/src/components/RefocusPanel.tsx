import { LoaderCircle } from "lucide-react";
import { useState } from "react";
import { ApiError, type Brief, type VerdictProvider, api } from "@/lib/api";
import { PROVIDERS, WRITERS } from "@/lib/constants";
import { duration, money } from "@/lib/format";
import { useQuery } from "@/lib/useQuery";
import { FieldError, KeyField, Select, Skeleton } from "./ui/bits";
import { Button } from "./ui/button";

const MIN_PURPOSE = 2;

/** One more brief from the reviews already stored, for this visitor's own visit. */
export function RefocusPanel({ placeKey, job, hasPublic, onBrief }: { placeKey: string; job: string | null; hasPublic: boolean; onBrief: (brief: Brief, warnings: string[]) => void }) {
  const [purpose, setPurpose] = useState("");
  const [open, setOpen] = useState(false);
  const [writer, setWriter] = useState<VerdictProvider>("grok");
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);
  const own = job ? { job } : {};
  // A stored brief is priced as if the Gemini key is a paid one: the higher figure of the two
  const price = useQuery(open ? writer : null, (signal) => api.estimate({ place_key: placeKey, ...own, verdict_provider: writer, gemini_tier: "paid" }, signal));

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!open) return setOpen(true);
    setBusy(true);
    setRefusal(null);
    try {
      const { focused_brief, warnings } = await api.refocus(placeKey, { ...own, visit_purpose: purpose.trim(), verdict_provider: writer, keys: { [writer]: key.trim() } });
      setKey("");
      setOpen(false);
      onBrief(focused_brief, warnings);
    } catch (problem) {
      setRefusal(problem instanceof ApiError ? problem.message : "Something went wrong. Try again.");
    }
    setBusy(false);
  };
  const enough = purpose.trim().length >= MIN_PURPOSE;
  const keyRefused = refusal?.includes(PROVIDERS[writer]) ? refusal : undefined;

  return (
    <section className="sheet">
      <h2 className="h-small"><label htmlFor="visit">What are you going there for?</label></h2>
      <form onSubmit={submit} autoComplete="off">
        <div className="field mt-3"><input className="in" id="visit" placeholder="Buying a used car" value={purpose} maxLength={200} onChange={(e) => setPurpose(e.target.value)} /></div>
        {open && (
          <>
            <div className="field mt-3.5"><label htmlFor="written-by">Written by</label>
              <Select id="written-by" value={writer} options={WRITERS.map((w) => [w.id, `${w.name} (${w.model})`])} onChange={(v) => { setWriter(v as VerdictProvider); setKey(""); setRefusal(null); }} /></div>
            <div className="mt-3.5"><KeyField id="visit-key" label={PROVIDERS[writer]} value={key} onChange={(v) => { setKey(v); setRefusal(null); }} error={keyRefused} /><p className="sm muted mt-1.5">Used for this one answer, then forgotten.</p></div>
            {price.error ? <div className="mt-3"><FieldError>{price.error.message}</FieldError><Button className="mt-2" onClick={price.retry}>Try again</Button></div>
              : price.data ? <div className="bill mt-2"><div className="tot"><span>About {money(price.data.total_usd)}</span><span className="sm self-center font-semibold">{money(price.data.max_total_usd)} at most</span></div></div> : <div className="py-3"><Skeleton h={30} /></div>}
          </>
        )}
        {refusal && !keyRefused && <div className="mt-3"><FieldError>{refusal}</FieldError></div>}
        <div className="mt-3 grid gap-2">
          <Button type="submit" disabled={!enough || busy || (open && (!key.trim() || !price.data))}>
            {busy ? <><LoaderCircle size={20} className="spin" aria-hidden />Writing, {duration(price.data?.seconds ?? 120)}</> : open ? "Write a brief for this visit" : "Price a brief for this visit"}
          </Button>
          {open && !busy && <Button variant="plain" onClick={() => { setOpen(false); setKey(""); setRefusal(null); }}>Cancel</Button>}
        </div>
        {open && <p className="sm muted mt-2">Only you will see it.{hasPublic && " The public brief stays as it is."}</p>}
      </form>
    </section>
  );
}

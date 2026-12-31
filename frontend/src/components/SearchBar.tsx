import { Autocomplete } from "@base-ui/react/autocomplete";
import { LoaderCircle, MapPin, Search } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { ApiError, type Listing, api } from "@/lib/api";
import { YELP_ID } from "@/lib/urlState";
import { useStartRun } from "@/lib/useStartRun";
import { cn } from "@/lib/utils";
import { Button } from "./ui/button";
import { FieldError } from "./ui/bits";

const PAUSE_MS = 250;
const MIN_CHARS = 3;
const newSession = () => crypto.randomUUID().replaceAll("-", "").slice(0, 32); // Google bills one lookup per session, not per letter

/** A link or an id: never a name, so nothing is suggested for it. The server decides what it really is. */
const isLink = (text: string) => /^\S*[/:]\S*$/.test(text) || /^ChIJ\S+$/.test(text) || YELP_ID.test(text);
/** A company's domain, or a name such as J.Crew: businesses are suggested, and Enter looks the text up as a domain. */
const isDomain = (text: string) => /^(?:[a-z0-9-]+\.)+[a-z]{2,24}$/i.test(text);

export function SearchBar({ onDailyLimit }: { onDailyLimit: () => void }) {
  const [text, setText] = useState("");
  const [near, setNear] = useState("");
  const [answer, setAnswer] = useState<{ to: string; results: Listing[]; error: string | null } | null>(null);
  const [picked, setPicked] = useState(false); // the text is a business just picked, not a search
  const [open, setOpen] = useState(false);
  const [hint, setHint] = useState<string | null>(null);
  const session = useRef(newSession());
  const { start, busy, error, clear } = useStartRun();
  const typed = text.trim();
  const wanted = typed.length >= MIN_CHARS && !isLink(typed) && !(picked && !error); // a pick that failed is a search again
  const domain = isDomain(typed);
  const asked = `${typed}\n${near.trim()}`;
  const found = wanted && answer?.to === asked ? answer : null; // never the matches of an earlier name or place

  useEffect(() => {
    if (error?.status === 429) onDailyLimit();
  }, [error, onDailyLimit]);

  useEffect(() => {
    if (!wanted) return;
    const [q, place] = asked.split("\n") as [string, string];
    const controller = new AbortController();
    const timer = setTimeout(() => {
      api.suggest(q, place, session.current, controller.signal).then(
        (r) => { if (!controller.signal.aborted) setAnswer({ to: asked, results: r.results, error: null }); },
        (e) => { if (!controller.signal.aborted) setAnswer({ to: asked, results: [], error: e instanceof ApiError ? e.message : "Search failed. Try again." }); },
      );
    }, PAUSE_MS);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [asked, wanted]);

  const pick = (x: Listing) => {
    setText(x.name ?? "");
    setPicked(true);
    setOpen(false);
    const st = session.current;
    session.current = newSession();
    void start({ pick: { id: x.id, name: x.name, address: x.address }, st });
  };
  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (isLink(typed) || domain) return void start({ q: typed });
    setHint(typed.length < MIN_CHARS ? "Type a business name, or paste its link." : "Choose the business from the list, or paste its link.");
    setOpen(wanted);
  };
  const problem = error && error.status !== 429 ? error.message : hint;
  const status = domain ? null : !found ? "Searching…" : found.error ?? (!found.results.length ? `No business found for “${typed}”. Add a city under Near, or paste its link.` : null);

  return (
    <form className="look" onSubmit={submit} autoComplete="off">
      <Autocomplete.Root items={found?.results ?? []} value={text} mode="none" filter={null} open={open && wanted && (!!status || !!found?.results.length)} onOpenChange={setOpen} autoHighlight={!domain}
        itemToStringValue={(x: Listing) => x.name ?? ""}
        onValueChange={(value, details) => {
          if (details.reason === "item-press") return;
          setText(value); setPicked(false); setHint(null); clear();
        }}>
        <div className="field">
          <label htmlFor="business">Business name or link</label>
          <Autocomplete.InputGroup className={cn("in", problem && "bad")}>
            <Search size={20} className="ic" aria-hidden />
            <Autocomplete.Input id="business" placeholder="Name, or a Google Maps, Yelp, Tripadvisor or Trustpilot link" aria-invalid={!!problem} aria-describedby={problem ? "business-error" : undefined} />
          </Autocomplete.InputGroup>
        </div>
        <Autocomplete.Portal>
          <Autocomplete.Positioner sideOffset={6} align="start" className="z-20">
            <Autocomplete.Popup className="pop" aria-busy={!found || undefined}>
              <Autocomplete.Status>{status && <div className="status">{status}</div>}</Autocomplete.Status>
              <Autocomplete.List>
                {(x: Listing) => (
                  <Autocomplete.Item key={x.id} value={x} onClick={() => pick(x)}>
                    <MapPin size={20} aria-hidden /><span><b>{x.name}</b><span className="sm">{x.address}</span></span>
                  </Autocomplete.Item>
                )}
              </Autocomplete.List>
            </Autocomplete.Popup>
          </Autocomplete.Positioner>
        </Autocomplete.Portal>
      </Autocomplete.Root>
      <div className="field">
        <label htmlFor="near">Near</label>
        <div className="in"><MapPin size={20} className="ic" aria-hidden /><input id="near" value={near} onChange={(e) => setNear(e.target.value)} placeholder="City or ZIP" maxLength={100} /></div>
      </div>
      <Button type="submit" disabled={busy}>{busy ? <><LoaderCircle size={20} className="spin" aria-hidden />Looking it up</> : "Look it up"}</Button>
      {problem && <div className="look-error"><FieldError id="business-error">{problem}</FieldError></div>}
    </form>
  );
}

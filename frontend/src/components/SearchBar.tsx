import { Autocomplete } from "@base-ui/react/autocomplete";
import { LoaderCircle, MapPin, Search } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { ApiError, type Listing, api } from "@/lib/api";
import { useStartRun } from "@/lib/useStartRun";
import { cn } from "@/lib/utils";
import { Button } from "./ui/button";
import { FieldError } from "./ui/bits";

const PAUSE_MS = 250;
const MIN_CHARS = 3;
const newSession = () => crypto.randomUUID().replaceAll("-", "").slice(0, 32); // Google bills one lookup per session, not per letter

/** Links, ids and domains have no spaces and at least one dot, slash or colon; the server decides what they really are. */
const looksPasted = (text: string) => /^\S*[./:]\S*$/.test(text) || /^ChIJ\S+$/.test(text);

export function SearchBar({ onDailyLimit }: { onDailyLimit: () => void }) {
  const [text, setText] = useState("");
  const [near, setNear] = useState("");
  const [found, setFound] = useState<Listing[] | null>(null);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [searching, setSearching] = useState(false);
  const [open, setOpen] = useState(false);
  const [hint, setHint] = useState<string | null>(null);
  const session = useRef(newSession());
  const { start, busy, error, clear } = useStartRun();
  const typed = text.trim();
  const wanted = typed.length >= MIN_CHARS && !looksPasted(typed);

  useEffect(() => {
    if (error?.status === 429) onDailyLimit();
  }, [error, onDailyLimit]);

  useEffect(() => {
    if (!wanted) {
      setFound(null);
      setSearching(false);
      return;
    }
    const controller = new AbortController();
    setSearching(true);
    const timer = setTimeout(() => {
      api.suggest(typed, near.trim(), session.current, controller.signal).then(
        (r) => { setFound(r.results); setSearchError(null); setSearching(false); },
        (e) => { if (!controller.signal.aborted) { setFound([]); setSearchError(e instanceof ApiError ? e.message : "Search failed. Try again."); setSearching(false); } },
      );
    }, PAUSE_MS);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [typed, near, wanted]);

  const pick = (x: Listing) => {
    setText(x.name ?? "");
    setOpen(false);
    const st = session.current;
    session.current = newSession();
    void start({ pick: { id: x.id, name: x.name, address: x.address }, st });
  };
  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (looksPasted(typed)) return void start({ q: typed });
    setHint(typed.length < MIN_CHARS ? "Type a business name, or paste its link." : "Choose the business from the list, or paste its link.");
    setOpen(wanted);
  };
  const problem = error && error.status !== 429 ? error.message : hint;
  const status = searchError ?? (searching && !found ? "Searching…" : found?.length === 0 ? `No business found for “${typed}”. Add a city under Near, or paste its link.` : null);

  return (
    <form className="look" onSubmit={submit} autoComplete="off">
      <Autocomplete.Root items={wanted ? (found ?? []) : []} value={text} mode="none" filter={null} open={open && wanted} onOpenChange={setOpen} autoHighlight
        itemToStringValue={(x: Listing) => x.name ?? ""}
        onValueChange={(value, details) => {
          if (details.reason === "item-press") return;
          setText(value); setHint(null); clear();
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
            <Autocomplete.Popup className="pop" aria-busy={searching || undefined}>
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

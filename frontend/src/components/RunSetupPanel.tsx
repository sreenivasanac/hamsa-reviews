import { LoaderCircle, Lock } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { ApiError, type Choice, type Estimate, type Job, type JudgeChoice, type KeyName, type Keys, type Listing, type RunOptions, type Source, type VerdictProvider, api } from "@/lib/api";
import { JUDGES, PER_SITE, PROVIDERS, RUN_KEPT, SOURCES, WRITERS } from "@/lib/constants";
import { count, duration, money, number, usd } from "@/lib/format";
import { earlierCheck } from "@/lib/receipts";
import { useQuery } from "@/lib/useQuery";
import { cn } from "@/lib/utils";
import { PriceNote, PriceTotal } from "./PriceTotal";
import { FieldError, KeyField, Note, Select, Skeleton } from "./ui/bits";
import { Button } from "./ui/button";

const judged = (judge: JudgeChoice) => ({ system1_provider: judge === "jev" ? "jev" : "gemini", gemini_tier: judge === "gemini_free" ? "free" : "paid" }) as const;
const line = (e: Estimate | null | undefined, provider: KeyName, what: "judging" | "writing" | "checking") => e?.providers.find((p) => p.provider === provider && p.for.startsWith(what));
const KEY_PAUSE_MS = 600;
const KEY_HINTS = ["", "Add your key to run.", "Add both keys to run.", "Add all three keys to run."];

/** The listing read for each site: the visitor's own choice, else the one the search was sure of. `null` leaves the site out. */
export function chosenListings(listings: Listing[], picked: Partial<Record<Source, string | null>>): Choice[] {
  return (Object.keys(SOURCES) as Source[]).flatMap((source) => {
    const own = listings.filter((x) => x.source === source);
    const id = picked[source] === undefined ? own.find((x) => x.selected)?.id : picked[source];
    return own.filter((x) => x.id === id).slice(0, 1).map(({ source, id, reviews }) => ({ source, id, reviews }));
  });
}

function Option({ type, name, checked, disabled, onChange, title, about, price }: {
  type: "radio" | "checkbox"; name: string; checked: boolean; disabled?: boolean; onChange: (on: boolean) => void; title: string; about: ReactNode; price?: string;
}) {
  return (
    <label className={cn("opt", disabled && "off")}>
      <span className="ck"><input type={type} name={name} checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} /></span>
      <span><b>{title}</b><br /><span className={cn("sm", !disabled && "muted")}>{about}</span></span>
      <span className="price sm">{price}</span>
    </label>
  );
}

export function RunSetupPanel({ job, onStarted }: { job: Job; onStarted: (job: Job, seconds: number) => void }) {
  const [picked, setPicked] = useState<Partial<Record<Source, string | null>>>({});
  const [perSite, setPerSite] = useState<number>(500);
  const [judge, setJudge] = useState<JudgeChoice>("jev");
  const [writer, setWriter] = useState<VerdictProvider>("grok");
  const [photos, setPhotos] = useState(false);
  const earlier = earlierCheck(job);
  const [pangram, setPangram] = useState(!!earlier);
  const [fresh, setFresh] = useState(false); // buy a new check although an earlier one is open
  const collects = pangram && !!earlier && !fresh;
  const buysPangram = pangram && !collects;
  const mayBill = collects && earlier.status === "pending" ? earlier.usd : 0; // Pangram may never have got it, and then bills it now
  const [purpose, setPurpose] = useState("");
  const [keys, setKeys] = useState<Keys>({}); // for this run only: here, in the one POST that starts it, and nowhere else
  const [balanceFor, setBalanceFor] = useState("");
  const [busy, setBusy] = useState(false);
  const [refusal, setRefusal] = useState<{ key?: KeyName; message: string } | null>(null);
  const searched = useRef(new Set<Source>());
  job.searching.forEach((s) => searched.current.add(s));

  const matching = job.stage === "matching";
  const sources = chosenListings(job.sources, picked);
  const options: RunOptions = { per_site: perSite, ...judged(judge), photo_pixel_check: photos && judge !== "jev", use_pangram: buysPangram, verdict_provider: writer };
  const base = { job: job.job_id, sources };
  const ready = !matching && sources.length > 0;
  const price = useQuery(ready ? JSON.stringify([sources, options]) : null, (signal) => api.estimate({ ...base, ...options }, signal));
  // The price beside each choice; four combinations cover them all
  const menu = useQuery(ready ? JSON.stringify([sources, perSite, options.photo_pixel_check]) : null, async (signal) => {
    const ask = (j: JudgeChoice, w: VerdictProvider, use_pangram = false) => api.estimate({ ...base, ...options, ...judged(j), verdict_provider: w, use_pangram }, signal);
    const [jev, full, free, long] = await Promise.all([ask("jev", "grok"), ask("gemini_paid", "gemini"), ask("gemini_free", "openai"), ask("jev", "claude", true)]);
    return { jev, gemini_paid: full, gemini_free: free, grok: jev, gemini: full, openai: free, claude: long, pangram: long };
  });
  const pangramPrice = line(price.data, "pangram", "checking") ?? line(menu.data?.pangram, "pangram", "checking");
  const balance = useQuery(buysPangram && balanceFor && price.data ? JSON.stringify([balanceFor, pangramPrice?.usd]) : null, (signal) => api.balance(balanceFor, pangramPrice?.usd ?? 0, signal));

  const pangramKey = keys.pangram?.trim() ?? "";
  useEffect(() => { // Run waits for the credit, so the check cannot wait for the visitor to leave the field
    if (!pangram || !pangramKey) return;
    const timer = setTimeout(() => setBalanceFor(pangramKey), KEY_PAUSE_MS);
    return () => clearTimeout(timer);
  }, [pangram, pangramKey]);

  const needed = [...new Set<KeyName>([options.system1_provider, writer, ...(pangram ? ["pangram" as const] : [])])];
  const missing = needed.filter((k) => !keys[k]?.trim());
  const short = buysPangram && balance.data && !balance.data.sufficient_for_estimate;
  const longCount = pangramPrice?.reviews;
  const setKey = (name: KeyName, value: string) => {
    setKeys((k) => ({ ...k, [name]: value }));
    if (refusal?.key === name) setRefusal(null);
    if (name === "pangram") setBalanceFor("");
  };
  const say = matching ? "Ready once the listings are found." : !sources.length ? "Choose at least one site to read." : short ? "Turn off the Pangram check or add API credit to run."
    : missing.length === needed.length ? KEY_HINTS[needed.length] : missing.length ? `Add your ${missing.map((k) => PROVIDERS[k]).join(" and ")} key${missing.length > 1 ? "s" : ""} to run.`
    : price.error ? null : !price.data ? "Updating the price." : buysPangram && !balance.data ? (balance.error ? "Your Pangram credit could not be checked." : "Checking your Pangram credit.") : null;
  const bill = ready ? (price.data ?? price.last) : null; // greyed while the next one loads; Run waits for that one

  const run = async (e: React.FormEvent) => {
    e.preventDefault();
    if (say || busy || !price.data) return;
    setBusy(true);
    setRefusal(null);
    try {
      const sent = Object.fromEntries(needed.map((k) => [k, keys[k]!.trim()]));
      const started = await api.analyze({ ...base, ...options, use_pangram: pangram, keys: sent, ...(purpose.trim() ? { visit_purpose: purpose.trim() } : {}), ...(collects ? { pangram_resume_token: earlier.token } : {}) });
      setKeys({});
      onStarted(started, price.data.seconds);
    } catch (problem) {
      const message = problem instanceof ApiError ? problem.message : "Something went wrong. Try again.";
      setRefusal({ message, key: needed.find((k) => message.includes(PROVIDERS[k])) });
      setBusy(false);
    }
  };

  return (
    <form className="wrap" onSubmit={run} autoComplete="off">
      {judge === "gemini_free" && price.data && (
        <Note title="The free Gemini key makes this slow.">Judging {count(price.data.reviews, "review")} and writing the brief takes {duration(price.data.seconds)}.{writer === "gemini" && " A long brief may also be refused for size."}</Note>
      )}
      <div className="two">
        <div className="stack !gap-6">
          <fieldset className="sheet">
            <legend>Where to read reviews</legend>
            <ul>
              {(Object.keys(SOURCES) as Source[]).map((source) => {
                const own = job.sources.filter((x) => x.source === source);
                const looking = job.searching.includes(source);
                const failed = job.unsearched.includes(source);
                if (!own.length && !looking && !failed && !searched.current.has(source)) return null;
                const choice = sources.find((x) => x.source === source);
                const shown = own.find((x) => x.id === choice?.id) ?? own[0];
                return (
                  <li className="src" key={source}>
                    <label className="ck">
                      {looking ? <LoaderCircle size={22} className="spin" aria-hidden />
                        : <input type="checkbox" id={`read-${source}`} aria-label={`Read ${SOURCES[source]}`} checked={!!choice} disabled={!own.length} onChange={(e) => setPicked((p) => ({ ...p, [source]: e.target.checked ? shown!.id : null }))} />}
                    </label>
                    <span>
                      <label htmlFor={`read-${source}`}><b>{SOURCES[source]}</b></label><br />
                      {looking ? <span className="sm muted">Looking for this business</span>
                        : !own.length ? <span className="sm muted">{failed ? "This site did not answer the search" : "No listing found"}</span>
                        : own.length > 1 ? (
                          <Select className="mt-2" aria-label={`${SOURCES[source]} listing`} value={shown!.id} options={own.map((x) => [x.id, [x.name, x.address].filter(Boolean).join(", ")])} onChange={(id) => setPicked((p) => ({ ...p, [source]: id }))} />
                        ) : <span className="sm muted">{[shown!.name, shown!.address].filter(Boolean).join(", ")}</span>}
                    </span>
                    <span className="cnt sm">{!looking && shown?.reviews != null && count(shown.reviews, "review")}</span>
                  </li>
                );
              })}
            </ul>
            <div className="field mt-3.5" role="radiogroup" aria-labelledby="per-site">
              <span className="lab" id="per-site">Most reviews to read per site</span>
              <div className="seg">
                {PER_SITE.map((n) => <label key={n}><input type="radio" name="per-site" checked={perSite === n} onChange={() => setPerSite(n)} />{number(n)}</label>)}
              </div>
            </div>
          </fieldset>

          <fieldset className="sheet">
            <legend>Who judges each review</legend>
            {JUDGES.map((j) => {
              const p = line(menu.data?.[j.id], j.id === "jev" ? "jev" : "gemini", "judging");
              return <Option key={j.id} type="radio" name="judge" checked={judge === j.id} onChange={() => setJudge(j.id)} title={j.name} about={j.about} price={p && usd(p.usd)} />;
            })}
          </fieldset>

          <fieldset className="sheet">
            <legend>Who writes the brief</legend>
            {WRITERS.map((w) => {
              const p = line(menu.data?.[w.id], w.id, "writing");
              const free = w.id === "gemini" && judge === "gemini_free";
              return <Option key={w.id} type="radio" name="writer" checked={writer === w.id} onChange={() => setWriter(w.id)} title={w.name} about={w.model} price={free ? "Free" : p && usd(p.usd)} />;
            })}
          </fieldset>

          <fieldset className="sheet">
            <legend>Extra checks</legend>
            <Option type="checkbox" name="photos" checked={options.photo_pixel_check} disabled={judge === "jev"} onChange={setPhotos} title="Look inside photos"
              about={judge === "jev" ? "Needs Gemini as the judge." : "Gemini also sees the pictures, not just the text. The price beside Gemini includes them."} />
            <Option type="checkbox" name="pangram" checked={pangram} disabled={longCount === 0 && !pangram && !earlier} onChange={setPangram} title="Check long reviews for AI text"
              about={longCount === 0 ? "None of these reviews has the 50 words Pangram needs." : longCount ? `Pangram 4.2 reads about ${count(longCount, "review")} of 50 words or more.` : "Pangram 4.2 reads the reviews of 50 words or more."}
              price={pangramPrice && longCount && !collects ? money(pangramPrice.usd) : undefined} />
            {pangram && earlier && (
              <div role="radiogroup" aria-label="Which Pangram check" className="pl-9">
                <Option type="radio" name="which-check" checked={!fresh} onChange={() => setFresh(false)} title="Collect the earlier check"
                  about={earlier.status === "unavailable" ? "The last key could not open it: it belongs to another account, or has expired." : "It covers only the reviews sent with it."} />
                <Option type="radio" name="which-check" checked={fresh} onChange={() => setFresh(true)} title="Buy a new check" about="Billed in full to the key you use." price={pangramPrice && longCount ? money(pangramPrice.usd) : undefined} />
              </div>
            )}
          </fieldset>

          <section className="sheet">
            <h2 className="h-small"><label htmlFor="purpose">What are you going there for? <span className="muted font-medium">Optional</span></label></h2>
            <div className="field mt-3">
              <input className="in" id="purpose" placeholder="Buying a used car" value={purpose} maxLength={200} onChange={(e) => setPurpose(e.target.value)} aria-describedby="purpose-note" />
              <p className="sm muted" id="purpose-note">If you fill this in, the brief is written for that visit and not published. Anyone with its link can open it until {RUN_KEPT} after the run.</p>
            </div>
          </section>
        </div>

        <div className="stick">
          <section className="sheet" aria-label="Price and keys">
            <h2 className="h-small">{matching ? "Price" : "Your price"}</h2>
            {price.error ? (
              <div className="my-4"><FieldError>{price.error.message}</FieldError><Button className="mt-3" onClick={price.retry}>Try again</Button></div>
            ) : !bill ? (
              ready || matching ? <div className="my-4 grid gap-3.5"><Skeleton h={18} /><Skeleton h={18} w="80%" /><Skeleton h={28} w="55%" /></div> : <p className="muted my-4">Choose a site to see the price.</p>
            ) : (
              <div aria-busy={price.loading} aria-live="polite" className={cn(price.loading && "opacity-55")}>
                <div className="bill mt-1.5">
                  {bill.providers.map((p) => (
                    <div key={p.for}><span>{PROVIDERS[p.provider]}, {p.for.startsWith("judging") ? `judging ${count(bill.reviews, "review")}` : p.for.startsWith("writing") ? "writing" : count(p.reviews ?? 0, "long review")}</span><b>{usd(p.usd)}</b></div>
                  ))}
                  {mayBill > 0 && <div><span>Pangram, earlier check, only if it never arrived</span><b>{money(mayBill)}</b></div>}
                  <PriceTotal price={{ ...bill, max_total_usd: bill.max_total_usd + mayBill }} />
                </div>
                <PriceNote price={bill} writer={writer} />
                {collects && <p className="sm mt-2">{earlier.status === "pending"
                  ? `Pangram never confirmed your earlier check, so this run sends that same one again. The maximum includes it. With the same key it is billed once, even if the first request arrived. Another account would be billed for it as well.`
                  : "This run collects the Pangram check you already paid for. Use the key that started it; it is not billed again."}</p>}
              </div>
            )}
            <div className="mt-5 grid gap-3.5">
              {needed.map((k) => (
                <KeyField key={k} id={`key-${k}`} label={PROVIDERS[k]} value={keys[k] ?? ""} onChange={(v) => setKey(k, v)} onBlur={k === "pangram" ? () => setBalanceFor(pangramKey) : undefined}
                  error={refusal?.key === k ? refusal.message : k !== "pangram" ? undefined : balance.error ? balance.error.message
                    : short ? `Your Pangram API credit is ${money(balance.data!.available_balance_usd)}, and this check needs ${money(pangramPrice?.usd ?? 0)}. Website credits do not count.` : undefined} />
              ))}
              {balance.error && <Button onClick={balance.retry}>Check the credit again</Button>}
              {balance.data?.sufficient_for_estimate && <p className="sm muted" role="status">Pangram API credit: {money(balance.data.available_balance_usd)}, enough for this check.</p>}
            </div>
            <p className="sm mt-3.5 flex gap-2"><Lock size={18} className="ic mt-0.5" aria-hidden /><span>Keys are held in memory for this run only. They are never saved or logged.</span></p>
            {refusal && !refusal.key && <div className="mt-3.5"><FieldError>{refusal.message}</FieldError></div>}
            <Button type="submit" variant="main" className="mt-4.5 min-h-13 w-full" disabled={!!say || busy || !price.data}>{busy ? <><LoaderCircle size={20} className="spin !text-current" aria-hidden />Checking your keys</> : "Run this brief"}</Button>
            <p className="sm mt-2 min-h-6 text-center" role="status">{say}</p>
          </section>
        </div>
      </div>
    </form>
  );
}

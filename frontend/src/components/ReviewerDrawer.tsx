import { ExternalLink } from "lucide-react";
import { api } from "@/lib/api";
import { count, day } from "@/lib/format";
import { useQuery } from "@/lib/useQuery";
import { Skeleton, Stars } from "./ui/bits";
import { Button } from "./ui/button";
import { Dialog, DialogClose, DialogTitle } from "./ui/dialog";

/** What else a Google reviewer has written, read when it is opened. */
export function ReviewerDrawer({ who, onClose }: { who: { id: string; name: string } | null; onClose: () => void }) {
  const found = useQuery(who?.id ?? null, (signal) => api.reviewer(who!.id, signal));
  const data = found.loading ? null : found.data;
  const wrote = data?.contributions?.reviews ?? data?.reviews.length ?? 0;
  const photos = data?.contributions?.photos;
  return (
    <Dialog kind="drawer" open={!!who} onClose={onClose}>
      <div className="head !flex-nowrap"><DialogTitle>{who?.name}</DialogTitle><DialogClose /></div>
      {found.error ? (
        <div className="blank !px-0"><h3>This history did not load</h3><p>{found.error.message}</p><Button onClick={found.retry}>Try again</Button></div>
      ) : !data ? (
        <div aria-busy><Skeleton h={18} w="55%" mt={6} />{[1, 2, 3, 4].map((i) => <div key={i} className="mt-7"><Skeleton h={18} w="70%" /><Skeleton h={16} w={90} mt={8} /><Skeleton h={16} mt={8} /></div>)}</div>
      ) : (
        <>
          <p>{count(wrote, "Google review")}{photos ? `, ${count(photos, "photo")}` : ""}</p>
          <p className="mt-1"><a className="inline-flex min-h-11 items-center gap-1" href={`https://www.google.com/maps/contrib/${data.id}/reviews`} target="_blank" rel="noreferrer">Open on Google Maps<ExternalLink size={16} aria-hidden /></a></p>
          {data.reviews.length ? (
            <ul className="rows">
              {data.reviews.map((r, i) => (
                <li key={i}>
                  <div className="head !gap-x-3 !gap-y-1"><b>{r.place ?? "Unnamed place"}</b><span className="sm muted">{day(r.iso_date) || r.when}</span></div>
                  {r.stars !== null && <Stars n={r.stars} />}
                  {r.snippet && <p className="sm">{r.snippet}</p>}
                </li>
              ))}
            </ul>
          ) : <p className="muted">This account shows no reviews in public.</p>}
        </>
      )}
    </Dialog>
  );
}

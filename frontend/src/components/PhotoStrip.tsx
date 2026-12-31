import { ChevronLeft, ChevronRight } from "lucide-react";
import { useState } from "react";
import { type Review, api } from "@/lib/api";
import { reviewLine } from "@/lib/brief";
import { Cite } from "./Cite";
import { Dialog, DialogClose, DialogTitle } from "./ui/dialog";
import { Button } from "./ui/button";

export interface Photo { photo_id: string; review?: Review; review_id?: string }

/** One photo at a time over the whole screen; arrow keys move, Escape closes. */
export function Lightbox({ photos, at, onMove, onClose, job, cite = true }: { photos: Photo[]; at: number | null; onMove: (i: number) => void; onClose: () => void; job: string | null; cite?: boolean }) {
  const photo = at === null ? null : photos[at];
  const move = (by: number) => at !== null && onMove((at + by + photos.length) % photos.length);
  return (
    <Dialog kind="light" open={!!photo} onClose={onClose} onKeyDown={(e) => { if (e.key === "ArrowRight") move(1); if (e.key === "ArrowLeft") move(-1); }}>
      {photo && (
        <>
          <div className="head"><DialogTitle className="!text-base !font-normal" aria-live="polite"><span className="sr">Photo </span>{at! + 1} of {photos.length}</DialogTitle><DialogClose /></div>
          <figure>
            {photos.length > 1 && <Button variant="icon" aria-label="Previous photo" onClick={() => move(-1)}><ChevronLeft size={26} aria-hidden /></Button>}
            <img key={photo.photo_id} src={api.photo(photo.photo_id)} alt={photo.review?.author?.name ? `Photo by ${photo.review.author.name}` : "Customer photo"} />
            {photos.length > 1 && <Button variant="icon" aria-label="Next photo" onClick={() => move(1)}><ChevronRight size={26} aria-hidden /></Button>}
          </figure>
          <p className="cap pt-4">{photo.review && `${reviewLine(photo.review)}. `}{cite && photo.review_id && <Cite ids={[photo.review_id]} job={job}>Read the review</Cite>}</p>
        </>
      )}
    </Dialog>
  );
}

export function PhotoThumb({ id, alt, onOpen }: { id: string; alt: string; onOpen: () => void }) {
  const [gone, setGone] = useState(false);
  if (gone) return <span className="gone">Photo no longer available</span>;
  return <button type="button" onClick={onOpen}><img src={api.photo(id)} alt={alt} loading="lazy" decoding="async" onError={() => setGone(true)} /></button>;
}

const STRIP = 5;

export function PhotoStrip({ photos, job }: { photos: Photo[]; job: string | null }) {
  const [at, setAt] = useState<number | null>(null);
  if (!photos.length) return null;
  return (
    <section>
      <h2>Photos from real visits</h2>
      <div className="photos">
        {photos.slice(0, STRIP).map((p, i) => <PhotoThumb key={p.photo_id} id={p.photo_id} alt={p.review?.author?.name ? `Photo by ${p.review.author.name}` : `Customer photo ${i + 1}`} onOpen={() => setAt(i)} />)}
      </div>
      {photos.length > STRIP && <Button className="mt-4" onClick={() => setAt(STRIP)}>See all {photos.length} photos</Button>}
      <Lightbox photos={photos} at={at} onMove={setAt} onClose={() => setAt(null)} job={job} />
    </section>
  );
}

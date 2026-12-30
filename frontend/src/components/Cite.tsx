import { ChevronRight } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";
import { count } from "@/lib/format";
import { citationSearch } from "@/lib/urlState";

/** The way from a claim to exactly the reviews it stands on. */
export const Cite = ({ ids, job, children }: { ids: string[]; job: string | null; children?: ReactNode }) => !ids.length ? null : (
  <Link className="cite" to={citationSearch(ids, job)} state={{ cited: true }}>{children ?? `Read ${count(ids.length, "review")}`}<ChevronRight size={16} aria-hidden /></Link>
);

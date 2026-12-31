import { useCallback, useState } from "react";
import { Link, Navigate, useSearchParams } from "react-router";
import { DirectoryGrid } from "@/components/DirectoryGrid";
import { SearchBar } from "@/components/SearchBar";
import { Shell } from "@/components/Shell";
import { Note } from "@/components/ui/bits";
import { api } from "@/lib/api";
import { useQuery } from "@/lib/useQuery";

export function HomePage() {
  const [params] = useSearchParams();
  const legacy = params.get("place"); // links shared from the first version of the site
  return legacy ? <Navigate replace to={`/brief/${encodeURIComponent(legacy)}`} /> : <Home />;
}

function Home() {
  const recent = useQuery("recent", api.recent);
  const health = useQuery("health", api.health);
  const [refused, setRefused] = useState(false);
  const limit = refused || health.data?.treg_remaining === 0;
  return (
    <Shell lookUp={false} band={
      <div className="wrap hero">
        <h1>See what real customers ran into</h1>
        <SearchBar onDailyLimit={useCallback(() => setRefused(true), [])} />
        {limit && <div className="mt-5 max-w-[760px]"><Note title="This server has reached its daily limit for reading reviews.">Try again tomorrow. The briefs below still open.</Note></div>}
        <p className="recent">
          {!!recent.data?.results.length && <><span>Recently checked</span>{recent.data.results.map((x) => <Link key={x.place_key} to={`/brief/${x.place_key}`}>{x.name}</Link>)}</>}
        </p>
      </div>
    }><DirectoryGrid /></Shell>
  );
}

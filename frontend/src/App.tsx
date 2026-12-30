import { useEffect, useRef } from "react";
import { Link, Route, Routes, useLocation, useNavigationType } from "react-router";
import { Lone } from "@/components/Shell";
import { Toaster } from "@/components/ui/sonner";
import { trackPage } from "@/lib/analytics";
import { SITE_TITLE, APP_NAME } from "@/lib/constants";
import { BriefPage } from "@/pages/BriefPage";
import { HomePage } from "@/pages/HomePage";
import { RunPage } from "@/pages/RunPage";

/** What a full page load would do on its own: count the visit, start at the top and move the reader's focus to the new page. */
function PageChange() {
  const { pathname, hash } = useLocation();
  const how = useNavigationType();
  const first = useRef(true);
  useEffect(() => {
    void trackPage(pathname);
    if (pathname === "/") document.title = SITE_TITLE;
    if (hash) document.getElementById(hash.slice(1))?.scrollIntoView();
    else if (how !== "POP") window.scrollTo(0, 0);
    if (!first.current) document.getElementById("main")?.focus({ preventScroll: true });
    first.current = false;
  }, [pathname]); // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}

function NotFound() {
  useEffect(() => { document.title = `Page not found | ${APP_NAME}`; }, []);
  return <Lone title="This page does not exist" actions={<Link className="btn main" to="/">Look up a business</Link>}>The address may be mistyped, or the page has moved.</Lone>;
}

export function App() {
  return (
    <>
      <PageChange />
      <Routes>
        <Route path="/" element={<HomePage />} />
        <Route path="/run/:jobId" element={<RunPage />} />
        <Route path="/brief/:placeKey" element={<BriefPage />} />
        <Route path="*" element={<NotFound />} />
      </Routes>
      <Toaster />
    </>
  );
}

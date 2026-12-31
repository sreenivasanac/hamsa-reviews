/** Page counts through the site's own Umami. Only the kind of page is sent: a run's id is what opens it, so it never leaves. */
import { SITE_HOST, UMAMI_WEBSITE_ID } from "./constants";

declare global {
  interface Window { umami?: { track: (payload: Record<string, string>) => void } }
}

export function routeOf(pathname: string): string {
  if (pathname === "/") return "/";
  if (/^\/run\/[^/]+$/.test(pathname)) return "/run";
  return /^\/brief\/[A-Za-z0-9_-]+$/.test(pathname) ? pathname : "/other";
}

let loading: Promise<void> | null = null;

/** The tracker's own page views are switched off: they would send the whole address, with its search text and run id. */
function load(): Promise<void> {
  loading ??= new Promise((resolve) => {
    const script = document.createElement("script");
    script.src = "/u/p.js";
    script.dataset.websiteId = UMAMI_WEBSITE_ID;
    script.dataset.autoTrack = "false";
    script.addEventListener("load", () => resolve());
    document.head.append(script);
  });
  return loading;
}

export async function trackPage(pathname: string): Promise<void> {
  if (!UMAMI_WEBSITE_ID) return;
  await load();
  window.umami?.track({ website: UMAMI_WEBSITE_ID, hostname: SITE_HOST, url: routeOf(pathname) });
}

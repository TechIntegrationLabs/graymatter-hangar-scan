import { useEffect, useState } from "react";

let backendProbe: Promise<boolean> | null = null;

/**
 * True when the page is served by the scan backend itself (same origin answers GET /api/health with JSON).
 * A static host answers with a 404, its html fallback, or a redirect to another origin; in that case the
 * viewer never asks for /api/jobs or the BOM PDF, so the console stays clean. Probed once per page load.
 */
export function hasBackend(): Promise<boolean> {
  if (!backendProbe) {
    backendProbe = fetch("/api/health", { redirect: "manual", headers: { accept: "application/json" } })
      .then(async (r) => {
        if (r.type === "opaqueredirect" || !r.ok || r.redirected) return false;
        if (!/json/.test(r.headers.get("content-type") ?? "")) return false;
        const j = await r.json().catch(() => null);
        return j?.ok === true;
      })
      .catch(() => false);
  }
  return backendProbe;
}

let staticBomProbe: Promise<boolean> | null = null;

/**
 * True when a static host bundles the BOM PDF. The site builder records that in featured/index.json
 * ("bom": true), which the static site always has, so nothing is requested that could 404.
 */
function staticHasBom(): Promise<boolean> {
  if (!staticBomProbe) {
    staticBomProbe = fetch("./featured/index.json", { headers: { accept: "application/json" } })
      .then(async (r) => {
        if (!r.ok || !/json/.test(r.headers.get("content-type") ?? "")) return false;
        const j = await r.json().catch(() => null);
        return j?.bom === true;
      })
      .catch(() => false);
  }
  return staticBomProbe;
}

export function useBackend(): boolean | null {
  const [v, setV] = useState<boolean | null>(null);
  useEffect(() => {
    let live = true;
    void hasBackend().then((b) => live && setV(b));
    return () => {
      live = false;
    };
  }, []);
  return v;
}

/**
 * True when `url` is served as a real file of the expected content type (not an SPA html fallback).
 * With `backendOnly` the check is skipped (false) unless the scan backend serves this page.
 */
export function useServed(url: string | null, type: RegExp, backendOnly = false): boolean {
  const [ok, setOk] = useState(false);
  useEffect(() => {
    let live = true;
    setOk(false);
    if (!url) return;
    const allowed = backendOnly
      ? hasBackend().then((b) => b || (url === BOM_URL ? staticHasBom() : false))
      : Promise.resolve(true);
    void allowed.then((go) => {
      if (!go || !live) return;
      fetch(url, { method: "HEAD" })
        .then((r) => live && setOk(r.ok && type.test(r.headers.get("content-type") ?? "")))
        .catch(() => live && setOk(false));
    });
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [url, backendOnly]);
  return ok;
}

/** The BOM PDF exists where the backend serves it from web/dist, or where a static host bundles it. */
export const BOM_URL = "./BOM_F6RMWX.pdf";

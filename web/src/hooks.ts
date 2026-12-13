import { useEffect, useState } from "react";

/** True when `url` is served as a real file of the expected content type (not an SPA html fallback). */
export function useServed(url: string | null, type: RegExp): boolean {
  const [ok, setOk] = useState(false);
  useEffect(() => {
    let live = true;
    setOk(false);
    if (!url) return;
    fetch(url, { method: "HEAD" })
      .then((r) => live && setOk(r.ok && type.test(r.headers.get("content-type") ?? "")))
      .catch(() => live && setOk(false));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [url]);
  return ok;
}

export const BOM_URL = "./BOM_F6RMWX.pdf";

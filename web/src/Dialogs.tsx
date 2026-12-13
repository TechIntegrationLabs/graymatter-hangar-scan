import { useEffect, useMemo, useRef, useState } from "react";
import { fmtDur, fmtInt, isNum } from "./derive";
import { Icon } from "./Icons";
import type { Run } from "./model";
import { useStore } from "./store";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Any = any;

export function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: React.ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    ref.current?.querySelector<HTMLButtonElement>("header button")?.focus();
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  return (
    <div className="dialog-back" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className="dialog" role="dialog" aria-modal="true" aria-label={title} ref={ref}>
        <header>
          <h2>{title}</h2>
          <button onClick={onClose} aria-label="Close"><Icon name="close" /></button>
        </header>
        <div className="dbody">{children}</div>
      </div>
    </div>
  );
}

export function Pair({ k, v, tone }: { k: string; v: React.ReactNode; tone?: "ok" | "warn" }) {
  return (
    <div className="pair">
      <span>{k}</span>
      <b className={tone}>{v}</b>
    </div>
  );
}

type Filter = "all" | "capture" | "scan" | "station" | "collision";

/** The replay's event log: captures, survey target scans, stations, collisions. Click to seek. */
export function EventList({ run, onSeek, max = 600 }: { run: Run; onSeek?: () => void; max?: number }) {
  const uiTime = useStore((s) => s.uiTime);
  const [f, setF] = useState<Filter>("all");
  const evs = useMemo(() => run.events.filter((e) => e.kind !== "path" && (f === "all" || e.kind === f)), [run, f]);
  const shown = evs.slice(0, max);
  return (
    <>
      <div className="seg" role="group" aria-label="Event filter" style={{ marginBottom: 8 }}>
        {(["all", "capture", "scan", "station", "collision"] as Filter[]).map((x) => (
          <button key={x} className={f === x ? "on" : ""} onClick={() => setF(x)}>{x === "scan" ? "targets" : x}</button>
        ))}
      </div>
      <div className="evlist">
        {shown.map((e, i) => (
          <button key={i} className={`ev ${e.kind} ${e.t > uiTime ? "future" : ""}`} onClick={() => { useStore.getState().seek(e.t); onSeek?.(); }}>
            <time>{fmtDur(e.t)}</time>
            <span>{e.text}</span>
          </button>
        ))}
        {evs.length > shown.length && <p className="na">Showing the first {shown.length} of {fmtInt(evs.length)} events.</p>}
        {evs.length === 0 && <p className="na">No events of this kind in the replay.</p>}
      </div>
    </>
  );
}

/** Point provenance: the boundary audit result from audit/audit.json. */
export function AuditDetails({ audit, reportPass }: { audit: Any | null; reportPass: boolean | null }) {
  if (!audit) {
    return reportPass === null ? (
      <p className="na">Not available for this run (no audit/audit.json and no audit result in report.json).</p>
    ) : (
      <>
        <Pair k="Audit result (report.json)" v={reportPass ? "Passed" : "Failed"} tone={reportPass ? "ok" : "warn"} />
        <p className="na">The detailed audit file is not served for this run.</p>
      </>
    );
  }
  const hc = audit.checks?.hmac_and_chain ?? {};
  const rows = audit.checks?.rows ?? {};
  const mmTol = isNum(rows.tolerance_m) ? `${(rows.tolerance_m * 1000).toFixed(3)} mm` : "n/a";
  const mmMax = isNum(rows.max_error_m) ? `${(rows.max_error_m * 1000).toFixed(4)} mm` : "n/a";
  return (
    <>
      <Pair k="Result" v={audit.passed ? "Passed" : "Failed"} tone={audit.passed ? "ok" : "warn"} />
      <Pair k="Measurement packets checked" v={fmtInt(hc.packets)} />
      <Pair k="Packet signature failures" v={fmtInt(hc.n_hmac_failures)} tone={hc.n_hmac_failures ? "warn" : "ok"} />
      <Pair k="Hash chain breaks" v={fmtInt(hc.n_chain_breaks)} tone={hc.n_chain_breaks ? "warn" : "ok"} />
      <Pair k="Packet id gaps" v={fmtInt(hc.id_gaps)} />
      <Pair k="Output rows checked" v={fmtInt(rows.rows_checked)} />
      <Pair k="Rows without provenance" v={fmtInt(rows.rows_without_provenance)} tone={rows.rows_without_provenance ? "warn" : "ok"} />
      <Pair k="Rows that do not re-project" v={fmtInt(rows.rows_mismatch_gt_1e_5m ?? rows["rows_mismatch_gt_1e-5m"])} />
      <Pair k="Largest re-projection difference" v={`${mmMax} (tolerance ${mmTol})`} />
      <Pair k="Tampered packets" v={fmtInt(Array.isArray(audit.tampered_packet_ids) ? audit.tampered_packet_ids.length : null)} />
      <p className="muted" style={{ marginTop: 12, fontSize: 13 }}>
        Every output point is re-computed from its logged measurement packet and the pose the controller estimated. Source: audit/audit.json.
      </p>
    </>
  );
}

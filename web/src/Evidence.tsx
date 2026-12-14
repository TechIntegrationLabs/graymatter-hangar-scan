import { Suspense, lazy, useState } from "react";
import { CoverageChart, RegionBars, hasCurve } from "./Charts";
import type { CloudCam } from "./CloudView";
import { AuditDetails, Dialog, EventList } from "./Dialogs";
import { auditPassed, fmtInt, fmtMm, fmtPct, isNum, objectName, trueMetrics } from "./derive";
import { BOM_URL, useServed } from "./hooks";
import { Icon } from "./Icons";
import type { Run } from "./model";
import { useStore } from "./store";

const CloudView = lazy(() => import("./CloudView"));

function Stat({ value, label, note }: { value: string; label: string; note?: string }) {
  return (
    <div className="estat">
      <strong>{value}</strong>
      <small>{label}</small>
      {note && <em>{note}</em>}
    </div>
  );
}

export function SampleNote() {
  const mode = useStore((s) => s.mode);
  if (mode !== "sample") return null;
  return <p className="sample-note" role="note">Synthetic sample run: these numbers only demonstrate the viewer. Open a recorded run for real results.</p>;
}

export default function Evidence({ run }: { run: Run }) {
  const report = useStore((s) => s.report);
  const extras = useStore((s) => s.extras);
  const cloud = useStore((s) => s.cloud);
  const base = useStore((s) => s.base);
  const [view, setView] = useState<CloudCam>("iso");
  const [dlg, setDlg] = useState<null | "log" | "audit">(null);
  const { m, source } = trueMetrics(report, extras);
  const cov3 = m?.coverage_3mm ?? m?.coverage?.["3mm"];
  const obs = m?.observable;
  const acc = m?.accuracy;
  const bom = useServed(BOM_URL, /pdf/, true);
  // hide the curve panel when the run has no curve (until the extras finish loading it stays, to avoid a jump)
  const showCurve = !extras.loaded || hasCurve(extras.curve);
  const pending = !extras.loaded && !m;

  return (
    <div className="ws evidence">
      <section className="viewport ev-view" aria-label="Output point cloud preview">
        {cloud ? (
          <Suspense fallback={<div className="empty"><p>Loading point cloud...</p></div>}>
            <CloudView cloud={cloud} view={view} />
          </Suspense>
        ) : (
          <div className="empty"><p>Point cloud preview not available for this run.</p></div>
        )}
        <div className="heading">
          <h1>{objectName(report, run)}</h1>
          <span className="eyebrow">Post-run evaluation</span>
        </div>
        {cloud && (
          <>
            <div className="footnote">{fmtInt(cloud.n)} preview points, coloured by height. Measured points only, no meshing.</div>
            <div className="views seg" role="group" aria-label="Camera">
              {([["iso", "3/4"], ["top", "Top"], ["side", "Side"], ["under", "Underside"]] as [CloudCam, string][]).map(([k, l]) => (
                <button key={k} className={view === k ? "on" : ""} onClick={() => setView(k)}>{l}</button>
              ))}
            </div>
          </>
        )}
      </section>

      <aside className="rail ev-rail" aria-label="Final metrics">
        <div className="ev-rail-in">
        <SampleNote />
        <h2>Coverage within 3 mm</h2>
        <div className="score">{isNum(cov3) ? fmtPct(cov3, 2) : pending ? "..." : "n/a"}</div>
        <p className="score-sub">Share of the ground-truth surface with an output point within 3 mm.</p>
        {m ? (
          <div className="estats">
            <Stat value={fmtPct(obs?.coverage_3mm_over_observable, 1)} label="Coverage within 3 mm of the observable surface" />
            <Stat value={fmtPct(obs?.observable_fraction, 1)} label="Share of the surface that is observable" note={isNum(obs?.rays_per_sample) ? `ray test, ${obs.rays_per_sample} rays per sample` : undefined} />
            <Stat value={fmtPct(m?.coverage?.["100mm"], 1)} label="Coverage within 100 mm" />
            <Stat value={fmtMm(acc?.rms_0_100mm_mm)} label="RMS error of points within 100 mm" note={isNum(acc?.rms_3_100mm_mm) ? (isNum(acc.points_3_100mm) ? `${fmtMm(acc.rms_3_100mm_mm)} RMS for the ${fmtInt(acc.points_3_100mm)} points between 3 and 100 mm` : `${fmtMm(acc.rms_3_100mm_mm)} RMS for points between 3 and 100 mm`) : undefined} />
            <Stat value={fmtInt(acc?.points_gt_100mm_total)} label="Points beyond 100 mm" note={isNum(acc?.points_total) ? `of ${fmtInt(acc.points_total)} output points` : undefined} />
          </div>
        ) : (
          <p className="na">{pending ? "Loading evaluation..." : "Evaluation not available for this run."}</p>
        )}
        {source && <p className="src">Source: {source}, evaluated after the run against ground truth.</p>}
        </div>
      </aside>

      <section className={`compare ${showCurve ? "" : "solo"}`} aria-label="Coverage analysis">
        {showCurve && (
          <div className="cmp-chart">
            <h3>Coverage against mission time</h3>
            <CoverageChart curve={extras.curve} />
          </div>
        )}
        <div className="cmp-regions">
          <h3>Coverage within 3 mm by region</h3>
          <RegionBars rows={extras.regions} />
        </div>
      </section>

      <div className="bottom ev-actions">
        <button className="smallbtn" onClick={() => setDlg("log")}><Icon name="list" size={18} />Run log</button>
        <button className="smallbtn" onClick={() => setDlg("audit")}><Icon name="shield" size={18} />Point provenance</button>
        {bom ? (
          <a className="smallbtn" href={BOM_URL} target="_blank" rel="noreferrer"><Icon name="file" size={18} />BOM and write-up</a>
        ) : (
          <button className="smallbtn" disabled title="The BOM PDF is not served on this host"><Icon name="file" size={18} />BOM not on this host</button>
        )}
        {base && (
          <a className="accent" href={base + "report.json"} download><Icon name="download" size={18} />Run report</a>
        )}
      </div>

      {dlg === "log" && (
        <Dialog title="Run log" onClose={() => setDlg(null)}>
          <EventList run={run} />
        </Dialog>
      )}
      {dlg === "audit" && (
        <Dialog title="Point provenance" onClose={() => setDlg(null)}>
          <AuditDetails audit={extras.audit} reportPass={auditPassed(report, { ...extras, audit: null })} />
        </Dialog>
      )}
    </div>
  );
}

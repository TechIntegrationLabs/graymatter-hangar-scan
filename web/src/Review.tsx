import { Suspense, lazy, useEffect, useMemo, useState } from "react";
import { CoverageChart, hasCurve } from "./Charts";
import { AuditDetails, EventList } from "./Dialogs";
import {
  auditPassed, captureCount, collisionCount, coverage3, estValues, fmtDur, fmtInt, fmtMm, fmtPct, isNum, objectName,
  outputPoints, plyDownload, sensorsUsed, stationCount, trueMetrics,
} from "./derive";
import { SampleNote } from "./Evidence";
import { BOM_URL, hasBackend, useServed } from "./hooks";
import { Icon, type IconName } from "./Icons";
import type { Run } from "./model";
import { useStore } from "./store";
import Transport from "./Transport";

const Scene = lazy(() => import("./Scene"));

/**
 * Run history sources.
 *
 * 1. GET /api/jobs (scan backend, operator token only): { jobs: [{ id, state, created }] }.
 * 2. featured/index.json next to index.html, for static hosts. The integrator writes it, one entry per
 *    published run, copying every number from that run's own artifacts:
 *
 *    {
 *      "runs": [
 *        {
 *          "name": "b787_g",                 // run folder name, shown in the list
 *          "run": "/runs/b787_g/",           // run folder URL, opened as ?run=<run>
 *          "object": "b787_10.stl",          // report.json "object"
 *          "coverage_3mm": 0.9126,           // eval/metrics.json "coverage_3mm" (0..1), null if not evaluated
 *          "date": "2026-12-13"              // ISO date the run finished
 *        }
 *      ]
 *    }
 */
interface HistItem {
  key: string;
  name: string;
  object?: string;
  run: string | null;
  cov: number | null;
  date?: string;
  state?: string;
}

function useHistory(): { items: HistItem[]; sources: string[] } {
  const [items, setItems] = useState<HistItem[]>([]);
  const [sources, setSources] = useState<string[]>([]);
  useEffect(() => {
    let live = true;
    const get = (u: string) =>
      fetch(u)
        .then(async (r) => (r.ok && /json/.test(r.headers.get("content-type") ?? "") ? r.json() : null))
        .catch(() => null);
    Promise.all([get("./featured/index.json"), hasBackend().then((b) => (b ? get("/api/jobs") : null))]).then(([feat, jobs]) => {
      if (!live) return;
      const out: HistItem[] = [];
      const src: string[] = [];
      if (Array.isArray(feat?.runs)) {
        src.push("featured/index.json");
        for (const r of feat.runs) {
          out.push({ key: `f:${r.run}`, name: String(r.name ?? r.run), object: r.object, run: typeof r.run === "string" ? r.run : null, cov: isNum(r.coverage_3mm) ? r.coverage_3mm : null, date: r.date });
        }
      }
      if (Array.isArray(jobs?.jobs)) {
        src.push("/api/jobs");
        for (const j of jobs.jobs) {
          out.push({ key: `j:${j.id}`, name: String(j.id), run: j.state === "done" ? `/runs/${j.id}/` : null, cov: null, state: j.state, date: isNum(j.created) ? new Date(j.created * 1000).toISOString().slice(0, 10) : undefined });
        }
      }
      setItems(out);
      setSources(src);
    });
    return () => {
      live = false;
    };
  }, []);
  return { items, sources };
}

function Panel({ title, icon, tag, tagTone, className, children }: { title: string; icon: IconName; tag?: string; tagTone?: "ok" | "warn"; className?: string; children: React.ReactNode }) {
  return (
    <section className={`rv-panel ${className ?? ""}`} aria-label={title}>
      <h3 className="rv-title">
        <Icon name={icon} size={17} />
        {title}
        {tag && <span className={`rv-tag ${tagTone ?? ""}`}>{tag}</span>}
      </h3>
      {children}
    </section>
  );
}

function Line({ k, v, bar, tone }: { k: string; v: string; bar?: number | null; tone?: "ok" | "warn" }) {
  return (
    <div className="rv-line">
      <span>{k}</span>
      <b className={tone}>
        {isNum(bar) && <span className="rv-bar"><i style={{ width: `${Math.max(0, Math.min(1, bar)) * 100}%` }} /></span>}
        {v}
      </b>
    </div>
  );
}

function Check({ ok, label, detail }: { ok: boolean | null; label: string; detail?: string }) {
  return (
    <div className={`rv-check ${ok === true ? "pass" : ok === false ? "fail" : "wait"}`} title={detail}>
      <Icon name={ok === true ? "check" : "warn"} size={16} />
      <span>{label}</span>
      {detail && <small>{detail}</small>}
    </div>
  );
}

function FileBtn({ icon, title, sub, href, primary }: { icon: IconName; title: string; sub: string; href: string | null; primary?: boolean }) {
  const body = (
    <>
      <Icon name={icon} size={20} />
      <span><b>{title}</b><small>{sub}</small></span>
      <Icon name="download" size={18} />
    </>
  );
  return href ? (
    <a className={`rv-file ${primary ? "primary" : ""}`} href={href} download>{body}</a>
  ) : (
    <span className="rv-file off" aria-disabled="true" title="Not available for this run">{body}</span>
  );
}

type CenterView = "replay" | "coverage" | "events";

export default function Review({ run }: { run: Run }) {
  const report = useStore((s) => s.report);
  const extras = useStore((s) => s.extras);
  const base = useStore((s) => s.base);
  const source = useStore((s) => s.source);
  const mode = useStore((s) => s.mode);
  const [view, setView] = useState<CenterView>("replay");
  const [q, setQ] = useState("");
  const { items, sources } = useHistory();
  const bom = useServed(BOM_URL, /pdf/, true);
  const { m, source: mSrc } = trueMetrics(report, extras);
  const acc = m?.accuracy;
  const cov = m?.coverage ?? null;
  const ev = estValues(report);
  const coll = collisionCount(report, run);
  const audit = auditPassed(report, extras);
  const sensors = sensorsUsed(report);
  const c3 = coverage3(report, extras);
  const out = outputPoints(report, extras);
  const ply = plyDownload(base, null);
  const units = report?.unit_time_s ?? ev?.unit_time_s ?? null;

  const checks: { ok: boolean | null; label: string; detail?: string }[] = [
    { ok: audit, label: "Point provenance audit passed", detail: extras.audit ? "audit/audit.json" : audit === null ? "no audit result" : "report.json" },
    { ok: coll === null ? null : coll === 0, label: coll ? `${coll} collision${coll > 1 ? "s" : ""} logged` : "No collisions logged", detail: "report.json collisions" },
    { ok: m ? true : extras.loaded ? false : null, label: m ? "Ground-truth evaluation present" : "Ground-truth evaluation missing", detail: mSrc ?? undefined },
    { ok: sensors ? sensors.length <= 20 : null, label: sensors ? `${sensors.length} perception sensors, limit 20` : "Sensor list missing", detail: "report.json sensors_used" },
  ];
  if (report?.exit_codes && typeof report.exit_codes === "object") {
    const bad = Object.entries(report.exit_codes as Record<string, number>).filter(([, v]) => v !== 0);
    checks.push({ ok: bad.length === 0, label: bad.length ? `Stage failed: ${bad.map(([k]) => k).join(", ")}` : "All pipeline stages exited cleanly", detail: "report.json exit_codes" });
  }
  const ready = checks.every((c) => c.ok === true);

  const current: HistItem = useMemo(
    () => ({ key: "current", name: base ? base.replace(/\/$/, "").split("/").pop() || source : source, object: String(report?.object ?? ""), run: base, cov: c3 }),
    [base, source, report, c3],
  );
  const list = useMemo(() => {
    const others = items.filter((i) => i.run !== base);
    const all = [current, ...others];
    const n = q.trim().toLowerCase();
    return n ? all.filter((i) => `${i.name} ${i.object ?? ""}`.toLowerCase().includes(n)) : all;
  }, [items, current, base, q]);
  const open = (i: HistItem) => {
    if (!i.run || i.run === base) return;
    window.location.href = `${window.location.pathname}?run=${encodeURIComponent(i.run)}#/review`;
  };

  const hc = extras.audit?.checks?.hmac_and_chain;
  const rows = extras.audit?.checks?.rows;

  return (
    <div className="review">
      <div className="rv-top">
        <div className="rv-id"><Icon name="cube" size={18} /><strong>{objectName(report, run)}</strong></div>
        <div><Icon name="clock" size={16} />Simulated <b>{fmtDur(report?.mission_time_s ?? run.duration)}</b></div>
        <div><Icon name="wall" size={16} />Wall clock <b>{fmtDur(report?.wall_clock_s)}</b></div>
        <div className="rv-runid">Run <b>{report?.run_id ?? "n/a"}</b></div>
        <a className="smallbtn rv-new" href="/upload"><Icon name="upload" size={17} />New scan</a>
      </div>
      <SampleNote />

      <div className="rv-grid">
        <div className="rv-left">
          <Panel title="Run history" icon="list" className="rv-hist">
            <label className="rv-search">
              <Icon name="search" size={16} />
              <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search runs" aria-label="Search runs" />
            </label>
            <div className="rv-listhead"><span>Run</span><span>3 mm</span></div>
            <div className="rv-list">
              {list.map((i) => (
                <button key={i.key} className={`rv-run ${i.key === "current" ? "cur" : ""}`} onClick={() => open(i)} aria-current={i.key === "current" ? "true" : undefined} disabled={!i.run && i.key !== "current"} title={i.object || i.name}>
                  <Icon name="play" size={12} />
                  <span>{i.name}{i.key === "current" && <em> this run</em>}</span>
                  <b>{isNum(i.cov) ? fmtPct(i.cov, 2) : i.state ?? "n/a"}</b>
                </button>
              ))}
            </div>
            <p className="rv-src">{sources.length ? `From ${sources.join(" and ")}` : "No run history on this host (featured/index.json not found)."}</p>
          </Panel>
          <Panel title="Run details" icon="sliders" className="rv-details">
            <div className="rv-pad">
              <Line k="Units" v={run.units.map((u) => u.id).join(", ")} />
              <Line k="Stations / captures" v={`${fmtInt(stationCount(report, run))} / ${fmtInt(captureCount(report, run))}`} />
              <Line k="Points received" v={fmtInt(ev?.points_received)} />
              <Line k="Points stored" v={fmtInt(ev?.points_stored)} />
              <Line k="Output points" v={fmtInt(out.v)} />
              <Line k="Quality profile" v={String(report?.quality_profile ?? ev?.quality_profile ?? "n/a")} />
              <Line k="Seed" v={isNum(report?.seed) ? String(report!.seed) : "n/a"} />
            </div>
          </Panel>
        </div>

        <section className="rv-panel rv-center" aria-label="Replay and analysis">
          <div className="rv-tools" role="group" aria-label="Centre view">
            {([["replay", "3D replay", "play"], ["coverage", "Coverage", "chart"], ["events", "Events", "list"]] as [CenterView, string, IconName][]).filter(([k]) => k !== "coverage" || !extras.loaded || hasCurve(extras.curve)).map(([k, l, ic]) => (
              <button key={k} className={`rv-btn ${view === k ? "on" : ""}`} onClick={() => setView(k)} aria-pressed={view === k}>
                <Icon name={ic} size={15} />{l}
              </button>
            ))}
          </div>
          <div className="rv-viewport">
            {view === "replay" && (
              <Suspense fallback={<div className="empty"><p>Loading 3D scene...</p></div>}>
                <Scene run={run} />
              </Suspense>
            )}
            {view === "coverage" && (
              <div className="rv-scroll">
                <CoverageChart curve={extras.curve} height={300} />
              </div>
            )}
            {view === "events" && (
              <div className="rv-scroll">
                <EventList run={run} onSeek={() => setView("replay")} max={400} />
              </div>
            )}
          </div>
          <div className="rv-timeline">
            <Transport run={run} compact />
          </div>
        </section>

        <div className="rv-metrics">
          <Panel title="Final metrics" icon="chart" tag={m ? (mode === "sample" ? "Synthetic" : "Ground truth") : undefined} tagTone={mode === "sample" ? "warn" : "ok"}>
            <div className="rv-pad">
              {m ? (
                <>
                  <Line k="Coverage within 3 mm" v={fmtPct(c3, 2)} bar={c3} />
                  <Line k="Coverage within 100 mm" v={fmtPct(cov?.["100mm"], 2)} bar={cov?.["100mm"]} />
                  <Line k="Of observable surface, 3 mm" v={fmtPct(m?.observable?.coverage_3mm_over_observable, 2)} />
                  <Line k="RMS error, points within 100 mm" v={fmtMm(acc?.rms_0_100mm_mm)} />
                  <Line k="Points beyond 100 mm" v={fmtInt(acc?.points_gt_100mm_total)} />
                  <Line k="Collisions" v={coll === null ? "n/a" : String(coll)} tone={coll ? "warn" : "ok"} />
                </>
              ) : (
                <p className="na">{extras.loaded ? "Evaluation not available for this run." : "Loading..."}</p>
              )}
            </div>
          </Panel>
          <Panel title="Readiness" icon="shield" tag={ready ? "Ready" : "Hold"} tagTone={ready ? "ok" : "warn"}>
            <div className="rv-pad">
              {checks.map((c) => <Check key={c.label} {...c} />)}
            </div>
          </Panel>
          <Panel title="Boundary audit" icon="shield" tag={extras.audit ? (extras.audit.passed ? "Passed" : "Failed") : undefined} tagTone={extras.audit?.passed ? "ok" : "warn"}>
            <div className="rv-pad">
              {extras.audit ? (
                <>
                  <Line k="Packets, signatures and chain" v={`${fmtInt(hc?.packets)}, ${fmtInt((hc?.n_hmac_failures ?? 0) + (hc?.n_chain_breaks ?? 0))} faults`} tone={hc?.ok ? "ok" : "warn"} />
                  <Line k="Output rows re-projected" v={fmtInt(rows?.rows_checked)} />
                  <Line k="Rows without provenance" v={fmtInt(rows?.rows_without_provenance)} tone={rows?.rows_without_provenance ? "warn" : "ok"} />
                  <Line k="Largest difference" v={isNum(rows?.max_error_m) ? `${(rows.max_error_m * 1000).toFixed(4)} mm` : "n/a"} />
                </>
              ) : (
                <AuditDetails audit={null} reportPass={auditPassed(report, { ...extras, audit: null })} />
              )}
            </div>
          </Panel>
        </div>

        <Panel title="Deliverables" icon="download" className="rv-downloads">
          <div className="rv-files">
            <FileBtn icon="cube" title={ply?.full ? "Point cloud PLY" : "Preview PLY"} sub={ply?.full ? "Full output" : "Served preview"} href={ply?.href ?? null} primary />
            <FileBtn icon="file" title="Run report" sub="report.json" href={base ? base + "report.json" : null} />
            <FileBtn icon="chart" title="Metrics" sub="eval/metrics.json" href={base && extras.metrics ? base + "eval/metrics.json" : null} />
            <FileBtn icon="sliders" title="Sensor specs" sub="specs.json" href="./specs.json" />
            <FileBtn icon="file" title="BOM" sub={bom ? "PDF with write-up" : "Not on this host"} href={bom ? BOM_URL : null} />
          </div>
        </Panel>
      </div>

      <Panel title="Analysis" icon="layers" className="rv-analysis">
        <div className="rv-foot">
          <div>
            <h4 className="rv-sub">Point error</h4>
            <Line k="Median" v={fmtMm(acc?.median_mm)} />
            <Line k="95th percentile" v={fmtMm(acc?.p95_mm)} />
            <Line k="99th percentile" v={fmtMm(acc?.p99_mm)} />
            <Line k="Points within 3 mm" v={fmtInt(acc?.points_within_3mm)} />
          </div>
          <div>
            <h4 className="rv-sub">Coverage by tolerance</h4>
            {cov ? (["1mm", "2mm", "5mm", "10mm"] as const).map((k) => <Line key={k} k={`Within ${k.replace("mm", " mm")}`} v={fmtPct(cov[k], 1)} bar={cov[k]} />) : <p className="na">Not available</p>}
          </div>
          <div>
            <h4 className="rv-sub">Point pipeline</h4>
            <Line k="Received from scanners" v={fmtInt(ev?.points_received)} />
            <Line k="Kept after best-view filter" v={fmtInt(ev?.export?.after_keep_best ?? extras.exportStats?.after_keep_best)} />
            <Line k="Written to the PLY" v={fmtInt(out.v)} />
            <Line k="Packets contributing" v={fmtInt(ev?.export?.n_packets_contributing ?? extras.exportStats?.n_packets_contributing)} />
          </div>
          <div>
            <h4 className="rv-sub">Time per unit (simulated)</h4>
            {units && typeof units === "object" ? (
              Object.entries(units as Record<string, number>).map(([u, t]) => <Line key={u} k={u} v={fmtDur(t)} />)
            ) : (
              run.units.map((u) => <Line key={u.id} k={u.id} v={fmtDur(run.unitTime[u.id])} />)
            )}
          </div>
        </div>
      </Panel>
    </div>
  );
}

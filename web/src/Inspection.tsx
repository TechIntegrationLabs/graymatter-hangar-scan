import { Suspense, lazy, useEffect, useMemo, useState } from "react";
import { isNum, unitType, type UnitType } from "./derive";
import { Icon } from "./Icons";
import type { Run } from "./model";
import { useStore } from "./store";

const Studio = lazy(() => import("./Studio"));

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Any = any;

/** web/public/specs.json, written by tools/hosting/export_specs.py from config/sensors.yaml and platforms.yaml. */
function useSpecs(): Any | null {
  const [s, setS] = useState<Any | null>(null);
  useEffect(() => {
    let live = true;
    fetch("./specs.json")
      .then((r) => (r.ok ? r.json() : null))
      .then((j) => live && setS(j))
      .catch(() => live && setS(null));
    return () => {
      live = false;
    };
  }, []);
  return s;
}

type View = UnitType | "scanner";
const TYPES: { k: View; label: string; tab: string }[] = [
  { k: "crane", label: "Crane scanner cluster", tab: "Crane cluster" },
  { k: "fixed", label: "Catwalk scanner", tab: "Catwalk scanner" },
  { k: "high", label: "High rover", tab: "High rover" },
  { k: "low", label: "Low rover", tab: "Low rover" },
  { k: "scanner", label: "Scanner head", tab: "Scanner head" },
];
const inView = (u: Run["units"][number], v: View) => v === "scanner" || unitType(u) === v;

const CRITERION_MM = 3;
const mrad = (rad: number) => `${(rad * 1000).toFixed(2)} mrad`;

function Plan({ run, type }: { run: Run; type: View }) {
  const cloud = useStore((s) => s.cloud);
  const ids = new Set(run.units.filter((u) => inView(u, type)).map((u) => u.id));
  const mine = run.stations.filter((s) => ids.has(s.unit));
  const others = run.stations.filter((s) => !ids.has(s.unit));
  const box = useMemo(() => {
    if (!cloud || !cloud.n) return null;
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
    const step = Math.max(1, Math.floor(cloud.n / 20000));
    for (let i = 0; i < cloud.n; i += step) {
      const x = cloud.pos[i * 3], y = cloud.pos[i * 3 + 1];
      if (x < x0) x0 = x;
      if (x > x1) x1 = x;
      if (y < y0) y0 = y;
      if (y > y1) y1 = y;
    }
    return { x0, x1, y0, y1 };
  }, [cloud]);
  return (
    <figure className="plan" aria-label="Station plan">
      <svg viewBox="-41 -37 82 74" role="img" aria-label={`${mine.length} stations of this unit type in this run`}>
        <g transform="scale(1,-1)">
          <rect x={-40} y={-36} width={80} height={72} className="pl-hangar" />
          {Array.from({ length: 9 }, (_, i) => -32 + i * 8).map((x) => <line key={`x${x}`} x1={x} x2={x} y1={-36} y2={36} className="pl-grid" />)}
          {Array.from({ length: 8 }, (_, i) => -28 + i * 8).map((y) => <line key={`y${y}`} y1={y} y2={y} x1={-40} x2={40} className="pl-grid" />)}
          {box && <rect x={box.x0} y={box.y0} width={Math.max(box.x1 - box.x0, 0.6)} height={Math.max(box.y1 - box.y0, 0.6)} className="pl-obj" />}
          {others.map((s, i) => <circle key={`o${i}`} cx={s.pos[0]} cy={s.pos[1]} r={0.55} className="pl-other" />)}
          {mine.map((s, i) => <circle key={`m${i}`} cx={s.pos[0]} cy={s.pos[1]} r={type === "crane" ? 1.0 : 0.85} className="pl-mine" />)}
        </g>
      </svg>
      <figcaption>
        <b>{mine.length}</b> {mine.length === 1 ? "station" : "stations"} {type === "scanner" ? "of all units" : "of this unit type"} in this run
        {box && <span>, object outline from the measured cloud</span>}
      </figcaption>
    </figure>
  );
}

export default function Inspection({ run }: { run: Run }) {
  const specs = useSpecs();
  const present = useMemo(() => new Set(run.units.map((u) => unitType(u))), [run]);
  const [type, setType] = useState<View>(() => (["crane", "high", "low", "fixed"] as View[]).find((k) => present.has(k as UnitType)) ?? "scanner");
  const [range, setRange] = useState(10);
  const units = run.units.filter((u) => inView(u, type));
  const heads = type === "crane" ? Math.max(units[0]?.sensors.length ?? 3, 1) : 1;
  const pinned = type === "crane" || type === "fixed" || type === "scanner"; // optical centre is the unit pose, no mast
  const mastZ = pinned ? 0 : units[0]?.mastZ ?? (specs?.rover?.mounts?.find((m: Any) => m.name === type)?.height_m ?? (type === "high" ? 1.6 : 0.65));
  const scanner = type === "crane" ? specs?.scanners?.RTC700 : specs?.scanners?.RTC500;
  const rover = specs?.rover;
  const crane = specs?.crane;
  const catwalk = specs?.catwalk;

  // angular steps this unit type used in this run (5th value of each capture window in the replay)
  const steps = useMemo(() => {
    const ids = new Set(units.map((u) => u.id));
    const cnt = new Map<number, number>();
    for (const c of run.captures) if (ids.has(c.unit) && isNum(c.step)) cnt.set(c.step!, (cnt.get(c.step!) ?? 0) + 1);
    return [...cnt.entries()].sort((a, b) => b[1] - a[1]);
  }, [run, units]);
  const fromRun = steps.length > 0;
  const mainStep: number | null = fromRun ? steps[0][0] : isNum(scanner?.finest_step_rad) ? scanner.finest_step_rad : null;
  const spacing = mainStep ? range * mainStep * 1000 : null;
  const ok = spacing !== null && spacing <= CRITERION_MM;
  const reach = mainStep ? CRITERION_MM / 1000 / mainStep : null;

  const heights = run.stations.filter((s) => units.some((u) => u.id === s.unit)).map((s) => s.height);
  const hTxt = heights.length ? (pinned ? `${Math.min(...heights).toFixed(1)} to ${Math.max(...heights).toFixed(1)} m` : `${mastZ.toFixed(2)} m`) : type === "crane" ? "n/a" : `${mastZ.toFixed(2)} m`;

  const title = TYPES.find((t) => t.k === type)!.label;
  const product = type === "scanner" ? "Leica RTC500 on the rovers and catwalks, RTC700 on the crane" : type === "fixed" ? `${units.length} x ${scanner?.product?.split(" (")[0]?.replace(" terrestrial laser scanner", "") ?? "Leica RTC500"} on catwalk posts` : type === "crane" ? `${heads} x ${scanner?.product?.split(" (")[0] ?? "Leica RTC700"}` : `${rover?.product?.split(" (")[0] ?? "AgileX Ranger Mini 3.0"} with ${scanner?.product?.replace(" terrestrial laser scanner", "") ?? "Leica RTC500"}`;
  const rows: [string, string][] = [];
  if (type === "scanner") {
    const a = specs?.scanners?.RTC500, b = specs?.scanners?.RTC700;
    const both = (f: (x: Any) => string) => (a || b ? `${a ? f(a) : "n/a"} / ${b ? f(b) : "n/a"}` : "n/a");
    rows.push(["Model (RTC500 / RTC700)", "datasheet envelope 120 x 240 x 230 mm"]);
    rows.push(["Optical centre above mount", "145 mm"]);
    rows.push(["Range", both((x) => `${x.range_min_m} to ${x.range_max_m} m`)]);
    rows.push(["Field of view", both((x) => `${x.fov_h_deg} x ${x.fov_v_deg} deg`)]);
    rows.push(["Finest angular step", both((x) => (isNum(x.finest_step_rad) ? mrad(x.finest_step_rad) : "n/a"))]);
    rows.push(["Measurement rate", both((x) => (isNum(x.points_per_s) ? `${(x.points_per_s / 1e6).toFixed(1)} M pts/s` : "n/a"))]);
    rows.push(["Range noise", both((x) => x.range_noise ?? "n/a")]);
    rows.push(["Scan heights in this run", hTxt]);
  } else if (type === "fixed") {
    rows.push(["Units in this run", `${units.length}${units.length ? ` (${units.map((u) => u.id).join(", ")})` : ""}`]);
    rows.push(["Optical centre above deck", isNum(catwalk?.post_height_m) ? `${catwalk.post_height_m.toFixed(2)} m` : "n/a"]);
    rows.push(["Scan heights in this run", hTxt]);
    rows.push(["Range", scanner ? `${scanner.range_min_m} to ${scanner.range_max_m} m` : "n/a"]);
    rows.push(["Finest angular step", scanner?.finest_step_rad ? `${mrad(scanner.finest_step_rad)} (${(scanner.finest_step_rad * 1e4).toFixed(1)} mm at 10 m)` : "n/a"]);
    rows.push(["Angular accuracy", scanner?.angular_accuracy_arcsec ? `${scanner.angular_accuracy_arcsec} arcsec` : "n/a"]);
    rows.push(["Range noise", scanner?.range_noise ?? "n/a"]);
    rows.push(["Power", "Mains powered, no battery"]);
  } else if (type === "crane") {
    rows.push(["Scan height in this run", hTxt]);
    rows.push(["Scanners on the hook", units[0] ? `${units[0].sensors.length} (${units[0].sensors.join(", ")})` : "n/a"]);
    rows.push(["Range", scanner ? `${scanner.range_min_m} to ${scanner.range_max_m} m` : "n/a"]);
    rows.push(["Finest angular step", scanner?.finest_step_rad ? `${mrad(scanner.finest_step_rad)} (${(scanner.finest_step_rad * 1e4).toFixed(1)} mm at 10 m)` : "n/a"]);
    rows.push(["Angular accuracy", scanner?.angular_accuracy_arcsec ? `${scanner.angular_accuracy_arcsec} arcsec` : "n/a"]);
    rows.push(["Range noise", scanner?.range_noise ?? "n/a"]);
    rows.push(["Bridge, trolley, hoist speed", crane ? `${crane.bridge_speed_mps}, ${crane.trolley_speed_mps}, ${crane.hoist_speed_mps} m/s (assumed)` : "n/a"]);
    rows.push(["Power", scanner?.battery ?? "n/a"]);
  } else {
    rows.push(["Scanner optical centre", hTxt]);
    rows.push(["Range", scanner ? `${scanner.range_min_m} to ${scanner.range_max_m} m` : "n/a"]);
    rows.push(["Finest angular step", scanner?.finest_step_rad ? `${mrad(scanner.finest_step_rad)} (${(scanner.finest_step_rad * 1e4).toFixed(1)} mm at 10 m)` : "n/a"]);
    rows.push(["Angular accuracy", scanner?.angular_accuracy_arcsec ? `${scanner.angular_accuracy_arcsec} arcsec` : "n/a"]);
    rows.push(["Rover top speed, payload", rover ? `${rover.max_speed_mps} m/s, ${rover.payload_kg} kg` : "n/a"]);
    rows.push(["Rover runtime, charge", rover ? `${rover.runtime_h} h, ${rover.charge_h} h` : "n/a"]);
    rows.push(["Scanner battery", scanner ? `${scanner.battery}, ${scanner.runtime_h} h` : "n/a"]);
  }

  // sampling diagram geometry
  const spread = spacing ? Math.min(46, 6 + spacing * 9) : 20;

  return (
    <div className="inspection">
      <section className="studio" aria-label={`${title}, 3D model`}>
        <Suspense fallback={<div className="empty"><p>Loading model...</p></div>}>
          <Studio key={type} type={type} heads={heads} mastZ={mastZ} />
        </Suspense>
        <div className="intro">
          <h1>{title}</h1>
          <p>{product}</p>
          <div className="unit-tabs seg light" role="tablist" aria-label="Unit type">
            {TYPES.filter((t) => t.k !== "fixed" || present.has("fixed")).map((t) => (
              <button key={t.k} role="tab" aria-selected={type === t.k} className={type === t.k ? "on" : ""} onClick={(e) => { setType(t.k); e.currentTarget.scrollIntoView({ block: "nearest", inline: "nearest" }); }}>
                {t.tab}
                {t.k !== "scanner" && !present.has(t.k) && <small> not in this run</small>}
              </button>
            ))}
          </div>
          <span className="chip">{type === "fixed" ? "Scanner from datasheet dimensions, deck and post illustrative" : type === "crane" || type === "scanner" ? "Scanner model from datasheet dimensions" : "Rover from the manufacturer URDF, scanner from datasheet dimensions"}</span>
        </div>
        <Plan run={run} type={type} />
      </section>

      <aside className="spec" aria-label="Specifications">
        <div>
          <h2>Specifications</h2>
          <div className="specrows">
            {rows.map(([k, v]) => (
              <div className="specrow" key={k}><span>{k}</span><b>{v}</b></div>
            ))}
          </div>
        </div>

        <div className="sample">
          <h2>Sampling at distance</h2>
          <svg viewBox="0 0 320 96" aria-hidden="true">
            <rect x="14" y="30" width="26" height="22" rx="3" className="sd-scan" />
            <path d="M27 52v8M27 60l-10 26M27 60l10 26M27 60v26" className="sd-leg" />
            <line x1="6" x2="56" y1="88" y2="88" className="sd-leg" />
            <path d={`M40 41L296 ${48 - spread / 2}M40 41L296 ${48 + spread / 2}`} className={`sd-beam ${ok ? "" : "warn"}`} />
            <line x1="40" x2="296" y1="41" y2="48" className="sd-mid" />
            <circle cx="296" cy={48 - spread / 2} r="4" className={`sd-pt ${ok ? "" : "warn"}`} />
            <circle cx="296" cy={48 + spread / 2} r="4" className={`sd-pt ${ok ? "" : "warn"}`} />
            <path d={`M310 ${48 - spread / 2}v${spread}M306 ${48 - spread / 2 + 4}l4-4 4 4M306 ${48 + spread / 2 - 4}l4 4 4-4`} className="sd-dim" />
          </svg>
          <div className="pitch">
            <b>At {range.toFixed(range < 10 ? 1 : 0)} m</b>
            <div>
              <strong className={ok ? "ok" : "warn"}>{spacing ? `${spacing.toFixed(2)} mm` : "n/a"}</strong>
              <small>point spacing</small>
            </div>
            <span className={ok ? "ok" : "warn"}>{ok ? "Within the 3 mm criterion" : "Over the 3 mm criterion"}</span>
          </div>
          <input type="range" min={1} max={40} step={0.5} value={range} onChange={(e) => setRange(Number(e.target.value))} aria-label="Distance from the scanner in metres" />
          <p className="formula">
            Spacing = distance x angular step{mainStep ? ` (${mrad(mainStep)}${fromRun ? ", the step this unit used most in this run" : ", datasheet finest step"})` : ""}.
            {reach ? ` Stays within 3 mm out to ${reach.toFixed(1)} m.` : ""}
          </p>
          {fromRun && steps.length > 1 && (
            <ul className="steps" aria-label="Angular steps used in this run">
              {steps.slice(0, 5).map(([st, n]) => (
                <li key={st}><b>{mrad(st)}</b><span>{n} {n === 1 ? "capture" : "captures"}</span><em>3 mm out to {(CRITERION_MM / 1000 / st).toFixed(1)} m</em></li>
              ))}
            </ul>
          )}
        </div>

        <div className="specfoot">
          {scanner?.datasheet ? (
            <a href={scanner.datasheet} target="_blank" rel="noreferrer noopener">Scanner datasheet <Icon name="external" size={16} /></a>
          ) : <span className="na">Datasheet link not available</span>}
          {(type === "high" || type === "low") && rover?.datasheet && (
            <a href={rover.datasheet} target="_blank" rel="noreferrer noopener">Rover datasheet <Icon name="external" size={16} /></a>
          )}
          <a href="./specs.json" target="_blank" rel="noreferrer">Sensor config</a>
        </div>
      </aside>
    </div>
  );
}

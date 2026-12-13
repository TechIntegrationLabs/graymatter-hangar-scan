import { useMemo } from "react";
import { fmtDur, lanes as buildLanes, phases as buildPhases, plyDownload } from "./derive";
import { Icon } from "./Icons";
import type { Run } from "./model";
import { SPEEDS, useStore } from "./store";

/**
 * Bottom transport: play, speed, a timeline with mission phases as bands and one activity lane per unit
 * (travel, captures, survey target scans, all from the replay), the time readout and the PLY download.
 */
export default function Transport({ run, compact = false }: { run: Run; compact?: boolean }) {
  const playing = useStore((s) => s.playing);
  const speed = useStore((s) => s.speed);
  const uiTime = useStore((s) => s.uiTime);
  const base = useStore((s) => s.base);
  const { setPlaying, setSpeed, seek } = useStore.getState();
  const phases = useMemo(() => buildPhases(run), [run]);
  const lanes = useMemo(() => buildLanes(run), [run]);
  const D = Math.max(run.duration, 1e-6);
  const pct = (t: number) => `${Math.min(100, Math.max(0, (t / D) * 100))}%`;
  const w = (a: number, b: number) => `${Math.max(((b - a) / D) * 100, 0.12)}%`;
  const cur = phases.findIndex((p) => uiTime >= p.t0 && uiTime < p.t1);
  const ticks = useMemo(() => Array.from({ length: 6 }, (_, i) => (run.duration * i) / 5), [run]);
  const dl = plyDownload(base, null);
  const laneH = Math.max(6, Math.min(12, 44 / Math.max(lanes.length, 1)));

  return (
    <div className={`transport ${compact ? "compact" : ""}`} role="group" aria-label="Playback">
      <button className="play" onClick={() => setPlaying(!playing)} aria-label={playing ? "Pause" : "Play"}>
        <Icon name={playing ? "pause" : "play"} size={22} />
      </button>
      <label className="speed">
        <span className="sr">Playback speed</span>
        <select value={speed} onChange={(e) => setSpeed(Number(e.target.value))} aria-label="Playback speed">
          {SPEEDS.map((s) => (
            <option key={s} value={s}>{s}x</option>
          ))}
        </select>
      </label>
      <div className="tracks">
        <div className="phases" role="group" aria-label="Mission phases">
          {phases.map((p, i) => (
            <button key={p.key + i} className={i === cur ? "on" : ""} style={{ left: pct(p.t0), width: w(p.t0, p.t1) }} onClick={() => seek(p.t0)} title={`${p.label}: ${fmtDur(p.t0)} to ${fmtDur(p.t1)}`} aria-label={`${p.label} phase, ${fmtDur(p.t0)} to ${fmtDur(p.t1)}`}>
              <span>{p.label}</span>
            </button>
          ))}
        </div>
        <div className="lanes" style={{ height: lanes.length * (laneH + 3) + 4 }}>
          {lanes.map((l, i) => (
            <div className="lane" key={l.unit} style={{ top: 2 + i * (laneH + 3), height: laneH }}>
              <span className="lane-id" style={{ color: l.color }}>{l.unit}</span>
              {l.moves.map((m, k) => (
                <i key={`m${k}`} className="mv" style={{ left: pct(m[0]), width: w(m[0], m[1]), background: l.color }} />
              ))}
              {l.scans.map((m, k) => (
                <i key={`s${k}`} className="sc" style={{ left: pct(m[0]), width: w(m[0], m[1]) }} />
              ))}
              {l.captures.map((c, k) => (
                <i key={`c${k}`} className={`cp ${c.purpose ?? ""}`} style={{ left: pct(c.t0), width: w(c.t0, c.t1), background: l.color }} />
              ))}
            </div>
          ))}
          <b className="head" style={{ left: pct(uiTime) }} aria-hidden="true" />
          <input type="range" min={0} max={run.duration} step={Math.max(run.duration / 5000, 0.01)} value={uiTime} onChange={(e) => seek(parseFloat(e.target.value))} aria-label="Timeline scrubber" />
        </div>
        <div className="ticks" aria-hidden="true">
          {ticks.map((t, i) => (
            <span key={i}>{fmtDur(t)}</span>
          ))}
        </div>
      </div>
      <div className="readout" aria-label="Mission clock">
        <b>{fmtDur(uiTime)}</b>
        <small>of {fmtDur(run.duration)} simulated</small>
      </div>
      {dl && !compact && (
        <a className="accent dl" href={dl.href} download title={dl.full ? "Full output point cloud" : "Preview point cloud served with this run"}>
          <Icon name="download" size={20} />
          <span>{dl.label}</span>
        </a>
      )}
    </div>
  );
}

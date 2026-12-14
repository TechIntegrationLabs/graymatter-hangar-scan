import { useLayoutEffect, useRef } from "react";
import { layout, useOverlay } from "./capture";
import { Logo } from "./Icons";

/** The visible part of the view's 3D stage, so the caption sits over the scene and clear of rails and the transport bar. */
function anchorBox(): { left: number; right: number; bottom: number } {
  const W = window.innerWidth, H = window.innerHeight;
  const el = document.querySelector<HTMLElement>(".main .viewport, .main .studio");
  if (!el) return { left: 0, right: 0, bottom: 34 };
  const r = el.getBoundingClientRect();
  const bottom = Math.min(r.bottom, H);
  if (bottom - Math.max(r.top, 0) < 240) return { left: 0, right: 0, bottom: 34 };
  // keep clear of controls along the stage's bottom edge (Evidence view buttons and point-count note)
  const edge = Array.from(el.querySelectorAll<HTMLElement>(".views, .footnote")).some((e) => e.offsetParent !== null);
  // and clear of the Inspection station plan in the stage's bottom-left corner
  let left = Math.max(r.left, 0);
  for (const p of Array.from(el.querySelectorAll<HTMLElement>(".plan"))) if (p.offsetParent !== null) left = Math.max(left, p.getBoundingClientRect().right + 16);
  return { left, right: Math.max(W - r.right, 0), bottom: H - bottom + (edge ? 72 : 26) };
}

/** Caption bar and title/end cards for the demo video (`?capture=1` only). All text comes from the capture script. */
export default function CaptureOverlay() {
  const { caption, card } = useOverlay();
  const bar = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const place = () => {
      const b = bar.current;
      if (!b) return;
      const a = anchorBox();
      b.style.left = `${a.left}px`;
      b.style.right = `${a.right}px`;
      b.style.bottom = `${a.bottom}px`;
      b.style.maxWidth = `min(1240px, ${Math.max(window.innerWidth - a.left - a.right - 80, 320)}px)`;
    };
    layout.fn = place;
    place();
    return () => {
      if (layout.fn === place) layout.fn = null;
    };
  });
  return (
    <>
      {card && (
        <div className={`cap-card ${card.kind}`} role="presentation">
          <div className="cap-card-in">
            <div className="cap-brand">
              <Logo size={card.kind === "title" ? 96 : 64} />
              <span>{card.title}</span>
            </div>
            {card.sub && <p className="cap-sub">{card.sub}</p>}
            {card.rows && card.rows.length > 0 && (
              <div className="cap-rows">
                {card.rows.map((r) => (
                  <div className="cap-row" key={r.label}>
                    <strong>{r.value}</strong>
                    <small>{r.label}</small>
                  </div>
                ))}
              </div>
            )}
            {card.foot && <p className="cap-foot">{card.foot}</p>}
            {card.tag && <span className="cap-tag">{card.tag}</span>}
          </div>
        </div>
      )}
      {caption && !card && (
        <div className="cap-bar" role="status" ref={bar}>
          <i aria-hidden="true" />
          <span>{caption}</span>
        </div>
      )}
    </>
  );
}

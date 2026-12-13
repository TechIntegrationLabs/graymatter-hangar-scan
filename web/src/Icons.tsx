// Stroke icons, 24 x 24, currentColor.
const P: Record<string, string> = {
  play: "M8 5.5v13l10.5-6.5z",
  pause: "M7.5 5.5v13M16.5 5.5v13",
  home: "M3.5 11 12 4l8.5 7M6 9.5V20h12V9.5",
  top: "M4 4h16v16H4zM4 12h16M12 4v16",
  follow: "M12 3v4M12 17v4M3 12h4M17 12h4M12 8.5a3.5 3.5 0 1 1 0 7 3.5 3.5 0 0 1 0-7z",
  hangar: "M3 20V10l9-5 9 5v10M7 20v-7h10v7",
  palette: "M12 3a9 9 0 1 0 0 18c1.2 0 1.6-.9 1.2-1.8-.6-1.3.3-2.7 1.8-2.7H17a4 4 0 0 0 4-4C21 7 17 3 12 3zM7.5 12.5h0M9.5 8h0M14.5 8h0",
  layers: "m12 4 9 4.5-9 4.5-9-4.5zM3 13l9 4.5 9-4.5M3 17.5 12 22l9-4.5",
  points: "M5 7h0M9 5h0M14 6h0M18 9h0M7 12h0M12 11h0M17 14h0M6 17h0M11 16h0M15 19h0",
  clock: "M12 3a9 9 0 1 1 0 18 9 9 0 0 1 0-18zM12 7v5l3.5 2",
  wall: "M4 5h16v12H4zM8 21h8M12 17v4",
  station: "M12 3a4 4 0 1 1 0 8 4 4 0 0 1 0-8zM12 11v6M7 21l5-4 5 4",
  scanner: "M8 3h8v8H8zM10 11v3h4v-3M6 21l6-7 6 7M12 6.5h0",
  warn: "M12 3 2.5 20h19zM12 9.5v5M12 17.5h0",
  check: "m4.5 12.5 4.5 4.5 10.5-10.5",
  download: "M12 4v11M7 10.5l5 5 5-5M5 20h14",
  file: "M6 3h8l4 4v14H6zM14 3v4h4M9 12h6M9 16h6",
  chart: "M4 20V4M4 20h16M8 16v-5M12 16V8M16 16v-3",
  shield: "M12 3 4.5 6v6c0 4.5 3.2 7.8 7.5 9 4.3-1.2 7.5-4.5 7.5-9V6zM8.5 12l2.5 2.5 4.5-4.5",
  list: "M8 6h12M8 12h12M8 18h12M4 6h0M4 12h0M4 18h0",
  external: "M14 4h6v6M20 4l-9 9M18 14v6H4V6h6",
  sliders: "M4 7h10M18 7h2M4 17h4M12 17h8M14 5v4M8 15v4",
  upload: "M12 20V9M7 13.5l5-5 5 5M5 4h14",
  cube: "m12 3 8 4.5v9L12 21l-8-4.5v-9zM12 12l8-4.5M12 12 4 7.5M12 12v9",
  search: "M10.5 4a6.5 6.5 0 1 1 0 13 6.5 6.5 0 0 1 0-13zM15.5 15.5 20 20",
  close: "M6 6l12 12M18 6 6 18",
  route: "M6 19a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM18 9a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM8 17h6a3 3 0 0 0 0-6h-4a3 3 0 0 1 0-6h6",
  target: "M12 3a9 9 0 1 1 0 18 9 9 0 0 1 0-18zM12 8a4 4 0 1 1 0 8 4 4 0 0 1 0-8z",
};
export type IconName = keyof typeof P;

export function Icon({ name, size = 20, title }: { name: IconName; size?: number; title?: string }) {
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden={title ? undefined : true} role={title ? "img" : undefined}>
      {title && <title>{title}</title>}
      <path d={P[name]} />
    </svg>
  );
}

/** The HangarScan mark: three nested hangar arches. */
export function Logo({ size = 44 }: { size?: number }) {
  return (
    <svg viewBox="0 0 64 44" width={size} height={(size * 44) / 64} fill="none" stroke="#7ef5c9" strokeWidth={3.2} strokeLinejoin="round" aria-hidden="true">
      <path d="M2 42V19L32 3l30 16v23M10 42V24L32 12l22 12v18M18 42V29l14-8 14 8v13" />
    </svg>
  );
}

// Small PLY reader: binary little endian (float x,y,z + optional uchar sensor_id) and ascii.
export interface Cloud {
  n: number;
  pos: Float32Array;
  sensor: Uint8Array;
  zmin: number;
  zmax: number;
  sensors: number[];
}

const SIZES: Record<string, number> = {
  char: 1, int8: 1, uchar: 1, uint8: 1,
  short: 2, int16: 2, ushort: 2, uint16: 2,
  int: 4, int32: 4, uint: 4, uint32: 4,
  float: 4, float32: 4, double: 8, float64: 8,
};

function readScalar(dv: DataView, off: number, type: string): number {
  switch (type) {
    case "char": case "int8": return dv.getInt8(off);
    case "uchar": case "uint8": return dv.getUint8(off);
    case "short": case "int16": return dv.getInt16(off, true);
    case "ushort": case "uint16": return dv.getUint16(off, true);
    case "int": case "int32": return dv.getInt32(off, true);
    case "uint": case "uint32": return dv.getUint32(off, true);
    case "double": case "float64": return dv.getFloat64(off, true);
    default: return dv.getFloat32(off, true);
  }
}

export function parsePly(buf: ArrayBuffer): Cloud {
  const head = new Uint8Array(buf, 0, Math.min(buf.byteLength, 8192));
  let text = "";
  for (let i = 0; i < head.length; i++) text += String.fromCharCode(head[i]);
  const endIdx = text.indexOf("end_header");
  if (!text.startsWith("ply") || endIdx < 0) throw new Error("Not a PLY file");
  let dataStart = endIdx + "end_header".length;
  if (text[dataStart] === "\r") dataStart++;
  if (text[dataStart] === "\n") dataStart++;
  const lines = text.slice(0, endIdx).split(/\r?\n/);
  let format = "binary_little_endian";
  let nVert = 0;
  let inVertex = false;
  const props: { name: string; type: string }[] = [];
  for (const ln of lines) {
    const w = ln.trim().split(/\s+/);
    if (w[0] === "format") format = w[1];
    else if (w[0] === "element") {
      inVertex = w[1] === "vertex";
      if (inVertex) nVert = parseInt(w[2], 10);
    } else if (w[0] === "property" && inVertex && w[1] !== "list") props.push({ type: w[1], name: w[2] });
  }
  const ix = props.findIndex((p) => p.name === "x");
  const iy = props.findIndex((p) => p.name === "y");
  const iz = props.findIndex((p) => p.name === "z");
  if (ix < 0 || iy < 0 || iz < 0) throw new Error("PLY has no x/y/z");
  let isid = props.findIndex((p) => p.name === "sensor_id");
  if (isid < 0) isid = props.findIndex((p) => p.name === "sensor");

  const pos = new Float32Array(nVert * 3);
  const sensor = new Uint8Array(nVert);
  if (format === "ascii") {
    const body = new TextDecoder().decode(new Uint8Array(buf, dataStart)).split(/\r?\n/);
    for (let i = 0; i < nVert; i++) {
      const w = (body[i] ?? "").trim().split(/\s+/);
      pos[i * 3] = parseFloat(w[ix]);
      pos[i * 3 + 1] = parseFloat(w[iy]);
      pos[i * 3 + 2] = parseFloat(w[iz]);
      if (isid >= 0) sensor[i] = parseInt(w[isid], 10) || 0;
    }
  } else if (format === "binary_little_endian") {
    const offs: number[] = [];
    let stride = 0;
    for (const p of props) {
      offs.push(stride);
      stride += SIZES[p.type] ?? 4;
    }
    const avail = Math.floor((buf.byteLength - dataStart) / stride);
    const n = Math.min(nVert, avail);
    const dv = new DataView(buf, dataStart);
    const fast = props[ix].type.startsWith("float") && props[ix].type !== "float64" &&
      props[iy].type.startsWith("float") && props[iz].type.startsWith("float") && !props[ix].type.includes("64");
    for (let i = 0; i < n; i++) {
      const b = i * stride;
      if (fast) {
        pos[i * 3] = dv.getFloat32(b + offs[ix], true);
        pos[i * 3 + 1] = dv.getFloat32(b + offs[iy], true);
        pos[i * 3 + 2] = dv.getFloat32(b + offs[iz], true);
      } else {
        pos[i * 3] = readScalar(dv, b + offs[ix], props[ix].type);
        pos[i * 3 + 1] = readScalar(dv, b + offs[iy], props[iy].type);
        pos[i * 3 + 2] = readScalar(dv, b + offs[iz], props[iz].type);
      }
      if (isid >= 0) sensor[i] = readScalar(dv, b + offs[isid], props[isid].type) & 255;
    }
    nVert = n;
  } else {
    throw new Error(`Unsupported PLY format ${format}`);
  }
  let zmin = Infinity;
  let zmax = -Infinity;
  const seen = new Set<number>();
  for (let i = 0; i < nVert; i++) {
    const z = pos[i * 3 + 2];
    if (z < zmin) zmin = z;
    if (z > zmax) zmax = z;
    seen.add(sensor[i]);
  }
  if (!isFinite(zmin)) zmin = zmax = 0;
  return { n: nVert, pos: pos.subarray(0, nVert * 3), sensor: sensor.subarray(0, nVert), zmin, zmax, sensors: [...seen].sort((a, b) => a - b) };
}

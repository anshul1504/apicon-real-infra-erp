// Item-based fields on a material request line: what is asked depends on the item picked. Steel items read their size
// from the item name (ISA 50X50X6, SHS PIPE 40X40X2.6, Ms plate 1250x6300x10, TMT 16mm, ISMB 300…), get a standard
// length, and the weight works itself out from length × pieces (IS 808 tables for beams / channels, IS 1786 for TMT).

export type Dim = { key: string; label: string; options?: number[] };
export type Shape = { key: string; label: string; dims: Dim[]; perM?: (d: Record<string, number>, density: number) => number; plate?: boolean; table?: Record<number, number> };

// IS 808 nominal mass, kg/m.
export const ISMB: Record<number, number> = { 75: 6.1, 100: 11.5, 125: 13.0, 150: 14.9, 175: 19.3, 200: 25.4, 225: 31.2, 250: 37.3, 300: 44.2, 350: 52.4, 400: 61.6, 450: 72.4, 500: 86.9, 550: 103.7, 600: 122.6 };
export const ISMC: Record<number, number> = { 75: 6.8, 100: 9.2, 125: 12.7, 150: 16.4, 175: 19.1, 200: 22.1, 225: 25.9, 250: 30.4, 300: 35.8, 350: 42.1, 400: 49.4 };
export const ISLB: Record<number, number> = { 100: 8.0, 125: 11.9, 150: 14.2, 175: 16.7, 200: 19.8, 225: 23.5, 250: 27.9, 275: 33.0, 300: 37.7, 325: 43.1, 350: 49.5, 400: 56.9, 450: 65.3, 500: 75.0, 550: 86.3, 600: 99.5 };
export const ISHB: Record<number, number> = { 150: 27.1, 200: 37.3, 225: 43.1, 250: 51.0, 300: 58.8, 350: 67.4, 400: 77.4, 450: 87.2 };
const TMT_DIA = [6, 8, 10, 12, 16, 20, 25, 28, 32, 36, 40];
const keys = (t: Record<number, number>) => Object.keys(t).map(Number);
const area = (f: (d: Record<string, number>) => number) => (d: Record<string, number>, rho: number) => f(d) * rho / 1e6;

export const SHAPES: Shape[] = [
  { key: "rebar", label: "TMT / rebar (IS 1786)", dims: [{ key: "d", label: "Ø mm", options: TMT_DIA }], perM: (d, rho) => d.d ** 2 / 162 * rho / 7850 },
  { key: "round", label: "Round bar / shaft", dims: [{ key: "d", label: "Ø mm" }], perM: area((x) => Math.PI * x.d ** 2 / 4) },
  { key: "square", label: "Square bar", dims: [{ key: "a", label: "Side mm" }], perM: area((x) => x.a ** 2) },
  { key: "hex", label: "Hex bar", dims: [{ key: "s", label: "Across flats mm" }], perM: area((x) => (Math.sqrt(3) / 2) * x.s ** 2) },
  { key: "flat", label: "Flat bar", dims: [{ key: "w", label: "Width mm" }, { key: "t", label: "Thick mm" }], perM: area((x) => x.w * x.t) },
  { key: "pipe", label: "Circular pipe / CHS", dims: [{ key: "od", label: "OD mm" }, { key: "t", label: "Wall mm" }], perM: area((x) => Math.PI * (x.od ** 2 - Math.max(0, x.od - 2 * x.t) ** 2) / 4) },
  { key: "shs", label: "SHS (square hollow)", dims: [{ key: "a", label: "Side mm" }, { key: "t", label: "Wall mm" }], perM: area((x) => x.a ** 2 - Math.max(0, x.a - 2 * x.t) ** 2) },
  { key: "rhs", label: "RHS (rect. hollow)", dims: [{ key: "a", label: "A mm" }, { key: "b", label: "B mm" }, { key: "t", label: "Wall mm" }], perM: area((x) => x.a * x.b - Math.max(0, x.a - 2 * x.t) * Math.max(0, x.b - 2 * x.t)) },
  { key: "angle", label: "Angle ISA (equal / unequal)", dims: [{ key: "a", label: "A mm" }, { key: "b", label: "B mm" }, { key: "t", label: "Thick mm" }], perM: area((x) => x.t * (x.a + x.b - x.t)) },
  { key: "ismb", label: "Beam ISMB (IS 808)", dims: [{ key: "sec", label: "Depth mm", options: keys(ISMB) }], table: ISMB },
  { key: "ismc", label: "Channel ISMC (IS 808)", dims: [{ key: "sec", label: "Depth mm", options: keys(ISMC) }], table: ISMC },
  { key: "islb", label: "Beam ISLB (IS 808)", dims: [{ key: "sec", label: "Depth mm", options: keys(ISLB) }], table: ISLB },
  { key: "ishb", label: "Beam ISHB (IS 808)", dims: [{ key: "sec", label: "Depth mm", options: keys(ISHB) }], table: ISHB },
  { key: "plate", label: "Plate / sheet / chequered", dims: [{ key: "l", label: "Length mm" }, { key: "w", label: "Width mm" }, { key: "t", label: "Thick mm" }], plate: true },
];
export const MATERIALS = [
  { key: "ms", label: "MS", density: 7850 }, { key: "ss", label: "SS", density: 7930 },
  { key: "al", label: "Aluminium", density: 2700 }, { key: "cu", label: "Copper", density: 8960 }, { key: "brass", label: "Brass", density: 8500 },
];
export const shapeOf = (k?: string) => SHAPES.find((s) => s.key === k);

/** kg per metre (bars / sections) or kg per piece (plates). */
export function unitWeight(shapeKey: string, d: Record<string, number>, density = 7850) {
  const s = shapeOf(shapeKey);
  if (!s || s.dims.some((x) => !(Number(d[x.key]) > 0))) return 0;
  if (s.plate) return d.l * d.w * d.t * density / 1e9;
  if (s.table) return (s.table[d.sec] ?? 0) * density / 7850;
  return Math.max(0, s.perM!(d, density));
}
/** Total kg for pieces (length in m; plates ignore length). */
export function weightKg(shapeKey: string, d: Record<string, number>, lengthM: number, pieces: number, density = 7850) {
  const s = shapeOf(shapeKey), u = unitWeight(shapeKey, d, density);
  return s?.plate ? u * (pieces || 1) : u * (lengthM || 0) * (pieces || 1);
}

const STEEL_GR = ["Fe 500", "Fe 500D", "Fe 550D", "Fe 415"], STRUCT_GR = ["E250 (IS 2062)", "E350 (IS 2062)", "E410 (IS 2062)"];
const HOLLOW_GR = ["YST 210 (IS 4923)", "YST 310 (IS 4923)", "IS 1239 Light", "IS 1239 Medium", "IS 1239 Heavy"];
export type Kind = { key: string; shape?: string; len?: number; dims: Dim[]; grades: string[]; gradeLabel?: string };
const steel = (shape: string, len: number | undefined, grades: string[]): Kind => ({ key: shape, shape, len, dims: shapeOf(shape)!.dims, grades });
// First match wins; text = item name + code + category. Hollow sections before plain pipe; welding rod before rod.
/** Machine / equipment asked on a material request: technical specification, not size or weight. */
export const MACHINE_DIMS: (Dim & { choices?: string[]; span?: number })[] = [
  { key: "cap", label: "Capacity e.g. 125 kVA / 20 T / 30 m³/h", span: 6 },
  { key: "power", label: "Power e.g. 75 HP / 55 kW", span: 3 },
  { key: "fuel", label: "Fuel / power source", choices: ["Diesel", "Electric — single phase", "Electric — 3 phase", "Petrol", "Hydraulic", "Manual"], span: 3 },
  { key: "make", label: "Make / model (preferred)", span: 4 },
  { key: "mode", label: "Hire or buy", choices: ["Hire", "Buy"], span: 2 },
  { key: "days", label: "Needed for (days)", span: 2 },
  { key: "operator", label: "Operator", choices: ["With operator", "Without operator"], span: 4 },
  { key: "work", label: "Work / use e.g. pier P3 concreting", span: 12 },
];
const MACHINE: Kind = { key: "machine", dims: MACHINE_DIMS, grades: [] };
/** What "capacity" means for this machine — shown as the hint. */
export function machineHint(name = "") {
  const n = name.toLowerCase();
  if (/bend|cutt|bar|tmt|rebar/.test(n)) return "e.g. up to 32 mm TMT bar";
  if (/dg|generator|genset/.test(n)) return "e.g. 125 kVA";
  if (/crane|hydra|hoist|winch|gantry/.test(n)) return "e.g. 20 T at 10 m radius";
  if (/compressor/.test(n)) return "e.g. 300 CFM";
  if (/pump/.test(n)) return "e.g. 30 m³/h, 40 m head";
  if (/mixer|batching/.test(n)) return "e.g. 0.5 m³ / 30 m³/h";
  if (/vibrator/.test(n)) return "e.g. 40 mm needle";
  if (/excavator|jcb|backhoe|loader|poclain/.test(n)) return "e.g. 0.9 m³ bucket";
  if (/roller/.test(n)) return "e.g. 10 T vibratory";
  return "e.g. 125 kVA / 20 T / 30 m³/h";
}
const RULES: [RegExp, Kind][] = [
  [/\b(machiner\w*|machine|bar bender|rebar bender|bar cutter|rebar cutter|dg set|d\.g\.? set|genset|generator|crane|hydra|excavator|poclain|jcb|backhoe|loader|dozer|roller|compressor|pump|mixer|batching|vibrator|winch|hoist|piling rig|rig|tipper|dumper|trailer|boom placer|grader|paver|drilling|breaker|gantry|launching girder|crusher|welding set|light tower|tower light)\b/i, MACHINE],
  [/\b(welding rod|electrode|mig wire)/i, { key: "consumable", dims: [{ key: "size", label: "Size e.g. 3.15 mm" }], grades: ["6013", "7018"], gradeLabel: "Class" }],
  [/\b(tmt|rebar|sariya|saria|reinforc)/i, steel("rebar", 12, STEEL_GR)],
  [/\bshs|square (hollow|pipe|tube)/i, steel("shs", 6, HOLLOW_GR)],
  [/\brhs|rect(angular)? (hollow|pipe|tube)/i, steel("rhs", 6, HOLLOW_GR)],
  [/\b(hose|pvc|cpvc|hdpe|upvc)\b/i, { key: "general", dims: [], grades: [] }],
  [/\b(chs|circular pipe|ms pipe|gi pipe|erw|seamless|pipe)\b/i, steel("pipe", 6, HOLLOW_GR)],
  [/\bismb|\bi[- ]?beam|\bjoist/i, steel("ismb", 12, STRUCT_GR)],
  [/\bismc|\bchannel/i, steel("ismc", 12, STRUCT_GR)],
  [/\bislb/i, steel("islb", 12, STRUCT_GR)],
  [/\bishb/i, steel("ishb", 12, STRUCT_GR)],
  [/\bisa\b|\bms angle|\bangle iron/i, steel("angle", 6, STRUCT_GR)],
  [/\b(plate|sheet|chequer)/i, steel("plate", undefined, STRUCT_GR)],
  [/\b(shaft|round bar|ms round|bright bar)\b/i, steel("round", 6, ["EN8", "EN9", "EN19", "EN24", "C45", "SS 304"])],
  [/\b(flat bar|ms flat)\b/i, steel("flat", 6, STRUCT_GR)],
  [/\b(square bar)/i, steel("square", 6, STRUCT_GR)],
  [/\b(hex bar)/i, steel("hex", 6, ["EN8", "SS 304"])],
  [/\b(wire rope|rope)/i, { key: "rope", dims: [{ key: "size", label: "Ø e.g. 16 mm" }], grades: ["6×19", "6×36", "Nylon", "Galvanised"], gradeLabel: "Construction" }],
  [/\b(binding wire)/i, { key: "wire", dims: [{ key: "g", label: "Gauge" }], grades: [] }],
  [/\b(bolt|nut|screw|anchor|stud|washer|rivet)/i, { key: "bolt", dims: [{ key: "size", label: "Size e.g. M20×100" }], grades: ["4.6", "8.8", "10.9", "SS 304"], gradeLabel: "Class" }],
  [/\b(concrete|rmc|ready mix|pcc|rcc)/i, { key: "concrete", dims: [], grades: ["M15", "M20", "M25", "M30", "M35", "M40", "M45", "M50", "M60"] }],
  [/\bsolvent/i, { key: "general", dims: [], grades: [] }],
  [/\b(cement|opc|ppc|psc)\b/i, { key: "cement", dims: [], grades: ["OPC 43", "OPC 53", "PPC", "PSC"] }],
  [/\b(aggregate|gitti|stone|sand|grit|dust|murrum|moorum|gsb|wmm|brick|block)/i, { key: "bulk", dims: [{ key: "size", label: "Size e.g. 20 mm" }], grades: [] }],
  [/\b(ply|plywood|shuttering|board|timber|wood|ballie|balli)/i, { key: "ply", dims: [{ key: "l", label: "L mm" }, { key: "w", label: "W mm" }, { key: "t", label: "T mm" }], grades: ["MR", "BWR", "BWP", "Film faced"] }],
  [/\b(paint|primer|enamel|epoxy|admixture|curing|chemical|bitumen|emulsion)/i, { key: "liquid", dims: [{ key: "pack", label: "Pack e.g. 20 L" }], grades: [], gradeLabel: "Brand / grade" }],
  [/\b(cable)\b/i, { key: "cable", dims: [{ key: "size", label: "Size e.g. 3C×16 sq mm" }], grades: ["Cu", "Al", "Armoured"], gradeLabel: "Type" }],
];
const NONE: Kind = { key: "general", dims: [], grades: [] };

export function itemKind(it: any): Kind {
  if (!it) return NONE;
  const cat = typeof it.category === "string" ? it.category : it.category?.name;
  const text = `${it.name ?? ""} ${it.code ?? ""} ${cat ?? ""}`;
  return RULES.find(([re]) => re.test(text))?.[1] ?? NONE;
}

/** Size read from the item name: "ISA 50X50X6" → a 50, b 50, t 6; "Ms plate 1250x6300x10" → w 1250, l 6300, t 10. */
export function sizeFromName(kind: Kind, name = ""): Record<string, number> {
  const n = (name.replace(/(\d)\s*[xX×*]\s*[lI](?=[.\d])/g, "$1X1").match(/\d+(?:\.\d+)?/g) ?? []).map(Number);
  if (!kind.shape || !n.length) return {};
  const fixWall = (t: number, side: number) => (t >= 10 && t > side / 3 ? t / 10 : t); // "40X20X16" typed for 1.6
  switch (kind.shape) {
    case "rebar": case "round": return { d: n[0] };
    case "square": return { a: n[0] };
    case "hex": return { s: n[0] };
    case "flat": return n.length >= 2 ? { w: n[0], t: n[1] } : {};
    case "pipe": return n.length >= 2 ? { od: n[0], t: fixWall(n[1], n[0]) } : { od: n[0] };
    case "shs": return n.length >= 3 ? { a: n[0], t: fixWall(n[2], n[0]) } : n.length === 2 ? { a: n[0], t: fixWall(n[1], n[0]) } : {};
    case "rhs": return n.length >= 3 ? { a: n[0], b: n[1], t: fixWall(n[2], Math.min(n[0], n[1])) } : {};
    case "angle": return n.length >= 3 ? { a: n[0], b: n[1], t: n[2] } : n.length === 2 ? { a: n[0], b: n[0], t: n[1] } : {};
    case "ismb": case "ismc": case "islb": case "ishb": return { sec: n[0] };
    case "plate": return n.length >= 3 ? { w: Math.min(n[0], n[1]), l: Math.max(n[0], n[1]), t: n[2] } : { t: n[0] };
  }
  return {};
}

const fmt = (x: number, p = 2) => x.toLocaleString("en-IN", { maximumFractionDigits: p });
/** Weight from the line's own size, length and pieces; null until enough is filled. */
export function autoWeight(kind: Kind, dims: Record<string, any> | undefined) {
  if (!kind.shape || !dims) return null;
  const d = Object.fromEntries(Object.entries(dims).map(([k, v]) => [k, Number(v) || 0]));
  const pieces = d.nos || 0, lengthM = d.len || 0, s = shapeOf(kind.shape)!;
  const unit = unitWeight(kind.shape, d);
  if (!unit) return null;
  const kg = s.plate ? unit * pieces : unit * lengthM * pieces;
  const text = s.plate ? `${fmt(unit)} kg/pc` : `${fmt(unit, 3)} kg/m × ${fmt(lengthM)} m = ${fmt(unit * lengthM)} kg/pc`;
  return { kg, pieces, lengthM, unit, perPiece: s.plate ? unit : unit * lengthM, text };
}

/** Readable size text saved with the line. */
export function specText(kind: Kind, dims: Record<string, any> | undefined, extra?: string) {
  const d = dims ?? {}, has = (k: string) => d[k] != null && d[k] !== "";
  const sh = kind.shape ? shapeOf(kind.shape) : undefined;
  const parts = kind.dims.filter((x) => has(x.key)).map((x) => `${x.label.replace(/ e\.g\..*/, "")} ${d[x.key]}`);
  if (sh && !sh.plate && has("len")) parts.push(`L ${d.len} m`);
  if (sh && has("nos")) parts.push(`${d.nos} pcs`);
  return [...parts, extra].filter(Boolean).join(" · ").slice(0, 300);
}

// Item-based fields on a material request line: what is asked depends on the item picked (plate → L×W×T, TMT → Ø and length,
// cement → only grade, sand → nothing). Steel shapes also get a weight calculator (kg from size × length × pieces × density).

export type Dim = { key: string; label: string };
export type Shape = { key: string; label: string; dims: Dim[]; area?: (d: Record<string, number>) => number; plate?: boolean };

const mm = (k: string, label: string): Dim => ({ key: k, label });
// Cross-section area in mm² (weight per metre = area × density / 1e6 kg).
export const SHAPES: Shape[] = [
  { key: "round", label: "Round bar / TMT", dims: [mm("d", "Ø")], area: (x) => Math.PI * x.d ** 2 / 4 },
  { key: "square", label: "Square bar", dims: [mm("a", "Side")], area: (x) => x.a ** 2 },
  { key: "flat", label: "Flat bar", dims: [mm("w", "Width"), mm("t", "Thick")], area: (x) => x.w * x.t },
  { key: "hex", label: "Hex bar", dims: [mm("s", "Across flats")], area: (x) => (Math.sqrt(3) / 2) * x.s ** 2 },
  { key: "pipe", label: "Round pipe", dims: [mm("od", "OD"), mm("t", "Wall")], area: (x) => Math.PI * (x.od ** 2 - (x.od - 2 * x.t) ** 2) / 4 },
  { key: "rhs", label: "Square / rect tube", dims: [mm("a", "A"), mm("b", "B"), mm("t", "Wall")], area: (x) => x.a * x.b - (x.a - 2 * x.t) * (x.b - 2 * x.t) },
  { key: "angle", label: "Angle (ISA)", dims: [mm("a", "A"), mm("b", "B"), mm("t", "Thick")], area: (x) => x.t * (x.a + x.b - x.t) },
  { key: "channel", label: "Channel (ISMC)", dims: [mm("h", "Depth"), mm("b", "Flange"), mm("tw", "Web"), mm("tf", "Flange t")], area: (x) => 2 * x.b * x.tf + (x.h - 2 * x.tf) * x.tw },
  { key: "beam", label: "Beam (ISMB)", dims: [mm("h", "Depth"), mm("b", "Flange"), mm("tw", "Web"), mm("tf", "Flange t")], area: (x) => 2 * x.b * x.tf + (x.h - 2 * x.tf) * x.tw },
  { key: "plate", label: "Plate / sheet", dims: [mm("l", "Length"), mm("w", "Width"), mm("t", "Thick")], plate: true },
];
export const MATERIALS = [
  { key: "ms", label: "Mild steel", density: 7850 }, { key: "ss", label: "Stainless steel", density: 7930 },
  { key: "al", label: "Aluminium", density: 2700 }, { key: "cu", label: "Copper", density: 8960 }, { key: "brass", label: "Brass", density: 8500 },
];

const STEEL_GR = ["Fe 415", "Fe 500", "Fe 500D", "Fe 550D", "Fe 600"], STRUCT_GR = ["E250 (IS 2062)", "E350 (IS 2062)", "E410 (IS 2062)"];
export type Kind = { key: string; shape?: string; dims: Dim[]; grades: string[]; gradeLabel?: string };
// First matching rule wins; text = item name + code + category.
const RULES: [RegExp, Kind][] = [
  [/\b(tmt|rebar|sariya|saria|reinforc|fe ?500|fe ?415)/i, { key: "rebar", shape: "round", dims: [mm("d", "Ø mm"), mm("len", "Length m"), mm("nos", "Pcs")], grades: STEEL_GR }],
  [/\b(plate|sheet|chequer)/i, { key: "plate", shape: "plate", dims: [mm("l", "L mm"), mm("w", "W mm"), mm("t", "T mm"), mm("nos", "Pcs")], grades: STRUCT_GR }],
  [/\b(ismb|isjb|isnpb|i[- ]?beam|joist|\bbeam\b|girder section)/i, { key: "beam", shape: "beam", dims: [mm("size", "Size e.g. ISMB 300"), mm("len", "Length m")], grades: STRUCT_GR }],
  [/\b(ismc|channel)/i, { key: "channel", shape: "channel", dims: [mm("size", "Size e.g. ISMC 150"), mm("len", "Length m")], grades: STRUCT_GR }],
  [/\b(isa|angle)\b/i, { key: "angle", shape: "angle", dims: [mm("size", "Size e.g. 65×65×6"), mm("len", "Length m"), mm("nos", "Pcs")], grades: STRUCT_GR }],
  [/\b(shs|rhs|hollow section|square tube|rect)/i, { key: "rhs", shape: "rhs", dims: [mm("size", "Size e.g. 40×40×3"), mm("len", "Length m"), mm("nos", "Pcs")], grades: ["YST 210", "YST 310"] }],
  [/\b(pipe|tube|chs)/i, { key: "pipe", shape: "pipe", dims: [mm("od", "OD mm"), mm("t", "Wall mm"), mm("len", "Length m"), mm("nos", "Pcs")], grades: ["Light", "Medium", "Heavy", "IS 1239", "IS 3589"] }],
  [/\b(flat)\b/i, { key: "flat", shape: "flat", dims: [mm("w", "W mm"), mm("t", "T mm"), mm("len", "Length m"), mm("nos", "Pcs")], grades: STRUCT_GR }],
  [/\b(round bar|rod|bright bar|ms round)/i, { key: "round", shape: "round", dims: [mm("d", "Ø mm"), mm("len", "Length m"), mm("nos", "Pcs")], grades: ["EN8", "EN9", "EN24", "SS 304", "SS 316"] }],
  [/\b(binding wire)/i, { key: "wire", dims: [mm("g", "Gauge")], grades: [] }],
  [/\b(bolt|nut|screw|anchor|stud|washer|rivet)/i, { key: "bolt", dims: [mm("size", "Size e.g. M20×100")], grades: ["4.6", "8.8", "10.9", "SS 304"], gradeLabel: "Class" }],
  [/\b(concrete|rmc|ready mix|pcc|rcc)/i, { key: "concrete", dims: [], grades: ["M15", "M20", "M25", "M30", "M35", "M40", "M45", "M50", "M60"] }],
  [/\b(cement|opc|ppc|psc)\b/i, { key: "cement", dims: [], grades: ["OPC 43", "OPC 53", "PPC", "PSC"] }],
  [/\b(aggregate|gitti|stone|metal \d|sand|grit|dust|murrum|moorum|gsb|wmm|brick|block)/i, { key: "bulk", dims: [mm("size", "Size e.g. 20 mm")], grades: [] }],
  [/\b(ply|plywood|shuttering|board|timber|wood|ballie|balli)/i, { key: "ply", dims: [mm("l", "L mm"), mm("w", "W mm"), mm("t", "T mm")], grades: ["MR", "BWR", "BWP", "Film faced"] }],
  [/\b(paint|primer|enamel|epoxy|admixture|curing|chemical|bitumen|emulsion)/i, { key: "liquid", dims: [mm("pack", "Pack e.g. 20 L")], grades: [], gradeLabel: "Brand / grade" }],
  [/\b(cable|wire)\b/i, { key: "cable", dims: [mm("size", "Size e.g. 4C×16 sq mm")], grades: ["Cu", "Al", "Armoured"], gradeLabel: "Type" }],
];
const NONE: Kind = { key: "general", dims: [], grades: [] };

export function itemKind(it: any): Kind {
  if (!it) return NONE;
  const cat = typeof it.category === "string" ? it.category : it.category?.name;
  const text = `${it.name ?? ""} ${it.code ?? ""} ${cat ?? ""}`;
  return RULES.find(([re]) => re.test(text))?.[1] ?? NONE;
}

/** "Ø 16 mm · Length m 12" style text that is saved with the line. */
export function specText(kind: Kind, dims: Record<string, any> | undefined, extra?: string) {
  const parts = kind.dims.filter((d) => dims?.[d.key] != null && dims[d.key] !== "").map((d) => `${d.label.replace(/ e\.g\..*/, "")} ${dims![d.key]}`);
  return [...parts, extra].filter(Boolean).join(" · ").slice(0, 300);
}

/** Weight in kg for a shape: size in mm, length in m (plates: L/W/T all in mm). */
export function weightKg(shapeKey: string, d: Record<string, number>, lengthM: number, pieces: number, density: number) {
  const s = SHAPES.find((x) => x.key === shapeKey);
  if (!s || s.dims.some((x) => !(d[x.key] > 0))) return 0;
  const one = s.plate ? (d.l * d.w * d.t) / 1e9 * density : (s.area!(d) * density / 1e6) * (lengthM || 0);
  return Math.max(0, one * (pieces || 1));
}

/** Weight worked out from the size typed on the line itself (steel kinds); null until enough is filled. */
export function autoWeight(kind: Kind, dims: Record<string, any> | undefined) {
  if (!kind.shape || !dims) return null;
  const n = (k: string) => Number(dims[k]) || 0;
  const pieces = n("nos") || 1, lengthM = n("len");
  const d: Record<string, number> = {};
  if (["angle", "rhs"].includes(kind.shape)) {
    const p = String(dims.size ?? "").split(/[^0-9.]+/).filter(Boolean).map(Number);
    if (p.length < 2) return null;
    const [a, b, t] = p.length === 2 ? [p[0], p[0], p[1]] : p; Object.assign(d, { a, b, t });
  } else if (kind.shape === "beam" || kind.shape === "channel") return null; // standard sections: use the calculator
  else for (const x of ["d", "l", "w", "t", "od"]) if (dims[x] != null && dims[x] !== "") d[x] = n(x);
  const kg = weightKg(kind.shape, d, lengthM, pieces, 7850);
  return kg > 0 ? { kg, pieces, lengthM } : null;
}

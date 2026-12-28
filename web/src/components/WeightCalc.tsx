import { useEffect, useState } from "react";
import { Button, InputNumber, Modal, Segmented, Select, Space } from "antd";
import { MATERIALS, SHAPES, unitWeight, weightKg } from "../lib/itemSpec";

export type CalcResult = { kg: number; pieces: number; lengthM: number; shape: string; dims: Record<string, number>; text: string };

const fmt = (n: number, p = 2) => n.toLocaleString("en-IN", { maximumFractionDigits: p });

/** Metal weight calculator: shape, size, length, pieces and material give kg / tonne; "Use" sends it back to the line. */
export default function WeightCalc({ open, shape: initShape, init, onClose, onUse }: {
  open: boolean; shape?: string; init?: Record<string, any>; onClose: () => void; onUse: (r: CalcResult) => void }) {
  const [shape, setShape] = useState(initShape || "round");
  const [mat, setMat] = useState("ms");
  const [dims, setDims] = useState<Record<string, number>>({});
  const [lengthM, setLengthM] = useState<number>(12);
  const [pieces, setPieces] = useState<number>(1);
  const [mode, setMode] = useState<"weight" | "length">("weight");
  const [needKg, setNeedKg] = useState<number>(1000);
  useEffect(() => { // opens with the line's own size, length and pieces
    if (!open) return;
    const d = Object.fromEntries(Object.entries(init ?? {}).filter(([, v]) => Number(v) > 0).map(([k, v]) => [k, Number(v)]));
    setShape(initShape || "round"); setDims(d); if (d.len) setLengthM(d.len); setPieces(d.nos || 1); setMode("weight");
  }, [open, initShape]); // eslint-disable-line react-hooks/exhaustive-deps
  const s = SHAPES.find((x) => x.key === shape)!;
  const density = MATERIALS.find((m) => m.key === mat)!.density;
  const kg = weightKg(shape, dims, lengthM, pieces, density);
  const perM = !s.plate ? unitWeight(shape, dims, density) : 0;
  const unit = unitWeight(shape, dims, density); // kg/m, or kg/piece for plates
  const fromKg = unit ? (s.plate ? needKg / unit : needKg / unit) : 0; // pieces (plates) or metres
  const perPc = weightKg(shape, dims, lengthM, 1, density);
  const sizeText = `${s.label}: ${s.dims.map((d) => `${d.label.replace(/ mm$/, "")} ${dims[d.key] ?? "–"}`).join(" × ")} mm${s.plate ? "" : ` × ${lengthM} m`}`;
  return (
    <Modal open={open} onCancel={onClose} title="Weight calculator" width={520} destroyOnClose
      footer={<Space><Button onClick={onClose}>Close</Button>
        <Button type="primary" disabled={mode === "weight" ? !kg : !fromKg} onClick={() => mode === "length"
          ? onUse({ kg: needKg, pieces: s.plate ? Math.ceil(fromKg) : (lengthM ? Math.ceil(fromKg / lengthM) : 1), lengthM, shape, dims, text: `${sizeText} · ${fmt(needKg)} kg` })
          : onUse({ kg, pieces, lengthM, shape, dims,
          text: `${sizeText} · ${pieces} pcs ≈ ${fmt(kg)} kg` })}>Use in request</Button></Space>}>
      <div className="wcalc">
        <Select value={shape} onChange={(v) => { setShape(v); setDims({}); }} style={{ width: "100%" }}
          options={SHAPES.map((x) => ({ value: x.key, label: x.label }))} />
        <Segmented block size="small" value={mat} onChange={(v) => setMat(String(v))}
          options={MATERIALS.map((m) => ({ value: m.key, label: m.label }))} />
        <div className="wcalc-dims">
          {s.dims.map((d) => (
            <label key={d.key}><span>{d.label}</span>
              {d.options
                ? <Select showSearch value={dims[d.key]} style={{ width: "100%" }} options={d.options.map((o) => ({ value: o, label: `${o}` }))}
                  onChange={(v) => setDims((m) => ({ ...m, [d.key]: Number(v) || 0 }))} />
                : <InputNumber min={0} controls={false} value={dims[d.key]} style={{ width: "100%" }}
                  onChange={(v) => setDims((m) => ({ ...m, [d.key]: Number(v) || 0 }))} />}</label>))}
          {mode === "weight" && !s.plate && <label><span>Length / pc (m)</span><InputNumber min={0} controls={false} value={lengthM} style={{ width: "100%" }} onChange={(v) => setLengthM(Number(v) || 0)} /></label>}
          {mode === "weight" && <label><span>Pieces</span><InputNumber min={1} precision={0} value={pieces} style={{ width: "100%" }} onChange={(v) => setPieces(Number(v) || 1)} /></label>}
          {mode === "length" && <label><span>Weight needed (kg)</span><InputNumber min={0} controls={false} value={needKg} style={{ width: "100%" }} onChange={(v) => setNeedKg(Number(v) || 0)} /></label>}
        </div>
        <Segmented size="small" value={mode} onChange={(v) => setMode(v as any)}
          options={[{ value: "weight", label: "Size → weight" }, { value: "length", label: s.plate ? "Weight → pieces" : "Weight → length" }]} />
        {mode === "weight" ? <div className="wcalc-out">
          {!s.plate && <div><span>Per metre</span><b>{fmt(perM, 3)} kg</b></div>}
          <div><span>Per piece</span><b>{fmt(perPc)} kg</b></div>
          <div className="tot"><span>Total</span><b>{fmt(kg)} kg</b><em>{fmt(kg / 1000, 3)} MT</em></div>
        </div> : <div className="wcalc-out">
          <div><span>{s.plate ? "Per piece" : "Per metre"}</span><b>{fmt(unit, 3)} kg</b></div>
          <div className="tot"><span>{fmt(needKg)} kg gives</span><b>{s.plate ? `${fmt(fromKg)} pcs` : `${fmt(fromKg)} m`}</b>
            {!s.plate && lengthM > 0 && <em>{fmt(fromKg / lengthM)} pcs of {lengthM} m</em>}</div>
        </div>}
      </div>
    </Modal>
  );
}

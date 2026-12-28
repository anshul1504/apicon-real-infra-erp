import { useEffect, useState } from "react";
import { Button, InputNumber, Modal, Segmented, Select, Space } from "antd";
import { MATERIALS, SHAPES, weightKg } from "../lib/itemSpec";

export type CalcResult = { kg: number; pieces: number; lengthM: number; shape: string; dims: Record<string, number>; text: string };

const fmt = (n: number, p = 2) => n.toLocaleString("en-IN", { maximumFractionDigits: p });

/** Metal weight calculator: shape, size, length, pieces and material give kg / tonne; "Use" sends it back to the line. */
export default function WeightCalc({ open, shape: initShape, onClose, onUse }: {
  open: boolean; shape?: string; onClose: () => void; onUse: (r: CalcResult) => void }) {
  const [shape, setShape] = useState(initShape || "round");
  const [mat, setMat] = useState("ms");
  const [dims, setDims] = useState<Record<string, number>>({});
  const [lengthM, setLengthM] = useState<number>(12);
  const [pieces, setPieces] = useState<number>(1);
  useEffect(() => { if (open) { setShape(initShape || "round"); setDims({}); } }, [open, initShape]);
  const s = SHAPES.find((x) => x.key === shape)!;
  const density = MATERIALS.find((m) => m.key === mat)!.density;
  const kg = weightKg(shape, dims, lengthM, pieces, density);
  const perM = !s.plate ? weightKg(shape, dims, 1, 1, density) : 0;
  const perPc = weightKg(shape, dims, lengthM, 1, density);
  const sizeText = `${s.label}: ${s.dims.map((d) => `${d.label} ${dims[d.key] ?? "–"}`).join(" × ")} mm${s.plate ? "" : ` × ${lengthM} m`}`;
  return (
    <Modal open={open} onCancel={onClose} title="Weight calculator" width={520} destroyOnClose
      footer={<Space><Button onClick={onClose}>Close</Button>
        <Button type="primary" disabled={!kg} onClick={() => onUse({ kg, pieces, lengthM, shape, dims,
          text: `${sizeText} · ${pieces} pcs ≈ ${fmt(kg)} kg` })}>Use in request</Button></Space>}>
      <div className="wcalc">
        <Select value={shape} onChange={(v) => { setShape(v); setDims({}); }} style={{ width: "100%" }}
          options={SHAPES.map((x) => ({ value: x.key, label: x.label }))} />
        <Segmented block size="small" value={mat} onChange={(v) => setMat(String(v))}
          options={MATERIALS.map((m) => ({ value: m.key, label: m.label.replace(" steel", "") }))} />
        <div className="wcalc-dims">
          {s.dims.map((d) => (
            <label key={d.key}><span>{d.label} (mm)</span>
              <InputNumber min={0} controls={false} value={dims[d.key]} style={{ width: "100%" }}
                onChange={(v) => setDims((m) => ({ ...m, [d.key]: Number(v) || 0 }))} /></label>))}
          {!s.plate && <label><span>Length (m)</span><InputNumber min={0} controls={false} value={lengthM} style={{ width: "100%" }} onChange={(v) => setLengthM(Number(v) || 0)} /></label>}
          <label><span>Pieces</span><InputNumber min={1} precision={0} value={pieces} style={{ width: "100%" }} onChange={(v) => setPieces(Number(v) || 1)} /></label>
        </div>
        <div className="wcalc-out">
          {!s.plate && <div><span>Per metre</span><b>{fmt(perM, 3)} kg</b></div>}
          <div><span>Per piece</span><b>{fmt(perPc)} kg</b></div>
          <div className="tot"><span>Total</span><b>{fmt(kg)} kg</b><em>{fmt(kg / 1000, 3)} MT</em></div>
        </div>
      </div>
    </Modal>
  );
}

import { useCallback, useEffect, useRef, useState } from "react";
import { App, Button, Popover, Segmented, Tooltip } from "antd";
import { CalculatorOutlined, CopyOutlined } from "@ant-design/icons";
import { evaluate, format, type Angle } from "../lib/calc";

type Key = { k: string; label?: string; ins?: string; cls?: string; tip?: string };

// Each key inserts text into the expression; functions open a bracket so "sin" then "30" then "=" works.
const KEYS: Key[][] = [
  [{ k: "sin", ins: "sin(" }, { k: "cos", ins: "cos(" }, { k: "tan", ins: "tan(" }, { k: "(", ins: "(" }, { k: ")", ins: ")" }],
  [{ k: "asin", label: "sin⁻¹", ins: "asin(" }, { k: "acos", label: "cos⁻¹", ins: "acos(" }, { k: "atan", label: "tan⁻¹", ins: "atan(" }, { k: "pow", label: "xʸ", ins: "^" }, { k: "sq", label: "x²", ins: "^2" }],
  [{ k: "log", ins: "log(" }, { k: "ln", ins: "ln(" }, { k: "sqrt", label: "√", ins: "√(" }, { k: "inv", label: "1/x", ins: "^(−1)" }, { k: "fact", label: "n!", ins: "!" }],
  [{ k: "pi", label: "π", ins: "π" }, { k: "e", ins: "e" }, { k: "exp", label: "EXP", ins: "E", tip: "×10ⁿ, e.g. 3E5" }, { k: "pct", label: "%", ins: "%" }, { k: "ans", label: "Ans", ins: "Ans" }],
  [{ k: "7", ins: "7", cls: "n" }, { k: "8", ins: "8", cls: "n" }, { k: "9", ins: "9", cls: "n" }, { k: "back", label: "⌫", cls: "fx" }, { k: "ac", label: "AC", cls: "clr" }],
  [{ k: "4", ins: "4", cls: "n" }, { k: "5", ins: "5", cls: "n" }, { k: "6", ins: "6", cls: "n" }, { k: "mul", label: "×", ins: "×", cls: "op" }, { k: "div", label: "÷", ins: "÷", cls: "op" }],
  [{ k: "1", ins: "1", cls: "n" }, { k: "2", ins: "2", cls: "n" }, { k: "3", ins: "3", cls: "n" }, { k: "add", label: "+", ins: "+", cls: "op" }, { k: "sub", label: "−", ins: "−", cls: "op" }],
  [{ k: "0", ins: "0", cls: "n" }, { k: "dot", label: ".", ins: ".", cls: "n" }, { k: "neg", label: "±", cls: "fx", tip: "Change sign" }, { k: "eq", label: "=", cls: "eq" }],
];

function Pad({ onClose }: { onClose: () => void }) {
  const { message } = App.useApp();
  const [expr, setExpr] = useState(""), [angle, setAngle] = useState<Angle>(() => (localStorage.getItem("calc.angle") as Angle) || "deg");
  const [ans, setAns] = useState(0), [done, setDone] = useState(false), [err, setErr] = useState("");
  const [hist, setHist] = useState<{ e: string; r: string }[]>(() => { try { return JSON.parse(localStorage.getItem("calc.hist") || "[]"); } catch { return []; } });
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => { box.current?.focus(); }, []);
  useEffect(() => { localStorage.setItem("calc.angle", angle); }, [angle]);

  let preview = "";
  if (expr && !done) { try { preview = format(evaluate(expr, angle, ans)); } catch { preview = ""; } }

  const insert = useCallback((s: string) => {
    setErr("");
    setExpr((x) => {
      // After "=", a digit starts fresh; an operator continues from the answer.
      if (done) return /^[0-9.(πe√sclat]/.test(s) || s === "Ans" ? s : "Ans" + s;
      return x + s;
    });
    setDone(false);
  }, [done]);

  const equals = useCallback(() => {
    if (!expr) return;
    try {
      const v = evaluate(expr, angle, ans), r = format(v);
      const h = [{ e: expr, r }, ...hist].slice(0, 8);
      setHist(h); localStorage.setItem("calc.hist", JSON.stringify(h));
      setAns(v); setExpr(r); setDone(true); setErr("");
    } catch (e: any) { setErr(e?.message || "Error"); }
  }, [expr, angle, ans, hist]);

  const press = (k: Key) => {
    if (k.k === "eq") return equals();
    if (k.k === "ac") { setExpr(""); setErr(""); setDone(false); return; }
    if (k.k === "back") { setErr(""); setDone(false); setExpr((x) => x.replace(/(Ans|asin\(|acos\(|atan\(|sin\(|cos\(|tan\(|log\(|ln\(|√\(|.)$/, "")); return; }
    if (k.k === "neg") { setErr(""); setDone(false); setExpr((x) => (!x ? "−" : x.startsWith("−(") && x.endsWith(")") ? x.slice(2, -1) : `−(${x})`)); return; }
    if (k.ins) insert(k.ins);
  };

  const onKey = (e: React.KeyboardEvent) => {
    const map: Record<string, string> = { "*": "×", "/": "÷", "-": "−", x: "×" };
    if (e.key === "Enter" || e.key === "=") { e.preventDefault(); equals(); return; }
    if (e.key === "Backspace") { e.preventDefault(); press({ k: "back" }); return; }
    if (e.key === "Escape") { e.preventDefault(); if (expr) press({ k: "ac" }); else onClose(); return; }
    if (e.key === "Delete") { e.preventDefault(); press({ k: "ac" }); return; }
    if (/^[0-9.+()^!%]$/.test(e.key) || map[e.key]) { e.preventDefault(); insert(map[e.key] ?? e.key); return; }
    if (e.key === "p") { e.preventDefault(); insert("π"); }
  };

  const copy = async () => {
    const v = done ? expr : preview;
    if (!v) return;
    await navigator.clipboard.writeText(v); message.success(`Copied ${v}`);
  };

  return (
    <div className="calc" ref={box} tabIndex={0} onKeyDown={onKey} aria-label="Scientific calculator">
      <div className="calc-top">
        <Segmented size="small" value={angle} onChange={(v) => setAngle(v as Angle)} options={[{ value: "deg", label: "DEG" }, { value: "rad", label: "RAD" }]} />
        <Tooltip title="Copy result"><Button size="small" type="text" icon={<CopyOutlined />} onClick={copy} aria-label="Copy result" /></Tooltip>
      </div>
      <div className="calc-screen">
        <div className="calc-expr">{done ? hist[0]?.e + " =" : expr || "0"}</div>
        <div className={`calc-res${err ? " err" : ""}`}>{err || (done ? expr : preview ? `= ${preview}` : "\u00a0")}</div>
      </div>
      <div className="calc-keys">
        {KEYS.flat().map((k) => (
          <button key={k.k} type="button" className={`calc-key ${k.cls ?? "fx"}${k.k === "eq" ? " wide" : ""}`} title={k.tip} onClick={() => { press(k); box.current?.focus(); }}>
            {k.label ?? k.k}
          </button>
        ))}
      </div>
      {hist.length > 0 && <div className="calc-hist">
        {hist.slice(0, 4).map((h, i) => (
          <button key={i} type="button" onClick={() => { setExpr(h.e); setDone(false); setErr(""); box.current?.focus(); }} title="Use again">
            <span>{h.e}</span><b>{h.r}</b>
          </button>
        ))}
      </div>}
    </div>
  );
}

/** Header button: scientific calculator (keyboard works while it is open). */
export default function Calculator() {
  const [open, setOpen] = useState(false);
  return (
    <Popover open={open} onOpenChange={setOpen} trigger="click" placement="bottomRight" arrow={false} destroyOnHidden
      content={<Pad onClose={() => setOpen(false)} />} styles={{ body: { padding: 0 } }}>
      <Tooltip title="Calculator"><Button className="hdr-btn" type="text" icon={<CalculatorOutlined />} aria-label="Calculator" /></Tooltip>
    </Popover>
  );
}

/** Scientific calculator engine: a small recursive-descent parser (no eval). Throws Error("…") on bad input. */
export type Angle = "deg" | "rad";

const FUNCS = ["asin", "acos", "atan", "sin", "cos", "tan", "log", "ln", "sqrt", "cbrt", "abs"] as const;
type Fn = (typeof FUNCS)[number];
type Tok = { t: "num"; v: number } | { t: "op"; v: string } | { t: "fn"; v: Fn } | { t: "const"; v: number };

/** Display text → engine text (× ÷ − √ π are what the keys type). */
export function normalise(s: string) {
  return s.replace(/×/g, "*").replace(/÷/g, "/").replace(/−/g, "-").replace(/√/g, "sqrt").replace(/∛/g, "cbrt").replace(/\s+/g, "");
}

function tokenize(src: string, ans: number): Tok[] {
  const s = normalise(src), out: Tok[] = [];
  let i = 0;
  while (i < s.length) {
    const c = s[i];
    if (/[0-9.]/.test(c)) {
      let j = i;
      while (j < s.length && /[0-9.]/.test(s[j])) j++;
      if (s[j] === "E" && /[-+0-9]/.test(s[j + 1] ?? "")) { j++; if (/[-+]/.test(s[j])) j++; while (j < s.length && /[0-9]/.test(s[j])) j++; }
      const txt = s.slice(i, j);
      if ((txt.match(/\./g) ?? []).length > 1) throw new Error("Bad number");
      const v = Number(txt);
      if (!Number.isFinite(v)) throw new Error("Bad number");
      out.push({ t: "num", v }); i = j; continue;
    }
    if ("+-*/^()!%".includes(c)) { out.push({ t: "op", v: c }); i++; continue; }
    if (c === "π") { out.push({ t: "const", v: Math.PI }); i++; continue; }
    if (s.startsWith("Ans", i)) { out.push({ t: "const", v: ans }); i += 3; continue; }
    const fn = FUNCS.find((f) => s.startsWith(f, i));
    if (fn) { out.push({ t: "fn", v: fn }); i += fn.length; continue; }
    if (c === "e") { out.push({ t: "const", v: Math.E }); i++; continue; }
    throw new Error(`Unknown “${c}”`);
  }
  return out;
}

function fact(n: number) {
  if (!Number.isInteger(n) || n < 0) throw new Error("n! needs a whole number ≥ 0");
  if (n > 170) throw new Error("Too large");
  let r = 1;
  for (let k = 2; k <= n; k++) r *= k;
  return r;
}

export function evaluate(src: string, angle: Angle = "deg", ans = 0): number {
  const toks = tokenize(src, ans);
  let p = 0;
  const peek = () => toks[p];
  const isOp = (v: string) => peek()?.t === "op" && (peek() as any).v === v;
  const toRad = (x: number) => (angle === "deg" ? (x * Math.PI) / 180 : x);
  const fromRad = (x: number) => (angle === "deg" ? (x * 180) / Math.PI : x);
  // Exact values at the usual degree angles (sin 180 = 0, not 1.2e-16).
  const clean = (x: number) => (Math.abs(x) < 1e-12 ? 0 : Math.abs(x - Math.round(x)) < 1e-12 ? Math.round(x) : x);

  const apply = (f: Fn, x: number): number => {
    switch (f) {
      case "sin": return clean(Math.sin(toRad(x)));
      case "cos": return clean(Math.cos(toRad(x)));
      case "tan": {
        if (angle === "deg" && Math.abs(((x % 180) + 180) % 180 - 90) < 1e-12) throw new Error("tan undefined");
        return clean(Math.tan(toRad(x)));
      }
      case "asin": if (x < -1 || x > 1) throw new Error("asin needs −1…1"); return clean(fromRad(Math.asin(x)));
      case "acos": if (x < -1 || x > 1) throw new Error("acos needs −1…1"); return clean(fromRad(Math.acos(x)));
      case "atan": return clean(fromRad(Math.atan(x)));
      case "log": if (x <= 0) throw new Error("log needs > 0"); return Math.log10(x);
      case "ln": if (x <= 0) throw new Error("ln needs > 0"); return Math.log(x);
      case "sqrt": if (x < 0) throw new Error("√ of a negative"); return Math.sqrt(x);
      case "cbrt": return Math.cbrt(x);
      case "abs": return Math.abs(x);
    }
  };

  const startsValue = () => { const k = peek(); return !!k && (k.t === "num" || k.t === "const" || k.t === "fn" || (k.t === "op" && k.v === "(")); };

  function primary(): number {
    const k = peek();
    if (!k) throw new Error("Incomplete");
    if (k.t === "num" || k.t === "const") { p++; return k.v; }
    if (k.t === "fn") {
      p++;
      // sin30 and sin(30) both work; without brackets the function takes the next power term.
      if (isOp("(")) { p++; const v = expr(); if (isOp(")")) p++; return apply(k.v, v); }
      return apply(k.v, unary());
    }
    if (k.t === "op" && k.v === "(") { p++; const v = expr(); if (isOp(")")) p++; return v; } // missing ")" at the end is forgiven
    throw new Error("Incomplete");
  }
  function postfix(): number {
    let v = primary();
    for (;;) {
      if (isOp("!")) { p++; v = fact(v); continue; }
      if (isOp("%")) { p++; v = v / 100; continue; }
      return v;
    }
  }
  function power(): number {
    const b = postfix();
    if (isOp("^")) { p++; return Math.pow(b, unary()); } // right-associative: 2^3^2 = 2^9
    return b;
  }
  function unary(): number {
    if (isOp("-")) { p++; return -unary(); } // −2^2 = −4
    if (isOp("+")) { p++; return unary(); }
    return power();
  }
  function term(): number {
    let v = unary();
    for (;;) {
      if (isOp("*")) { p++; v *= unary(); continue; }
      if (isOp("/")) { p++; const d = unary(); if (d === 0) throw new Error("Cannot divide by 0"); v /= d; continue; }
      if (startsValue()) { v *= unary(); continue; } // 2π, 3(4+1), (2)(3)
      return v;
    }
  }
  function expr(): number {
    let v = term();
    for (;;) {
      if (isOp("+")) { p++; v += term(); continue; }
      if (isOp("-")) { p++; v -= term(); continue; }
      return v;
    }
  }

  if (!toks.length) return 0;
  const v = expr();
  if (p < toks.length) throw new Error("Check the expression");
  if (!Number.isFinite(v)) throw new Error(Number.isNaN(v) ? "Not a number" : "Too large");
  return v;
}

/** 12 significant digits, no float noise (0.1+0.2 → 0.3), exponent for very large / small values. */
export function format(v: number) {
  if (v === 0) return "0";
  const a = Math.abs(v);
  if (a >= 1e15 || a < 1e-9) return v.toExponential(9).replace(/\.?0+e/, "e").replace("e+", "E").replace("e", "E");
  return String(Number(v.toPrecision(12)));
}

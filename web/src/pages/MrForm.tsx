import { useEffect, useMemo, useRef, useState } from "react";
import { Alert, App, AutoComplete, Button, Card, Col, DatePicker, Divider, Form, Input, InputNumber, Modal, Row, Select, Space, Tooltip, Upload } from "antd";
import { CalculatorOutlined, DeleteOutlined, PaperClipOutlined, PlusOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import dayjs from "dayjs";
import PageHeader from "../components/PageHeader";
import { api, errorText, newKey } from "../lib/api";
import { useCtx } from "../lib/context";
import { saveProvenance, useFormMetrics, useProvenance, useRecent, withRecent } from "../lib/autofill";
import { MissingAsk, SourceTag, TemplateMenu, VoiceCapture } from "../components/Autofill";
import WeightCalc, { CalcResult } from "../components/WeightCalc";
import { MACHINE_DIMS, autoWeight, machineHint, itemKind, shapeOf, sizeFromName, specText } from "../lib/itemSpec";

const BOARD = ["plate", "ply"]; // L×W×T kept in the length / width / thickness columns
const TEXT_DIM = ["size", "pack", "g"];
const kgFmt = (n: number) => n.toLocaleString("en-IN", { maximumFractionDigits: 2 }); // free-text sizes (ISMB 300, M20×100, 20 L)


export default function MrForm() {
  const { id } = useParams();
  const nav = useNavigate();
  const { me } = useCtx();
  const qc = useQueryClient();
  const { message } = App.useApp();
  const { entities, project, site } = useCtx();
  const [form] = Form.useForm();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const initialized = useRef(false);
  const baseVersion = useRef<number>();
  const key = useRef(newKey()); // one Idempotency-Key per form session (API-03)
  const sendNow = useRef(false); // "Submit for approval": save, then submit in one click
  const items = useQuery({ queryKey: ["items"], queryFn: () => api<any[]>("/items") });
  const uoms = useQuery({ queryKey: ["uoms"], queryFn: () => api<any[]>("/uoms") });
  const existing = useQuery({ queryKey: ["mr", id], enabled: !!id, queryFn: () => api(`/material-requests/${id}`) });
  const [params] = useSearchParams();
  const draftId = !id ? params.get("draft") : null; // AI-03 review link from Ask Span
  const draft = useQuery({ queryKey: ["assistant-draft", draftId], enabled: !!draftId, retry: false,
    queryFn: () => api<any>(`/assistant/drafts/${draftId}?t=${encodeURIComponent(params.get("t") || "")}`) });
  // Project + site are chosen on the form itself (prefilled from the header) — the request must say where the material goes.
  const projects = useMemo(() => entities.flatMap((e) => e.projects.map((p) => ({ ...p, entityCode: e.code }))), [entities]);
  const fieldsKeys = useRef<number[]>([]);
  const [triedSave, setTriedSave] = useState(false);
  const [itemSearch, setItemSearch] = useState("");
  const [newItem, setNewItem] = useState<{ line: number; name: string; uomId?: string } | null>(null); // item not in the catalogue
  const [addingItem, setAddingItem] = useState(false);
  const [calcFor, setCalcFor] = useState<number | null>(null); // line whose weight calculator is open
  const [lineFiles, setLineFiles] = useState<Record<number, File[]>>({}); // per item line, uploaded to the request on save
  const pid = Form.useWatch("projectId", form), sid = Form.useWatch("siteId", form);
  const picked = projects.find((p) => p.id === (id ? existing.data?.project?.id : pid));
  const recordProject = id ? existing.data?.project : picked;
  const sites = picked?.sites ?? [];
  const recordSite = sid ? (sites.find((s) => s.id === sid) ?? (id && existing.data?.site?.id === sid ? existing.data.site : undefined)) : undefined;
  useEffect(() => {
    if (id || form.getFieldValue("projectId") || !projects.length || (draftId && !draft.data && !draft.isError)) return;
    const p = projects.find((x) => x.id === (draft.data?.project?.id ?? project?.id)) ?? (projects.length === 1 ? projects[0] : undefined);
    if (!p) return;
    const s = draft.data ? draft.data.site : (site && p.sites.some((x) => x.id === site.id) ? site : p.sites.length === 1 ? p.sites[0] : undefined);
    form.setFieldsValue({ projectId: p.id, siteId: s?.id });
  }, [projects, draft.data, draft.isError]); // eslint-disable-line react-hooks/exhaustive-deps
  const changeProject = (v: string) => {
    const p = projects.find((x) => x.id === v);
    form.setFieldsValue({ siteId: p?.sites.length === 1 ? p.sites[0].id : undefined,
      lines: (form.getFieldValue("lines") ?? [{}]).map((l: any) => ({ ...l, wbsId: undefined })) }); // WBS belongs to the project
  };
  const wbs = useQuery({ queryKey: ["wbs", recordProject?.id], enabled: !!recordProject, queryFn: () => api<any[]>(`/wbs?project=${recordProject!.id}`) });
  const usable = (i: any) => i.is_active || (i.approval === "pending" && i.requestedBy === me?.id); // my new item waits for stores but can be used
  const itemMap = useMemo(() => Object.fromEntries((items.data ?? []).filter(usable).map((i) => [i.id, i])), [items.data, me?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const lines = Form.useWatch("lines", form) ?? [];
  const needBy = Form.useWatch("needBy", form), purpose = Form.useWatch("purpose", form);
  const prov = useProvenance(); // AUTO-01 where each value came from
  const metrics = useFormMetrics("material_request", recordProject?.id); // AUTO-05
  const recentItems = useRecent("item"); // AUTO-02
  const [missing, setMissing] = useState<any[]>([]);
  useEffect(() => { if (!id && !draftId) prov.mark({ needBy: dayjs().add(3, "day") }, "master_default", "3 days from today"); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const applyLines = (ls: any[]) => ls.map((l: any) => ({ itemId: l.itemId || undefined, wbsId: l.wbsId || undefined, qty: l.qty != null && l.qty !== "" ? Number(l.qty) : undefined, remarks: l.remarks }));
  const fromTemplate = (payload: any, name: string, warnings: string[]) => {
    const v: any = { purpose: payload.purpose, notes: payload.notes, lines: applyLines(payload.lines ?? []).length ? applyLines(payload.lines) : [{}] };
    form.setFieldsValue(v); prov.forget("lines"); prov.mark({ purpose: v.purpose, notes: v.notes, lines: v.lines }, "template", name); metrics.touched();
    setMissing(warnings.map((w, i) => ({ field: `tpl${i}`, question: w })));
  };
  const fromVoice = (r: any) => {
    const f = r.fields, v: any = {};
    if (f.needBy) v.needBy = dayjs(f.needBy);
    if (f.purpose) v.purpose = f.purpose;
    if (f.lines?.length) v.lines = applyLines(f.lines);
    form.setFieldsValue(v); if (v.lines) prov.forget("lines"); prov.mark(v, "voice", r.heard?.slice(0, 100)); metrics.touched(); setMissing(r.missing ?? []);
  };

  const copyId = !id ? params.get("copy") : null;
  const copySrc = useQuery({ queryKey: ["mr", copyId], enabled: !!copyId, queryFn: () => api(`/material-requests/${copyId}`) });
  useEffect(() => {
    const d = existing.data ?? copySrc.data;
    if (d && !initialized.current) { initialized.current = true; if (id) baseVersion.current = d.version; form.setFieldsValue({ needBy: id ? dayjs(d.needBy) : dayjs().add(3, "day"), purpose: d.purpose, notes: d.notes, siteId: d.site?.id,
      lines: d.lines.map((l: any) => ({ itemId: l.item.id, uomId: l.uomId, grade: l.grade || undefined, spec: l.spec || "", usage: l.usage || undefined,
        dims: { l: l.length != null ? Number(l.length) : undefined, w: l.width != null ? Number(l.width) : undefined, t: l.thickness != null ? Number(l.thickness) : undefined },
        wbsId: l.wbs?.code === "GEN" ? undefined : l.wbs?.id, qty: Number(l.qty), remarks: l.remarks })) }); }
  }, [existing.data, copySrc.data]);
  useEffect(() => {
    const f = draft.data?.fields;
    if (f && !initialized.current) { initialized.current = true; const v = { needBy: f.needBy ? dayjs(f.needBy) : dayjs().add(3, "day"), purpose: f.purpose,
      lines: (f.lines ?? []).map((l: any) => ({ itemId: l.itemId, wbsId: l.wbsId, qty: Number(l.qty), remarks: l.remarks })) }; form.setFieldsValue(v); prov.mark(v, "assistant", draft.data?.id); }
  }, [draft.data]);

  const uomCode = (id?: string) => ((uoms.data ?? []).find((u) => u.id === id)?.code ?? "").toUpperCase().replace(/[^A-Z]/g, "");
  // Unit families a steel weight can be shown in.
  const fam = (code: string) => ["KG", "KGS"].includes(code) ? "kg" : ["MT", "T", "TON", "TONNE", "TONS"].includes(code) ? "mt"
    : ["NOS", "NO", "PCS", "PC", "EA", "EACH"].includes(code) ? "nos" : ["M", "MTR", "RMT", "RM", "METER", "METRE"].includes(code) ? "m" : "";
  const inUnit = (f: string, w: { kg: number; pieces: number; lengthM: number }) =>
    f === "kg" ? w.kg : f === "mt" ? w.kg / 1000 : f === "nos" ? w.pieces : f === "m" ? w.lengthM * w.pieces : null;
  const r3 = (x: number) => Math.round(x * 1000) / 1000;
  const weightOf = (l: any) => autoWeight(itemKind(itemMap[l?.itemId]), l?.dims);

  // Only the size fields that fit the item are sent; the readable size text and weight are saved with the line.
  const lineSize = (l: any) => {
    const k = itemKind(itemMap[l.itemId]), d = l.dims ?? {}, w = weightOf(l);
    const board = BOARD.includes(k.key) ? Object.fromEntries([["length", d.l], ["width", d.w], ["thickness", d.t]]
      .filter(([, x]) => x != null && x !== "").map(([n, x]) => [n, Number(x).toFixed(2)])) : {};
    const typed = k.dims.some((x) => d[x.key] != null && d[x.key] !== "");
    const extra = w && w.kg ? `≈ ${kgFmt(w.kg)} kg` : l.calcNote;
    if (k.key === "machine") {
      const m = [d.cap, d.power, d.fuel, d.make, d.mode ? `${d.mode}${d.days ? ` ${d.days} days` : ""}` : d.days ? `${d.days} days` : "", d.operator, d.work ? `for ${d.work}` : ""];
      return { grade: "", spec: typed ? m.filter(Boolean).join(" · ").slice(0, 300) : (l.spec || "") };
    }
    return { ...board, grade: k.grades.length || k.gradeLabel ? l.grade || "" : "", spec: typed || extra ? specText(k, d, extra) : (l.spec || "") };
  };
  // Steel line: size / length / pieces ↔ quantity in whatever unit is chosen (kg, MT, nos, m) — both ways for nos and m.
  const autoCalc = (changed: any) => {
    (changed?.lines ?? []).forEach((c: any, i: number) => {
      if (!c || !(c.dims || "qty" in c || "uomId" in c)) return;
      const l = form.getFieldValue(["lines", i]) ?? {}, it = itemMap[l.itemId], k = itemKind(it);
      if (!k.shape) return;
      const f = fam(uomCode(l.uomId || it?.baseUom?.id)), dims = { ...(l.dims ?? {}) };
      if ("qty" in c && !c.dims && !("uomId" in c)) { // typed the quantity: nos → pieces, m → pieces from length
        if (f === "nos") dims.nos = l.qty; else if (f === "m" && Number(dims.len) > 0 && l.qty) dims.nos = r3(l.qty / Number(dims.len)); else return;
        form.setFieldValue(["lines", i, "dims"], dims); return;
      }
      const w = autoWeight(k, dims);
      if (!w || !w.pieces) return;
      const q = inUnit(f, w);
      if (q != null) form.setFieldValue(["lines", i, "qty"], r3(q));
    });
  };
  // Calculator result → size, length, pieces on the line; the quantity follows.
  const applyCalc = (name: number, r: CalcResult) => {
    const l = form.getFieldValue(["lines", name]) ?? {}, it = itemMap[l.itemId], k = itemKind(it);
    if (k.shape === r.shape) {
      const dims = { ...r.dims, len: r.lengthM, nos: r.pieces };
      form.setFieldValue(["lines", name, "dims"], dims); autoCalc({ lines: Object.assign([], { [name]: { dims } }) });
    } else { // item of another kind: weight goes in as kg with the size as text
      const kgU = (it?.units ?? []).find((u: any) => fam(String(u.code).toUpperCase()) === "kg") ?? (uoms.data ?? []).find((u) => fam(u.code.toUpperCase()) === "kg");
      form.setFieldValue(["lines", name], { ...l, calcNote: r.text, qty: r3(r.kg), uomId: kgU?.id ?? l.uomId });
    }
    setCalcFor(null);
  };
  // Item picked: its unit, the size from its name and the standard length fill in.
  const pickItem = (name: number, itemId: string) => {
    const it = itemMap[itemId] ?? (qc.getQueryData<any[]>(["items"]) ?? []).find((x) => x.id === itemId), k = itemKind(it);
    const l = form.getFieldValue(["lines", name]) ?? {};
    form.setFieldValue(["lines", name], { ...l, itemId, uomId: it?.baseUom?.id, factor: undefined, grade: undefined, calcNote: undefined, spec: "", qty: undefined,
      usage: k.key === "machine" ? "non_consumable" : k.key !== "general" ? "consumable" : undefined,
      dims: k.shape ? { ...sizeFromName(k, it?.name), ...(k.len ? { len: k.len } : {}) } : {} });
  };

  const addItem = async () => {
    if (!newItem || addingItem) return;
    setAddingItem(true);
    try {
      const it = await api<any>("/items/quick", { method: "POST", body: { name: newItem.name, uomId: newItem.uomId } });
      qc.setQueryData(["items"], (old: any[] | undefined) => (old ?? []).some((x) => x.id === it.id) ? old : [...(old ?? []), it]);
      const l = form.getFieldValue(["lines", newItem.line]) ?? {};
      itemMap[it.id] = it; void l; pickItem(newItem.line, it.id);
      message.success(it.existing ? `Already there: ${it.code} — ${it.name}` : `Sent to stores for approval: ${it.name}. You can use it on this request now.`);
      setNewItem(null);
    } catch (e) { message.error(errorText(e)); } finally { setAddingItem(false); }
  };

  const summary = {
    items: lines.filter((l: any) => l?.itemId).length,
    kg: lines.reduce((t: number, l: any) => { const w = l?.itemId ? weightOf(l) : null; return t + (w?.pieces ? w.kg : 0); }, 0),
    files: Object.values(lineFiles).reduce((t, x) => t + x.length, 0),
  };

  const reviewEdit = !!id && !!existing.data && !["draft", "returned"].includes(existing.data.status);
  const save = async (v: any) => {
    if (!recordProject || saving) return;
    setError("");
    if (v.lines.some((l: any) => !itemMap[l.itemId])) { setError("Reload the item catalogue before saving."); return; }
    setSaving(true);
    const built = prov.build({ needBy: v.needBy, purpose: v.purpose, notes: v.notes, lines: v.lines });
    metrics.counts(built, prov.sources());
    const body = {
      siteId: recordSite?.id, needBy: v.needBy.format("YYYY-MM-DD"), purpose: v.purpose || "", notes: v.notes || "",
      lines: v.lines.map((l: any) => {
        const it = itemMap[l.itemId], base = it.baseUom, uomId = l.uomId || base.id, wt = weightOf(l);
        const known = uomId === base.id || (it.units ?? []).some((u: any) => u.id === uomId);
        const baseQty = !known && wt?.pieces ? inUnit(fam(String(base.code).toUpperCase()), wt) : null; // e.g. asked in NOS, stocked in KG
        return { itemId: l.itemId, uomId: baseQty != null ? base.id : uomId, wbsId: l.wbsId || null,
          ...(l.factor && baseQty == null ? { factor: Number(l.factor).toFixed(6) } : {}), ...lineSize(l),
          qty: Number(baseQty ?? l.qty).toFixed(3), usage: l.usage || "", remarks: l.remarks || "" };
      }),
    };
    try {
      const r = id
        ? await api(`/material-requests/${id}`, { method: "PATCH", body: { ...body, expectedVersion: baseVersion.current } })
        : await api(`/projects/${recordProject.id}/material-requests`, { method: "POST", body, idempotencyKey: key.current });
      if (draft.data) await api(`/assistant/drafts/${draft.data.id}/used`, { method: "POST", body: { recordId: r.id } }).catch(() => undefined);
      await saveProvenance("material_request", r.id, built.fields);
      recentItems.push(v.lines.map((l: any) => l.itemId));
      if (!id) metrics.saved(r.id);
      const pending = fieldsKeys.current.flatMap((k, i) => (lineFiles[k] ?? []).map((f) => ({ f, n: i + 1 })));
      let bad = 0;
      for (const { f, n } of pending) {
        try {
          const fd = new FormData(); fd.append("file", new File([f], `L${n} · ${f.name}`, { type: f.type })); fd.append("operationId", newKey());
          fd.append("entityId", r.entityId); fd.append("ownerType", "procurement.materialrequest"); fd.append("ownerId", r.id); fd.append("docType", "other");
          const up = await api<any>("/files/uploads", { method: "POST", body: fd });
          await api(`/files/${up.id}/complete`, { method: "POST", body: { checksum: up.checksum, expectedVersion: up.version } });
        } catch { bad++; }
      }
      let sent = false;
      if (sendNow.current && !reviewEdit && (r.permittedTransitions ?? []).includes("submit")) {
        try { await api(`/material-requests/${r.id}/transitions`, { method: "POST", body: { action: "submit", expectedVersion: r.version, note: "" } }); sent = true; }
        catch (e) { message.error(`Saved as draft — not sent: ${errorText(e)}`); }
      }
      message.success(bad ? `Saved · ${bad} attachment(s) failed, add them on the request` : reviewEdit ? "Changes saved" : sent ? "Sent for approval" : "Draft saved");
      qc.invalidateQueries({ queryKey: ["mr"] });
      nav(`/procurement/material-requests/${r.id}`);
    } catch (e) { setError(errorText(e)); if (!id) metrics.failed(e); } finally { setSaving(false); }
  };

  return (
    <>
      <PageHeader title={id ? `Edit ${existing.data?.documentNo || "draft request"}` : "New material request"}
        sub={`${recordProject?.code ?? ""} · ${recordProject?.name ?? ""}${recordSite ? `  /  ${recordSite.name}` : ""}`}
        crumbs={[{ label: "Procurement" }, { label: "Material Requests", to: "/procurement/material-requests" }, { label: id ? "Edit" : "New" }]}
        actions={<Space wrap><TemplateMenu form="material_request" projectId={recordProject?.id} onApply={fromTemplate}
          getPayload={() => { const v = form.getFieldsValue(); return { purpose: v.purpose, notes: v.notes, lines: (v.lines ?? []).filter((l: any) => l?.itemId).map((l: any) => ({ itemId: l.itemId, wbsId: l.wbsId, qty: l.qty != null ? String(l.qty) : undefined, remarks: l.remarks })) }; }} />
          {!id && <VoiceCapture kind="material_request" projectId={recordProject?.id} onResult={fromVoice} hint="e.g. Kal 20 bag cement OPC aur 2 ton sariya 12mm 1.2 pile cap ke liye" />}</Space>} />
      <MissingAsk items={missing} onClose={() => setMissing([])} />
      {error && <Alert type="error" showIcon message={error} style={{ marginBottom: 16 }} />}
      {draft.data && <Alert type="info" showIcon style={{ marginBottom: 16 }} message="Prepared by Ask Span — nothing is saved yet"
        description="Check every field (material, quantity, WBS, date) before saving. You can still change anything." />}
      {reviewEdit && <Alert type="info" showIcon style={{ marginBottom: 16 }} message={existing.data.status === "approved" ? "Approved request — saving rebuilds its indent from these lines" : "In review — your changes stay in review; requester is notified"} />}
      {draft.isError && <Alert type="warning" showIcon style={{ marginBottom: 16 }} message={errorText(draft.error)} />}
      {existing.isError && <Alert type="error" message={errorText(existing.error)} style={{ marginBottom: 16 }} />}
      <Form form={form} disabled={saving || !!id && (!existing.data || !existing.data.permissions.edit)} layout="vertical" onFinish={save} onFinishFailed={() => setTriedSave(true)} requiredMark onValuesChange={(ch) => { metrics.touched(); autoCalc(ch); }}
        initialValues={{ needBy: dayjs().add(3, "day"), lines: [{}] }}>
        <div className="mr-page">
        <div className="mr-main">
        <Card className="card mr-head-card">
          {!id && !projects.length && (me?.roles?.some((r: string) => ["SUPER_ADMIN", "ORG_ADMIN", "PMO_PLANNER"].includes(r))
            ? <Alert type="warning" showIcon style={{ marginBottom: 16 }} message="No project created yet"
              description="Material requests are raised against a project. Create the project first (Projects → Project master), then come back."
              action={<Button type="primary" size="small" onClick={() => nav("/projects/master/new")}>Create project</Button>} />
            : <Alert type="warning" showIcon style={{ marginBottom: 16 }} message="No project is open for you"
              description="Ask the administrator to create the project or give you access to it (Settings → Users → Projects)." />)}
          <Row gutter={16}>
            <Col xs={24} md={10}>
              {/* Only the site is asked; the project comes from the site picked. */}
              <Form.Item name={id ? undefined : "projectId"} hidden rules={id ? [] : [{ required: true, message: "Choose the site" }]}><Input /></Form.Item>
              <Form.Item name="siteId" hidden><Input /></Form.Item>
              <Form.Item label="Site (where it is needed)" required validateStatus={!id && !pid && triedSave ? "error" : undefined}
                help={!id && !pid && triedSave ? "Choose the site" : undefined}>
                <Select showSearch optionFilterProp="label" placeholder="Choose site" disabled={!!id && !sites.length}
                  value={recordProject ? `${recordProject.id}|${sid ?? ""}` : undefined}
                  onChange={(v: string) => { const [p, s] = v.split("|"); if (!id && p !== pid) { changeProject(p); form.setFieldsValue({ projectId: p }); } form.setFieldsValue({ siteId: s || undefined }); }}
                  options={(id ? projects.filter((p) => p.id === recordProject?.id).concat(recordProject && !picked ? [{ ...recordProject, sites: [] } as any] : []) : projects).flatMap((p) =>
                    p.sites.length ? p.sites.map((x) => ({ value: `${p.id}|${x.id}`, label: `${x.name} · ${p.code}` })) : [{ value: `${p.id}|`, label: `${p.name} · ${p.code}` }])} />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12} md={6}>
              <Form.Item name="needBy" label={<>Required by<SourceTag p={prov} field="needBy" value={needBy} /></>} rules={[{ required: true, message: "Select a date" }]}>
                <DatePicker format="DD MMM YYYY" style={{ width: "100%" }} disabledDate={(d) => d.isBefore(dayjs(), "day")} />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12} md={8}>
              <Form.Item name="purpose" label={<>Purpose<SourceTag p={prov} field="purpose" value={purpose} /></>}><Input maxLength={200} placeholder="e.g. Pier P3 pile cap" /></Form.Item>
            </Col>
          </Row>
        </Card>

        <Card className="card mr-mat" title={<>Materials <span className="mr-count">{lines.length}</span></>}>
          <Form.List name="lines">
            {(fields, { add, remove }) => (
              <div className="mr-lines">
                {(fieldsKeys.current = fields.map((x) => x.key), null)}
                {fields.map((f, idx) => {
                  const it = itemMap[lines[f.name]?.itemId], base = it?.baseUom;
                  const unitId = lines[f.name]?.uomId || base?.id;
                  const known = !base || unitId === base.id || (it.units ?? []).some((u: any) => u.id === unitId);
                  const unitCode = (uoms.data ?? []).find((u) => u.id === unitId)?.code;
                  const kind = itemKind(it), ln = lines[f.name] ?? {}, sh = shapeOf(kind.shape), w = sh ? autoWeight(kind, ln.dims) : null;
                  const steelConv = !!(sh && fam(uomCode(unitId)) && fam((base?.code ?? "").toUpperCase())); // steel: weight converts units itself
                  const files = lineFiles[f.key] ?? [];
                  const used = 12 + (!sh && kind.key !== "machine" && kind.dims.length ? 4 : 0) + (kind.grades.length || kind.gradeLabel ? 4 : 0), remarkSpan = used % 12 ? 12 - (used % 12) : 12;
                  return (
                    <div className={`mr-line${it ? " on" : ""}`} key={f.key}>
                      <div className="mr-line-head">
                        <span className="mr-no">{idx + 1}</span>
                        <Form.Item name={[f.name, "itemId"]} className="mr-item" rules={[{ required: true, message: "Select item" }]} extra={<SourceTag p={prov} field={`lines[${f.name}].itemId`} value={lines[f.name]?.itemId} />}>
                        <Select showSearch placeholder="Search item" optionFilterProp="label" loading={items.isLoading}
                          onSearch={setItemSearch} onDropdownVisibleChange={(o) => { if (!o) setItemSearch(""); }}
                          dropdownRender={(menu) => (<>{menu}<Divider style={{ margin: "4px 0" }} />
                            <Button type="link" icon={<PlusOutlined />} block style={{ textAlign: "left" }}
                              onMouseDown={(e) => e.preventDefault()}
                              onClick={() => setNewItem({ line: f.name, name: itemSearch.trim() })}>
                              {itemSearch.trim() ? `Add "${itemSearch.trim()}" as new item` : "Item not in list? Add new item"}</Button></>)}
                          onChange={(v: string) => pickItem(f.name, v)}
                          options={withRecent((items.data ?? []).filter(usable).map((i) => ({ value: i.id, label: `${i.code} — ${i.name}${i.is_active ? "" : " · awaiting stores approval"}` })), recentItems.items)} />
                        </Form.Item>
                        <div className="mr-acts">
                          {sh && <Tooltip title="Weight calculator"><Button icon={<CalculatorOutlined />} onClick={() => setCalcFor(f.name)} /></Tooltip>}
                          <Upload multiple showUploadList={false} beforeUpload={(file) => { setLineFiles((m) => ({ ...m, [f.key]: [...(m[f.key] ?? []), file] })); return false; }}>
                            <Tooltip title={files.map((x) => x.name).join(", ") || "Attach photo / drawing / spec"}>
                              <Button icon={<PaperClipOutlined />}>{files.length ? files.length : null}</Button>
                            </Tooltip>
                          </Upload>
                          <Tooltip title="Remove line"><Button type="text" danger icon={<DeleteOutlined />} disabled={fields.length === 1} onClick={() => remove(f.name)} /></Tooltip>
                        </div>
                      </div>
                      {it && <div className="mr-meta">
                        <span>{it.code}</span><span>Stock unit {base?.code}</span>{!it.is_active && <span className="tag warn">Awaiting stores approval</span>}{sh && <span className="tag">{sh.label}</span>}{!sh && kind.key !== "general" && <span className="tag">{kind.key}</span>}
                        {files.length > 0 && <span><PaperClipOutlined /> {files.map((x) => x.name).join(", ")}</span>}
                      </div>}
                      <div className="mr-line-body" style={{ display: it ? undefined : "none" }}>
                      <div className="mr-grid">
                      {sh && <>
                        <Form.Item label={sh.dims.length > 1 ? `Size (${sh.dims.map((d) => d.label.replace(/ mm$/, "")).join(" × ")} mm)` : sh.dims[0].label} className={sh.dims.length > 1 ? "c6" : "c4"}>
                          <Space.Compact className="mr-size">
                            {sh.dims.map((d) => (
                              <Form.Item key={d.key} name={[f.name, "dims", d.key]} noStyle>
                                {d.options
                                  ? <Select showSearch placeholder={d.label} style={{ width: `${100 / sh.dims.length}%` }} options={d.options.map((o) => ({ value: o, label: `${o}` }))} />
                                  : <InputNumber min={0} controls={false} placeholder={d.label.replace(/ mm$/, "")} style={{ width: `${100 / sh.dims.length}%` }} />}
                              </Form.Item>))}
                          </Space.Compact>
                        </Form.Item>
                        {!sh.plate && <Form.Item name={[f.name, "dims", "len"]} label="Length / pc" className={sh.dims.length > 1 ? "c3" : "c4"}><InputNumber min={0} controls={false} style={{ width: "100%" }} placeholder="6" addonAfter="m" /></Form.Item>}
                        <Form.Item name={[f.name, "dims", "nos"]} label="Pieces" className={sh.plate ? "c6" : sh.dims.length > 1 ? "c3" : "c4"}><InputNumber min={0} precision={0} style={{ width: "100%" }} placeholder="0" addonAfter="pcs" /></Form.Item>
                      </>}
                      <div className="c4">
                      <Form.Item name={[f.name, "qty"]} label={sh ? "Quantity (auto)" : "Quantity"} extra={<SourceTag p={prov} field={`lines[${f.name}].qty`} value={lines[f.name]?.qty} />} rules={[{ required: true, message: "Enter qty" }, { type: "number", min: 0.001, message: "Must be > 0" }]}>
                        <InputNumber placeholder="0" min={0.001} precision={3} style={{ width: "100%" }}
                          addonAfter={<Form.Item name={[f.name, "uomId"]} noStyle>
                            <Select showSearch optionFilterProp="label" variant="borderless" style={{ width: 96 }} disabled={!base} placeholder={base?.code ?? "Unit"}
                              popupMatchSelectWidth={180}
                              onChange={() => form.setFieldValue(["lines", f.name, "factor"], undefined)}
                              options={[...(it?.units ?? []).map((u: any) => ({ value: u.id, label: u.code })),
                                ...(uoms.data ?? []).filter((u) => !(it?.units ?? []).some((x: any) => x.id === u.id)).map((u) => ({ value: u.id, label: u.code }))]} />
                          </Form.Item>} />
                      </Form.Item>
                      {!known && !steelConv && <Form.Item name={[f.name, "factor"]} label={`1 ${unitCode ?? ""} =`} rules={[{ required: true, message: `How many ${base?.code}?` }]}
                        style={{ marginTop: -8 }}>
                        <InputNumber min={0.000001} style={{ width: "100%" }} placeholder="e.g. 50" addonAfter={base?.code} />
                      </Form.Item>}
                      </div>
                      <Form.Item name={[f.name, "wbsId"]} label="WBS (optional)" className="c4">
                        <Select showSearch allowClear optionFilterProp="label" placeholder="General (not allocated)" options={(wbs.data ?? []).filter((w) => w.parent && w.is_active).map((w) => ({ value: w.id, label: `${w.code} ${w.name}` }))} />
                      </Form.Item>
                      {kind.key === "machine" && <>
                        <div className="c12 mr-machine-title">Machine technical specification{ln.spec && !MACHINE_DIMS.some((d) => ln.dims?.[d.key]) ? <small> · saved: {ln.spec}</small> : null}</div>
                        {MACHINE_DIMS.map((d) => (
                          <Form.Item key={d.key} name={[f.name, "dims", d.key]} label={d.label.replace(/ e\.g\..*/, "")} className={`c${d.span ?? 4}`}
                            rules={d.key === "cap" ? [{ required: true, message: "Capacity / size of the machine" }] : undefined}>
                            {d.choices ? <Select allowClear placeholder="Choose" options={d.choices.map((c) => ({ value: c, label: c }))} />
                              : <Input maxLength={d.key === "work" ? 120 : 60} placeholder={d.key === "cap" ? machineHint(it?.name) : d.label.includes("e.g.") ? d.label.replace(/^.* e\.g\. /, "e.g. ") : ""} />}
                          </Form.Item>))}
                      </>}
                      {!sh && kind.key !== "machine" && kind.dims.length > 0 && <Form.Item label="Size" className="c4" extra={ln.spec && !ln.calcNote && !kind.dims.some((d) => ln.dims?.[d.key] != null) ? `Saved: ${ln.spec}` : undefined}>
                      <Space.Compact className="mr-size">
                        {kind.dims.map((d) => (
                          <Form.Item key={d.key} name={[f.name, "dims", d.key]} noStyle>
                            {TEXT_DIM.includes(d.key)
                              ? <Input placeholder={d.label} style={{ width: `${100 / kind.dims.length}%` }} />
                              : <InputNumber min={0} controls={false} placeholder={d.label} style={{ width: `${100 / kind.dims.length}%` }} />}
                          </Form.Item>))}
                      </Space.Compact>
                      </Form.Item>}
                      {(kind.grades.length > 0 || kind.gradeLabel) && <Form.Item name={[f.name, "grade"]} label={kind.gradeLabel ?? "Grade"} className="c4">
                        <AutoComplete allowClear placeholder={kind.grades[0] ? `e.g. ${kind.grades[0]}` : "Type"} options={kind.grades.map((g) => ({ value: g }))} filterOption={(i, o) => String(o?.value).toLowerCase().includes(i.toLowerCase())} />
                      </Form.Item>}
                      <Form.Item name={[f.name, "usage"]} label="Consumable?" className="c4">
                        <Select allowClear placeholder="Choose" options={[{ value: "consumable", label: "Consumable (used up)" }, { value: "non_consumable", label: "Non-consumable (returnable)" }]} />
                      </Form.Item>
                      <Form.Item name={[f.name, "remarks"]} label="Remarks" className={`c${remarkSpan}`}><Input maxLength={200} placeholder="Optional" /></Form.Item>
                      <Form.Item name={[f.name, "calcNote"]} hidden><Input /></Form.Item>
                      <Form.Item name={[f.name, "spec"]} hidden><Input /></Form.Item>
                      </div>
                      {sh && <div className="mr-weight">
                        {w ? <><span>{sh.plate ? "Per piece" : "Per metre"} <b>{kgFmt(w.unit)} kg</b></span>
                          {!sh.plate && <span>Per piece <b>{kgFmt(w.perPiece)} kg</b></span>}
                          <span className="tot">{w.pieces ? <>Total <b>{kgFmt(w.kg)} kg</b> · {kgFmt(w.kg / 1000)} MT · {w.pieces} pcs</> : <em>Enter pieces to get the total</em>}</span></>
                          : <span>Fill {sh.dims.map((d) => d.label.replace(/ mm$/, "")).join(", ")}{sh.plate ? "" : ", length"} to get the weight</span>}
                      </div>}
                      {ln.calcNote && !sh && <div className="mr-calc-note"><CalculatorOutlined /> {ln.calcNote}</div>}
                      </div>
                    </div>
                  );
                })}
                <Button type="dashed" block icon={<PlusOutlined />} className="mr-add" onClick={() => add()}>Add material</Button>
              </div>
            )}
          </Form.List>
        </Card>
        </div>

        <aside className="mr-side">
          <Card className="card mr-summary" title="Summary">
            <dl>
              <dt>Site</dt><dd>{recordSite?.name ?? recordProject?.name ?? "—"}{recordProject && <small>{recordProject.code}</small>}</dd>
              <dt>Required by</dt><dd>{needBy ? <>{dayjs(needBy).format("DD MMM YYYY")}<small>{dayjs(needBy).startOf("day").diff(dayjs().startOf("day"), "day") === 0 ? "today" : `in ${dayjs(needBy).startOf("day").diff(dayjs().startOf("day"), "day")} days`}</small></> : "—"}</dd>
              <dt>Materials</dt><dd>{summary.items} of {lines.length} line{lines.length === 1 ? "" : "s"} filled</dd>
              {summary.kg > 0 && <><dt>Steel weight</dt><dd className="big">{kgFmt(summary.kg)} kg<small>{kgFmt(summary.kg / 1000)} MT</small></dd></>}
              {summary.files > 0 && <><dt>Attachments</dt><dd>{summary.files}</dd></>}
            </dl>
            <Form.Item name="notes" label="Note for approver" style={{ marginBottom: 16 }}><Input.TextArea rows={3} placeholder="Delivery instructions or anything the approver should know" /></Form.Item>
            {reviewEdit
              ? <Button type="primary" htmlType="submit" block size="large" loading={saving} disabled={!recordProject || items.isLoading || wbs.isLoading}>Save changes</Button>
              : <>
                <Button type="primary" block size="large" loading={saving} disabled={!recordProject || items.isLoading || wbs.isLoading}
                  onClick={() => { sendNow.current = true; form.submit(); }}>Submit for approval</Button>
                <Button block style={{ marginTop: 8 }} disabled={saving || !recordProject || items.isLoading || wbs.isLoading}
                  onClick={() => { sendNow.current = false; form.submit(); }}>Save draft</Button>
              </>}
            <Button block type="text" onClick={() => nav(-1)} style={{ marginTop: 6 }}>Cancel</Button>
          </Card>
        </aside>
        </div>

        <Modal open={!!newItem} title="Request a new item" okText="Send for approval" onOk={addItem} confirmLoading={addingItem} onCancel={() => setNewItem(null)}
          okButtonProps={{ disabled: !newItem?.name?.trim() || !newItem?.uomId }} destroyOnClose>
          <Form layout="vertical" component="div">
            <Form.Item label="Item name" required><Input autoFocus value={newItem?.name} maxLength={200} placeholder="e.g. MS chequered plate 6 mm"
              onChange={(e) => setNewItem((n) => n && { ...n, name: e.target.value })} /></Form.Item>
            <Form.Item label="Unit" required style={{ marginBottom: 4 }}><Select showSearch optionFilterProp="label" placeholder="Choose unit" value={newItem?.uomId}
              onChange={(v) => setNewItem((n) => n && { ...n, uomId: v })} options={(uoms.data ?? []).map((u) => ({ value: u.id, label: `${u.code} — ${u.name}` }))} /></Form.Item>
            <div style={{ color: "#888C97", fontSize: 12 }}>It goes to stores for approval; it joins the item master only after they approve it (they set the code, category and HSN). You can use it on this request now — the request is approved after the item.</div>
          </Form>
        </Modal>
        <WeightCalc open={calcFor != null} shape={calcFor != null ? itemKind(itemMap[lines[calcFor]?.itemId]).shape : undefined}
          init={calcFor != null ? lines[calcFor]?.dims : undefined}
          onClose={() => setCalcFor(null)} onUse={(r) => calcFor != null && applyCalc(calcFor, r)} />
      </Form>
    </>
  );
}

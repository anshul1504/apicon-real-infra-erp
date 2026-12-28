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
import { autoWeight, itemKind, specText } from "../lib/itemSpec";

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
  const itemMap = useMemo(() => Object.fromEntries((items.data ?? []).filter(i => i.is_active).map((i) => [i.id, i])), [items.data]);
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

  useEffect(() => {
    const d = existing.data;
    if (d && !initialized.current) { initialized.current = true; baseVersion.current = d.version; form.setFieldsValue({ needBy: dayjs(d.needBy), purpose: d.purpose, notes: d.notes, siteId: d.site?.id,
      lines: d.lines.map((l: any) => ({ itemId: l.item.id, uomId: l.uomId, grade: l.grade || undefined, spec: l.spec || "",
        dims: { l: l.length != null ? Number(l.length) : undefined, w: l.width != null ? Number(l.width) : undefined, t: l.thickness != null ? Number(l.thickness) : undefined },
        wbsId: l.wbs.id, qty: Number(l.qty), remarks: l.remarks })) }); }
  }, [existing.data]);
  useEffect(() => {
    const f = draft.data?.fields;
    if (f && !initialized.current) { initialized.current = true; const v = { needBy: f.needBy ? dayjs(f.needBy) : dayjs().add(3, "day"), purpose: f.purpose,
      lines: (f.lines ?? []).map((l: any) => ({ itemId: l.itemId, wbsId: l.wbsId, qty: Number(l.qty), remarks: l.remarks })) }; form.setFieldsValue(v); prov.mark(v, "assistant", draft.data?.id); }
  }, [draft.data]);

  // Only the size fields that fit the item are sent; the readable size text is saved with the line.
  const lineSize = (l: any) => {
    const k = itemKind(itemMap[l.itemId]), d = l.dims ?? {};
    const board = BOARD.includes(k.key) ? Object.fromEntries([["length", d.l], ["width", d.w], ["thickness", d.t]]
      .filter(([, x]) => x != null && x !== "").map(([n, x]) => [n, Number(x).toFixed(2)])) : {};
    const typed = k.dims.some((x) => d[x.key] != null && d[x.key] !== "");
    return { ...board, grade: k.grades.length || k.gradeLabel ? l.grade || "" : "", spec: typed || l.calcNote ? specText(k, d, l.calcNote) : (l.spec || "") };
  };
  // kg → quantity in the item's own unit (kg / MT / nos / m); other units switch the line to kg.
  const qtyFor = (it: any, kg: number, pieces: number, lengthM: number) => {
    const unit = (it?.baseUom?.code ?? "").toUpperCase().replace(/[^A-Z]/g, "");
    const kgUnit = (it?.units ?? []).find((u: any) => /^KGS?$/i.test(u.code)) ?? (uoms.data ?? []).find((u) => /^KGS?$/i.test(u.code));
    let qty = kg, uomId: string | undefined = it?.baseUom?.id;
    if (["MT", "T", "TON", "TONNE", "TONS"].includes(unit)) qty = kg / 1000;
    else if (["NOS", "NO", "PCS", "PC", "EA", "EACH"].includes(unit)) qty = pieces;
    else if (["M", "MTR", "RMT", "RM", "METER", "METRE"].includes(unit)) qty = lengthM * pieces;
    else if (!["KG", "KGS"].includes(unit)) uomId = kgUnit?.id;
    return { qty: Math.round(qty * 1000) / 1000, uomId, factor: undefined };
  };
  // Size typed on a steel line → weight and quantity fill themselves.
  const autoCalc = (changed: any) => {
    (changed?.lines ?? []).forEach((c: any, i: number) => {
      if (!c?.dims) return;
      const l = form.getFieldValue(["lines", i]) ?? {}, it = itemMap[l.itemId], k = itemKind(it), w = autoWeight(k, l.dims);
      if (!w) { if (l.calcNote?.startsWith("Auto")) form.setFieldValue(["lines", i, "calcNote"], undefined); return; }
      form.setFieldValue(["lines", i], { ...l, calcNote: `Auto: ${w.pieces} pcs ≈ ${kgFmt(w.kg)} kg (${kgFmt(w.kg / 1000)} MT, MS 7850)`, ...qtyFor(it, w.kg, w.pieces, w.lengthM) });
    });
  };
  // Calculator result → size fields + quantity in the item's unit (kg / MT / nos / m).
  const applyCalc = (name: number, r: CalcResult) => {
    const l = form.getFieldValue(["lines", name]) ?? {}, it = itemMap[l.itemId], k = itemKind(it);
    const dims: any = { ...(l.dims ?? {}) };
    for (const d of k.dims) {
      if (d.key === "len") dims.len = r.lengthM; else if (d.key === "nos") dims.nos = r.pieces; else if (d.key in r.dims) dims[d.key] = r.dims[d.key];
      else if (d.key === "size") dims.size = Object.values(r.dims).join("×");
    }
    form.setFieldValue(["lines", name], { ...l, dims, calcNote: r.text, ...qtyFor(it, r.kg, r.pieces, r.lengthM) });
    setCalcFor(null);
  };

  const addItem = async () => {
    if (!newItem || addingItem) return;
    setAddingItem(true);
    try {
      const it = await api<any>("/items/quick", { method: "POST", body: { name: newItem.name, uomId: newItem.uomId } });
      qc.setQueryData(["items"], (old: any[] | undefined) => (old ?? []).some((x) => x.id === it.id) ? old : [...(old ?? []), it]);
      const l = form.getFieldValue(["lines", newItem.line]) ?? {};
      form.setFieldValue(["lines", newItem.line], { ...l, itemId: it.id, uomId: undefined, factor: undefined, dims: {}, grade: undefined, calcNote: undefined, spec: "" });
      message.success(it.existing ? `Already in the list: ${it.code} — ${it.name}` : `Item added: ${it.code} — ${it.name}`);
      setNewItem(null);
    } catch (e) { message.error(errorText(e)); } finally { setAddingItem(false); }
  };

  const save = async (v: any) => {
    if (!recordProject || saving) return;
    setError("");
    if (v.lines.some((l: any) => !itemMap[l.itemId])) { setError("Reload the item catalogue before saving."); return; }
    setSaving(true);
    const built = prov.build({ needBy: v.needBy, purpose: v.purpose, notes: v.notes, lines: v.lines });
    metrics.counts(built, prov.sources());
    const body = {
      siteId: recordSite?.id, needBy: v.needBy.format("YYYY-MM-DD"), purpose: v.purpose || "", notes: v.notes || "",
      lines: v.lines.map((l: any) => ({ itemId: l.itemId, uomId: l.uomId || itemMap[l.itemId].baseUom.id, wbsId: l.wbsId,
        ...(l.factor ? { factor: Number(l.factor).toFixed(6) } : {}), ...lineSize(l),
        qty: Number(l.qty).toFixed(3), remarks: l.remarks || "" })),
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
      message.success(bad ? `Draft saved · ${bad} attachment(s) failed, add them on the request` : "Draft saved");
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
      {draft.isError && <Alert type="warning" showIcon style={{ marginBottom: 16 }} message={errorText(draft.error)} />}
      {existing.isError && <Alert type="error" message={errorText(existing.error)} style={{ marginBottom: 16 }} />}
      <Form form={form} disabled={saving || !!id && (!existing.data || !existing.data.permissions.edit)} layout="vertical" onFinish={save} onFinishFailed={() => setTriedSave(true)} requiredMark onValuesChange={(ch) => { metrics.touched(); autoCalc(ch); }}
        initialValues={{ needBy: dayjs().add(3, "day"), lines: [{}] }}>
        <Card className="card" title="Request details" style={{ marginBottom: 16 }}>
          {!id && !projects.length && (me?.roles?.some((r: string) => ["SUPER_ADMIN", "ORG_ADMIN", "PMO_PLANNER"].includes(r))
            ? <Alert type="warning" showIcon style={{ marginBottom: 16 }} message="No project created yet"
              description="Material requests are raised against a project. Create the project first (Projects → Project master), then come back."
              action={<Button type="primary" size="small" onClick={() => nav("/projects/master/new")}>Create project</Button>} />
            : <Alert type="warning" showIcon style={{ marginBottom: 16 }} message="No project is open for you"
              description="Ask the administrator to create the project or give you access to it (Settings → Users → Projects)." />)}
          <Row gutter={16}>
            <Col xs={24} md={12}>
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
          </Row>
          <Row gutter={16}>
            <Col xs={24} md={8}>
              <Form.Item name="needBy" label={<>Required by<SourceTag p={prov} field="needBy" value={needBy} /></>} rules={[{ required: true, message: "Select a date" }]}>
                <DatePicker format="DD MMM YYYY" style={{ width: "100%" }} disabledDate={(d) => d.isBefore(dayjs(), "day")} />
              </Form.Item>
            </Col>
            <Col xs={24} md={16}>
              <Form.Item name="purpose" label={<>Purpose<SourceTag p={prov} field="purpose" value={purpose} /></>}><Input maxLength={200} placeholder="e.g. Slab casting, 3rd floor" /></Form.Item>
            </Col>
          </Row>
        </Card>

        <Card className="card" title="Materials" extra={<span style={{ color: "#888C97", fontSize: 13 }}>{lines.length} line{lines.length === 1 ? "" : "s"}</span>} style={{ marginBottom: 16 }}>
          <Form.List name="lines">
            {(fields, { add, remove }) => (
              <div className="mr-lines">
                {(fieldsKeys.current = fields.map((x) => x.key), null)}
                {fields.map((f, idx) => {
                  const it = itemMap[lines[f.name]?.itemId], base = it?.baseUom;
                  const unitId = lines[f.name]?.uomId || base?.id;
                  const known = !base || unitId === base.id || (it.units ?? []).some((u: any) => u.id === unitId);
                  const unitCode = (uoms.data ?? []).find((u) => u.id === unitId)?.code;
                  const kind = itemKind(it), ln = lines[f.name] ?? {};
                  return (
                    <div className="mr-line" key={f.key}>
                      <div className="mr-line-top">
                      <span className="no">{idx + 1}</span>
                      <Form.Item name={[f.name, "itemId"]} label="Item" rules={[{ required: true, message: "Select item" }]} extra={<SourceTag p={prov} field={`lines[${f.name}].itemId`} value={lines[f.name]?.itemId} />}>
                        <Select showSearch placeholder="Search item" optionFilterProp="label" loading={items.isLoading}
                          onSearch={setItemSearch} onDropdownVisibleChange={(o) => { if (!o) setItemSearch(""); }}
                          dropdownRender={(menu) => (<>{menu}<Divider style={{ margin: "4px 0" }} />
                            <Button type="link" icon={<PlusOutlined />} block style={{ textAlign: "left" }}
                              onMouseDown={(e) => e.preventDefault()}
                              onClick={() => setNewItem({ line: f.name, name: itemSearch.trim() })}>
                              {itemSearch.trim() ? `Add "${itemSearch.trim()}" as new item` : "Item not in list? Add new item"}</Button></>)}
                          onChange={() => { const l = form.getFieldValue(["lines", f.name]) ?? {}; form.setFieldValue(["lines", f.name], { ...l, uomId: undefined, factor: undefined, dims: {}, grade: undefined, calcNote: undefined, spec: "" }); }}
                          options={withRecent((items.data ?? []).filter(i => i.is_active).map((i) => ({ value: i.id, label: `${i.code} — ${i.name}` })), recentItems.items)} />
                      </Form.Item>
                      {kind.shape ? <Tooltip title="Weight calculator"><Button icon={<CalculatorOutlined />} onClick={() => setCalcFor(f.name)}>Calc</Button></Tooltip> : null}
                      <Upload multiple showUploadList={false} beforeUpload={(file) => { setLineFiles((m) => ({ ...m, [f.key]: [...(m[f.key] ?? []), file] })); return false; }}>
                        <Tooltip title={(lineFiles[f.key] ?? []).map((x) => x.name).join(", ") || "Attach photo / drawing / spec"}>
                          <Button icon={<PaperClipOutlined />}>{lineFiles[f.key]?.length ? `${lineFiles[f.key].length} file${lineFiles[f.key].length > 1 ? "s" : ""}` : "Attach"}</Button>
                        </Tooltip>
                      </Upload>
                      <Button type="text" danger icon={<DeleteOutlined />} disabled={fields.length === 1} onClick={() => remove(f.name)} />
                      </div>
                      <div className="mr-line-detail" style={{ display: lines[f.name]?.itemId ? undefined : "none" }}>
                      <Form.Item name={[f.name, "wbsId"]} label="WBS" rules={[{ required: true, message: "Select WBS" }]}>
                        <Select placeholder="Select WBS" options={(wbs.data ?? []).filter((w) => w.parent && w.is_active).map((w) => ({ value: w.id, label: `${w.code} ${w.name}` }))} />
                      </Form.Item>
                      <div>
                      <Form.Item name={[f.name, "qty"]} label="Quantity" extra={<SourceTag p={prov} field={`lines[${f.name}].qty`} value={lines[f.name]?.qty} />} rules={[{ required: true, message: "Enter qty" }, { type: "number", min: 0.001, message: "Must be > 0" }]}>
                        <InputNumber placeholder="0" min={0.001} precision={3} style={{ width: "100%" }}
                          addonAfter={<Form.Item name={[f.name, "uomId"]} noStyle>
                            <Select showSearch optionFilterProp="label" variant="borderless" style={{ width: 96 }} disabled={!base} placeholder={base?.code ?? "Unit"}
                              popupMatchSelectWidth={180}
                              onChange={() => form.setFieldValue(["lines", f.name, "factor"], undefined)}
                              options={[...(it?.units ?? []).map((u: any) => ({ value: u.id, label: u.code })),
                                ...(uoms.data ?? []).filter((u) => !(it?.units ?? []).some((x: any) => x.id === u.id)).map((u) => ({ value: u.id, label: u.code }))]} />
                          </Form.Item>} />
                      </Form.Item>
                      {!known && <Form.Item name={[f.name, "factor"]} label={`1 ${unitCode ?? ""} =`} rules={[{ required: true, message: `How many ${base?.code}?` }]}
                        style={{ marginTop: -8 }}>
                        <InputNumber min={0.000001} style={{ width: "100%" }} placeholder="e.g. 50" addonAfter={base?.code} />
                      </Form.Item>}
                      </div>
                      {kind.dims.length > 0 && <Form.Item label="Size" className="wide" extra={ln.spec && !ln.calcNote && !kind.dims.some((d) => ln.dims?.[d.key] != null) ? `Saved: ${ln.spec}` : undefined}>
                      <Space.Compact className="mr-size">
                        {kind.dims.map((d) => (
                          <Form.Item key={d.key} name={[f.name, "dims", d.key]} noStyle>
                            {TEXT_DIM.includes(d.key)
                              ? <Input placeholder={d.label} style={{ width: `${100 / kind.dims.length}%` }} />
                              : <InputNumber min={0} controls={false} placeholder={d.label} style={{ width: `${100 / kind.dims.length}%` }} />}
                          </Form.Item>))}
                      </Space.Compact>
                      </Form.Item>}
                      {(kind.grades.length > 0 || kind.gradeLabel) && <Form.Item name={[f.name, "grade"]} label={kind.gradeLabel ?? "Grade"}>
                        <AutoComplete allowClear placeholder={kind.grades[0] ? `e.g. ${kind.grades[0]}` : "Type"} options={kind.grades.map((g) => ({ value: g }))} filterOption={(i, o) => String(o?.value).toLowerCase().includes(i.toLowerCase())} />
                      </Form.Item>}
                      <Form.Item name={[f.name, "remarks"]} label="Remarks"><Input maxLength={200} placeholder="Optional" /></Form.Item>
                      <Form.Item name={[f.name, "calcNote"]} hidden><Input /></Form.Item>
                      <Form.Item name={[f.name, "spec"]} hidden><Input /></Form.Item>
                      {ln.calcNote && <div className="full mr-calc-note"><CalculatorOutlined /> {ln.calcNote}</div>}
                      </div>
                    </div>
                  );
                })}
                <div className="lines-foot"><Button type="dashed" icon={<PlusOutlined />} onClick={() => add()}>Add material</Button></div>
              </div>
            )}
          </Form.List>
        </Card>

        <Modal open={!!newItem} title="Add new item" okText="Add item" onOk={addItem} confirmLoading={addingItem} onCancel={() => setNewItem(null)}
          okButtonProps={{ disabled: !newItem?.name?.trim() || !newItem?.uomId }} destroyOnClose>
          <Form layout="vertical" component="div">
            <Form.Item label="Item name" required><Input autoFocus value={newItem?.name} maxLength={200} placeholder="e.g. MS chequered plate 6 mm"
              onChange={(e) => setNewItem((n) => n && { ...n, name: e.target.value })} /></Form.Item>
            <Form.Item label="Unit" required style={{ marginBottom: 4 }}><Select showSearch optionFilterProp="label" placeholder="Choose unit" value={newItem?.uomId}
              onChange={(v) => setNewItem((n) => n && { ...n, uomId: v })} options={(uoms.data ?? []).map((u) => ({ value: u.id, label: `${u.code} — ${u.name}` }))} /></Form.Item>
            <div style={{ color: "#888C97", fontSize: 12 }}>Code is given automatically (NEW-…). Stores can fix the category and HSN later in Item master.</div>
          </Form>
        </Modal>
        <WeightCalc open={calcFor != null} shape={calcFor != null ? itemKind(itemMap[lines[calcFor]?.itemId]).shape : undefined}
          onClose={() => setCalcFor(null)} onUse={(r) => calcFor != null && applyCalc(calcFor, r)} />
        <Card className="card" title="Notes">
          <Form.Item name="notes" style={{ marginBottom: 0 }}><Input.TextArea rows={3} placeholder="Delivery instructions or any other details for the approver" /></Form.Item>
          <div className="form-actions">
            <Button onClick={() => nav(-1)}>Cancel</Button>
            <Button type="primary" htmlType="submit" loading={saving} disabled={!recordProject || items.isLoading || wbs.isLoading}>Save draft</Button>
          </div>
        </Card>
      </Form>
    </>
  );
}

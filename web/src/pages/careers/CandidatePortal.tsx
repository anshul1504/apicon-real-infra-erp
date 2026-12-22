import { useEffect, useRef, useState } from "react";
import { App, Button, Checkbox, Input, Modal, Result, Spin, Tag } from "antd";
import { CheckCircleFilled, ClockCircleOutlined, CloseCircleFilled, CloudUploadOutlined, FileDoneOutlined, PrinterOutlined, WarningFilled } from "@ant-design/icons";
import { useParams } from "react-router-dom";
import dayjs from "dayjs";
import { api, errorText } from "../../lib/api";
import Countdown from "../../components/Countdown";

type Doc = { code: string; label: string; required: boolean; status: string; note: string; fileName: string; uploadedAt?: string };
type State = { company: string; name: string; firstName: string; role: string; step: string; ref: string; location: string;
  offer?: { letter: string; sentAt: string; expiresAt: string; answeredAt?: string; signedName: string; open: boolean };
  joining?: { letter: string; date: string; until: string; open: boolean; status: string; documents: Doc[] } };

const STEPS = [["offer", "Offer"], ["accepted", "Accepted"], ["documents", "Documents"], ["confirmed", "Joining confirmed"]];
const DOC_TAG: Record<string, [string, string]> = { pending: ["default", "Not uploaded"], submitted: ["blue", "Uploaded · being checked"], verified: ["green", "Verified"], rejected: ["red", "Upload again"] };

/** Candidate's personal page from the HR mail: offer letter (accept within 7 days), joining letter and document upload. No login. */
export default function CandidatePortal() {
  const { token = "" } = useParams();
  const { message } = App.useApp();
  const [d, setD] = useState<State | null>(null), [err, setErr] = useState("");
  const [accepting, setAccepting] = useState(false), [declining, setDeclining] = useState(false);
  const [name, setName] = useState(""), [agree, setAgree] = useState(false), [reason, setReason] = useState(""), [busy, setBusy] = useState(false);
  const [uploading, setUploading] = useState<string>();
  const fileIn = useRef<HTMLInputElement>(null), target = useRef("");
  const base = `/public/join/${encodeURIComponent(token)}`;

  useEffect(() => { document.title = "Your offer · Apicon"; api<State>(base, { anon: true }).then(setD).catch(e => setErr(errorText(e))); }, [base]);

  const answer = async (accept: boolean) => {
    setBusy(true);
    try { setD(await api<State>(`${base}/offer`, { method: "POST", anon: true, body: accept ? { accept: true, name } : { accept: false, reason } })); setAccepting(false); setDeclining(false); window.scrollTo({ top: 0, behavior: "smooth" }); }
    catch (e) { message.error(errorText(e)); } finally { setBusy(false); }
  };
  const pick = (code: string) => { target.current = code; fileIn.current?.click(); };
  const upload = async (f: File) => {
    if (f.size > 10 * 1048576) { message.error("Choose a file up to 10 MB"); return; }
    const code = target.current; setUploading(code);
    const body = new FormData(); body.append("code", code); body.append("file", f);
    try { setD(await api<State>(`${base}/documents`, { method: "POST", anon: true, body })); message.success("Uploaded"); }
    catch (e) { message.error(errorText(e)); } finally { setUploading(undefined); }
  };

  const top = <header className="vq-top jp-noprint"><img src="/logo.png" alt="" /><div><b>{d?.company || "Apicon Real Infra"}</b><span>Careers · {d?.ref || "your application"}</span></div></header>;
  if (err) return <div className="vq">{top}<main className="vq-main"><Result status="warning" title="This link does not work" subTitle={err} /></main></div>;
  if (!d) return <div className="vq">{top}<div className="vq-load"><Spin size="large" /></div></div>;

  const at = STEPS.findIndex(s => s[0] === d.step);
  const docs = d.joining?.documents ?? [];
  const left = docs.filter(x => x.required && !["submitted", "verified"].includes(x.status)).length;
  return <div className="vq jp">
    {top}
    <main className="vq-main jp-main">
      <section className="vq-hero jp-hero jp-noprint">
        <div><small>Hello {d.firstName},</small><h1>{d.role}</h1><div className="vq-meta"><span>{d.location}</span><span>Ref {d.ref}</span></div></div>
        {at >= 0 && <ol className="jp-steps">{STEPS.map(([k, l], i) => <li key={k} className={i < at ? "done" : i === at ? "now" : ""}><i>{i < at ? "✓" : i + 1}</i>{l}</li>)}</ol>}
      </section>

      {d.step === "offer" && d.offer && <>
        <div className="jp-bar jp-noprint"><span><ClockCircleOutlined /> Please answer by {dayjs(d.offer.expiresAt).format("DD MMM YYYY, h:mm A")}</span><Countdown to={d.offer.expiresAt} compact /></div>
        <Letter title="Offer of employment" text={d.offer.letter} date={d.offer.sentAt} />
        <div className="jp-actions jp-noprint">
          <Button type="primary" size="large" icon={<CheckCircleFilled />} onClick={() => { setName(d.name); setAgree(false); setAccepting(true); }}>Accept offer</Button>
          <Button size="large" onClick={() => setDeclining(true)}>Decline</Button>
          <Button size="large" type="text" icon={<PrinterOutlined />} onClick={() => window.print()}>Print / save PDF</Button>
        </div>
      </>}

      {d.step === "accepted" && <Result className="jp-card" status="success" title="You accepted the offer" subTitle={`Thank you, ${d.firstName}. HR will send your joining letter and the list of documents on this page and by email.`} />}

      {d.step === "documents" && d.joining && <>
        <div className={`jp-bar jp-noprint ${left ? "" : "ok"}`}>{left
          ? <span><WarningFilled /> Upload {left} more required document{left > 1 ? "s" : ""} by {dayjs(d.joining.until).format("DD MMM YYYY")}</span>
          : <span><CheckCircleFilled /> All required documents are uploaded. HR is checking them.</span>}
          <b>Joining {dayjs(d.joining.date).format("ddd DD MMM YYYY")}</b></div>
        <section className="jp-card jp-noprint">
          <h2>Your documents</h2><p className="muted">Photo (JPG / PNG) or PDF, up to 10 MB each. On a phone you can take a photo directly.</p>
          <div className="jp-docs">{docs.map(x => <div key={x.code} className={`jp-doc ${x.status}`}>
            <span className="ic">{x.status === "verified" ? <CheckCircleFilled /> : x.status === "rejected" ? <CloseCircleFilled /> : <FileDoneOutlined />}</span>
            <div><b>{x.label}{x.required ? "" : <small> · if you have it</small>}</b>
              <small>{x.fileName ? `${x.fileName.replace(`${x.label.slice(0, 80)} - `, "")} · ${dayjs(x.uploadedAt).format("DD MMM, h:mm A")}` : "Nothing uploaded yet"}</small>
              {x.note && <em>{x.note}</em>}</div>
            <Tag color={DOC_TAG[x.status]?.[0]}>{DOC_TAG[x.status]?.[1]}</Tag>
            {x.status !== "verified" && d.joining!.open && <Button icon={<CloudUploadOutlined />} loading={uploading === x.code} onClick={() => pick(x.code)}>{x.fileName ? "Replace" : "Upload"}</Button>}
          </div>)}</div>
          <input ref={fileIn} type="file" hidden accept="image/jpeg,image/png,image/webp,application/pdf" onChange={e => { const f = e.target.files?.[0]; e.target.value = ""; if (f) upload(f); }} />
        </section>
        <Letter title="Joining letter" text={d.joining.letter} />
        {d.offer && <Letter title="Your offer letter" text={d.offer.letter} date={d.offer.sentAt} signed={d.offer.signedName} small />}
      </>}

      {d.step === "confirmed" && <>
        <Result className="jp-card jp-noprint" status="success" title="Your joining is confirmed" subTitle={`Please report on ${dayjs(d.joining?.date).format("dddd, DD MMM YYYY")} at ${d.location}, 9:30 AM, with your original documents. Welcome to ${d.company}!`} />
        {d.joining && <Letter title="Joining letter" text={d.joining.letter} />}
        {d.offer && <Letter title="Offer letter" text={d.offer.letter} date={d.offer.sentAt} signed={d.offer.signedName} small />}
      </>}

      {["lapsed", "declined", "closed"].includes(d.step) && <Result className="jp-card" status="info"
        title={d.step === "lapsed" ? "This offer has lapsed" : d.step === "declined" ? "You declined this offer" : "Nothing to do here right now"}
        subTitle={d.step === "lapsed" ? "The offer was not accepted within 7 days. Please contact HR if you are still interested." : d.step === "declined" ? "Thank you for letting us know. We wish you the very best." : "HR will mail you when there is something for you to see."} />}
    </main>
    <footer className="vq-foot jp-noprint">This page is personal to you. Do not share the link. · Powered by BridgeLink</footer>

    <Modal open={accepting} title="Accept the offer" okText="Accept offer" onCancel={() => setAccepting(false)} onOk={() => answer(true)} confirmLoading={busy}
      okButtonProps={{ disabled: !agree || name.trim().length < 3 }}>
      <p>Type your full name. It is recorded as your signature on the offer letter, with the date and time.</p>
      <Input size="large" value={name} onChange={e => setName(e.target.value)} placeholder="Full name" maxLength={160} autoFocus />
      <Checkbox className="jp-agree" checked={agree} onChange={e => setAgree(e.target.checked)}>I have read the offer letter and accept its terms.</Checkbox>
    </Modal>
    <Modal open={declining} title="Decline the offer" okText="Decline offer" okButtonProps={{ danger: true }} onCancel={() => setDeclining(false)} onOk={() => answer(false)} confirmLoading={busy}>
      <p>Are you sure? You cannot accept it later from this page.</p>
      <Input.TextArea rows={3} value={reason} onChange={e => setReason(e.target.value)} placeholder="Reason (optional) — helps us improve" maxLength={400} />
    </Modal>
  </div>;
}

function Letter({ title, text, date, signed, small }: { title: string; text: string; date?: string; signed?: string; small?: boolean }) {
  return <article className={`jp-letter ${small ? "small" : ""}`}>
    <header><h2>{title}</h2>{date && <span>{dayjs(date).format("DD MMM YYYY")}</span>}</header>
    {text.split(/\n{2,}/).map((p, i) => <p key={i}>{p.split("\n").map((l, j) => <span key={j}>{j > 0 && <br />}{l}</span>)}</p>)}
    {signed && <div className="jp-signed"><CheckCircleFilled /> Accepted online by <b>{signed}</b></div>}
  </article>;
}

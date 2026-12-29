import {useRef,useState} from 'react';
import DocChain from "../../components/DocChain";
import { Alert, App, Button, Card, Descriptions, Empty, Form, Input, Modal, Space, Tag, Typography } from 'antd';
import { Table } from '../../components/DataTable';
import {FileSearchOutlined} from '@ant-design/icons';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {Link,useNavigate,useParams} from 'react-router-dom';
import dayjs from 'dayjs';
import {api,errorText,newKey} from '../../lib/api';
import {useRecordContext} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import DocSteps from '../../components/DocSteps';
import RecordAttachments from '../../components/RecordAttachments';
import {BASE,money,label,State,ApprovalHistory,BillActions,Flags,FLAGS,flagLabel,STEPS} from './shared';
import { PrintButton } from '../../components/PrintDoc';
const ist=(v:string)=>new Date(v).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'});
export default function BillDetail(){
 const {id}=useParams();const nav=useNavigate();const qc=useQueryClient();const {message}=App.useApp();
 const [note,setNote]=useState('');const [busy,setBusy]=useState(false);const [error,setError]=useState('');const [reversing,setReversing]=useState(false);const [reason,setReason]=useState('');const revKey=useRef(newKey());
 const q=useQuery({queryKey:['material-bill',id],queryFn:()=>api(`/material-bills/${id}`)});const d=q.data;
 useRecordContext(d?.id,d?.projectId,d?.siteId);
 const refresh=()=>['material-bill','material-bills','material-bill-sources','approvals'].forEach(k=>qc.invalidateQueries({queryKey:[k]}));
 const call=async(fn:()=>Promise<any>,ok:string)=>{setBusy(true);setError('');try{await fn();message.success(ok);setNote('');refresh();return true;}catch(e){setError(errorText(e));return false;}finally{setBusy(false);}};
 const done:Record<string,string>={match:'Three-way match refreshed',submit:'Submitted to finance for approval',approve:'Approved — AP obligation posted',return:'Returned to AP clerk',reject:'Invoice rejected',cancel:'Invoice cancelled'};
 const run=(action:string)=>call(()=>api(`/material-bills/${id}/transitions`,{method:'POST',body:{action,expectedVersion:d.version,note}}),done[action]);
 if(q.isError)return <Alert type="error" message={errorText(q.error)}/>;if(!d)return <Card loading/>;
 const codes:string[]=(d.flags??[]).map((f:any)=>f.code);const header=[...new Set(codes)];
 const decide=d.permittedTransitions.some((a:string)=>['approve','return','reject','cancel'].includes(a))||d.reversals.some((r:any)=>r.permittedTransitions.length);
 return <Space direction="vertical" className="receiving-workspace" size="middle">
 <PageHeader title={<>{d.documentNo} <State value={d.status}/>{d.status!=='draft'&&<Flags codes={codes}/>}</>} sub={`${d.vendor} · invoice ${d.invoiceNo} dated ${dayjs(d.invoiceDate).format('DD MMM YYYY')} · ${d.project}`} crumbs={[{label:'Procurement'},{label:'Material Billing',to:BASE},{label:d.documentNo}]}
  actions={<Space wrap><PrintButton to={`/print/supplier-bill/${id}`} label="Bill passing PDF"/>{d.permissions.edit&&<Button onClick={()=>nav(`${BASE}/${id}/edit`)}>Edit invoice</Button>}<BillActions actions={d.permittedTransitions} busy={busy} run={run}/>{d.permissions.reverse&&<Button danger onClick={()=>{setReason('');revKey.current=newKey();setReversing(true);}}>Request reversal</Button>}</Space>}/>
      <DocChain type="material_bill" id={id} />
 {error&&<Alert type="error" message={error} showIcon closable onClose={()=>setError('')}/>}
 <Card className="card doc-top"><DocSteps status={d.status==='reversed'?'posted':d.status} steps={STEPS}/><div className="doc-stats">
  <div><span>Invoice gross</span><b>{money(d.gross)}</b></div><div><span>Retention</span><b>{money(d.retentionAmount)}</b></div><div><span>TDS</span><b>{money(d.tdsAmount)}</b></div><div><span>Net payable</span><b>{money(d.netPayable)}</b></div></div></Card>
 {header.length>0&&['draft','on_hold','returned','in_review'].includes(d.status)&&<Alert type={d.status==='in_review'?'warning':'error'} showIcon message={d.status==='in_review'?'Submitted with explained commercial variances — approver must record a note':'Match exceptions — invoice is on hold'} description={<ul style={{margin:0,paddingLeft:18}}>{header.map(c=><li key={c}><b>{flagLabel(c)}</b> — {FLAGS[c]?.text??c}</li>)}</ul>}/>}
 {d.status==='posted'&&<Alert type="success" showIcon message={`Posted to AP${d.postedAt?` on ${ist(d.postedAt)}`:''}. Supplier payable, retention and withholding are recorded in the AP ledger.`}/>}
 {d.status==='reversed'&&<Alert type="warning" showIcon message="AP posting reversed by an approved reversal. Accepted GRN quantity is available for re-billing."/>}
 <Card className="card" title="Invoice & review"><Descriptions column={{xs:1,md:2,xl:3}}>
  <Descriptions.Item label="Supplier">{d.vendor}</Descriptions.Item><Descriptions.Item label="Vendor invoice no.">{d.invoiceNo}</Descriptions.Item><Descriptions.Item label="Invoice / due date">{dayjs(d.invoiceDate).format('DD MMM YYYY')}{d.dueDate&&` → ${dayjs(d.dueDate).format('DD MMM YYYY')}`}</Descriptions.Item>
  <Descriptions.Item label="Taxable / freight">{money(d.subtotal)} / {money(d.freight)}</Descriptions.Item><Descriptions.Item label="CGST · SGST · IGST">{money(d.cgst)} · {money(d.sgst)} · {money(d.igst)}</Descriptions.Item><Descriptions.Item label="Additional charges">{money(d.additionalCharges)}{d.chargeReason&&` — ${d.chargeReason}`}</Descriptions.Item>
  <Descriptions.Item label="Retention">{d.retentionOverride!=null?`Override ${money(d.retentionOverride)} — ${d.retentionReason}`:'PO retention %'}</Descriptions.Item><Descriptions.Item label="TDS basis">{d.tdsReference||'—'}</Descriptions.Item><Descriptions.Item label="Invoice verified by AP">{d.invoiceReviewed?<Tag color="green">Verified</Tag>:<Tag color="orange">Not yet verified</Tag>}</Descriptions.Item>
  {d.exceptionReason&&<Descriptions.Item label="Exception explanation" span={3}>{d.exceptionReason}</Descriptions.Item>}{d.notes&&<Descriptions.Item label="Notes" span={3}>{d.notes}</Descriptions.Item>}
 </Descriptions>
 {decide&&<Form layout="vertical" style={{marginTop:16}}><Form.Item label="Decision note" extra="Mandatory to return / reject, and to approve an invoice with commercial variance"><Input.TextArea aria-label="Material bill decision note" rows={3} maxLength={1000} value={note} onChange={e=>setNote(e.target.value)}/></Form.Item></Form>}
 </Card>
 <Card className="card" title="Three-way match · PO ↔ accepted GRN ↔ invoice" extra={d.policy&&<Typography.Text type="secondary">Tolerance: rate {d.policy.rateTolerancePct}% · tax ₹{d.policy.taxToleranceAmount} · freight ₹{d.policy.freightToleranceAmount}</Typography.Text>}>
 <Table rowKey="id" size="small" pagination={false} dataSource={d.lines} scroll={{x:1250}} columns={[
  {title:'Material',fixed:'left',width:230,render:(_,l:any)=><div className="vd-name"><b>{l.item}</b><small>{l.match?.poId?<Link to={`/procurement/purchase-orders/${l.match.poId}`}>{l.match.poNo}</Link>:l.match?.poNo} · {l.match?.grnId?<Link to={`/procurement/grn/${l.match.grnId}`}>{l.match.grnNo}</Link>:l.match?.grnNo}</small></div>},
  {title:'Ordered',align:'right',render:(_,l:any)=>l.match?.orderedQty??'—'},{title:'Received',align:'right',render:(_,l:any)=>l.match?.receivedQty??'—'},
  {title:'QC accepted',align:'right',render:(_,l:any)=>l.match?.acceptedQty??'—'},{title:'Billed elsewhere',align:'right',render:(_,l:any)=>l.match?.otherInvoiceQty??'—'},
  {title:'Invoiced',align:'right',render:(_,l:any)=><b>{l.qty} {l.uom}</b>},
  {title:'Rate (PO → inv.)',align:'right',render:(_,l:any)=><>{l.match?.poRate??'—'} → <b>{l.rate}</b></>},
  {title:'Freight (exp. → inv.)',align:'right',render:(_,l:any)=><>{l.match?.expectedFreight??'—'} → {l.freight}</>},
  {title:'GST (exp. → inv.)',align:'right',render:(_,l:any)=>{const e=l.match?.expectedTax??{};const exp=Number(e.cgst||0)+Number(e.sgst||0)+Number(e.igst||0);return <>{money(exp)} → {money(Number(l.cgst)+Number(l.sgst)+Number(l.igst))}</>;}},
  {title:'Amount',align:'right',render:(_,l:any)=>money(l.amount)},
  {title:'Result',render:(_,l:any)=>l.match?<Flags codes={l.match.flags??[]}/>:<span>Not matched</span>},
 ]}/></Card>
 <Card className="card" title="Invoice OCR proposal" extra={d.permissions.edit&&<Button icon={<FileSearchOutlined/>} loading={busy} onClick={()=>call(()=>api(`/material-bills/${id}/extract`,{method:'POST',body:{expectedVersion:d.version}}),'Invoice re-read — verify and re-confirm review')}>Re-read attached invoice</Button>}>
  {d.ocr?.text!=null?<><Alert type="info" showIcon message={d.ocr.notice} style={{marginBottom:12}}/>{d.ocr.proposedInvoiceNo&&<p>Proposed invoice no.: <b>{d.ocr.proposedInvoiceNo}</b>{d.ocr.proposedInvoiceNo!==d.invoiceNo&&<Tag color="orange" style={{marginLeft:8}}>differs from entered</Tag>}</p>}<pre className="ocr-text">{d.ocr.text||'No readable text found.'}</pre></>:<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={d.permissions.edit?'Not read on this bill yet — use “Re-read attached invoice”':'No OCR proposal captured on this bill'}/>}
 </Card>
 <RecordAttachments record={d.id} entity={d.entityId} editable={d.permissions.edit} ownerType="procurement.materialbill" basePath={`${BASE}/${d.id}`} backLabel="Back to invoice" title="Supplier invoice & supporting documents"/>
 <Card className="card" title="AP ledger entries">{d.apEvents.length?d.apEvents.map((e:any)=><div key={e.id} style={{marginBottom:16}}><Space style={{marginBottom:8}}><Tag color={e.kind==='reverse'||e.kind==='reversal'?'orange':'green'}>{label(e.kind)}</Tag><span>{ist(e.at)}</span></Space>
  <Table rowKey="account" size="small" pagination={false} dataSource={e.entries} columns={[{title:'Account',render:(_,r:any)=>label(r.account)},{title:'Debit',align:'right',render:(_,r:any)=>Number(r.debit)?money(r.debit):''},{title:'Credit',align:'right',render:(_,r:any)=>Number(r.credit)?money(r.credit):''}]}
   summary={()=><Table.Summary.Row><Table.Summary.Cell index={0}><b>Total</b></Table.Summary.Cell><Table.Summary.Cell index={1} align="right"><b>{money(e.debitTotal)}</b></Table.Summary.Cell><Table.Summary.Cell index={2} align="right"><b>{money(e.creditTotal)}</b></Table.Summary.Cell></Table.Summary.Row>}/></div>)
  :<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="AP is posted only after finance approval"/>}</Card>
 {d.reversals.length>0&&<Card className="card" title="Reversal requests">{d.reversals.map((r:any)=><Card key={r.id} size="small" style={{marginBottom:12}} title={<Space>{r.documentNo}<State value={r.status}/></Space>} extra={r.permittedTransitions.length>0&&<BillActions actions={r.permittedTransitions} busy={busy} run={a=>call(()=>api(`/material-bills/${id}/reversal-decision`,{method:'POST',body:{reversalId:r.id,expectedVersion:r.version,action:a,note}}),a==='approve'?'Reversal approved — AP entries reversed':'Reversal decision recorded')}/>}>
  <p style={{marginTop:0}}>{r.reason}</p><ApprovalHistory items={r.approvals}/></Card>)}</Card>}
 <ApprovalHistory items={d.approvals}/>
 <Modal open={reversing} title={`Request reversal of ${d.documentNo}`} okText="Submit reversal for finance approval" okButtonProps={{danger:true,disabled:!reason.trim()}} confirmLoading={busy} onCancel={()=>setReversing(false)}
  onOk={async()=>{if(await call(()=>api(`/material-bills/${id}/reverse`,{method:'POST',idempotencyKey:revKey.current,body:{expectedVersion:d.version,reason}}),'Reversal submitted for finance approval'))setReversing(false);}}>
  <Alert type="warning" showIcon style={{marginBottom:12}} message="A reversal posts contra AP entries after a finance checker approves it. The original posting stays in the audit trail."/>
  <Input.TextArea aria-label="Reversal reason" rows={4} maxLength={1000} value={reason} onChange={e=>setReason(e.target.value)} placeholder="Reason (e.g. supplier issued a credit note / duplicate posting)"/>
 </Modal>
 </Space>;
}

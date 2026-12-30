import RegisterOverview from '../../components/RegisterOverview';
import { useRef, useState } from 'react';
import { Alert, App, Button, Card, DatePicker, Descriptions, Form, Input, InputNumber, Modal, Select, Space, Tag, Timeline, Upload } from 'antd';
import { FileOutlined, UploadOutlined } from '@ant-design/icons';
import { Table } from '../../components/DataTable';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import DocChain from '../../components/DocChain';
import dayjs from 'dayjs';
import { api, errorText, newKey } from '../../lib/api';
import { useCtx } from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import DocSteps from '../../components/DocSteps';
import RecordAttachments from '../../components/RecordAttachments';
import { docTypeLabel, openFile } from '../../lib/documents';
import { PrintButton } from '../../components/PrintDoc';
const BASE='/procurement/grn';
/** Indian registration: MP09AB1234 → "MP 09 AB 1234"; BH series 22BH1234AA → "22 BH 1234 AA". */
const fmtVehicle=(v:string)=>{const x=(v||'').toUpperCase().replace(/[^A-Z0-9]/g,'');
 const bh=x.match(/^(\d{2})(BH)(\d{0,4})([A-Z]{0,2})$/);if(bh)return [bh[1],bh[2],bh[3],bh[4]].filter(Boolean).join(' ');
 const m=x.match(/^([A-Z]{0,2})(\d{0,2})([A-Z]{0,3})(\d{0,4})(.*)$/);if(!m)return x;return [m[1],m[2],m[3],m[4]+m[5]].filter(Boolean).join(' ');};
const VEHICLE_RE=/^([A-Z]{2} \d{1,2}( [A-Z]{1,3})? \d{1,4}|\d{2} BH \d{4} [A-Z]{1,2})$/;
const label=(s:string)=>s.replace(/_/g,' ');

export function ReceivingList(){
 const {me,project,entity}=useCtx();const nav=useNavigate();const {message:redoMsg}=App.useApp();const role=(...r:string[])=>me?.roles.some(x=>r.includes(x)||x==='SUPER_ADMIN');
 const query=project?`?project=${project.id}`:'';
 const g=useQuery({queryKey:['arrivals',project?.id],queryFn:()=>api('/gate-entries'+query)});
 const r=useQuery({queryKey:['receipts',project?.id],queryFn:()=>api('/goods-receipts'+query)});
 const [showOld,setShowOld]=useState(false);  // cancelled / rejected GRNs (e.g. closed by 'Create GRN again') hidden by default
 const allGrn=r.data?.items??[];const grns=showOld?allGrn:allGrn.filter((x:any)=>!['cancelled','rejected'].includes(x.status));const oldN=allGrn.length-allGrn.filter((x:any)=>!['cancelled','rejected'].includes(x.status)).length;
 const gates=(g.data?.items??[]).filter((x:any)=>['counted','received'].includes(x.status));  // GRN page: only reviewed / accepted arrivals (client 2026-12-29)
 return <Space direction="vertical" className="receiving-workspace" size="middle"><PageHeader title="Goods receiving" sub="Gate arrival → counted receipt → checker approval → quarantine & QA" actions={<Space wrap>{role('GATE_OPERATOR')&&<Button onClick={()=>nav(BASE+'/gate/new')}>Register gate entry</Button>}{role('STORE_KEEPER')&&<Button type="primary" onClick={()=>nav(BASE+'/new')}>Create GRN</Button>}</Space>}/>
 {(g.isError||r.isError)&&<Alert type="error" message={errorText(g.error||r.error)}/>}
 <RegisterOverview loading={g.isLoading||r.isLoading} metrics={[{label:'Gate entries',value:gates.length,hint:'Vehicle and challan arrivals',tone:'blue'},{label:'Goods receipts',value:allGrn.length-oldN,hint:'Counted delivery documents',tone:'slate'},{label:'Awaiting checker',value:r.data?.items.filter((x:any)=>x.status==='in_review').length??0,hint:'Store verification pending',tone:'amber'},{label:'Posted to quarantine',value:r.data?.items.filter((x:any)=>x.status==='posted').length??0,hint:'Batches created for QA',tone:'green'}]}/>

 <PendingPos project={project?.id}/>
 {role('PROCUREMENT_APPROVER')&&entity&&<ReceiptPolicy entity={entity.id}/>}
 <Card title="Goods receipt notes" className="card" extra={oldN>0&&<Button size="small" type="link" onClick={()=>setShowOld(x=>!x)}>{showOld?'Hide cancelled':`Show cancelled (${oldN})`}</Button>}><Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" loading={r.isLoading} dataSource={grns} scroll={{x:750}} columns={[
 {title:'GRN',render:(_,x:any)=><Link to={`${BASE}/${x.id}`}>{x.documentNo}</Link>},{title:'Vendor',render:(_,x:any)=>x.gate.vendor},{title:'PO / challan',render:(_,x:any)=>`${x.gate.poNo} · ${x.gate.challanNo}`},{title:'Status',render:(_,x:any)=><Tag color={x.status==='posted'?'green':x.status==='returned'?'orange':['cancelled','rejected'].includes(x.status)?'default':'blue'}>{label(x.status)}</Tag>},{title:'Flags',render:(_,x:any)=>x.flags.map((f:string)=><Tag key={f} color="orange">{label(f)}</Tag>)},
  {title:'',width:150,render:(_,x:any)=>x.permittedTransitions?.includes('redo')&&<Button type="primary" size="small" onClick={()=>Modal.confirm({title:`Create GRN again for ${x.gate.poNo}?`,content:`${x.documentNo} was returned — it is closed and a fresh GRN opens on the same PO.`,okText:'Create GRN again',onOk:async()=>{try{await api(`/goods-receipts/${x.id}/transitions`,{method:'POST',body:{action:'redo',expectedVersion:x.version,note:''}});nav(`${BASE}/new?po=${x.gate.poId}`);}catch(e){redoMsg.error(errorText(e));}}})}>Create GRN again</Button>}]}/></Card>
 <Card title="Gate register · MIN / delivery challans" className="card"><Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" dataSource={gates} loading={g.isLoading} scroll={{x:650}} columns={[
 {title:'Arrival',render:(_,x:any)=><Link to={`${BASE}/gate/${x.id}`}>{x.documentNo}</Link>},{title:'Vehicle',render:(_,x:any)=><>{x.vehicle}{(x.driverName||x.driverPhone)&&<div className="muted" style={{fontSize:11}}>{x.driverName} {x.driverPhone}</div>}</>},{title:'Vendor',dataIndex:'vendor'},{title:'Challan',dataIndex:'challanNo'},{title:'Date',dataIndex:'challanDate'},{title:'Status',render:(_,x:any)=>x.status==='received'?<Tag color="green">Accepted</Tag>:<Tag color="blue">In review</Tag>}]}/></Card></Space>;
}

export function GateForm(){
 const nav=useNavigate();const {message}=App.useApp();const key=useRef(newKey());const [error,setError]=useState('');const [busy,setBusy]=useState(false);
 const q=useQuery({queryKey:['gate-sources'],queryFn:()=>api('/gate-entries/sources')});const [sp]=useSearchParams();
 return <><PageHeader title="Register inward arrival" sub="Record the delivery challan; attach vehicle and challan photos after saving."/><Card className="card">{error&&<Alert type="error" message={error}/>}
 <Form layout="vertical" initialValues={{poId:sp.get('po')||undefined}} onFinish={async v=>{setBusy(true);try{const r=await api('/gate-entries',{method:'POST',idempotencyKey:key.current,body:{...v,challanDate:v.challanDate.format('YYYY-MM-DD')}});message.success('Arrival registered');nav(`${BASE}/gate/${r.id}`);}catch(e){setError(errorText(e));}finally{setBusy(false);}}}>
 <Form.Item label="Released purchase order" name="poId" rules={[{required:true}]}><Select showSearch optionFilterProp="label" options={q.data?.items.map((p:any)=>({value:p.id,label:`${p.documentNo} · ${p.vendor}`}))}/></Form.Item>
 <div className="receiving-fields"><Form.Item label="Vehicle number" name="vehicle" normalize={fmtVehicle} rules={[{required:true},{pattern:VEHICLE_RE,message:'Format: MP 09 AB 1234'}]}><Input maxLength={16} placeholder="MP 09 AB 1234" style={{textTransform:'uppercase',letterSpacing:1}}/></Form.Item><Form.Item label="Delivery challan number" name="challanNo" rules={[{required:true}]}><Input maxLength={80}/></Form.Item><Form.Item label="Challan date" name="challanDate" rules={[{required:true}]}><DatePicker disabledDate={d=>d.isAfter(dayjs(),'day')}/></Form.Item><Form.Item label="Driver name" name="driverName"><Input maxLength={80}/></Form.Item><Form.Item label="Driver mobile" name="driverPhone" rules={[{pattern:/^[0-9+ -]{0,20}$/,message:'Digits only'}]}><Input maxLength={20} inputMode="tel"/></Form.Item></div>
 <Button type="primary" htmlType="submit" loading={busy}>Save arrival</Button></Form></Card></>;
}

export function GateDetail(){const {id}=useParams();const q=useQuery({queryKey:['gate',id],queryFn:()=>api(`/gate-entries/${id}`)});const d=q.data;
 if(q.isError)return <Alert type="error" message={errorText(q.error)}/>;if(!d)return <Card loading/>;
 const r=d.receipt;const st:any={draft:['blue','Arrival registered'],counted:['gold','GRN made · in review'],received:['green','Accepted · GRN posted'],cancelled:['default','Cancelled']};
 return <Space direction="vertical" className="receiving-workspace"><PageHeader title={<>{d.documentNo} <Tag color={st[d.status]?.[0]}>{st[d.status]?.[1]??label(d.status)}</Tag></>} sub={`Gate entry · ${d.vehicle} · ${d.vendor}`} crumbs={[{label:'Receiving',to:BASE},{label:d.documentNo}]}
  actions={r?<Link to={`${BASE}/${r.id}`}><Button type="primary">Open {r.documentNo}</Button></Link>:undefined}/><DocChain type="gate_entry" id={id}/>
 <Card className="card" title="Gate entry details"><Descriptions bordered size="small" column={{xs:1,md:2}} items={[
  {label:'Gate entry no.',children:d.documentNo},{label:'Entered',children:`${dayjs(d.createdAt).format('DD MMM YYYY, h:mm A')}${d.createdBy?` · ${d.createdBy}`:''}`},
  {label:'Vehicle no.',children:<b>{d.vehicle}</b>},{label:'Driver',children:d.driverName||d.driverPhone?<>{d.driverName}{d.driverPhone&&<> · <a href={`tel:${d.driverPhone}`}>{d.driverPhone}</a></>}</>:'—'},
  {label:'Delivery challan',children:d.challanNo},{label:'Challan date',children:dayjs(d.challanDate).format('DD MMM YYYY')},
  {label:'Vendor',children:d.vendor},{label:'PO',children:<Link to={`/procurement/purchase-orders/${d.poId}`}>{d.poNo}</Link>},
  {label:'Project / site',children:[d.project,d.site].filter(Boolean).join(' · ')||'—'},{label:'GRN',children:r?<Link to={`${BASE}/${r.id}`}>{r.documentNo} · {label(r.status)}</Link>:'Not made yet'}]}/></Card>
 {r&&r.lines.length>0&&<Card className="card" title={`Material received · ${r.lines.length} item(s)`}><Table rowKey={(l:any,i?:number)=>`${l.item}-${i}`} size="small" pagination={false} dataSource={r.lines} columns={[{title:'Material',render:(_,l:any)=><div className="vd-name"><b>{l.item}</b>{l.spec&&<small>{l.spec}</small>}</div>},{title:'Qty',align:'right',render:(_,l:any)=><b>{l.qty} {l.uom}</b>},{title:'Batch',dataIndex:'batch',render:(v:string)=>v||'—'}]}/></Card>}
 <RecordAttachments record={d.id} entity={d.entityId} ownerType="procurement.gateentry" editable={d.permissions.edit} quickButtons={[{label:'Vehicle photo',type:'vehicle_photo',accept:'image/*'},{label:'Challan / bill',type:'challan'},{label:'Material photo',type:'material_photo',accept:'image/*'},{label:'Kata parchi / weight slip',type:'weight_slip'}]} basePath={`${BASE}/gate/${d.id}`} backLabel="Back to arrival" title={`Vehicle / challan photos${r?.files?` · ${r.files} more on the GRN`:''}`}/></Space>;
}

export function ReceiptForm(){
 const [sp0]=useSearchParams();if(sp0.get('po'))return <PoGrnForm po={sp0.get('po')!}/>;
 return <GateReceiptForm/>;
}

function GateReceiptForm(){
 const nav=useNavigate();const {message}=App.useApp();const [form]=Form.useForm();const gate=Form.useWatch('gateId',form);const [error,setError]=useState('');const [busy,setBusy]=useState(false);const [ocr,setOcr]=useState<any>();const key=useRef(newKey());
 const q=useQuery({queryKey:['receipt-sources'],queryFn:()=>api('/goods-receipts/sources')});const [sp]=useSearchParams();
 const src=useQuery({queryKey:['arrival-sources',gate],enabled:!!gate,queryFn:()=>api(`/goods-receipts/${gate}/arrival-sources`)});
 const opts=(src.data?.schedules??[]).map((s:any)=>({value:s.id,label:`${s.item}${s.spec?` (${s.spec})`:''} · ${s.date} · scheduled ${s.qty}`}));
 return <><PageHeader title="Count delivery · new GRN" sub="Select schedule lines and record each batch / heat separately. Posted goods remain quarantined until QA."/><Card className="card">{error&&<Alert type="error" message={error} style={{marginBottom:16}}/>}
 <Form form={form} layout="vertical" initialValues={{lines:[{}],gateId:sp.get('gate')||undefined}} onFinish={async v=>{setBusy(true);try{const r=await api('/goods-receipts',{method:'POST',idempotencyKey:key.current,body:v});message.success('GRN saved; review flags before submission');nav(`${BASE}/${r.id}`);}catch(e){setError(errorText(e));}finally{setBusy(false);}}}>
 <Form.Item label="Gate arrival" name="gateId" rules={[{required:true}]}><Select onChange={()=>form.setFieldValue('lines',[{}])} options={q.data?.gates.map((g:any)=>({value:g.id,label:`${g.documentNo} · ${g.vehicle} · ${g.challanNo}`}))}/></Form.Item>
 {gate&&<Space direction="vertical" style={{width:'100%',marginBottom:16}}><Button onClick={async()=>{try{setOcr(await api(`/gate-entries/${gate}/ocr-proposals`));}catch(e){setError(errorText(e));}}}>Read challan photo · OCR proposals</Button>{ocr&&<Alert type="info" message="Check proposals against the physical count" description={<>{ocr.proposals.map((p:any,i:number)=><p key={i}>{p.item}: proposed {p.proposedQty||'quantity unreadable'} · {p.sourceText}</p>)}<pre style={{whiteSpace:'pre-wrap',maxHeight:180,overflow:'auto'}}>{ocr.text||'No readable text; use a clearer photo or count manually.'}</pre></>}/>}</Space>}
 <Form.List name="lines">{(fields,{add,remove})=><>{fields.map(f=><Card key={f.key} size="small" className="receiving-line" title={`Batch ${f.name+1}`} extra={fields.length>1&&<Button onClick={()=>remove(f.name)}>Remove</Button>}><div className="receiving-fields">
 <Form.Item label="PO delivery schedule" name={[f.name,'scheduleId']}><Select options={[...opts,{value:'unexpected',label:'Unexpected material'}]} onChange={v=>{const s=src.data?.schedules.find((x:any)=>x.id===v);form.setFieldValue(['lines',f.name,'itemId'],s?.itemId);if(v==='unexpected')form.setFieldValue(['lines',f.name,'scheduleId'],null);}}/></Form.Item>
 <Form.Item label="Material" name={[f.name,'itemId']} rules={[{required:true}]}><Select showSearch optionFilterProp="label" options={q.data?.items.map((i:any)=>({value:i.id,label:i.name}))}/></Form.Item>
 <Form.Item label="Receiving bin" name={[f.name,'binId']} rules={[{required:true}]}><Select options={src.data?.bins.map((b:any)=>({value:b.id,label:b.name}))}/></Form.Item>
 <Form.Item label="Counted quantity" name={[f.name,'qty']} rules={[{required:true}]}><InputNumber stringMode min="0.001" precision={3}/></Form.Item><Form.Item label="Batch number" name={[f.name,'batch']} rules={[{required:true}]}><Input maxLength={100}/></Form.Item><Form.Item label="Steel heat number" name={[f.name,'heat']}><Input maxLength={100}/></Form.Item></div></Card>)}<Button onClick={()=>add({})}>Add batch / heat</Button></>}</Form.List>
 <Form.Item label="Partial delivery reason" name="partialReason"><Input.TextArea maxLength={500}/></Form.Item><Form.Item label="Exception explanation (if flagged)" name="exceptionReason"><Input.TextArea maxLength={500}/></Form.Item><Button type="primary" htmlType="submit" loading={busy}>Save GRN & check flags</Button></Form></Card></>;
}

export function ReceiptDetail(){
 const {id}=useParams();const qc=useQueryClient();const {message}=App.useApp();const [note,setNote]=useState('');const [reason,setReason]=useState<string>();const [busy,setBusy]=useState(false);const nav=useNavigate();
 const q=useQuery({queryKey:['receipt',id],queryFn:()=>api(`/goods-receipts/${id}`)});const d=q.data;
 const [ask,setAsk]=useState<string|null>(null);
 const run=async(action:string,n:string=note)=>{if(action==='redo'){Modal.confirm({title:'Create GRN again?',content:'This returned GRN is closed and a fresh GRN opens on the same PO — enter what the vendor delivered now.',okText:'Create GRN again',onOk:async()=>{try{await api(`/goods-receipts/${id}/transitions`,{method:'POST',body:{action:'redo',expectedVersion:d.version,note:n}});qc.invalidateQueries();nav(`${BASE}/new?po=${d.gate.poId}`);}catch(e){message.error(errorText(e));}}});return;}if(!n.trim()&&(['return','reject','cancel','delete'].includes(action)||action==='approve'&&d?.flags?.length)){setAsk(action);return;}setBusy(true);try{await api(`/goods-receipts/${id}/transitions`,{method:'POST',body:{action,expectedVersion:d.version,note:n}});setAsk(null);setNote('');message.success(action==='approve'?'Posted to quarantine; QA tasks created':action==='delete'?'GRN deleted':'Receipt updated');qc.invalidateQueries();}catch(e){message.error(errorText(e));}finally{setBusy(false);}};
 if(q.isError)return <Alert type="error" message={errorText(q.error)}/>;if(!d)return <Card loading/>;
 return <Space direction="vertical" size="middle" className="receiving-workspace"><PageHeader title={<>{d.documentNo} <Tag>{label(d.status)}</Tag></>} sub={`${d.gate.vendor} · ${d.gate.poNo} · ${d.gate.vehicle}${d.gate.driverName||d.gate.driverPhone?` · Driver ${d.gate.driverName} ${d.gate.driverPhone}`.trimEnd():''} · DC ${d.gate.challanNo}`} crumbs={[{label:'Receiving',to:BASE},{label:d.documentNo}]} actions={<Space wrap><PrintButton to={`/print/grn/${id}`} label="GRN PDF"/>{d.permittedTransitions.map((a:string)=><Button key={a} loading={busy} type={['submit','approve'].includes(a)?'primary':'default'} danger={a==='reject'||a==='delete'} onClick={()=>run(a)}>{a==='approve'?'Approve & post':a==='redo'?'Create GRN again':label(a)}</Button>)}</Space>}/><DocChain type="goods_receipt" id={id}/>
 <GrnProcess d={d}/>
 <Card className="card doc-top"><DocSteps status={d.status} steps={[{key:'draft',label:'Counted'},{key:'in_review',label:'Store checker → Purchase'},{key:'posted',label:'Quarantine / QA'}]}/></Card>
 <div className="grn-review">
  <Card className="card" size="small" title="Vehicle & challan"><Descriptions size="small" column={1} colon={false} items={[
   {label:'Vehicle',children:<b>{d.gate.vehicle||'—'}</b>},{label:'Driver',children:d.gate.driverName||d.gate.driverPhone?<>{d.gate.driverName}{d.gate.driverPhone&&<> · <a href={`tel:${d.gate.driverPhone}`}>{d.gate.driverPhone}</a></>}</>:'—'},
   {label:'Challan',children:<b>{d.gate.challanNo||'—'}</b>},{label:'Challan date',children:d.gate.challanDate?dayjs(d.gate.challanDate).format('DD MMM YYYY'):'—'},
   {label:'Arrived',children:d.arrivedAt?dayjs(d.arrivedAt).format('DD MMM YYYY, h:mm A'):'—'},{label:'Gate entry',children:<Link to={`${BASE}/gate/${d.gate.id}`}>{d.gate.documentNo}</Link>}]}/></Card>
  <Card className="card" size="small" title="Supplier & PO"><Descriptions size="small" column={1} colon={false} items={[
   {label:'Vendor',children:<b>{d.gate.vendor}</b>},{label:'PO',children:d.po?<Link to={`/procurement/purchase-orders/${d.po.id}`}>{d.po.documentNo}</Link>:d.gate.poNo},
   {label:'Site',children:d.po?.site||'—'},{label:'QC after posting',children:d.po?.qcRequired?<Tag color="gold">Required</Tag>:<Tag>Not required</Tag>}]}/></Card>
  <Card className="card" size="small" title="Received by"><Descriptions size="small" column={1} colon={false} items={[
   {label:'GRN made by',children:<b>{d.createdBy||'—'}</b>},{label:'On',children:d.createdAt?dayjs(d.createdAt).format('DD MMM YYYY, h:mm A'):'—'},
   {label:'Receipt',children:d.partialReason?<Tag color="orange">Partial</Tag>:<Tag color="green">Full</Tag>},{label:'Documents',children:<b>{d.documents?.length??0}</b>}]}/></Card>
 </div>
 <Card className="card" size="small" title={`Documents & photos · ${d.documents?.length??0}`}>{d.documents?.length?<div className="grn-docs">{d.documents.map((f:any)=><button type="button" key={f.id} className="grn-doc" onClick={()=>openFile(api,f).catch((e:any)=>message.error(errorText(e)))}>
   <FileOutlined/><span><b>{docTypeLabel(f.docType)}</b><small>{f.filename}</small><small className="muted">{f.on} · {dayjs(f.at).format('DD MMM, h:mm A')}</small></span></button>)}</div>
  :<span className="muted">No challan, bill or photo attached</span>}</Card>
 {d.flags.length>0&&<Alert type="warning" showIcon message="Review before posting" description={d.flags.map(label).join(' · ')}/>}
 <Card className="card" title={`Material received · ${d.lines.length} line(s)`}><Table rowKey="id" dataSource={d.lines} pagination={false} scroll={{x:900}} columns={[
  {title:'Material',render:(_,l:any)=><div className="vd-name"><b>{l.item}</b>{l.spec&&<small>{l.spec}</small>}</div>},
  {title:'PO qty',align:'right',render:(_,l:any)=>l.poQty!=null?`${Number(l.poQty)} ${l.poUom||l.uom}`:'—'},
  {title:'Received earlier',align:'right',render:(_,l:any)=>l.receivedBefore!=null&&Number(l.receivedBefore)>0?`${Number(l.receivedBefore)} ${l.poUom||l.uom}`:'—'},
  {title:'This GRN',align:'right',render:(_,l:any)=><b>{Number(l.qty)} {l.uom}</b>},
  {title:'Batch / heat',render:(_,l:any)=>[l.batch,l.heat].filter(Boolean).join(' / ')||'—'},{title:'Bin',dataIndex:'bin'}]}/>{d.partialReason&&<p><b>Partial receipt:</b> {d.partialReason}</p>}{d.exceptionReason&&<p><b>Exception explanation:</b> {d.exceptionReason}</p>}
 {d.permissions.edit&&<Space.Compact block><Input aria-label="Exception explanation" placeholder="Explain flagged exceptions" value={reason??d.exceptionReason} onChange={e=>setReason(e.target.value)}/><Button onClick={async()=>{try{await api(`/goods-receipts/${id}`,{method:'PATCH',body:{expectedVersion:d.version,exceptionReason:reason??d.exceptionReason}});qc.invalidateQueries();}catch(e){message.error(errorText(e));}}}>Save explanation</Button></Space.Compact>}
 {d.permittedTransitions.length>0&&<Input.TextArea aria-label="Decision note" value={note} onChange={e=>setNote(e.target.value)} placeholder="Decision note · required for return, rejection, cancellation and flagged approval" style={{marginTop:16}}/>}</Card>
 <RecordAttachments record={d.id} entity={d.entityId} ownerType="procurement.goodsreceipt" editable={d.permissions.edit} quickButtons={[{label:'Bill / invoice',type:'invoice'},{label:'Challan / dispatch documents',type:'challan'},{label:'Test certificate',type:'test_certificate'},{label:'Material photo',type:'material_photo',accept:'image/*'},{label:'Vehicle photo',type:'vehicle_photo',accept:'image/*'},{label:'Kata parchi / weight slip',type:'weight_slip'}]} basePath={`${BASE}/${d.id}`} backLabel="Back to GRN" title="Material photos & documents · challan, dispatch details, invoice, test certificate"/>
 <Modal open={!!ask} title={ask==='approve'?'Reason for approving this flagged GRN':`Reason to ${ask}`} okText={ask==='approve'?'Approve & post':label(ask||'')} confirmLoading={busy} okButtonProps={{disabled:!note.trim(),danger:ask==='reject'||ask==='delete'}} onCancel={()=>setAsk(null)} onOk={()=>ask&&run(ask,note)}>
  {ask==='approve'&&d.flags.length>0&&<Alert type="warning" showIcon style={{marginBottom:12}} message={d.flags.map(label).join(' · ')} description="e.g. vendor sent 0.53 KG extra — accepted as per site weighment."/>}
  <Input.TextArea autoFocus rows={3} maxLength={1000} value={note} onChange={e=>setNote(e.target.value)} placeholder="Write the reason"/></Modal>
 <Card className="card" title="Approval history"><Timeline items={d.approvals.flatMap((a:any)=>a.tasks.map((t:any)=>({children:`${t.stage}: ${t.status} · ${t.decidedBy||'pending'} · ${t.note||''}`})))}/></Card></Space>;
}

function ReceiptPolicy({entity}:{entity:string}){
 const {message}=App.useApp();const qc=useQueryClient();const [value,setValue]=useState<string>();const q=useQuery({queryKey:['receipt-policy',entity],queryFn:()=>api(`/receipt-policy?entity=${entity}`)});
 return <Card className="card" title="Receipt quantity tolerance">{q.isError?<Alert type="error" message={errorText(q.error)}/>:<Space wrap><span>Allowed excess over PO / schedule quantity (%)</span><InputNumber aria-label="Receipt tolerance percentage" stringMode min="0" max="100" precision={2} value={value??q.data?.tolerancePct} onChange={v=>setValue(String(v??0))}/><Button disabled={!q.data} onClick={async()=>{try{await api(`/receipt-policy?entity=${entity}`,{method:'POST',body:{expectedVersion:q.data.version,tolerancePct:value??q.data.tolerancePct}});message.success('Receipt tolerance updated');qc.invalidateQueries({queryKey:['receipt-policy']});}catch(e){message.error(errorText(e));}}}>Save tolerance</Button></Space>}</Card>;
}

/** Released POs awaiting material: who raised it, when it is due, what is pending; store keeper starts the GRN from here. */
function PendingPos({project}:{project?:string}){
 const nav=useNavigate();const {message}=App.useApp();
 const q=useQuery({queryKey:['pending-pos',project],queryFn:()=>api('/goods-receipts/pending-pos'+(project?`?project=${project}`:''))});
 const due=(x:any)=>x.expected?<span style={{whiteSpace:'nowrap'}}>{dayjs(x.expected).format('DD MMM YYYY')} <Tag color={x.daysLeft<0?'red':x.daysLeft<=2?'orange':'default'}>{x.daysLeft<0?`${-x.daysLeft}d late`:x.daysLeft===0?'today':`${x.daysLeft}d`}</Tag></span>:'—';
 const sm=q.data?.summary;
 return <><RegisterOverview loading={q.isLoading} metrics={[
  {label:'POs raised',value:sm?.raised??0,hint:`${sm?.released??0} released · ${sm?.closed??0} fully received`,tone:'blue'},
  {label:'GRNs to create',value:sm?.toReceive??0,hint:`POs with material pending · ${sm?.accepted??0} vendor-accepted`,tone:'amber'},
  {label:'Delivery overdue',value:sm?.overdue??0,hint:'Expected date passed',tone:'slate'},
  {label:'Due in 7 days',value:sm?.dueWeek??0,hint:'Expect these arrivals',tone:'green'}]}/>
 <Card className="card" title={`POs awaiting material${q.data?` · ${q.data.items.length}`:''}`}>{q.isError?<Alert type="error" message={errorText(q.error)}/>:
  <Table rowKey="id" loading={q.isLoading} dataSource={q.data?.items} pagination={{defaultPageSize:10,hideOnSinglePage:true}} scroll={{x:900}} columns={[
   {title:'PO',render:(_,x:any)=><Link to={`/procurement/purchase-orders/${x.id}`}>{x.documentNo}</Link>},
   {title:'Vendor',render:(_,x:any)=><>{x.vendor}{x.acknowledged&&<Tag color="green" style={{marginLeft:6}}>Accepted</Tag>}{x.dispatch&&<Tag color="purple" style={{marginLeft:6}}>Dispatched · {x.dispatch.vehicleNo}{x.dispatch.eta?` · ETA ${dayjs(x.dispatch.eta).format('DD MMM')}`:''}</Tag>}</>},
   {title:'Raised by',render:(_,x:any)=><>{x.raisedBy||'—'}<div className="muted" style={{fontSize:11}}>{x.releasedAt?`Released ${dayjs(x.releasedAt).format('DD MMM')}${x.releasedBy?` · ${x.releasedBy}`:''}`:''}</div></>},
   {title:'Expected delivery',render:(_,x:any)=>due(x)},
   {title:'Pending material',render:(_,x:any)=><>{x.items.slice(0,3).map((i:any,k:number)=><div key={k} style={{fontSize:12}}>{i.item}{i.spec?` · ${i.spec}`:''} — <b>{i.pending} {i.uom}</b></div>)}{x.items.length>3&&<span className="muted">+{x.items.length-3} more</span>}</>},
   {title:'',width:150,render:(_,x:any)=><Space direction="vertical" size={4}>{x.openGrn&&<Link to={`${BASE}/${x.openGrn.id}`}><Tag color="blue">{x.openGrn.documentNo} · {label(x.openGrn.status)}</Tag></Link>}{x.openGrn?.canRedo&&<Button type="primary" size="small" onClick={()=>Modal.confirm({title:`Create GRN again for ${x.documentNo}?`,content:`${x.openGrn.documentNo} was returned — it is closed and a fresh GRN opens on this PO.`,okText:'Create GRN again',onOk:async()=>{try{await api(`/goods-receipts/${x.openGrn.id}/transitions`,{method:'POST',body:{action:'redo',expectedVersion:x.openGrn.version,note:''}});nav(`${BASE}/new?po=${x.id}`);}catch(e){message.error(errorText(e));}}})}>Create GRN again</Button>}{x.canReceive&&!x.openGrn?.canRedo&&<Button type="primary" size="small" onClick={()=>nav(`${BASE}/new?po=${x.id}`)}>{x.openGrn?'GRN for balance':'Create GRN'}</Button>}</Space>}]}/>}</Card></>;
}

/** GRN straight from a PO: arrival details + every PO line with spec / grade, pending qty, heat and batch. */
const ATT=[{type:'invoice',label:'Bill / invoice'},{type:'challan',label:'Challan / dispatch documents'},{type:'test_certificate',label:'Test certificate'},{type:'material_photo',label:'Material photo',accept:'image/*'},{type:'vehicle_photo',label:'Vehicle photo',accept:'image/*'},{type:'weight_slip',label:'Kata parchi / weight slip'}];
function PoGrnForm({po}:{po:string}){
 const [att,setAtt]=useState<Record<string,any[]>>({});
 const nav=useNavigate();const {message}=App.useApp();const [form]=Form.useForm();const key=useRef(newKey());const [error,setError]=useState('');const [busy,setBusy]=useState(false);
 const q=useQuery({queryKey:['grn-po-form',po],queryFn:()=>api(`/goods-receipts/po-form?po=${po}`)});const d=q.data;
 if(q.isError)return <Alert type="error" message={errorText(q.error)}/>;if(!d)return <Card loading/>;
 const bin0=d.bins[0]?.id;
 const vd=d.dispatch;const init={challanDate:vd?.challanDate?dayjs(vd.challanDate):dayjs(),vehicle:vd?.vehicleNo,driverName:vd?.driverName,driverPhone:vd?.driverPhone,challanNo:vd?.challanNo||vd?.invoiceNo,lines:d.lines.filter((l:any)=>Number(l.pending)>0).map((l:any)=>({...l,take:true,qty:l.pending,binId:bin0}))};
 const submit=async(v:any)=>{setError('');const lines=(v.lines||[]).filter((l:any)=>l.take&&Number(l.qty)>0);
  if(!lines.length){setError('Tick at least one material and enter the quantity received');return;}
  setBusy(true);try{const r=await api('/goods-receipts/from-po',{method:'POST',idempotencyKey:key.current,body:{poId:po,vehicle:v.vehicle,driverName:v.driverName||'',driverPhone:v.driverPhone||'',challanNo:v.challanNo,challanDate:v.challanDate.format('YYYY-MM-DD'),partialReason:v.partialReason||'',exceptionReason:v.exceptionReason||'',
   lines:lines.map((l:any)=>({scheduleId:l.scheduleId,itemId:l.itemId,binId:l.binId,qty:String(l.qty),batch:v.challanNo.trim(),heat:''}))}});
   const bad:string[]=[];for(const [type,list] of Object.entries(att))for(const f0 of list){try{const body=new FormData();body.append('file',f0);body.append('operationId',newKey());body.append('entityId',r.entityId);body.append('ownerType','procurement.goodsreceipt');body.append('ownerId',r.id);body.append('docType',type);
    const up=await api<any>('/files/uploads',{method:'POST',body});await api(`/files/${up.id}/complete`,{method:'POST',body:{checksum:up.checksum,expectedVersion:up.version}});}catch(e){bad.push(`${f0.name}: ${errorText(e)}`);}}
   if(bad.length)message.warning(`GRN saved; some files failed — attach again on the GRN: ${bad.join(' · ')}`);else message.success('GRN saved with attachments');nav(`${BASE}/${r.id}`);}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 return <><PageHeader title={`Create GRN · ${d.documentNo}`} sub={`${d.vendor} · raised by ${d.raisedBy||'—'}${d.site?` · ${d.site}`:''}`} crumbs={[{label:'Receiving',to:BASE},{label:d.documentNo}]}/>
 <Card className="card">{error&&<Alert type="error" showIcon message={error} style={{marginBottom:16}}/>}
 {!d.bins.length&&<Alert type="warning" showIcon style={{marginBottom:16}} message="No active store / bin for this project site — add one in Stores first."/>}
 <Form form={form} layout="vertical" initialValues={init} onFinish={submit}>
  <div className="receiving-fields"><Form.Item label="Vehicle number" name="vehicle" normalize={fmtVehicle} rules={[{required:true},{pattern:VEHICLE_RE,message:'Format: MP 09 AB 1234'}]}><Input maxLength={16} placeholder="MP 09 AB 1234" style={{textTransform:'uppercase',letterSpacing:1}}/></Form.Item><Form.Item label="Challan / invoice number" name="challanNo" rules={[{required:true}]}><Input maxLength={80}/></Form.Item><Form.Item label="Challan date" name="challanDate" rules={[{required:true}]}><DatePicker disabledDate={x=>x.isAfter(dayjs(),'day')}/></Form.Item><Form.Item label="Driver name" name="driverName"><Input maxLength={80}/></Form.Item><Form.Item label="Driver mobile" name="driverPhone" rules={[{pattern:/^[0-9+ -]{0,20}$/,message:'Digits only'}]}><Input maxLength={20} inputMode="tel"/></Form.Item></div>
  <Form.List name="lines">{(fields)=><>{fields.map(f=>{const l=form.getFieldValue(['lines',f.name]);return <Card key={f.key} size="small" className="receiving-line" style={{marginBottom:12}}
   title={<Space wrap><Form.Item name={[f.name,'take']} valuePropName="checked" noStyle><input type="checkbox" aria-label="Receive this material"/></Form.Item><b>{l.item}</b><span className="muted">{l.itemCode}</span></Space>}
   >
   <div className="grn-spec"><span>Spec / grade <b>{l.spec||'—'}</b></span><span>Ordered <b>{l.ordered} {l.uom}</b></span><span>Received <b>{l.received}</b></span><span>Pending <b>{l.pending} {l.uom}</b></span>{l.due&&<span>Due <b>{dayjs(l.due).format('DD MMM')}</b></span>}</div>
   <div className="receiving-fields">
    <Form.Item label={`Quantity received (${l.uom})`} name={[f.name,'qty']}><InputNumber stringMode min="0" precision={3} style={{width:'100%'}}/></Form.Item>
    <Form.Item label="Store / bin" name={[f.name,'binId']} rules={[{required:true}]}><Select options={d.bins.map((b:any)=>({value:b.id,label:b.name}))}/></Form.Item>
   </div></Card>;})}</>}</Form.List>
  <Form.Item label="Short delivery reason (if less than pending)" name="partialReason"><Input.TextArea maxLength={500} autoSize/></Form.Item>
  <Form.Item label="Remarks / exception (damage, excess, wrong grade)" name="exceptionReason"><Input.TextArea maxLength={500} autoSize/></Form.Item>
  <div className="grn-attach">{ATT.map(a=><div key={a.type}><b>{a.label}</b><Upload multiple accept={a.accept||'image/*,application/pdf'} fileList={(att[a.type]||[]).map((f:any)=>({uid:f.uid,name:f.name,status:'done'}))}
    beforeUpload={(f)=>{setAtt(x=>({...x,[a.type]:[...(x[a.type]||[]),f]}));return false;}} onRemove={(f)=>setAtt(x=>({...x,[a.type]:(x[a.type]||[]).filter((y:any)=>y.uid!==f.uid)}))}>
    <Button size="small" icon={<UploadOutlined/>}>Attach</Button></Upload></div>)}</div>
  <Button type="primary" htmlType="submit" loading={busy} disabled={!d.bins.length}>Save GRN</Button></Form></Card></>;
}

/** GRN page: links to every earlier step and, once posted, the quality check for each batch. */
function GrnProcess({d}:{d:any}){
 const p=d.process;if(!p)return null;
 const open=p.qc.filter((x:any)=>['draft','returned','in_review'].includes(x.status));
 return <>
  {d.status==='posted'&&p.qc.length>0&&<Card className="card" title={open.length?`Next: quality check · ${open.length} pending`:'Quality check'}>
   {p.qc.map((x:any)=><div key={x.id} className="mr-po" style={{display:'flex',justifyContent:'space-between',alignItems:'center',gap:12,flexWrap:'wrap'}}>
    <span><b>{x.item}</b> · batch {x.batch} · {x.qty} <Tag color={x.status==='approved'||x.status==='closed'?'green':x.status==='rejected'?'red':'gold'}>{label(x.status)}</Tag></span>
    <Link to={`/procurement/quality-check/${x.id}`}><Button type={['draft','returned'].includes(x.status)?'primary':'default'} size="small">{['draft','returned'].includes(x.status)?'Do QC':'Open QC'}</Button></Link></div>)}</Card>}
  {d.status!=='posted'&&<Alert type="info" showIcon message="After the checker approves & posts this GRN, the quality check (QC) for each batch opens here."/>}
  <Card className="card" size="small" title="Process"><div className="grn-trail">
   {p.requests.map((m:any)=><Link key={m.id} to={`/procurement/material-requests/${m.id}`}>{m.documentNo}{m.by?` · ${m.by}`:''}</Link>)}
   <Link to={`/procurement/purchase-orders/${p.po.id}`}>{p.po.documentNo}</Link>
   <Link to={`${BASE}/gate/${p.gate.id}`}>{p.gate.documentNo} · arrival</Link>
   <b>{d.documentNo}</b>
   {p.qc.map((x:any)=><Link key={x.id} to={`/procurement/quality-check/${x.id}`}>{x.documentNo||'QC'}</Link>)}
  </div></Card></>;
}

import {PrintButton} from '../../components/PrintDoc';
import RegisterOverview from '../../components/RegisterOverview';
import { useEffect, useState } from 'react';
import { Alert, App, Button, Card, Form, Input, Segmented, Space, Tag, Timeline } from 'antd';
import { Table } from '../../components/DataTable';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { api, errorText, newKey } from '../../lib/api';
import { useCtx } from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import DocSteps from '../../components/DocSteps';
import RecordAttachments from '../../components/RecordAttachments';
const BASE='/procurement/quality-check';
export function QualityList(){
 const {project}=useCtx();const q=useQuery({queryKey:['qc-list',project?.id],queryFn:()=>api('/raw-material-qc'+(project?`?project=${project.id}`:''))});
 return <><PageHeader title="Raw material quality" sub="Check material received against the PO"/>{q.isError&&<Alert type="error" message={errorText(q.error)}/>}<RegisterOverview loading={q.isLoading} metrics={[
 
 {label:'To inspect',value:q.data?.items.filter((x:any)=>['draft','returned'].includes(x.status)).length??0,hint:'QC inspector',tone:'slate'},
 {label:'Awaiting approval',value:q.data?.items.filter((x:any)=>x.status==='in_review').length??0,hint:'QA lead',tone:'amber'},
 {label:'Done',value:q.data?.items.filter((x:any)=>x.status==='posted').length??0,hint:'Stock updated',tone:'green'},
 ]}/><Card className="card" title="Quality checks"><Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" loading={q.isLoading} dataSource={q.data?.items} scroll={{x:800}} columns={[
 {title:'QC no.',render:(_,x:any)=><Link to={`${BASE}/${x.id}`}>{x.documentNo||x.lotNo}</Link>},{title:'Material',dataIndex:'item'},{title:'Batch / heat',render:(_,x:any)=>`${x.batch} / ${x.heat||'—'}`},{title:'Vendor · PO / GRN',render:(_,x:any)=>x.ordered?<div className="vd-name"><b>{x.ordered.vendor}</b><small>{x.ordered.poNo} · {x.ordered.grnNo}</small></div>:'—'},{title:'Qty',render:(_,x:any)=>`${x.sampledQty} ${x.uom}`},{title:'Status',render:(_,x:any)=><Tag color={x.status==='posted'?'green':x.status==='in_review'?'gold':x.status==='rejected'?'red':'blue'}>{x.status==='posted'?'Done':x.status==='in_review'?'Awaiting approval':x.status==='returned'?'Sent back':x.status==='draft'?'To inspect':x.status.replace(/_/g,' ')}</Tag>},{title:'Available to issue',render:(_,x:any)=><b>{x.balances.accepted} {x.uom}</b>}]} /></Card></>;
}
const RESULT=[{value:'accept',label:'Accept',hint:'Material OK · goes to stock',cls:'ok'},{value:'reject',label:'Reject',hint:'Return to vendor',cls:'bad'},{value:'hold',label:'Hold',hint:'Keep aside · review later',cls:'wait'}];
function ResultPick({value,onChange,qty,disabled}:{value?:string;onChange?:(v:string)=>void;qty:string;disabled?:boolean}){
 return <div className="qcx-result">{RESULT.map(r=><button type="button" key={r.value} disabled={disabled} className={`qcx-tile ${r.cls}${value===r.value?' on':''}`} onClick={()=>onChange?.(r.value)}><b>{r.label}</b><span>{r.hint}</span><em>{qty}</em></button>)}</div>;
}
export function QualityDetail(){
 const {id}=useParams();const nav=useNavigate();const qc=useQueryClient();const {message}=App.useApp();const [form]=Form.useForm();const [error,setError]=useState('');const [note,setNote]=useState('');const [busy,setBusy]=useState(false);const [loaded,setLoaded]=useState<number>();
 const q=useQuery({queryKey:['qc',id],queryFn:()=>api(`/raw-material-qc/${id}`)});const d=q.data;
 const init=(x:any)=>({...x,decision:x.decision==='split'?undefined:x.decision,
  receivedSpec:x.specMatches===true&&!x.receivedSpec?x.ordered?.spec:x.receivedSpec});  // 'Same' → received = ordered
 useEffect(()=>{if(d&&loaded===undefined){form.setFieldsValue(init(d));setLoaded(d.version);}},[d,loaded,form]);
 const save=async()=>{const v=await form.validateFields();const saved=await api(`/raw-material-qc/${id}`,{method:'PATCH',body:{...v,expectedVersion:loaded??d.version}});setLoaded(saved.version);form.setFieldsValue(init(saved));return saved;};
 const act=async(a:string)=>{setBusy(true);setError('');try{
  if(a==='save'){await save();message.success('QC saved');}
  else if(a==='review_hold'){const r=await api(`/raw-material-qc/${id}/review-hold`,{method:'POST',idempotencyKey:newKey(),body:{expectedVersion:d.version}});setLoaded(undefined);nav(`${BASE}/${r.id}`);}
  else{let ver=d.version;if(a==='submit'&&d.permissions.edit)ver=(await save()).version;await api(`/raw-material-qc/${id}/transitions`,{method:'POST',body:{action:a,expectedVersion:ver,note}});message.success(a==='submit'?'QC submitted for approval':'QC updated');}
  qc.invalidateQueries();}catch(e:any){setError(e?.errorFields?'Pick the QC result and MTC status first':errorText(e));}finally{setBusy(false);}};
 if(q.isError)return <Alert type="error" message={errorText(q.error)}/>;if(!d)return <Card loading/>;
 const o=d.ordered;const edit=d.permissions.edit;const qty=`${o?.receivedQty??d.sampledQty} ${o?.receivedUom??d.uom}`;
 const lab=(d.tpi??[]).find((t:any)=>t.status==='closed');
 const row=(label:string,ordered:any,field?:string,ph?:string)=><tr><th>{label}</th><td>{ordered||'—'}</td><td>{field?<Form.Item name={field} noStyle><Input size="small" maxLength={field==='receivedSpec'?300:100} placeholder={ph}
   onChange={(e)=>{if((field==='receivedSpec'||field==='receivedGrade')&&form.getFieldValue('specMatches')===true&&e.target.value.trim()!==String(ordered||'').trim())form.setFieldValue('specMatches',false);}}/></Form.Item>:null}</td></tr>;
 return <div className="qcx">
  <div className="qcx-head">
   <div><div className="qcx-crumb"><Link to={BASE}>Raw material QC</Link> / {d.documentNo||d.lotNo}</div>
    <h2>{d.item} <Tag color={d.status==='posted'?'green':d.status==='in_review'?'gold':'blue'}>{d.status==='in_review'?'Awaiting approval':d.status==='posted'?'Done':d.status==='returned'?'Returned':'To inspect'}</Tag></h2>
    <div className="qcx-chips">{o&&<><span>{o.poNo}</span><span>{o.vendor}</span><span>GRN {o.grnNo}</span></>}<span>{qty}</span>{d.batch&&<span>Batch {d.batch}</span>}</div></div>
   <Space wrap>{edit&&<Button onClick={()=>nav(`/procurement/third-party-inspection/new?qc=${d.id}`)}>Third-party inspection</Button>}{d.sourceReceiptId&&<Button onClick={()=>nav(`/procurement/grn/${d.sourceReceiptId}`)}>Open GRN</Button>}<PrintButton to={`/print/raw-qc/${d.id}`} label="QC report PDF"/></Space>
  </div>
  <DocSteps steps={[{key:'draft',label:'Inspect'},{key:'in_review',label:'Approval'},{key:'posted',label:'Stock updated'}]} status={d.status}/>
  {error&&<Alert type="error" showIcon message={error} closable onClose={()=>setError('')}/>}
  {d.labTestRequired&&!lab&&<Alert type="warning" showIcon message="PO needs a third-party lab test" description="Upload the lab report below, or send this material for third-party inspection."/>}
  {(d.tpi??[]).map((t:any)=><Alert key={t.id} type={t.status==='closed'&&t.result==='pass'?'success':'info'} showIcon message={<><Link to={`/procurement/third-party-inspection/${t.id}`}>{t.documentNo}</Link> · {t.agency||'Agency'} · {t.status==='closed'?`Report ${t.reportNo}: ${t.result.toUpperCase()}`:t.status==='sent'?'With agency':'Draft'}</>}/>)}
  <Form form={form} layout="vertical" disabled={!edit}>
   <section className="qcx-card"><h3><i>1</i>Ordered vs received</h3>
    {o?<><div className="qcx-match"><span>Material matches the order?</span><Form.Item name="specMatches" noStyle><Segmented options={[{label:'Same',value:true as any},{label:'Different',value:false as any}]} onChange={(v:any)=>{if(v===true)form.setFieldsValue({receivedSpec:o.spec,receivedGrade:''});}}/></Form.Item></div>
     <table className="qcx-table"><thead><tr><th/><th>Ordered (PO)</th><th>Received (checked)</th></tr></thead><tbody>
      {row('Size / spec',o.spec,'receivedSpec','e.g. RHS 52x52x2.5')}
      {row('Grade','', 'receivedGrade','e.g. Fe 500D')}
      {row('Quantity',`${o.orderedQty} ${o.uom}`)}
      <tr><th/><td/><td className="muted">Received {qty} (GRN)</td></tr>
      {d.category==='STL'&&<>{row('Heat no.','','heat')}{row('Cast no.','','castNo')}{row('Plate no.','','plateNo')}</>}{row('Batch / lot','','batch')}
     </tbody></table></>
    :<div className="receiving-fields"><Form.Item name="heat" label="Heat no."><Input maxLength={100}/></Form.Item><Form.Item name="batch" label="Batch / lot"><Input maxLength={100}/></Form.Item></div>}
   </section>
   <section className="qcx-card"><h3><i>2</i>Test certificate (MTC)</h3>
    <Form.Item name="mtcStatus" rules={[{required:true,message:'Select MTC status'}]} style={{marginBottom:8}}><Segmented size="large" options={[{label:'MTC received',value:'received'},{label:'Not received',value:'not_received'}]}/></Form.Item>
    <Form.Item noStyle shouldUpdate={(a:any,b:any)=>a.mtcStatus!==b.mtcStatus}>{()=>form.getFieldValue('mtcStatus')==='received'&&<div className="muted" style={{fontSize:12}}>Upload the MTC in step 4 (required before submit).</div>}</Form.Item>
   </section>
   <section className="qcx-card"><h3><i>3</i>QC result</h3>
    <Form.Item name="decision" rules={[{required:true,message:'Pick a result'}]} style={{marginBottom:10}}><ResultPick qty={qty} disabled={!edit}/></Form.Item>
    <Form.Item name="results" style={{marginBottom:0}}><Input.TextArea rows={2} placeholder="Remarks (optional)"/></Form.Item>
   </section>
  </Form>
  <section className="qcx-card qcx-files"><h3><i>4</i>Photos & certificates</h3>
   <RecordAttachments record={d.id} entity={d.entityId} ownerType="procurement.qualityinspection" editable={edit} quickButtons={[{label:'MTC / test certificate',type:'test_certificate'},{label:'Lab report',type:'lab_report'},{label:'Material photo',type:'material_photo',accept:'image/*'}]} basePath={`${BASE}/${d.id}`} backLabel="Back to QC" title=""/>
  </section>
  {d.approvals?.some((a:any)=>a.tasks?.length)&&<section className="qcx-card"><h3>Approval history</h3><Timeline items={d.approvals.flatMap((a:any)=>a.tasks.map((t:any)=>({color:t.status==='approved'?'green':t.status==='pending'?'gray':'red',children:`${t.stage}: ${t.status}${t.decidedBy?` · ${t.decidedBy}`:''}${t.note?` · ${t.note}`:''}`})))}/></section>}
  <div className="qcx-bar">
   <div className="qcx-bal">{Object.entries(d.balances).filter(([,v])=>Number(v)>0).map(([k,v])=><span key={k}>{k==='accepted'?'In stock':k} <b>{String(v)} {d.uom}</b></span>)}</div>
   {d.permittedTransitions.some((a:string)=>a!=='submit')&&<Input size="middle" placeholder="Note (needed to send back / reject entry)" value={note} onChange={e=>setNote(e.target.value)} style={{maxWidth:280}}/>}
   <Space wrap>{edit&&<Button loading={busy} onClick={()=>act('save')}>Save</Button>}
    {d.permittedTransitions.map((a:string)=><Button key={a} loading={busy} danger={a==='reject'} type={['submit','approve'].includes(a)?'primary':'default'} onClick={()=>act(a)}>{({submit:'Submit QC',approve:'Approve result',return:'Send back',reject:'Reject QC entry',review_hold:'Review held stock'} as any)[a]||a}</Button>)}</Space>
  </div>
 </div>;
}

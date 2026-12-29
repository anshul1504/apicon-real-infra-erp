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
 return <><PageHeader title="Raw material quality" sub="Inspect frozen specifications; usable stock follows an independent QA lead disposition."/>{q.isError&&<Alert type="error" message={errorText(q.error)}/>}<RegisterOverview loading={q.isLoading} metrics={[
 {label:'Inspection tasks',value:q.data?.items.length??0,hint:'Receipt and returned-stock batches',tone:'blue'},
 {label:'Ready for inspection',value:q.data?.items.filter((x:any)=>['draft','returned'].includes(x.status)).length??0,hint:'Assigned to the inspector',tone:'slate'},
 {label:'Awaiting QA lead',value:q.data?.items.filter((x:any)=>x.status==='in_review').length??0,hint:'Disposition approval pending',tone:'amber'},
 {label:'Approved dispositions',value:q.data?.items.filter((x:any)=>x.status==='posted').length??0,hint:'Accepted stock released to stores',tone:'green'},
 ]}/><Card className="card" title="Inspection register"><Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" loading={q.isLoading} dataSource={q.data?.items} scroll={{x:800}} columns={[
 {title:'Inspection / lot',render:(_,x:any)=><Link to={`${BASE}/${x.id}`}>{x.documentNo||x.lotNo}</Link>},{title:'Material',dataIndex:'item'},{title:'Batch / heat',render:(_,x:any)=>`${x.batch} / ${x.heat||'—'}`},{title:'Sampled',dataIndex:'sampledQty'},{title:'Status',render:(_,x:any)=><Tag color={x.status==='posted'?'green':'blue'}>{x.status.replace(/_/g,' ')}</Tag>},{title:'Available to issue',render:(_,x:any)=><b>{x.balances.accepted} {x.uom}</b>}]} /></Card></>;
}
export function QualityDetail(){
 const {id}=useParams();const nav=useNavigate();const qc=useQueryClient();const {message}=App.useApp();const [form]=Form.useForm();const [error,setError]=useState('');const [note,setNote]=useState('');const [busy,setBusy]=useState(false);const [loaded,setLoaded]=useState<number>();
 const q=useQuery({queryKey:['qc',id],queryFn:()=>api(`/raw-material-qc/${id}`)});const d=q.data;
 useEffect(()=>{if(d&&loaded===undefined){form.setFieldsValue({...d,decision:d.decision==='split'?undefined:d.decision});setLoaded(d.version);}},[d,loaded,form]);
 const run=async(a:string)=>{setBusy(true);try{if(a==='review_hold'){const r=await api(`/raw-material-qc/${id}/review-hold`,{method:'POST',idempotencyKey:newKey(),body:{expectedVersion:d.version}});setLoaded(undefined);nav(`${BASE}/${r.id}`);}else{let ver=d.version;if(a==='submit'&&d.permissions.edit){let v:any;try{v=await form.validateFields();}catch{setError('Fill the required fields (QC result, MTC) first');return;}const saved=await api(`/raw-material-qc/${id}`,{method:'PATCH',body:{...v,expectedVersion:loaded??d.version}});ver=saved.version;setLoaded(saved.version);}await api(`/raw-material-qc/${id}/transitions`,{method:'POST',body:{action:a,expectedVersion:ver,note}});}qc.invalidateQueries();message.success('Inspection updated');}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 if(q.isError)return <Alert type="error" message={errorText(q.error)}/>;if(!d)return <Card loading/>;
 return <Space direction="vertical" className="receiving-workspace" size="middle"><PageHeader title={<>{d.documentNo||'Pending inspection'} <Tag>{d.status.replace(/_/g,' ')}</Tag></>} sub={`${d.item} · ${d.lotNo} · batch ${d.batch} · heat ${d.heat||'—'}`} crumbs={[{label:'Raw material QC',to:BASE},{label:d.documentNo||d.lotNo}]} actions={<Space wrap>{d.permissions.edit&&<Button onClick={()=>nav(`/procurement/third-party-inspection/new?qc=${d.id}`)}>Submit for third-party inspection</Button>}{d.permittedTransitions.map((a:string)=><Button loading={busy} key={a} type={['submit','approve'].includes(a)?'primary':'default'} onClick={()=>run(a)}>{a==='approve'?'Approve disposition':a==='submit'?'Save & submit QC':a.replace(/_/g,' ')}</Button>)}</Space>}/>
 <Card className="card doc-top"><DocSteps steps={[{key:'draft',label:'Sample & tests'},{key:'in_review',label:'QA lead'},{key:'posted',label:'Disposition posted'}]} status={d.status}/><div className="doc-stats">{Object.entries(d.balances).map(([k,v])=><div key={k}><span>{k==='accepted'?'Available to issue':k}</span><b>{String(v)} {d.uom}</b></div>)}</div></Card>
 {(d.tpi??[]).length>0&&<Alert type={d.tpi.some((t:any)=>t.status==='closed'&&t.result==='pass')?'success':'info'} showIcon message="Third-party inspection" description={d.tpi.map((t:any)=><div key={t.id}><Link to={`/procurement/third-party-inspection/${t.id}`}>{t.documentNo}</Link> · {t.agency||'agency'} · {t.status==='closed'?`report ${t.reportNo}: ${t.result.toUpperCase()}`:t.status==='sent'?'with agency':'draft'}</div>)}/>}
 {d.labTestRequired&&<Alert type="warning" showIcon message="PO requires a third-party lab test" description="Enter the lab sample / test reference and attach the lab test report below before submitting this QC."/>}
 {error&&<Alert type="error" message={error} closable onClose={()=>setError('')}/>}
 <Card className="card" title="Frozen receipt specification"><p><b>{d.specVersion}</b></p><p>{d.specSnapshot||'No additional specification on PO'}</p>{d.sourceReceiptId&&<Link to={`/procurement/grn/${d.sourceReceiptId}`}>Source GRN</Link>}</Card>
 <Card className="card" title="Sample results & disposition"><Form form={form} layout="vertical" disabled={!d.permissions.edit} onFinish={async v=>{setBusy(true);try{const saved=await api(`/raw-material-qc/${id}`,{method:'PATCH',body:{...v,expectedVersion:loaded}});setLoaded(saved.version);form.setFieldsValue({...saved,decision:saved.decision==='split'?undefined:saved.decision});qc.invalidateQueries();message.success('Inspection saved');}catch(e){setError(errorText(e));}finally{setBusy(false);}}}>
 {d.ordered&&<div className="qc-compare">
  <div className="qc-side"><h4>Ordered · {d.ordered.poNo}</h4>
   <dl><dt>Material</dt><dd>{d.ordered.item} <span className="muted">{d.ordered.itemCode}</span></dd>
   <dt>Size / spec / grade</dt><dd>{d.ordered.spec||'—'}</dd>
   <dt>Ordered qty</dt><dd>{d.ordered.orderedQty} {d.ordered.uom}</dd>
   <dt>Received (GRN {d.ordered.grnNo})</dt><dd><b>{d.ordered.receivedQty} {d.ordered.receivedUom}</b></dd>
   <dt>Vendor</dt><dd>{d.ordered.vendor}</dd>
   {d.ordered.testCertificate&&<><dt>PO asks</dt><dd><Tag color="blue">MTC with every lot</Tag></dd></>}</dl></div>
  <div className="qc-side qc-recv"><h4>Received · as checked</h4>
   <Form.Item name="specMatches" label="Matches the order?"><Segmented options={[{label:'Same as ordered',value:true as any},{label:'Different',value:false as any}]} onChange={(v:any)=>{if(v===true)form.setFieldValue('receivedSpec',d.ordered.spec);}}/></Form.Item>
   <Form.Item name="receivedSpec" label="Actual size / spec received" tooltip="e.g. RHS 52x52x2.5 mm when 50x50x2 was ordered"><Input maxLength={300} placeholder={d.ordered.spec||'Size × size × thickness'}/></Form.Item>
   <div className="receiving-fields"><Form.Item name="receivedGrade" label="Grade"><Input maxLength={100} placeholder="e.g. YST 310 / Fe 500D"/></Form.Item>
   <Form.Item name="heat" label="Heat number"><Input maxLength={100}/></Form.Item><Form.Item name="castNo" label="Cast number"><Input maxLength={100}/></Form.Item><Form.Item name="plateNo" label="Plate number"><Input maxLength={100}/></Form.Item><Form.Item name="batch" label="Batch / lot number"><Input maxLength={100}/></Form.Item></div>
   <Form.Item name="mtcStatus" label="Material test certificate (MTC)" rules={[{required:true,message:'Select one'}]}><Segmented options={[{label:'Received',value:'received'},{label:'Not received',value:'not_received'}]}/></Form.Item>
   <Form.Item noStyle shouldUpdate={(a:any,b:any)=>a.mtcStatus!==b.mtcStatus}>{()=>form.getFieldValue('mtcStatus')==='received'&&<Alert type="info" showIcon style={{marginBottom:12}} message="Attach the MTC in “Certificates, sample photos & lab evidence” below (Test certificate button)."/>}</Form.Item>
  </div></div>}
 {!d.ordered&&<div className="receiving-fields"><Form.Item name="heat" label="Heat number"><Input maxLength={100}/></Form.Item><Form.Item name="batch" label="Batch / lot number"><Input maxLength={100}/></Form.Item></div>}
 <Form.Item name="decision" label="QC result" rules={[{required:true,message:'Select the result'}]}><Segmented options={[{label:'Accept',value:'accept'},{label:'Reject',value:'reject'},{label:'Hold',value:'hold'}]}/></Form.Item>
 <Form.Item name="results" label="Remarks (optional)"><Input.TextArea rows={3}/></Form.Item>
 {d.permissions.edit&&<Button type="primary" htmlType="submit" loading={busy}>Save inspection</Button>}</Form><Alert type="info" style={{marginTop:16}} message="Result applies to the full received quantity. Held stock stays unavailable until reviewed again."/>
 {d.permittedTransitions.length>0&&<Input.TextArea aria-label="QA decision note" placeholder="QA decision note · required for return / reject" value={note} onChange={e=>setNote(e.target.value)} style={{marginTop:16}}/>}</Card>
 <RecordAttachments record={d.id} entity={d.entityId} ownerType="procurement.qualityinspection" editable={d.permissions.edit} quickButtons={[{label:'MTC / test certificate',type:'test_certificate'},{label:'Lab test report',type:'lab_report'},{label:'Material photo',type:'material_photo',accept:'image/*'}]} basePath={`${BASE}/${d.id}`} backLabel="Back to inspection" title="Certificates, sample photos & lab evidence"/>
 <Card className="card" title="Approval history"><Timeline items={d.approvals.flatMap((a:any)=>a.tasks.map((t:any)=>({children:`${t.stage}: ${t.status} · ${t.decidedBy||'pending'} · ${t.note||''}`})))}/></Card></Space>;
}

import {useState} from 'react';
import { Alert, App, Button, Card, DatePicker, Descriptions, Form, Input, Modal, Space } from 'antd';
import { Table } from '../../components/DataTable';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {Link,useNavigate,useParams} from 'react-router-dom';
import dayjs from 'dayjs';
import {api,errorText,newKey} from '../../lib/api';
import {useRecordContext} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import DocSteps from '../../components/DocSteps';
import RecordAttachments from '../../components/RecordAttachments';
import {BASE,money,State,ApprovalHistory,DecisionButtons,ReturnAudit} from './shared';
export default function PurchaseReturnDetail(){
 const {id}=useParams();const nav=useNavigate();const qc=useQueryClient();const {message}=App.useApp();const [note,setNote]=useState('');const [busy,setBusy]=useState(false);const [error,setError]=useState('');const [passForm]=Form.useForm();
 const [passState,setPassState]=useState<{version:number;key:string}>();
 const q=useQuery({queryKey:['purchase-return',id],queryFn:()=>api(`/purchase-returns/${id}`)});const d=q.data;
 useRecordContext(d?.id,d?.projectId,d?.siteId);
 const refresh=()=>{['purchase-return','purchase-returns','purchase-return-passes','purchase-return-history','stock-lots','issue-sources'].forEach(key=>qc.invalidateQueries({queryKey:[key]}));};
 const run=async(action:string)=>{setBusy(true);setError('');try{await api(`/purchase-returns/${id}/transitions`,{method:'POST',body:{action,expectedVersion:d.version,note}});message.success(action==='approve'?'Return approved; stock remains reserved until gate exit':'Purchase return updated');setNote('');refresh();}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 if(q.isError)return <Alert type="error" message={errorText(q.error)}/>;if(!d)return <Card loading/>;
 return <Space direction="vertical" className="receiving-workspace" size="middle"><PageHeader title={<>{d.documentNo} <State value={d.status}/></>} sub={`${d.vendor.name} · ${d.projectCode} · raised by ${d.createdBy}`} crumbs={[{label:'Procurement'},{label:'Purchase Returns',to:BASE},{label:d.documentNo}]} actions={<Space wrap>{d.permissions.edit&&<Button onClick={()=>nav(`${BASE}/${id}/edit`)}>Edit return</Button>}<DecisionButtons actions={d.permittedTransitions} busy={busy} run={run}/>{d.permittedTransitions.includes('create_pass')&&<Button type="primary" onClick={()=>{passForm.resetFields();passForm.setFieldsValue({validFrom:dayjs(),validUntil:dayjs().add(1,'day')});setPassState({version:d.version,key:newKey()});}}>Create outward pass</Button>}</Space>}/>
 {error&&<Alert type="error" message={error} showIcon closable onClose={()=>setError('')}/>}
 <Card className="card doc-top"><DocSteps status={d.status} at={d.status==='cancelled'?'approved':undefined} steps={[{key:'draft',label:'Batch reserved'},{key:'in_review',label:'Purchase approval'},{key:'approved',label:'Authorised'},{key:'dispatched',label:'Gate exit posted'}]}/><div className="doc-stats"><div><span>Batch lines</span><b>{d.lineCount}</b></div><div><span>Expected supplier credit</span><b>{money(d.expectedCredit)}</b></div><div><span>Physical movement</span><b>{d.status==='dispatched'?'Stock exited':'Not dispatched'}</b></div><div><span>Vendor credit</span><b><State value={d.creditStatus}/></b></div></div></Card>
 <Alert type={d.status==='dispatched'?'success':'info'} showIcon message={d.status==='dispatched'?'Outward stock is posted. Finance reconciliation is tracked separately.':'Reserved quantities remain on-hand until an authorised gate operator verifies dispatch.'}/>
 <Card className="card" title="Return information"><Descriptions column={{xs:1,sm:1,md:2,lg:2,xl:2,xxl:2}}><Descriptions.Item label="Supplier">{d.vendor.name}</Descriptions.Item><Descriptions.Item label="Source project">{d.projectCode}</Descriptions.Item><Descriptions.Item label="Return reason" span={2}>{d.reason}</Descriptions.Item>{d.notes&&<Descriptions.Item label="Supporting notes" span={2}>{d.notes}</Descriptions.Item>}</Descriptions>
 {d.permittedTransitions.some((a:string)=>['approve','return','reject','cancel'].includes(a))&&<Form layout="vertical" style={{marginTop:20}}><Form.Item label="Decision / cancellation note"><Input.TextArea aria-label="Purchase return decision note" value={note} onChange={e=>setNote(e.target.value)} rows={3} maxLength={1000} placeholder="Required for correction, rejection or cancellation; retained in the audit trail"/></Form.Item></Form>}
 </Card>
 <Card className="card" title="GRN batches & reserved stock"><Table rowKey="id" pagination={false} dataSource={d.lines} scroll={{x:900}} columns={[
 {title:'Material / batch',render:(_,l:any)=><div className="vd-name"><Link to={`/procurement/warehousing/lots/${l.lotId}`}><b>{l.item}</b></Link><small>Batch {l.batch} · Heat {l.heat||'—'} · {l.bin}</small></div>},
 {title:'Source GRN',render:(_,l:any)=>l.grnId?<Link to={`/procurement/grn/${l.grnId}`}>{l.grnNo}</Link>:l.grnNo},{title:'Condition',render:(_,l:any)=><State value={l.condition}/>},
 {title:'Return quantity',align:'right',render:(_,l:any)=><b>{l.qty} {l.uom}</b>},{title:'Expected credit',align:'right',render:(_,l:any)=>money(l.expectedCredit)},
 ]}/></Card>
 <Card className="card" title="Outward gate passes" extra={d.creditCaseId&&<Link to={`${BASE}/credits/${d.creditCaseId}`}>Open vendor credit case</Link>}><Table rowKey="id" pagination={false} dataSource={d.passes} scroll={{x:730}} columns={[
 {title:'Pass',render:(_,p:any)=><Link to={`${BASE}/passes/${p.id}`}>{p.documentNo}</Link>},{title:'Vehicle',dataIndex:'vehicle'},{title:'Driver',dataIndex:'driverName'},{title:'Return challan / docket',dataIndex:'dispatchRef'},{title:'Status',render:(_,p:any)=><State value={p.status}/>},
 ]}/></Card>
 <RecordAttachments record={d.id} entity={d.entityId} editable={d.permissions.edit} ownerType="procurement.purchasereturn" basePath={`${BASE}/${d.id}`} backLabel="Back to purchase return" title="Return evidence & supplier correspondence"/>
 <ApprovalHistory items={d.approvals}/><ReturnAudit id={d.id}/>
 <Modal open={!!passState} title="Authorise outward vehicle / pass" onCancel={()=>setPassState(undefined)} onOk={()=>passForm.submit()} okText="Issue outward pass" confirmLoading={busy} destroyOnHidden>
 <Form form={passForm} layout="vertical" onFinish={async v=>{setBusy(true);try{const p=await api(`/purchase-returns/${id}/passes`,{method:'POST',idempotencyKey:passState!.key,body:{...v,expectedVersion:passState!.version,validFrom:v.validFrom.toISOString(),validUntil:v.validUntil.toISOString()}});refresh();setPassState(undefined);nav(`${BASE}/passes/${p.id}`);}catch(e){message.error(errorText(e));}finally{setBusy(false);}}}>
 <Form.Item label="Vehicle registration" name="vehicle" rules={[{required:true}]}><Input maxLength={40}/></Form.Item><Form.Item label="Driver name / identity" name="driverName" rules={[{required:true}]}><Input maxLength={100}/></Form.Item><Form.Item label="Return challan / dispatch docket" name="dispatchRef" rules={[{required:true}]}><Input maxLength={100}/></Form.Item>
 <Form.Item label="Valid from" name="validFrom" rules={[{required:true}]}><DatePicker showTime format="DD MMM YYYY HH:mm"/></Form.Item><Form.Item label="Valid until" name="validUntil" rules={[{required:true}]}><DatePicker showTime format="DD MMM YYYY HH:mm"/></Form.Item>
 </Form></Modal>
 </Space>;
}

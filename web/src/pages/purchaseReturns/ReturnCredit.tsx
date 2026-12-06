import {useEffect,useState} from 'react';
import {Alert,App,Button,Card,Form,Input,InputNumber,DatePicker,Space} from 'antd';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {Link,useParams} from 'react-router-dom';
import dayjs from 'dayjs';
import {api,errorText} from '../../lib/api';
import {useRecordContext} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import DocSteps from '../../components/DocSteps';
import RecordAttachments from '../../components/RecordAttachments';
import {BASE,money,State,ApprovalHistory,DecisionButtons} from './shared';
export default function ReturnCredit(){
 const {id}=useParams();const qc=useQueryClient();const {message}=App.useApp();const [form]=Form.useForm();const [loaded,setLoaded]=useState<number>();const [note,setNote]=useState('');const [busy,setBusy]=useState(false);const [error,setError]=useState('');
 const q=useQuery({queryKey:['return-credit',id],queryFn:()=>api(`/purchase-return-credits/${id}`)});const d=q.data;
 useRecordContext(d?.id,d?.projectId,d?.siteId);
 useEffect(()=>{if(d&&loaded===undefined){form.setFieldsValue({...d,creditDate:d.creditDate?dayjs(d.creditDate):undefined});setLoaded(d.version);}},[d,loaded,form]);
 const refresh=()=>['return-credit','purchase-return-credits','purchase-returns','purchase-return'].forEach(k=>qc.invalidateQueries({queryKey:[k]}));
 const run=async(action:string)=>{setBusy(true);setError('');try{await api(`/purchase-return-credits/${id}/transitions`,{method:'POST',body:{action,expectedVersion:d.version,note}});refresh();message.success(action==='approve'?'Vendor credit reconciled; no stock movement':'Credit workflow updated');}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 if(q.isError)return <Alert type="error" message={errorText(q.error)}/>;if(!d)return <Card loading/>;
 const variance=d.creditedAmount!==null?Number(d.creditedAmount)-Number(d.expectedAmount):null;
 return <Space direction="vertical" className="receiving-workspace" size="middle"><PageHeader title={<>{d.documentNo} <State value={d.status}/></>} sub={`${d.vendor} · supplier credit for ${d.returnNo}`} crumbs={[{label:'Procurement'},{label:'Purchase Returns',to:BASE},{label:'Vendor credit'}]} actions={<DecisionButtons actions={d.permittedTransitions} busy={busy} run={run}/>}/>
 {error&&<Alert type="error" message={error} showIcon/>}
 <Card className="card doc-top"><DocSteps status={d.status} steps={[{key:'awaiting_credit',label:'Credit requested'},{key:'in_review',label:'Finance checker'},{key:'reconciled',label:'Reconciled'}]}/><div className="doc-stats"><div><span>Expected supplier credit</span><b>{money(d.expectedAmount)}</b></div><div><span>Vendor credit amount</span><b>{d.creditedAmount===null?'Awaiting note':money(d.creditedAmount)}</b></div><div><span>Credit variance</span><b>{variance===null?'—':money(variance)}</b></div><div><span>Physical stock</span><b>Already dispatched</b></div></div></Card>
 <Alert type="info" showIcon message="Credit reconciliation follows physical dispatch separately. Recording or approving this note does not move stock or post an accounting journal."/>
 <Card className="card" title="Vendor credit note" extra={<Link to={`${BASE}/${d.returnId}`}>Original supplier return</Link>}><Form form={form} layout="vertical" disabled={!d.permissions.edit} onFinish={async v=>{setBusy(true);setError('');try{const saved=await api(`/purchase-return-credits/${id}`,{method:'PATCH',body:{...v,expectedVersion:loaded,creditDate:v.creditDate.format('YYYY-MM-DD')}});setLoaded(saved.version);form.setFieldsValue({...saved,creditDate:dayjs(saved.creditDate)});refresh();message.success('Vendor credit note saved');}catch(e){setError(errorText(e));}finally{setBusy(false);}}}>
 <div className="receiving-fields"><Form.Item name="creditNoteNo" label="Vendor credit note number" rules={[{required:true}]}><Input maxLength={100}/></Form.Item><Form.Item name="creditDate" label="Credit note date" rules={[{required:true}]}><DatePicker disabledDate={date=>date.isAfter(dayjs(),'day')}/></Form.Item><Form.Item name="creditedAmount" label="Credit amount (₹)" rules={[{required:true}]}><InputNumber stringMode min="0" precision={2}/></Form.Item></div>
 {d.status==='rejected'&&<Form.Item name="correctionReason" label="Correction after finance rejection" rules={[{required:true}]}><Input.TextArea maxLength={500} rows={3}/></Form.Item>}
 <Form.Item name="varianceReason" label="Reason for credit variance"><Input.TextArea maxLength={500} rows={3} placeholder="Required if the vendor note differs from the expected credit"/></Form.Item>{d.permissions.edit&&<Button type="primary" htmlType="submit" loading={busy}>Save credit note</Button>}</Form>
 {d.permittedTransitions.some((a:string)=>['approve','return','reject'].includes(a))&&<Form layout="vertical" style={{marginTop:20}}><Form.Item label="Finance decision note"><Input.TextArea aria-label="Finance reconciliation note" value={note} onChange={e=>setNote(e.target.value)} maxLength={1000} placeholder="Required for return/rejection and approval of any variance"/></Form.Item></Form>}</Card>
 <RecordAttachments record={d.id} entity={d.entityId} editable={d.permissions.edit} ownerType="procurement.purchasereturncredit" basePath={`${BASE}/credits/${d.id}`} backLabel="Back to credit case" title="Vendor credit note / supporting evidence"/>
 <ApprovalHistory items={d.approvals}/>
 </Space>;
}

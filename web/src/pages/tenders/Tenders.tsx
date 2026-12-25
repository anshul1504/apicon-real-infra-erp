import {useEffect,useState} from 'react';
import { Alert, App, Button, Card, Descriptions, Form, Input, InputNumber, Modal, Select, Space, Tag, Timeline } from 'antd';
import { Table } from '../../components/DataTable';
import {PlusOutlined} from '@ant-design/icons';
import {useInfiniteQuery,useQuery,useQueryClient} from '@tanstack/react-query';
import {Link,useNavigate,useParams} from 'react-router-dom';
import {api,errorText,newKey} from '../../lib/api';
import {useCtx,useRecordContext} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import DocSteps from '../../components/DocSteps';
import RecordAttachments from '../../components/RecordAttachments';
import RegisterOverview,{RegisterToolbar,searchRows,titleStatus} from '../../components/RegisterOverview';
const BASE='/projects/tenders',AG='/projects/agreements';
const money=(v:any)=>Number(v??0).toLocaleString('en-IN',{style:'currency',currency:'INR',maximumFractionDigits:2});
const State=({value}:{value:string})=><Tag color={['approved','won'].includes(value)?'green':['lost','rejected','cancelled'].includes(value)?'red':value==='in_review'?'gold':'blue'}>{titleStatus(value)}</Tag>;
const local=(v:string)=>new Date(new Date(v).getTime()+330*60000).toISOString().slice(0,16);
const when=(v:string)=>new Date(v).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'});
export function TenderList({agreements=false}:{agreements?:boolean}){
 const {entity,project,me}=useCtx();const [text,setText]=useState(''),[status,setStatus]=useState('all');
 const name=agreements?'Client agreements':'Tender register',path=agreements?AG:BASE,endpoint=agreements?'client-agreements':'tenders';
 const q=useInfiniteQuery({queryKey:[endpoint,entity?.id,project?.id],initialPageParam:'',queryFn:({pageParam})=>api(`/${endpoint}?${new URLSearchParams({...entity?{entity:entity.id}:{},...project?{project:project.id}:{},...pageParam?{cursor:pageParam}:{}})}`),getNextPageParam:(last:any)=>last.nextCursor||undefined});
 const rows=q.data?.pages.flatMap(p=>p.items)??[];const visible=searchRows(status==='all'?rows:rows.filter(r=>r.status===status),text);
 const maker=me?.roles.some(r=>['SUPER_ADMIN','PMO_PLANNER','CONTRACTS_MAKER'].includes(r));
 return <Space direction="vertical" size="middle" className="receiving-workspace"><PageHeader title={name} sub={agreements?'Signed client contracts linked to won tenders, independently checked before approval.':'NIT, bid authority, actual portal submission and client award results.'} actions={<Space wrap><Link to={agreements?BASE:AG}><Button>{agreements?'Tender register':'Client agreements'}</Button></Link>{!agreements&&maker&&<Link to={BASE+'/new'}><Button type="primary" icon={<PlusOutlined/>}>New tender</Button></Link>}</Space>}/>
 <RegisterOverview loading={q.isLoading} metrics={[
 {label:'Loaded records',value:rows.length,hint:'Selected entity / project',tone:'blue'},
 {label:'Awaiting approval',value:rows.filter(r=>r.status==='in_review').length,hint:'Independent PM review',tone:'amber'},
 {label:agreements?'Approved agreements':'Submitted bids',value:rows.filter(r=>r.status===(agreements?'approved':'bid_submitted')).length,hint:'Recorded documents',tone:'slate'},
 {label:agreements?'Approved value':'Won tenders',value:agreements?money(rows.filter(r=>r.status==='approved').reduce((n,r)=>n+Number(r.contractValue),0)):rows.filter(r=>r.status==='won').length,hint:agreements?'Loaded approved contracts · INR':'Client results recorded',tone:'green'},
 ]}/>
 <Card className="card register-card">{q.isError&&<Alert type="error" message={errorText(q.error)}/>}<RegisterToolbar exportRows={visible} title={name} count={visible.length} text={text} onSearch={setText} onRefresh={()=>q.refetch()} loading={q.isFetching}><Select aria-label="Register status" value={status} onChange={setStatus} style={{minWidth:180}} options={[{value:'all',label:'All statuses'},...[...new Set(rows.map(r=>r.status))].map(s=>({value:s,label:titleStatus(s)}))]}/></RegisterToolbar>
 <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" loading={q.isLoading} dataSource={visible} scroll={{x:900}} columns={[
 {title:agreements?'Agreement':'Tender / NIT',render:(_,r:any)=><div className="vd-name"><Link to={`${path}/${r.id}`}><b>{r.documentNo}</b></Link><small>{agreements?r.agreementNo:r.nitNo}</small></div>},
 {title:'Client authority',dataIndex:'authority'},{title:agreements?'LOA':'Work',dataIndex:agreements?'loaNo':'title'},
 {title:agreements?'Contract value':'Bid value',align:'right',render:(_,r:any)=>money(agreements?r.contractValue:r.bidValue)},
 {title:agreements?'Completion':'Bid deadline (IST)',render:(_,r:any)=>agreements?r.completionDate:when(r.submissionDeadline)},
 {title:'Status',render:(_,r:any)=><State value={r.status}/>},
 ]}/>{q.hasNextPage&&<Button onClick={()=>q.fetchNextPage()} loading={q.isFetchingNextPage}>Load more</Button>}</Card></Space>;
}
const tenderFields=[['nitNo','NIT / tender number','text'],['authority','Client / issuing authority','text'],['title','Work / bridge package title','text'],['publicationDate','NIT publication date','date'],['submissionDeadline','Bid deadline (IST)','datetime-local'],['estimatedValue','Estimated value (₹)','money'],['bidValue','Proposed bid value (₹)','money'],['completionDays','Completion duration (days)','integer'],['location','Work location','optional']];
const agreementFields=[['loaNo','LOA number','text'],['loaDate','LOA date','date'],['agreementNo','Agreement number','text'],['agreementDate','Agreement date','date'],['contractValue','Contract value (₹)','money'],['commencementDate','Commencement date','date'],['completionDate','Original completion date','date'],['engineer','Independent / Authority Engineer','optional']];
export function TenderForm({agreement=false}:{agreement?:boolean}){
 const {id,tenderId}=useParams(),nav=useNavigate();const {project}=useCtx();const [form]=Form.useForm();const [error,setError]=useState(''),[busy,setBusy]=useState(false);const [operation]=useState(newKey);
 const path=agreement?AG:BASE,endpoint=agreement?'client-agreements':'tenders';
 const q=useQuery({queryKey:[endpoint,id],enabled:!!id,queryFn:()=>api(`/${endpoint}/${id}`)});
 const source=useQuery({queryKey:['tenders',tenderId],enabled:agreement&&!!tenderId,queryFn:()=>api(`/tenders/${tenderId}`)});
 const d=q.data;useRecordContext(d?.id,d?.projectId,undefined,d?.entityId);
 useEffect(()=>{if(d)form.setFieldsValue({...d,...d.submissionDeadline?{submissionDeadline:local(d.submissionDeadline)}:{}});},[d,form]);
 if(q.isError||source.isError)return <Alert type="error" message={errorText(q.error||source.error)}/>;
 if(id&&q.isLoading||tenderId&&source.isLoading)return <Card loading/>;
 const save=async(v:any)=>{setBusy(true);setError('');try{
 const body={...v,...id?{expectedVersion:d.version}:agreement?{expectedVersion:source.data.version}:{projectId:project?.id}};
 if(body.submissionDeadline)body.submissionDeadline=new Date(body.submissionDeadline+':00+05:30').toISOString();
 const r=await api(id?`/${endpoint}/${id}`:agreement?`/tenders/${tenderId}/agreement`:'/tenders',{method:id?'PATCH':'POST',body,idempotencyKey:id?undefined:operation});nav(`${path}/${r.id}`);
 }catch(e){setError(errorText(e));}finally{setBusy(false);}};
 return <Space direction="vertical" size="middle" className="receiving-workspace"><PageHeader title={`${id?'Edit': 'New'} ${agreement?'client agreement':'tender'}`} sub={agreement?`${source.data?.documentNo||d?.tenderNo||''} · Enter the signed LOA and agreement terms.`:`${project?.code||'Select a project'} · INR values · bid submission time shown in IST.`} actions={<Link to={id?`${path}/${id}`:agreement?`${BASE}/${tenderId}`:BASE}><Button>Back</Button></Link>}/>{error&&<Alert type="error" message={error}/>}
 <Card className="card" title={agreement?'Signed contract particulars':'Tender particulars'}><Form form={form} layout="vertical" onFinish={save} disabled={!!id&&!d?.permissions.edit}>
 <div className="receiving-fields">{(agreement?agreementFields:tenderFields).map(([name,label,type])=><Form.Item key={name} name={name} label={label} rules={type==='optional'?[]:[{required:true}]}>{type==='money'||type==='integer'?<InputNumber min={type==='integer'?1:0.01} precision={type==='integer'?0:2} stringMode={type==='money'} style={{width:'100%'}}/>:<Input type={['date','datetime-local'].includes(type)?type:'text'} maxLength={name==='title'||name==='location'?300:200}/>}</Form.Item>)}</div>
 {agreement&&<Form.Item name="variationReason" label="Reason for value difference from approved bid"><Input.TextArea rows={2} maxLength={1000}/></Form.Item>}
 <Form.Item name="notes" label="Notes / scope"><Input.TextArea rows={3} maxLength={10000}/></Form.Item><Button type="primary" htmlType="submit" loading={busy} disabled={!id&&!agreement&&!project}>Save draft</Button></Form></Card></Space>;
}
export function TenderDetail({agreement=false}:{agreement?:boolean}){
 const {id}=useParams();const qc=useQueryClient(),nav=useNavigate();const {message}=App.useApp();const [action,setAction]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState('');const [form]=Form.useForm();
 const endpoint=agreement?'client-agreements':'tenders',path=agreement?AG:BASE,owner=agreement?'projects.clientagreement':'projects.tender';
 const q=useQuery({queryKey:[endpoint,id],queryFn:()=>api(`/${endpoint}/${id}`)});const d=q.data;useRecordContext(d?.id,d?.projectId,undefined,d?.entityId);
 const files=useQuery({queryKey:['tender-proof',id,d?.version],enabled:!!d,queryFn:()=>api(`/files?ownerType=${owner}&ownerId=${id}`)});
 const run=async(v:any)=>{setBusy(true);setError('');try{
 const body={...v,action,expectedVersion:d.version};if(body.bidSubmittedAt)body.bidSubmittedAt=new Date(body.bidSubmittedAt+':00+05:30').toISOString();
 const r=await api(`/${endpoint}/${id}/transitions`,{method:'POST',body});qc.setQueryData([endpoint,id],r);qc.invalidateQueries();setAction('');message.success('Record updated');
 }catch(e){setError(errorText(e));}finally{setBusy(false);}};
 if(q.isError)return <Alert type="error" message={errorText(q.error)}/>;if(!d)return <Card loading/>;
 const label=(v:string)=>({record_bid:'Record bid submission',won:'Record win',lost:'Record loss',approve:'Approve',submit:'Submit for approval'} as Record<string,string>)[v]||titleStatus(v);
 return <Space direction="vertical" size="middle" className="receiving-workspace"><PageHeader docTitle={`${d.documentNo} · ${agreement?d.agreementNo:d.nitNo}`} title={<>{d.documentNo} <State value={d.status}/></>} sub={`${d.authority} · ${d.project} · ${agreement?d.agreementNo:d.title}`} actions={(d.permissions.edit||d.permittedTransitions.length>0||d.permissions.createAgreement||d.agreementId)?<Space wrap>{d.permissions.edit&&<Button onClick={()=>nav(`${path}/${id}/edit`)}>Edit draft</Button>}{d.permittedTransitions.map((a:string)=><Button key={a} type={['submit','approve','record_bid'].includes(a)?'primary':'default'} onClick={()=>{form.resetFields();setError('');setAction(a);}}>{label(a)}</Button>)}{d.permissions.createAgreement&&<Link to={`${BASE}/${id}/agreement/new`}><Button type="primary">Create LOA / agreement</Button></Link>}{d.agreementId&&<Link to={`${AG}/${d.agreementId}`}><Button>View agreement</Button></Link>}</Space>:undefined}/>
 <Card className="card doc-top"><DocSteps steps={agreement?[{key:'draft',label:'Signed terms'},{key:'in_review',label:'PM review'},{key:'approved',label:'Approved contract'}]:[{key:'draft',label:'NIT / bid'},{key:'in_review',label:'Bid authority'},{key:'approved',label:'Authorised'},{key:'bid_submitted',label:'Bid submitted'},{key:d.status==='lost'?'lost':'won',label:'Result'}]} status={d.status}/><div className="doc-stats"><div><span>{agreement?'Contract value':'Bid value'}</span><b>{money(agreement?d.contractValue:d.bidValue)}</b></div><div><span>{agreement?'Commencement':'Estimated value'}</span><b>{agreement?d.commencementDate:money(d.estimatedValue)}</b></div><div><span>{agreement?'Original completion':'Deadline (IST)'}</span><b>{agreement?d.completionDate:when(d.submissionDeadline)}</b></div></div></Card>
 <Card className="card" title={agreement?'Client agreement':'Tender particulars'}><Descriptions size="small" column={{xs:1,sm:2}} items={(agreement?agreementFields:tenderFields).map(([name,label,type])=>({key:name,label,children:type==='money'?money(d[name]):name==='submissionDeadline'?when(d[name]):d[name]||'—'}))}/>{d.variationReason&&<p><b>Contract value difference: </b>{d.variationReason}</p>}{d.notes&&<p>{d.notes}</p>}{agreement&&<Link to={`${BASE}/${d.tenderId}`}>Source tender {d.tenderNo}</Link>}</Card>
 {!agreement&&(d.bidReference||d.resultDate)&&<Card className="card" title="Submission & client result"><Descriptions size="small" column={{xs:1,sm:2}} items={[{key:'ref',label:'Portal acknowledgement',children:d.bidReference||'—'},{key:'time',label:'Submitted (IST)',children:d.bidSubmittedAt?when(d.bidSubmittedAt):'—'},{key:'result',label:'Result date',children:d.resultDate||'—'},{key:'note',label:'Findings',children:d.resultNote||'—'}]}/></Card>}
 <RecordAttachments record={d.id} entity={d.entityId} ownerType={owner} editable={d.permissions.attachments} basePath={`${path}/${id}`} backLabel="Back to record" title={agreement?'Signed LOA / agreement evidence':'NIT, bid acknowledgement & result evidence'}/>
 <Card className="card" title="Approval history"><Timeline items={d.approvals.flatMap((a:any)=>a.tasks.map((t:any)=>({children:`${t.stage}: ${t.status} · ${t.decidedBy||'pending'} · ${t.note||''}`})))}/></Card>
 <Modal title={label(action)} open={!!action} onCancel={()=>setAction('')} footer={null} destroyOnHidden>{error&&<Alert type="error" message={error}/>}<Form form={form} layout="vertical" onFinish={run}>
 {action==='record_bid'&&<><Form.Item name="bidReference" label="Portal acknowledgement number" rules={[{required:true}]}><Input maxLength={100}/></Form.Item><Form.Item name="bidSubmittedAt" label="Actual submitted time (IST)" rules={[{required:true}]}><Input type="datetime-local"/></Form.Item></>}
 {['won','lost'].includes(action)&&<Form.Item name="resultDate" label="Client result date" rules={[{required:true}]}><Input type="date"/></Form.Item>}
 {['record_bid','won','lost'].includes(action)&&<Form.Item name="proofFileId" label="Supporting attachment" rules={[{required:true}]}><Select placeholder="Choose uploaded evidence" options={files.data?.items.map((f:any)=>({value:f.id,label:f.filename}))}/></Form.Item>}
 <Form.Item name="note" label="Decision / findings" rules={['return','reject','won','lost','cancel'].includes(action)?[{required:true}]:[]}><Input.TextArea maxLength={1000} rows={3}/></Form.Item><Button htmlType="submit" type="primary" loading={busy}>Confirm</Button></Form></Modal></Space>;
}

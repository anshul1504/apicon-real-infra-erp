import {useState} from 'react';
import { Alert, App, Button, Card, Descriptions, Empty, Form, Input, Modal, Select, Space, Tag, Timeline } from 'antd';
import { Table } from '../../components/DataTable';
import {PlusOutlined} from '@ant-design/icons';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {Link,useNavigate,useParams} from 'react-router-dom';
import {api,errorText,newKey} from '../../lib/api';
import {useCtx,useRecordContext} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import DocSteps from '../../components/DocSteps';
import RecordAttachments from '../../components/RecordAttachments';
import RegisterOverview,{RegisterToolbar,searchRows,titleStatus} from '../../components/RegisterOverview';

const BASE='/projects/drawings';
const when=(v:string)=>v?new Date(v).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'}):'—';
const lbl=(v:string)=>v==='gad'?'GAD':v==='construction'?'GFC (construction)':titleStatus(v);
const State=({value}:{value:string})=><Tag color={value==='issued'?'green':value==='superseded'?'default':['rejected','cancelled'].includes(value)?'red':value==='in_review'?'gold':value==='approved'?'cyan':'blue'}>{titleStatus(value)}</Tag>;

export function DrawingRegister(){
 const {project}=useCtx();const nav=useNavigate();const {message}=App.useApp();const qc=useQueryClient();
 const [text,setText]=useState(''),[disc,setDisc]=useState('all'),[open,setOpen]=useState(false),[rev,setRev]=useState<any>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false);const [op,setOp]=useState(newKey);
 const q=useQuery({queryKey:['project-drawings',project?.id],enabled:!!project,queryFn:()=>api(`/project-drawings/${project!.id}`)});
 const mine=useQuery({queryKey:['drawing-acks'],queryFn:()=>api('/drawing-revisions/my-pending')});
 if(!project)return <Card className="card"><Empty description="Select a project in the context switcher"/></Card>;
 const d=q.data;const rows:any[]=d?.items??[];const visible=searchRows(disc==='all'?rows:rows.filter(r=>r.discipline===disc),text);
 const create=async(v:any)=>{setBusy(true);setError('');try{await api(`/project-drawings/${project.id}/drawings`,{method:'POST',body:{...v,wbsIds:v.wbsIds??[]},idempotencyKey:op});setOp(newKey());setOpen(false);message.success('Drawing registered');qc.invalidateQueries({queryKey:['project-drawings']});}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const addRev=async(v:any)=>{setBusy(true);setError('');try{const r=await api(`/drawings/${rev.id}/revisions`,{method:'POST',body:v,idempotencyKey:op});setOp(newKey());nav(`${BASE}/revisions/${r.id}`);}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 return <Space direction="vertical" size="middle" className="receiving-workspace">
  <PageHeader title="Drawings" sub={`${project.code} · Register, revisions, PM technical review, GFC issue with IE / client approval, distribution and site acknowledgement.`} actions={d?.permissions.create&&<Button type="primary" icon={<PlusOutlined/>} onClick={()=>{setError('');setOpen(true);}}>Register drawing</Button>}/>
  {(mine.data?.items??[]).length>0&&<Alert type="warning" showIcon message={<>Please acknowledge: {mine.data.items.map((x:any,i:number)=><span key={x.id}>{i?', ':''}<Link to={`${BASE}/revisions/${x.id}`}>{x.number} {x.revisionCode}</Link></span>)}</>}/>}
  <RegisterOverview loading={q.isLoading} metrics={[
   {label:'Drawings',value:rows.length,hint:'Registered for this project',tone:'blue'},
   {label:'Current GFC',value:rows.filter(r=>r.current?.purpose==='construction').length,hint:'Good for construction',tone:'green'},
   {label:'Under review / to issue',value:rows.filter(r=>r.open).length,hint:'Open revisions',tone:'amber'},
   {label:'Pending acknowledgements',value:rows.reduce((n,r)=>n+r.pendingAcks,0),hint:'Current issues',tone:'slate'},
  ]}/>
  <Card className="card register-card">{q.isError&&<Alert type="error" message={errorText(q.error)}/>}<RegisterToolbar exportRows={visible} title="Drawing register" count={visible.length} text={text} onSearch={setText} onRefresh={()=>q.refetch()} loading={q.isFetching}><Select aria-label="Discipline" value={disc} onChange={setDisc} style={{minWidth:180}} options={[{value:'all',label:'All disciplines'},...(d?.choices.disciplines??[]).map((x:string)=>({value:x,label:lbl(x)}))]}/></RegisterToolbar>
   <Table rowKey="id" loading={q.isLoading} dataSource={visible} scroll={{x:1000}} pagination={{pageSize:25,hideOnSinglePage:true}} columns={[
    {title:'Drawing',render:(_,r:any)=><div className="vd-name"><b>{r.number}</b><small>{r.title}</small></div>},
    {title:'Discipline / type',render:(_,r:any)=>`${lbl(r.discipline)} · ${lbl(r.drawingType)}`},{title:'WBS',render:(_,r:any)=>r.wbs.map((w:any)=>w.code).join(', ')||'—'},
    {title:'Current issue',render:(_,r:any)=>r.current?<Link to={`${BASE}/revisions/${r.current.id}`}><Tag color="green">{r.current.revisionCode}</Tag>{lbl(r.current.purpose)}</Link>:<span className="muted">Not issued</span>},
    {title:'Open revision',render:(_,r:any)=>r.open?<Link to={`${BASE}/revisions/${r.open.id}`}>{r.open.revisionCode} · {titleStatus(r.open.status)}</Link>:'—'},
    {title:'Acks pending',dataIndex:'pendingAcks',align:'right'},
    {title:'',width:130,render:(_,r:any)=>d.permissions.create&&!r.open&&<Button size="small" onClick={()=>{setError('');setRev(r);}}>New revision</Button>}]}/></Card>
  <Modal title="Register drawing" open={open} onCancel={()=>setOpen(false)} footer={null} width={640} destroyOnHidden>{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}<Form layout="vertical" onFinish={create} initialValues={{discipline:'structural',drawingType:'gad'}}>
   <div className="receiving-fields"><Form.Item name="number" label="Drawing number" rules={[{required:true}]}><Input maxLength={80} placeholder="SKY/GAD/P1-001"/></Form.Item><Form.Item name="title" label="Title" rules={[{required:true}]}><Input maxLength={300}/></Form.Item>
   <Form.Item name="discipline" label="Discipline"><Select options={(d?.choices.disciplines??[]).map((x:string)=>({value:x,label:lbl(x)}))}/></Form.Item><Form.Item name="drawingType" label="Type"><Select options={(d?.choices.types??[]).map((x:string)=>({value:x,label:lbl(x)}))}/></Form.Item></div>
   <Form.Item name="wbsIds" label="Linked WBS"><Select mode="multiple" allowClear showSearch optionFilterProp="label" options={(d?.wbs??[]).map((w:any)=>({value:w.id,label:`${w.code} ${w.name}`}))}/></Form.Item><Button type="primary" htmlType="submit" loading={busy}>Register</Button></Form></Modal>
  <Modal title={`New revision · ${rev?.number??''}`} open={!!rev} onCancel={()=>setRev(null)} footer={null} destroyOnHidden>{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}<Form layout="vertical" onFinish={addRev} initialValues={{purpose:'construction'}}>
   <div className="receiving-fields"><Form.Item name="revisionCode" label="Revision code" rules={[{required:true}]}><Input maxLength={10} placeholder={rev?.current?`after ${rev.current.revisionCode}`:'R0'}/></Form.Item><Form.Item name="purpose" label="Issue purpose"><Select options={(d?.choices.purposes??[]).map((x:string)=>({value:x,label:lbl(x)}))}/></Form.Item></div>
   <Form.Item name="clientApprovalRef" label="IE / client approval reference (needed for GFC)"><Input maxLength={200}/></Form.Item>
   <Form.Item name="changeNote" label="What changed" rules={rev?.revisions?[{required:true}]:[]}><Input.TextArea rows={2} maxLength={2000}/></Form.Item><Button type="primary" htmlType="submit" loading={busy}>Create revision</Button></Form></Modal>
 </Space>;
}

export function DrawingRevisionDetail(){
 const {id}=useParams();const qc=useQueryClient();const {message}=App.useApp();const [action,setAction]=useState(''),[error,setError]=useState(''),[busy,setBusy]=useState(false);const [form]=Form.useForm();
 const q=useQuery({queryKey:['drawing-revision',id],queryFn:()=>api(`/drawing-revisions/${id}`)});const d=q.data;useRecordContext(d?.id,d?.projectId,undefined,d?.entityId);
 const reg=useQuery({queryKey:['project-drawings',d?.projectId],enabled:!!d&&action==='issue',queryFn:()=>api(`/project-drawings/${d.projectId}`)});
 if(q.isError)return <Alert type="error" message={errorText(q.error)}/>;if(!d)return <Card loading/>;
 const set=(r:any)=>{qc.setQueryData(['drawing-revision',id],r);qc.invalidateQueries();};
 const run=async(v:any)=>{setBusy(true);setError('');try{set(await api(`/drawing-revisions/${id}/transitions`,{method:'POST',body:{action,expectedVersion:d.version,note:v.note||'',recipients:v.recipients??[]}}));setAction('');message.success('Updated');}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const ack=async()=>{try{set(await api(`/drawing-revisions/${id}/acknowledge`,{method:'POST',body:{}}));message.success('Acknowledged');}catch(e){message.error(errorText(e));}};
 const saveRef=async(v:any)=>{try{set(await api(`/drawing-revisions/${id}`,{method:'PATCH',body:{expectedVersion:d.version,...v}}));message.success('Saved');}catch(e){message.error(errorText(e));}};
 const names:Record<string,string>={submit:'Submit for technical review',approve:'Approve',return:'Return',reject:'Reject',issue:'Issue & distribute',cancel:'Cancel'};
 return <Space direction="vertical" size="middle" className="receiving-workspace"><PageHeader docTitle={`${d.number} ${d.revisionCode} · Drawing`} title={<>{d.number} · {d.revisionCode} <State value={d.status}/></>} sub={`${d.title} · ${lbl(d.purpose)}${d.clientApprovalRef?` · ${d.clientApprovalRef}`:''}`} actions={<Space wrap><Link to={BASE}><Button>Register</Button></Link>{d.permissions.acknowledge&&<Button type="primary" onClick={ack}>Acknowledge receipt</Button>}{d.permittedTransitions.map((a:string)=><Button key={a} type={['submit','approve','issue'].includes(a)?'primary':'default'} danger={['reject','cancel'].includes(a)} onClick={()=>{form.resetFields();setError('');setAction(a);}}>{names[a]}</Button>)}</Space>}/>
  {d.status==='superseded'&&<Alert type="warning" showIcon message={`Superseded ${when(d.supersededAt)} — do not use for construction.`}/>}
  <Card className="card doc-top"><DocSteps steps={[{key:'draft',label:'Upload'},{key:'in_review',label:'Technical review'},{key:'approved',label:'Approved'},{key:'issued',label:'Issued'}]} status={d.status==='superseded'?'issued':d.status}/></Card>
  <Card className="card" title="Revision"><Descriptions size="small" column={{xs:1,sm:2}} items={[{key:'p',label:'Purpose',children:lbl(d.purpose)},{key:'c',label:'IE / client approval',children:d.clientApprovalRef||'—'},{key:'n',label:'Change',children:d.changeNote||'First issue'},{key:'i',label:'Issued',children:d.issuedAt?`${when(d.issuedAt)} · ${d.issuedBy}`:'—'},{key:'f',label:'Issued file',children:d.file?`${d.file.filename} · rev ${d.file.revision} · ${String(d.file.checksum).slice(0,12)}…`:'—'}]}/>
   {d.permissions.edit&&<Form layout="inline" style={{marginTop:12}} onFinish={saveRef} initialValues={{clientApprovalRef:d.clientApprovalRef}}><Form.Item name="clientApprovalRef" label="IE / client approval ref"><Input maxLength={200} style={{width:260}}/></Form.Item><Button htmlType="submit">Save</Button></Form>}</Card>
  <RecordAttachments record={d.id} entity={d.entityId} ownerType="projects.drawingrevision" editable={d.permissions.edit} basePath={`${BASE}/revisions/${id}`} backLabel="Back to drawing" title="Drawing file"/>
  <Card className="card" title="Distribution & acknowledgement"><Table rowKey="username" size="small" pagination={false} dataSource={d.distribution} locale={{emptyText:'Not distributed'}} columns={[{title:'Recipient',dataIndex:'user'},{title:'Notified',render:(_,r:any)=>when(r.notifiedAt)},{title:'Acknowledged',render:(_,r:any)=>r.acknowledgedAt?<Tag color="green">{when(r.acknowledgedAt)}</Tag>:<Tag color="gold">Pending</Tag>},{title:'Note',dataIndex:'note'}]}/></Card>
  <Card className="card" title="Revision history"><Table rowKey="id" size="small" pagination={false} dataSource={d.history} columns={[{title:'Revision',render:(_,r:any)=>r.id===d.id?<b>{r.revisionCode}</b>:<Link to={`${BASE}/revisions/${r.id}`}>{r.revisionCode}</Link>},{title:'Purpose',render:(_,r:any)=>lbl(r.purpose)},{title:'Status',render:(_,r:any)=><State value={r.status}/>},{title:'Issued',render:(_,r:any)=>when(r.issuedAt)},{title:'Superseded',render:(_,r:any)=>when(r.supersededAt)}]}/></Card>
  <Card className="card" title="Review history"><Timeline items={d.approvals.flatMap((a:any)=>a.tasks.map((t:any)=>({children:`${t.stage}: ${t.status} · ${t.decidedBy||'pending'} · ${t.note||''}`})))}/></Card>
  <Modal title={names[action]} open={!!action} onCancel={()=>setAction('')} footer={null} destroyOnHidden>{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}<Form form={form} layout="vertical" onFinish={run}>
   {action==='issue'&&<><p>The previous issued revision becomes superseded. The exact file revision and checksum are frozen.</p><Form.Item name="recipients" label="Distribute to"><Select mode="multiple" showSearch optionFilterProp="label" options={(reg.data?.team??[]).map((u:any)=>({value:u.id,label:u.name}))}/></Form.Item></>}
   <Form.Item name="note" label="Note" rules={['return','reject'].includes(action)?[{required:true}]:[]}><Input.TextArea rows={3} maxLength={2000}/></Form.Item><Button type="primary" htmlType="submit" loading={busy}>Confirm</Button></Form></Modal>
 </Space>;
}

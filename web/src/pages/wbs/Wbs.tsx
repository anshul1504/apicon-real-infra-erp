import {useMemo,useState} from 'react';
import { Alert, App, Button, Card, Empty, Form, Input, InputNumber, Modal, Select, Space, Tabs, Tag, Timeline, Tooltip } from 'antd';
import { Table } from '../../components/DataTable';
import {DeleteOutlined,EditOutlined,MinusCircleOutlined,PlusOutlined} from '@ant-design/icons';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {Link,useNavigate,useParams} from 'react-router-dom';
import {api,errorText,newKey} from '../../lib/api';
import {useCtx,useRecordContext} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import DocSteps from '../../components/DocSteps';
import RegisterOverview,{titleStatus} from '../../components/RegisterOverview';

const KINDS=[{value:'reparent',label:'Move under another parent'},{value:'recode',label:'Change code'},{value:'quantity',label:'Change quantity / UOM'},{value:'deactivate',label:'Deactivate'},{value:'reactivate',label:'Reactivate'}];
const when=(v:string)=>v?new Date(v).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'}):'—';
const State=({value}:{value:string})=><Tag color={value==='approved'?'green':['rejected','cancelled'].includes(value)?'red':value==='in_review'?'gold':'blue'}>{titleStatus(value)}</Tag>;

function build(rows:any[]){const by:Record<string,any>={};rows.forEach(r=>by[r.id]={...r,key:r.id,childCount:r.children,children:undefined});const roots:any[]=[];
 rows.forEach(r=>{const n=by[r.id];if(r.parentId&&by[r.parentId]){(by[r.parentId].children??=[]).push(n);}else roots.push(n);});return roots;}

export function WbsPage(){
 const {project}=useCtx();const qc=useQueryClient();const nav=useNavigate();const {message,modal}=App.useApp();
 const q=useQuery({queryKey:['project-wbs',project?.id],enabled:!!project,queryFn:()=>api(`/project-wbs/${project!.id}`)});
 const [edit,setEdit]=useState<any>(null),[change,setChange]=useState(false),[publish,setPublish]=useState(false),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const [form]=Form.useForm(),[cform]=Form.useForm();const [expanded,setExpanded]=useState<string[]|null>(null);const [op,setOp]=useState(newKey);
 const d=q.data;const treeRows=useMemo(()=>build(d?.items??[]),[d]);
 const versions=useQuery({queryKey:['project-wbs',project?.id,'versions'],enabled:!!project,queryFn:()=>api(`/project-wbs/${project!.id}/versions`)});
 const changes=useQuery({queryKey:['project-wbs',project?.id,'changes'],enabled:!!project,queryFn:()=>api(`/project-wbs/${project!.id}/changes`)});
 if(!project)return <Card className="card"><Empty description="Select a project in the context switcher"/></Card>;
 if(q.isError)return <Alert type="error" message={errorText(q.error)}/>;
 const refresh=()=>qc.invalidateQueries({queryKey:['project-wbs',project.id]});
 const saveNode=async(v:any)=>{setBusy(true);setError('');try{
  const body={...v,quantity:v.quantity==null?null:String(v.quantity)};
  if(edit.id)await api(`/wbs-nodes/${edit.id}`,{method:'PATCH',body:{...body,expectedVersion:edit.version}});else await api(`/project-wbs/${project.id}/nodes`,{method:'POST',body,idempotencyKey:op});
  setEdit(null);setOp(newKey());message.success('WBS saved');refresh();}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const remove=(r:any)=>modal.confirm({title:`Delete ${r.code}?`,content:'Only unpublished, unreferenced nodes can be deleted.',okButtonProps:{danger:true},onOk:async()=>{try{await api(`/wbs-nodes/${r.id}`,{method:'DELETE'});refresh();}catch(e){message.error(errorText(e));}}});
 const doPublish=async(v:any)=>{setBusy(true);setError('');try{const r=await api(`/project-wbs/${project.id}/publish`,{method:'POST',body:v});setPublish(false);message.success(`Structure version ${r.version} published`);refresh();}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const saveChange=async(v:any)=>{setBusy(true);setError('');try{const lines=(v.lines??[]).map((l:any)=>({...l,quantity:l.quantity==null?undefined:String(l.quantity)}));
  const r=await api(`/project-wbs/${project.id}/changes`,{method:'POST',body:{reason:v.reason,lines},idempotencyKey:op});setOp(newKey());nav(`/projects/wbs/changes/${r.id}`);}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const nodeOpts=(d?.items??[]).map((n:any)=>({value:n.id,label:`${n.code} — ${n.name}`}));
 const posted=(d?.items??[]).filter((r:any)=>r.posted).length;
 return <Space direction="vertical" size="middle" className="receiving-workspace">
  <PageHeader title="Work Breakdown Structure" sub={`${d?.project.code??project.code} · Draft nodes edit freely; published or referenced nodes change only through a PM-approved revision.`} actions={d&&<Space wrap>
   {d.permissions.create&&<Button icon={<PlusOutlined/>} onClick={()=>{form.resetFields();setError('');setEdit({});}}>Add root node</Button>}
   {d.permissions.revise&&<Button onClick={()=>{cform.resetFields();cform.setFieldsValue({lines:[{}]});setError('');setChange(true);}}>Request revision</Button>}
   {d.permissions.publish&&<Button type="primary" disabled={!d.drafts} onClick={()=>{setError('');setPublish(true);}}>Publish structure{d.drafts?` (${d.drafts})`:''}</Button>}</Space>}/>
  {d?.openChange&&<Alert type="info" showIcon message={<>Open revision <Link to={`/projects/wbs/changes/${d.openChange.id}`}>{d.openChange.documentNo}</Link> · {titleStatus(d.openChange.status)}</>}/>}
  <RegisterOverview loading={q.isLoading} metrics={[
   {label:'WBS nodes',value:d?.items.length??0,hint:'Active and inactive',tone:'blue'},
   {label:'Unpublished drafts',value:d?.drafts??0,hint:'Freely editable',tone:'amber'},
   {label:'Locked nodes',value:posted,hint:'Published or referenced',tone:'slate'},
   {label:'Structure version',value:d?.currentVersion?`v${d.currentVersion}`:'—',hint:'Last published snapshot',tone:'green'},
  ]}/>
  <Tabs items={[
   {key:'tree',label:'Structure',children:<Card className="card register-card"><Table rowKey="id" loading={q.isLoading} dataSource={treeRows} pagination={false} expandable={{expandedRowKeys:expanded??(d?.items??[]).map((r:any)=>r.id),onExpandedRowsChange:(k)=>setExpanded(k as string[])}} scroll={{x:1000}} columns={[
    {title:'Code / name',width:340,render:(_,r:any)=><span className="vd-name" style={{display:'inline-flex',flexDirection:'column',verticalAlign:'top',opacity:r.isActive?1:.5}}><b>{r.code}</b><small>{r.name}</small></span>},
    {title:'Quantity',align:'right',width:130,render:(_,r:any)=>r.quantity?`${Number(r.quantity).toLocaleString('en-IN')} ${r.uom}`:'—'},
    {title:'Cost code',dataIndex:'costCode',width:110,render:(v:string)=>v||'—'},
    {title:'Owner',dataIndex:'owner',width:140,render:(v:string)=>v||'—'},
    {title:'Deliverable',dataIndex:'deliverable',ellipsis:true,render:(v:string)=>v||'—'},
    {title:'State',width:230,render:(_,r:any)=><Space size={4} wrap>{!r.isActive&&<Tag>Inactive</Tag>}{r.published?<Tag color="green">Published</Tag>:<Tag color="gold">Draft</Tag>}{Object.keys(r.references).length>0&&<Tooltip title={Object.entries(r.references).map(([k,v])=>`${k}: ${v}`).join(' · ')}><Tag color="blue">Referenced</Tag></Tooltip>}</Space>},
    {title:'',width:120,render:(_,r:any)=><Space size={2}>
     {d.permissions.create&&r.isActive&&<Tooltip title="Add child"><Button size="small" type="text" icon={<PlusOutlined/>} onClick={()=>{form.resetFields();form.setFieldsValue({parentId:r.id});setError('');setEdit({parent:r});}}/></Tooltip>}
     {d.permissions.edit&&<Tooltip title="Edit"><Button size="small" type="text" icon={<EditOutlined/>} onClick={()=>{form.setFieldsValue({...r,quantity:r.quantity==null?undefined:Number(r.quantity)});setError('');setEdit(r);}}/></Tooltip>}
     {d.permissions.edit&&!r.posted&&!r.childCount&&<Tooltip title="Delete"><Button size="small" type="text" danger icon={<DeleteOutlined/>} onClick={()=>remove(r)}/></Tooltip>}</Space>},
   ]}/></Card>},
   {key:'changes',label:`Revisions (${changes.data?.items.length??0})`,children:<Card className="card register-card"><Table rowKey="id" loading={changes.isLoading} dataSource={changes.data?.items} pagination={false} locale={{emptyText:'No revisions'}} columns={[
    {title:'Revision',render:(_,r:any)=><Link to={`/projects/wbs/changes/${r.id}`}>{r.documentNo}</Link>},{title:'Reason',dataIndex:'reason'},{title:'Changes',render:(_,r:any)=>r.lines.length},{title:'Raised',render:(_,r:any)=>`${r.createdBy} · ${when(r.createdAt)}`},{title:'Status',render:(_,r:any)=><State value={r.status}/>}]}/></Card>},
   {key:'versions',label:`Versions (${versions.data?.items.length??0})`,children:<Card className="card register-card"><Table rowKey="id" loading={versions.isLoading} dataSource={versions.data?.items} pagination={false} locale={{emptyText:'Nothing published yet'}} columns={[
    {title:'Version',dataIndex:'version',width:90,render:(v:number)=>`v${v}`},{title:'Reason',dataIndex:'reason'},{title:'Nodes',dataIndex:'nodes',width:90},{title:'Revision',dataIndex:'change',render:(v:string)=>v||'—'},{title:'Published',render:(_,r:any)=>`${r.by} · ${when(r.at)}`}]}/></Card>},
  ]}/>
  <Modal title={edit?.id?`Edit ${edit.code}`:edit?.parent?`Add under ${edit.parent.code}`:'Add root node'} open={!!edit} onCancel={()=>setEdit(null)} footer={null} width={640} destroyOnHidden>
   {error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}{edit?.posted&&<Alert type="info" showIcon style={{marginBottom:12}} message="Locked node: code, parent and quantity change through a revision. Name, owner, cost code and deliverable can be edited."/>}
   <Form form={form} layout="vertical" onFinish={saveNode}><Form.Item name="parentId" hidden><Input/></Form.Item>
    <div className="receiving-fields"><Form.Item name="code" label="WBS code" rules={[{required:true}]}><Input maxLength={40} disabled={edit?.posted}/></Form.Item><Form.Item name="name" label="Name" rules={[{required:true}]}><Input maxLength={200}/></Form.Item>
    <Form.Item name="quantity" label="Quantity"><InputNumber min={0} precision={3} style={{width:'100%'}} disabled={edit?.posted}/></Form.Item><Form.Item name="uomId" label="UOM"><Select allowClear disabled={edit?.posted} options={d?.uoms.map((u:any)=>({value:u.id,label:u.code}))}/></Form.Item>
    <Form.Item name="costCode" label="Cost code"><Input maxLength={40}/></Form.Item><Form.Item name="ownerId" label="Owner"><Select allowClear showSearch optionFilterProp="label" options={d?.owners.map((u:any)=>({value:u.id,label:u.name}))}/></Form.Item></div>
    <Form.Item name="deliverable" label="Deliverable"><Input maxLength={300}/></Form.Item><Button type="primary" htmlType="submit" loading={busy}>Save</Button></Form></Modal>
  <Modal title="Publish WBS structure" open={publish} onCancel={()=>setPublish(false)} footer={null} destroyOnHidden>{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}<p>{d?.drafts} draft node(s) will be validated and frozen into a new structure version. After publishing, structural changes need a PM-approved revision.</p><Form layout="vertical" onFinish={doPublish}><Form.Item name="note" label="Note"><Input maxLength={2000}/></Form.Item><Button type="primary" htmlType="submit" loading={busy}>Publish</Button></Form></Modal>
  <Modal title="Request WBS revision" open={change} onCancel={()=>setChange(false)} footer={null} width={760} destroyOnHidden>{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}<Form form={cform} layout="vertical" onFinish={saveChange}>
   <Form.Item name="reason" label="Reason" rules={[{required:true}]}><Input.TextArea rows={2} maxLength={2000}/></Form.Item>
   <Form.List name="lines">{(fields,{add,remove})=><>{fields.map(f=><Card key={f.key} size="small" style={{marginBottom:8}}><div className="receiving-fields">
    <Form.Item name={[f.name,'nodeId']} label="Node" rules={[{required:true}]}><Select showSearch optionFilterProp="label" options={nodeOpts}/></Form.Item>
    <Form.Item name={[f.name,'kind']} label="Change" rules={[{required:true}]}><Select options={KINDS}/></Form.Item>
    <Form.Item noStyle shouldUpdate>{()=>{const k=cform.getFieldValue(['lines',f.name,'kind']);return k==='reparent'?<Form.Item name={[f.name,'parentId']} label="New parent (blank = root)"><Select allowClear showSearch optionFilterProp="label" options={nodeOpts}/></Form.Item>:k==='recode'?<Form.Item name={[f.name,'code']} label="New code" rules={[{required:true}]}><Input maxLength={40}/></Form.Item>:k==='quantity'?<><Form.Item name={[f.name,'quantity']} label="New quantity" rules={[{required:true}]}><InputNumber min={0} precision={3} style={{width:'100%'}}/></Form.Item><Form.Item name={[f.name,'uomId']} label="UOM"><Select allowClear options={d?.uoms.map((u:any)=>({value:u.id,label:u.code}))}/></Form.Item></>:null;}}</Form.Item>
   </div>{fields.length>1&&<Button type="text" danger icon={<MinusCircleOutlined/>} onClick={()=>remove(f.name)}>Remove change</Button>}</Card>)}<Button type="dashed" icon={<PlusOutlined/>} onClick={()=>add({})} style={{marginBottom:12}}>Add change</Button></>}</Form.List>
   <Button type="primary" htmlType="submit" loading={busy}>Save draft revision</Button></Form></Modal>
 </Space>;
}

export function WbsChangeDetail(){
 const {id}=useParams();const qc=useQueryClient();const {message}=App.useApp();const [action,setAction]=useState(''),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const q=useQuery({queryKey:['wbs-change',id],queryFn:()=>api(`/wbs-changes/${id}`)});const d=q.data;useRecordContext(d?.id,d?.projectId,undefined,d?.entityId);
 if(q.isError)return <Alert type="error" message={errorText(q.error)}/>;if(!d)return <Card loading/>;
 const run=async(v:any)=>{setBusy(true);setError('');try{const r=await api(`/wbs-changes/${id}/transitions`,{method:'POST',body:{action,expectedVersion:d.version,note:v.note||''}});qc.setQueryData(['wbs-change',id],r);qc.invalidateQueries();setAction('');message.success('Updated');}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const names:Record<string,string>={submit:'Submit for PM approval',approve:'Approve & apply',return:'Return',reject:'Reject',cancel:'Cancel'};
 const fmt=(s:any)=>s?`${s.path}${s.quantity?` · ${s.quantity} ${s.uom}`:''}${s.active===false?' · inactive':''}`:'—';
 return <Space direction="vertical" size="middle" className="receiving-workspace"><PageHeader docTitle={`${d.documentNo} · WBS revision`} title={<>{d.documentNo} <State value={d.status}/></>} sub={`${d.project} · ${d.reason}`} actions={<Space wrap><Link to="/projects/wbs"><Button>WBS</Button></Link>{d.permittedTransitions.map((a:string)=><Button key={a} type={['submit','approve'].includes(a)?'primary':'default'} danger={['reject','cancel'].includes(a)} onClick={()=>{setError('');setAction(a);}}>{names[a]}</Button>)}</Space>}/>
  <Card className="card doc-top"><DocSteps steps={[{key:'draft',label:'Raised'},{key:'in_review',label:'PM approval'},{key:'approved',label:'Applied'}]} status={d.status}/></Card>
  <Card className="card" title="Structural changes"><Table rowKey={(r:any)=>r.node+r.kind} size="small" pagination={false} dataSource={d.lines} columns={[{title:'Change',dataIndex:'kind',width:140,render:(v:string)=>KINDS.find(k=>k.value===v)?.label},{title:'Before (kept for older reports)',render:(_,r:any)=>fmt(r.before)},{title:'After',render:(_,r:any)=>fmt(r.after)}]}/>{d.appliedAt&&<p className="muted" style={{marginTop:8}}>Applied {when(d.appliedAt)}; a new structure version was frozen.</p>}</Card>
  <Card className="card" title="Approval history"><Timeline items={d.approvals.flatMap((a:any)=>a.tasks.map((t:any)=>({children:`${t.stage}: ${t.status} · ${t.decidedBy||'pending'} · ${t.note||''}`})))}/></Card>
  <Modal title={names[action]} open={!!action} onCancel={()=>setAction('')} footer={null} destroyOnHidden>{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}<Form layout="vertical" onFinish={run}><Form.Item name="note" label="Note" rules={['return','reject'].includes(action)?[{required:true}]:[]}><Input.TextArea rows={3} maxLength={2000}/></Form.Item><Button type="primary" htmlType="submit" loading={busy}>Confirm</Button></Form></Modal>
 </Space>;
}

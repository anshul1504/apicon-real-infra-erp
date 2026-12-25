import {useEffect,useState} from 'react';
import { Alert, App, Button, Card, Checkbox, Descriptions, Empty, Form, Input, InputNumber, Modal, Select, Space, Tag, Timeline } from 'antd';
import { Table } from '../../components/DataTable';
import {CopyOutlined,MinusCircleOutlined,PlusOutlined} from '@ant-design/icons';
import {saveProvenance,useFormMetrics,useProvenance} from '../../lib/autofill';
import {MissingAsk,SourceTag,TemplateMenu,VoiceCapture} from '../../components/Autofill';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {Link,useNavigate,useParams} from 'react-router-dom';
import {api,errorText,newKey} from '../../lib/api';
import {useCtx,useRecordContext} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import DocSteps from '../../components/DocSteps';
import RecordAttachments from '../../components/RecordAttachments';
import RegisterOverview,{RegisterToolbar,searchRows,titleStatus} from '../../components/RegisterOverview';
import { PrintButton } from '../../components/PrintDoc';
import {LoadMore,usePagedList} from '../../lib/paged';

const BASE='/projects/dpr';
const fmt=(v?:string|null)=>v?new Date(v+'T00:00:00').toLocaleDateString('en-IN',{day:'2-digit',month:'short',year:'numeric'}):'—';
const State=({value}:{value:string})=><Tag color={value==='approved'?'green':['rejected','cancelled'].includes(value)?'red':value==='in_review'?'gold':'blue'}>{titleStatus(value)}</Tag>;
const today=()=>new Date(Date.now()+330*60000).toISOString().slice(0,10);

export function DprList(){
 const {project}=useCtx();const [text,setText]=useState(''),[status,setStatus]=useState('all');
 const q=usePagedList(['project-dprs',project?.id,'list',status],`/project-dprs/${project?.id}${status==='all'?'':`?status=${status}`}`,!!project);
 const sum=useQuery({queryKey:['project-dprs',project?.id,'summary'],enabled:!!project,queryFn:()=>api(`/project-dprs/${project!.id}/summary`)});
 if(!project)return <Card className="card"><Empty description="Select a project in the context switcher"/></Card>;
 const rows:any[]=q.items;const visible=searchRows(rows,text);
 return <Space direction="vertical" size="middle" className="receiving-workspace">
  <PageHeader title="Activities & DPR" sub={`${project.code} · Daily progress against the current plan: quantities, manpower, equipment, hindrances and photos; PM review updates actual progress.`} actions={q.first?.permissions?.create&&<Link to={`${BASE}/new`}><Button type="primary" icon={<PlusOutlined/>}>New DPR</Button></Link>}/>
  {q.isError&&<Alert type="error" message={errorText(q.error)}/>}
  <RegisterOverview loading={q.isLoading||sum.isLoading} metrics={[
   {label:'Approved DPRs (30 days)',value:sum.data?.reports??0,hint:'Feeding schedule progress',tone:'green'},
   {label:'Awaiting PM review',value:rows.filter(r=>r.status==='in_review').length,hint:'Submitted reports',tone:'amber'},
   {label:'Man-days (30 days)',value:sum.data?.manDays??0,hint:'Approved manpower counts',tone:'blue'},
   {label:'Hours lost to delays',value:(sum.data?.delayHours??[]).reduce((n:number,d:any)=>n+Number(d.hours),0),hint:(sum.data?.delayHours??[])[0]?`Top: ${titleStatus(sum.data.delayHours[0].category)}`:'No delays recorded',tone:'slate'},
  ]}/>
  <Card className="card register-card"><RegisterToolbar exportRows={visible} title="DPR register" count={q.total} text={text} onSearch={setText} onRefresh={()=>q.refetch()} loading={q.isFetching}><Select aria-label="DPR status" value={status} onChange={setStatus} style={{minWidth:160}} options={[{value:'all',label:'All statuses'},...[...new Set(rows.map(r=>r.status))].map(s=>({value:s,label:titleStatus(s)}))]}/></RegisterToolbar>
   <Table rowKey="id" loading={q.isLoading} dataSource={visible} scroll={{x:900}} pagination={{pageSize:20,hideOnSinglePage:true}} columns={[
    {title:'DPR',render:(_,r:any)=><div className="vd-name"><Link to={`${BASE}/${r.id}`}><b>{r.documentNo}</b></Link><small>{r.createdBy}</small></div>},
    {title:'Date / shift',render:(_,r:any)=>`${fmt(r.reportDate)} · ${titleStatus(r.shift)}`},{title:'Site',dataIndex:'site'},
    {title:'Activities',dataIndex:'activities',align:'right'},{title:'Manpower',dataIndex:'manpower',align:'right'},{title:'Hours lost',dataIndex:'hoursLost',align:'right'},
    {title:'Status',render:(_,r:any)=><State value={r.status}/>}]}/><LoadMore q={q}/></Card>
 </Space>;
}

export function DprForm(){
 const {id}=useParams();const nav=useNavigate();const {project}=useCtx();const [form]=Form.useForm();const [op]=useState(()=>`web:${newKey()}`);const [error,setError]=useState(''),[busy,setBusy]=useState(false);
 const reg=useQuery({queryKey:['project-dprs',project?.id],enabled:!!project&&!id,queryFn:()=>api(`/project-dprs/${project!.id}`)});
 const ex=useQuery({queryKey:['dpr',id],enabled:!!id,queryFn:()=>api(`/dprs/${id}`)});const d=ex.data;useRecordContext(d?.id,d?.projectId,undefined,d?.entityId);
 const [sel,setSel]=useState<{site?:string;date:string;shift:string}>({date:today(),shift:'day'});
 const pre=useQuery({queryKey:['dpr-prefill',project?.id,sel],enabled:!!project&&!id&&!!sel.site,queryFn:()=>api(`/project-dprs/${project!.id}/prefill?site=${sel.site}&date=${sel.date}&shift=${sel.shift}`)});
 useEffect(()=>{if(!id&&reg.data?.sites?.length&&!sel.site)setSel(s=>({...s,site:reg.data.sites[0].id}));},[reg.data,id,sel.site]);
 const prov=useProvenance();const metrics=useFormMetrics('dpr',project?.id);const [missing,setMissing]=useState<any[]>([]);
 const wl=Form.useWatch('lines',form)??[],wr=Form.useWatch('resources',form)??[],weather=Form.useWatch('weather',form);
 useEffect(()=>{if(pre.data&&!id){const resources=pre.data.resources.map((r:any)=>({...r,hours:Number(r.hours)}));form.setFieldsValue({lines:pre.data.activities.map((a:any)=>({activityKey:a.activityKey,qty:undefined,completed:false})),resources,delays:[]});prov.forget('');if(resources.length)prov.mark({resources},'copy_previous',`last approved ${pre.data.resourcesFrom}`);}},[pre.data,form,id]);// eslint-disable-line react-hooks/exhaustive-deps
 const setLines=(src:any[],origin:'copy_previous'|'voice',ref?:string)=>{const cur=form.getFieldValue('lines')??[];const next=cur.map((l:any)=>{const m=src.find((x:any)=>x.activityKey===l.activityKey);return m?{...l,...(m.qty!=null?{qty:Number(m.qty)}:{}),...(m.completed?{completed:true}:{}),...(m.constraintNote?{constraintNote:m.constraintNote}:{})}:l;});form.setFieldsValue({lines:next});next.forEach((l:any,i:number)=>{if(src.some((x:any)=>x.activityKey===l.activityKey&&x.qty!=null))prov.mark({qty:l.qty},origin,ref,`lines[${i}]`);});};
 const copyPrevious=()=>{const p=pre.data?.previous;if(!p)return;setLines(p.lines,'copy_previous',p.documentNo);const resources=p.resources.map((r:any)=>({...r,hours:Number(r.hours),idleHours:Number(r.idleHours)}));const delays=p.delays.map((x:any)=>({...x,hoursLost:Number(x.hoursLost)}));form.setFieldsValue({resources,delays,weather:p.weather});prov.forget('resources');prov.mark({resources,delays,weather:p.weather},'copy_previous',p.documentNo);metrics.touched();};
 const fromVoice=(r:any)=>{const f=r.fields;setLines(f.lines??[],'voice','voice');const v:any={};if(f.resources?.length)v.resources=[...(form.getFieldValue('resources')??[]).filter((x:any)=>!f.resources.some((y:any)=>y.category===x.category)),...f.resources.map((x:any)=>({...x,hours:8}))];if(f.delays?.length)v.delays=f.delays.map((x:any)=>({...x,hoursLost:x.hoursLost!=null?Number(x.hoursLost):undefined}));if(f.weather)v.weather=f.weather;form.setFieldsValue(v);if(v.weather)prov.mark({weather:v.weather},'voice');metrics.touched();setMissing(r.missing??[]);};
 const fromTemplate=(payload:any,name:string)=>{const v:any={};if(payload.resources)v.resources=payload.resources.map((r:any)=>({...r,hours:r.hours!=null?Number(r.hours):undefined}));if(payload.weather)v.weather=payload.weather;if(payload.remarks)v.remarks=payload.remarks;form.setFieldsValue(v);if(v.resources)prov.forget('resources');prov.mark(v,'template',name);metrics.touched();};
 useEffect(()=>{if(d)form.setFieldsValue({weather:d.weather,remarks:d.remarks,lines:d.lines.map((l:any)=>({...l,qty:Number(l.qty)})),resources:d.resources.map((r:any)=>({...r,hours:Number(r.hours),idleHours:Number(r.idleHours)})),delays:d.delays.map((x:any)=>({...x,hoursLost:Number(x.hoursLost)}))});},[d,form]);
 if(!project&&!id)return <Card className="card"><Empty description="Select a project"/></Card>;
 if(ex.isError)return <Alert type="error" message={errorText(ex.error)}/>;if(id&&!d)return <Card loading/>;
 const acts=id?d.lines:(pre.data?.activities??[]);const byKey:Record<string,any>=Object.fromEntries(acts.map((a:any)=>[a.activityKey,a]));
 const num=(v:any)=>v==null||v===''?'0':String(v);
 const save=async(v:any)=>{setBusy(true);setError('');const built=prov.build({weather:v.weather,remarks:v.remarks,lines:v.lines,resources:v.resources});metrics.counts(built,prov.sources());try{
  const lines=(v.lines??[]).filter((l:any)=>Number(l.qty||0)>0||l.completed||l.constraintNote).map((l:any)=>({activityKey:l.activityKey,qty:num(l.qty),completed:!!l.completed,constraintNote:l.constraintNote||'',drawingRef:l.drawingRef||'',...(l.drawingRevisionId?{drawingRevisionId:l.drawingRevisionId}:{})}));
  const resources=(v.resources??[]).map((r:any)=>({kind:r.kind,category:r.category,contractor:r.contractor||'',count:r.count||0,hours:num(r.hours),idleHours:num(r.idleHours),idleReason:r.idleReason||''}));
  const delays=(v.delays??[]).map((x:any)=>({activityKey:x.activityKey||'',category:x.category,hoursLost:num(x.hoursLost),description:x.description}));
  const r=id?await api(`/dprs/${id}`,{method:'PATCH',body:{expectedVersion:d.version,weather:v.weather||'',remarks:v.remarks||'',lines,resources,delays}})
   :await api(`/project-dprs/${project!.id}/reports`,{method:'POST',body:{operationId:op,siteId:sel.site,reportDate:sel.date,shift:sel.shift,weather:v.weather||'',remarks:v.remarks||'',lines,resources,delays}});
  await saveProvenance('dpr',r.id,built.fields);if(!id)metrics.saved(r.id);nav(`${BASE}/${r.id}`);}catch(e){setError(errorText(e));if(!id)metrics.failed(e);}finally{setBusy(false);}};
 const cats=(reg.data?.delayCategories??['weather','drawing','client_decision','material','labour','equipment','utility_shifting','row_land','traffic_block','other']).map((c:string)=>({value:c,label:titleStatus(c)}));
 return <Space direction="vertical" size="middle" className="receiving-workspace"><PageHeader title={id?`Edit ${d.documentNo}`:'New daily progress report'} sub={id?`${d.site} · ${fmt(d.reportDate)} · ${titleStatus(d.shift)}`:`${project!.code} · Planned activities and the last approved manpower are prefilled.`} actions={<Space wrap>{!id&&<Button icon={<CopyOutlined/>} disabled={!pre.data?.previous} onClick={copyPrevious}>{pre.data?.previous?`Copy ${pre.data.previous.documentNo}`:'Copy previous DPR'}</Button>}{!id&&<VoiceCapture kind="dpr" projectId={project?.id} siteId={sel.site} date={sel.date} onResult={fromVoice} hint="e.g. Aaj pile concreting 12 cum hua, 8 mistri aur 20 majdoor, barish se 2 ghante kaam ruka"/>}<TemplateMenu form="dpr" projectId={id?d.projectId:project?.id} onApply={fromTemplate} getPayload={()=>{const v=form.getFieldsValue();return {weather:v.weather,remarks:v.remarks,resources:(v.resources??[]).map((r:any)=>({kind:r.kind,category:r.category,contractor:r.contractor,count:r.count,hours:r.hours!=null?String(r.hours):undefined}))};}}/><Link to={id?`${BASE}/${id}`:BASE}><Button>Back</Button></Link></Space>}/>
  <MissingAsk items={missing} onClose={()=>setMissing([])}/>
  {error&&<Alert type="error" message={error} showIcon/>}
  {!id&&<Card className="card" title="Report"><div className="receiving-fields">
   <div><label className="field-label">Site</label><Select style={{width:'100%'}} value={sel.site} onChange={(v)=>setSel(s=>({...s,site:v}))} options={(reg.data?.sites??[]).map((s:any)=>({value:s.id,label:`${s.code} — ${s.name}`}))}/></div>
   <div><label className="field-label">Date</label><Input type="date" max={today()} value={sel.date} onChange={(e)=>setSel(s=>({...s,date:e.target.value}))}/></div>
   <div><label className="field-label">Shift</label><Select style={{width:'100%'}} value={sel.shift} onChange={(v)=>setSel(s=>({...s,shift:v}))} options={['day','night','general'].map(v=>({value:v,label:titleStatus(v)}))}/></div></div>
   {pre.isError&&<Alert style={{marginTop:12}} type="warning" message={errorText(pre.error)}/>}
   {pre.data?.existing&&<Alert style={{marginTop:12}} type="info" showIcon message={<>A DPR already exists for this site, date and shift: <Link to={`${BASE}/${pre.data.existing.id}`}>{pre.data.existing.documentNo}</Link></>}/>}
   {pre.data&&<p className="muted" style={{marginTop:12,marginBottom:0}}>Plan {pre.data.schedule.documentNo} (rev {pre.data.schedule.revision}) · {pre.data.activities.length} planned activit{pre.data.activities.length===1?'y':'ies'}{pre.data.resourcesFrom?` · resources from ${pre.data.resourcesFrom}`:''}</p>}</Card>}
  <Form form={form} layout="vertical" onFinish={save} onValuesChange={()=>metrics.touched()}>
   <Card className="card" title="Work done today">{acts.length===0?<Empty description={id?'No lines':'No planned activities for this date'}/>:<Form.List name="lines">{(fields)=><Table rowKey="key" size="small" pagination={false} dataSource={fields} scroll={{x:900}} columns={[
    {title:'Activity',render:(_,f:any)=>{const k=form.getFieldValue(['lines',f.name,'activityKey']);const a=byKey[k]??{};return <div className="vd-name"><b>{k} {a.name}</b><small>{a.wbs?`WBS ${a.wbs} · `:''}{a.plannedQty?`planned ${a.plannedQty} ${a.uom} · done ${a.previousQty} ${a.uom}`:'No quantity target · progress by completion'}</small><Form.Item name={[f.name,'activityKey']} hidden><Input/></Form.Item></div>;}},
    {title:'Today qty',width:160,render:(_,f:any)=><><Form.Item name={[f.name,'qty']} style={{margin:0}}><InputNumber min={0} precision={3} style={{width:'100%'}}/></Form.Item><SourceTag p={prov} field={`lines[${f.name}].qty`} value={wl[f.name]?.qty}/></>},
    {title:'Completed',width:100,render:(_,f:any)=><Form.Item name={[f.name,'completed']} valuePropName="checked" style={{margin:0}}><Checkbox/></Form.Item>},
    {title:'Drawing / revision used',width:210,render:(_,f:any)=>{const a=byKey[form.getFieldValue(['lines',f.name,'activityKey'])]??{};return (a.drawings??[]).length?<Form.Item name={[f.name,'drawingRevisionId']} style={{margin:0}}><Select allowClear placeholder="Current issue" options={a.drawings.map((x:any)=>({value:x.id,label:x.label}))}/></Form.Item>:<Form.Item name={[f.name,'drawingRef']} style={{margin:0}}><Input maxLength={120} placeholder="GAD-P1 R2"/></Form.Item>;}},
    {title:'Constraint / hindrance',render:(_,f:any)=><Form.Item name={[f.name,'constraintNote']} style={{margin:0}}><Input maxLength={1000}/></Form.Item>}]}/>}</Form.List>}</Card>
   {!!pre.data?.labourDeployments?.length&&<Card className="card" title="Approved contractor deployment · this date / shift"><p className="muted">Verified daily labour snapshots are shown separately from editable DPR resources. Check the contractor and work area before entering this site's deployment.</p><Table rowKey="id" size="small" pagination={false} scroll={{x:650}} dataSource={pre.data.labourDeployments} columns={[{title:'Daily labour report',render:(_:any,r:any)=><Link to={`/contracts/labour-report/${r.id}`}>{r.documentNo}</Link>},{title:'Contractor',dataIndex:'contractor'},{title:'Work area',dataIndex:'workArea'},{title:'Deployment',render:(_:any,r:any)=>(r.snapshot.lines??[]).map((l:any)=>`${l.trade}: ${l.approvedCount} people / ${l.manHours} man-hours`).join('; ')}]}/></Card>}
   <Card className="card" title="Manpower & equipment"><Form.List name="resources">{(fields,{add,remove})=><>{fields.map(f=><div key={f.key} className="dpr-res-row">
    <Form.Item name={[f.name,'kind']} rules={[{required:true}]}><Select style={{width:130}} options={[{value:'manpower',label:'Manpower'},{value:'equipment',label:'Equipment'}]}/></Form.Item>
    <Form.Item name={[f.name,'category']} rules={[{required:true}]}><Input placeholder="Category (e.g. Skilled — bar bender / Piling rig)" maxLength={100}/></Form.Item>
    <Form.Item name={[f.name,'contractor']}><Input placeholder="Contractor" maxLength={200}/></Form.Item>
    <Form.Item name={[f.name,'count']} extra={<SourceTag p={prov} field={`resources[${f.name}].count`} value={wr[f.name]?.count}/>}><InputNumber min={0} placeholder="Count" style={{width:90}}/></Form.Item>
    <Form.Item name={[f.name,'hours']}><InputNumber min={0} placeholder="Hours" style={{width:90}}/></Form.Item>
    <Form.Item name={[f.name,'idleHours']}><InputNumber min={0} placeholder="Idle h" style={{width:90}}/></Form.Item>
    <MinusCircleOutlined onClick={()=>remove(f.name)} aria-label="Remove resource"/></div>)}
    <Button type="dashed" icon={<PlusOutlined/>} onClick={()=>add({kind:'manpower'})}>Add resource</Button></>}</Form.List></Card>
   <Card className="card" title="Delays & hindrances (recorded; never move the baseline)"><Form.List name="delays">{(fields,{add,remove})=><>{fields.map(f=><div key={f.key} className="dpr-res-row">
    <Form.Item name={[f.name,'category']} rules={[{required:true}]}><Select style={{width:170}} options={cats} placeholder="Category"/></Form.Item>
    <Form.Item name={[f.name,'activityKey']}><Select allowClear style={{width:140}} placeholder="Activity" options={acts.map((a:any)=>({value:a.activityKey,label:a.activityKey}))}/></Form.Item>
    <Form.Item name={[f.name,'hoursLost']}><InputNumber min={0} placeholder="Hours lost" style={{width:110}}/></Form.Item>
    <Form.Item name={[f.name,'description']} rules={[{required:true}]}><Input placeholder="Description" maxLength={1000}/></Form.Item>
    <MinusCircleOutlined onClick={()=>remove(f.name)} aria-label="Remove delay"/></div>)}
    <Button type="dashed" icon={<PlusOutlined/>} onClick={()=>add({})}>Add delay</Button></>}</Form.List></Card>
   <Card className="card"><div className="receiving-fields"><Form.Item name="weather" label={<>Weather<SourceTag p={prov} field="weather" value={weather}/></>}><Input maxLength={60}/></Form.Item></div><Form.Item name="remarks" label="Remarks"><Input.TextArea rows={2} maxLength={5000}/></Form.Item>
    <Button type="primary" htmlType="submit" loading={busy} disabled={!id&&(!pre.data||!!pre.data.existing)}>Save DPR</Button></Card>
  </Form></Space>;
}

export function DprDetail(){
 const {id}=useParams();const nav=useNavigate();const qc=useQueryClient();const {message}=App.useApp();const [action,setAction]=useState(''),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const q=useQuery({queryKey:['dpr',id],queryFn:()=>api(`/dprs/${id}`)});const d=q.data;useRecordContext(d?.id,d?.projectId,undefined,d?.entityId);
 if(q.isError)return <Alert type="error" message={errorText(q.error)}/>;if(!d)return <Card loading/>;
 const run=async(v:any)=>{setBusy(true);setError('');try{const r=await api(`/dprs/${id}/transitions`,{method:'POST',body:{action,expectedVersion:d.version,note:v.note||''}});qc.setQueryData(['dpr',id],r);qc.invalidateQueries();setAction('');message.success('Updated');}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const names:Record<string,string>={submit:'Submit for PM review',approve:'Approve & update progress',return:'Return',reject:'Reject',cancel:'Cancel'};
 return <Space direction="vertical" size="middle" className="receiving-workspace"><PageHeader docTitle={`${d.documentNo} · DPR`} title={<>{d.documentNo} <State value={d.status}/></>} sub={`${d.project} · ${d.site} · ${fmt(d.reportDate)} · ${titleStatus(d.shift)} · plan ${d.schedule}`} actions={<Space wrap><PrintButton to={`/print/dpr/${id}`} label="DPR PDF"/><Link to={BASE}><Button>Register</Button></Link>{d.permissions.edit&&<Button onClick={()=>nav(`${BASE}/${id}/edit`)}>Edit</Button>}{d.permittedTransitions.map((a:string)=><Button key={a} type={['submit','approve'].includes(a)?'primary':'default'} danger={['reject','cancel'].includes(a)} onClick={()=>{setError('');setAction(a);}}>{names[a]}</Button>)}</Space>}/>
  <Card className="card doc-top"><DocSteps steps={[{key:'draft',label:'Site report'},{key:'in_review',label:'PM review'},{key:'approved',label:'Progress updated'}]} status={d.status}/><div className="doc-stats"><div><span>Activities</span><b>{d.lines.length}</b></div><div><span>Manpower</span><b>{d.manpower}</b></div><div><span>Hours lost</span><b>{d.hoursLost}</b></div><div><span>Weather</span><b>{d.weather||'—'}</b></div></div></Card>
  <Card className="card" title="Work done"><Table rowKey="activityKey" size="small" pagination={false} dataSource={d.lines} scroll={{x:900}} columns={[
   {title:'Activity',render:(_,l:any)=><div className="vd-name"><b>{l.activityKey} {l.name}</b><small>{l.wbs?`WBS ${l.wbs}`:''}{l.drawingRef?` · drawing ${l.drawingRef}`:''}{l.drawingStatus==='superseded'?' (since superseded)':''}</small></div>},
   {title:'Previous',align:'right',render:(_,l:any)=>`${l.previousQty} ${l.uom}`},{title:'Today',align:'right',render:(_,l:any)=><b>{l.qty} {l.uom}</b>},{title:'Cumulative',align:'right',render:(_,l:any)=>`${l.cumulative}${l.plannedQty?` / ${l.plannedQty}`:''} ${l.uom}`},
   {title:'%',align:'right',render:(_,l:any)=>`${l.percentAfter}%${l.completed?' ✓':''}`},{title:'Constraint',dataIndex:'constraintNote',render:(v:string)=>v||'—'}]}/></Card>
  <Card className="card" title="Manpower & equipment"><Table rowKey={(r:any)=>r.kind+r.category+r.contractor} size="small" pagination={false} dataSource={d.resources} locale={{emptyText:'None recorded'}} columns={[{title:'Type',dataIndex:'kind',render:(v:string)=>titleStatus(v)},{title:'Category',dataIndex:'category'},{title:'Contractor',dataIndex:'contractor',render:(v:string)=>v||'—'},{title:'Count',dataIndex:'count',align:'right'},{title:'Hours',dataIndex:'hours',align:'right'},{title:'Idle',render:(_,r:any)=>Number(r.idleHours)?`${r.idleHours} h · ${r.idleReason}`:'—'}]}/></Card>
  <Card className="card" title="Delays & hindrances"><Table rowKey={(r:any)=>r.category+r.description} size="small" pagination={false} dataSource={d.delays} locale={{emptyText:'No delays'}} columns={[{title:'Category',dataIndex:'category',render:(v:string)=>titleStatus(v)},{title:'Activity',dataIndex:'activityKey',render:(v:string)=>v||'—'},{title:'Hours lost',dataIndex:'hoursLost',align:'right'},{title:'Description',dataIndex:'description'}]}/>{d.remarks&&<Descriptions style={{marginTop:12}} size="small" items={[{key:'r',label:'Remarks',children:d.remarks}]}/>}</Card>
  <RecordAttachments record={d.id} entity={d.entityId} ownerType="projects.dpr" editable={d.permissions.edit} basePath={`${BASE}/${id}`} backLabel="Back to DPR" title="Site photos & documents"/>
  <Card className="card" title="Review history"><Timeline items={d.approvals.flatMap((a:any)=>a.tasks.map((t:any)=>({children:`${t.stage}: ${t.status} · ${t.decidedBy||'pending'} · ${t.note||''}`})))}/></Card>
  <Modal title={names[action]} open={!!action} onCancel={()=>setAction('')} footer={null} destroyOnHidden>{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}<Form layout="vertical" onFinish={run}><Form.Item name="note" label="Note" rules={['return','reject'].includes(action)?[{required:true}]:[]}><Input.TextArea rows={3} maxLength={2000}/></Form.Item><Button type="primary" htmlType="submit" loading={busy}>Confirm</Button></Form></Modal>
 </Space>;
}

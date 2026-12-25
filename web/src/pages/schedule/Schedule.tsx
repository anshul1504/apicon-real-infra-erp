import {useMemo,useState} from 'react';
import { Alert, App, Button, Card, Checkbox, Descriptions, Empty, Form, Input, InputNumber, Modal, Segmented, Select, Space, Tabs, Tag, Timeline, Tooltip } from 'antd';
import { Table } from '../../components/DataTable';
import {DeleteOutlined,EditOutlined,PlusOutlined,PrinterOutlined} from '@ant-design/icons';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {Link,useNavigate,useParams} from 'react-router-dom';
import {api,errorText,newKey} from '../../lib/api';
import {useCtx,useRecordContext} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import DocSteps from '../../components/DocSteps';
import RegisterOverview,{titleStatus} from '../../components/RegisterOverview';

const BASE='/projects/schedule';
const fmt=(v?:string|null)=>v?new Date(v+'T00:00:00').toLocaleDateString('en-IN',{day:'2-digit',month:'short',year:'numeric'}):'—';
const when=(v:string)=>v?new Date(v).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'}):'—';
const State=({s}:{s:any})=><Space size={4}><Tag color={s.status==='approved'?'green':['rejected','cancelled'].includes(s.status)?'red':s.status==='in_review'?'gold':s.status==='superseded'?'default':'blue'}>{titleStatus(s.status)}</Tag>{s.isBaseline&&<Tag color="purple">Original baseline</Tag>}{s.isCurrent&&<Tag color="green">Current plan</Tag>}</Space>;
const DAY=86400000;const d0=(v:string)=>new Date(v+'T00:00:00').getTime();

export function SchedulePage({mode='plan'}:{mode?:'plan'|'reschedule'}){
 const {project}=useCtx();const nav=useNavigate();const [open,setOpen]=useState(false),[error,setError]=useState(''),[busy,setBusy]=useState(false);const [op,setOp]=useState(newKey);
 const q=useQuery({queryKey:['project-schedules',project?.id],enabled:!!project,queryFn:()=>api(`/project-schedules/${project!.id}`)});const d=q.data;
 if(!project)return <Card className="card"><Empty description="Select a project in the context switcher"/></Card>;
 if(q.isError)return <Alert type="error" message={errorText(q.error)}/>;
 const create=async(v:any)=>{setBusy(true);setError('');try{const r=await api(`/project-schedules/${project.id}/revisions`,{method:'POST',body:{...v,fromWbs:!!v.fromWbs},idempotencyKey:op});setOp(newKey());nav(`${BASE}/${r.id}`);}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const revs:any[]=d?.revisions??[];
 return <Space direction="vertical" size="middle" className="receiving-workspace">
  <PageHeader title={mode==='plan'?'Planning & Scheduling':'Rescheduling'} sub={mode==='plan'?`${project.code} · Activities, dependencies and working-calendar dates; PM approves the baseline.`:`${project.code} · Clone the current plan, preview milestone and crew impact, record the reason and approve. Actuals and the original baseline never change.`}
   actions={<Space wrap><Link to="/projects/gantt"><Button>Gantt chart</Button></Link>{d?.permissions.create&&!d.open&&<Button type="primary" icon={<PlusOutlined/>} onClick={()=>{setError('');setOpen(true);}}>{d.current?'New revision':'Prepare baseline'}</Button>}{d?.open&&<Link to={`${BASE}/${d.open.id}`}><Button type="primary">Continue {d.open.documentNo}</Button></Link>}</Space>}/>
  {d&&d.project.status!=='active'&&<Alert type="info" showIcon message="Schedules are prepared once the project is active (Project Master)."/>}
  <RegisterOverview loading={q.isLoading} metrics={[
   {label:'Original baseline finish',value:d?.baseline?fmt(d.baseline.finishDate):'—',hint:d?.baseline?.documentNo??'Not approved yet',tone:'slate'},
   {label:'Current plan finish',value:d?.current?fmt(d.current.finishDate):'—',hint:d?.current?`Revision ${d.current.revision}`:'No approved plan',tone:'blue'},
   {label:'Contract completion',value:fmt(d?.project.endDate),hint:'Project master',tone:'amber'},
   {label:'Revisions',value:revs.length,hint:d?.open?`${d.open.documentNo} open`:'None open',tone:'green'},
  ]}/>
  <Card className="card register-card" title={mode==='plan'?'Schedule revisions':'Revision history'}>
   <Table rowKey="id" loading={q.isLoading} dataSource={revs} pagination={false} locale={{emptyText:'No schedule yet'}} scroll={{x:900}} columns={[
    {title:'Revision',render:(_,r:any)=><div className="vd-name"><Link to={`${BASE}/${r.id}`}><b>{r.documentNo}</b></Link><small>Rev {r.revision}{r.source?` · from ${r.source}`:''}</small></div>},
    {title:'Reason',dataIndex:'reason',ellipsis:true},{title:'Start',render:(_,r:any)=>fmt(r.startDate)},{title:'Forecast finish',render:(_,r:any)=>fmt(r.finishDate)},
    {title:'Data date',render:(_,r:any)=>fmt(r.dataDate)},{title:'Calendar',render:(_,r:any)=>`v${r.calendarVersion}`},{title:'Status',render:(_,r:any)=><State s={r}/>}]}/></Card>
  <Modal title={d?.current?'New schedule revision':'Prepare baseline schedule'} open={open} onCancel={()=>setOpen(false)} footer={null} destroyOnHidden>{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}
   <p>{d?.current?'The current approved plan is cloned with its activities and links. Actual dates come from recorded progress and cannot be edited.':'Starts an empty programme on the current project calendar; you can seed one activity per WBS leaf.'}</p>
   <Form layout="vertical" onFinish={create} initialValues={{startDate:d?.current?.startDate??d?.project.startDate}}><Form.Item name="reason" label={d?.current?'Reason for rescheduling':'Purpose'} rules={[{required:true}]}><Input.TextArea rows={2} maxLength={2000}/></Form.Item>
    <Form.Item name="startDate" label="Programme start"><Input type="date"/></Form.Item>{!d?.current&&<Form.Item name="fromWbs" valuePropName="checked"><Checkbox>Seed activities from WBS leaves</Checkbox></Form.Item>}<Button type="primary" htmlType="submit" loading={busy}>Create</Button></Form></Modal>
 </Space>;
}

export function Gantt({data,mode='bars'}:{data:any;mode?:'bars'|'list'}){
 const rows:any[]=data?.rows??[];
 const range=useMemo(()=>{const ds=rows.flatMap(r=>[r.start,r.finish,r.baselineStart,r.baselineFinish,r.actualStart,r.actualFinish]).filter(Boolean).map((x:string)=>d0(String(x)));if(!ds.length)return null;const a=Math.min(...ds),b=Math.max(...ds);return {a:a-2*DAY,b:b+3*DAY};},[rows]);
 const preds=(k:string)=>(data?.dependencies??[]).filter((x:any)=>x.to===k).map((x:any)=>`${x.from} ${x.type}${x.lag?` ${x.lag>0?'+':''}${x.lag}d`:''}`);
 if(!rows.length)return <Empty description="No activities"/>;
 if(mode==='list'||!range)return <Table rowKey="id" size="small" pagination={false} dataSource={rows} scroll={{x:1000}} columns={[
  {title:'ID',dataIndex:'key',width:80},{title:'Activity',dataIndex:'name'},{title:'WBS',dataIndex:'wbs',width:80},
  {title:'Baseline',render:(_,r:any)=>r.baselineStart?`${fmt(r.baselineStart)} → ${fmt(r.baselineFinish)}`:'—'},
  {title:'Current plan',render:(_,r:any)=>`${fmt(r.start)} → ${fmt(r.finish)}`},{title:'Actual',render:(_,r:any)=>r.actualStart?`${fmt(r.actualStart)} → ${r.actualFinish?fmt(r.actualFinish):`${r.percent}%`}`:'—'},
  {title:'Predecessors',render:(_,r:any)=>[...preds(r.key),...r.externalLinks.filter((x:any)=>x.direction==='predecessor').map((x:any)=>`${x.key} ${x.type} (outside filter)`)].join(', ')||'—'},
  {title:'Flags',render:(_,r:any)=><Space size={2} wrap>{r.critical&&<Tag color="red">Critical</Tag>}{r.late&&<Tag color="orange">Late vs baseline</Tag>}{r.externalLinks.length>0&&<Tag>{r.externalLinks.length} external link(s)</Tag>}</Space>}]}/>;
 const total=range.b-range.a;const pct=(v:string)=>((d0(String(v))-range.a)/total)*100;const wid=(s:string,f:string)=>Math.max(((d0(String(f))-d0(String(s))+DAY)/total)*100,0.6);
 const months:{label:string;left:number}[]=[];{const x=new Date(range.a);x.setDate(1);while(x.getTime()<range.b){const l=((x.getTime()-range.a)/total)*100;if(l>=0)months.push({label:x.toLocaleDateString('en-IN',{month:'short',year:'2-digit'}),left:l});x.setMonth(x.getMonth()+1);}}
 const today=pct(new Date().toISOString().slice(0,10));
 return <div className="gantt" role="table" aria-label="Gantt chart">
  <div className="gantt-row gantt-head" role="row"><div className="gantt-label" role="columnheader">Activity</div><div className="gantt-track" role="columnheader">{months.map(m=><span key={m.label} className="gantt-month" style={{left:`${m.left}%`}}>{m.label}</span>)}</div></div>
  {rows.map(r=><div className="gantt-row" role="row" key={r.id}>
   <div className="gantt-label" role="cell"><b>{r.key}</b> {r.name}<small>{fmt(r.start)} → {fmt(r.finish)}{preds(r.key).length?` · after ${preds(r.key).join(', ')}`:''}{r.externalLinks.length?` · ${r.externalLinks.length} link(s) outside filter`:''}</small></div>
   <div className="gantt-track" role="cell">{today>0&&today<100&&<span className="gantt-today" style={{left:`${today}%`}}/>}
    {r.baselineStart&&<Tooltip title={`Baseline ${fmt(r.baselineStart)} → ${fmt(r.baselineFinish)}`}><span className="gantt-bar baseline" style={{left:`${pct(r.baselineStart)}%`,width:`${wid(r.baselineStart,r.baselineFinish)}%`}}/></Tooltip>}
    {r.milestone?<Tooltip title={`Milestone ${fmt(r.finish)}`}><span className={`gantt-diamond${r.late?' late':''}`} style={{left:`${pct(r.finish)}%`}}/></Tooltip>
     :<Tooltip title={`Plan ${fmt(r.start)} → ${fmt(r.finish)} · float ${r.float??'—'}d`}><span className={`gantt-bar plan${r.critical?' critical':''}${r.late?' late':''}`} style={{left:`${pct(r.start)}%`,width:`${wid(r.start,r.finish)}%`}}/></Tooltip>}
    {r.actualStart&&<Tooltip title={`Actual ${fmt(r.actualStart)} → ${r.actualFinish?fmt(r.actualFinish):`in progress ${r.percent}%`}`}><span className="gantt-bar actual" style={{left:`${pct(r.actualStart)}%`,width:`${wid(r.actualStart,r.actualFinish||new Date().toISOString().slice(0,10))}%`}}/></Tooltip>}
   </div></div>)}
  <div className="gantt-legend"><span><i className="plan"/>Current plan</span><span><i className="plan critical"/>Critical</span><span><i className="baseline"/>Original baseline</span><span><i className="actual"/>Actual</span><span><i className="diamond"/>Milestone</span></div>
 </div>;
}

export function ScheduleDetail(){
 const {id}=useParams();const qc=useQueryClient();const {message,modal}=App.useApp();
 const q=useQuery({queryKey:['schedule',id],queryFn:()=>api(`/schedules/${id}`)});const d=q.data;useRecordContext(d?.id,d?.projectId,undefined,d?.entityId);
 const [tab,setTab]=useState('activities'),[edit,setEdit]=useState<any>(null),[link,setLink]=useState(false),[action,setAction]=useState(''),[progress,setProgress]=useState<any>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const [form]=Form.useForm();
 const gantt=useQuery({queryKey:['schedule',id,'gantt',d?.version],enabled:!!d&&tab==='gantt',queryFn:()=>api(`/schedules/${id}/gantt`)});
 const impact=useQuery({queryKey:['schedule',id,'impact',d?.version],enabled:!!d&&tab==='impact',queryFn:()=>api(`/schedules/${id}/impact`)});
 if(q.isError)return <Alert type="error" message={errorText(q.error)}/>;if(!d)return <Card loading/>;
 const set=(r:any)=>{qc.setQueryData(['schedule',id],r);qc.invalidateQueries({queryKey:['project-schedules']});};
 const call=async(fn:()=>Promise<any>,done?:()=>void)=>{setBusy(true);setError('');try{const r=await fn();if(r?.id===id)set(r);else q.refetch();done?.();}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const saveAct=(v:any)=>call(()=>api(edit.id?`/schedules/${id}/activities/${edit.id}`:`/schedules/${id}/activities`,{method:edit.id?'PATCH':'POST',body:{...v,constraintStart:v.constraintStart||null,wbsId:v.wbsId||null}}),()=>setEdit(null));
 const delAct=(r:any)=>modal.confirm({title:`Remove ${r.key}?`,okButtonProps:{danger:true},onOk:async()=>{try{set(await api(`/schedules/${id}/activities/${r.id}`,{method:'DELETE'}));}catch(e){message.error(errorText(e));}}});
 const delLink=async(l:any)=>{try{set(await api(`/schedules/${id}/links/${l.id}`,{method:'DELETE'}));}catch(e){message.error(errorText(e));}};
 const names:Record<string,string>={submit:'Submit for PM approval',approve:'Approve plan',return:'Return',reject:'Reject',cancel:'Cancel revision'};
 const ed=d.permissions.edit;const opts=d.activities.map((a:any)=>({value:a.id,label:`${a.key} — ${a.name}`}));
 return <Space direction="vertical" size="middle" className="receiving-workspace">
  <PageHeader docTitle={`${d.documentNo} · Schedule`} title={<>{d.documentNo} <State s={d}/></>} sub={`${d.project} · Revision ${d.revision} · ${d.reason}`} actions={<Space wrap><Link to={BASE}><Button>Revisions</Button></Link>{d.permissions.progress&&<Button onClick={()=>{setError('');setProgress({});}}>Record progress</Button>}{d.permittedTransitions.map((a:string)=><Button key={a} type={['submit','approve'].includes(a)?'primary':'default'} danger={['reject','cancel'].includes(a)} onClick={()=>{setError('');setAction(a);}}>{names[a]}</Button>)}</Space>}/>
  <Card className="card doc-top"><DocSteps steps={[{key:'draft',label:'Planning'},{key:'in_review',label:'PM approval'},{key:'approved',label:d.isBaseline||d.revision===0?'Baseline':'Current plan'}]} status={d.status==='superseded'?'approved':d.status}/><div className="doc-stats"><div><span>Programme start</span><b>{fmt(d.startDate)}</b></div><div><span>Forecast finish</span><b>{fmt(d.finishDate)}</b></div><div><span>Data date</span><b>{fmt(d.dataDate)}</b></div><div><span>Calendar</span><b>v{d.calendarVersion}</b></div></div></Card>
  {d.issues.length>0&&<Alert type="warning" showIcon message={`${d.issues.length} planning check(s)`} description={d.issues.slice(0,6).map((i:any)=>`${i.key}: ${i.text}`).join(' · ')}/>}
  <Tabs activeKey={tab} onChange={setTab} items={[
   {key:'activities',label:`Activities (${d.activities.length})`,children:<Card className="card register-card" title="Activities" extra={ed&&<Button icon={<PlusOutlined/>} onClick={()=>{form.resetFields();form.setFieldsValue({duration:5,crewSize:0});setError('');setEdit({});}}>Add activity</Button>}>
    <Table rowKey="id" size="small" dataSource={d.activities} pagination={false} scroll={{x:1100}} columns={[
     {title:'ID',dataIndex:'key',width:80},{title:'Activity',render:(_,r:any)=><div className="vd-name"><b>{r.name}</b><small>{r.wbs?`WBS ${r.wbs}`:'No WBS'}{r.crew?` · ${r.crew} × ${r.crewSize}`:''}</small></div>},
     {title:'Dur.',width:70,align:'right',render:(_,r:any)=>r.isMilestone?<Tag>Milestone</Tag>:`${r.duration}d`},
     {title:'Start',width:120,render:(_,r:any)=>fmt(r.start)},{title:'Finish',width:120,render:(_,r:any)=>fmt(r.finish)},
     {title:'Float',width:70,align:'right',render:(_,r:any)=>r.totalFloat==null?'—':`${r.totalFloat}d`},
     {title:'Actual',width:170,render:(_,r:any)=>r.actualStart?`${fmt(r.actualStart)}${r.actualFinish?` → ${fmt(r.actualFinish)}`:` · ${r.percent}%`}`:'—'},
     {title:'Driver / adjustments',render:(_,r:any)=><small>{r.adjustments.join(' · ')}</small>},
     {title:'',width:80,render:(_,r:any)=><Space size={2}>{r.critical&&<Tag color="red">CP</Tag>}{ed&&<><Button size="small" type="text" icon={<EditOutlined/>} onClick={()=>{form.setFieldsValue({...r});setError('');setEdit(r);}}/><Button size="small" type="text" danger icon={<DeleteOutlined/>} onClick={()=>delAct(r)}/></>}</Space>}]}/></Card>},
   {key:'links',label:`Dependencies (${d.links.length})`,children:<Card className="card register-card" title="Dependencies" extra={ed&&d.activities.length>1&&<Button icon={<PlusOutlined/>} onClick={()=>{setError('');setLink(true);}}>Add dependency</Button>}>
    <Table rowKey="id" size="small" dataSource={d.links} pagination={false} locale={{emptyText:'No dependencies'}} columns={[{title:'Predecessor',dataIndex:'predecessor'},{title:'Type',dataIndex:'type',width:90},{title:'Lag (working days)',dataIndex:'lag',width:160},{title:'Successor',dataIndex:'successor'},{title:'',width:60,render:(_,l:any)=>ed&&<Button size="small" type="text" danger icon={<DeleteOutlined/>} onClick={()=>delLink(l)}/>}]}/>
    {d.criticalPath.length>0&&<p style={{marginTop:12}}><b>Critical path:</b> {d.criticalPath.join(' → ')}</p>}</Card>},
   {key:'gantt',label:'Gantt',children:<Card className="card" loading={gantt.isLoading}>{gantt.data&&<Gantt data={gantt.data}/>}</Card>},
   ...(d.revision>0?[{key:'impact',label:'Impact vs current plan',children:<Card className="card" loading={impact.isLoading}>{impact.data&&<Space direction="vertical" style={{width:'100%'}}>
    <Descriptions size="small" column={{xs:1,sm:3}} items={[{key:'b',label:'Original baseline finish',children:fmt(impact.data.finish.baseline)},{key:'c',label:'Current plan finish',children:fmt(impact.data.finish.current)},{key:'r',label:'This revision finish',children:fmt(impact.data.finish.revised)}]}/>
    <h4>Milestones</h4><Table rowKey="key" size="small" pagination={false} dataSource={impact.data.milestones} locale={{emptyText:'No milestones'}} columns={[{title:'Milestone',render:(_,r:any)=>`${r.key} ${r.name}`},{title:'Original baseline',render:(_,r:any)=>fmt(r.baselineFinish)},{title:'Current plan',render:(_,r:any)=>fmt(r.currentFinish)},{title:'Revised',render:(_,r:any)=>fmt(r.revisedFinish)},{title:'Shift',render:(_,r:any)=>r.shiftVsCurrent==null?'New':`${r.shiftVsCurrent>0?'+':''}${r.shiftVsCurrent}d`},{title:'',render:(_,r:any)=>r.late&&<Tag color="orange">Late vs baseline</Tag>}]}/>
    <h4>Activities moved</h4><Table rowKey="key" size="small" pagination={{pageSize:10,hideOnSinglePage:true}} dataSource={impact.data.activities.filter((r:any)=>r.shiftVsCurrent||r.new)} locale={{emptyText:'No date changes'}} columns={[{title:'Activity',render:(_,r:any)=>`${r.key} ${r.name}`},{title:'Current finish',render:(_,r:any)=>fmt(r.currentFinish)},{title:'Revised finish',render:(_,r:any)=>fmt(r.revisedFinish)},{title:'Shift',render:(_,r:any)=>r.new?<Tag>New</Tag>:`${r.shiftVsCurrent>0?'+':''}${r.shiftVsCurrent}d`},{title:'Actual',render:(_,r:any)=>r.actualStart?`${fmt(r.actualStart)} (kept)`:'—'}]}/>
    {impact.data.removed.length>0&&<Alert type="warning" message={`Removed: ${impact.data.removed.map((x:any)=>x.key).join(', ')}`}/>}
    <h4>Crew loading (peak per week)</h4><Table rowKey="crew" size="small" pagination={false} dataSource={Object.entries(impact.data.crews).map(([crew,v]:any)=>({crew,...v}))} locale={{emptyText:'No crew changes'}} columns={[{title:'Crew',dataIndex:'crew'},{title:'Peak before',dataIndex:'peakBefore'},{title:'Peak after',dataIndex:'peakAfter'},{title:'Weeks changed',render:(_,r:any)=>r.changedWeeks.map((w:any)=>`${w.week}: ${w.before}→${w.after}`).join(', ')||'—'}]}/>
   </Space>}</Card>}]:[]),
   {key:'history',label:'Approval history',children:<Card className="card"><Timeline items={d.approvals.flatMap((a:any)=>a.tasks.map((t:any)=>({children:`${t.stage}: ${t.status} · ${t.decidedBy||'pending'} · ${t.note||''}`})))}/><p className="muted">Created by {d.createdBy} · {when(d.createdAt)}{d.source?` · cloned from ${d.source}`:''}</p></Card>},
  ]}/>
  <Modal title={edit?.id?`Edit ${edit.key}`:'Add activity'} open={!!edit} onCancel={()=>setEdit(null)} footer={null} width={680} destroyOnHidden>{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}<Form form={form} layout="vertical" onFinish={saveAct}>
   <div className="receiving-fields"><Form.Item name="key" label="Activity ID" rules={[{required:true}]}><Input maxLength={30}/></Form.Item><Form.Item name="name" label="Name" rules={[{required:true}]}><Input maxLength={200}/></Form.Item>
   <Form.Item name="wbsId" label="WBS"><Select allowClear showSearch optionFilterProp="label" options={d.wbs.map((w:any)=>({value:w.id,label:`${w.code} ${w.name}`}))}/></Form.Item><Form.Item name="duration" label="Duration (working days)"><InputNumber min={0} max={3650} style={{width:'100%'}}/></Form.Item>
   <Form.Item name="constraintStart" label="Start no earlier than"><Input type="date"/></Form.Item><Form.Item name="crew" label="Crew / resource"><Input maxLength={100}/></Form.Item><Form.Item name="crewSize" label="Crew size"><InputNumber min={0} style={{width:'100%'}}/></Form.Item><Form.Item name="sortOrder" label="Sort order"><InputNumber min={0} style={{width:'100%'}}/></Form.Item></div>
   <Form.Item name="isMilestone" valuePropName="checked"><Checkbox>Milestone (zero duration)</Checkbox></Form.Item><Button type="primary" htmlType="submit" loading={busy}>Save</Button></Form></Modal>
  <Modal title="Add dependency" open={link} onCancel={()=>setLink(false)} footer={null} destroyOnHidden>{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}<Form layout="vertical" initialValues={{type:'FS',lag:0}} onFinish={(v)=>call(()=>api(`/schedules/${id}/links`,{method:'POST',body:v}),()=>setLink(false))}>
   <Form.Item name="predecessorId" label="Predecessor" rules={[{required:true}]}><Select showSearch optionFilterProp="label" options={opts}/></Form.Item><Form.Item name="successorId" label="Successor" rules={[{required:true}]}><Select showSearch optionFilterProp="label" options={opts}/></Form.Item>
   <div className="receiving-fields"><Form.Item name="type" label="Type"><Select options={[{value:'FS',label:'Finish → Start'},{value:'SS',label:'Start → Start'},{value:'FF',label:'Finish → Finish'},{value:'SF',label:'Start → Finish'}]}/></Form.Item><Form.Item name="lag" label="Lag (working days)"><InputNumber min={-3650} max={3650} style={{width:'100%'}}/></Form.Item></div>
   <Button type="primary" htmlType="submit" loading={busy}>Add</Button></Form></Modal>
  <Modal title="Record actual progress" open={!!progress} onCancel={()=>setProgress(null)} footer={null} destroyOnHidden>{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}<p className="muted">Actuals are append-only and are never changed by a revision. Site DPRs record progress automatically.</p><Form layout="vertical" onFinish={(v)=>call(()=>api(`/project-schedules/${d.projectId}/progress`,{method:'POST',body:{...v,percent:String(v.percent),actualStart:v.actualStart||null,actualFinish:v.actualFinish||null}}),()=>{setProgress(null);message.success('Progress recorded');})}>
   <Form.Item name="activityKey" label="Activity" rules={[{required:true}]}><Select showSearch optionFilterProp="label" options={d.activities.map((a:any)=>({value:a.key,label:`${a.key} — ${a.name}`}))}/></Form.Item>
   <div className="receiving-fields"><Form.Item name="actualStart" label="Actual start"><Input type="date"/></Form.Item><Form.Item name="actualFinish" label="Actual finish"><Input type="date"/></Form.Item><Form.Item name="percent" label="% complete" rules={[{required:true}]}><InputNumber min={0} max={100} style={{width:'100%'}}/></Form.Item></div>
   <Form.Item name="note" label="Note"><Input maxLength={1000}/></Form.Item><Button type="primary" htmlType="submit" loading={busy}>Record</Button></Form></Modal>
  <Modal title={names[action]} open={!!action} onCancel={()=>setAction('')} footer={null} destroyOnHidden>{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}{action==='approve'&&<p>{d.revision===0?'This becomes the original baseline and is kept unchanged for every later comparison.':'This becomes the current plan; the previous plan is superseded, the original baseline and actual dates stay unchanged.'}</p>}<Form layout="vertical" onFinish={(v)=>call(()=>api(`/schedules/${id}/transitions`,{method:'POST',body:{action,expectedVersion:d.version,note:v.note||''}}),()=>setAction(''))}><Form.Item name="note" label="Note" rules={['return','reject'].includes(action)?[{required:true}]:[]}><Input.TextArea rows={3} maxLength={2000}/></Form.Item><Button type="primary" htmlType="submit" loading={busy}>Confirm</Button></Form></Modal>
 </Space>;
}

export function GanttPage(){
 const {project}=useCtx();const [wbs,setWbs]=useState<string|undefined>(),[view,setView]=useState<'bars'|'list'>('bars'),[which,setWhich]=useState<string>();
 const s=useQuery({queryKey:['project-schedules',project?.id],enabled:!!project,queryFn:()=>api(`/project-schedules/${project!.id}`)});
 const sid=which??s.data?.current?.id??s.data?.revisions?.[0]?.id;
 const tree=useQuery({queryKey:['project-wbs',project?.id],enabled:!!project,queryFn:()=>api(`/project-wbs/${project!.id}`)});
 const g=useQuery({queryKey:['schedule',sid,'gantt',wbs],enabled:!!sid,queryFn:()=>api(`/schedules/${sid}/gantt${wbs?`?wbs=${wbs}`:''}`)});
 if(!project)return <Card className="card"><Empty description="Select a project in the context switcher"/></Card>;
 return <Space direction="vertical" size="middle" className="receiving-workspace">
  <PageHeader title="Gantt chart" sub={`${project.code} · Original baseline, current plan and actual progress with dependencies; list view and print.`} actions={<Space wrap className="gantt-no-print"><Button icon={<PrinterOutlined/>} onClick={()=>window.print()}>Print</Button><Link to={BASE}><Button>Schedule</Button></Link></Space>}/>
  {s.isError&&<Alert type="error" message={errorText(s.error)}/>}
  {s.data&&!sid&&<Card className="card"><Empty description="No schedule yet — prepare the baseline in Planning & Scheduling."/></Card>}
  {sid&&<Card className="card">
   <Space wrap className="gantt-no-print" style={{marginBottom:16}}>
    <Select aria-label="Schedule revision" style={{minWidth:260}} value={sid} onChange={setWhich} options={(s.data?.revisions??[]).map((r:any)=>({value:r.id,label:`${r.documentNo} · Rev ${r.revision}${r.isCurrent?' (current)':r.isBaseline?' (baseline)':''}`}))}/>
    <Select aria-label="WBS filter" allowClear placeholder="All WBS" style={{minWidth:260}} value={wbs} onChange={setWbs} showSearch optionFilterProp="label" options={(tree.data?.items??[]).map((n:any)=>({value:n.id,label:`${n.code} ${n.name}`}))}/>
    <Segmented value={view} onChange={(v)=>setView(v as any)} options={[{label:'Bars',value:'bars'},{label:'List',value:'list'}]}/>
   </Space>
   {g.data&&<p className="muted" style={{marginTop:0}}>{g.data.schedule.documentNo} · calendar v{g.data.schedule.calendarVersion} · {fmt(g.data.schedule.start)} → {fmt(g.data.schedule.finish)}{g.data.schedule.dataDate?` · data date ${fmt(g.data.schedule.dataDate)}`:''}{!g.data.hasBaseline?' · no approved baseline yet':''}</p>}
   {g.isError?<Alert type="error" message={errorText(g.error)}/>:g.isLoading?<Card loading variant="borderless"/>:<Gantt data={g.data} mode={view}/>}
  </Card>}
 </Space>;
}

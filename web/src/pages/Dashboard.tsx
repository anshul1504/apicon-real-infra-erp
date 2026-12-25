import { Alert, Button, Card, Empty, Segmented, Select, Skeleton, Space, Tag } from 'antd';
import { Table } from '../components/DataTable';
import {ArrowRightOutlined,CheckCircleOutlined,ClockCircleOutlined,InboxOutlined,ReloadOutlined,RiseOutlined,WarningOutlined,FundOutlined} from '@ant-design/icons';
import {useQuery} from '@tanstack/react-query';
import {useState} from 'react';
import {Link,useNavigate} from 'react-router-dom';
import {api,errorText} from '../lib/api';
import {useCtx} from '../lib/context';
import PageHeader from '../components/PageHeader';
import RegisterOverview from '../components/RegisterOverview';
import {BarList,ChartSpec,money,num} from '../components/Charts';
import {useWorkspace} from '../lib/workspace';
import {State} from './purchaseReturns/shared';

const TONE:Record<string,'blue'|'green'|'amber'|'slate'>={red:'amber',amber:'amber',green:'green'};
const ICON:Record<string,any>={red:<WarningOutlined/>,amber:<ClockCircleOutlined/>};
const kpiValue=(k:any)=>k.money?money(Number(k.value)):typeof k.value==='number'?num(k.value):k.value;

/** Role dashboard: approvals + one section per module the user's roles can open, focus modules first (GET /dashboard/role). */
export default function Dashboard(){
 const ctx=useCtx(),nav=useNavigate(),ws=useWorkspace(),w=ws.data;
 const params=new URLSearchParams({...ctx.entity?{entity:ctx.entity.id}:{},...ctx.project?{project:ctx.project.id}:{}});
 const q=useQuery({queryKey:['role-dashboard',ctx.entity?.id,ctx.project?.id],enabled:!!ctx.entity,queryFn:()=>api(`/dashboard/role?${params}`),refetchInterval:120000}),d=q.data;
 const inbox=useQuery({queryKey:['inbox'],queryFn:()=>api('/me/approvals')});
 const tasks=(inbox.data?.items??[]).filter((t:any)=>!ctx.project||!t.projectId||(t.projectIds??[t.projectId]).includes(ctx.project.id));
 const sections:any[]=d?.sections??[];
 const [view,setView]=useState<string>('focus');
 const shown=view==='all'?sections:view==='focus'?sections.filter(s=>s.focus).concat(sections.some(s=>s.focus)?[]:sections):sections.filter(s=>s.module===view);
 const hour=Number(new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',hour:'numeric',hour12:false}).format(new Date()));
 const date=new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',weekday:'long',day:'numeric',month:'long',year:'numeric'}).format(new Date());
 const roleNames=(ctx.me?.roles??[]).map(r=>String(r).toLowerCase().replace(/_/g,' ').replace(/\b\w/g,c=>c.toUpperCase()));
 const refresh=()=>{q.refetch();ws.refetch();inbox.refetch();};
 return <Space direction="vertical" size="middle" className="workspace-page role-dashboard">
  <PageHeader title={`${hour<12?'Good morning':hour<17?'Good afternoon':'Good evening'}, ${ctx.me?.name.split(' ')[0]??''}`} sub={`${date} · ${ctx.project?.code??'All projects'} · ${ctx.entity?.name??'Your workspace'}${roleNames.length?` · ${roleNames.slice(0,2).join(', ')}`:''}`}
   crumbs={[{label:'Workspace'},{label:'Dashboard'}]} docTitle="Dashboard"
   actions={<Space wrap><Button icon={<ReloadOutlined spin={q.isFetching}/>} onClick={refresh}>Refresh</Button><Link to="/reports/center"><Button icon={<FundOutlined/>}>Reports</Button></Link><Link to="/inbox"><Button type="primary" icon={<InboxOutlined/>}>My approvals{d?.approvals.total?` (${d.approvals.total})`:''}</Button></Link></Space>}/>
  {q.isError&&<Alert type="error" showIcon message="Dashboard could not be loaded" description={errorText(q.error)} action={<Button onClick={refresh}>Retry</Button>}/>}

  <RegisterOverview loading={q.isLoading} metrics={[
   {label:'Pending my approval',value:d?.approvals.total??'—',hint:'Pending decisions',tone:'blue',icon:<InboxOutlined/>,onClick:()=>nav('/inbox')},
   {label:'Overdue approvals',value:d?.approvals.overdue??'—',hint:'Past deadline',tone:'amber',icon:<ClockCircleOutlined/>,onClick:()=>nav('/inbox')},
   ...(d?.headline??[]).slice(0,2).map((k:any)=>({label:k.label,value:kpiValue(k),hint:k.hint??'',tone:TONE[k.tone]??'green',icon:ICON[k.tone]??<RiseOutlined/>,onClick:k.link?()=>nav(k.link):undefined}))]}/>

  {(d?.headline??[]).length>2&&<div className="dash-kpis">{d.headline.slice(2).map((k:any)=><Link key={k.label} to={k.link??'#'} className={`dash-kpi ${k.tone??''}`}><span>{k.label}</span><b>{kpiValue(k)}</b></Link>)}</div>}

  <div className="workspace-dashboard-grid">
   <Card className="card" title="Approvals waiting on you" extra={<Link to="/inbox">Open inbox <ArrowRightOutlined/></Link>}>
    {q.isLoading?<Skeleton active/>:d?.approvals.total>0&&<div className="dash-two"><div><h4 className="dash-sub">By due date</h4><BarList data={d?.approvals.ageing??[]}/></div><div><h4 className="dash-sub">By register</h4><BarList data={d?.approvals.byRegister??[]}/></div></div>}
    <div className="workspace-task-list">{tasks.slice(0,4).map((t:any)=><Link key={t.taskId} to={t.link}><div><b>{t.documentNo}</b><span>{t.stage} · {t.submittedBy}</span></div><Tag color={new Date(t.dueAt)<new Date()?'orange':'blue'}>{new Date(t.dueAt).toLocaleDateString('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short'})}</Tag></Link>)}
     {!inbox.isLoading&&!tasks.length&&<div className="workspace-caught-up"><CheckCircleOutlined/> No pending approvals</div>}</div>
   </Card>
   <Card className="card" title="Your next actions">
    <div className="workspace-action-links">{(w?.quickActions??[]).map((a:any)=><Link key={a.link} to={a.link}><span>{a.label}</span><ArrowRightOutlined/></Link>)}
     {sections.filter(s=>s.focus).flatMap(s=>s.kpis.filter((k:any)=>k.tone&&Number(k.value)>0)).slice(0,4).map((k:any)=><Link key={'k'+k.label} to={k.link}><span>{k.label}: <b>{kpiValue(k)}</b></span><ArrowRightOutlined/></Link>)}</div>
    {!ws.isLoading&&!w?.quickActions?.length&&!sections.some(s=>s.focus&&s.kpis.some((k:any)=>k.tone&&Number(k.value)>0))&&<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No actions pending"/>}
   </Card>
  </div>

  {sections.length>0&&<div className="dash-tabs"><Segmented value={view==='all'?'all':'focus'} onChange={v=>setView(String(v))} options={[{label:'My focus',value:'focus'},{label:'All modules',value:'all'}]}/>
   <Select value={view==='focus'||view==='all'?undefined:view} placeholder="Jump to module" allowClear onChange={v=>setView(v??'focus')} style={{width:220}} options={sections.map(s=>({label:s.title,value:s.module}))}/></div>}
  {q.isLoading&&<Card className="card"><Skeleton active paragraph={{rows:6}}/></Card>}
  {shown.map(s=><Card key={s.module} className="card dash-section" title={<span>{s.title}{s.focus&&<Tag color="blue" style={{marginLeft:8}}>Your role</Tag>}</span>}>
   {s.kpis.length>0&&<div className="dash-kpis compact">{s.kpis.map((k:any)=><Link key={k.label} to={k.link??'#'} className={`dash-kpi ${k.tone??''}`}><span>{k.label}</span><b>{kpiValue(k)}</b></Link>)}</div>}
   {s.charts.length>0&&<div className="dash-charts">{s.charts.map((c:any)=><div key={c.title} className="dash-chart"><div className="dash-chart-head"><h4>{c.title}</h4>{c.link&&<Link to={c.link}>Open <ArrowRightOutlined/></Link>}</div><ChartSpec spec={c}/></div>)}</div>}
  </Card>)}
  {!q.isLoading&&d&&!sections.length&&<Card className="card"><Empty description="No dashboard sections for your role"/></Card>}

  <Card className="card workspace-recent" title="Recently updated documents" ><Table rowKey={(r:any)=>r.resource+r.id} loading={ws.isLoading} size="small" dataSource={(w?.recent??[]).slice(0,6)} pagination={false} scroll={{x:650}} locale={{emptyText:'No recent documents in your registers'}} columns={[{title:'Document',render:(_,r:any)=><Link to={r.link}><b>{r.documentNo}</b></Link>},{title:'Register',dataIndex:'label'},{title:'Status',render:(_,r:any)=><State value={r.status}/>},{title:'Updated (IST)',render:(_,r:any)=>new Date(r.updatedAt).toLocaleString('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short',hour:'numeric',minute:'2-digit'})}]}/></Card>
  <p className="workspace-muted workspace-updated">{d?`Updated ${new Date(d.generatedAt).toLocaleTimeString('en-IN',{timeZone:'Asia/Kolkata',hour:'2-digit',minute:'2-digit'})} IST`:'Loading…'}</p>
 </Space>;
}

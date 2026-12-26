import {useState} from 'react';
import { Alert, Button, Card, Collapse, Descriptions, Input, Space, Switch, Tag, Tooltip } from 'antd';
import { Table } from '../../components/DataTable';
import {DownloadOutlined,WarningOutlined} from '@ant-design/icons';
import {useQuery} from '@tanstack/react-query';
import {useNavigate} from 'react-router-dom';
import {api,errorText} from '../../lib/api';
import {useCtx} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import RegisterOverview,{RegisterToolbar,searchRows,titleStatus} from '../../components/RegisterOverview';

const money=(v:any)=>v==null||v===''?'—':Number(v).toLocaleString('en-IN',{style:'currency',currency:'INR',maximumFractionDigits:0});
const fmt=(v?:string|null)=>v?new Date(v+'T00:00:00').toLocaleDateString('en-IN',{day:'2-digit',month:'short',year:'2-digit'}):'—';

export default function ProjectsMis(){
 const {entity,entities,select}=useCtx() as any;const nav=useNavigate();const [closed,setClosed]=useState(false),[asOf,setAsOf]=useState(''),[text,setText]=useState('');
 const qs=new URLSearchParams({...entity?{entity:entity.id}:{},...closed?{includeClosed:'1'}:{},...asOf?{asOf}:{}}).toString();
 const q=useQuery({queryKey:['projects-mis',qs],queryFn:()=>api(`/projects-mis?${qs}`)});const d=q.data;const rows=searchRows(d?.rows??[],text);
 const go=(r:any,path:string)=>{const e=entities?.find((x:any)=>x.projects?.some((p:any)=>p.id===r.id));if(select&&e)select(e.id,r.id);nav(path);};
 const exportCsv=async()=>{const blob=await api<Blob>(`/projects-mis/export?${qs}`,{responseType:'blob'});const u=URL.createObjectURL(blob);const a=document.createElement('a');a.href=u;a.download=`projects-mis-${d?.asOf??''}.csv`;a.click();setTimeout(()=>URL.revokeObjectURL(u),1000);};
 return <Space direction="vertical" size="middle" className="receiving-workspace">
  <PageHeader title="Projects MIS" sub="Portfolio roll-up of schedule slip, progress, budget exposure, approvals and risk — only projects your role assignment covers." actions={<Button icon={<DownloadOutlined/>} onClick={exportCsv}>Export CSV</Button>}/>
  {q.isError&&<Alert type="error" message={errorText(q.error)}/>}
  <RegisterOverview loading={q.isLoading} metrics={[
   {label:'Projects in portfolio',value:d?.totals.projects??0,hint:closed?`${d?.totals.closedListed??0} closed listed, not totalled`:'Draft + active',tone:'blue'},
   ...(d?.commercialHidden?[]:[{label:'Contract value',value:money(d?.totals.contractValue),hint:'Open projects · INR',tone:'slate' as const}]),
   {label:'Budget exposure',value:money(d?.totals.exposure),hint:`EAC ${money(d?.totals.eac)} vs budget ${money(d?.totals.budget)}`,tone:Number(d?.totals.exposure??0)>0?'amber':'green'},
   {label:'Projects at risk',value:d?.totals.atRisk??0,hint:`${d?.totals.lateMilestones??0} late milestones · ${d?.totals.pendingApprovals??0} approvals pending`,tone:d?.totals.atRisk?'amber':'green'},
  ]}/>
  <Card className="card register-card"><RegisterToolbar title="Portfolio" count={rows.length} text={text} onSearch={setText} onRefresh={()=>q.refetch()} loading={q.isFetching}>
   <Space wrap><span>As of</span><Input type="date" value={asOf} onChange={e=>setAsOf(e.target.value)} style={{width:160}} aria-label="As of date"/><Switch checked={closed} onChange={setClosed} aria-label="Include closed projects"/><span>Include closed projects</span></Space></RegisterToolbar>
   <Table rowKey="id" loading={q.isLoading} dataSource={rows} pagination={false} scroll={{x:1400}} columns={[
    {title:'Project',fixed:'left',width:220,render:(_,r:any)=><div className="vd-name"><a onClick={()=>go(r,`/projects/master/${r.id}`)}><b>{r.code}</b></a><small>{r.name} · {r.entity}</small>{r.status!=='active'&&<Tag style={{marginTop:4,width:'fit-content'}}>{titleStatus(r.status)}</Tag>}</div>},
    {title:'Client',render:(_,r:any)=>r.client||'—'},...(d?.commercialHidden?[]:[{title:'Contract value',align:'right' as const,render:(_:any,r:any)=>money(r.contractValue)}]),
    {title:'Finish (baseline → current)',render:(_,r:any)=><a onClick={()=>go(r,'/projects/gantt')}>{fmt(r.baselineFinish)} → {fmt(r.currentFinish)}</a>},
    {title:'Slip',align:'right',render:(_,r:any)=>r.slipDays==null?'—':<span style={{color:r.slipDays>0?'#DC3545':'#367A3F'}}>{r.slipDays>0?'+':''}{r.slipDays}d</span>},
    {title:'% complete',align:'right',render:(_,r:any)=>r.percentComplete==null?'—':`${r.percentComplete}%`},
    {title:'Next milestone',render:(_,r:any)=>r.nextMilestone?`${r.nextMilestone.key} · ${fmt(r.nextMilestone.date)}`:'—'},
    {title:'Budget / EAC',align:'right',render:(_,r:any)=><a onClick={()=>go(r,'/projects/budget')}><div className="vd-name"><b>{money(r.eac)}</b><small>budget {money(r.budget)}</small></div></a>},
    {title:'Exposure',align:'right',render:(_,r:any)=><span style={{color:Number(r.exposure)>0?'#DC3545':undefined}}>{money(r.exposure)}</span>},
    {title:'Last DPR',render:(_,r:any)=><a onClick={()=>go(r,'/projects/dpr')}>{fmt(r.lastDpr)}</a>},
    {title:'Approvals',align:'right',render:(_,r:any)=>r.overdueApprovals?<Tag color="red">{r.pendingApprovals} ({r.overdueApprovals} late)</Tag>:r.pendingApprovals},
    {title:'Risk',width:90,render:(_,r:any)=>r.flags.length?<Tooltip title={<ul style={{margin:0,paddingLeft:16}}>{r.flags.map((f:string)=><li key={f}>{f}</li>)}</ul>}><Tag color="orange" icon={<WarningOutlined/>}>{r.flags.length}</Tag></Tooltip>:<Tag color="green">OK</Tag>}]}/>
   {d&&<Collapse ghost size="small" style={{marginTop:8}} items={[{key:'r',label:'How these figures are calculated',children:<Descriptions size="small" bordered column={{xs:1,md:2}} items={Object.entries(d.rules).map(([k,v])=>({key:k,label:titleStatus(k.replace(/([A-Z])/g,'_$1').toLowerCase()),children:String(v)}))}/>}]}/>}
  </Card></Space>;
}

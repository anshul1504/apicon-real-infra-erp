import {useRef,useState} from 'react';
import { Alert, App, Button, Card, DatePicker, Descriptions, Empty, Input, Modal, Space, Tabs, Tag, Tooltip, Typography } from 'antd';
import { Table } from '../../components/DataTable';
import {ArrowRightOutlined,CameraOutlined,DownloadOutlined,LockOutlined,ReloadOutlined} from '@ant-design/icons';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {Link,useNavigate,useParams,useSearchParams} from 'react-router-dom';
import dayjs,{type Dayjs} from 'dayjs';
import {api,errorText,newKey} from '../../lib/api';
import {useCtx,useRecordContext} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import {compactMoney as cm} from '../purchaseReturns/shared';

async function saveCsv(path:string,name:string){const blob=await api<Blob>(path,{responseType:'blob'});const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
const TONE:Record<string,string>={blue:'#465AA3',green:'#367A3F',amber:'#B7791F',slate:'#4D5765'};
const BAND_COLOR:Record<string,string>={not_due:'#E9EDF5','0_7':'#465AA3','8_15':'#FFB539','16_30':'#F08C2E','31_60':'#E0613A','60_plus':'#DC3545'};
const sm=(v:string)=>Number(v)<0?`−${cm(String(-Number(v)))}`:cm(v);
const fmt=(k:any)=>{if(!k.visible||k.value==null)return '—';if(k.unit==='money'){const n=Number(k.value);return n<0?`−${cm(String(-n))}`:cm(k.value);}return Number(k.value).toLocaleString('en-IN');};
const period=(p:any)=>`${p.from?dayjs(p.from).format('DD MMM YYYY'):'Start'} – ${dayjs(p.to).format('DD MMM YYYY')}`;

/** Stacked ageing bar (count per band), with a legend in the tooltip. */
function AgeingBar({bands}:{bands:any[]}){
 const total=bands.reduce((s,b)=>s+b.count,0);
 if(!total)return <div style={{height:8,borderRadius:4,background:'#F3F4F6'}}/>;
 return <Tooltip title={<div>{bands.filter(b=>b.count).map(b=><div key={b.band}>{b.label}: {b.count}</div>)}</div>}>
  <div style={{display:'flex',height:8,borderRadius:4,overflow:'hidden',background:'#F3F4F6'}}>{bands.filter(b=>b.count).map(b=><div key={b.band} style={{width:`${b.count*100/total}%`,background:BAND_COLOR[b.band]}}/>)}</div>
 </Tooltip>;
}

function KpiCard({k,live}:{k:any;live:boolean}){
 const bands=Array.isArray(k.detail)&&k.detail[0]?.band?k.detail:null;
 const body=<div style={{display:'flex',flexDirection:'column',gap:10,height:'100%'}}>
  <div style={{display:'flex',justifyContent:'space-between',alignItems:'flex-start',gap:8}}>
   <Typography.Text strong style={{color:'#0E121D'}}>{k.label}</Typography.Text>
   <Tag bordered={false} style={{marginInlineEnd:0}}>{k.basis}</Tag>
  </div>
  {k.visible?<>
   <div style={{fontSize:26,fontWeight:600,color:TONE[k.tone]??'#0E121D',lineHeight:1.1}}>{fmt(k)}{k.count!=null&&k.unit==='money'&&k.key!=='overEstimate'&&<span style={{fontSize:13,fontWeight:500,color:'#4D5765',marginLeft:8}}>{k.count} item{k.count===1?'':'s'}</span>}</div>
   {bands&&<AgeingBar bands={bands}/>}
   {k.key==='overEstimate'&&k.detail&&<Typography.Text type="secondary" style={{fontSize:12}}>{k.detail.estimate?`${k.count} line${k.count===1?'':'s'} over ${k.detail.estimate} · price variance ${sm(k.detail.priceVariance)} · ${k.detail.unplanned} unplanned`:'No approved estimate yet'}</Typography.Text>}
   {k.key==='qcRejects'&&Array.isArray(k.detail)&&k.detail.length>0&&<Typography.Text type="secondary" style={{fontSize:12}}>{k.detail.slice(0,2).map((q:any)=>`${q.item}: ${q.rejected} ${q.uom}`).join(' · ')}</Typography.Text>}
  </>:<Typography.Text type="secondary"><LockOutlined/> Source report is outside your role scope</Typography.Text>}
  <Typography.Paragraph type="secondary" style={{fontSize:12,margin:0,flex:1}}>{k.definition}</Typography.Paragraph>
  <div style={{display:'flex',justifyContent:'space-between',alignItems:'center',fontSize:12}}>
   <span className="muted">{k.source}</span>
   {k.visible&&live&&<Link to={k.link} style={{whiteSpace:'nowrap',marginLeft:12}}>Drill down <ArrowRightOutlined/></Link>}
  </div>
 </div>;
 return <Card className="card" size="small" style={{height:'100%'}} styles={{body:{height:'100%'}}}>{body}</Card>;
}

function Grid({kpis,live}:{kpis:any[];live:boolean}){
 return <div style={{display:'grid',gridTemplateColumns:'repeat(auto-fill,minmax(270px,1fr))',gap:16}}>{kpis.map(k=><KpiCard key={k.key} k={k} live={live}/>)}</div>;
}

function Live({projectId}:{projectId:string}){
 const {message}=App.useApp();const qc=useQueryClient();const nav=useNavigate();
 const [range,setRange]=useState<[Dayjs|null,Dayjs|null]|null>(null);
 const [open,setOpen]=useState(false);const [note,setNote]=useState('');const [busy,setBusy]=useState(false);const key=useRef(newKey());
 const params=new URLSearchParams(range?{...range[0]?{dateFrom:range[0].format('YYYY-MM-DD')}:{},...range[1]?{dateTo:range[1].format('YYYY-MM-DD')}:{}}:{}).toString();
 const q=useQuery({queryKey:['mis',projectId,params],queryFn:()=>api<any>(`/projects/${projectId}/procurement-mis?${params}`)});
 const d=q.data;
 const publish=async()=>{setBusy(true);try{const r=await api<any>(`/projects/${projectId}/procurement-mis/snapshots`,{method:'POST',idempotencyKey:key.current,
  body:{note,...range?.[0]?{dateFrom:range[0].format('YYYY-MM-DD')}:{},...range?.[1]?{dateTo:range[1].format('YYYY-MM-DD')}:{}}});
  message.success(`Snapshot ${r.documentNo} published`);setOpen(false);setNote('');key.current=newKey();qc.invalidateQueries({queryKey:['mis-snapshots']});nav(`/procurement/mis/snapshots/${r.id}`);}
  catch(e){message.error(errorText(e));}finally{setBusy(false);}};
 return <Space direction="vertical" size="middle" style={{width:'100%'}}>
  {q.isError&&<Alert type="error" showIcon message={errorText(q.error)} action={<Button onClick={()=>q.refetch()}>Retry</Button>}/>}
  <Card className="card register-card">
   <div className="register-filters" style={{marginBottom:0}}>
    <DatePicker.RangePicker aria-label="Metric period" value={range as any} onChange={x=>setRange(x as any)} format="DD MMM YYYY" allowEmpty={[true,true]} disabledDate={x=>x.isAfter(dayjs(),'day')}
     presets={[{label:'This month',value:[dayjs().startOf('month'),dayjs()]},{label:'Last 30 days',value:[dayjs().subtract(29,'day'),dayjs()]},{label:'This quarter',value:[dayjs().subtract(((dayjs().month()+9)%3),'month').startOf('month'),dayjs()]}]}/>
    <Tooltip title="Refresh"><Button icon={<ReloadOutlined spin={q.isFetching}/>} onClick={()=>q.refetch()}/></Tooltip>
    {d?.permissions.export&&<Button icon={<DownloadOutlined/>} onClick={()=>saveCsv(`/projects/${projectId}/procurement-mis/export?${params}`,`mis-${d.project.code}-${dayjs().format('YYYY-MM-DD')}.csv`).catch(e=>message.error(errorText(e)))}>Export CSV</Button>}
    {d?.permissions.publish&&<Button type="primary" icon={<CameraOutlined/>} onClick={()=>setOpen(true)}>Publish snapshot</Button>}
   </div>
   {d&&<Descriptions size="small" column={{xs:1,md:3}} style={{marginTop:16}} items={[
    {key:'p',label:'Metric period',children:<b>{period(d.period)}</b>},
    {key:'r',label:'Last refresh',children:dayjs(d.refreshedAt).format('DD MMM YYYY HH:mm:ss')},
    {key:'f',label:'Drill-down filter',children:`Project ${d.project.code} · ${d.period.from?`invoice / release / posting date in period`:'all dates'} · ageing at ${dayjs(d.period.to).format('DD MMM')}`},
   ]}/>}
  </Card>
  {q.isLoading?<Card loading className="card"/>:d&&<Grid kpis={d.kpis} live/>}
  <Typography.Text type="secondary">Each value is computed by the report it links to, with the same project, period and your own access — so the drill-down always shows exactly the records behind the number. Default period is the current financial year.</Typography.Text>
  <Modal title="Publish dated MIS snapshot" open={open} onCancel={()=>setOpen(false)} onOk={publish} okText="Publish" confirmLoading={busy}>
   <Typography.Paragraph type="secondary">Freezes the KPI values, definitions and period shown now ({d&&period(d.period)}). Published snapshots cannot be edited.</Typography.Paragraph>
   <Input.TextArea aria-label="Note" rows={3} maxLength={300} value={note} onChange={e=>setNote(e.target.value)} placeholder="e.g. Monthly progress review — NHAI PIU meeting"/>
  </Modal>
 </Space>;
}

function Snapshots({projectId}:{projectId:string}){
 const nav=useNavigate();
 const q=useQuery({queryKey:['mis-snapshots',projectId],queryFn:()=>api<any>(`/projects/${projectId}/procurement-mis/snapshots`)});
 return <Card className="card register-card">
  <Table rowKey="id" loading={q.isLoading} dataSource={q.data?.items??[]} pagination={{defaultPageSize:20,hideOnSinglePage:true}} scroll={{x:760}}
   onRow={(r:any)=>({onClick:()=>nav(`/procurement/mis/snapshots/${r.id}`),style:{cursor:'pointer'}})}
   locale={{emptyText:<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No published snapshots yet"/>}} columns={[
   {title:'Snapshot',render:(_,r:any)=><div className="vd-name"><a><b>{r.documentNo}</b></a><small>{r.note||'—'}</small></div>},
   {title:'Metric period',render:(_,r:any)=>period({from:r.periodFrom,to:r.periodTo})},
   {title:'Published',render:(_,r:any)=><div className="vd-name"><span>{dayjs(r.generatedAt).format('DD MMM YYYY HH:mm')}</span><small>{r.generatedBy}</small></div>},
  ]}/>
 </Card>;
}

export default function ProcurementMis(){
 const {project,entity}=useCtx();const [sp,setSp]=useSearchParams();const tab=sp.get('tab')==='snapshots'?'snapshots':'live';
 if(!entity||!project)return <Alert type="info" showIcon message="Select a company and project in the header to see the procurement MIS."/>;
 return <Space direction="vertical" size="middle" className="receiving-workspace">
  <PageHeader title="Procurement MIS" docTitle="Procurement MIS" sub={`${project.code} · ${project.name} · spend, commitments, receipt and invoice ageing, shortages and QC rejections — each reconciled to its source report.`}
   crumbs={[{label:'Procurement'},{label:'Procurement MIS'}]}/>
  <Tabs activeKey={tab} onChange={k=>setSp(k==='live'?{}:{tab:k})} items={[
   {key:'live',label:'Live dashboard',children:<Live key={project.id} projectId={project.id}/>},
   {key:'snapshots',label:'Published snapshots',children:<Snapshots key={project.id} projectId={project.id}/>},
  ]}/>
 </Space>;
}

export function MisSnapshot(){
 const {id}=useParams();const {message}=App.useApp();
 const q=useQuery({queryKey:['mis-snapshot',id],queryFn:()=>api<any>(`/procurement-mis/snapshots/${id}`)});
 const d=q.data;useRecordContext(id,d?.projectId);
 if(q.isError)return <Alert type="error" showIcon message={errorText(q.error)}/>;
 if(!d)return <Card loading className="card"/>;
 return <Space direction="vertical" size="middle" className="receiving-workspace">
  <PageHeader title={d.documentNo} docTitle={d.documentNo} sub={`${d.project} · published ${dayjs(d.generatedAt).format('DD MMM YYYY HH:mm')} by ${d.generatedBy}`}
   crumbs={[{label:'Procurement'},{label:'Procurement MIS',to:'/procurement/mis?tab=snapshots'},{label:d.documentNo}]}
   actions={<Button icon={<DownloadOutlined/>} onClick={()=>saveCsv(`/procurement-mis/snapshots/${id}/export`,`${d.documentNo.replaceAll('/','-')}.csv`).catch(e=>message.error(errorText(e)))}>Export CSV</Button>}/>
  <Alert type="info" showIcon icon={<LockOutlined/>} message={`Frozen values for ${period({from:d.periodFrom,to:d.periodTo})}`} description={<>{d.note&&<div>{d.note}</div>}<small className="muted">Fingerprint {d.fingerprint.slice(0,16)}… · drill-down opens live reports, which may have moved on since publication.</small></>}/>
  <Grid kpis={d.kpis} live={false}/>
  <Typography.Text type="secondary">Live values: <Link to="/procurement/mis">open the dashboard</Link>. Money values in INR.</Typography.Text>
 </Space>;
}

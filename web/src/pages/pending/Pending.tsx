import {useMemo,useRef,useState} from 'react';
import { Alert, App, Button, Card, DatePicker, Empty, Input, Modal, Select, Space, Switch, Tabs, Tag, Tooltip, Typography } from 'antd';
import { Table } from '../../components/DataTable';
import {CameraOutlined,DownloadOutlined,ReloadOutlined} from '@ant-design/icons';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {Link,useNavigate,useParams,useSearchParams} from 'react-router-dom';
import dayjs from 'dayjs';
import {api,errorText,newKey} from '../../lib/api';
import {useCtx,useRecordContext} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import RegisterOverview,{searchRows} from '../../components/RegisterOverview';
import {money,compactMoney,label} from '../purchaseReturns/shared';
const BASE='/procurement/pending';
const BAND_COLOR:Record<string,string>={not_due:'default','0_7':'blue','8_15':'gold','16_30':'orange','31_60':'volcano','60_plus':'red'};
const BANDS=[['not_due','Not yet due'],['0_7','0–7'],['8_15','8–15'],['16_30','16–30'],['31_60','31–60'],['60_plus','60+']];
const STAGES=[['demand','Unmet demand'],['sourcing','Sourcing & award'],['po','Purchase orders'],['receipt','Receipt pending'],['qc','QC hold'],['invoice','Invoice pending'],['returns','Unapplied returns'],['transit','In transit']];
async function saveCsv(path:string,name:string){const blob=await api<Blob>(path,{responseType:'blob'});const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
export function Ageing({r}:{r:any}){return <div className="vd-name"><Tag color={BAND_COLOR[r.band]}>{r.ageDays<0?`Due in ${-r.ageDays}d`:`${r.ageDays}d`} · {r.bandLabel}</Tag><small>{r.basis==='due'?'Due':'In stage since'} {dayjs(r.basisDate).format('DD MMM YYYY')}</small></div>;}
export function PendingTable({rows,loading}:{rows:any[];loading?:boolean}){
 return <Table rowKey="key" size="middle" loading={loading} dataSource={rows} scroll={{x:1150}} pagination={{defaultPageSize:25,showSizeChanger:true,hideOnSinglePage:true}} locale={{emptyText:<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="Nothing pending for these filters"/>}} columns={[
  {title:'Stage',width:150,render:(_,r:any)=><Tag>{r.stageLabel}</Tag>},
  {title:'Document',render:(_,r:any)=><div className="vd-name"><Link to={r.link}><b>{r.documentNo}</b></Link><small>{label(r.status)}</small></div>},
  {title:'Pending action',render:(_,r:any)=><div className="vd-name"><b>{r.action}</b><small>{r.description}</small></div>},
  {title:'Current owner',render:(_,r:any)=><div className="vd-name"><span>{r.ownerRoles.join(' / ')||'—'}</span>{r.ownerUser&&<small>{r.ownerUser}</small>}</div>},
  {title:'Open qty',align:'right',render:(_,r:any)=>r.qty?`${r.qty} ${r.uom}`:'—'},
  {title:'Value',align:'right',render:(_,r:any)=>r.value?money(r.value):'—'},
  {title:'Ageing',width:220,sorter:(a:any,b:any)=>a.ageDays-b.ageDays,render:(_,r:any)=><Ageing r={r}/>},
 ]}/>;
}
function Matrix({summary,stage,band,pick}:{summary:any;stage:string;band:string;pick:(s:string,b:string)=>void}){
 const rows=(summary?.stages??[]).filter((s:any)=>s.count>0);
 if(!rows.length)return null;
 return <Table className="ageing-matrix" size="small" rowKey="stage" pagination={false} dataSource={rows} scroll={{x:820}} columns={[
  {title:'Stage',render:(_,s:any)=><Button type="link" style={{padding:0,fontWeight:stage===s.stage&&!band?600:400}} onClick={()=>pick(s.stage,'')}>{s.label}</Button>},
  ...BANDS.map(([b,l])=>({title:l,align:'center' as const,render:(_:any,s:any)=>s.bands[b]?<Button size="small" type={stage===s.stage&&band===b?'primary':'text'} className={`band-cell band-${b}`} onClick={()=>pick(s.stage,b)}>{s.bands[b]}</Button>:<span className="muted">·</span>})),
  {title:'Total',align:'center',render:(_,s:any)=><b>{s.count}</b>},
  {title:'Value',align:'right',render:(_,s:any)=>Number(s.value)?money(s.value):'—'},
 ]}/>;
}
export default function Pending(){
 const {project}=useCtx();const {message}=App.useApp();const qc=useQueryClient();const [sp,setSp]=useSearchParams();const nav=useNavigate();
 const tab=sp.get('tab')==='snapshots'?'snapshots':'live';
 const [asOf,setAsOf]=useState(()=>sp.get('asOf')?dayjs(sp.get('asOf')):dayjs());const [stage,setStage]=useState(sp.get('stage')||'');const [band,setBand]=useState(sp.get('band')||'');const [overdue,setOverdue]=useState(sp.get('overdue')==='true');const [text,setText]=useState('');
 const [snapOpen,setSnapOpen]=useState(false);const [note,setNote]=useState('');const [busy,setBusy]=useState(false);const key=useRef(newKey());
 const params=new URLSearchParams({asOf:asOf.format('YYYY-MM-DD'),...stage?{stage}:{},...band?{band}:{},...overdue?{overdue:'true'}:{}}).toString();
 const q=useQuery({queryKey:['pending',project?.id,params],enabled:!!project,queryFn:()=>api<any>(`/projects/${project!.id}/pending-transactions?${params}`)});
 const snaps=useQuery({queryKey:['pending-snapshots',project?.id],enabled:!!project&&tab==='snapshots',queryFn:()=>api<any>(`/projects/${project!.id}/pending-snapshots`)});
 const d=q.data;const s=d?.summary;const rows=useMemo(()=>searchRows(d?.items??[],text),[d,text]);
 const pick=(st:string,b:string)=>{setStage(st);setBand(b);};
 const snapshot=async()=>{setBusy(true);try{const r=await api<any>(`/projects/${project!.id}/pending-snapshots`,{method:'POST',idempotencyKey:key.current,body:{asOf:asOf.format('YYYY-MM-DD'),stage,band,overdue,note}});message.success(`Snapshot ${r.documentNo} saved`);setSnapOpen(false);key.current=newKey();qc.invalidateQueries({queryKey:['pending-snapshots']});nav(`${BASE}/snapshots/${r.id}`);}catch(e){message.error(errorText(e));}finally{setBusy(false);}};
 if(!project)return <Alert type="info" showIcon message="Select a project in the header to see its pending transactions."/>;
 return <Space direction="vertical" size="middle" className="receiving-workspace">
 <PageHeader title="Pending transactions" sub={`${project.code} · every open procurement item with its current owner and ageing — demand to vendor credit.`} crumbs={[{label:'Procurement'},{label:'Pending Transactions'}]}
  actions={tab==='live'&&<Space wrap>{d?.permissions.export&&<Button icon={<DownloadOutlined/>} onClick={()=>saveCsv(`/projects/${project.id}/pending-transactions/export?${params}`,`pending-${project.code}-${asOf.format('YYYY-MM-DD')}.csv`).catch(e=>message.error(errorText(e)))}>Export CSV</Button>}{d?.permissions.snapshot&&<Button type="primary" icon={<CameraOutlined/>} onClick={()=>{setNote('');setSnapOpen(true);}}>Save dated snapshot</Button>}</Space>}/>
 <Tabs activeKey={tab} onChange={k=>setSp(k==='live'?{}:{tab:k})} items={[{key:'live',label:'Open items'},{key:'snapshots',label:'Saved snapshots'}]}/>
 {tab==='live'?<>
 <RegisterOverview loading={q.isLoading} metrics={[
  {label:'Open items',value:s?.total??0,hint:'All stages you may view',tone:'blue',onClick:()=>pick('','')},
  {label:'Overdue',value:s?.overdue??0,hint:'Past a due date at cutoff',tone:'amber',onClick:()=>{pick('','');setOverdue(true);}},
  {label:'Older than 30 days',value:s?.over30??0,hint:'Needs escalation',tone:'slate'},
  {label:'Open PO value',value:compactMoney(s?.stages?.find((x:any)=>x.stage==='po')?.value??0),hint:'Undelivered released quantity',tone:'green',onClick:()=>pick('po','')},
 ]}/>
 {q.isError&&<Alert type="error" showIcon message={errorText(q.error)} action={<Button onClick={()=>q.refetch()}>Retry</Button>}/>}
 <Card className="card" title="Ageing by stage" extra={<Typography.Text type="secondary">Click a cell to filter · ageing from due date when one exists, otherwise from stage entry</Typography.Text>}><Matrix summary={s} stage={stage} band={band} pick={pick}/>{s&&!s.total&&<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No open procurement items in this project"/>}</Card>
 <Card className="card register-card">
  <div className="register-filters">
   <Input.Search allowClear placeholder="Search document, item, vendor, owner…" aria-label="Search pending items" value={text} onChange={e=>setText(e.target.value)} style={{maxWidth:300}}/>
   <Space size={6}><Typography.Text type="secondary">Cutoff</Typography.Text><DatePicker aria-label="Ageing cutoff" value={asOf} allowClear={false} format="DD MMM YYYY" onChange={v=>v&&setAsOf(v)}/></Space>
   <Select aria-label="Stage" value={stage} onChange={setStage} style={{minWidth:180}} options={[{value:'',label:'All stages'},...STAGES.map(([v,l])=>({value:v,label:l}))]}/>
   <Select aria-label="Ageing band" value={band} onChange={setBand} style={{minWidth:150}} options={[{value:'',label:'All ageing'},...BANDS.map(([v,l])=>({value:v,label:v==='not_due'?l:`${l} days`}))]}/>
   <Space size={6}><Switch size="small" checked={overdue} onChange={setOverdue} aria-label="Overdue only"/><Typography.Text>Overdue only</Typography.Text></Space>
   <Tooltip title="Refresh"><Button icon={<ReloadOutlined spin={q.isFetching}/>} onClick={()=>q.refetch()}/></Tooltip>
   <Typography.Text type="secondary" style={{marginLeft:'auto'}}>{rows.length} of {s?.total??0}</Typography.Text>
  </div>
  <PendingTable rows={rows} loading={q.isLoading}/>
 </Card></>
 :<Card className="card register-card" title="Saved snapshots" extra={<Typography.Text type="secondary">Immutable dated copies — closed items remain here for review and audit</Typography.Text>}>
  {snaps.isError&&<Alert type="error" message={errorText(snaps.error)}/>}
  <Table rowKey="id" loading={snaps.isLoading} dataSource={snaps.data?.items} pagination={false} scroll={{x:760}} columns={[
   {title:'Snapshot',render:(_,r:any)=><div className="vd-name"><Link to={`${BASE}/snapshots/${r.id}`}><b>{r.documentNo}</b></Link><small>{r.note||'—'}</small></div>},
   {title:'Cutoff',render:(_,r:any)=>dayjs(r.asOf).format('DD MMM YYYY')},
   {title:'Filters',render:(_,r:any)=><Space size={4} wrap>{r.filters.stage?<Tag>{STAGES.find(x=>x[0]===r.filters.stage)?.[1]}</Tag>:<Tag>All stages</Tag>}{r.filters.band&&<Tag>{r.filters.band}</Tag>}{r.filters.overdue&&<Tag color="orange">Overdue</Tag>}</Space>},
   {title:'Rows',align:'right',dataIndex:'rowCount'},
   {title:'Saved',render:(_,r:any)=><div className="vd-name"><span>{r.generatedBy}</span><small>{dayjs(r.generatedAt).format('DD MMM YYYY, h:mm A')}</small></div>},
  ]}/>
 </Card>}
 <Modal open={snapOpen} title="Save dated snapshot" okText="Save snapshot" confirmLoading={busy} onOk={snapshot} onCancel={()=>setSnapOpen(false)}>
  <Alert type="info" showIcon style={{marginBottom:12}} message={`Freezes the ${d?.filteredCount??0} row(s) matching the current filters at cutoff ${asOf.format('DD MMM YYYY')}. It cannot be edited later.`}/>
  <Input.TextArea aria-label="Snapshot note" rows={3} maxLength={300} value={note} onChange={e=>setNote(e.target.value)} placeholder="e.g. Weekly procurement review — Pier P3"/>
 </Modal>
 </Space>;
}
export function PendingSnapshot(){
 const {id}=useParams();const {message}=App.useApp();const [text,setText]=useState('');
 const q=useQuery({queryKey:['pending-snapshot',id],queryFn:()=>api<any>(`/pending-snapshots/${id}`)});const d=q.data;
 useRecordContext(d?.id,d?.projectId);
 if(q.isError)return <Alert type="error" message={errorText(q.error)}/>;if(!d)return <Card loading/>;
 const rows=searchRows(d.items,text);
 return <Space direction="vertical" size="middle" className="receiving-workspace">
  <PageHeader title={d.documentNo} sub={`Cutoff ${dayjs(d.asOf).format('DD MMM YYYY')} · saved by ${d.generatedBy} on ${dayjs(d.generatedAt).format('DD MMM YYYY, h:mm A')}${d.note?` · ${d.note}`:''}`} crumbs={[{label:'Procurement'},{label:'Pending Transactions',to:BASE+'?tab=snapshots'},{label:d.documentNo}]}
   actions={<Button icon={<DownloadOutlined/>} onClick={()=>saveCsv(`/pending-snapshots/${id}/export`,`${d.documentNo.replace(/\//g,'-')}.csv`).catch(e=>message.error(errorText(e)))}>Export CSV</Button>}/>
  <Alert type="info" showIcon message="Immutable snapshot — rows reflect the state at the time it was saved, re-checked against your current access." description={<>Fingerprint <Typography.Text code copyable>{d.fingerprint.slice(0,16)}</Typography.Text> · showing {d.visibleCount} of {d.rowCount} saved rows</>}/>
  <Card className="card" title="Ageing by stage at cutoff"><Matrix summary={d.summary} stage="" band="" pick={()=>{}}/></Card>
  <Card className="card register-card"><Input.Search allowClear placeholder="Search saved rows…" aria-label="Search snapshot rows" value={text} onChange={e=>setText(e.target.value)} style={{maxWidth:300}} className="register-filters-search"/><PendingTable rows={rows}/></Card>
 </Space>;
}

import {useState} from 'react';
import { Alert, App, Button, Card, DatePicker, Empty, Segmented, Select, Space, Tag, Tooltip, Typography } from 'antd';
import { Table } from '../../components/DataTable';
import {DownloadOutlined,ReloadOutlined} from '@ant-design/icons';
import {useQuery} from '@tanstack/react-query';
import {Link,useSearchParams} from 'react-router-dom';
import dayjs,{type Dayjs} from 'dayjs';
import {api,errorText} from '../../lib/api';
import {useCtx} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import RegisterOverview from '../../components/RegisterOverview';
import {money,compactMoney} from '../purchaseReturns/shared';

async function saveCsv(path:string,name:string){const blob=await api<Blob>(path,{responseType:'blob'});const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
const KIND_COLOR:Record<string,string>={quoted:'#FFB539',ordered:'#465AA3',invoiced:'#367A3F'};
const KIND_TAG:Record<string,string>={quoted:'gold',ordered:'blue',invoiced:'green'};
const KINDS:[string,string][]=[['quoted','Quoted'],['ordered','Ordered'],['invoiced','Invoiced']];
const rate=(v?:string|null)=>v==null?'—':money(v);
const pct=(v?:string|null)=>{if(v==null)return '—';const x=Number(v);return <span style={{color:x>0?'#DC3545':x<0?'#367A3F':undefined}}>{x>0?'+':''}{x.toFixed(2)}%</span>;};

/** Rate trend per kind: dates on X, INR per base UOM on Y. Plain SVG keeps the bundle light. */
function Trend({entries,uom}:{entries:any[];uom:string}){
 const pts=entries.filter(e=>e.rateBase!=null).map(e=>({...e,t:dayjs(e.date).valueOf(),y:Number(e.rateBase)}));
 if(pts.length<2)return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="Two or more rates are needed for a trend"/>;
 const W=760,H=220,L=78,R=16,T=14,B=30;
 const t0=Math.min(...pts.map(p=>p.t)),t1=Math.max(...pts.map(p=>p.t));const y0=Math.min(...pts.map(p=>p.y)),y1=Math.max(...pts.map(p=>p.y));
 const pad=(y1-y0)*0.12||y1*0.05||1;const lo=y0-pad,hi=y1+pad;
 const x=(t:number)=>L+(t1===t0?(W-L-R)/2:(t-t0)/(t1-t0)*(W-L-R));const y=(v:number)=>T+(hi-v)/(hi-lo)*(H-T-B);
 const ticks=[0,1,2,3].map(i=>lo+(hi-lo)*i/3);
 return <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={`Rate trend per ${uom}`} style={{display:'block'}}>
  {ticks.map(v=><g key={v}><line x1={L} x2={W-R} y1={y(v)} y2={y(v)} stroke="#E9EDF5"/><text x={L-8} y={y(v)+4} textAnchor="end" fontSize="11" fill="#4D5765">₹{Math.round(v).toLocaleString('en-IN')}</text></g>)}
  {t1===t0?<text x={(L+W-R)/2} y={H-8} fontSize="11" fill="#4D5765" textAnchor="middle">All rates on {dayjs(t0).format('DD MMM YY')}</text>:<>
  <text x={L} y={H-8} fontSize="11" fill="#4D5765">{dayjs(t0).format('DD MMM YY')}</text>
  <text x={W-R} y={H-8} fontSize="11" fill="#4D5765" textAnchor="end">{dayjs(t1).format('DD MMM YY')}</text></>}
  {KINDS.map(([k])=>{const s=pts.filter(p=>p.kind===k).sort((a,b)=>a.t-b.t);if(!s.length)return null;
   // Line joins the daily average per type; several rates on one day stay as separate dots.
   const days=Object.values(s.reduce((m:Record<number,number[]>,p)=>{(m[p.t]=m[p.t]||[]).push(p.y);return m;},{})).length;
   const avg=Object.entries(s.reduce((m:Record<string,number[]>,p)=>{(m[p.t]=m[p.t]||[]).push(p.y);return m;},{})).map(([t,v])=>[Number(t),v.reduce((a,b)=>a+b,0)/v.length]).sort((a,b)=>a[0]-b[0]);
   return <g key={k}>{days>1&&<polyline fill="none" stroke={KIND_COLOR[k]} strokeWidth="2" points={avg.map(([t,v])=>`${x(t)},${y(v)}`).join(' ')}/>}
    {s.map(p=><circle key={p.id} cx={x(p.t)} cy={y(p.y)} r="4.5" fill="#fff" stroke={KIND_COLOR[k]} strokeWidth="2"><title>{`${p.kindLabel} · ${p.vendor} · ${p.documentNo} · ₹${p.rateBase}/${uom}`}</title></circle>)}</g>;})}
 </svg>;
}

function StatCell({s}:{s:any}){return s?<div className="vd-name"><b>{rate(s.latest)}</b><small>{dayjs(s.latestDate).format('DD MMM YY')} · {s.count} rate{s.count===1?'':'s'}</small></div>:<span className="muted">—</span>;}

export default function RateHistory(){
 const {entity}=useCtx();const {message}=App.useApp();const [sp,setSp]=useSearchParams();
 const item=sp.get('item')||'';
 const [vendor,setVendor]=useState('');const [kind,setKind]=useState('');const [project,setProject]=useState('');
 const [range,setRange]=useState<[Dayjs|null,Dayjs|null]|null>(null);
 const params=new URLSearchParams({...entity?{entity:entity.id}:{},...item?{item}:{},...vendor?{vendor}:{},...kind?{kind}:{},...project?{project}:{},
  ...range?.[0]?{dateFrom:range[0].format('YYYY-MM-DD')}:{},...range?.[1]?{dateTo:range[1].format('YYYY-MM-DD')}:{}}).toString();
 const q=useQuery({queryKey:['material-rates',params],enabled:!!entity,queryFn:()=>api<any>(`/material-rates?${params}`)});
 const d=q.data;const st=d?.stats;const uom=d?.item?.baseUom??'';
 const set=(patch:Record<string,string>)=>{const x=new URLSearchParams(sp);Object.entries(patch).forEach(([k,v])=>v?x.set(k,v):x.delete(k));setSp(x);};
 if(!entity)return <Alert type="info" showIcon message="Select a company in the header to see rate history."/>;
 const filters=<div className="register-filters">
  <Select showSearch allowClear aria-label="Material" placeholder="All materials" value={item||undefined} onChange={x=>set({item:x||''})} style={{width:260}} optionFilterProp="label" options={d?.options.items??[]}/>
  <Select showSearch allowClear aria-label="Vendor" placeholder="All vendors" value={vendor||undefined} onChange={x=>setVendor(x||'')} style={{width:220}} optionFilterProp="label" options={d?.options.vendors??[]}/>
  <Select aria-label="Project" value={project} onChange={setProject} style={{width:170}} options={[{value:'',label:'All projects in scope'},...entity.projects.map(p=>({value:p.id,label:`${p.code} · ${p.name}`}))]}/>
  <DatePicker.RangePicker aria-label="Period" value={range as any} onChange={x=>setRange(x as any)} format="DD MMM YYYY" allowEmpty={[true,true]}/>
  <Segmented aria-label="Rate type" value={kind} onChange={x=>setKind(String(x))} options={[{value:'',label:'All'},...KINDS.filter(([k])=>!d||d.visibleKinds.includes(k)).map(([value,label])=>({value,label}))]}/>
  <Tooltip title="Refresh"><Button icon={<ReloadOutlined spin={q.isFetching}/>} onClick={()=>q.refetch()}/></Tooltip>
 </div>;
 const hidden=KINDS.filter(([k])=>d&&!d.visibleKinds.includes(k)).map(([,l])=>l);
 return <Space direction="vertical" size="middle" className="receiving-workspace">
 <PageHeader title={d?.item?d.item.name:'Material rate history'} docTitle="Material rate history"
  sub={d?.item?`${d.item.code} · INR per ${uom}, before tax · quoted, ordered and invoiced rates kept separate`:`${entity.name} · quoted, ordered and matched-invoice rates per base UOM with their commercial basis and FX.`}
  crumbs={[{label:'Procurement'},{label:'Material Rate History',to:item?'/procurement/rate-history':undefined},...d?.item?[{label:d.item.code}]:[]]}
  actions={d?.permissions.export&&<Button icon={<DownloadOutlined/>} onClick={()=>saveCsv(`/material-rates/export?${params}`,`rate-history-${dayjs().format('YYYY-MM-DD')}.csv`).catch(e=>message.error(errorText(e)))}>Export CSV</Button>}/>
 {q.isError&&<Alert type="error" showIcon message={errorText(q.error)} action={<Button onClick={()=>q.refetch()}>Retry</Button>}/>}
 {hidden.length>0&&<Alert type="info" showIcon message={`${hidden.join(' and ')} rates are outside your role scope and are not shown.`}/>}
 {item&&st&&<RegisterOverview loading={q.isLoading} metrics={[
  {label:'Latest quoted',value:st.quoted?compactMoney(st.quoted.latest):'—',hint:st.quoted?`per ${uom} · ${st.quoted.latestVendor}`:'No opened bids',tone:'amber'},
  {label:'Latest ordered',value:st.ordered?compactMoney(st.ordered.latest):'—',hint:st.ordered?`per ${uom} · avg ${compactMoney(st.ordered.avg)}`:'No released PO',tone:'blue'},
  {label:'Latest invoiced',value:st.invoiced?compactMoney(st.invoiced.latest):'—',hint:st.invoiced?`per ${uom} · avg ${compactMoney(st.invoiced.avg)}`:'No posted invoice',tone:'green'},
  {label:'Ordered range',value:st.ordered?(st.ordered.min===st.ordered.max?compactMoney(st.ordered.min):`${compactMoney(st.ordered.min)}–${compactMoney(st.ordered.max).replace('₹','')}`):'—',hint:st.ordered&&st.ordered.min===st.ordered.max?`Single ordered rate per ${uom}`:`Min–max per ${uom} in filter`,tone:'slate'},
 ]}/>}
 {!item?<Card className="card register-card">
  {filters}
  <Table rowKey="itemId" loading={q.isLoading} dataSource={d?.items??[]} scroll={{x:1000}} pagination={{defaultPageSize:25,hideOnSinglePage:true}}
   onRow={(r:any)=>({onClick:()=>set({item:r.itemId}),style:{cursor:'pointer'}})}
   locale={{emptyText:<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No rates recorded in your scope yet — rates appear when bids are opened, POs released and invoices posted"/>}} columns={[
   {title:'Material',render:(_,r:any)=><div className="vd-name"><a><b>{r.item}</b></a><small>{r.itemCode} · per {r.baseUom} · {r.vendors} vendor{r.vendors===1?'':'s'}</small></div>},
   {title:'Latest quoted',align:'right',render:(_,r:any)=><StatCell s={r.stats.quoted}/>},
   {title:'Latest ordered',align:'right',render:(_,r:any)=><StatCell s={r.stats.ordered}/>},
   {title:'Latest invoiced',align:'right',render:(_,r:any)=><StatCell s={r.stats.invoiced}/>},
   {title:'Invoice vs PO',align:'right',render:(_,r:any)=>pct(r.invoiceVsOrderPct)},
  ]}/>
 </Card>:<>
  <Card className="card" title="Rate trend" extra={<Space size={14}>{KINDS.map(([k,l])=><span key={k} style={{display:'inline-flex',alignItems:'center',gap:6}}><span style={{width:10,height:10,borderRadius:5,background:KIND_COLOR[k]}}/>{l}</span>)}</Space>}>
   <Trend entries={d?.entries??[]} uom={uom}/>
  </Card>
  <Card className="card" title="Vendor comparison" extra={<Typography.Text type="secondary">Latest rate per {uom} by type</Typography.Text>}>
   <Table rowKey="vendorId" size="small" pagination={false} dataSource={d?.vendorComparison??[]} scroll={{x:760}} columns={[
    {title:'Vendor',dataIndex:'vendor'},
    ...KINDS.map(([k,l])=>({title:l,align:'right' as const,render:(_:any,r:any)=><StatCell s={r.stats[k]}/>})),
   ]}/>
  </Card>
  <Card className="card register-card">
   {filters}
   <Table rowKey="id" loading={q.isLoading} dataSource={d?.entries??[]} scroll={{x:1350}} pagination={{defaultPageSize:25,hideOnSinglePage:true}}
    locale={{emptyText:<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No rates for these filters"/>}} columns={[
    {title:'Type',width:110,render:(_,r:any)=><Tag color={KIND_TAG[r.kind]}>{r.kindLabel}</Tag>},
    {title:'Source',width:210,render:(_,r:any)=><div className="vd-name"><Link to={r.link}><b>{r.documentNo}</b></Link><small>{r.kind==='invoiced'?'Posted':r.kind==='ordered'?`Revision ${r.revision}`:`Bid revision ${r.revision}`} · {dayjs(r.date).format('DD MMM YYYY')}{r.project?` · ${r.project}`:''}</small></div>},
    {title:'Vendor',dataIndex:'vendor'},
    {title:'Source rate',align:'right',render:(_,r:any)=><div className="vd-name"><span>{r.currency} {Number(r.sourceRate).toLocaleString('en-IN',{maximumFractionDigits:4})} / {r.sourceUom}</span>{r.currency!=='INR'&&<small>FX ₹{r.fxRate} fixed {dayjs(r.fxAt).format('DD MMM YY HH:mm')}</small>}</div>},
    {title:`Per ${uom} (INR)`,align:'right',render:(_,r:any)=><div className="vd-name"><b>{rate(r.rateBase)}</b>{r.sourceUom!==r.baseUom&&<small>1 {r.sourceUom} = {r.baseFactor??'?'} {r.baseUom}</small>}</div>},
    {title:'vs PO rate',align:'right',render:(_,r:any)=>r.kind==='invoiced'?<Tooltip title={r.orderedDocumentNo?`${r.orderedDocumentNo} at ${rate(r.orderedRate)}`:'No matched PO line'}>{pct(r.varianceVsOrderPct)}</Tooltip>:<span className="muted">·</span>},
    {title:'Qty',align:'right',render:(_,r:any)=>r.qtyBase?`${Number(r.qtyBase).toLocaleString('en-IN')} ${r.baseUom}`:'—'},
    {title:'GST / freight',align:'right',render:(_,r:any)=><div className="vd-name"><span>{Number(r.taxPct)}%</span>{Number(r.freight)>0&&<small>freight {money(r.freight)}</small>}</div>},
    {title:'Commercial basis',dataIndex:'basis',width:260,ellipsis:{showTitle:true}},
   ]}/>
   <Typography.Text type="secondary" style={{display:'block',marginTop:12}}>Each rate is frozen when it is recorded — bids at opening, POs at every released revision, invoices at AP posting — so new quotes, amendments or master changes never alter earlier history.</Typography.Text>
  </Card>
 </>}
 </Space>;
}

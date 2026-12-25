import {useMemo,useState,type ReactNode} from 'react';
import { Alert, App, Button, Card, DatePicker, Descriptions, Empty, Input, Select, Space, Tabs, Tag, Tooltip, Typography } from 'antd';
import { Table } from '../../components/DataTable';
import {ArrowLeftOutlined,DownloadOutlined,ReloadOutlined} from '@ant-design/icons';
import {useQuery} from '@tanstack/react-query';
import {Link,useSearchParams} from 'react-router-dom';
import dayjs,{type Dayjs} from 'dayjs';
import {api,errorText} from '../../lib/api';
import {useCtx} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import RegisterOverview,{searchRows} from '../../components/RegisterOverview';
import {money,compactMoney,State} from '../purchaseReturns/shared';

async function saveCsv(path:string,name:string){const blob=await api<Blob>(path,{responseType:'blob'});const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
const day=(v?:string)=>v?dayjs(v).format('DD MMM YYYY'):'—';
const num=(v?:string|null)=>v==null?'—':Number(v).toLocaleString('en-IN',{maximumFractionDigits:3});

/** PO / quotation currency beside the INR base, with the stored FX basis. */
function Currency({c,inr}:{c:any;inr?:string}){
 if(!c)return <>{inr?money(inr):'—'}</>;
 if(c.code==='MIXED')return <div className="vd-name"><span>{inr?money(inr):'—'}</span><small>{c.rateBasis}</small></div>;
 if(c.code==='INR')return <div className="vd-name"><span>{inr?money(inr):'—'}</span><small>INR quotation</small></div>;
 return <div className="vd-name"><span>{inr?money(inr):'—'}</span><small>{c.code} {num(c.sourceValue)} @ ₹{num(c.fxRate)} · {c.rateBasis}</small></div>;
}

const docCol={title:'Document',width:190,render:(_:any,r:any)=><div className="vd-name"><Link to={r.link}><b>{r.documentNo}</b></Link><small>{r.project??'Entity'} · {day(r.date)}</small></div>};
const statusCol={title:'Status',width:130,render:(_:any,r:any)=><State value={r.status}/>};
const COLUMNS:Record<string,any[]>={
 awards:[docCol,{title:'Item',dataIndex:'description'},{title:'INR rate',align:'right',render:(_:any,r:any)=>money(r.detail.rateInr)},
  {title:'Ordered',align:'right',render:(_:any,r:any)=>`${num(r.detail.orderedQty)} / ${num(r.detail.qty)} ${r.detail.uom}`},
  {title:'Awarded (landed)',align:'right',render:(_:any,r:any)=><Currency c={r.currency} inr={r.values.awarded}/>}],
 orders:[docCol,statusCol,{title:'Items',dataIndex:'description',ellipsis:true},
  {title:'PO value',align:'right',render:(_:any,r:any)=><Currency c={r.currency} inr={r.values.ordered}/>},
  {title:'Open value',align:'right',render:(_:any,r:any)=>Number(r.values.openPo)?money(r.values.openPo):'—'}],
 receipts:[docCol,{title:'Reference',dataIndex:'description'},
  {title:'Received',render:(_:any,r:any)=><div className="vd-name">{r.items.map((i:any,k:number)=><span key={k}>{i.item} · {num(i.qty)} {i.uom} <small>batch {i.batch}</small></span>)}</div>}],
 quality:[docCol,{title:'Lot',dataIndex:'description'},
  ...(['sampled','accepted','rejected','held'] as const).map(k=>({title:k[0].toUpperCase()+k.slice(1),align:'right' as const,render:(_:any,r:any)=><span className={k==='rejected'&&Number(r.qty[k])?'text-danger':''}>{num(r.qty[k])} {r.uom}</span>}))],
 invoices:[docCol,statusCol,{title:'Supplier invoice',dataIndex:'description'},
  {title:'Gross',align:'right',render:(_:any,r:any)=>money(r.detail.gross)},
  {title:'Retention / TDS',align:'right',render:(_:any,r:any)=>`${money(r.detail.retention)} / ${money(r.detail.tds)}`},
  {title:'Net payable',align:'right',render:(_:any,r:any)=><div className="vd-name"><b>{money(r.detail.netPayable)}</b>{r.detail.dueDate&&<small>Due {day(r.detail.dueDate)}</small>}</div>}],
 returns:[docCol,{title:'Returned',render:(_:any,r:any)=><div className="vd-name">{r.items.map((i:any,k:number)=><span key={k}>{i.item} · {num(i.qty)} {i.uom} <small>{i.condition}</small></span>)}</div>},
  {title:'Return value',align:'right',render:(_:any,r:any)=>money(r.values.returnValue)},
  {title:'Supplier credit',render:(_:any,r:any)=>r.credit?<div className="vd-name"><Link to={r.credit.link}><b>{r.credit.documentNo}</b></Link><small><State value={r.credit.status}/> expected {money(r.credit.expected)}{r.credit.credited&&` · credited ${money(r.credit.credited)}`}</small></div>:'—'}],
};

export default function VendorReport(){
 const {entity}=useCtx();const {message}=App.useApp();const [sp,setSp]=useSearchParams();
 const vendor=sp.get('vendor')||'';const metric=sp.get('metric')||'';
 const [project,setProject]=useState(sp.get('project')||'');const [range,setRange]=useState<[Dayjs|null,Dayjs|null]|null>(()=>sp.get('dateFrom')||sp.get('dateTo')?[sp.get('dateFrom')?dayjs(sp.get('dateFrom')):null,sp.get('dateTo')?dayjs(sp.get('dateTo')):null]:null);const [status,setStatus]=useState(sp.get('status')||'all');
 const [section,setSection]=useState(()=>({invoiced:'invoices',netPayable:'invoices',invoicePending:'invoices',rejectedLots:'quality',awarded:'awards',returnValue:'returns',creditPending:'returns',credited:'returns'} as Record<string,string>)[sp.get('metric')||'']||'orders');const [text,setText]=useState('');
 const params=new URLSearchParams({...entity?{entity:entity.id}:{},...vendor?{vendor}:{},...project?{project}:{},...metric?{metric}:{},status,
  ...range?.[0]?{dateFrom:range[0].format('YYYY-MM-DD')}:{},...range?.[1]?{dateTo:range[1].format('YYYY-MM-DD')}:{}}).toString();
 const q=useQuery({queryKey:['vendor-report',params],enabled:!!entity,queryFn:()=>api<any>(`/vendor-report?${params}`)});
 const d=q.data;const t=d?.totals;
 const set=(patch:Record<string,string>)=>{const n=new URLSearchParams(sp);Object.entries(patch).forEach(([k,v])=>v?n.set(k,v):n.delete(k));setSp(n);};
 const drill=(m:string)=>{const meta=d?.metrics.find((x:any)=>x.key===m);if(meta)setSection(meta.section);set({metric:metric===m?'':m});};
 const vendors=useMemo(()=>searchRows(d?.vendors??[],text),[d,text]);
 const visibleSections=(d?.sections??[]).filter((s:any)=>s.visible);
 const active=visibleSections.some((s:any)=>s.key===section)?section:visibleSections[0]?.key;
 const metricMeta=d?.metrics.find((x:any)=>x.key===metric);
 if(!entity)return <Alert type="info" showIcon message="Select a company in the header to see vendor reports."/>;
 const filters=(lead?:ReactNode)=><div className="register-filters">
  {lead}
  <Select showSearch allowClear aria-label="Vendor" placeholder="All vendors" value={vendor||undefined} onChange={v=>set({vendor:v||'',metric:''})} style={{width:230}} optionFilterProp="label"
   options={(d?.vendors??[]).map((v:any)=>({value:v.vendorId,label:v.vendor}))}/>
  <Select aria-label="Project" value={project} onChange={setProject} style={{width:190}} options={[{value:'',label:'All projects in scope'},...entity.projects.map(p=>({value:p.id,label:`${p.code} · ${p.name}`}))]}/>
  <DatePicker.RangePicker aria-label="Period" value={range as any} onChange={v=>setRange(v as any)} format="DD MMM YYYY" allowEmpty={[true,true]} disabledDate={c=>c.isAfter(dayjs(),'day')}/>
  <Select aria-label="PO status" value={status} onChange={setStatus} style={{width:130}} options={[{value:'all',label:'All POs'},{value:'open',label:'Open POs'},{value:'closed',label:'Closed POs'}]}/>
  <Tooltip title="Refresh"><Button icon={<ReloadOutlined spin={q.isFetching}/>} onClick={()=>q.refetch()}/></Tooltip>
  {d&&!vendor&&<Typography.Text type="secondary" style={{marginLeft:'auto'}}>{vendors.length} vendor{vendors.length===1?'':'s'}</Typography.Text>}
 </div>;
 return <Space direction="vertical" size="middle" className="receiving-workspace">
 <PageHeader title={d?.vendor?d.vendor.vendor:'Vendor-wise report'} docTitle="Vendor-wise report"
  sub={d?.vendor?`${d.vendor.code||'Vendor'}${d.vendor.gstin?` · GSTIN ${d.vendor.gstin}`:''} · awards, orders, quality, invoices and returns in ${entity.name}`:`${entity.name} · awarded value, open POs, QC outcome and invoice / credit balances for every vendor you may view.`}
  crumbs={[{label:'Procurement'},{label:'Vendor-wise Report',to:vendor?'/procurement/vendor-report':undefined},...d?.vendor?[{label:d.vendor.vendor}]:[]]}
  actions={<Space wrap>{vendor&&<Button icon={<ArrowLeftOutlined/>} onClick={()=>set({vendor:'',metric:''})}>All vendors</Button>}
   {d?.permissions.export&&<Button icon={<DownloadOutlined/>} onClick={()=>saveCsv(`/vendor-report/export?${params}`,`vendor-report-${dayjs().format('YYYY-MM-DD')}.csv`).catch(e=>message.error(errorText(e)))}>Export CSV</Button>}</Space>}/>
 {q.isError&&<Alert type="error" showIcon message={errorText(q.error)} action={<Button onClick={()=>q.refetch()}>Retry</Button>}/>}
 <RegisterOverview loading={q.isLoading} metrics={[
  {label:'Awarded value',value:compactMoney(t?.awarded??0),hint:'Approved award lines (landed)',tone:'blue',onClick:vendor?()=>drill('awarded'):undefined},
  {label:'Open PO value',value:compactMoney(t?.openPo??0),hint:`of ${compactMoney(t?.ordered??0)} ordered incl. tax`,tone:'amber',onClick:vendor?()=>drill('openPo'):undefined},
  {label:'Net payable (posted)',value:compactMoney(t?.netPayable??0),hint:`Invoiced ${compactMoney(t?.invoiced??0)} · ${compactMoney(t?.invoicePending??0)} in process`,tone:'green',onClick:vendor?()=>drill('netPayable'):undefined},
  {label:'Credit awaited',value:compactMoney(t?.creditPending??0),hint:`${t?.rejectedLots??0} QC rejection${t?.rejectedLots===1?'':'s'} · ${compactMoney(t?.credited??0)} reconciled`,tone:'slate',onClick:vendor?()=>drill('creditPending'):undefined},
 ]}/>
 {!vendor?<Card className="card register-card">
  {filters(<Input.Search allowClear placeholder="Search vendor…" aria-label="Search vendors" value={text} onChange={e=>setText(e.target.value)} style={{width:220}}/>)}
  <Table rowKey="vendorId" loading={q.isLoading} dataSource={vendors} scroll={{x:1100}} pagination={{defaultPageSize:25,hideOnSinglePage:true}}
   onRow={(r:any)=>({onClick:()=>set({vendor:r.vendorId}),style:{cursor:'pointer'}})}
   locale={{emptyText:<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No vendor activity in your scope for these filters"/>}} columns={[
   {title:'Vendor',render:(_,r:any)=><div className="vd-name"><a><b>{r.vendor}</b></a><small>{[r.code,r.gstin].filter(Boolean).join(' · ')||'—'}</small></div>},
   {title:'Awarded',align:'right',render:(_,r:any)=>money(r.totals.awarded)},
   {title:'PO value',align:'right',sorter:(a:any,b:any)=>a.totals.ordered-b.totals.ordered,render:(_,r:any)=>money(r.totals.ordered)},
   {title:'Open PO',align:'right',render:(_,r:any)=>money(r.totals.openPo)},
   {title:'Net payable',align:'right',render:(_,r:any)=>money(r.totals.netPayable)},
   {title:'Credit awaited',align:'right',render:(_,r:any)=>Number(r.totals.creditPending)?money(r.totals.creditPending):'—'},
   {title:'QC rejections',align:'center',render:(_,r:any)=>r.totals.rejectedLots?<Tag color="red">{r.totals.rejectedLots}</Tag>:'—'},
   {title:'Balance',align:'right',render:(_,r:any)=><b>{money(r.totals.balance)}</b>},
  ]}/>
 </Card>:<>
  <Card className="card" title="Commercial position" extra={<Typography.Text type="secondary">Base currency {d?.baseCurrency??'INR'} · foreign quotations keep the FX rate stored at bid</Typography.Text>}>
   <Descriptions size="small" column={{xs:1,sm:2,lg:4}} items={[
    {key:'a',label:'Awarded',children:money(t?.awarded??0)},{key:'o',label:'Ordered (PO value)',children:money(t?.ordered??0)},
    {key:'p',label:'Open PO',children:money(t?.openPo??0)},{key:'i',label:'Invoiced (posted gross)',children:money(t?.invoiced??0)},
    {key:'n',label:'Net payable',children:money(t?.netPayable??0)},{key:'r',label:'Returned to vendor',children:money(t?.returnValue??0)},
    {key:'c',label:'Credit reconciled',children:money(t?.credited??0)},{key:'b',label:'Balance before payments',children:<b>{money(t?.balance??0)}</b>},
   ]}/>
  </Card>
  <Card className="card" title="Accepted / rejected by material" extra={<Typography.Text type="secondary">Base UOM per item — never summed across units</Typography.Text>}>
   <Table rowKey={(r:any)=>r.item+r.uom} size="small" pagination={false} dataSource={d?.qualityByItem??[]} scroll={{x:760}} locale={{emptyText:<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No posted receipts or inspections"/>}} columns={[
    {title:'Material',dataIndex:'item'},{title:'UOM',dataIndex:'uom',width:80},
    ...(['received','accepted','rejected','held'] as const).map(k=>({title:k[0].toUpperCase()+k.slice(1),align:'right' as const,render:(_:any,r:any)=>num(r[k])})),
    {title:'Acceptance',align:'right',render:(_:any,r:any)=>r.acceptancePct==null?'—':<Tag color={Number(r.acceptancePct)>=95?'green':Number(r.acceptancePct)>=80?'gold':'red'}>{Number(r.acceptancePct).toFixed(1)}%</Tag>},
   ]}/>
  </Card>
  <Card className="card register-card">
   {filters()}
   {metricMeta&&<Alert style={{marginBottom:16}} type="info" showIcon message={<>Showing the records behind <b>{metricMeta.label}</b>: {metricMeta.unit==='money'?money(t?.[metric]??0):t?.[metric]}</>} action={<Button size="small" onClick={()=>set({metric:''})}>Show all</Button>}/>}
   <Tabs activeKey={active} onChange={setSection} items={visibleSections.map((s:any)=>({key:s.key,label:<>{s.label} <Tag bordered={false}>{s.count}</Tag></>}))}/>
   {active&&<Table rowKey="id" loading={q.isLoading} dataSource={d?.rows[active]??[]} columns={COLUMNS[active]} scroll={{x:1000}} pagination={{defaultPageSize:25,hideOnSinglePage:true}}
    locale={{emptyText:<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No records for these filters"/>}}/>}
   {(d?.sections??[]).some((s:any)=>!s.visible)&&<Typography.Text type="secondary">Not in your role scope: {(d?.sections??[]).filter((s:any)=>!s.visible).map((s:any)=>s.label).join(', ')}.</Typography.Text>}
  </Card>
 </>}
 </Space>;
}

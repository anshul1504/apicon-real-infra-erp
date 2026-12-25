import {useEffect,useMemo,useState} from 'react';
import { Alert, App, Button, Card, DatePicker, Empty, Input, InputNumber, Modal, Select, Space, Tabs, Tag, Timeline, Tooltip, Typography } from 'antd';
import { Table } from '../../components/DataTable';
import {DeleteOutlined,DownloadOutlined,PlusOutlined,ReloadOutlined} from '@ant-design/icons';
import {useMutation,useQuery,useQueryClient} from '@tanstack/react-query';
import {Link,useNavigate,useParams,useSearchParams} from 'react-router-dom';
import dayjs,{type Dayjs} from 'dayjs';
import {api,errorText,newKey as key} from '../../lib/api';
import {useCtx,useRecordContext} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import RegisterOverview from '../../components/RegisterOverview';
import {money,compactMoney as cm} from '../purchaseReturns/shared';
const compactMoney=(v?:string|null)=>v==null?'—':Number(v)<0?`−${cm(String(-Number(v)))}`:cm(v);

async function saveCsv(path:string,name:string){const blob=await api<Blob>(path,{responseType:'blob'});const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
const qty=(v?:string|null,u?:string)=>v==null?'—':`${Number(v).toLocaleString('en-IN',{maximumFractionDigits:3})}${u?` ${u}`:''}`;
const varc=(v?:string|null)=>{if(v==null)return <span className="muted">—</span>;const x=Number(v);return <span style={{color:x>0?'#DC3545':x<0?'#367A3F':undefined,fontWeight:x?600:undefined}}>{x>0?'+':x<0?'−':''}{money(String(Math.abs(x)))}</span>;};
const STATUS_TAG:Record<string,[string,string]>={not_started:['default','Not started'],within:['green','Within estimate'],over:['red','Over estimate'],unplanned:['gold','Not in estimate']};
const EST_TAG:Record<string,string>={draft:'default',returned:'orange',in_review:'blue',approved:'green',superseded:'purple',rejected:'red',cancelled:'default'};
const label=(s:string)=>s.replace('_',' ').replace(/^./,c=>c.toUpperCase());

/** Usage bar: net consumed against estimate, red beyond 100 %. */
function Usage({pct}:{pct?:string|null}){
 if(pct==null)return <span className="muted">—</span>;const v=Number(pct);
 return <Tooltip title={`${v.toFixed(1)}% of estimate`}><div style={{display:'flex',alignItems:'center',gap:8,minWidth:120}}>
  <div style={{flex:1,height:6,borderRadius:3,background:'#E9EDF5',overflow:'hidden'}}><div style={{width:`${Math.min(v,100)}%`,height:'100%',background:v>100?'#DC3545':v>90?'#FFB539':'#367A3F'}}/></div>
  <span style={{fontSize:12,width:44,textAlign:'right'}}>{v.toFixed(0)}%</span></div></Tooltip>;
}

function ConsumptionTab({projectId}:{projectId:string}){
 const {message}=App.useApp();
 const [sp]=useSearchParams();const [estimate,setEstimate]=useState('');const [wbs,setWbs]=useState('');const [item,setItem]=useState('');const [range,setRange]=useState<[Dayjs|null,Dayjs|null]|null>(()=>sp.get('dateFrom')||sp.get('dateTo')?[sp.get('dateFrom')?dayjs(sp.get('dateFrom')):null,sp.get('dateTo')?dayjs(sp.get('dateTo')):null]:null);
 const params=new URLSearchParams({...estimate?{estimate}:{},...wbs?{wbs}:{},...item?{item}:{},
  ...range?.[0]?{dateFrom:range[0].format('YYYY-MM-DD')}:{},...range?.[1]?{dateTo:range[1].format('YYYY-MM-DD')}:{}}).toString();
 const q=useQuery({queryKey:['consumption',projectId,params],queryFn:()=>api<any>(`/projects/${projectId}/consumption?${params}`)});
 const meta=useQuery({queryKey:['material-estimates',projectId],queryFn:()=>api<any>(`/projects/${projectId}/material-estimates`)});
 const d=q.data;const t=d?.totals;
 const itemOpts=useMemo(()=>{const m=new Map<string,string>();(d?.rows??[]).forEach((r:any)=>m.set(r.itemId,`${r.itemCode} — ${r.item}`));(d?.items??[]).forEach((r:any)=>m.set(r.itemId,`${r.itemCode} — ${r.item}`));return [...m].map(([value,label])=>({value,label}));},[d]);
 return <Space direction="vertical" size="middle" style={{width:'100%'}}>
  {q.isError&&<Alert type="error" showIcon message={errorText(q.error)} action={<Button onClick={()=>q.refetch()}>Retry</Button>}/>}
  {d&&!d.estimate&&<Alert type="warning" showIcon message="No approved material estimate for this project yet" description="Actual consumption is shown, but variance needs an approved baseline. Prepare one in the Estimate revisions tab."/>}
  <RegisterOverview loading={q.isLoading} metrics={[
   {label:'Estimate baseline',value:d?.estimate?compactMoney(d.estimate.total):'—',hint:d?.estimate?`${d.estimate.documentNo} · rev ${d.estimate.revision}${d.estimate.status==='superseded'?' (superseded)':''}`:'Not approved yet',tone:'blue'},
   {label:'Actual cost',value:t?compactMoney(t.actualCost):'—',hint:t?`Issued ${compactMoney(t.issuedValue)} less returns ${compactMoney(t.returnedValue)}`:'',tone:'slate'},
   {label:'Consumption variance',value:t?compactMoney(t.consumptionVariance):'—',hint:t?`Started lines only · estimate ${cm(t.startedEstimate)}`:'',tone:t&&Number(t.consumptionVariance)>0?'amber':'green'},
   {label:'Price variance',value:t?compactMoney(t.priceVariance):'—',hint:t?`${t.over} over · ${t.unplanned} unplanned · ${t.notStarted} not started`:'',tone:t&&Number(t.priceVariance)>0?'amber':'green'},
  ]}/>
  <Card className="card register-card">
   <div className="register-filters">
    <Select aria-label="Estimate revision" value={estimate} onChange={setEstimate} style={{width:230}} options={[{value:'',label:'Estimate in force'},...(d?.revisions??[]).map((r:any)=>({value:r.id,label:r.label}))]}/>
    <Select showSearch allowClear aria-label="WBS" placeholder="All WBS" value={wbs||undefined} onChange={x=>setWbs(x||'')} style={{width:240}} optionFilterProp="label" options={(meta.data?.wbs??[]).map((w:any)=>({value:w.id,label:`${w.code} · ${w.name}`}))}/>
    <Select showSearch allowClear aria-label="Material" placeholder="All materials" value={item||undefined} onChange={x=>setItem(x||'')} style={{width:240}} optionFilterProp="label" options={itemOpts}/>
    <DatePicker.RangePicker aria-label="Period" value={range as any} onChange={x=>setRange(x as any)} format="DD MMM YYYY" allowEmpty={[true,true]} disabledDate={x=>x.isAfter(dayjs(),'day')}/>
    <Tooltip title="Refresh"><Button icon={<ReloadOutlined spin={q.isFetching}/>} onClick={()=>q.refetch()}/></Tooltip>
    {d?.permissions.export&&<Button icon={<DownloadOutlined/>} onClick={()=>saveCsv(`/projects/${projectId}/consumption/export?${params}`,`consumption-${d.project.code}-${dayjs().format('YYYY-MM-DD')}.csv`).catch(e=>message.error(errorText(e)))}>Export CSV</Button>}
   </div>
   <Table rowKey={(r:any)=>`${r.wbsId}:${r.itemId}`} loading={q.isLoading} dataSource={d?.rows??[]} scroll={{x:1500}} pagination={{defaultPageSize:25,hideOnSinglePage:true}}
    locale={{emptyText:<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No estimate lines or posted issues for these filters"/>}}
    summary={()=>t&&d.rows.length>0?<Table.Summary.Row style={{fontWeight:600}}><Table.Summary.Cell index={0} colSpan={2}>Total</Table.Summary.Cell>
     <Table.Summary.Cell index={2} align="right">{money(t.estAmount)}</Table.Summary.Cell><Table.Summary.Cell index={3}/><Table.Summary.Cell index={4}/>
     <Table.Summary.Cell index={5} align="right">{money(t.actualCost)}</Table.Summary.Cell><Table.Summary.Cell index={6} align="right">{varc(t.consumptionVariance)}</Table.Summary.Cell>
     <Table.Summary.Cell index={7} align="right">{varc(t.priceVariance)}</Table.Summary.Cell><Table.Summary.Cell index={8} align="right">{varc(t.totalVariance)}</Table.Summary.Cell><Table.Summary.Cell index={9} colSpan={2}/></Table.Summary.Row>:null}
    columns={[
    {title:'WBS',width:200,render:(_,r:any)=><div className="vd-name"><b>{r.wbsCode}</b><small>{r.wbs}</small></div>},
    {title:'Material',width:220,render:(_,r:any)=><div className="vd-name"><Link to={`/procurement/rate-history?item=${r.itemId}`}><b>{r.item}</b></Link><small>{r.itemCode}{r.norm?` · ${r.norm}`:''}</small></div>},
    {title:'Estimate',align:'right',render:(_,r:any)=><div className="vd-name"><b>{money(r.estAmount)}</b><small>{qty(r.estQty,r.uom)} @ {r.estRate!=null?money(r.estRate):'—'}</small></div>},
    {title:'Issued',align:'right',render:(_,r:any)=>Number(r.issuedQty)?qty(r.issuedQty,r.uom):<span className="muted">—</span>},
    {title:'Returned',align:'right',render:(_,r:any)=>Number(r.returnedQty)?qty(r.returnedQty,r.uom):<span className="muted">—</span>},
    {title:'Net consumed',align:'right',render:(_,r:any)=>r.status==='not_started'?<div className="vd-name"><span className="muted">—</span><small>Balance {qty(r.balanceQty,r.uom)}</small></div>:<div className="vd-name"><b>{money(r.actualCost)}</b><small>{qty(r.netQty,r.uom)}{r.actualRate!=null?` @ ${money(r.actualRate)}`:''}</small></div>},
    {title:<Tooltip title="(Actual qty − estimate qty) × estimate rate">Consumption var.</Tooltip>,align:'right',render:(_,r:any)=>varc(r.consumptionVariance)},
    {title:<Tooltip title="(Actual average rate − estimate rate) × actual qty">Price var.</Tooltip>,align:'right',render:(_,r:any)=>varc(r.priceVariance)},
    {title:'Total var.',align:'right',render:(_,r:any)=>varc(r.totalVariance)},
    {title:'Usage',width:160,render:(_,r:any)=><Usage pct={r.usagePct}/>},
    {title:'Status',width:140,render:(_,r:any)=><Tag color={STATUS_TAG[r.status][0]}>{STATUS_TAG[r.status][1]}</Tag>},
   ]}/>
   <Typography.Text type="secondary" style={{display:'block',marginTop:12}}>Consumption = posted issues to the WBS less posted returns, at the valuation posted with them. Inter-store transfers and stock in transit are never consumption.</Typography.Text>
  </Card>
  {d?.events&&<Card className="card" title="Issue & return trail" extra={<Typography.Text type="secondary">Latest {d.events.length} postings for this filter</Typography.Text>}>
   <Table rowKey={(r:any,i)=>`${r.at}:${i}`} size="small" dataSource={d.events} pagination={{defaultPageSize: 20,hideOnSinglePage:true}} scroll={{x:800}} columns={[
    {title:'Posted',render:(_,r:any)=>dayjs(r.at).format('DD MMM YYYY HH:mm')},
    {title:'Type',render:(_,r:any)=><Tag color={r.kind==='return'?'green':'blue'}>{r.kind==='return'?'Return':'Issue'}</Tag>},
    {title:'Document',render:(_,r:any)=><Link to={r.link}>{r.issueNo}</Link>},
    {title:'WBS',dataIndex:'wbsCode'},{title:'Material',dataIndex:'item'},
    {title:'Qty',align:'right',render:(_,r:any)=>qty(r.qty,r.uom)},{title:'Value',align:'right',render:(_,r:any)=>money(r.amount)},
   ]}/>
  </Card>}
  <Card className="card" title="Stock position by material" extra={<Typography.Text type="secondary">Base UOM · committed from released PO revisions</Typography.Text>}>
   <Table rowKey="itemId" size="small" loading={q.isLoading} dataSource={d?.items??[]} pagination={{defaultPageSize: 20,hideOnSinglePage:true}} scroll={{x:1100}}
    locale={{emptyText:<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No purchase, stock or issue for this project yet"/>}} columns={[
    {title:'Material',render:(_,r:any)=><div className="vd-name"><b>{r.item}</b><small>{r.itemCode} · {r.uom}</small></div>},
    {title:'Committed',align:'right',render:(_,r:any)=><div className="vd-name"><span>{qty(r.committed)}</span>{Number(r.committedValue)>0&&<small>{compactMoney(r.committedValue)}</small>}</div>},
    {title:'Received',align:'right',render:(_,r:any)=>qty(r.received)},
    {title:'Pending delivery',align:'right',render:(_,r:any)=>qty(r.pendingDelivery)},
    {title:'Transfers in / out',align:'right',render:(_,r:any)=>`${qty(r.transferredIn)} / ${qty(r.transferredOut)}`},
    {title:'In transit out',align:'right',render:(_,r:any)=>Number(r.inTransitOut)?<Tag color="gold">{qty(r.inTransitOut)}</Tag>:<span className="muted">—</span>},
    {title:'Consumed',align:'right',render:(_,r:any)=><b>{qty(r.consumed)}</b>},
    {title:'On hand',align:'right',render:(_,r:any)=>qty(r.onHand)},
   ]}/>
  </Card>
 </Space>;
}

function EstimatesTab({projectId}:{projectId:string}){
 const nav=useNavigate();const {message}=App.useApp();const qc=useQueryClient();
 const q=useQuery({queryKey:['material-estimates',projectId],queryFn:()=>api<any>(`/projects/${projectId}/material-estimates`)});
 const [basis,setBasis]=useState('');const [open,setOpen]=useState(false);
 const create=useMutation({mutationFn:()=>api<any>(`/projects/${projectId}/material-estimates`,{method:'POST',body:{basis},idempotencyKey:key()}),
  onSuccess:r=>{qc.invalidateQueries({queryKey:['material-estimates',projectId]});setOpen(false);nav(`/procurement/consumption/estimates/${r.id}`);},onError:e=>message.error(errorText(e))});
 const hasOpen=(q.data?.items??[]).some((e:any)=>['draft','returned','in_review'].includes(e.status));
 return <Card className="card register-card" title="Estimate revisions" extra={q.data?.permissions.create&&<Tooltip title={hasOpen?'Finish or cancel the open revision first':''}><Button type="primary" icon={<PlusOutlined/>} disabled={hasOpen} onClick={()=>setOpen(true)}>New revision</Button></Tooltip>}>
  {q.isError&&<Alert type="error" showIcon message={errorText(q.error)}/>}
  <Table rowKey="id" loading={q.isLoading} dataSource={q.data?.items??[]} pagination={false} scroll={{x:800}} onRow={(r:any)=>({onClick:()=>nav(`/procurement/consumption/estimates/${r.id}`),style:{cursor:'pointer'}})}
   locale={{emptyText:<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No material estimate yet — project controls prepare the WBS × material baseline and the project manager approves it"/>}} columns={[
   {title:'Revision',render:(_,r:any)=><div className="vd-name"><a><b>{r.documentNo}</b></a><small>Rev {r.revision} · {r.lines} line{r.lines===1?'':'s'}</small></div>},
   {title:'Status',render:(_,r:any)=><Tag color={EST_TAG[r.status]}>{r.status==='approved'?'Approved · in force':label(r.status)}</Tag>},
   {title:'Basis',dataIndex:'basis',ellipsis:true},
   {title:'Total',align:'right',render:(_,r:any)=><b>{money(r.total)}</b>},
   {title:'Approved',render:(_,r:any)=>r.approvedAt?dayjs(r.approvedAt).format('DD MMM YYYY'):<span className="muted">—</span>},
  ]}/>
  <Modal title="New estimate revision" open={open} onCancel={()=>setOpen(false)} onOk={()=>create.mutate()} okText="Create draft" confirmLoading={create.isPending} okButtonProps={{disabled:!basis.trim()}}>
   <Typography.Paragraph type="secondary">Lines are copied from the estimate in force. The approved revision stays frozen until this one is approved.</Typography.Paragraph>
   <Input.TextArea aria-label="Basis" rows={3} value={basis} onChange={e=>setBasis(e.target.value)} placeholder="Basis — e.g. GFC drawings rev B, BBS for piers P1–P6, design change DC-04" maxLength={1000}/>
  </Modal>
 </Card>;
}

export default function Consumption(){
 const {project,entity}=useCtx();const [sp,setSp]=useSearchParams();const tab=sp.get('tab')||'consumption';
 if(!entity||!project)return <Alert type="info" showIcon message="Select a company and project in the header to see consumption."/>;
 return <Space direction="vertical" size="middle" className="receiving-workspace">
  <PageHeader title="Material consumption & costing" docTitle="Consumption & Costing" sub={`${project.code} · ${project.name} · WBS usage against the approved estimate, split into consumption and price variance.`}
   crumbs={[{label:'Procurement'},{label:'Consumption & Costing'}]}/>
  <Tabs activeKey={tab} onChange={k=>setSp(k==='consumption'?{}:{tab:k})} items={[
   {key:'consumption',label:'Consumption vs estimate',children:<ConsumptionTab key={project.id} projectId={project.id}/>},
   {key:'estimates',label:'Estimate revisions',children:<EstimatesTab key={project.id} projectId={project.id}/>},
  ]}/>
 </Space>;
}

type Line={key:string;wbsId?:string;itemId?:string;qty?:number|null;rate?:number|null;norm?:string};

export function EstimateDetail(){
 const {id}=useParams();const {message,modal}=App.useApp();const qc=useQueryClient();
 const q=useQuery({queryKey:['material-estimate',id],queryFn:()=>api<any>(`/material-estimates/${id}`)});
 const d=q.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 const meta=useQuery({queryKey:['material-estimates',d?.projectId],enabled:!!d?.projectId,queryFn:()=>api<any>(`/projects/${d.projectId}/material-estimates`)});
 const items=useQuery({queryKey:['items'],enabled:!!d?.editable,queryFn:()=>api<any[]>('/items')});
 const [lines,setLines]=useState<Line[]>([]);const [basis,setBasis]=useState('');const [dirty,setDirty]=useState(false);
 useEffect(()=>{if(d&&!dirty){setBasis(d.basis);setLines(d.lines.map((l:any)=>({key:l.id,wbsId:l.wbsId,itemId:l.itemId,qty:Number(l.qty),rate:Number(l.rate),norm:l.norm})));}},[d,dirty]);
 const itemMap=useMemo(()=>Object.fromEntries((items.data??[]).map(i=>[i.id,i])),[items.data]);
 const edit=(k:string,patch:Partial<Line>)=>{setDirty(true);setLines(ls=>ls.map(l=>l.key===k?{...l,...patch}:l));};
 const total=lines.reduce((s,l)=>s+(l.qty??0)*(l.rate??0),0);
 const done=(r:any)=>{qc.setQueryData(['material-estimate',id],r);qc.invalidateQueries({queryKey:['material-estimates']});qc.invalidateQueries({queryKey:['consumption']});setDirty(false);};
 const save=useMutation({mutationFn:()=>api<any>(`/material-estimates/${id}`,{method:'PATCH',body:{expectedVersion:d.version,basis,
  lines:lines.filter(l=>l.wbsId&&l.itemId).map(l=>({wbsId:l.wbsId,itemId:l.itemId,qty:String(l.qty??0),rate:String(l.rate??0),norm:l.norm??''}))}}),onSuccess:r=>{done(r);message.success('Estimate saved');},onError:e=>message.error(errorText(e))});
 const act=useMutation({mutationFn:({action,note}:{action:string;note?:string})=>api<any>(`/material-estimates/${id}/transitions`,{method:'POST',body:{action,expectedVersion:d.version,note:note??''}}),
  onSuccess:r=>{done(r);message.success(`Estimate ${label(r.status)}`);},onError:e=>message.error(errorText(e))});
 const ask=(action:string)=>{let note='';modal.confirm({title:`${label(action)} ${d.documentNo}?`,content:<Input.TextArea rows={3} placeholder={action==='approve'?'Approval note (optional)':'Reason'} onChange={e=>{note=e.target.value;}}/>,
  okText:label(action),okButtonProps:{danger:['reject','cancel'].includes(action)},onOk:()=>act.mutateAsync({action,note})});};
 if(q.isError)return <Alert type="error" showIcon message={errorText(q.error)}/>;
 if(!d)return <Card loading className="card"/>;
 const wbsOpts=(meta.data?.wbs??[]).map((w:any)=>({value:w.id,label:`${w.code} · ${w.name}`}));
 const actions=<Space>{d.editable&&<Button disabled={!dirty} loading={save.isPending} onClick={()=>save.mutate()}>Save draft</Button>}
  {d.actions.map((a:string)=><Button key={a} type={['submit','approve'].includes(a)?'primary':'default'} danger={['reject','cancel'].includes(a)} disabled={a==='submit'&&dirty} loading={act.isPending}
   onClick={()=>a==='submit'?act.mutate({action:a}):ask(a)}>{label(a)}</Button>)}</Space>;
 return <Space direction="vertical" size="middle" className="receiving-workspace">
  <PageHeader title={`${d.documentNo} · Rev ${d.revision}`} docTitle={d.documentNo} sub={<Space size={8}><Tag color={EST_TAG[d.status]}>{d.status==='approved'?'Approved · in force':label(d.status)}</Tag><span>{d.project} · prepared by {d.createdBy} on {dayjs(d.createdAt).format('DD MMM YYYY')}</span></Space> as any}
   crumbs={[{label:'Procurement'},{label:'Consumption & Costing',to:'/procurement/consumption?tab=estimates'},{label:d.documentNo}]} actions={actions}/>
  {['approved','superseded'].includes(d.status)&&<Alert type={d.status==='approved'?'success':'info'} showIcon message={d.status==='approved'?`Frozen baseline approved ${dayjs(d.approvedAt).format('DD MMM YYYY HH:mm')}. Changes need a new revision.`:'Superseded by a later approved revision — kept unchanged for audit and historic variance.'}/>}
  <RegisterOverview metrics={[
   {label:'Estimate value',value:compactMoney(String(d.editable?total:d.total)),hint:'Qty × rate, INR before tax',tone:'blue'},
   {label:'Lines',value:String(lines.length),hint:`${new Set(lines.map(l=>l.wbsId)).size} WBS nodes`,tone:'slate'},
   {label:'Materials',value:String(new Set(lines.map(l=>l.itemId)).size),hint:'Quantities in item base UOM',tone:'green'},
  ]}/>
  <Card className="card" title="Basis">
   {d.editable?<Input.TextArea aria-label="Basis" rows={2} value={basis} maxLength={1000} onChange={e=>{setDirty(true);setBasis(e.target.value);}}/>:<Typography.Paragraph style={{margin:0}}>{d.basis||'—'}</Typography.Paragraph>}
  </Card>
  <Card className="card" title="WBS × material lines" extra={d.editable&&<Button icon={<PlusOutlined/>} onClick={()=>{setDirty(true);setLines(ls=>[...ls,{key:key(),qty:null,rate:null,norm:''}]);}}>Add line</Button>}>
   <Table rowKey="key" size="small" dataSource={lines} pagination={false} scroll={{x:1350}} locale={{emptyText:<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="Add WBS material lines"/>}}
    columns={d.editable?[
    {title:'WBS',width:230,render:(_,l:Line)=><Select showSearch aria-label="WBS" value={l.wbsId} onChange={v=>edit(l.key,{wbsId:v})} options={wbsOpts} optionFilterProp="label" style={{width:'100%'}} placeholder="WBS node"/>},
    {title:'Material',width:250,render:(_,l:Line)=><Select showSearch aria-label="Material" value={l.itemId} onChange={v=>edit(l.key,{itemId:v})} optionFilterProp="label" style={{width:'100%'}} placeholder="Material"
      options={(items.data??[]).filter(i=>i.is_active||i.id===l.itemId).map(i=>({value:i.id,label:`${i.code} — ${i.name}`}))}/>},
    {title:'Qty (base UOM)',width:190,render:(_,l:Line)=><InputNumber aria-label="Quantity" min={0} value={l.qty} onChange={v=>edit(l.key,{qty:v})} style={{width:'100%'}} suffix={itemMap[l.itemId??'']?.baseUom?.code}/>},
    {title:'Rate (₹ / base UOM)',width:170,render:(_,l:Line)=><InputNumber aria-label="Rate" min={0} value={l.rate} onChange={v=>edit(l.key,{rate:v})} style={{width:'100%'}}/>},
    {title:'Amount',align:'right',width:130,render:(_,l:Line)=>money(String((l.qty??0)*(l.rate??0)))},
    {title:'Norm / reference',render:(_,l:Line)=><Input aria-label="Norm" value={l.norm} maxLength={300} onChange={e=>edit(l.key,{norm:e.target.value})} placeholder="e.g. 110 kg/m³ per BBS"/>},
    {title:'',width:48,render:(_,l:Line)=><Button type="text" danger aria-label="Remove line" icon={<DeleteOutlined/>} onClick={()=>{setDirty(true);setLines(ls=>ls.filter(x=>x.key!==l.key));}}/>},
   ]:[
    {title:'WBS',render:(_,l:any)=>{const r=d.lines.find((x:any)=>x.id===l.key);return <div className="vd-name"><b>{r.wbsCode}</b><small>{r.wbs}</small></div>;}},
    {title:'Material',render:(_,l:any)=>{const r=d.lines.find((x:any)=>x.id===l.key);return <div className="vd-name"><b>{r.item}</b><small>{r.itemCode}</small></div>;}},
    {title:'Qty',align:'right',render:(_,l:any)=>{const r=d.lines.find((x:any)=>x.id===l.key);return qty(r.qty,r.uom);}},
    {title:'Rate',align:'right',render:(_,l:any)=>money(d.lines.find((x:any)=>x.id===l.key).rate)},
    {title:'Amount',align:'right',render:(_,l:any)=><b>{money(d.lines.find((x:any)=>x.id===l.key).amount)}</b>},
    {title:'Norm / reference',render:(_,l:any)=>d.lines.find((x:any)=>x.id===l.key).norm||<span className="muted">—</span>},
   ]}/>
  </Card>
  {d.history?.length>0&&<Card className="card" title="Approval trail">
   <Timeline items={d.history.flatMap((h:any)=>[{color:'blue',children:<div><b>Submitted</b> · {h.submittedBy} <small className="muted">{dayjs(h.submittedAt).format('DD MMM YYYY HH:mm')}</small></div>},
    ...h.tasks.map((t:any)=>({color:t.status==='approved'?'green':t.status==='pending'?'gray':'red',children:<div><b>{t.stage}</b> · {t.decidedBy?`${label(t.status)} by ${t.decidedBy}`:`Awaiting ${t.roles.join(', ').replaceAll('_',' ').toLowerCase()}`} <small className="muted">{t.decidedAt?dayjs(t.decidedAt).format('DD MMM YYYY HH:mm'):''}</small>{t.note&&<div className="muted">{t.note}</div>}</div>}))])}/>
  </Card>}
 </Space>;
}

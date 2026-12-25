import {useMemo,useState} from 'react';
import { Alert, App, Button, Card, DatePicker, Empty, Input, Select, Space, Tabs, Tag, Tooltip, Typography } from 'antd';
import { Table } from '../../components/DataTable';
import {DownloadOutlined,ReloadOutlined} from '@ant-design/icons';
import {useQuery} from '@tanstack/react-query';
import {Link,useSearchParams} from 'react-router-dom';
import dayjs,{type Dayjs} from 'dayjs';
import {api,errorText} from '../../lib/api';
import {useCtx} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import RegisterOverview,{searchRows} from '../../components/RegisterOverview';
import {money,compactMoney} from '../purchaseReturns/shared';

async function saveCsv(path:string,name:string){const blob=await api<Blob>(path,{responseType:'blob'});const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
const n=(v?:string|null)=>v==null?'—':Number(v).toLocaleString('en-IN',{maximumFractionDigits:3});
/** Movement cell: blank for zero, signed and coloured otherwise. */
const Qty=({v}:{v?:string|null})=>{const x=Number(v??0);if(!x)return <span className="muted">·</span>;return <span style={{color:x<0?'#DC3545':'#367A3F'}}>{x>0?'+':''}{n(v)}</span>;};
const EX_COLOR:Record<string,string>={qc_rejected:'red',qc_hold:'gold',transit_loss:'volcano',adjustment:'blue',conversion_changed:'purple'};
const MOVE_COLOR:Record<string,string>={purchase:'green',supplier_return:'volcano',transfer_in:'geekblue',transfer_out:'purple',issue:'orange',issue_return:'cyan',adjustment:'default'};
const MOVES:[string,string][]=[['purchase','Purchases'],['supplier_return','To supplier'],['transfer_in','Transfer in'],['transfer_out','Transfer out'],['issue','Issued'],['issue_return','Site return'],['adjustment','Adjust']];

export default function MaterialReport(){
 const {entity}=useCtx();const {message}=App.useApp();const [sp,setSp]=useSearchParams();
 const item=sp.get('item')||'';const tab=sp.get('tab')||'summary';
 const [group,setGroup]=useState('');const [project,setProject]=useState('');const [sites,setSites]=useState<string[]>([]);
 const [range,setRange]=useState<[Dayjs|null,Dayjs|null]|null>([dayjs().startOf('month'),dayjs()]);const [text,setText]=useState('');
 const params=new URLSearchParams({...entity?{entity:entity.id}:{},...item?{item}:{},...group?{group}:{},...project?{project}:{},...sites.length?{sites:sites.join(',')}:{},
  ...range?.[0]?{dateFrom:range[0].format('YYYY-MM-DD')}:{},...range?.[1]?{dateTo:range[1].format('YYYY-MM-DD')}:{}}).toString();
 const q=useQuery({queryKey:['material-report',params],enabled:!!entity,queryFn:()=>api<any>(`/material-report?${params}`)});
 const d=q.data;const v=d?.totals.value;
 const set=(patch:Record<string,string>)=>{const x=new URLSearchParams(sp);Object.entries(patch).forEach(([k,val])=>val?x.set(k,val):x.delete(k));setSp(x);};
 const rows=useMemo(()=>searchRows(d?.rows??[],text),[d,text]);
 const unbalanced=(d?.rows??[]).filter((r:any)=>!r.balanced).length;
 if(!entity)return <Alert type="info" showIcon message="Select a company in the header to see material reports."/>;
 const items=(d?.options.items??[]).filter((o:any)=>!group||o.groupId===group);
 return <Space direction="vertical" size="middle" className="receiving-workspace">
 <PageHeader title={d?.item?d.item.name:'Material-wise report'} docTitle="Material-wise report"
  sub={d?.item?`${d.item.code} · base UOM ${d.item.baseUom} · purchases, transfers, issues and returns by site`:`${entity.name} · purchases, returns, transfers, issues and available stock per material and site, in base UOM.`}
  crumbs={[{label:'Procurement'},{label:'Material-wise Report',to:item?'/procurement/material-report':undefined},...d?.item?[{label:d.item.code}]:[]]}
  actions={d?.permissions.export&&<Button icon={<DownloadOutlined/>} onClick={()=>saveCsv(`/material-report/export?${params}`,`material-report-${dayjs().format('YYYY-MM-DD')}.csv`).catch(e=>message.error(errorText(e)))}>Export CSV</Button>}/>
 {q.isError&&<Alert type="error" showIcon message={errorText(q.error)} action={<Button onClick={()=>q.refetch()}>Retry</Button>}/>}
 <RegisterOverview loading={q.isLoading} metrics={[
  {label:'Purchased in period',value:compactMoney(v?.purchaseValue??0),hint:'Posted GRNs at receipt cost',tone:'green'},
  {label:'Issued to work',value:compactMoney(v?.issueValue??0),hint:'Posted issues at moving average',tone:'amber'},
  {label:'Closing stock value',value:compactMoney(v?.closingValue??0),hint:`${(d?.rows??[]).length} material-site rows`,tone:'blue'},
  {label:'Exceptions',value:d?.exceptions.length??0,hint:unbalanced?`${unbalanced} unbalanced row(s)`:'QC, transit loss, adjustments, UOM',tone:'slate',onClick:()=>set({tab:'exceptions'})},
 ]}/>
 <Card className="card register-card">
  <div className="register-filters">
   <Input.Search allowClear placeholder="Search material…" aria-label="Search materials" value={text} onChange={e=>setText(e.target.value)} style={{width:200}}/>
   <Select aria-label="Item group" value={group} onChange={g=>{setGroup(g);set({item:''});}} style={{width:170}} options={[{value:'',label:'All item groups'},...(d?.options.groups??[])]}/>
   <Select showSearch allowClear aria-label="Material" placeholder="All materials" value={item||undefined} onChange={x=>set({item:x||'',tab:x?'movements':''})} style={{width:240}} optionFilterProp="label" options={items}/>
   <Select aria-label="Project" value={project} onChange={x=>{setProject(x);setSites([]);}} style={{width:170}} options={[{value:'',label:'All projects in scope'},...entity.projects.map(p=>({value:p.id,label:`${p.code} · ${p.name}`}))]}/>
   <Select mode="multiple" allowClear maxTagCount="responsive" aria-label="Sites" placeholder="All sites" value={sites} onChange={setSites} style={{width:200}} options={d?.options.sites??[]}/>
   <DatePicker.RangePicker aria-label="Period" value={range as any} onChange={x=>setRange(x as any)} format="DD MMM YYYY" allowEmpty={[true,true]} disabledDate={c=>c.isAfter(dayjs(),'day')}/>
   <Tooltip title="Refresh"><Button icon={<ReloadOutlined spin={q.isFetching}/>} onClick={()=>q.refetch()}/></Tooltip>
  </div>
  <Tabs activeKey={tab==='movements'&&!item?'summary':tab} onChange={k=>set({tab:k==='summary'?'':k})} items={[
   {key:'summary',label:<>Stock movement <Tag bordered={false}>{rows.length}</Tag></>},
   ...item?[{key:'movements',label:<>Movement ledger <Tag bordered={false}>{d?.movements?.length??0}</Tag></>}]:[],
   {key:'exceptions',label:<>Exceptions <Tag bordered={false} color={d?.exceptions.length?'red':undefined}>{d?.exceptions.length??0}</Tag></>},
  ]}/>
  {(tab==='summary'||(tab==='movements'&&!item))&&<Table rowKey="key" size="middle" loading={q.isLoading} dataSource={rows} scroll={{x:1500}} pagination={{defaultPageSize:50,hideOnSinglePage:true}}
   onRow={(r:any)=>({onClick:()=>set({item:r.itemId,tab:'movements'}),style:{cursor:'pointer'}})}
   locale={{emptyText:<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No posted stock in your scope for these filters"/>}}
   summary={()=>d?.totals.units.length?<Table.Summary fixed>{d.totals.units.map((u:any)=><Table.Summary.Row key={u.uom} className="summary-row">
    <Table.Summary.Cell index={0} colSpan={2}><b>Total · {u.uom}</b></Table.Summary.Cell>
    <Table.Summary.Cell index={2} align="right">{n(u.opening)}</Table.Summary.Cell>
    {MOVES.map(([k],i)=><Table.Summary.Cell key={k} index={3+i} align="right"><Qty v={u[k]}/></Table.Summary.Cell>)}
    <Table.Summary.Cell index={10} align="right"><b>{n(u.closing)}</b></Table.Summary.Cell>
    <Table.Summary.Cell index={11} align="right">{n(u.available)}</Table.Summary.Cell>
    <Table.Summary.Cell index={12} align="right">{Number(u.inTransitOut)?n(u.inTransitOut):'—'}</Table.Summary.Cell>
   </Table.Summary.Row>)}</Table.Summary>:null}
   columns={[
    {title:'Material',fixed:'left',width:230,render:(_,r:any)=><div className="vd-name"><a><b>{r.item}</b></a><small>{r.itemCode} · {r.group} · {r.uom}</small></div>},
    {title:'Site',width:150,render:(_,r:any)=><div className="vd-name"><span>{r.project} · {r.site}</span><small>{r.siteName}</small></div>},
    {title:'Opening',align:'right',render:(_,r:any)=>n(r.opening)},
    ...MOVES.map(([k,label])=>({title:label,align:'right' as const,render:(_:any,r:any)=><Qty v={r[k]}/>})),
    {title:'Closing',align:'right',render:(_,r:any)=><Tooltip title={`Accepted ${n(r.conditions.accepted)} · Quarantine ${n(r.conditions.quarantine)} · Hold ${n(r.conditions.hold)} · Rejected ${n(r.conditions.rejected)}`}>
     <div className="vd-name"><b>{n(r.closing)}</b>{!r.balanced&&<Tag color="red">Unbalanced</Tag>}{Number(r.conditions.rejected)+Number(r.conditions.hold)+Number(r.conditions.quarantine)>0&&<small>{n(r.conditions.accepted)} usable</small>}</div></Tooltip>},
    {title:'Available',align:'right',render:(_,r:any)=>r.available==null?<Tooltip title="Reservations are live; shown only for periods ending today">—</Tooltip>:<div className="vd-name"><span>{n(r.available)}</span>{Number(r.reserved)>0&&<small>{n(r.reserved)} reserved</small>}</div>},
    {title:'In transit',align:'right',render:(_,r:any)=>Number(r.inTransitOut)?<Tag color="geekblue">{n(r.inTransitOut)}</Tag>:'—'},
   ]}/>}
  {tab==='movements'&&item&&<Table rowKey="sourceKey" size="middle" loading={q.isLoading} dataSource={d?.movements??[]} scroll={{x:1100}} pagination={{defaultPageSize:50,hideOnSinglePage:true}}
   locale={{emptyText:<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No posted movements in this period"/>}} columns={[
    {title:'Date',width:150,render:(_,r:any)=>dayjs(r.at).format('DD MMM YYYY, HH:mm')},
    {title:'Movement',width:170,render:(_,r:any)=><Tag color={MOVE_COLOR[r.category]}>{r.label}</Tag>},
    {title:'Document',render:(_,r:any)=><div className="vd-name">{r.link?<Link to={r.link}><b>{r.documentNo}</b></Link>:<b>{r.documentNo}</b>}<small>{r.site} · lot {r.lotNo} · batch {r.batch}</small></div>},
    {title:'Condition',render:(_,r:any)=><span style={{textTransform:'capitalize'}}>{r.condition}</span>},
    {title:'Qty',align:'right',render:(_,r:any)=><><Qty v={r.qty}/> {r.uom}</>},
    {title:'Unit cost',align:'right',render:(_,r:any)=>money(r.unitCost)},
    {title:'Value',align:'right',render:(_,r:any)=>money(r.value)},
   ]}/>}
  {tab==='exceptions'&&<Table rowKey={(r:any)=>`${r.type}:${r.documentNo}:${r.date}:${r.qty}`} size="middle" loading={q.isLoading} dataSource={d?.exceptions??[]} scroll={{x:1200}} pagination={{defaultPageSize:25,hideOnSinglePage:true}}
   locale={{emptyText:<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No exceptions for these filters"/>}} columns={[
    {title:'Exception',width:200,render:(_,r:any)=><Tag color={EX_COLOR[r.type]}>{r.label}</Tag>},
    {title:'Material',width:220,render:(_,r:any)=><div className="vd-name"><b>{r.item}</b>{r.site&&r.site!=='—'&&<small>Site {r.site}</small>}</div>},
    {title:'Qty',align:'right',width:110,render:(_,r:any)=><span style={{whiteSpace:'nowrap'}}>{n(r.qty)} {r.uom}</span>},
    {title:'Document',width:210,render:(_,r:any)=><span style={{whiteSpace:'nowrap'}}>{r.link?<Link to={r.link}><b>{r.documentNo}</b></Link>:r.documentNo}</span>},
    {title:'Detail',dataIndex:'note'},
    {title:'Date',width:130,render:(_,r:any)=>dayjs(r.date).format('DD MMM YYYY')},
   ]}/>}
  <Typography.Text type="secondary" style={{display:'block',marginTop:12}}>Posted movements only (drafts and reservations never count) · base UOM; purchases in another UOM use the conversion frozen on each GRN · internal transfers are kept apart from purchases and consumption.</Typography.Text>
 </Card>
 </Space>;
}

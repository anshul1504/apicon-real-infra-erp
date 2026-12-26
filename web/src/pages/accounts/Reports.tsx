import {Fragment,useEffect,useState} from 'react';
import type {ReactNode} from 'react';
import dayjs from 'dayjs';
import { Alert, App, Button, Card, DatePicker, Descriptions, Empty, Form, Input, InputNumber, Modal, Select, Space, Tabs, Tag, Timeline, Tooltip, Typography, Upload } from 'antd';
import { Table } from '../../components/DataTable';
import {CheckCircleOutlined,DeleteOutlined,DownloadOutlined,EditOutlined,FileExcelOutlined,MinusCircleOutlined,PlusOutlined,SafetyCertificateOutlined,SyncOutlined,UploadOutlined,WarningOutlined} from '@ant-design/icons';
import {Link,useNavigate,useParams,useSearchParams} from 'react-router-dom';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {api,errorText,newKey} from '../../lib/api';
import {useCtx} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import RegisterOverview,{RegisterToolbar} from '../../components/RegisterOverview';
import {downloadCsv} from '../contracts/WorkOrders';
import {label,day,dt,tag,opt,qsOf,Loading,Actions} from '../hr/Hr';

const CRUMB={label:'Accounts & Tally',to:'/accounts'};
const money=(v:any)=>v===null||v===undefined||v===''?'—':Number(v).toLocaleString('en-IN',{minimumFractionDigits:2,maximumFractionDigits:2});
const amt=(v:any)=>Number(v)?money(v):<span className="muted">—</span>;
const neg=(v:any)=>Number(v)<0?<span className="text-danger">({money(Math.abs(Number(v)))})</span>:money(v);
const useEntity=()=>{const {entity}=useCtx();return entity?.id;};
const fyStart=()=>{const t=dayjs();return (t.month()>=3?t:t.subtract(1,'year')).month(3).date(1).format('YYYY-MM-DD');};
const TODAY=()=>dayjs().format('YYYY-MM-DD');
function Shell({title,sub,actions,children,crumb}:{title:string;sub:ReactNode;actions?:ReactNode;children:ReactNode;crumb?:string}){
 return <Space direction="vertical" className="full-width"><PageHeader title={title} sub={sub} crumbs={[CRUMB,{label:crumb??title}]} actions={actions}/>{children}</Space>;
}
function History({items=[]}:{items?:any[]}){return items.length?<Timeline items={items.map((h:any)=>({children:<span><b>{label(h.action)}</b> · {h.by??'System'} · {dt(h.at)}{h.note&&<div className="muted">{h.note}</div>}</span>}))}/>:<Empty description="No activity yet"/>;}
function Range({from,to,setFrom,setTo,extra}:{from:string;to:string;setFrom:(v:string)=>void;setTo:(v:string)=>void;extra?:ReactNode}){
 return <Card className="card"><Space wrap><span>From</span><DatePicker value={dayjs(from)} format="DD MMM YYYY" allowClear={false} onChange={d=>d&&setFrom(d.format('YYYY-MM-DD'))}/><span>To</span>
  <DatePicker value={dayjs(to)} format="DD MMM YYYY" allowClear={false} disabledDate={c=>c.isAfter(dayjs(),'day')} onChange={d=>d&&setTo(d.format('YYYY-MM-DD'))}/>{extra}</Space></Card>;
}
function Sign({kind,entity,start,end,project}:{kind:string;entity?:string;start:string;end:string;project?:string}){
 const nav=useNavigate(),{message}=App.useApp(),[key]=useState(newKey),[busy,setBusy]=useState(false);
 return <Button icon={<SafetyCertificateOutlined/>} loading={busy} onClick={async()=>{setBusy(true);try{const x=await api('/financial-statements',{method:'POST',idempotencyKey:key,body:{entityId:entity,kind,periodStart:start,periodEnd:end,projectId:project||null}});nav(`/accounts/statements/${x.id}`);}catch(e){message.error(errorText(e));}finally{setBusy(false);}}}>Prepare signed snapshot</Button>;
}
function Csv({path,name}:{path:string;name:string}){const {message}=App.useApp();return <Button icon={<DownloadOutlined/>} onClick={()=>downloadCsv(path,name).catch(e=>message.error(errorText(e)))}>CSV</Button>;}
function useFind<T>(rows:T[]):[T[],string,(v:string)=>void]{const [t,setT]=useState('');const k=t.trim().toLowerCase();return [k?rows.filter(r=>JSON.stringify(r).toLowerCase().includes(k)):rows,t,setT];}
function useProjects(_entity?:string){const {entity}=useCtx();return {data:{projects:entity?.projects??[]}};}

// ---- AC-07 P&L ------------------------------------------------------------------------------------------------------------
function PnlBody({d,cmp}:{d:any;cmp?:any}){
 const c=(k:string)=>cmp?.lines?.find((l:any)=>l.line===k)?.amount;
 const sec=(nature:string)=>d.lines.filter((l:any)=>l.nature===nature&&l.line!=='tax_expense');
 const Row=({l}:{l:any})=><><tr className="fs-line"><td>{l.label}</td><td className="num">{neg(l.amount)}</td>{cmp&&<td className="num muted">{neg(c(l.line))}</td>}</tr>
  {l.accounts.map((a:any)=><tr key={a.code} className="fs-acct"><td>{a.accountId?<Link to={`/accounts/ledger/${a.accountId}?from=${d.from}&to=${d.to}`}>{a.code} · {a.name}</Link>:a.name}</td><td className="num">{money(a.amount)}</td>{cmp&&<td/>}</tr>)}</>;
 return <table className="fs-table"><thead><tr><th>Particulars</th><th className="num">{day(d.from)} – {day(d.to)}</th>{cmp&&<th className="num">{day(cmp.from)} – {day(cmp.to)}</th>}</tr></thead><tbody>
  <tr className="fs-head"><td colSpan={cmp?3:2}>I. Income</td></tr>{sec('income').map((l:any)=><Row key={l.line} l={l}/>)}
  <tr className="fs-total"><td>Total income</td><td className="num">{money(d.income)}</td>{cmp&&<td className="num">{money(cmp.income)}</td>}</tr>
  <tr className="fs-head"><td colSpan={cmp?3:2}>II. Expenses</td></tr>{sec('expense').map((l:any)=><Row key={l.line} l={l}/>)}
  <tr className="fs-total"><td>Total expenses</td><td className="num">{money(d.expenses)}</td>{cmp&&<td className="num">{money(cmp.expenses)}</td>}</tr>
  <tr className="fs-total"><td>Profit / (loss) before tax</td><td className="num">{neg(d.profitBeforeTax)}</td>{cmp&&<td className="num">{neg(cmp.profitBeforeTax)}</td>}</tr>
  <Row l={d.lines.find((l:any)=>l.line==='tax_expense')}/>
  <tr className="fs-grand"><td>Profit / (loss) for the period</td><td className="num">{neg(d.profit)}</td>{cmp&&<td className="num">{neg(cmp.profit)}</td>}</tr></tbody></table>;
}
export function ProfitLoss(){
 const [sp]=useSearchParams(),entity=useEntity(),[from,setFrom]=useState(fyStart()),[to,setTo]=useState(TODAY()),[project,setProject]=useState<string|undefined>(sp.get('project')??undefined),[compare,setCompare]=useState(false);
 const pf=dayjs(from).subtract(1,'year').format('YYYY-MM-DD'),pt=dayjs(to).subtract(1,'year').format('YYYY-MM-DD');
 const qs=qsOf({entity,from,to,project,compareFrom:compare?pf:'',compareTo:compare?pt:''}),r=useQuery({queryKey:['pnl',qs],queryFn:()=>api(`/reports/pnl?${qs}`)}),d=r.data,pr=useProjects(entity);
 return <Shell title="Profit & Loss" crumb="Profit & Loss" sub="Statement of profit and loss (Schedule III) from posted vouchers — the same basis as the trial balance. Click an account to drill to its ledger and vouchers."
  actions={<Space>{d&&<Sign kind="pnl" entity={d.entity.id} start={from} end={to} project={project}/>}<Csv path={`/reports/pnl?${qs}&export=csv`} name="profit-loss.csv"/></Space>}>
  <Range from={from} to={to} setFrom={setFrom} setTo={setTo} extra={<><Select allowClear placeholder="All projects" style={{width:220}} value={project} onChange={setProject} options={(pr.data?.projects??[]).map((p:any)=>({value:p.id,label:`${p.code} · ${p.name}`}))}/>
   <Button type={compare?'primary':'default'} onClick={()=>setCompare(!compare)}>Compare previous year</Button></>}/>
  {!d?<Loading r={r} what="P&L"/>:<>
   <Alert type={d.reconciled?'success':'error'} showIcon message={d.reconciled?`Reconciles to the trial balance (income − expense ₹${money(d.trialBalanceProfit)})`:`Does not reconcile: trial balance ₹${money(d.trialBalanceProfit)} vs P&L ₹${money(d.profit)}`} description={d.basis}/>
   {d.unclassified.length>0&&<Alert type="warning" showIcon message={`${d.unclassified.length} account(s) have no P&L line — map their group in Ledgers & Groups`} description={d.unclassified.map((u:any)=>`${u.code} ${u.name}`).join(', ')}/>}
   <RegisterOverview metrics={[{label:'Income',value:`₹${money(d.income)}`,hint:'revenue + other income',tone:'green'},{label:'Expenses',value:`₹${money(d.expenses)}`,hint:'before tax'},{label:'Profit before tax',value:`₹${money(d.profitBeforeTax)}`,hint:Number(d.income)?`${(Number(d.profitBeforeTax)*100/Number(d.income)).toFixed(1)} % margin`:'—',tone:Number(d.profitBeforeTax)>=0?'blue':'amber'},{label:'Net profit',value:`₹${money(d.profit)}`,hint:'after tax'}]}/>
   <Card className="card"><PnlBody d={d} cmp={d.compare}/></Card></>}
 </Shell>;
}

// ---- ⭐ project-wise P&L -----------------------------------------------------------------------------------------------------
export function ProjectPnl(){
 const entity=useEntity(),nav=useNavigate(),[from,setFrom]=useState(fyStart()),[to,setTo]=useState(TODAY());
 const qs=qsOf({entity,from,to}),r=useQuery({queryKey:['project-pnl',qs],queryFn:()=>api(`/reports/project-pnl?${qs}`)}),d=r.data;
 const cols=[{title:'Project',render:(_:any,x:any)=><div className="vd-name">{x.projectId?<a onClick={()=>nav(`/accounts/pnl?project=${x.projectId}`)}>{x.project}</a>:<b>{x.project}</b>}<small>{x.name}</small></div>,fixed:'left' as const},
  ...['revenue','materials','subcontract','employee','finance','depreciation','other'].map(c=>({title:label(c),dataIndex:c,align:'right' as const,render:amt})),
  {title:'Total cost',dataIndex:'cost',align:'right' as const,render:money},{title:'Profit',dataIndex:'profit',align:'right' as const,render:(v:any)=><b>{neg(v)}</b>},{title:'Margin',dataIndex:'marginPct',align:'right' as const,render:(v:any)=>v===null?'—':<Tag color={Number(v)<0?'red':Number(v)<8?'gold':'green'}>{Number(v).toFixed(1)} %</Tag>}];
 return <Shell title="Project-wise P&L" crumb="Project P&L" sub="Revenue certified by the client and every posted cost by project (cost centre) — material, sub-contract, labour / staff, plant, finance and overheads. Head-office lines stay unallocated."
  actions={<Space>{d&&<Sign kind="project_pnl" entity={d.entity.id} start={from} end={to}/>}<Csv path={`/reports/project-pnl?${qs}&export=csv`} name="project-pnl.csv"/></Space>}>
  <Range from={from} to={to} setFrom={setFrom} setTo={setTo}/>
  {!d?<Loading r={r} what="project P&L"/>:<><RegisterOverview metrics={[{label:'Revenue',value:`₹${money(d.totals.revenue)}`,hint:`${d.rows.filter((x:any)=>x.projectId).length} project(s)`,tone:'green'},{label:'Cost',value:`₹${money(d.totals.cost)}`,hint:'all posted costs'},
   {label:'Profit',value:`₹${money(d.totals.profit)}`,hint:'incl. head office',tone:Number(d.totals.profit)>=0?'blue':'amber'},{label:'Loss-making projects',value:d.rows.filter((x:any)=>x.projectId&&Number(x.profit)<0).length,hint:'margin below zero',tone:d.rows.some((x:any)=>x.projectId&&Number(x.profit)<0)?'amber':'slate'}]}/>
   <Card className="card"><Table rowKey={(x:any)=>x.projectId??'ho'} pagination={false} dataSource={d.rows} scroll={{x:1300}} columns={cols}
    summary={()=><Table.Summary.Row><Table.Summary.Cell index={0}><b>Total</b></Table.Summary.Cell>{['revenue','materials','subcontract','employee','finance','depreciation','other','cost','profit'].map((c,i)=><Table.Summary.Cell key={c} index={i+1} align="right"><b>{money(d.totals[c])}</b></Table.Summary.Cell>)}<Table.Summary.Cell index={10}/></Table.Summary.Row>}/></Card></>}
 </Shell>;
}

// ---- AC-09 balance sheet --------------------------------------------------------------------------------------------------
export function BalanceSheet(){
 const entity=useEntity(),[on,setOn]=useState(TODAY()),[compare,setCompare]=useState(false);
 const prev=dayjs(fyStart()).subtract(1,'day').format('YYYY-MM-DD');
 const qs=qsOf({entity,asOf:on,compareAsOf:compare?prev:''}),r=useQuery({queryKey:['bs',qs],queryFn:()=>api(`/reports/balance-sheet?${qs}`)}),d=r.data;
 const cmpLine=(sec:string,line:string)=>d?.compare?.sections?.find((s:any)=>s.key===sec)?.lines?.find((l:any)=>l.line===line)?.amount;
 const block=(keys:string[],title:string,total:string,ctotal?:string)=><><tr className="fs-head"><td colSpan={d.compare?3:2}>{title}</td></tr>
  {d.sections.filter((s:any)=>keys.includes(s.key)).map((s:any)=><Fragment key={s.key}>{<tr key={s.key} className="fs-sub"><td>{s.label}</td><td className="num">{money(s.total)}</td>{d.compare&&<td className="num muted">{money(d.compare.sections.find((x:any)=>x.key===s.key)?.total)}</td>}</tr>}
   {s.lines.filter((l:any)=>Number(l.amount)||l.accounts.length).map((l:any)=><Fragment key={l.line}><tr key={l.line} className="fs-line"><td>{l.label}</td><td className="num">{neg(l.amount)}</td>{d.compare&&<td className="num muted">{neg(cmpLine(s.key,l.line))}</td>}</tr>
    {l.accounts.map((a:any)=><tr key={a.code+a.name} className="fs-acct"><td>{a.accountId?<Link to={`/accounts/ledger/${a.accountId}`}>{a.code} · {a.name}</Link>:a.name}</td><td className="num">{neg(a.amount)}</td>{d.compare&&<td/>}</tr>)}</Fragment>)}</Fragment>)}
  <tr className="fs-grand"><td>Total</td><td className="num">{money(total)}</td>{d.compare&&<td className="num">{money(ctotal)}</td>}</tr></>;
 return <Shell title="Balance Sheet" crumb="Balance Sheet" sub="Schedule III (Division I) vertical balance sheet as on a date. Earlier years' profit sits in reserves & surplus; this year's profit is shown separately. An account without a statement line blocks signing."
  actions={<Space>{d&&<Sign kind="bs" entity={d.entity.id} start={d.fyStart} end={on}/>}<Csv path={`/reports/balance-sheet?${qs}&export=csv`} name="balance-sheet.csv"/></Space>}>
  <Card className="card"><Space wrap><span>As on</span><DatePicker value={dayjs(on)} format="DD MMM YYYY" allowClear={false} disabledDate={c=>c.isAfter(dayjs(),'day')} onChange={x=>x&&setOn(x.format('YYYY-MM-DD'))}/>
   <Button type={compare?'primary':'default'} onClick={()=>setCompare(!compare)}>Compare with previous year-end</Button></Space></Card>
  {!d?<Loading r={r} what="balance sheet"/>:<>
   <Alert type={d.balanced?'success':'error'} showIcon message={d.balanced?'Assets = Equity + Liabilities':`Out of balance by ₹${money(d.difference)}`} description={d.basis}/>
   {d.unclassified.length>0&&<Alert type="error" showIcon message={`${d.unclassified.length} account(s) with a balance have no balance-sheet line — signing is blocked`} description={d.unclassified.map((u:any)=>`${u.code} ${u.name} (₹${money(u.amount)})`).join(', ')}/>}
   <RegisterOverview metrics={[{label:'Total assets',value:`₹${money(d.totalAssets)}`,hint:`as on ${day(d.asOf)}`,tone:'blue'},{label:'Equity + liabilities',value:`₹${money(d.totalEquityLiabilities)}`,hint:'incl. profit for the period'},
    {label:'Profit for the period',value:`₹${money(d.profitForPeriod)}`,hint:`from ${day(d.fyStart)}`,tone:Number(d.profitForPeriod)>=0?'green':'amber'},{label:'Unclassified',value:d.unclassified.length,hint:'must be nil to sign',tone:d.unclassified.length?'amber':'slate'}]}/>
   <Card className="card"><table className="fs-table"><thead><tr><th>Particulars</th><th className="num">{day(d.asOf)}</th>{d.compare&&<th className="num">{day(d.compare.asOf)}</th>}</tr></thead><tbody>
    {block(['equity','non_current_liabilities','current_liabilities'],'I. EQUITY AND LIABILITIES',d.totalEquityLiabilities,d.compare?.totalEquityLiabilities)}
    {block(['non_current_assets','current_assets'],'II. ASSETS',d.totalAssets,d.compare?.totalAssets)}</tbody></table></Card></>}
 </Shell>;
}

// ---- AC-10 cash flow ------------------------------------------------------------------------------------------------------
export function CashFlow(){
 const entity=useEntity(),[from,setFrom]=useState(fyStart()),[to,setTo]=useState(TODAY());
 const qs=qsOf({entity,from,to}),r=useQuery({queryKey:['cf',qs],queryFn:()=>api(`/reports/cash-flow?${qs}`)}),d=r.data;
 return <Shell title="Cash Flow Statement" crumb="Cash Flow" sub="Direct method from actual bank / cash postings, classified by the counter-account (operating, investing, financing). Transfers between own bank and cash accounts are excluded."
  actions={<Space>{d&&<Sign kind="cf" entity={d.entity.id} start={from} end={to}/>}<Csv path={`/reports/cash-flow?${qs}&export=csv`} name="cash-flow.csv"/></Space>}>
  <Range from={from} to={to} setFrom={setFrom} setTo={setTo}/>
  {!d?<Loading r={r} what="cash flow"/>:<>
   <Alert type={d.ties?'success':'error'} showIcon message={d.ties?`Opening ₹${money(d.opening)} + net flow ₹${money(d.netFlow)} = closing ₹${money(d.closing)}`:`Does not tie by ₹${money(d.difference)}`} description={d.basis}/>
   {d.unclassified.length>0&&<Alert type="warning" showIcon message={`${d.unclassified.length} cash posting(s) hit accounts without a statement line — shown under operating`}/>}
   <RegisterOverview metrics={d.activities.map((a:any)=>({label:label(a.key),value:`₹${money(a.total)}`,hint:a.label,tone:Number(a.total)>=0?'green':'amber'})).concat([{label:'Internal transfers',value:d.internalTransfers.length,hint:'excluded',tone:'slate'}])}/>
   <Card className="card"><table className="fs-table"><tbody><tr className="fs-sub"><td>Opening cash & bank</td><td className="num">{money(d.opening)}</td></tr>
    {d.activities.map((a:any)=><Fragment key={a.key}><tr key={a.key} className="fs-head"><td colSpan={2}>{a.label}</td></tr>{a.items.map((i:any)=><tr key={i.label} className="fs-acct"><td>{i.label}</td><td className="num">{neg(i.amount)}</td></tr>)}
     {!a.items.length&&<tr className="fs-acct"><td className="muted">No movement</td><td/></tr>}<tr className="fs-total"><td>Net cash from {a.key} activities</td><td className="num">{neg(a.total)}</td></tr></Fragment>)}
    <tr className="fs-total"><td>Net increase / (decrease) in cash</td><td className="num">{neg(d.netFlow)}</td></tr><tr className="fs-grand"><td>Closing cash & bank</td><td className="num">{money(d.closing)}</td></tr></tbody></table></Card>
   {d.internalTransfers.length>0&&<Card className="card" title="Internal transfers (excluded)"><Table size="small" rowKey="voucherId" pagination={false} dataSource={d.internalTransfers} columns={[{title:'Voucher',render:(_:any,x:any)=><Link to={`/accounts/journals/${x.voucherId}`}>{x.voucherNo}</Link>},{title:'Date',dataIndex:'date',render:day},{title:'Narration',dataIndex:'narrative'},{title:'Amount',dataIndex:'amount',align:'right' as const,render:money}]}/></Card>}</>}
 </Shell>;
}

// ---- AC-12 expense tracking ------------------------------------------------------------------------------------------------
export function Expenses(){
 const entity=useEntity(),[from,setFrom]=useState(fyStart()),[to,setTo]=useState(TODAY()),[project,setProject]=useState<string>(),[account,setAccount]=useState<string>(),[source,setSource]=useState<string>();
 const qs=qsOf({entity,from,to,project,account,source}),r=useQuery({queryKey:['expenses',qs],queryFn:()=>api(`/reports/expenses?${qs}`)}),d=r.data,pr=useProjects(entity),[xr,xt,setXt]=useFind<any>(d?.rows??[]);
 const SRC:Record<string,string>={procurement_ap:'Material bills',contractor_ap:'Contractor bills',payroll:'Payroll & claims',receivable:'Client deductions',vendor_payment:'Vendor payment adjustments',manual:'Journals',reversal:'Reversals'};
 return <Shell title="Expense tracking" crumb="Expense Tracking" sub="Every posted expense by project (cost centre), account and source — one expense per unique source document. Claims reimbursed through payroll or bank are counted once; lines without a project are flagged."
  actions={<Csv path={`/reports/expenses?${qs}&export=csv`} name="expenses.csv"/>}>
  <Range from={from} to={to} setFrom={setFrom} setTo={setTo} extra={<><Select allowClear placeholder="All projects" style={{width:200}} value={project} onChange={setProject} options={[{value:'none',label:'Head office (no project)'},...(pr.data?.projects??[]).map((p:any)=>({value:p.id,label:p.code}))]}/>
   <Select allowClear showSearch optionFilterProp="label" placeholder="All expense accounts" style={{width:240}} value={account} onChange={setAccount} options={(d?.accounts??[]).map((a:any)=>({value:a.id,label:`${a.code} · ${a.name}`}))}/>
   <Select allowClear placeholder="All sources" style={{width:180}} value={source} onChange={setSource} options={opt(Object.keys(SRC),SRC)}/></>}/>
  {!d?<Loading r={r} what="expenses"/>:<>
   {d.duplicates.length>0?<Alert type="error" showIcon message={`${d.duplicates.length} source(s) recognised more than once`} description={d.duplicates.map((x:any)=>x.message).join(' · ')}/>:<Alert type="success" showIcon message="No duplicate source paths — each source document is recognised once"/>}
   <RegisterOverview metrics={[{label:'Total expense',value:`₹${money(d.total)}`,hint:`${d.rows.length} posted line(s)`,tone:'blue'},{label:'Without project',value:d.withoutProject,hint:'head office / unmatched dimension',tone:d.withoutProject?'amber':'slate'},
    {label:'Largest source',value:d.bySource.length?SRC[[...d.bySource].sort((a:any,b:any)=>Number(b.amount)-Number(a.amount))[0].source]??'—':'—',hint:'by amount'},{label:'Projects',value:d.byProject.length,hint:'incl. head office'}]}/>
   <div className="bank-reco-grid"><Card className="card" title="By project"><Table size="small" rowKey="project" pagination={false} dataSource={d.byProject} columns={[{title:'Project',dataIndex:'project'},{title:'Amount',dataIndex:'amount',align:'right' as const,render:money}]}/></Card>
    <Card className="card" title="By source"><Table size="small" rowKey="source" pagination={false} dataSource={d.bySource} columns={[{title:'Source',dataIndex:'source',render:(v:string)=>SRC[v]??label(v)},{title:'Amount',dataIndex:'amount',align:'right' as const,render:money}]}/></Card></div>
   <Card className="card register-card"><RegisterToolbar title="Expense lines" count={xr.length} text={xt} onSearch={setXt} onRefresh={()=>r.refetch()} loading={r.isFetching}/>
    <Table rowKey="id" dataSource={xr} pagination={{pageSize:25}} scroll={{x:1100}} columns={[{title:'Date',dataIndex:'date',render:day,width:110},{title:'Voucher',render:(_:any,x:any)=><div className="vd-name"><Link to={`/accounts/journals/${x.voucherId}`}>{x.voucherNo}</Link><small>{SRC[x.source]??label(x.source)}{x.sourceRef?<> · {x.sourceLink?<Link to={x.sourceLink}>{x.sourceRef}</Link>:x.sourceRef}</>:''}</small></div>},
     {title:'Account',dataIndex:'account'},{title:'Project',render:(_:any,x:any)=>x.project??(x.dimensionMissing?<Tag color="red">Missing</Tag>:<Tag>HO</Tag>)},{title:'Narration',dataIndex:'narrative',ellipsis:true},{title:'Amount',dataIndex:'amount',align:'right' as const,render:neg}]}/></Card></>}
 </Shell>;
}

// ---- signed statements -----------------------------------------------------------------------------------------------------
const SK:Record<string,string>={pnl:'Profit & Loss',bs:'Balance Sheet',cf:'Cash Flow',project_pnl:'Project P&L'};
export function Statements(){
 const entity=useEntity(),[kind,setKind]=useState<string>(),qs=qsOf({entity,kind}),r=useQuery({queryKey:['fs-list',qs],queryFn:()=>api(`/financial-statements?${qs}`)}),[rows,ft,setFt]=useFind<any>(r.data?.items??[]);
 return <Shell title="Signed statements" crumb="Statements" sub="Dated, signed snapshots of the P&L, balance sheet, cash flow and project P&L. Figures are frozen at approval; a later change needs a new statement.">
  <Card className="card register-card"><RegisterToolbar title="Statements" count={rows.length} text={ft} onSearch={setFt} onRefresh={()=>r.refetch()} loading={r.isFetching}><div className="register-filters"><Select allowClear placeholder="Any statement" style={{width:180}} value={kind} onChange={setKind} options={opt(Object.keys(SK),SK)}/></div></RegisterToolbar>
   <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" dataSource={rows} loading={r.isLoading} columns={[{title:'Statement',render:(_:any,x:any)=><div className="vd-name"><Link to={`/accounts/statements/${x.id}`}>{x.documentNo}</Link><small>{SK[x.kind]}</small></div>},{title:'Period',render:(_:any,x:any)=>x.kind==='bs'?`As on ${day(x.periodEnd)}`:`${day(x.periodStart)} – ${day(x.periodEnd)}`},
    {title:'Prepared',render:(_:any,x:any)=>`${x.createdBy} · ${dt(x.generatedAt)}`},{title:'State',render:(_:any,x:any)=>x.status==='approved'?<Tag color="green">Signed {day(x.approvedAt)}</Tag>:tag(x.status)}]}/></Card>
 </Shell>;
}
export function StatementDetail(){
 const {id}=useParams(),qc=useQueryClient(),{message}=App.useApp(),[busy,setBusy]=useState(false);
 const r=useQuery({queryKey:['fs',id],queryFn:()=>api(`/financial-statements/${id}`)}),d=r.data;
 if(!d)return <Loading r={r} what="statement"/>;
 const std=(d.permittedTransitions??[]).filter((a:string)=>a!=='refresh'),x=d.data;
 const refresh=async()=>{setBusy(true);try{await api(`/financial-statements/${id}/transitions`,{method:'POST',body:{expectedVersion:d.version,action:'refresh'}});await qc.invalidateQueries();message.success('Figures recalculated');}catch(e){message.error(errorText(e));}finally{setBusy(false);}};
 return <Shell title={`${d.documentNo} · ${SK[d.kind]}`} crumb="Statements" sub={`${d.entity} · ${d.kind==='bs'?`as on ${day(d.periodEnd)}`:`${day(d.periodStart)} – ${day(d.periodEnd)}`} · prepared ${dt(d.generatedAt)}`}
  actions={<Space wrap>{d.permittedTransitions?.includes('refresh')&&<Button icon={<SyncOutlined/>} loading={busy} onClick={refresh}>Recalculate</Button>}<Actions path={`/financial-statements/${id}`} record={{...d,permittedTransitions:std}} cfg={{submit:{label:'Submit for signature'},approve:{label:'Sign statement',hint:'Checks reconciliation, unclassified accounts and pending journals again; the figures are then frozen.'}}}/><Button onClick={()=>window.print()}>Print</Button></Space>}>
  {d.status==='approved'&&<Alert type="success" showIcon icon={<SafetyCertificateOutlined/>} message={`Signed ${dt(d.approvedAt)} — figures frozen`}/>}
  <Card className="card">{d.kind==='pnl'?<PnlBody d={x}/>:d.kind==='bs'?<Descriptions column={1} items={x.sections.map((s:any)=>({label:s.label,children:<b>₹{money(s.total)}</b>})).concat([{label:'Total assets',children:<b>₹{money(x.totalAssets)}</b>},{label:'Equity + liabilities',children:<b>₹{money(x.totalEquityLiabilities)}</b>}])}/>
   :d.kind==='cf'?<Descriptions column={1} items={[{label:'Opening',children:money(x.opening)},...x.activities.map((a:any)=>({label:a.label,children:neg(a.total)})),{label:'Closing',children:<b>{money(x.closing)}</b>}]}/>
   :<Table size="small" rowKey={(r:any)=>r.projectId??'ho'} pagination={false} dataSource={x.rows} columns={[{title:'Project',dataIndex:'project'},{title:'Revenue',dataIndex:'revenue',align:'right' as const,render:money},{title:'Cost',dataIndex:'cost',align:'right' as const,render:money},{title:'Profit',dataIndex:'profit',align:'right' as const,render:neg},{title:'Margin',dataIndex:'marginPct',render:(v:any)=>v?`${Number(v).toFixed(1)} %`:'—'}]}/>}</Card>
  <Card className="card" title="History"><History items={d.history}/></Card>
 </Shell>;
}

// ---- AC-06 GST + ⭐ TDS working papers -----------------------------------------------------------------------------------------
export function TaxWorking({kind}:{kind:'gst'|'tds'}){
 const entity=useEntity(),nav=useNavigate(),{message}=App.useApp(),[month,setMonth]=useState(dayjs().subtract(1,'month').format('YYYY-MM')),[key,setKey]=useState(newKey),[busy,setBusy]=useState(false);
 const qs=qsOf({entity,kind,month}),r=useQuery({queryKey:['tax',qs],queryFn:()=>api(`/tax-working/preview?${qs}`)}),d=r.data;
 const prepare=async()=>{setBusy(true);try{const x=await api('/tax-working',{method:'POST',idempotencyKey:key,body:{entityId:d.entity.id,kind,month:`${month}-01`}});setKey(newKey());nav(`/accounts/tax/${x.id}`);}catch(e){message.error(errorText(e));}finally{setBusy(false);}};
 return <Shell title={kind==='gst'?'GST working (GSTR-1 / 2 / 3B)':'TDS & GST-TDS working'} crumb={kind==='gst'?'GSTR-1 / 2 / 3B':'TDS'}
  sub={kind==='gst'?'Monthly working schedules from approved client certificates (outward) and posted supplier / contractor bills (inward reference), reconciled to the GST ledgers. Match the inward schedule with the portal GSTR-2B before claiming ITC.':'TDS deducted by us under 194C (contractors), 194Q (goods) and 192 (salary), reconciled to the TDS ledgers, plus income-tax TDS and GST-TDS deducted from our bills by government clients.'}
  actions={<Space><DatePicker picker="month" value={dayjs(`${month}-01`)} format="MMM YYYY" allowClear={false} disabledDate={c=>c.isAfter(dayjs(),'month')} onChange={x=>x&&setMonth(x.format('YYYY-MM'))}/>{d?.canPrepare&&<Button type="primary" icon={<SafetyCertificateOutlined/>} loading={busy} onClick={prepare}>Prepare working paper</Button>}</Space>}>
  {!d?<Loading r={r} what="working"/>:<TaxBody kind={kind} d={d}/>}
  {kind==='gst'&&<Gstr2bRecon entityId={d?.entity?.id} month={month}/>}
  {kind==='gst'&&<RcmRegister entityId={d?.entity?.id} month={month}/>}
  {d?.papers?.length>0&&<Card className="card" title="Working papers for this month"><Table size="small" rowKey="id" pagination={false} dataSource={d.papers} columns={[{title:'Paper',render:(_:any,x:any)=><Link to={`/accounts/tax/${x.id}`}>{x.documentNo}</Link>},{title:'Prepared',render:(_:any,x:any)=>dt(x.generatedAt)},{title:'Reconciled',render:(_:any,x:any)=>x.reconciled?<Tag color="green">Yes</Tag>:<Tag color="gold">Open items {x.unresolved}</Tag>},{title:'State',dataIndex:'status',render:tag}]}/></Card>}
 </Shell>;
}
function Recon({rows}:{rows:any[]}){return <Table size="small" rowKey="item" pagination={false} dataSource={rows} columns={[{title:'Check',dataIndex:'item'},{title:'Schedule',dataIndex:'schedule',align:'right' as const,render:money},{title:'Ledger',dataIndex:'ledger',align:'right' as const,render:money},{title:'Difference',dataIndex:'difference',align:'right' as const,render:(v:any)=>Number(v)?<span className="text-danger">{money(v)}</span>:'0.00'},{title:'',render:(_:any,x:any)=>x.ok?<CheckCircleOutlined style={{color:'#367A3F'}}/>:<WarningOutlined style={{color:'#DC3545'}}/>}]}/>;}
function TaxBody({kind,d,paperId}:{kind:string;d:any;paperId?:string}){
 const {message}=App.useApp();const exp=(w:string)=>paperId&&<Button size="small" icon={<DownloadOutlined/>} onClick={()=>downloadCsv(`/tax-working/${paperId}?export=${w}`,`${w}.csv`).catch(e=>message.error(errorText(e)))}>CSV</Button>;
 const issues=[...(d.unresolved??[]),...(d.ledgerOnly??[]).map((l:any)=>({ref:l.voucherNo,issue:`${l.issue} · ${l.account} ₹${money(Number(l.credit)||Number(l.debit))}`}))];
 if(kind==='gst'){const g=d.gstr3b;return <Space direction="vertical" className="full-width">
  <Alert type={d.reconciled?'success':'warning'} showIcon message={d.reconciled?'Schedules reconcile to the ledger':`${issues.length} unresolved item(s) — they stay visible in the working paper`} description={`${d.gstin||'No GSTIN'} · ${d.state} · ${d.period.label}. ${d.basis}`}/>
  <RegisterOverview metrics={[{label:'Outward tax',value:`₹${money(g.outward.tax)}`,hint:`taxable ₹${money(g.outward.taxable)}`,tone:'blue'},{label:'Input tax credit',value:`₹${money(g.itc.tax)}`,hint:'GSTR-2 reference',tone:'green'},{label:'Net payable',value:`₹${money(g.netPayable)}`,hint:Number(g.itcCarriedForward)?`ITC c/f ₹${money(g.itcCarriedForward)}`:'before GST-TDS credit',tone:'amber'},{label:'GST-TDS credit',value:`₹${money(g.gstTdsCredit)}`,hint:`cash after credit ₹${money(g.cashAfterTdsCredit)}`}]}/>
  <Card className="card" title="Reconciliation to ledger"><Recon rows={d.reconciliation}/></Card>
  <Tabs items={[{key:'3b',label:'GSTR-3B summary',children:<Card className="card" extra={exp('gstr3b')}><Table size="small" pagination={false} rowKey="t" dataSource={[{t:'3.1(a) Outward taxable supplies (works contract)',...g.outward},{t:'4(A)(5) All other ITC',...g.itc}]} columns={[{title:'Table',dataIndex:'t'},{title:'IGST',dataIndex:'igst',align:'right' as const,render:money},{title:'CGST',dataIndex:'cgst',align:'right' as const,render:money},{title:'SGST',dataIndex:'sgst',align:'right' as const,render:money},{title:'Total',dataIndex:'tax',align:'right' as const,render:(v:any)=><b>{money(v)}</b>}]}/></Card>},
   {key:'1',label:`GSTR-1 outward · ${d.gstr1.length}`,children:<Card className="card" extra={exp('gstr1')}><Table size="small" rowKey="documentNo" pagination={{pageSize:20}} dataSource={d.gstr1} scroll={{x:1100}} columns={[{title:'Section',dataIndex:'section',render:(v:string)=><Tag>{v}</Tag>},{title:'Certificate',render:(_:any,x:any)=><div className="vd-name"><Link to={x.link}>{x.documentNo}</Link><small>{x.client} · {x.gstin||'unregistered'}</small></div>},{title:'Date',dataIndex:'date',render:day},{title:'POS',dataIndex:'placeOfSupply'},{title:'Taxable',dataIndex:'taxable',align:'right' as const,render:neg},{title:'IGST',dataIndex:'igst',align:'right' as const,render:amt},{title:'CGST',dataIndex:'cgst',align:'right' as const,render:amt},{title:'SGST',dataIndex:'sgst',align:'right' as const,render:amt},{title:'',dataIndex:'issue',render:(v:string)=>v&&<Tooltip title={v}><WarningOutlined style={{color:'#DC3545'}}/></Tooltip>}]}/></Card>},
   {key:'2',label:`GSTR-2 inward reference · ${d.gstr2.length}`,children:<Card className="card" extra={exp('gstr2')}><Table size="small" rowKey="documentNo" pagination={{pageSize:20}} dataSource={d.gstr2} scroll={{x:1100}} columns={[{title:'Bill',render:(_:any,x:any)=><div className="vd-name"><Link to={x.link}>{x.documentNo}</Link><small>{x.supplier} · {x.gstin||'no GSTIN'}</small></div>},{title:'Invoice',dataIndex:'invoiceNo'},{title:'Date',dataIndex:'date',render:day},{title:'Taxable',dataIndex:'taxable',align:'right' as const,render:neg},{title:'IGST',dataIndex:'igst',align:'right' as const,render:amt},{title:'CGST',dataIndex:'cgst',align:'right' as const,render:amt},{title:'SGST',dataIndex:'sgst',align:'right' as const,render:amt},{title:'',dataIndex:'issue',render:(v:string)=>v&&<Tooltip title={v}><WarningOutlined style={{color:'#DC3545'}}/></Tooltip>}]}/></Card>},
   {key:'t',label:`GST-TDS received · ${d.gstTds.length}`,children:<Card className="card"><Table size="small" rowKey="documentNo" pagination={false} dataSource={d.gstTds} columns={[{title:'Certificate',dataIndex:'documentNo'},{title:'Deductor',dataIndex:'deductor'},{title:'GSTIN',dataIndex:'gstin'},{title:'Date',dataIndex:'date',render:day},{title:'Amount',dataIndex:'amount',align:'right' as const,render:money}]}/></Card>},
   {key:'u',label:`Unresolved · ${issues.length}`,children:<Card className="card"><Table size="small" rowKey={(x:any)=>x.ref+x.issue} pagination={false} dataSource={issues} locale={{emptyText:'Nothing unresolved'}} columns={[{title:'Reference',dataIndex:'ref'},{title:'Issue',dataIndex:'issue'}]}/></Card>}]}/></Space>;}
 return <Space direction="vertical" className="full-width">
  <Alert type={d.reconciled?'success':'warning'} showIcon message={d.reconciled?'TDS schedule reconciles to the TDS ledgers':'TDS schedule does not tie to the ledger'} description={`${d.period.label} · deposit by ${day(d.challanDue)} (challan ITNS 281) · ${d.returnForms}. ${d.basis}`}/>
  <RegisterOverview metrics={[...d.bySection.map((s:any)=>({label:`Section ${s.section}`,value:`₹${money(s.tds)}`,hint:s.section==='192'?'salary':s.section==='194C'?'contractors':'goods purchase',tone:'blue' as const})),{label:'Total TDS to deposit',value:`₹${money(d.total)}`,hint:`by ${day(d.challanDue)}`,tone:'amber' as const},{label:'PAN issues',value:d.unresolved.length,hint:'206AA higher rate',tone:d.unresolved.length?'amber' as const:'slate' as const}]}/>
  <Card className="card" title="Reconciliation to ledger"><Recon rows={d.reconciliation}/></Card>
  <Tabs items={[{key:'d',label:`Deducted by us · ${d.rows.length}`,children:<Card className="card" extra={exp('tds')}><Table size="small" rowKey={(x:any)=>x.documentNo+x.deductee} pagination={{pageSize:20}} dataSource={d.rows} scroll={{x:1000}} columns={[{title:'Section',dataIndex:'section',render:(v:string)=><Tag color="blue">{v}</Tag>},{title:'Deductee',render:(_:any,x:any)=><div className="vd-name"><b>{x.deductee}</b><small>PAN {x.pan||'—'}</small></div>},{title:'Document',render:(_:any,x:any)=><Link to={x.link}>{x.documentNo}</Link>},{title:'Date',dataIndex:'date',render:day},{title:'Paid / credited',dataIndex:'base',align:'right' as const,render:money},{title:'TDS',dataIndex:'tds',align:'right' as const,render:(v:any)=><b>{money(v)}</b>},{title:'Rate',dataIndex:'rate',render:(v:any)=>v?`${Number(v).toFixed(2)} %`:'—'},{title:'',dataIndex:'issue',render:(v:string)=>v&&<Tooltip title={v}><WarningOutlined style={{color:'#DC3545'}}/></Tooltip>}]}/></Card>},
   {key:'r',label:`Deducted from us · ${d.deductedFromUs.length}`,children:<Card className="card"><Alert type="info" showIcon style={{marginBottom:12}} message="Claim income-tax TDS against Form 26AS and GST-TDS through the GSTR-7 credit in the electronic cash ledger."/><Table size="small" rowKey={(x:any)=>x.documentNo+x.kind} pagination={false} dataSource={d.deductedFromUs} columns={[{title:'Kind',dataIndex:'kind'},{title:'Certificate',dataIndex:'documentNo'},{title:'Deductor',dataIndex:'deductor'},{title:'Date',dataIndex:'date',render:day},{title:'Amount',dataIndex:'amount',align:'right' as const,render:money}]}/></Card>}]}/></Space>;
}
export function TaxPaperDetail(){
 const {id}=useParams(),qc=useQueryClient(),{message}=App.useApp(),[busy,setBusy]=useState(false);
 const r=useQuery({queryKey:['tax-paper',id],queryFn:()=>api(`/tax-working/${id}`)}),d=r.data;
 if(!d)return <Loading r={r} what="working paper"/>;
 const std=(d.permittedTransitions??[]).filter((a:string)=>a!=='refresh');
 return <Shell title={`${d.documentNo} · ${d.kind==='gst'?'GST':'TDS'} ${d.label}`} crumb={d.kind==='gst'?'GSTR-1 / 2 / 3B':'TDS'} sub={`${d.entity} · prepared ${dt(d.generatedAt)} by ${d.createdBy}`}
  actions={<Space wrap>{d.permittedTransitions?.includes('refresh')&&<Button icon={<SyncOutlined/>} loading={busy} onClick={async()=>{setBusy(true);try{await api(`/tax-working/${id}/transitions`,{method:'POST',body:{expectedVersion:d.version,action:'refresh'}});await qc.invalidateQueries();message.success('Recalculated');}catch(e){message.error(errorText(e));}finally{setBusy(false);}}}>Recalculate</Button>}
   <Actions path={`/tax-working/${id}`} record={{...d,permittedTransitions:std}} cfg={{submit:{label:'Submit for review'},approve:{label:'Approve working paper',note:d.reconciled?'optional':'required',hint:d.reconciled?'Freezes the schedules for filing.':'The paper has open items — explain them in the note.'}}}/></Space>}>
  {d.status==='approved'&&<Alert type="success" showIcon message={`Approved ${dt(d.approvedAt)}${d.reviewNote?` — ${d.reviewNote}`:''}`}/>}
  <TaxBody kind={d.kind} d={d.data} paperId={id}/>
  <Card className="card" title="History"><History items={d.history}/></Card>
 </Shell>;
}

// ---- AC-11 forecasting -------------------------------------------------------------------------------------------------------
export function Forecasts(){
 const entity=useEntity(),nav=useNavigate(),[open,setOpen]=useState(false),[form]=Form.useForm(),[key]=useState(newKey),[busy,setBusy]=useState(false),[err,setErr]=useState('');
 const r=useQuery({queryKey:['forecasts',entity],queryFn:()=>api(`/cash-forecasts?${qsOf({entity})}`)}),[rows,ft,setFt]=useFind<any>(r.data?.items??[]);
 const create=async(v:any)=>{setBusy(true);setErr('');try{const x=await api('/cash-forecasts',{method:'POST',idempotencyKey:key,body:{entityId:entity,name:v.name,kind:v.kind,actualCutoff:v.cutoff.format('YYYY-MM-DD'),horizonStart:v.cutoff.startOf('month').format('YYYY-MM-DD'),horizonMonths:v.months,assumptions:v.assumptions??''}});nav(`/accounts/forecasts/${x.id}`);}catch(e){setErr(errorText(e));}finally{setBusy(false);}};
 return <Shell title="Cash forecasting" crumb="Forecasting" sub="Month-wise cash scenarios (base / optimistic / stress) from an actual cut-off: project receipts and payments, payroll run-rate and overheads. Forecasts never touch the ledger; an approved scenario is frozen and revised by copy."
  actions={<Button type="primary" icon={<PlusOutlined/>} onClick={()=>{setOpen(true);form.resetFields();}}>New scenario</Button>}>
  <Card className="card register-card"><RegisterToolbar title="Scenarios" count={rows.length} text={ft} onSearch={setFt} onRefresh={()=>r.refetch()} loading={r.isFetching}/>
   <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" dataSource={rows} loading={r.isLoading} columns={[{title:'Scenario',render:(_:any,x:any)=><div className="vd-name"><Link to={`/accounts/forecasts/${x.id}`}>{x.documentNo}</Link><b>{x.name}</b><small>{label(x.kind)} · rev {x.revisionNo}{x.revises?` of ${x.revises.documentNo}`:''}</small></div>},
    {title:'Actual cut-off',dataIndex:'actualCutoff',render:day},{title:'Horizon',render:(_:any,x:any)=>`${dayjs(x.horizonStart).format('MMM YYYY')} + ${x.horizonMonths} months`},{title:'Lines',dataIndex:'lineCount'},
    {title:'State',render:(_:any,x:any)=><Space size={4}>{tag(x.status)}{x.isBaseline&&<Tag color="blue">Baseline</Tag>}</Space>}]}/></Card>
  <Modal open={open} title="New forecast scenario" onCancel={()=>setOpen(false)} footer={null} destroyOnHidden>{err&&<Alert type="error" showIcon message={err} style={{marginBottom:12}}/>}
   <Form form={form} layout="vertical" onFinish={create} initialValues={{kind:'base',months:6,cutoff:dayjs()}}><Form.Item name="name" label="Name" rules={[{required:true}]}><Input maxLength={120} placeholder="FY 26-27 Q4 cash plan"/></Form.Item>
    <Form.Item name="kind" label="Scenario"><Select options={opt(['base','optimistic','stress'])}/></Form.Item><Form.Item name="cutoff" label="Actual cut-off" rules={[{required:true}]}><DatePicker format="DD MMM YYYY" disabledDate={c=>c.isAfter(dayjs(),'day')}/></Form.Item>
    <Form.Item name="months" label="Horizon (months)"><InputNumber min={1} max={24}/></Form.Item><Form.Item name="assumptions" label="Assumptions"><Input.TextArea rows={3} placeholder="NHAI pays RA bills 45 days after certification; steel at ₹58/kg; no new tender wins"/></Form.Item>
    <Button type="primary" htmlType="submit" loading={busy}>Create</Button></Form></Modal>
 </Shell>;
}
export function ForecastDetail(){
 const {id}=useParams(),nav=useNavigate(),qc=useQueryClient(),{message}=App.useApp(),[edit,setEdit]=useState(false),[form]=Form.useForm(),[busy,setBusy]=useState(false),[err,setErr]=useState('');
 const r=useQuery({queryKey:['forecast',id],queryFn:()=>api(`/cash-forecasts/${id}`)}),d=r.data;
 useEffect(()=>{if(d&&edit)form.setFieldsValue({name:d.name,assumptions:d.assumptions,lines:d.lines.map((l:any)=>({...l,month:dayjs(l.month),amount:Number(l.amount)}))});},[d,edit,form]);
 if(!d)return <Loading r={r} what="scenario"/>;
 const cats=d.view.categories,catL=Object.fromEntries(cats.map((c:any)=>[c.key,c.label])),std=(d.permittedTransitions??[]).filter((a:string)=>a!=='revise');
 const call=async(fn:()=>Promise<any>,ok:string)=>{setBusy(true);setErr('');try{const x=await fn();await qc.invalidateQueries();message.success(ok);return x;}catch(e){setErr(errorText(e));message.error(errorText(e));}finally{setBusy(false);}};
 const save=async(v:any)=>{const x=await call(()=>api(`/cash-forecasts/${id}`,{method:'PATCH',body:{expectedVersion:d.version,name:v.name,assumptions:v.assumptions,lines:(v.lines??[]).filter((l:any)=>l?.category).map((l:any)=>({month:l.month.startOf('month').format('YYYY-MM-DD'),category:l.category,projectId:l.projectId||null,amount:String(l.amount??0),driver:l.driver||'manual',note:l.note??''}))}}),'Scenario saved');if(x)setEdit(false);};
 return <Shell title={`${d.documentNo} · ${d.name}`} crumb="Forecasting" sub={`${label(d.kind)} · actual cut-off ${day(d.actualCutoff)} · revision ${d.revisionNo}${d.revises?` of ${d.revises.documentNo}`:''}`}
  actions={<Space wrap>{d.canEdit&&<><Button icon={<SyncOutlined/>} loading={busy} onClick={()=>call(()=>api(`/cash-forecasts/${id}/import-drivers`,{method:'POST',body:{expectedVersion:d.version}}),'Drivers imported')}>Import drivers</Button><Button icon={<EditOutlined/>} onClick={()=>setEdit(true)}>Edit lines</Button></>}
   <Actions path={`/cash-forecasts/${id}`} record={{...d,permittedTransitions:std}} cfg={{approve:{label:'Approve as baseline'}}}/>{d.permittedTransitions?.includes('revise')&&<Button onClick={async()=>{const x=await call(()=>api(`/cash-forecasts/${id}/revise`,{method:'POST',body:{}}),'Revision created');if(x)nav(`/accounts/forecasts/${x.id}`);}}>Revise</Button>}</Space>}>
  {err&&<Alert type="error" showIcon message={err}/>}{d.status==='approved'&&<Alert type="success" showIcon message={`Approved ${dt(d.approvedAt)}${d.isBaseline?' · current baseline':''} — frozen; use Revise for a new version`}/>}
  <RegisterOverview metrics={[{label:'Opening cash',value:`₹${money(d.view.opening)}`,hint:`at ${dayjs(d.horizonStart).format('MMM YYYY')}`,tone:'blue'},{label:'Closing (forecast)',value:`₹${money(d.view.months.at(-1)?.closing)}`,hint:`end ${d.view.months.at(-1)?.label??''}`},
   {label:'Lowest balance',value:`₹${money(d.view.lowest?.closing)}`,hint:d.view.lowest?.label,tone:Number(d.view.lowest?.closing)<0?'amber':'green'},{label:'Lines',value:d.lines.length,hint:d.driversImportedAt?`drivers ${dt(d.driversImportedAt)}`:'manual'}]}/>
  <Card className="card" title="Month-wise forecast vs actual"><Table size="small" rowKey="month" pagination={false} dataSource={d.view.months} scroll={{x:1000}} columns={[{title:'Month',dataIndex:'label'},{title:'Forecast in',dataIndex:'forecastIn',align:'right' as const,render:amt},{title:'Forecast out',dataIndex:'forecastOut',align:'right' as const,render:amt},{title:'Net',dataIndex:'forecastNet',align:'right' as const,render:neg},
   {title:'Actual net',dataIndex:'actualNet',align:'right' as const,render:(v:any)=>v===null?<span className="muted">after cut-off</span>:neg(v)},{title:'Variance',dataIndex:'variance',align:'right' as const,render:(v:any)=>v===null?'—':neg(v)},{title:'Closing',dataIndex:'closing',align:'right' as const,render:(v:any)=><b>{neg(v)}</b>}]}/></Card>
  <Card className="card" title="Assumptions"><Typography.Paragraph className="pre-wrap">{d.assumptions||'—'}</Typography.Paragraph></Card>
  <Card className="card" title={`Lines · ${d.lines.length}`}><Table size="small" rowKey={(l:any,i?:number)=>`${l.month}-${l.category}-${l.projectId}-${i}`} pagination={{pageSize:20}} dataSource={d.lines} columns={[{title:'Month',dataIndex:'month',render:(v:string)=>dayjs(v).format('MMM YYYY')},{title:'Category',dataIndex:'category',render:(v:string)=>catL[v]},{title:'Project',dataIndex:'project',render:(v:string)=>v||'—'},{title:'Driver',dataIndex:'driver',render:(v:string)=><Tag>{label(v)}</Tag>},{title:'Note',dataIndex:'note'},{title:'Amount',dataIndex:'amount',align:'right' as const,render:money}]}/></Card>
  <Card className="card" title="History"><History items={d.history}/></Card>
  <Modal open={edit} width={1000} title="Edit scenario" onCancel={()=>setEdit(false)} footer={null} destroyOnHidden><Form form={form} layout="vertical" onFinish={save}>
   <Form.Item name="name" label="Name" rules={[{required:true}]}><Input/></Form.Item><Form.Item name="assumptions" label="Assumptions" rules={[{required:true}]}><Input.TextArea rows={3}/></Form.Item>
   <Form.List name="lines">{(fields,{add,remove})=><>{fields.map(f=><div key={f.key} className="fc-line"><Form.Item name={[f.name,'month']} rules={[{required:true}]}><DatePicker picker="month" format="MMM YYYY"/></Form.Item>
    <Form.Item name={[f.name,'category']} rules={[{required:true}]}><Select style={{width:220}} options={cats.map((c:any)=>({value:c.key,label:`${c.direction==='in'?'↓':'↑'} ${c.label}`}))}/></Form.Item>
    <Form.Item name={[f.name,'projectId']}><Select allowClear placeholder="Project" style={{width:140}} options={d.projects.map((p:any)=>({value:p.id,label:p.code}))}/></Form.Item>
    <Form.Item name={[f.name,'amount']} rules={[{required:true}]}><InputNumber placeholder="₹" style={{width:150}}/></Form.Item><Form.Item name={[f.name,'note']}><Input placeholder="Note"/></Form.Item>
    <Button aria-label="Remove line" icon={<MinusCircleOutlined/>} onClick={()=>remove(f.name)}/></div>)}<Button icon={<PlusOutlined/>} onClick={()=>add({month:dayjs(d.horizonStart),driver:'manual'})}>Add line</Button></>}</Form.List>
   <div style={{marginTop:12}}><Button type="primary" htmlType="submit" loading={busy}>Save</Button></div></Form></Modal>
 </Shell>;
}

// ---- TL-01 Tally export --------------------------------------------------------------------------------------------------------
export function TallyBatches(){
 const entity=useEntity(),nav=useNavigate(),[open,setOpen]=useState(false),[form]=Form.useForm(),[key]=useState(newKey),[busy,setBusy]=useState(false),[err,setErr]=useState('');
 const r=useQuery({queryKey:['tally',entity],queryFn:()=>api(`/tally-exports?${qsOf({entity})}`)}),all=r.data?.items??[],[rows,ft,setFt]=useFind<any>(all),m=useQuery({queryKey:['tally-map',entity],queryFn:()=>api(`/tally-exports/mappings?${qsOf({entity})}`)});
 const create=async(v:any)=>{setBusy(true);setErr('');try{const x=await api('/tally-exports',{method:'POST',idempotencyKey:key,body:{entityId:m.data?.entity.id,periodStart:v.range[0].format('YYYY-MM-DD'),periodEnd:v.range[1].format('YYYY-MM-DD'),note:v.note??''}});nav(`/accounts/tally/${x.id}`);}catch(e){setErr(errorText(e));}finally{setBusy(false);}};
 return <Shell title="Tally export" crumb="Tally Export" sub="BridgeLink is the book of record; Tally receives controlled Excel batches with stable voucher IDs and control totals. Dry run → checker freezes → download → record Tally's import result → delta batch for anything new or rejected."
  actions={<Space><Button onClick={()=>nav('/accounts/tally/mappings')}>Ledger mapping{m.data?.unmapped?<Tag color="red" style={{marginLeft:6}}>{m.data.unmapped}</Tag>:null}</Button><Button type="primary" icon={<PlusOutlined/>} onClick={()=>{setOpen(true);form.resetFields();}}>New batch</Button></Space>}>
  <RegisterOverview loading={r.isLoading} metrics={[{label:'Batches',value:all.length,hint:'full + delta'},{label:'Awaiting freeze',value:all.filter((x:any)=>x.status==='in_review').length,hint:'finance checker',tone:'amber'},{label:'Exported, not acknowledged',value:all.filter((x:any)=>x.status==='exported').length,hint:'record Tally result',tone:'amber'},{label:'Unmapped ledgers',value:m.data?.unmapped??0,hint:'block the dry run',tone:m.data?.unmapped?'amber':'slate'}]}/>
  <Card className="card register-card"><RegisterToolbar title="Export batches" count={rows.length} text={ft} onSearch={setFt} onRefresh={()=>r.refetch()} loading={r.isFetching}/>
   <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" dataSource={rows} loading={r.isLoading} columns={[{title:'Batch',render:(_:any,x:any)=><div className="vd-name"><Link to={`/accounts/tally/${x.id}`}>{x.documentNo}</Link><small>{x.kind==='delta'?`Delta of ${x.base?.documentNo}`:'Full'}</small></div>},{title:'Period',render:(_:any,x:any)=>`${day(x.periodStart)} – ${day(x.periodEnd)}`},
    {title:'Vouchers',render:(_:any,x:any)=>x.control?.vouchers??x.vouchers},{title:'Control debit',render:(_:any,x:any)=>x.control?.debit?money(x.control.debit):'—',align:'right' as const},{title:'Dry run',render:(_:any,x:any)=>x.dryRunOk?<Tag color="green">OK</Tag>:<Tag color="red">Errors</Tag>},
    {title:'Tally',render:(_:any,x:any)=>x.ackRef?<Tooltip title={x.ackRef}><Tag color={x.reconciliation?.ties?'green':'gold'}>{x.reconciliation?.accepted} accepted{x.reconciliation?.rejected?` · ${x.reconciliation.rejected} rejected`:''}</Tag></Tooltip>:x.exportCount?`Downloaded ×${x.exportCount}`:'—'},{title:'State',dataIndex:'status',render:(v:string)=>v==='approved'?<Tag color="blue">Frozen</Tag>:tag(v)}]}/></Card>
  <Modal open={open} title="New Tally export batch" onCancel={()=>setOpen(false)} footer={null} destroyOnHidden>{err&&<Alert type="error" showIcon message={err} style={{marginBottom:12}}/>}
   <Alert type="info" showIcon style={{marginBottom:12}} message="Picks up posted vouchers of the period that are not already in a live batch. If an earlier batch covers this period, this becomes a delta batch."/>
   <Form form={form} layout="vertical" onFinish={create} initialValues={{range:[dayjs().subtract(1,'month').startOf('month'),dayjs().subtract(1,'month').endOf('month')]}}><Form.Item name="range" label="Period" rules={[{required:true}]}><DatePicker.RangePicker format="DD MMM YYYY" disabledDate={c=>c.isAfter(dayjs(),'day')}/></Form.Item>
    <Form.Item name="note" label="Note"><Input maxLength={300}/></Form.Item><Button type="primary" htmlType="submit" loading={busy}>Create & dry run</Button></Form></Modal>
 </Shell>;
}
export function TallyMappings(){
 const entity=useEntity(),qc=useQueryClient(),{message}=App.useApp(),[edits,setEdits]=useState<Record<string,any>>({}),[busy,setBusy]=useState(false),[only,setOnly]=useState(false);
 const r=useQuery({queryKey:['tally-map',entity],queryFn:()=>api(`/tally-exports/mappings?${qsOf({entity})}`)}),d=r.data,[found,mt,setMt]=useFind<any>(d?.rows??[]);
 if(!d)return <Loading r={r} what="mapping"/>;
 const set=(id:string,k:string,v:string)=>setEdits(e=>({...e,[id]:{...(e[id]??d.rows.find((x:any)=>x.accountId===id)),[k]:v}}));
 const save=async(body:any,ok:string)=>{setBusy(true);try{await api('/tally-exports/mappings',{method:'POST',body:{entityId:d.entity.id,...body}});setEdits({});await qc.invalidateQueries();message.success(ok);}catch(e){message.error(errorText(e));}finally{setBusy(false);}};
 const rows=found.filter((x:any)=>!only||!x.tallyName);
 return <Shell title="Tally ledger mapping" crumb="Tally Export" sub="Every BridgeLink ledger used in a batch needs its Tally ledger name and group. Suggest fills blanks from the account name and Schedule III line; edit to match the Tally company exactly."
  actions={d.canEdit&&<Space><Button loading={busy} onClick={()=>save({suggest:true},'Blank mappings suggested')}>Suggest for blanks</Button><Button type="primary" disabled={!Object.keys(edits).length} loading={busy} onClick={()=>save({rows:Object.values(edits).map((x:any)=>({accountId:x.accountId,tallyName:x.tallyName,tallyGroup:x.tallyGroup}))},'Mapping saved')}>Save {Object.keys(edits).length||''} change(s)</Button></Space>}>
  <Card className="card register-card"><RegisterToolbar title="Ledgers" count={rows.length} text={mt} onSearch={setMt} onRefresh={()=>r.refetch()} loading={r.isFetching}><div className="register-filters"><Button type={only?'primary':'default'} onClick={()=>setOnly(!only)}>Only unmapped ({d.unmapped})</Button></div></RegisterToolbar>
   <Table rowKey="accountId" dataSource={rows} pagination={{pageSize:30}} columns={[{title:'BridgeLink ledger',render:(_:any,x:any)=><span><b>{x.code}</b> {x.name}</span>},{title:'Tally ledger name',render:(_:any,x:any)=><Input disabled={!d.canEdit} value={(edits[x.accountId]??x).tallyName} status={(edits[x.accountId]??x).tallyName?undefined:'error'} onChange={e=>set(x.accountId,'tallyName',e.target.value)}/>},
    {title:'Under group',render:(_:any,x:any)=><Select disabled={!d.canEdit} style={{width:220}} value={(edits[x.accountId]??x).tallyGroup||undefined} onChange={v=>set(x.accountId,'tallyGroup',v)} options={d.groups.map((g:string)=>({value:g,label:g}))} showSearch/>}]}/></Card>
 </Shell>;
}
export function TallyBatchDetail(){
 const {id}=useParams(),qc=useQueryClient(),{message}=App.useApp(),[ack,setAck]=useState(false),[form]=Form.useForm(),[busy,setBusy]=useState(false),[err,setErr]=useState('');
 const r=useQuery({queryKey:['tally-batch',id],queryFn:()=>api(`/tally-exports/${id}`)}),d=r.data;
 if(!d)return <Loading r={r} what="batch"/>;
 const std=(d.permittedTransitions??[]).filter((a:string)=>['submit','approve','return','reject','cancel'].includes(a)),has=(a:string)=>d.permittedTransitions?.includes(a),dr=d.dryRun??{};
 const download=async()=>{setBusy(true);try{await downloadCsv(`/tally-exports/${id}/download`,`${d.documentNo.replaceAll('/','-')}.xlsx`);await qc.invalidateQueries();}catch(e){message.error(errorText(e));}finally{setBusy(false);}};
 const doAck=async(v:any)=>{setBusy(true);setErr('');try{const rej=(v.rejected??[]).map((u:string)=>({voucherUid:u,reason:v.reason??'Rejected by Tally'}));await api(`/tally-exports/${id}/acknowledge`,{method:'POST',body:{expectedVersion:d.version,tallyRef:v.tallyRef,rejected:rej}});setAck(false);await qc.invalidateQueries();message.success('Tally acknowledgement recorded');}catch(e){setErr(errorText(e));}finally{setBusy(false);}};
 const refresh=async()=>{setBusy(true);try{await api(`/tally-exports/${id}/transitions`,{method:'POST',body:{expectedVersion:d.version,action:'refresh'}});await qc.invalidateQueries();message.success('Dry run repeated');}catch(e){message.error(errorText(e));}finally{setBusy(false);}};
 return <Shell title={`${d.documentNo} · Tally export`} crumb="Tally Export" sub={`${d.entity} · ${day(d.periodStart)} – ${day(d.periodEnd)} · ${d.kind==='delta'?`delta of ${d.base?.documentNo}`:'full batch'}`}
  actions={<Space wrap>{has('refresh')&&<Button icon={<SyncOutlined/>} loading={busy} onClick={refresh}>Dry run again</Button>}<Actions path={`/tally-exports/${id}`} record={{...d,permittedTransitions:std}} cfg={{submit:{label:'Submit for freeze'},approve:{label:'Freeze batch',hint:'Snapshots ledger names, voucher IDs and control totals. Re-exports are then identical.'}}}/>
   {has('export')&&<Button type="primary" icon={<FileExcelOutlined/>} loading={busy} onClick={download}>Download Excel</Button>}{has('acknowledge')&&<Button onClick={()=>{setAck(true);setErr('');form.resetFields();}}>Record Tally import</Button>}</Space>}>
  {!dr.ok&&d.status!=='approved'&&<Alert type="error" showIcon message="Dry run found problems — fix them before freezing" description={<ul style={{margin:0}}>{(dr.errors??[]).map((e:any)=><li key={e.code}>{e.message}</li>)}</ul>}/>}
  {dr.ok&&['draft','returned','in_review'].includes(d.status)&&<Alert type="success" showIcon message={`Dry run OK · ${dr.vouchers} voucher(s) · Dr ₹${money(dr.debit)} = Cr ₹${money(dr.credit)}`}/>}
  {d.reconciliation?.accepted!==undefined&&<Alert type={d.reconciliation.ties?'success':'warning'} showIcon message={`Tally import ${d.ackRef}: ${d.reconciliation.accepted} accepted, ${d.reconciliation.rejected} rejected · accepted Dr ₹${money(d.reconciliation.acceptedDebit)} vs control ₹${money(d.reconciliation.controlDebit)}`} description={d.reconciliation.rejected?'Rejected vouchers left this batch and will be picked up by the next delta batch.':undefined}/>}
  <RegisterOverview metrics={[{label:'Vouchers',value:d.control?.vouchers??dr.vouchers??0,hint:d.control?.lines?`${d.control.lines} lines`:'before freeze'},{label:'Control debit',value:`₹${money(d.control?.debit??dr.debit)}`,hint:`credit ₹${money(d.control?.credit??dr.credit)}`,tone:'blue'},{label:'Frozen',value:d.frozenAt?day(d.frozenAt):'—',hint:d.frozenAt?dt(d.frozenAt):'finance checker'},{label:'Downloads',value:d.exportCount,hint:'same file every time'}]}/>
  <Tabs items={[{key:'v',label:`Vouchers · ${d.items.length}`,children:<Card className="card"><Table size="small" rowKey="voucherUid" pagination={{pageSize:25}} dataSource={d.items} scroll={{x:1000}} columns={[{title:'Voucher ID',dataIndex:'voucherUid',render:(v:string)=><code>{v}</code>},{title:'Voucher',render:(_:any,x:any)=><Link to={`/accounts/journals/${x.voucherId}`}>{x.voucherNo}</Link>},{title:'Date',dataIndex:'date',render:day},{title:'Tally type',dataIndex:'type',render:(v:string)=>v||'—'},{title:'Amount',dataIndex:'amount',align:'right' as const,render:money},
    {title:'Status',render:(_:any,x:any)=>x.status==='accepted'?<Tag color="green">Accepted{x.tallyNo?` · ${x.tallyNo}`:''}</Tag>:x.status==='rejected'?<Tooltip title={x.error}><Tag color="red">Rejected</Tag></Tooltip>:!x.live?<Tag>Released</Tag>:<Tag>Pending</Tag>}]}/></Card>},
   {key:'m',label:`Missing mapping · ${(dr.missingMappings??[]).length}`,children:<Card className="card"><Table size="small" rowKey="accountId" pagination={false} dataSource={dr.missingMappings??[]} locale={{emptyText:'All ledgers mapped'}} columns={[{title:'Code',dataIndex:'code'},{title:'Ledger',dataIndex:'name'}]}/><Link to="/accounts/tally/mappings">Open ledger mapping</Link></Card>},
   {key:'x',label:`Posting errors · ${(dr.postingExceptions??[]).length}`,children:<Card className="card"><Table size="small" rowKey={(x:any)=>x.ref+x.error} pagination={false} dataSource={dr.postingExceptions??[]} locale={{emptyText:'None'}} columns={[{title:'Source',dataIndex:'source'},{title:'Document',dataIndex:'ref'},{title:'Error',dataIndex:'error'}]}/><Link to="/accounts/postings">Module postings</Link></Card>},
   {key:'h',label:'History',children:<Card className="card"><History items={d.history}/></Card>}]}/>
  <Modal open={ack} title="Record Tally import result" onCancel={()=>setAck(false)} footer={null} destroyOnHidden>{err&&<Alert type="error" showIcon message={err} style={{marginBottom:12}}/>}
   <Form form={form} layout="vertical" onFinish={doAck}><Form.Item name="tallyRef" label="Tally import reference / log" rules={[{required:true}]}><Input placeholder="Tally Prime import 12-Dec 11:40, 48 vouchers"/></Form.Item>
    <Form.Item name="rejected" label="Vouchers rejected by Tally" extra="Leave empty if all imported"><Select mode="multiple" options={d.items.filter((i:any)=>i.live).map((i:any)=>({value:i.voucherUid,label:`${i.voucherUid} · ${i.voucherNo}`}))}/></Form.Item>
    <Form.Item name="reason" label="Rejection reason"><Input placeholder="Ledger not found in Tally company"/></Form.Item><Button type="primary" htmlType="submit" loading={busy}>Record</Button></Form></Modal>
 </Shell>;
}

// ---- ⭐ Compliance & payment calendar ------------------------------------------------------------------------------------
const CAL_STATE:Record<string,[string,string]>={overdue:['red','Overdue'],due_soon:['orange','Due this week'],upcoming:['default','Upcoming'],filed:['green','Done']};
export function ComplianceCalendar(){
 const entity=useEntity(),qc=useQueryClient(),{message}=App.useApp(),[from,setFrom]=useState(dayjs().format('YYYY-MM')),[months,setMonths]=useState(3),[show,setShow]=useState<string>('all'),[mark,setMark]=useState<any>(null),[form]=Form.useForm();
 const qs=qsOf({entity,from,months}),r=useQuery({queryKey:['compliance',qs],queryFn:()=>api(`/tax-working/compliance?${qs}`)}),d=r.data;
 const items=(d?.items??[]).filter((x:any)=>show==='all'||(show==='pay'?x.form==='vendor_payment':show==='stat'?x.form!=='vendor_payment':x.state===show));
 const count=(s:string)=>(d?.items??[]).filter((x:any)=>x.state===s).length;
 const payDue=(d?.items??[]).filter((x:any)=>x.form==='vendor_payment'&&x.state!=='upcoming').reduce((s:number,x:any)=>s+Number(x.amount||0),0);
 const save=async(v:any)=>{try{await api('/tax-working/compliance',{method:'POST',body:{entityId:d.entity.id,form:mark.form,period:mark.period,filedOn:v.filedOn.format('YYYY-MM-DD'),ackNo:v.ackNo??'',amount:v.amount??null,note:v.note??''}});setMark(null);qc.invalidateQueries({queryKey:['compliance']});message.success('Marked as done');}catch(e){message.error(errorText(e));}};
 const undo=async(x:any)=>{try{await api(`/tax-working/compliance?entity=${d.entity.id}&form=${x.form}&period=${x.period}`,{method:'DELETE'});qc.invalidateQueries({queryKey:['compliance']});}catch(e){message.error(errorText(e));}};
 return <Shell title="Compliance & payment calendar" crumb="Compliance calendar" sub="GST, TDS, PF, ESI, PT, quarterly returns, advance tax, annual filings and vendor bill payments by due date. Accounts get a reminder 3 days before, on the day and while overdue."
  actions={<Space wrap><DatePicker picker="month" value={dayjs(`${from}-01`)} format="MMM YYYY" allowClear={false} onChange={x=>x&&setFrom(x.format('YYYY-MM'))}/><Select value={months} onChange={setMonths} style={{width:120}} options={[1,3,6,12].map(n=>({value:n,label:`${n} month${n>1?'s':''}`}))}/></Space>}>
  {!d?<Loading r={r} what="calendar"/>:<>
   <RegisterOverview metrics={[{label:'Overdue',value:count('overdue'),tone:'amber',hint:'Filings + payments'},{label:'Due this week',value:count('due_soon'),tone:'blue',hint:'Next 7 days'},{label:'Payments due / overdue',value:`₹${money(payDue)}`,hint:'Vendor bills, this week + overdue'},{label:'Done',value:count('filed'),tone:'green',hint:'Marked with ack / challan no.'}]}/>
   <Card className="card register-card"><Space wrap style={{marginBottom:12}}><Select value={show} onChange={setShow} style={{width:200}} options={[{value:'all',label:'Everything'},{value:'stat',label:'Statutory filings'},{value:'pay',label:'Vendor payments'},{value:'overdue',label:'Overdue'},{value:'due_soon',label:'Due this week'},{value:'filed',label:'Done'}]}/></Space>
    <Table size="small" rowKey={(x:any)=>x.form+x.period+(x.link??'')} pagination={{pageSize:50,hideOnSinglePage:true}} scroll={{x:900}} dataSource={items} locale={{emptyText:<Empty description="Nothing due"/>}} columns={[
     {title:'Due',dataIndex:'due',width:120,render:(v:string)=><b>{dayjs(v).format('DD MMM YYYY')}</b>},
     {title:'What',render:(_:any,x:any)=><div className="vd-name">{x.link?<Link to={x.link}>{x.label}</Link>:<span>{x.label}</span>}<small>{x.rule}</small></div>},
     {title:'For',dataIndex:'periodLabel',width:140},
     {title:'Amount',width:140,align:'right' as const,render:(_:any,x:any)=>x.amount?`₹${money(x.amount)}`:x.filing?.amount?`₹${money(x.filing.amount)}`:'—'},
     {title:'Status',width:190,render:(_:any,x:any)=><Space size={4} wrap><Tag color={CAL_STATE[x.state]?.[0]}>{CAL_STATE[x.state]?.[1]}</Tag>{x.state==='overdue'&&<small className="muted">{x.lateDays} d late</small>}{x.state!=='overdue'&&x.state!=='filed'&&<small className="muted">{x.daysLeft===0?'today':`${x.daysLeft} d`}</small>}{x.msme&&<Tag color="purple">MSME</Tag>}</Space>},
     {title:'',width:200,render:(_:any,x:any)=>x.form==='vendor_payment'?(x.link&&<Link to="/accounts/vendor-payments/new">Make payment</Link>):x.filing?<Space size={4} direction="vertical"><small>{dayjs(x.filing.filedOn).format('DD MMM')}{x.filing.ackNo?` · ${x.filing.ackNo}`:''}</small>{d.canMark&&<Button size="small" type="link" onClick={()=>undo(x)}>Undo</Button>}</Space>:d.canMark&&<Button size="small" icon={<CheckCircleOutlined/>} onClick={()=>{form.resetFields();form.setFieldsValue({filedOn:dayjs()});setMark(x);}}>Mark done</Button>}]}/></Card>
  </>}
  <Modal title={mark?`${mark.label} · ${mark.periodLabel}`:''} open={!!mark} onCancel={()=>setMark(null)} onOk={()=>form.submit()} okText="Mark done" destroyOnHidden>
   <Form form={form} layout="vertical" onFinish={save}><Form.Item name="filedOn" label="Filed / paid on" rules={[{required:true}]}><DatePicker format="DD MMM YYYY" disabledDate={c=>c.isAfter(dayjs(),'day')} style={{width:'100%'}}/></Form.Item>
    <Form.Item name="ackNo" label="ARN / acknowledgement / challan no."><Input maxLength={60}/></Form.Item><Form.Item name="amount" label="Amount paid (₹)"><InputNumber min={0} style={{width:'100%'}}/></Form.Item><Form.Item name="note" label="Note"><Input maxLength={300}/></Form.Item></Form></Modal>
 </Shell>;
}

// ---- ⭐ GSTR-2B reconciliation -------------------------------------------------------------------------------------------
const R2B:Record<string,[string,string]>={matched:['green','Matched'],mismatch:['orange','Amount differs'],only_books:['red','Not in 2B — ITC at risk'],only_2b:['blue','In 2B, not booked']};
function Gstr2bRecon({entityId,month}:{entityId?:string;month:string}){
 const {message}=App.useApp(),[busy,setBusy]=useState(false),[res,setRes]=useState<any>(null),[show,setShow]=useState('issues');
 const run=async(file:File)=>{setBusy(true);try{const b=new FormData();b.append('file',file);if(entityId)b.append('entityId',entityId);b.append('month',`${month}-01`);setRes(await api('/tax-working/gstr2b',{method:'POST',body:b}));}catch(e){message.error(errorText(e));}finally{setBusy(false);}return false;};
 const rows=(res?.rows??[]).filter((r:any)=>show==='all'||(show==='issues'?r.state!=='matched':r.state===show));
 return <Card className="card" title="GSTR-2B reconciliation" extra={<Upload accept=".json,.xlsx,.csv" showUploadList={false} beforeUpload={run}><Button icon={<UploadOutlined/>} loading={busy}>Upload GSTR-2B ({dayjs(`${month}-01`).format('MMM YYYY')})</Button></Upload>}>
  {!res?<p className="muted" style={{margin:0}}>GST portal → Returns → GSTR-2B → download <b>JSON</b> (or Excel) for this month and upload it here. Each supplier invoice is matched with posted supplier / contractor bills by GSTIN + invoice no.</p>:<>
   <RegisterOverview metrics={[{label:'ITC safe (matched)',value:`₹${money(res.summary.itcSafe)}`,tone:'green',hint:`${res.summary.matched} invoices`},{label:'ITC at risk',value:`₹${money(res.summary.itcAtRisk)}`,tone:'amber',hint:`${res.summary.onlyBooks} bills not in 2B — supplier not filed`},{label:'In 2B, not booked',value:`₹${money(res.summary.itcNotBooked)}`,hint:`${res.summary.only2b} invoices`},{label:'Amount differs',value:res.summary.mismatch,hint:'Check rate / taxable'}]}/>
   <Space style={{margin:'12px 0'}}><Select value={show} onChange={setShow} style={{width:220}} options={[{value:'issues',label:'Needs action'},{value:'only_books',label:'Not in 2B (ITC at risk)'},{value:'only_2b',label:'In 2B, not booked'},{value:'mismatch',label:'Amount differs'},{value:'matched',label:'Matched'},{value:'all',label:'All'}]}/></Space>
   <Table size="small" rowKey={(r:any)=>r.state+r.gstin+r.invoiceNo} pagination={{pageSize:50,hideOnSinglePage:true}} scroll={{x:1000}} dataSource={rows} columns={[
    {title:'Status',width:190,render:(_:any,r:any)=><Tag color={R2B[r.state][0]}>{R2B[r.state][1]}</Tag>},
    {title:'Supplier',render:(_:any,r:any)=><div className="vd-name"><span>{r.supplier||'—'}</span><small>{r.gstin}</small></div>},
    {title:'Invoice',render:(_:any,r:any)=><div className="vd-name"><span>{r.invoiceNo}</span><small>{r.date?dayjs(r.date).format('DD MMM YYYY'):''}</small></div>},
    {title:'Tax in 2B',dataIndex:'tax2b',align:'right' as const,render:money},{title:'Tax in books',dataIndex:'taxBooks',align:'right' as const,render:money},
    {title:'Bill',render:(_:any,r:any)=>r.link?<Link to={r.link}>{r.documentNo}</Link>:'—'},{title:'Action',dataIndex:'note'}]}/></>}
 </Card>;
}


// ---- ⭐ GST reverse charge (RCM) register ------------------------------------------------------------------------------
function RcmRegister({entityId,month}:{entityId?:string;month:string}){
 const {message,modal}=App.useApp(),qc=useQueryClient(),[open,setOpen]=useState(false),[busy,setBusy]=useState(false),[form]=Form.useForm();
 const q=useQuery({queryKey:['rcm',entityId,month],queryFn:()=>api<any>(`/tax-working/rcm?month=${month}${entityId?`&entity=${entityId}`:''}`)});
 const d=q.data,ent=entityId?`&entity=${entityId}`:'';
 const reload=()=>{qc.invalidateQueries({queryKey:['rcm']});qc.invalidateQueries({queryKey:['tax']});};
 const add=async(v:any)=>{setBusy(true);try{await api('/tax-working/rcm',{method:'POST',body:{...v,entityId,supplyDate:v.supplyDate||`${month}-01`}});message.success('Self-invoice created');setOpen(false);form.resetFields();reload();}catch(e){message.error(errorText(e));}finally{setBusy(false);}};
 const paid=(r:any)=>{let v='';modal.confirm({title:`Challan for ${r.selfInvoiceNo}`,content:<Input placeholder="CPIN / CIN" onChange={e=>v=e.target.value}/>,onOk:async()=>{await api(`/tax-working/rcm?id=${r.id}${ent}`,{method:'PATCH',body:{paidChallan:v}});reload();}});};
 const del=async(r:any)=>{try{await api(`/tax-working/rcm?id=${r.id}${ent}`,{method:'DELETE'});reload();}catch(e){message.error(errorText(e));}};
 const cat=Form.useWatch('category',form),c=d?.categories?.find((x:any)=>x.value===cat);
 return <Card className="card" title="Reverse charge (RCM)" extra={d?.canEdit&&<Button icon={<PlusOutlined/>} onClick={()=>setOpen(true)}>Add RCM supply</Button>}>
  {d&&<RegisterOverview metrics={[{label:'RCM tax (pay in cash) · 3.1(d)',value:`₹${money(d.summary.liability)}`,tone:'amber',hint:`On ₹${money(d.summary.taxable)}`},{label:'ITC claimable · 4A(3)',value:`₹${money(d.summary.itc)}`,tone:'green',hint:'Same return'},{label:'Challan pending',value:String(d.summary.unpaid),tone:d.summary.unpaid?'amber':'green',hint:'Self-invoices'}]}/>}
  <Table size="small" rowKey="id" loading={q.isLoading} pagination={{pageSize:20,hideOnSinglePage:true}} scroll={{x:900}} dataSource={d?.rows??[]} style={{marginTop:12}} columns={[
   {title:'Self-invoice',render:(_:any,r:any)=><div className="vd-name"><span>{r.selfInvoiceNo}</span><small>{dayjs(r.date).format('DD MMM YYYY')}</small></div>},
   {title:'Supplier',render:(_:any,r:any)=><div className="vd-name"><span>{r.supplier}</span><small>{r.categoryLabel}</small></div>},
   {title:'Taxable',dataIndex:'taxable',align:'right' as const,render:money},{title:'Rate',dataIndex:'rate',render:(v:string)=>`${Number(v)}%`},
   {title:'Tax',dataIndex:'tax',align:'right' as const,render:money},{title:'ITC',dataIndex:'itcEligible',render:(v:boolean)=>v?<Tag color="green">Yes</Tag>:<Tag>No</Tag>},
   {title:'Challan',render:(_:any,r:any)=>r.paidChallan?<Tag color="green">{r.paidChallan}</Tag>:d?.canEdit?<Button size="small" onClick={()=>paid(r)}>Mark paid</Button>:<Tag color="orange">Pending</Tag>},
   {title:'',width:40,render:(_:any,r:any)=>d?.canEdit&&!r.paidChallan&&<Button size="small" type="text" danger icon={<DeleteOutlined/>} onClick={()=>del(r)}/>}]}/>
  <Modal open={open} title="Add RCM supply" onCancel={()=>setOpen(false)} onOk={()=>form.submit()} confirmLoading={busy} destroyOnHidden>
   <Form form={form} layout="vertical" onFinish={add} initialValues={{category:'gta',supplyDate:dayjs().format('YYYY-MM') === month?dayjs().format('YYYY-MM-DD'):`${month}-01`}}>
    <Form.Item name="category" label="Type" rules={[{required:true}]}><Select options={(d?.categories??[]).map((x:any)=>({value:x.value,label:`${x.label} · ${Number(x.rate)}%`}))}/></Form.Item>
    <Form.Item name="supplier" label="Supplier" rules={[{required:true}]}><Input/></Form.Item>
    <Space wrap><Form.Item name="taxable" label="Taxable value (₹)" rules={[{required:true}]}><InputNumber min={1} style={{width:180}}/></Form.Item>
     <Form.Item name="supplyDate" label="Date"><Input type="date"/></Form.Item>
     <Form.Item name="supplierState" label="Supplier state code" tooltip="Same as ours → CGST+SGST; other → IGST"><Input maxLength={2} style={{width:90}} placeholder="08"/></Form.Item></Space>
    <Form.Item name="invoiceRef" label="Supplier bill / LR no."><Input/></Form.Item>
    {c&&<p className="muted" style={{margin:0}}>GST {Number(c.rate)}% · ITC {c.itc?'claimable':'not available'}</p>}
   </Form></Modal>
 </Card>;
}

// ---- ⭐ TL-02 Tally import --------------------------------------------------------------------------------------------
const TI_STATE:Record<string,[string,string]>={ready:['blue','Preview'],applying:['gold','Posting…'],applied:['green','Imported'],failed:['red','Failed']};
const TI_ACT:Record<string,[string,string]>={create:['blue','New ledger'],match:['green','Matched'],retained:['purple','Retained earnings'],unknown:['red','Group not recognised']};
function TallyPreview({imp,onDone}:{imp:any;onDone:()=>void}){
 const {message}=App.useApp(),[busy,setBusy]=useState(false),[booksFrom,setBooksFrom]=useState(dayjs(`${dayjs().month()>=3?dayjs().year():dayjs().year()-1}-04-01`)),[show,setShow]=useState('all');
 const s=imp.summary??{},res=imp.result??{},masters=imp.kind==='masters';
 const apply=async()=>{setBusy(true);try{const x:any=await api(`/tally-imports/${imp.id}/apply`,{method:'POST',body:masters?{booksFrom:booksFrom.format('YYYY-MM-DD')}:{}});message.success(x.status==='applying'?'Posting in the background — this page refreshes by itself':'Imported');onDone();}catch(e){message.error(errorText(e));}finally{setBusy(false);}};
 const rows=(imp.rows??[]).filter((r:any)=>show==='all'||r.action===show);
 return <Space direction="vertical" className="full-width">
  {masters?<RegisterOverview metrics={[{label:'Ledgers',value:s.ledgers,hint:`${s.groups} Tally groups`},{label:'New ledgers',value:s.create,hint:`${s.match} already in BridgeLink`},{label:'Group not recognised',value:s.unknown,tone:s.unknown?'amber':'slate',hint:'skipped'},
    {label:'Opening Dr / Cr',value:`₹${money(s.openingDr)}`,hint:`Cr ₹${money(s.openingCr)}`},{label:'Difference',value:`₹${money(s.difference)}`,tone:Number(s.difference)?'amber':'green',hint:Number(s.difference)?'goes to a difference ledger':'opening tallies'}]}/>
   :<RegisterOverview metrics={[{label:'Vouchers',value:s.vouchers,hint:s.from?`${day(s.from)} – ${day(s.to)}`:''},{label:'Ready to post',value:s.ready,tone:'green',hint:`₹${money(s.amount)}`},{label:'With issues',value:s.withIssues,tone:s.withIssues?'amber':'slate',hint:'not posted'},
    {label:'Already imported',value:s.alreadyImported,hint:'skipped'},{label:'Skipped in file',value:Object.values(s.skipped??{}).reduce((a:number,b:any)=>a+Number(b),0) as number,hint:Object.entries(s.skipped??{}).map(([k,v])=>`${v} ${k}`).join(' · ')||'—'}]}/>}
  {imp.status==='ready'&&<Card className="card" size="small"><Space wrap>
   {masters&&<><span>Books beginning from (Tally)</span><DatePicker value={booksFrom} onChange={v=>v&&setBooksFrom(v)} format="DD MMM YYYY" allowClear={false}/></>}
   <Button type="primary" icon={<CheckCircleOutlined/>} loading={busy} disabled={!masters&&!s.ready} onClick={apply}>{masters?`Create ${s.create} ledgers & post opening`:`Post ${s.ready} vouchers`}</Button>
   {masters&&<Typography.Text type="secondary">Opening is posted on {booksFrom.subtract(1,'day').format('DD MMM YYYY')}.</Typography.Text>}</Space></Card>}
  {imp.status==='applying'&&<Alert type="info" showIcon icon={<SyncOutlined spin/>} message="Posting vouchers in the background…"/>}
  {imp.status==='failed'&&<Alert type="error" showIcon message={res.error||'Import failed'}/>}
  {imp.status==='applied'&&<Alert type="success" showIcon message={masters?`${res.created} ledgers created · ${res.mapped} mapped${res.opening?` · opening ${res.opening.voucher} ₹${money(res.opening.total)} on ${day(res.opening.date)}`:''}`:`${res.posted} vouchers posted${res.alreadyImported?` · ${res.alreadyImported} already imported`:''}${res.failedCount?` · ${res.failedCount} not posted`:''}`}
   description={res.opening?.difference?'Tally opening did not tally — the difference sits in “Difference in opening balances (Tally)”. Clear it with a journal.':undefined}/>}
  {!masters&&s.missingLedgers?.length>0&&<Alert type="warning" showIcon message={`${s.missingLedgers.length} Tally ledgers are not in BridgeLink yet`} description={<>Import the masters file first, then upload this day book again. {s.missingLedgers.slice(0,8).map((x:any)=><Tag key={x.ledger} style={{marginTop:4}}>{x.ledger} ({x.vouchers})</Tag>)}</>}/>}
  {masters?<Card className="card register-card" size="small" title="Ledgers" extra={<Select size="small" value={show} onChange={setShow} style={{width:200}} options={[{value:'all',label:'All'},...Object.entries(TI_ACT).map(([k,[,l]])=>({value:k,label:l}))]}/>}>
    <Table size="small" rowKey="name" dataSource={rows} pagination={{defaultPageSize:50,showSizeChanger:true,pageSizeOptions:[50,100,500]}} columns={[{title:'Tally ledger',dataIndex:'name'},{title:'Tally group',render:(_:any,r:any)=>r.chain?.length?r.chain.join(' › '):r.parent},
     {title:'BridgeLink group',dataIndex:'groupName'},{title:'Opening',align:'right' as const,render:(_:any,r:any)=>Number(r.opening)?`${money(Math.abs(Number(r.opening)))} ${Number(r.opening)<0?'Dr':'Cr'}`:'—'},
     {title:'Action',render:(_:any,r:any)=><Tooltip title={r.note}><Tag color={TI_ACT[r.action]?.[0]}>{TI_ACT[r.action]?.[1]??r.action}</Tag></Tooltip>}]}/></Card>
   :<Card className="card register-card" size="small" title={`Issues (${(imp.result?.failed??s.issues??[]).length})`}>
    <Table size="small" rowKey={(r:any)=>`${r.date}-${r.type}-${r.no}-${r.problem}`} dataSource={imp.result?.failed??s.issues??[]} pagination={{defaultPageSize:20,hideOnSinglePage:true}}
     columns={[{title:'Date',dataIndex:'date',render:day},{title:'Type',dataIndex:'type'},{title:'No.',dataIndex:'no'},{title:'Problem',dataIndex:'problem'}]} locale={{emptyText:'No issues'}}/>
    {s.byType?.length>0&&<div style={{marginTop:8}}>{s.byType.map((t:any)=><Tag key={t.type}>{t.type} · {t.count}</Tag>)}</div>}</Card>}
 </Space>;
}
export function TallyImport(){
 const entity=useEntity(),qc=useQueryClient(),{message}=App.useApp(),[openId,setOpenId]=useState<string>(),[busy,setBusy]=useState<string>();
 const r=useQuery({queryKey:['tally-imports'],queryFn:()=>api<any>('/tally-imports'),refetchInterval:q=>(q.state.data as any)?.items?.some((x:any)=>x.status==='applying')?5000:false});
 const ents=r.data?.entities??[],[ent,setEnt]=useState<string>();const eid=ent??(ents.find((e:any)=>e.id===entity)?.id||ents[0]?.id);
 const one=useQuery({queryKey:['tally-import',openId],queryFn:()=>api<any>(`/tally-imports/${openId}`),enabled:!!openId,refetchInterval:q=>(q.state.data as any)?.status==='applying'?5000:false});
 const send=(kind:string)=>async(file:File)=>{setBusy(kind);try{const b=new FormData();b.append('file',file);b.append('kind',kind);b.append('entityId',eid);const x:any=await api('/tally-imports/upload',{method:'POST',body:b});setOpenId(x.id);qc.invalidateQueries({queryKey:['tally-imports']});}catch(e){message.error(errorText(e));}finally{setBusy(undefined);}return false;};
 const done=()=>{qc.invalidateQueries({queryKey:['tally-imports']});qc.invalidateQueries({queryKey:['tally-import',openId]});};
 const step=(n:number,kind:string,title:string,how:ReactNode)=><Card className="card" size="small" title={<Space><Tag color="blue">{n}</Tag>{title}</Space>} extra={<Upload accept=".xml" showUploadList={false} beforeUpload={send(kind)} disabled={!eid}><Button type="primary" icon={<UploadOutlined/>} loading={busy===kind}>Upload XML</Button></Upload>}>
  <div className="muted" style={{fontSize:13}}>{how}</div></Card>;
 return <Shell title="Import from Tally" crumb="Tally Export" sub="Bring Tally's ledgers, opening balances and this year's vouchers into BridgeLink. Each file is previewed first; nothing posts until you confirm. The same voucher is never imported twice."
  actions={ents.length>1&&<Select value={eid} onChange={setEnt} style={{minWidth:200}} options={ents.map((e:any)=>({value:e.id,label:`${e.code} · ${e.name}`}))}/>}>
  <div style={{display:'grid',gridTemplateColumns:'repeat(auto-fit,minmax(320px,1fr))',gap:16}}>
   {step(1,'masters','Ledgers & opening balances',<>Tally Prime: <b>Gateway → Display More Reports → List of Accounts → Alt+E Export</b> → File format <b>XML (Data Interchange)</b>, Type of masters <b>All Masters</b>. Note the <b>“Books beginning from”</b> date (Company → Alter).</>)}
   {step(2,'vouchers','Vouchers (Day Book)',<>Tally Prime: <b>Gateway → Day Book → F2 period</b> (books beginning to today) <b>→ Alt+E Export</b> → <b>XML (Data Interchange)</b>. Large books: export quarter-wise and upload each file.</>)}
  </div>
  {openId&&(one.data?<Card className="card" title={<Space>{one.data.kind==='masters'?'Ledgers & opening':'Day Book'} · {one.data.fileName}<Tag color={TI_STATE[one.data.status]?.[0]}>{TI_STATE[one.data.status]?.[1]}</Tag></Space>} extra={<Button size="small" onClick={()=>setOpenId(undefined)}>Close</Button>}>
   <TallyPreview imp={one.data} onDone={done}/></Card>:<Card loading/>)}
  <Card className="card register-card" size="small" title="Uploads">
   <Table size="small" rowKey="id" loading={r.isLoading} dataSource={r.data?.items??[]} pagination={{defaultPageSize:20,hideOnSinglePage:true}} locale={{emptyText:'No Tally file uploaded yet'}} columns={[
    {title:'File',render:(_:any,x:any)=><a onClick={()=>setOpenId(x.id)}>{x.fileName}</a>},{title:'Company',dataIndex:'entity'},{title:'Type',dataIndex:'kind',render:(v:string)=>v==='masters'?'Ledgers & opening':'Day Book'},
    {title:'Rows',render:(_:any,x:any)=>x.kind==='masters'?`${x.summary?.ledgers} ledgers`:`${x.summary?.vouchers} vouchers`},
    {title:'Result',render:(_:any,x:any)=>x.status==='applied'?(x.kind==='masters'?`${x.result?.created} created`:`${x.result?.posted} posted`):'—'},
    {title:'By',render:(_:any,x:any)=><>{x.createdBy}<br/><small className="muted">{dt(x.createdAt)}</small></>},{title:'State',dataIndex:'status',render:(v:string)=><Tag color={TI_STATE[v]?.[0]}>{TI_STATE[v]?.[1]??v}</Tag>}]}/></Card>
 </Shell>;
}

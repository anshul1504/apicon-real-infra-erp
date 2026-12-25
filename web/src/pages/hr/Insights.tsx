import {useState} from 'react';
import dayjs from 'dayjs';
import { Alert, App, Button, Card, Descriptions, Empty, Input, List, Select, Space, Tag } from 'antd';
import { Table } from '../../components/DataTable';
import {DownloadOutlined} from '@ant-design/icons';
import {Link} from 'react-router-dom';
import {useQuery} from '@tanstack/react-query';
import {api,errorText} from '../../lib/api';
import PageHeader from '../../components/PageHeader';
import RegisterOverview from '../../components/RegisterOverview';
import {downloadCsv} from '../contracts/WorkOrders';
import {CRUMB,label,inr,dt,opt,qsOf} from './Hr';

const pay=(p:any,k:string)=>!p?'—':p.suppressed?<Tag>Restricted</Tag>:inr(p[k]);

// ---- HR-16 dashboard -------------------------------------------------------------------------------------------------------
export function HrDashboard(){
 const r=useQuery({queryKey:['hr-dashboard'],queryFn:()=>api('/hr-dashboard')}),d=r.data;
 if(!d)return <Alert type={r.error?'error':'info'} message={r.error?errorText(r.error):'Loading dashboard…'}/>;
 const s=d.self,reqs=s?Object.entries(s.requests).flatMap(([k,v]:any)=>v.map((x:any)=>({...x,kind:k}))):[];
 return <Space direction="vertical" className="full-width"><PageHeader title="HR dashboard" sub={`Your own records${d.queue.length||d.exceptions.length?', your approval queue and HR exceptions in your scope':''} · as of ${dt(d.asOf)}`} crumbs={[CRUMB,{label:'Dashboard'}]}/>
 {s&&<><RegisterOverview metrics={[{label:`Present (${s.attendance.month})`,value:`${s.attendance.present} / ${s.attendance.workingDays}`,hint:s.attendance.checkedIn?'Checked in now':s.attendance.today?label(s.attendance.today):undefined},
   {label:'Leave taken',value:s.attendance.leave},{label:'Claims to be paid',value:inr(s.claimsToBePaid)},{label:'Insurance policies',value:s.cover}] as any}/>
  <div style={{display:"grid",gridTemplateColumns:"repeat(auto-fit,minmax(320px,1fr))",gap:16,alignItems:"start"}}><Card className="card" title="Leave balances" extra={<Link to="/hr/leaves">Apply</Link>}>{s.leaveBalances.length?<Descriptions size="small" column={1} items={s.leaveBalances.map((b:any)=>({label:b.name,children:b.available??'—'}))}/>:<Empty/>}</Card>
  <Card className="card" title="My payslips" extra={<Link to="/hr/payslips">All</Link>}><List size="small" dataSource={s.payslips} locale={{emptyText:'No published slips'}} renderItem={(x:any)=><List.Item><Link to={x.link}>{x.month}</Link><b>{inr(x.net)}</b></List.Item>}/></Card>
  <Card className="card" title="My open requests"><List size="small" dataSource={reqs} locale={{emptyText:'Nothing pending'}} renderItem={(x:any)=><List.Item><Link to={x.link}>{x.documentNo}</Link><span>{label(x.kind)} · {label(x.status)}</span></List.Item>}/></Card>
  <Card className="card" title="Review & parking"><List size="small" dataSource={[...s.evaluation.map((e:any)=>({t:<Link to={e.link}>{e.cycle}</Link>,v:e.acknowledge?<Tag color="gold">Acknowledge</Tag>:label(e.status)})),...s.parking.map((p:any)=>({t:`Bay ${p.bay} · ${p.building}`,v:`${p.vehicle} till ${p.until}`}))]} locale={{emptyText:'—'}} renderItem={(x:any)=><List.Item>{x.t}<span>{x.v}</span></List.Item>}/></Card></div></>}
 {d.queue.length>0&&<Card className="card" title={`Awaiting your decision (${d.queue.length})`}><Table rowKey="link" size="small" dataSource={d.queue} pagination={false} columns={[{title:'Document',render:(_:any,x:any)=><Link to={x.link}>{x.documentNo}</Link>},{title:'Type',dataIndex:'resource',render:label},{title:'Employee',dataIndex:'employee'},{title:'Stage',dataIndex:'stage'},{title:'Due',render:(_:any,x:any)=><span style={{color:x.overdue?'#DC3545':undefined}}>{dt(x.dueAt)}</span>}]}/></Card>}
 {d.exceptions.length>0&&<Card className="card" title="HR exceptions" extra={d.widgets.includes('mis')&&<Link to="/hr/mis">Open MIS</Link>}><Space wrap>{d.exceptions.map((x:any)=><Link key={x.code} to={x.link}><Card size="small" style={{width:220,borderColor:x.tone==='red'?'#DC3545':'#FFB539'}}><b style={{fontSize:22}}>{x.count}</b><div>{x.label}</div></Card></Link>)}</Space></Card>}
 {!s&&!d.queue.length&&!d.exceptions.length&&<Card className="card"><Empty description="Nothing needs your attention"/></Card>}</Space>;
}

// ---- HR-15 MIS -------------------------------------------------------------------------------------------------------------
export function HrMis(){
 const {message}=App.useApp(),ch=useQuery({queryKey:['hr-mis-choices'],queryFn:()=>api('/hr-mis/choices'),retry:false});
 const [f,setF]=useState<any>({from:dayjs().subtract(5,'month').format('YYYY-MM'),to:dayjs().format('YYYY-MM'),by:'department'});
 const qs=qsOf(f),r=useQuery({queryKey:['hr-mis',qs],queryFn:()=>api(`/hr-mis?${qs}`),enabled:!!ch.data,retry:false}),d=r.data;
 if(ch.error)return <Alert type="warning" showIcon message="HR MIS is restricted to HR managers and management." description={errorText(ch.error)}/>;
 const last=d?.months?.[d.months.length-1];
 return <Space direction="vertical" className="full-width"><PageHeader title="HR MIS" sub="Headcount, attrition, attendance, leave, overtime and (for payroll-authorised roles) payroll totals. Every figure shows its snapshot and denominator; small groups never show payroll." crumbs={[CRUMB,{label:'HR MIS'}]}
  actions={<Button icon={<DownloadOutlined/>} onClick={()=>downloadCsv(`/hr-mis/export?${qs}`,'hr-mis.csv').catch(e=>message.error(errorText(e)))}>Export CSV</Button>}/>
 <Card className="card"><Space wrap><Select placeholder="Company" style={{width:220}} value={f.entity} onChange={v=>setF({...f,entity:v})} options={(ch.data?.entities??[]).map((e:any)=>({value:e.id,label:e.name}))}/>
  <Input type="month" value={f.from} onChange={e=>setF({...f,from:e.target.value})}/><Input type="month" value={f.to} onChange={e=>setF({...f,to:e.target.value})}/>
  <Select allowClear placeholder="Project / site" style={{width:200}} value={f.project} onChange={v=>setF({...f,project:v})} options={[{value:'HO',label:'Head office'},...(ch.data?.projects??[]).map((p:any)=>({value:p.id,label:`${p.code} · ${p.name}`}))]}/>
  <Select allowClear placeholder="Department" style={{width:170}} value={f.department} onChange={v=>setF({...f,department:v})} options={opt(ch.data?.departments)}/>
  <Select style={{width:170}} value={f.by} onChange={v=>setF({...f,by:v})} options={[{value:'department',label:'By department'},{value:'project',label:'By project'},{value:'grade',label:'By grade'},{value:'type',label:'By employment type'}]}/></Space></Card>
 {r.error&&<Alert type="error" message={errorText(r.error)}/>}
 {d&&<><Alert type="info" showIcon message={`Snapshot ${dt(d.asOf)} · ${d.entity.name} · population ${d.population}${d.payrollVisible?'':' · payroll restricted'}`} description={<ul style={{margin:0,paddingLeft:18}}>{d.notes.map((n:string)=><li key={n}>{n}</li>)}</ul>}/>
  {last&&<RegisterOverview metrics={[{label:`Headcount (${last.label})`,value:last.closing,hint:`+${last.joiners} / −${last.leavers}`},{label:'Attrition',value:last.attritionPct?`${last.attritionPct}%`:'—',hint:`of avg ${last.attritionDenominator}`},
   {label:'Attendance',value:last.attendancePct?`${last.attendancePct}%`:'—',hint:`${last.employeeDays} employee-days`},{label:'OT hours',value:last.otHours},...(d.payrollVisible?[{label:'Gross payroll',value:last.payroll?.suppressed?'Restricted':inr(last.payroll?.gross)}]:[])] as any}/>}
  <Card className="card" title="Monthly trend"><Table rowKey="month" size="small" pagination={false} scroll={{x:1100}} dataSource={d.months} columns={[{title:'Month',dataIndex:'label'},{title:'Opening',dataIndex:'opening'},{title:'Joiners',dataIndex:'joiners'},{title:'Leavers',dataIndex:'leavers'},{title:'Closing',dataIndex:'closing'},
   {title:'Attrition %',render:(_:any,x:any)=>x.attritionPct?`${x.attritionPct} (÷${x.attritionDenominator})`:'—'},{title:'Attendance %',render:(_:any,x:any)=>x.attendancePct?`${x.attendancePct} (${x.presentDays}/${x.employeeDays})`:'—'},
   {title:'Leave days',render:(_:any,x:any)=><span title={Object.entries(x.leaveByType).map(([k,v])=>`${k}: ${v}`).join(', ')}>{x.leaveDays}</span>},{title:'Absent',dataIndex:'absentDays'},{title:'OT h',dataIndex:'otHours'},
   ...(d.payrollVisible?[{title:'Gross',render:(_:any,x:any)=>pay(x.payroll,'gross')},{title:'Net',render:(_:any,x:any)=>pay(x.payroll,'net')},{title:'Employer cost',render:(_:any,x:any)=>pay(x.payroll,'employerCost')}]:[])]}/></Card>
  <Card className="card" title={`Breakdown ${label(d.by)} — ${d.to}`}><Table rowKey="key" size="small" pagination={false} dataSource={d.breakdown} columns={[{title:label(d.by),dataIndex:'key',render:(v:string)=>label(v)},{title:'Headcount',dataIndex:'headcount'},{title:'Leavers',dataIndex:'leavers'},
   ...(d.payrollVisible?[{title:'Gross payroll',render:(_:any,x:any)=>pay(x.payroll,'gross')}]:[])]}/><small className="muted">Groups under {d.minGroup} people never show payroll.</small></Card></>}</Space>;
}

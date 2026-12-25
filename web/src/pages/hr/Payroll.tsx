import {useEffect,useState} from 'react';
import dayjs from 'dayjs';
import { Alert, App, Button, Card, Descriptions, Drawer, Empty, Form, Input, InputNumber, Modal, Select, Space, Switch, Tabs, Tag, Tooltip } from 'antd';
import { Table } from '../../components/DataTable';
import {DownloadOutlined,EditOutlined,LockOutlined,PlusOutlined,PrinterOutlined,ReloadOutlined,StopOutlined} from '@ant-design/icons';
import {Link,useNavigate,useParams} from 'react-router-dom';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {api,errorText,newKey} from '../../lib/api';
import {useCtx,useRecordContext} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import DocSteps from '../../components/DocSteps';
import RegisterOverview from '../../components/RegisterOverview';
import RecordAttachments from '../../components/RecordAttachments';
import PrintDoc,{PrintState} from '../../components/PrintDoc';
import {ApprovalHistory} from '../contracts/WorkOrders';
import {CRUMB,label,inr,day,dt,tag,opt,nullify,qsOf,Loading,useExport,DocCell,Actions,useSave,Register,EmpCell} from './Hr';

const LOAN:Record<string,string>={loan:'Staff loan',salary_advance:'Salary advance',festival_advance:'Festival advance',site_advance:'Site / imprest advance'};
const REV:Record<string,string>={pause:'Pause recovery',resume:'Resume recovery',reschedule:'Change instalment',settle:'Early settlement'};
const CODE:Record<string,string>={arrear:'Arrears',bonus:'Bonus',incentive:'Incentive',reimbursement:'Reimbursement',night_allowance:'Night-pour allowance',site_allowance:'Site allowance',other_earning:'Other earning',
 tds:'TDS (income tax)',canteen:'Canteen',recovery:'Recovery',other_deduction:'Other deduction'};
const LINE:Record<string,string>={ok:'green',exception:'red',hold:'default'};
const sum=(xs:any[],k:string)=>xs.reduce((a,x)=>a+Number(x[k]??0),0);
const excTags=(xs:any[]=[])=>xs.length?<Space size={4} wrap>{xs.map((x:any)=><Tag key={x.code} color={x.blocking?'red':'gold'}>{x.label}</Tag>)}</Space>:<span className="muted">—</span>;

// ---- HR-12 payroll runs ----------------------------------------------------------------------------------------------------
function NewRun({open,onClose}:{open:boolean;onClose:()=>void}){
 const [form]=Form.useForm(),nav=useNavigate(),{entity}=useCtx(),[key]=useState(newKey),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const ch=useQuery({queryKey:['payroll-run-choices'],queryFn:()=>api('/payroll-runs/choices'),enabled:open});
 useEffect(()=>{if(ch.data&&!form.getFieldValue('entityId'))form.setFieldValue('entityId',(ch.data.entities.find((e:any)=>e.id===entity?.id)??ch.data.entities[0])?.id);},[ch.data]);
 const go=async(v:any)=>{setBusy(true);setError('');try{const d=await api('/payroll-runs',{method:'POST',body:v,idempotencyKey:key});nav(`/hr/payroll/${d.id}`);}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 return <Modal open={open} onCancel={onClose} title="Generate payroll run" footer={null} destroyOnHidden>{error&&<Alert type="error" showIcon message={error} style={{marginBottom:12}}/>}
 <Alert type="info" showIcon style={{marginBottom:12}} message="A regular run reads the frozen attendance month, approved OT and active loans. Use a supplementary run for arrears / corrections after the regular run is posted."/>
 <Form form={form} layout="vertical" onFinish={go} initialValues={{month:dayjs().subtract(1,'month').format('YYYY-MM'),kind:'regular'}}>
  <Form.Item name="entityId" label="Company" rules={[{required:true}]}><Select options={(ch.data?.entities??[]).map((e:any)=>({value:e.id,label:e.name}))}/></Form.Item>
  <Form.Item name="month" label="Month" rules={[{required:true}]}><Input type="month" max={dayjs().format('YYYY-MM')}/></Form.Item>
  <Form.Item name="kind" label="Run type"><Select options={[{value:'regular',label:'Regular (monthly)'},{value:'supplementary',label:'Supplementary (arrears / corrections)'}]}/></Form.Item>
  <Form.Item name="remarks" label="Remarks"><Input maxLength={500}/></Form.Item>
  <Button type="primary" htmlType="submit" loading={busy}>Generate preview</Button></Form></Modal>;
}

export function PayrollRuns(){
 const [open,setOpen]=useState(false),[status,setStatus]=useState<string>();
 return <><Register title="Payroll" crumb="Payroll" path="/payroll-runs" qkey="payroll-runs" extraQs={{status}} sub="Monthly salary from locked inputs: frozen attendance, approved OT, loans and signed-off statutory rules. Preview → resolve exceptions → lock → payroll checker → finance posts one balanced journal (by project) → slips published."
  actions={<Button type="primary" icon={<PlusOutlined/>} onClick={()=>setOpen(true)}>Generate run</Button>}
  filters={<Select allowClear placeholder="Any state" value={status} onChange={setStatus} style={{width:180}} options={opt(['draft','in_review','returned','approved','posted','published','reversed'])}/>}
  metrics={(rows)=>[{label:'Awaiting checker',value:rows.filter(x=>x.status==='in_review').length,tone:'amber'},{label:'Approved, not posted',value:rows.filter(x=>x.status==='approved').length,tone:'amber'},
   {label:'Net paid (published)',value:inr(sum(rows.filter(x=>x.status==='published').map(x=>x.totals),'net'))},{label:'Employer cost (published)',value:inr(sum(rows.filter(x=>x.status==='published').map(x=>x.totals),'employerCost'))}]}
  cols={[{title:'Run',render:(_:any,x:any)=><DocCell to={`/hr/payroll/${x.id}`} d={x} sub={`${x.month} · ${label(x.kind)}`}/>},{title:'Company',dataIndex:'entity'},{title:'Employees',render:(_:any,x:any)=>x.totals?.employees??'—'},
   {title:'Gross',render:(_:any,x:any)=>inr(x.totals?.gross)},{title:'Deductions',render:(_:any,x:any)=>inr(x.totals?.deductions)},{title:'Net pay',render:(_:any,x:any)=><b>{inr(x.totals?.net)}</b>},
   {title:'Exceptions',render:(_:any,x:any)=>x.totals?.blocking?<Tag color="red">{x.totals.blocking} blocking</Tag>:x.totals?.exceptions?<Tag color="gold">{x.totals.exceptions}</Tag>:'—'},{title:'State',dataIndex:'status',render:tag}]}/>
 <NewRun open={open} onClose={()=>setOpen(false)}/></>;
}

function Slip({d}:{d:any}){
 const rows=(xs:any[])=>xs.map((x:any,i:number)=>({key:i,...x}));
 const cols=[{title:'Component',dataIndex:'label'},{title:'Amount',dataIndex:'amount',align:'right' as const,render:(v:string)=>inr(v)}];
 return <Space direction="vertical" className="full-width">
 <Descriptions bordered size="small" column={{xs:1,md:3}} items={[{label:'Month days',children:d.monthDays},{label:'Paid days',children:d.paidDays},{label:'LOP days',children:d.lopDays},{label:'OT hours',children:d.otHours},
  {label:'PF wages',children:inr(d.pfWages)},{label:'ESI wages',children:inr(d.esiWages)},{label:'Project split',span:3,children:(d.projects??[]).map((p:any)=>`${p.code}: ${p.days} d`).join(' · ')||'—'}]}/>
 <div className="wo-form-grid" style={{alignItems:"start"}}><Card size="small" title="Earnings" className="nested-card"><Table size="small" pagination={false} dataSource={rows(d.earningLines)} columns={cols} summary={()=><Table.Summary.Row><Table.Summary.Cell index={0}><b>Gross</b></Table.Summary.Cell><Table.Summary.Cell index={1} align="right"><b>{inr(d.gross)}</b></Table.Summary.Cell></Table.Summary.Row>}/></Card>
 <Card size="small" title="Deductions" className="nested-card"><Table size="small" pagination={false} dataSource={rows(d.deductionLines)} columns={cols} summary={()=><Table.Summary.Row><Table.Summary.Cell index={0}><b>Total</b></Table.Summary.Cell><Table.Summary.Cell index={1} align="right"><b>{inr(d.deductions)}</b></Table.Summary.Cell></Table.Summary.Row>}/></Card>
 <Card size="small" title="Employer contributions" className="nested-card"><Table size="small" pagination={false} dataSource={rows(d.employerLines)} columns={cols}/></Card></div>
 <Alert type="success" showIcon message={<b>Net pay {inr(d.net)}</b>} description={d.rates?`Frozen rates: basic ${inr(d.rates.basic)} · gross ${inr(d.rates.grossMonthly)}/month · ${d.rates.calcVersion}${d.rates.epsStopped?` · EPS stopped (${d.rates.epsStopped})`:''}`:undefined}/>
 {d.exceptions?.length>0&&<Alert type="warning" showIcon message={excTags(d.exceptions)}/>}</Space>;
}

function AdjustModal({run,open,onClose}:{run:any;open:boolean;onClose:()=>void}){
 const [form]=Form.useForm(),qc=useQueryClient(),[busy,setBusy]=useState(false),[error,setError]=useState(''),kind=Form.useWatch('kind',form);
 const ch=useQuery({queryKey:['payroll-run-choices'],queryFn:()=>api('/payroll-runs/choices'),enabled:open});
 const go=async(v:any)=>{setBusy(true);setError('');try{await api(`/payroll-runs/${run.id}/adjust`,{method:'POST',body:{...v,amount:String(v.amount),expectedVersion:run.version}});await qc.invalidateQueries();onClose();}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const staff=run.kind==='regular'?run.lines.map((L:any)=>L.employee):undefined;
 const all=useQuery({queryKey:['employee-choices'],queryFn:()=>api('/employees/choices'),enabled:open&&!staff});
 const people=staff??(all.data?.staff??[]);
 return <Modal open={open} onCancel={onClose} title="Add earning / deduction" footer={null} destroyOnHidden>{error&&<Alert type="error" showIcon message={error} style={{marginBottom:12}}/>}
 <Form form={form} layout="vertical" onFinish={go} initialValues={{kind:'earning',code:'arrear',pfWage:false}}>
  <Form.Item name="employeeId" label="Employee" rules={[{required:true}]}><Select showSearch optionFilterProp="label" options={people.map((e:any)=>({value:e.id,label:`${e.code} · ${e.name}`}))}/></Form.Item>
  <Form.Item name="kind" label="Type"><Select options={[{value:'earning',label:'Earning'},{value:'deduction',label:'Deduction'}]} onChange={(k)=>form.setFieldValue('code',k==='earning'?'arrear':'tds')}/></Form.Item>
  <Form.Item name="code" label="Component" rules={[{required:true}]}><Select options={opt(kind==='deduction'?ch.data?.deductionCodes:ch.data?.earningCodes,CODE)}/></Form.Item>
  <Form.Item name="label" label="Label on slip"><Input maxLength={120} placeholder="e.g. Basic arrears Apr–Jun"/></Form.Item>
  <Form.Item name="amount" label="Amount (₹)" rules={[{required:true}]}><InputNumber min={1} className="full-width"/></Form.Item>
  {kind==='earning'&&<Form.Item name="pfWage" label="Attracts PF (basic arrears)" valuePropName="checked"><Switch/></Form.Item>}
  <Form.Item name="reason" label="Reason" rules={[{required:true}]}><Input.TextArea rows={2} maxLength={500}/></Form.Item>
  <Button type="primary" htmlType="submit" loading={busy}>Add</Button></Form></Modal>;
}

export function PayrollRunDetail(){
 const {id}=useParams(),qc=useQueryClient(),{message,modal}=App.useApp(),exp=useExport(),r=useQuery({queryKey:['payroll-run',id],queryFn:()=>api(`/payroll-runs/${id}`)}),d=r.data;useRecordContext(id,undefined,undefined,d?.entityId);
 const [busy,setBusy]=useState(false),[line,setLine]=useState<string>(),[adj,setAdj]=useState(false),[filter,setFilter]=useState<string>();
 const L=useQuery({queryKey:['payroll-line',id,line],queryFn:()=>api(`/payroll-runs/${id}/lines/${line}`),enabled:!!line});
 if(!d)return <Loading r={r} what="payroll run"/>;
 const post=async(path:string,body:any,ok:string)=>{setBusy(true);try{await api(`/payroll-runs/${id}/${path}`,{method:'POST',body:{expectedVersion:d.version,...body}});await qc.invalidateQueries();message.success(ok);}catch(e){message.error(errorText(e));}finally{setBusy(false);}};
 const hold=(x:any)=>{let reason='';modal.confirm({title:`Hold salary of ${x.employee.code} · ${x.employee.name}?`,content:<Input.TextArea rows={2} placeholder="Reason (absconding, pending no-dues, bank details …)" onChange={e=>{reason=e.target.value;}}/>,onOk:()=>reason.trim()?post('hold',{employeeId:x.employee.id,reason},'Salary held'):Promise.reject(message.error('Record the reason'))});};
 const draft=d.canEdit,t=d.totals??{},files=['approved','posted','published'].includes(d.status),mon=dayjs(d.periodStart).format('YYYY-MM');
 const lines=d.lines.filter((x:any)=>!filter||x.status===filter);
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${d.month}${d.kind==='supplementary'?' (supplementary)':''}`} sub={`${d.entity} · ${day(d.periodStart)} – ${day(d.periodEnd)}${d.attendancePeriod?` · attendance ${d.attendancePeriod.documentNo}`:''}${d.config?` · rules ${d.config.documentNo}`:''}`}
  crumbs={[CRUMB,{label:'Payroll',to:'/hr/payroll'},{label:d.documentNo}]}
  actions={<Space wrap><Button icon={<DownloadOutlined/>} onClick={()=>exp(`/payroll-runs/${id}/register-export`,`payroll-register-${mon}.csv`)}>Salary register</Button>
   {files&&<><Button onClick={()=>exp(`/payroll-runs/${id}/ecr`,`ECR-${mon}.txt`)}>PF ECR</Button><Button onClick={()=>exp(`/payroll-runs/${id}/esi-export`,`esic-${mon}.csv`)}>ESI file</Button><Button onClick={()=>exp(`/payroll-runs/${id}/bank-export`,`bank-advice-${mon}.csv`)}>Bank advice</Button></>}
   {draft&&<><Button icon={<ReloadOutlined/>} loading={busy} onClick={()=>post('refresh',{},'Recalculated from locked inputs')}>Recalculate</Button><Button icon={<PlusOutlined/>} onClick={()=>setAdj(true)}>Earning / deduction</Button></>}
   <Actions path={`/payroll-runs/${id}`} record={d} cfg={{submit:{label:'Lock & send to checker',hint:'Locks attendance, OT and loan instalments to this run. Blocking exceptions must be resolved or the line held.'},approve:{label:'Approve payroll'},
    post:{label:'Post journal',primary:true,note:'optional',hint:'Creates one balanced salary journal (by project) — it can never be posted twice.'},publish:{label:'Publish slips',primary:true,note:'none'},reverse:{label:'Reverse posting',danger:true,note:'required',hint:'Swaps the journal, restores loan recoveries and frees OT / loan months for a corrected run.'}}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Preview'},{key:'in_review',label:'Locked · checker'},{key:'approved',label:'Approved'},{key:'posted',label:'Posted'},{key:'published',label:'Slips published'}]} status={d.status==='reversed'?'posted':d.status}/>
 {d.blockers?.length>0&&<Alert type="warning" showIcon message={`${d.blockers.length} item(s) block this run`} description={<ul style={{margin:0,paddingLeft:18}}>{d.blockers.slice(0,15).map((b:string)=><li key={b}>{b}</li>)}</ul>}/>}
 {d.status==='reversed'&&<Alert type="error" showIcon message={`Reversed ${dt(d.reversedAt)} — ${d.reversalReason}`} description="Generate a fresh regular run for this month; OT and loan instalments are free again."/>}
 {d.lockedAt&&!['draft','returned','reversed'].includes(d.status)&&<Alert type="info" showIcon icon={<LockOutlined/>} message={`Inputs locked ${dt(d.lockedAt)}${d.postedAt?` · posted ${dt(d.postedAt)} by ${d.postedBy?.name}`:''}${d.publishedAt?` · slips published ${dt(d.publishedAt)}`:''}`}/>}
 <RegisterOverview metrics={([{label:'Employees',value:t.employees??0,hint:t.held?`${t.held} on hold`:undefined},{label:'Gross',value:inr(t.gross)},{label:'Net pay',value:inr(t.net)},{label:'Employer cost',value:inr(t.employerCost),hint:`PF ${inr(t.pfEmployer)} · ESI ${inr(t.esiEmployer)}`},
  {label:'Exceptions',value:t.blocking??0,tone:t.blocking?'red':undefined,hint:`${t.exceptions??0} lines flagged`}] as any)}/>
 <Tabs items={[{key:'l',label:`Employees (${d.lines.length})`,children:<Card className="card" extra={<Select allowClear placeholder="All lines" value={filter} onChange={setFilter} style={{width:160}} options={[{value:'exception',label:'Blocking'},{value:'ok',label:'OK'},{value:'hold',label:'On hold'}]}/>}>
  <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" size="small" dataSource={lines} scroll={{x:1250}} columns={[{title:'Employee',fixed:'left' as const,render:(_:any,x:any)=><EmpCell e={x.employee}/>},{title:'Paid / LOP',render:(_:any,x:any)=>`${x.paidDays} / ${x.lopDays}`},{title:'OT h',dataIndex:'otHours'},
   {title:'Gross',dataIndex:'gross',render:(v:string)=>inr(v)},{title:'Deductions',dataIndex:'deductions',render:(v:string)=>inr(v)},{title:'Net',dataIndex:'net',render:(v:string)=><b>{inr(v)}</b>},{title:'Employer',dataIndex:'employerCost',render:(v:string)=>inr(v)},
   {title:'Projects',render:(_:any,x:any)=>x.projects.map((p:any)=>p.code).join(', ')},{title:'State',render:(_:any,x:any)=><Space direction="vertical" size={2}><Tag color={LINE[x.status]}>{x.status==='hold'?'On hold':label(x.status)}</Tag>{x.status==='hold'?<small>{x.holdReason}</small>:excTags(x.exceptions)}</Space>},
   {title:'',render:(_:any,x:any)=><Space><Button size="small" onClick={()=>setLine(x.id)}>Slip</Button>{draft&&(x.status==='hold'?<Button size="small" onClick={()=>post('hold',{employeeId:x.employee.id,reason:''},'Released')}>Release</Button>:<Tooltip title="Hold this salary"><Button size="small" icon={<StopOutlined/>} onClick={()=>hold(x)}/></Tooltip>)}</Space>}]}/></Card>},
  {key:'a',label:`Adjustments (${d.adjustments.length})`,children:<Card className="card"><Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" size="small" dataSource={d.adjustments} columns={[{title:'Employee',render:(_:any,x:any)=><EmpCell e={x.employee}/>},{title:'Type',render:(_:any,x:any)=><Tag color={x.kind==='earning'?'green':'volcano'}>{label(x.kind)}</Tag>},
   {title:'Component',render:(_:any,x:any)=><div className="vd-name"><span>{x.label}</span><small>{CODE[x.code]??x.code}{x.pfWage?' · PF':''}</small></div>},{title:'Amount',dataIndex:'amount',render:(v:string)=>inr(v)},{title:'Reason',dataIndex:'reason'},{title:'By',render:(_:any,x:any)=>`${x.actor?.name} · ${dt(x.at)}`},
   {title:'',render:(_:any,x:any)=>draft&&<Button size="small" danger onClick={()=>post('adjust-remove',{adjustmentId:x.id},'Removed')}>Remove</Button>}]}/></Card>},
  {key:'j',label:`Journal (${d.postings.length})`,children:<Card className="card">{d.postings.length?d.postings.map((p:any)=><Card key={p.id} size="small" className="nested-card" title={`${label(p.kind)} · ${day(p.on)}`} extra={<small>{p.sourceKey}</small>} style={{marginBottom:12}}>
   <Table rowKey={(x:any,i)=>`${x.account}-${x.projectId}-${i}`} size="small" pagination={false} dataSource={p.entries} columns={[{title:'Account',dataIndex:'account'},{title:'Cost centre',render:(_:any,x:any)=>x.project??'—'},{title:'Debit',dataIndex:'debit',align:'right' as const,render:(v:string)=>Number(v)?inr(v,2):''},{title:'Credit',dataIndex:'credit',align:'right' as const,render:(v:string)=>Number(v)?inr(v,2):''}]}
    summary={()=><Table.Summary.Row><Table.Summary.Cell index={0} colSpan={2}><b>Total</b></Table.Summary.Cell><Table.Summary.Cell index={2} align="right"><b>{inr(p.debitTotal,2)}</b></Table.Summary.Cell><Table.Summary.Cell index={3} align="right"><b>{inr(p.creditTotal,2)}</b></Table.Summary.Cell></Table.Summary.Row>}/></Card>)
   :<Empty description="Finance posts the balanced salary journal after the payroll checker approves."/>}</Card>},
  {key:'c',label:'Rules used',children:<Card className="card">{d.configSnapshot?.documentNo?<Descriptions bordered size="small" column={{xs:1,md:3}} items={[{label:'Rules',children:`${d.configSnapshot.documentNo} (from ${day(d.configSnapshot.effectiveFrom)})`},{label:'PF',children:`${d.configSnapshot.pfEmployeePct}% + ${d.configSnapshot.pfEmployerPct}% (EPS ${d.configSnapshot.epsPct}%) on ${inr(d.configSnapshot.pfCeiling)}`},
   {label:'ESI',children:`${d.configSnapshot.esiEmployeePct}% + ${d.configSnapshot.esiEmployerPct}% up to ${inr(d.configSnapshot.esiWageLimit)}`},{label:'PT',children:d.configSnapshot.ptState},{label:'OT',children:`${label(d.configSnapshot.otBasis)} ÷ ${d.configSnapshot.otDivisorDays} d × ${d.configSnapshot.otHoursPerDay} h`},
   {label:'Deduction cap',children:`${d.configSnapshot.maxDeductionPct}% of gross`},{label:'Calculation',children:d.calcVersion}]}/>:<Empty description="No approved statutory rules cover this month yet."/>}</Card>},
  {key:'h',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/>
 <Drawer open={!!line} onClose={()=>setLine(undefined)} width={880} title={L.data?`${L.data.employee.code} · ${L.data.employee.name}`:'Salary slip'} extra={L.data?.slipNo&&<Link to={`/print/payslip/${L.data.id}`} target="_blank"><Button icon={<PrinterOutlined/>}>Print</Button></Link>}>{L.data?<Slip d={L.data}/>:<Loading r={L} what="slip"/>}</Drawer>
 {draft&&<AdjustModal run={d} open={adj} onClose={()=>setAdj(false)}/>}</Space>;
}

// ---- payslips --------------------------------------------------------------------------------------------------------------
export function Payslips(){
 const nav=useNavigate(),{entity}=useCtx(),[mine,setMine]=useState(true),r=useQuery({queryKey:['payslips',mine,entity?.id],queryFn:()=>api(`/payslips?${qsOf({mine:mine?1:'',entity:entity?.id})}`)}),rows=r.data?.items??[];
 return <Space direction="vertical" className="full-width"><PageHeader title="Payslips" sub="Published salary slips. Employees see only their own; payroll sees the company's." crumbs={[CRUMB,{label:'Payslips'}]} actions={<Space><span>Only mine</span><Switch checked={mine} onChange={setMine}/></Space>}/>
 {r.error&&<Alert type="error" message={errorText(r.error)}/>}
 <Card className="card"><Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" loading={r.isLoading} dataSource={rows} locale={{emptyText:<Empty description="No published payslips yet"/>}} onRow={(x:any)=>({onClick:()=>nav(`/hr/payslips/${x.id}`),style:{cursor:'pointer'}})}
  columns={[{title:'Month',render:(_:any,x:any)=><div className="vd-name"><Link to={`/hr/payslips/${x.id}`}>{x.month}</Link><small>{x.slipNo}{x.kind==='supplementary'?' · supplementary':''}</small></div>},{title:'Employee',render:(_:any,x:any)=><EmpCell e={x.employee}/>},
   {title:'Paid days',dataIndex:'paidDays'},{title:'Gross',dataIndex:'gross',render:(v:string)=>inr(v)},{title:'Deductions',dataIndex:'deductions',render:(v:string)=>inr(v)},{title:'Net pay',dataIndex:'net',render:(v:string)=><b>{inr(v)}</b>},{title:'Published',dataIndex:'publishedAt',render:dt}]}/></Card></Space>;
}

export function PayslipDetail(){
 const {id}=useParams(),r=useQuery({queryKey:['payslip',id],queryFn:()=>api(`/payslips/${id}`)}),d=r.data;
 if(!d)return <Loading r={r} what="payslip"/>;
 const e=d.employeeInfo;
 return <Space direction="vertical" className="full-width"><PageHeader title={`Payslip · ${d.month}`} sub={`${e.code} · ${e.name} · ${d.slipNo}`} crumbs={[CRUMB,{label:'Payslips',to:'/hr/payslips'},{label:d.month}]}
  actions={<Link to={`/print/payslip/${id}`} target="_blank"><Button type="primary" icon={<PrinterOutlined/>}>Print / PDF</Button></Link>}/>
 <Card className="card"><Descriptions bordered size="small" column={{xs:1,md:3}} style={{marginBottom:12}} items={[{label:'Designation',children:e.designation},{label:'UAN',children:e.uan||'—'},{label:'ESIC',children:e.esicNo||'—'},{label:'Bank',children:`${e.bank||''} ${e.account}`},{label:'PAN',children:e.pan||'—'},{label:'Joined',children:day(e.dateOfJoining)}]}/>
 <Slip d={d}/></Card></Space>;
}

export function PayslipPrint(){
 const {id}=useParams(),r=useQuery({queryKey:['payslip',id],queryFn:()=>api(`/payslips/${id}`)}),d=r.data;
 if(!d)return <PrintState query={r} ready={false}/>;
 const e=d.employeeInfo,n=Math.max(d.earningLines.length,d.deductionLines.length),rows=Array.from({length:n},(_,i)=>({e:d.earningLines[i],d:d.deductionLines[i]}));
 return <PrintDoc back={{to:`/hr/payslips/${id}`,label:'Back to payslip'}} docTitle={`Payslip ${d.slipNo}`} title={`SALARY SLIP — ${d.month.toUpperCase()}`}
  meta={[['Slip no.',d.slipNo],['Employee',`${e.code} · ${e.name}`],['Designation',e.designation],['UAN',e.uan||'—'],['ESIC',e.esicNo||'—'],['PAN',e.pan||'—'],['Bank',`${e.bank||''} ${e.account}`],['Paid / LOP days',`${d.paidDays} / ${d.lopDays} of ${d.monthDays}`]]}
  tables={[{cols:[{title:'Earnings',render:x=>x.e?.label??''},{title:'Amount',right:true,render:x=>x.e?inr(x.e.amount):''},{title:'Deductions',render:x=>x.d?.label??''},{title:'Amount',right:true,render:x=>x.d?inr(x.d.amount):''}],rows},
   ...(d.employerLines.length?[{title:'Employer contributions (not part of take-home)',cols:[{title:'Component',render:(x:any)=>x.label},{title:'Amount',right:true,render:(x:any)=>inr(x.amount)}],rows:d.employerLines}]:[])]}
  totals={[['Gross earnings',inr(d.gross)],['Total deductions',inr(d.deductions)],['Net pay',inr(d.net),true]]} words={Number(d.net)}
  notes={<>Cost centre: {(d.projects??[]).map((p:any)=>`${p.code} (${p.days} d)`).join(', ')}. Computer-generated slip; rates frozen at payroll lock ({d.rates?.calcVersion}).</>}
  signs={[{role:'Payroll'},{role:'Employee acknowledgement'}]}/>;
}

// ---- HR-05 loans & advances ------------------------------------------------------------------------------------------------
export function Loans(){
 const nav=useNavigate(),[status,setStatus]=useState<string>(),[kind,setKind]=useState<string>();
 return <Register title="Loans & advances" crumb="Loans & Advances" path="/employee-loans" qkey="employee-loans" extraQs={{status,kind}} sub="Employee or HR requests → HR review → finance approval → disbursement with UTR. Recovery is deducted in payroll, capped at the balance and the 50 % deduction limit; pause, reschedule or early settlement only through an approved revision."
  actions={<Button type="primary" icon={<PlusOutlined/>} onClick={()=>nav('/hr/loans/new')}>New request</Button>}
  filters={<><Select allowClear placeholder="Any type" value={kind} onChange={setKind} style={{width:180}} options={Object.entries(LOAN).map(([value,l])=>({value,label:l}))}/><Select allowClear placeholder="Any state" value={status} onChange={setStatus} style={{width:170}} options={opt(['draft','in_review','approved','active','closed','rejected'])}/></>}
  metrics={(rows)=>[{label:'Awaiting approval',value:rows.filter(x=>x.status==='in_review').length,tone:'amber'},{label:'To disburse',value:rows.filter(x=>x.status==='approved').length,tone:'amber'},
   {label:'Outstanding',value:inr(sum(rows.filter(x=>x.status==='active'),'outstanding'))},{label:'Paused',value:rows.filter(x=>x.paused&&x.status==='active').length}]}
  cols={[{title:'Request',render:(_:any,x:any)=><DocCell to={`/hr/loans/${x.id}`} d={x} sub={LOAN[x.kind]}/>},{title:'Employee',render:(_:any,x:any)=><EmpCell e={x.employee}/>},{title:'Amount',dataIndex:'principal',render:(v:string)=>inr(v)},
   {title:'EMI',render:(_:any,x:any)=>`${inr(x.emi)} × ${x.installments}`},{title:'From',dataIndex:'firstRecovery',render:(v:string)=>dayjs(v).format('MMM YYYY')},{title:'Outstanding',dataIndex:'outstanding',render:(v:string,x:any)=>x.disbursedAt?<b>{inr(v)}</b>:'—'},
   {title:'State',render:(_:any,x:any)=><Space size={4}>{tag(x.status)}{x.paused&&<Tag color="gold">Paused</Tag>}</Space>}]}/>;
}

export function LoanForm(){
 const {id}=useParams(),[form]=Form.useForm(),ch=useQuery({queryKey:['loan-choices'],queryFn:()=>api('/employee-loans/choices')});
 const r=useQuery({queryKey:['employee-loan',id],queryFn:()=>api(`/employee-loans/${id}`),enabled:!!id});useRecordContext(id,r.data?.projectId,undefined,r.data?.entityId);
 const {save,busy,error}=useSave('/employee-loans','/hr/loans',id,r.data?.version);
 const p=Form.useWatch('principal',form)??0,n=Form.useWatch('installments',form)||1,rate=Form.useWatch('interestPct',form)??0,kind=Form.useWatch('kind',form);
 const total=Math.round(p+p*rate/100*n/12),emi=Math.ceil(total/n);
 useEffect(()=>{if(r.data)form.setFieldsValue({...r.data,principal:Number(r.data.principal),interestPct:Number(r.data.interestPct),firstRecovery:dayjs(r.data.firstRecovery).format('YYYY-MM')});},[r.data,form]);
 const submit=(v:any)=>{const b=nullify({...v,principal:String(v.principal),interestPct:String(v.interestPct??0),firstRecovery:`${v.firstRecovery}-01`},['employeeId']);if(id)delete b.employeeId;save(b);};
 const staff=(ch.data?.staff??[]).filter((e:any)=>e.id!==ch.data?.me?.id);
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Edit ${r.data?.documentNo??''}`:'Loan / advance request'} sub="Saved as a draft; HR reviews and finance approves before disbursement." crumbs={[CRUMB,{label:'Loans & Advances',to:'/hr/loans'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={submit} initialValues={{kind:'salary_advance',installments:1,interestPct:0,firstRecovery:dayjs().format('YYYY-MM')}}><div className="wo-form-grid">
  {!id&&staff.length>0&&<Form.Item name="employeeId" label="Employee" extra={ch.data?.me?'Leave blank for yourself':undefined}><Select allowClear showSearch optionFilterProp="label" options={staff.map((e:any)=>({value:e.id,label:`${e.code} · ${e.name}`}))}/></Form.Item>}
  <Form.Item name="kind" label="Type" rules={[{required:true}]}><Select options={Object.entries(LOAN).map(([value,l])=>({value,label:l}))}/></Form.Item>
  <Form.Item name="principal" label="Amount (₹)" rules={[{required:true}]} extra={kind!=='loan'&&ch.data?.me?`Advance ≤ one month's gross (${inr(ch.data.me.grossMonthly)}), recovered in ≤ 3 months`:undefined}><InputNumber min={1} className="full-width"/></Form.Item>
  <Form.Item name="installments" label="Instalments (months)" rules={[{required:true}]}><InputNumber min={1} max={kind==='loan'?60:3} className="full-width"/></Form.Item>
  {kind==='loan'&&<Form.Item name="interestPct" label="Interest % p.a. (flat)"><InputNumber min={0} max={24} step={0.5} className="full-width"/></Form.Item>}
  <Form.Item name="firstRecovery" label="First recovery month" rules={[{required:true}]}><Input type="month" min={dayjs().format('YYYY-MM')}/></Form.Item></div>
  {p>0&&<Alert style={{marginBottom:12}} type="info" showIcon message={`Recovery ${inr(emi)} × ${n} month(s) = ${inr(total)}${total>p?` (interest ${inr(total-p)})`:''}`}/>}
  <Form.Item name="purpose" label="Purpose" rules={[{required:true}]}><Input.TextArea rows={2} maxLength={500} placeholder="Medical / house repair / relocation to new site"/></Form.Item>
  <Button type="primary" htmlType="submit" loading={busy}>Save draft</Button></Form></Card></Space>;
}

function RevisionModal({loan,open,onClose}:{loan:any;open:boolean;onClose:()=>void}){
 const [form]=Form.useForm(),nav=useNavigate(),[key]=useState(newKey),[busy,setBusy]=useState(false),[error,setError]=useState(''),kind=Form.useWatch('kind',form);
 const go=async(v:any)=>{setBusy(true);setError('');try{const b={...v,loanId:loan.id,newEmi:v.newEmi?String(v.newEmi):null,settleAmount:v.settleAmount?String(v.settleAmount):null};const d=await api('/loan-revisions',{method:'POST',body:b,idempotencyKey:key});
  await api(`/loan-revisions/${d.id}/transitions`,{method:'POST',body:{expectedVersion:d.version,action:'submit',note:''}});onClose();nav(`/hr/loan-revisions/${d.id}`);}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 return <Modal open={open} onCancel={onClose} title={`Revise ${loan.documentNo}`} footer={null} destroyOnHidden>{error&&<Alert type="error" showIcon message={error} style={{marginBottom:12}}/>}
 <Form form={form} layout="vertical" onFinish={go} initialValues={{kind:loan.paused?'resume':'pause'}}>
  <Form.Item name="kind" label="Revision" rules={[{required:true}]}><Select options={Object.entries(REV).map(([value,l])=>({value,label:l,disabled:(value==='pause'&&loan.paused)||(value==='resume'&&!loan.paused)}))}/></Form.Item>
  {kind==='reschedule'&&<Form.Item name="newEmi" label="New instalment (₹)" rules={[{required:true}]}><InputNumber min={1} max={Number(loan.outstanding)} className="full-width"/></Form.Item>}
  {kind==='settle'&&<><Form.Item name="settleAmount" label="Amount received (₹)" rules={[{required:true}]} extra={`Outstanding ${inr(loan.outstanding)}${Number(loan.lockedRecovery)?` · ${inr(loan.lockedRecovery)} locked in a payroll run`:''}`}><InputNumber min={1} className="full-width"/></Form.Item>
   <Form.Item name="settleRef" label="Receipt / UTR" rules={[{required:true}]}><Input maxLength={80}/></Form.Item></>}
  <Form.Item name="reason" label="Reason" rules={[{required:true}]}><Input.TextArea rows={2} maxLength={500}/></Form.Item>
  <Button type="primary" htmlType="submit" loading={busy}>Submit for approval</Button></Form></Modal>;
}

export function LoanDetail(){
 const {id}=useParams(),nav=useNavigate(),[rev,setRev]=useState(false),r=useQuery({queryKey:['employee-loan',id],queryFn:()=>api(`/employee-loans/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 if(!d)return <Loading r={r} what="loan"/>;
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${LOAN[d.kind]}`} sub={`${d.employee.code} · ${d.employee.name} · ${inr(d.principal)}`} crumbs={[CRUMB,{label:'Loans & Advances',to:'/hr/loans'},{label:d.documentNo}]}
  actions={<Space wrap>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/hr/loans/${id}/edit`)}>Edit draft</Button>}{d.canRevise&&<Button onClick={()=>setRev(true)}>Revise (pause / settle)</Button>}
   <Actions path={`/employee-loans/${id}`} record={d} cfg={{submit:{label:'Send to HR'},disburse:{label:'Disburse',primary:true,note:'required',hint:'Enter the bank / UTR reference of the transfer.'}}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Request'},{key:'in_review',label:'HR → finance'},{key:'approved',label:'Approved'},{key:'active',label:'Disbursed · recovering'},{key:'closed',label:'Closed'}]} status={d.status}/>
 {d.paused&&<Alert type="warning" showIcon message="Recovery is paused by an approved revision"/>}
 <RegisterOverview metrics={([{label:'Total payable',value:inr(d.totalPayable)},{label:'Recovered',value:inr(d.recovered)},{label:'Outstanding',value:inr(d.outstanding),tone:Number(d.outstanding)?'amber':undefined},{label:'Instalment',value:`${inr(d.emi)} × ${d.installments}`}] as any)}/>
 <Card className="card"><Descriptions bordered size="small" column={{xs:1,md:3}} items={[{label:'Employee',children:<EmpCell e={d.employee}/>},{label:'First recovery',children:dayjs(d.firstRecovery).format('MMM YYYY')},{label:'Interest',children:`${d.interestPct}% p.a.`},
  {label:'Disbursed',children:d.disbursedAt?`${dt(d.disbursedAt)} · ${d.disbursementRef}`:'—'},{label:'Disbursed by',children:d.disbursedBy?.name??'—'},{label:'Closed',children:dt(d.closedAt)},{label:'Purpose',span:3,children:d.purpose}]}/></Card>
 <Tabs items={[{key:'s',label:'Recovery schedule',children:<Card className="card"><Table rowKey={(x:any,i)=>`${x.month}-${x.kind}-${i}`} size="small" dataSource={d.schedule} pagination={false} columns={[{title:'Month',dataIndex:'month',render:(v:string)=>dayjs(`${v}-01`).format('MMM YYYY')},
   {title:'Entry',render:(_:any,x:any)=>x.actual?<Tag color={x.kind==='disburse'?'blue':x.kind==='reverse'?'red':'green'}>{label(x.kind)}</Tag>:<Tag>{x.paused?'Planned (paused)':'Planned'}</Tag>},{title:'Amount',dataIndex:'amount',render:(v:string)=>inr(v)},{title:'Balance',dataIndex:'balance',render:(v:string)=>inr(v)},{title:'Payroll / note',render:(_:any,x:any)=>x.run??x.note??''}]}/></Card>},
  {key:'r',label:`Revisions (${d.revisions.length})`,children:<Card className="card"><Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" size="small" dataSource={d.revisions} columns={[{title:'Revision',render:(_:any,x:any)=><Link to={`/hr/loan-revisions/${x.id}`}>{x.documentNo}</Link>},{title:'Kind',dataIndex:'kind',render:(v:string)=>REV[v]},
   {title:'Detail',render:(_:any,x:any)=>x.newEmi?`EMI ${inr(x.newEmi)}`:x.settleAmount?inr(x.settleAmount):''},{title:'Reason',dataIndex:'reason'},{title:'State',dataIndex:'status',render:tag}]}/></Card>},
  {key:'p',label:'Postings',children:<Card className="card"><Table rowKey="id" size="small" dataSource={d.postings} pagination={false} columns={[{title:'Kind',dataIndex:'kind',render:label},{title:'On',dataIndex:'on',render:day},
   {title:'Entries',render:(_:any,p:any)=>p.entries.map((x:any)=>`${x.account} ${Number(x.debit)?`Dr ${inr(x.debit)}`:`Cr ${inr(x.credit)}`}`).join(' · ')}]}/></Card>},
  {key:'f',label:'Documents',children:<RecordAttachments record={d.id} entity={d.entityId} ownerType="hr.employeeloan" editable={d.canEdit} basePath={`/hr/loans/${id}`} backLabel="Back to loan" title="Supporting documents"/>},
  {key:'a',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/>
 {d.canRevise&&<RevisionModal loan={d} open={rev} onClose={()=>setRev(false)}/>}</Space>;
}

export function LoanRevisionDetail(){
 const {id}=useParams(),r=useQuery({queryKey:['loan-revision',id],queryFn:()=>api(`/loan-revisions/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 if(!d)return <Loading r={r} what="revision"/>;
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${REV[d.kind]}`} sub={`${d.loan.documentNo} · ${d.employee.code} · ${d.employee.name}`} crumbs={[CRUMB,{label:'Loans & Advances',to:'/hr/loans'},{label:d.loan.documentNo,to:`/hr/loans/${d.loan.id}`},{label:d.documentNo}]}
  actions={<Actions path={`/loan-revisions/${id}`} record={d}/>}/>
 <DocSteps steps={[{key:'draft',label:'Draft'},{key:'in_review',label:'Payroll / finance checker'},{key:'approved',label:'Applied'}]} status={d.status}/>
 <Card className="card"><Descriptions bordered size="small" column={{xs:1,md:3}} items={[{label:'Revision',children:REV[d.kind]},{label:'Current EMI',children:inr(d.loan.emi)},{label:'Outstanding',children:inr(d.outstanding)},
  {label:'New EMI',children:d.newEmi?inr(d.newEmi):'—'},{label:'Settlement',children:d.settleAmount?`${inr(d.settleAmount)} · ${d.settleRef}`:'—'},{label:'Applied',children:dt(d.approvedAt)},{label:'Reason',span:3,children:d.reason}]}/></Card>
 <Card className="card" title="Approval trail"><ApprovalHistory items={d.approvals}/></Card></Space>;
}

// ---- HR-08 PF & statutory rules --------------------------------------------------------------------------------------------
export function PayrollConfigs(){
 const nav=useNavigate();
 return <Register title="PF & statutory rules" crumb="PF" path="/payroll-configs" qkey="payroll-configs" sub="Effective-dated PF / EPS / EDLI, ESI, profession tax, OT basis and the deduction cap. A version is used by payroll only after the payroll checker signs it off; a month without approved rules cannot be finalised."
  actions={<Button type="primary" icon={<PlusOutlined/>} onClick={()=>nav('/hr/pf/new')}>New rules version</Button>}
  metrics={(rows)=>[{label:'In use',value:rows.find(x=>x.inUse)?.documentNo??'None',tone:rows.some(x=>x.inUse)?undefined:'red'},{label:'Awaiting sign-off',value:rows.filter(x=>x.status==='in_review').length,tone:'amber'}]}
  cols={[{title:'Rules',render:(_:any,x:any)=><DocCell to={`/hr/pf/${x.id}`} d={x} sub={x.name}/>},{title:'From',dataIndex:'effectiveFrom',render:day},{title:'PF',render:(_:any,x:any)=>`${x.pfEmployeePct}% / ${x.pfEmployerPct}% · ceiling ${inr(x.pfCeiling)}`},
   {title:'ESI',render:(_:any,x:any)=>`${x.esiEmployeePct}% / ${x.esiEmployerPct}% ≤ ${inr(x.esiWageLimit)}`},{title:'PT state',dataIndex:'ptState'},{title:'State',render:(_:any,x:any)=><Space size={4}>{tag(x.status)}{x.inUse&&<Tag color="blue">In use</Tag>}</Space>}]}/>;
}

const PCT=[['pfEmployeePct','PF — employee %'],['pfEmployerPct','PF — employer % (EPF + EPS)'],['epsPct','EPS % (pension)'],['edliPct','EDLI %'],['pfAdminPct','PF admin charges %'],['esiEmployeePct','ESI — employee %'],['esiEmployerPct','ESI — employer %'],['maxDeductionPct','Deduction cap % of gross']];

export function PayrollConfigForm(){
 const {id}=useParams(),[form]=Form.useForm(),{entity}=useCtx(),ch=useQuery({queryKey:['payroll-config-choices'],queryFn:()=>api('/payroll-configs/choices')});
 const r=useQuery({queryKey:['payroll-config',id],queryFn:()=>api(`/payroll-configs/${id}`),enabled:!!id});
 const {save,busy,error}=useSave('/payroll-configs','/hr/pf',id,r.data?.version);
 const num=[...PCT.map(([k])=>k),'pfCeiling','esiWageLimit'];
 useEffect(()=>{if(r.data)form.setFieldsValue({...r.data,effectiveDate:dayjs(r.data.effectiveFrom).format('YYYY-MM'),...Object.fromEntries(num.map(k=>[k,Number(r.data[k])])),ptSlabs:r.data.ptSlabs.map((s:any)=>({...s,upTo:s.upTo?Number(s.upTo):null,amount:Number(s.amount),february:s.february?Number(s.february):null}))});},[r.data]);
 useEffect(()=>{if(!id&&ch.data&&!form.getFieldValue('entityId')){form.setFieldsValue({entityId:(ch.data.entities.find((e:any)=>e.id===entity?.id)??ch.data.entities[0])?.id,ptSlabs:ch.data.defaultPtSlabs.map((s:any)=>({...s,upTo:s.upTo?Number(s.upTo):null,amount:Number(s.amount),february:s.february?Number(s.february):null}))});}},[ch.data]);
 const submit=(v:any)=>{const b:any={...v,effectiveDate:`${v.effectiveDate}-01`,ptSlabs:(v.ptSlabs??[]).map((s:any)=>({upTo:s.upTo===null||s.upTo===undefined||s.upTo===''?null:String(s.upTo),amount:String(s.amount??0),...(s.february?{february:String(s.february)}:{})}))};for(const k of num)b[k]=String(v[k]);if(id)delete b.entityId;save(b);};
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Edit ${r.data?.documentNo??''}`:'Statutory rules version'} sub="Defaults follow EPF & MP Act 1952 (12 % / 12 %, EPS 8.33 % on ₹15,000), ESI Act (0.75 % / 3.25 % up to ₹21,000) and Maharashtra PT. Change only on a notified revision." crumbs={[CRUMB,{label:'PF & statutory rules',to:'/hr/pf'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={submit} initialValues={{effectiveDate:dayjs().format('YYYY-MM'),name:'Statutory payroll rules',pfEmployeePct:12,pfEmployerPct:12,epsPct:8.33,edliPct:0.5,pfAdminPct:0.5,pfCeiling:15000,epsAgeLimit:58,esiEmployeePct:0.75,esiEmployerPct:3.25,esiWageLimit:21000,ptState:'Maharashtra',otBasis:'basic',otDivisorDays:26,otHoursPerDay:8,maxDeductionPct:50}}>
 <div className="wo-form-grid">{!id&&<Form.Item name="entityId" label="Company" rules={[{required:true}]}><Select options={(ch.data?.entities??[]).map((e:any)=>({value:e.id,label:e.name}))}/></Form.Item>}
  <Form.Item name="name" label="Name"><Input maxLength={120}/></Form.Item><Form.Item name="effectiveDate" label="Effective from (month)" rules={[{required:true}]}><Input type="month"/></Form.Item>
  {PCT.map(([k,l])=><Form.Item key={k} name={k} label={l} rules={[{required:true}]}><InputNumber min={0} max={100} step={0.01} className="full-width"/></Form.Item>)}
  <Form.Item name="pfCeiling" label="PF / EPS wage ceiling (₹)" rules={[{required:true}]}><InputNumber min={1} className="full-width"/></Form.Item>
  <Form.Item name="epsAgeLimit" label="EPS stops at age"><InputNumber min={50} max={70} className="full-width"/></Form.Item>
  <Form.Item name="esiWageLimit" label="ESI wage limit (₹ / month)" rules={[{required:true}]}><InputNumber min={1} className="full-width"/></Form.Item>
  <Form.Item name="otBasis" label="OT hourly rate from"><Select options={[{value:'basic',label:'Basic'},{value:'gross',label:'Gross'}]}/></Form.Item>
  <Form.Item name="otDivisorDays" label="OT divisor days"><InputNumber min={1} max={31} className="full-width"/></Form.Item><Form.Item name="otHoursPerDay" label="Hours per day"><InputNumber min={1} max={12} className="full-width"/></Form.Item>
  <Form.Item name="ptState" label="Profession tax state"><Input maxLength={60}/></Form.Item></div>
 <div className="wo-form-grid"><Form.Item name="lwfEmployee" label="LWF — employee ₹" extra="State Labour Welfare Fund; 0 = not applicable"><InputNumber min={0} style={{width:'100%'}}/></Form.Item>
  <Form.Item name="lwfEmployer" label="LWF — employer ₹"><InputNumber min={0} style={{width:'100%'}}/></Form.Item>
  <Form.Item name="lwfMonths" label="LWF deducted in" extra="e.g. Maharashtra: June & December"><Select mode="multiple" options={['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'].map((m,i)=>({value:i+1,label:m}))}/></Form.Item></div>
 <Card size="small" title="Profession tax slabs (monthly gross)" className="nested-card" style={{marginBottom:12}}><Form.List name="ptSlabs">{(fields,{add,remove})=><>{fields.map(f=><Space key={f.key} align="baseline" wrap>
   <Form.Item name={[f.name,'upTo']} label="Gross up to (blank = above)"><InputNumber min={0} style={{width:180}}/></Form.Item><Form.Item name={[f.name,'amount']} label="PT ₹" rules={[{required:true}]}><InputNumber min={0} max={2500} style={{width:120}}/></Form.Item>
   <Form.Item name={[f.name,'february']} label="February ₹ (if different)"><InputNumber min={0} max={2500} style={{width:160}}/></Form.Item><Button danger onClick={()=>remove(f.name)}>Remove</Button></Space>)}
   <Button icon={<PlusOutlined/>} onClick={()=>add({amount:0})}>Add slab</Button></>}</Form.List></Card>
 <Form.Item name="notes" label="Notes / notification reference"><Input maxLength={500}/></Form.Item>
 <Button type="primary" htmlType="submit" loading={busy}>Save draft</Button></Form></Card></Space>;
}

export function PayrollConfigDetail(){
 const {id}=useParams(),nav=useNavigate(),r=useQuery({queryKey:['payroll-config',id],queryFn:()=>api(`/payroll-configs/${id}`)}),d=r.data;useRecordContext(id,undefined,undefined,d?.entityId);
 if(!d)return <Loading r={r} what="rules"/>;
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${d.name}`} sub={`${d.entity} · from ${day(d.effectiveFrom)}`} crumbs={[CRUMB,{label:'PF & statutory rules',to:'/hr/pf'},{label:d.documentNo}]}
  actions={<Space wrap>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/hr/pf/${id}/edit`)}>Edit draft</Button>}<Actions path={`/payroll-configs/${id}`} record={d} cfg={{submit:{label:'Send for payroll sign-off'},approve:{label:'Sign off'}}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Draft'},{key:'in_review',label:'Payroll checker'},{key:'approved',label:'Signed off'}]} status={d.status}/>
 {d.inUse&&<Alert type="success" showIcon message="This version is used by payroll runs from its effective month"/>}
 <Card className="card"><Descriptions bordered size="small" column={{xs:1,md:3}} items={[...PCT.map(([k,l])=>({label:l,children:`${d[k]} %`})),{label:'PF / EPS ceiling',children:inr(d.pfCeiling)},{label:'EPS stops at age',children:d.epsAgeLimit},{label:'ESI wage limit',children:inr(d.esiWageLimit)},
  {label:'OT rate',children:`${label(d.otBasis)} ÷ ${d.otDivisorDays} × ${d.otHoursPerDay} h`},{label:'PT state',children:d.ptState},{label:'LWF',children:Number(d.lwfEmployee)?`₹${d.lwfEmployee} + ₹${d.lwfEmployer} employer · months ${(d.lwfMonths??[]).join(', ')}`:'Not applicable'},{label:'PT slabs',span:3,children:d.ptSlabs.map((s:any)=>`${s.upTo?`≤ ${inr(s.upTo)}`:'above'}: ${inr(s.amount)}${s.february?` (Feb ${inr(s.february)})`:''}`).join(' · ')},{label:'Notes',span:3,children:d.notes||'—'}]}/></Card>
 <Card className="card" title="Approval trail"><ApprovalHistory items={d.approvals}/></Card></Space>;
}

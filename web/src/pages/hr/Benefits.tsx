import {useEffect,useState} from 'react';
import dayjs from 'dayjs';
import { Alert, App, Button, Card, Descriptions, Empty, Form, Input, InputNumber, Modal, Select, Space, Switch, Tabs, Tag, Tooltip } from 'antd';
import { Table } from '../../components/DataTable';
import {EditOutlined,MinusCircleOutlined,PlusOutlined,SafetyCertificateOutlined,SettingOutlined,UsergroupAddOutlined} from '@ant-design/icons';
import {Link,useNavigate,useParams} from 'react-router-dom';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {api,errorText} from '../../lib/api';
import {useRecordContext} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import DocSteps from '../../components/DocSteps';
import RegisterOverview from '../../components/RegisterOverview';
import RecordAttachments from '../../components/RecordAttachments';
import {ApprovalHistory} from '../contracts/WorkOrders';
import {CRUMB,label,inr,day,dt,TODAY,tag,opt,nullify,qsOf,Loading,DocCell,Actions,useSave,Register,EmpCell} from './Hr';

const sum=(xs:any[],k:string)=>xs.reduce((a,x)=>a+Number(x[k]??0),0);
const DEC:Record<string,string>={pending:'gold',approved:'green',partial:'blue',rejected:'red'};
const POLICY:Record<string,string>={group_health:'Group health (GMC)',group_accident:'Group personal accident (GPA)',group_term_life:'Group term life (GTL)',employees_compensation:"Employees' Compensation (EC Act 1923)"};
const COVER:Record<string,string>={active:'green',expiring:'gold',expired:'red',upcoming:'blue'};
const EVAL:Record<string,string>={self_review:'Self review',manager_review:'Manager review',calibration:'HR calibration',published:'Published'};
const stageLabel=(v?:string)=>v==='approve'?'Reporting manager':v==='approve_finance'?'Finance verification':undefined;

// ---- HR-03 / HR-06 claims --------------------------------------------------------------------------------------------------
function ClaimRegister({travel}:{travel?:boolean}){
 const nav=useNavigate(),[status,setStatus]=useState<string>(),[mine,setMine]=useState(false);
 return <Register title={travel?'Travel Reimbursement':'Expense Claims'} crumb={travel?'Travel':'Claims'} path="/expense-claims" qkey={travel?'travel-claims':'expense-claims'} extraQs={{status,mine:mine?1:'',kind:travel?'travel':undefined}}
  sub={travel?'Site visits, NHAI / PWD / Railway inspections and HO meetings: fare, lodging and DA within the city-class policy. Manager approves, finance decides each line and pays by bank or with the next payroll.':'Site expenses (night-pour refreshments, local conveyance, mobile data, first aid). Claimed amounts are never overwritten — finance records the approved amount per line; a paid bill can never be paid again.'}
  actions={<Space><Button icon={<SettingOutlined/>} onClick={()=>nav('/hr/claims/policy')}>Policy limits</Button><Button type="primary" icon={<PlusOutlined/>} onClick={()=>nav(`/hr/claims/new${travel?'?kind=travel':''}`)}>New claim</Button></Space>}
  filters={<Space wrap><Select allowClear placeholder="Any state" value={status} onChange={setStatus} style={{width:170}} options={opt(['draft','in_review','returned','approved','settled','rejected'])}/><Space><span>Only mine</span><Switch checked={mine} onChange={setMine}/></Space></Space>}
  metrics={(rows)=>[{label:'Awaiting approval',value:rows.filter(x=>x.status==='in_review').length,tone:'amber'},{label:'Approved, unpaid',value:inr(sum(rows.filter(x=>x.status==='approved'),'approvedTotal')),tone:'amber'},
   {label:'Paid',value:inr(sum(rows.filter(x=>x.status==='settled'),'approvedTotal'))},{label:'Flagged lines',value:rows.reduce((a,x)=>a+x.flags.duplicates+x.flags.exceptions,0),hint:'duplicates / exceptions'}]}
  cols={[{title:'Claim',render:(_:any,x:any)=><DocCell to={`/hr/claims/${x.id}`} d={x} sub={`${label(x.kind)}${x.kind==='travel'?` · ${x.tripFrom} → ${x.tripTo}`:''}`}/>},{title:'Employee',render:(_:any,x:any)=><EmpCell e={x.employee}/>},
   {title:'Purpose',dataIndex:'purpose',ellipsis:true},{title:'Dates',render:(_:any,x:any)=>`${day(x.startDate)} – ${day(x.endDate)}`},{title:'Claimed',dataIndex:'claimedTotal',render:(v:string)=>inr(v)},
   {title:'Approved',render:(_:any,x:any)=>['approved','settled'].includes(x.status)?<b>{inr(x.approvedTotal)}</b>:'—'},{title:'Pay via',dataIndex:'channel',render:(v:string)=>v==='payroll'?'Payroll':'Bank'},
   {title:'Flags',render:(_:any,x:any)=><Space size={4}>{x.flags.duplicates>0&&<Tag color="red">{x.flags.duplicates} duplicate</Tag>}{x.flags.exceptions>0&&<Tag color="gold">{x.flags.exceptions} exception</Tag>}</Space>},{title:'State',dataIndex:'status',render:tag}]}/>;
}
export const Claims=()=><ClaimRegister/>;
export const TravelClaims=()=><ClaimRegister travel/>;

export function ClaimForm(){
 const {id}=useParams(),[form]=Form.useForm(),ch=useQuery({queryKey:['claim-choices'],queryFn:()=>api('/expense-claims/choices')});
 const r=useQuery({queryKey:['expense-claim',id],queryFn:()=>api(`/expense-claims/${id}`),enabled:!!id});useRecordContext(id,r.data?.projectId,undefined,r.data?.entityId);
 const {save,busy,error}=useSave('/expense-claims','/hr/claims',id,r.data?.version);
 const kind=Form.useWatch('kind',form)??'travel',city=Form.useWatch('cityClass',form),lines=Form.useWatch('lines',form)??[];
 const cats=(ch.data?.categories??[]).filter((c:any)=>kind==='travel'?c.travel:c.general),byId=Object.fromEntries((ch.data?.categories??[]).map((c:any)=>[c.id,c]));
 useEffect(()=>{const k=new URLSearchParams(location.search).get('kind');if(!id&&k)form.setFieldValue('kind',k);},[id,form]);
 useEffect(()=>{if(r.data)form.setFieldsValue({...r.data,startDate:r.data.startDate,endDate:r.data.endDate,lines:r.data.lines.map((L:any)=>({...L,amount:Number(L.amount),days:Number(L.days),km:L.km?Number(L.km):undefined}))});},[r.data,form]);
 const capOf=(L:any)=>{const c=byId[L?.categoryId];if(!c)return null;const g=ch.data?.me?.grade&&c.gradeCaps?.[ch.data.me.grade];const cap=Number(g??(city&&c.cityCaps?.[city])??c.cap);
  if(c.capBasis==='none'||(!cap&&c.capBasis!=='per_km'))return null;if(c.capBasis==='per_km')return {text:`₹${cap}/km`,limit:cap*(L.km??0)};const lim=c.capBasis==='per_day'?cap*(L.days||1):cap;return {text:c.capBasis==='per_day'?`₹${cap}/day`:`₹${cap}/claim`,limit:lim};};
 const submit=(v:any)=>{const b=nullify({...v,lines:(v.lines??[]).map((L:any)=>({...L,amount:L.amount!=null?String(L.amount):null,days:L.days!=null?String(L.days):null,km:L.km!=null?String(L.km):null}))},['employeeId','cityClass']);
  if(b.kind!=='travel'){b.cityClass='';b.tripFrom='';b.tripTo='';}if(id)delete b.employeeId;save(b);};
 const total=lines.reduce((a:number,L:any)=>a+Number(L?.amount??0),0);
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Edit ${r.data?.documentNo??''}`:kind==='travel'?'Travel claim':'Expense claim'} sub="Saved as a draft. Over-limit or bill-less lines need an exception reason; attach bills on the claim page." crumbs={[CRUMB,{label:'Claims',to:'/hr/claims'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={submit} initialValues={{kind:'travel',channel:'payroll',startDate:TODAY(),endDate:TODAY(),lines:[{date:TODAY(),hasReceipt:true,days:1}]}}><div className="wo-form-grid">
  {!id&&(ch.data?.staff??[]).length>1&&<Form.Item name="employeeId" label="Employee" extra="Leave blank for yourself"><Select allowClear showSearch optionFilterProp="label" options={(ch.data?.staff??[]).filter((e:any)=>e.id!==ch.data?.me?.id).map((e:any)=>({value:e.id,label:`${e.code} · ${e.name}`}))}/></Form.Item>}
  <Form.Item name="kind" label="Claim type" rules={[{required:true}]}><Select disabled={!!id} options={[{value:'travel',label:'Travel (outstation)'},{value:'general',label:'General / site expense'}]}/></Form.Item>
  <Form.Item name="channel" label="Pay through" rules={[{required:true}]}><Select options={[{value:'payroll',label:'Next payroll (reimbursement)'},{value:'bank',label:'Direct bank transfer'}]}/></Form.Item>
  <Form.Item name="startDate" label="From" rules={[{required:true}]}><Input type="date" max={TODAY()}/></Form.Item>
  <Form.Item name="endDate" label="To" rules={[{required:true}]}><Input type="date" max={TODAY()}/></Form.Item>
  {kind==='travel'&&<><Form.Item name="tripFrom" label="Trip from" rules={[{required:true}]}><Input maxLength={120} placeholder="Mumbai HO"/></Form.Item><Form.Item name="tripTo" label="Trip to" rules={[{required:true}]}><Input maxLength={120} placeholder="NHAI PIU Nagpur"/></Form.Item>
   <Form.Item name="cityClass" label="Destination city class" rules={[{required:true}]} extra="A: metro · B: other cities · C: towns / site camps"><Select options={(ch.data?.cityClasses??[]).map((c:string)=>({value:c,label:`Class ${c}`}))}/></Form.Item></>}</div>
  <Form.Item name="purpose" label="Business purpose" rules={[{required:true}]}><Input.TextArea rows={2} maxLength={500} placeholder="NHAI review meeting on pier P4 launching scheme"/></Form.Item>
  <Card size="small" className="nested-card" title="Expense lines" extra={<b>Total {inr(total,2)}</b>}><Form.List name="lines">{(fields,{add,remove})=><>{fields.map(f=>{const L=lines[f.name]??{},c=byId[L.categoryId],cap=capOf(L),over=cap&&Number(L.amount??0)>cap.limit,noBill=c&&L.hasReceipt===false&&Number(L.amount??0)>Number(c.receiptAbove);
   return <div key={f.key} className="wo-form-grid" style={{borderBottom:'1px solid #E9EDF5',marginBottom:8}}>
    <Form.Item name={[f.name,'categoryId']} label="Category" rules={[{required:true}]}><Select options={cats.map((c:any)=>({value:c.id,label:c.name}))}/></Form.Item>
    <Form.Item name={[f.name,'date']} label="Date" rules={[{required:true}]}><Input type="date" max={TODAY()}/></Form.Item>
    {c?.capBasis==='per_km'?<Form.Item name={[f.name,'km']} label="Kilometres" rules={[{required:true}]}><InputNumber min={0.1} className="full-width"/></Form.Item>
     :<Form.Item name={[f.name,'days']} label={c?.capBasis==='per_day'?'Days / nights':'Qty'}><InputNumber min={0.5} max={92} step={0.5} className="full-width"/></Form.Item>}
    <Form.Item name={[f.name,'amount']} label="Amount (₹)" rules={c?.capBasis==='per_km'?[]:[{required:true}]} extra={cap?<span style={{color:over?'#DC3545':undefined}}>Limit {cap.text}{over?` — eligible ${inr(cap.limit)}`:''}</span>:undefined}><InputNumber min={1} className="full-width"/></Form.Item>
    <Form.Item name={[f.name,'vendor']} label="Vendor / issuer"><Input maxLength={160} placeholder="IRCTC / hotel / fuel pump"/></Form.Item>
    <Form.Item name={[f.name,'receiptNo']} label="Bill / ticket no."><Input maxLength={60}/></Form.Item>
    <Form.Item name={[f.name,'hasReceipt']} label="Bill attached" valuePropName="checked"><Switch/></Form.Item>
    <Form.Item name={[f.name,'description']} label="Description"><Input maxLength={300}/></Form.Item>
    {(over||noBill||L.exceptionReason)&&<Form.Item name={[f.name,'exceptionReason']} label="Exception reason" rules={[{required:!!(over||noBill),message:'Required for over-limit / no-bill lines'}]}><Input maxLength={300} placeholder="Only hotel near the PIU office had rooms"/></Form.Item>}
    <Form.Item label=" "><Button danger icon={<MinusCircleOutlined/>} onClick={()=>remove(f.name)} disabled={fields.length<2}>Remove</Button></Form.Item></div>;})}
   <Button icon={<PlusOutlined/>} onClick={()=>add({date:form.getFieldValue('endDate')??TODAY(),hasReceipt:true,days:1})}>Add line</Button></>}</Form.List></Card>
  <Button type="primary" htmlType="submit" loading={busy} style={{marginTop:16}}>Save draft</Button></Form></Card></Space>;
}

function LineDecision({c,line,onClose}:{c:any;line:any;onClose:()=>void}){
 const [form]=Form.useForm(),qc=useQueryClient(),[busy,setBusy]=useState(false),[error,setError]=useState(''),dec=Form.useWatch('decision',form);
 const go=async(v:any)=>{setBusy(true);setError('');try{await api(`/expense-claims/${c.id}/review-line`,{method:'POST',body:{...v,amount:v.amount!=null?String(v.amount):null,lineId:line.id,expectedVersion:c.version}});await qc.invalidateQueries();onClose();}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 return <Modal open onCancel={onClose} title={`${line.category} · ${inr(line.amount,2)}`} footer={null} destroyOnHidden>{error&&<Alert type="error" showIcon message={error} style={{marginBottom:12}}/>}
 <Alert type="info" showIcon style={{marginBottom:12}} message={`Policy-eligible ${inr(line.eligible,2)}. The claimed amount stays on record; your decision is stored separately with your name.`}/>
 <Form form={form} layout="vertical" onFinish={go} initialValues={{decision:'approved'}}>
  <Form.Item name="decision" label="Decision"><Select options={[{value:'approved',label:`Approve eligible ${inr(line.eligible,2)}`},{value:'partial',label:'Approve part'},{value:'rejected',label:'Reject line'}]}/></Form.Item>
  {dec==='partial'&&<Form.Item name="amount" label="Approved amount (₹)" rules={[{required:true}]}><InputNumber min={1} max={Number(line.amount)-0.01} className="full-width"/></Form.Item>}
  <Form.Item name="note" label="Reason" rules={dec!=='approved'?[{required:true,message:'Record the reason'}]:[]}><Input.TextArea rows={2} maxLength={300}/></Form.Item>
  <Button type="primary" htmlType="submit" loading={busy}>Record</Button></Form></Modal>;
}

export function ClaimDetail(){
 const {id}=useParams(),nav=useNavigate(),r=useQuery({queryKey:['expense-claim',id],queryFn:()=>api(`/expense-claims/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 const [line,setLine]=useState<any>();
 if(!d)return <Loading r={r} what="claim"/>;
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${d.kind==='travel'?`${d.tripFrom} → ${d.tripTo}`:'Expense claim'}`} sub={`${d.employee.code} · ${d.employee.name} · ${day(d.startDate)} – ${day(d.endDate)}${d.cityClass?` · class ${d.cityClass} city`:''} · pay via ${d.channel}`}
  crumbs={[CRUMB,{label:d.kind==='travel'?'Travel':'Claims',to:d.kind==='travel'?'/hr/travel':'/hr/claims'},{label:d.documentNo}]}
  actions={<Space wrap>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/hr/claims/${id}/edit`)}>Edit</Button>}
   <Actions path={`/expense-claims/${id}`} record={d} cfg={{approve:{label:d.stage==='approve_finance'?'Finance approve':'Approve',hint:d.stage==='approve_finance'?'Lines you have not decided are approved at their policy-eligible amount.':undefined},settle:{label:'Mark paid (bank)',primary:true,note:'required',hint:'Enter the bank / UTR reference. Posts reimbursement against bank clearing once.'}}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Draft'},{key:'in_review',label:stageLabel(d.stage)??'Approval'},{key:'approved',label:'Approved'},{key:'settled',label:'Paid'}]} status={d.status}/>
 {d.status==='approved'&&d.channel==='payroll'&&<Alert type="info" showIcon message="Paid with the next payroll run as a reimbursement (outside PF / ESI / PT)."/>}
 {d.status==='settled'&&<Alert type="success" showIcon message={`Paid ${dt(d.settledAt)} · ${d.settlementRef}`} description={d.payrollRun?<Link to={`/hr/payroll/${d.payrollRun.id}`}>Payroll {d.payrollRun.documentNo}</Link>:undefined}/>}
 {d.canReviewLines&&<Alert type="warning" showIcon message="Finance stage — decide each line (approve / part / reject), then approve the claim."/>}
 <RegisterOverview metrics={[{label:'Claimed',value:inr(d.claimedTotal,2)},{label:'Policy-eligible',value:inr(sum(d.lines,'eligible'),2)},{label:'Approved',value:['approved','settled'].includes(d.status)?inr(d.approvedTotal,2):'—'},
  {label:'Flags',value:d.flags.duplicates+d.flags.exceptions,tone:d.flags.duplicates?'red':undefined,hint:`${d.flags.duplicates} duplicate · ${d.flags.exceptions} exception`}] as any}/>
 <Tabs items={[{key:'l',label:`Lines (${d.lines.length})`,children:<Card className="card"><Table rowKey="id" size="small" pagination={false} dataSource={d.lines} scroll={{x:1100}} columns={[
   {title:'Date',dataIndex:'date',render:day},{title:'Category',render:(_:any,x:any)=><div className="vd-name"><b>{x.category}</b><small>{x.description}</small></div>},{title:'Bill',render:(_:any,x:any)=><div className="vd-name"><span>{x.vendor||'—'}</span><small>{x.receiptNo}{!x.hasReceipt&&' · no bill'}</small></div>},
   {title:'Qty',render:(_:any,x:any)=>x.km?`${x.km} km`:x.days},{title:'Claimed',dataIndex:'amount',render:(v:string)=>inr(v,2)},{title:'Eligible',render:(_:any,x:any)=><span style={{color:x.overCap?'#DC3545':undefined}}>{inr(x.eligible,2)}</span>},
   {title:'Flags',render:(_:any,x:any)=><Space direction="vertical" size={2}>{x.duplicateOf&&<Tag color="red">Same bill in {x.duplicateOf}</Tag>}{x.exceptionReason&&<Tooltip title={x.exceptionReason}><Tag color="gold">Exception</Tag></Tooltip>}</Space>},
   {title:'Decision',render:(_:any,x:any)=>x.decision==='pending'?<Tag color="gold">Pending</Tag>:<div className="vd-name"><Tag color={DEC[x.decision]}>{label(x.decision)} {x.approvedAmount!=null&&inr(x.approvedAmount,2)}</Tag><small>{x.decisionNote}{x.decidedBy?` — ${x.decidedBy.name}`:''}</small></div>},
   {title:'',render:(_:any,x:any)=>d.canReviewLines&&<Button size="small" onClick={()=>setLine(x)}>Decide</Button>}]}/></Card>},
  {key:'f',label:'Bills',children:<Card className="card"><RecordAttachments record={d.id} entity={d.entityId} ownerType="hr.expenseclaim" editable={['draft','returned','rejected','in_review'].includes(d.status)} basePath={`/hr/claims/${id}`} backLabel="Back to claim" title="Bills, tickets & boarding passes"/></Card>},
  {key:'j',label:`Posting (${d.postings.length})`,children:<Card className="card">{d.postings.length?d.postings.map((p:any)=><Table key={p.sourceKey} rowKey="account" size="small" pagination={false} dataSource={p.entries} title={()=>`${label(p.kind)} · ${day(p.on)}`}
    columns={[{title:'Account',dataIndex:'account'},{title:'Cost centre',render:(_:any,x:any)=>x.project??'—'},{title:'Debit',dataIndex:'debit',render:(v:string)=>Number(v)?inr(v,2):''},{title:'Credit',dataIndex:'credit',render:(v:string)=>Number(v)?inr(v,2):''}]}/>)
   :<Empty description={d.channel==='payroll'?'Posted inside the payroll journal of the run that pays it.':'Finance posts on payment.'}/>}</Card>},
  {key:'h',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/>
 {line&&<LineDecision c={d} line={line} onClose={()=>setLine(undefined)}/>}</Space>;
}

export function ExpensePolicy(){
 const qc=useQueryClient(),{message}=App.useApp(),ch=useQuery({queryKey:['claim-choices'],queryFn:()=>api('/expense-claims/choices')}),[edit,setEdit]=useState<any>(),[form]=Form.useForm();
 const can=ch.data?.canConfigure;
 const go=async(v:any)=>{try{const s=(x:any)=>x==null||x===''?undefined:String(x);const cc:any={};for(const k of ['A','B','C'])if(v[`city${k}`]!=null&&v[`city${k}`]!=='')cc[k]=String(v[`city${k}`]);
  await api('/expense-claims/category',{method:'POST',body:{id:edit.id,expectedVersion:edit.version,capBasis:v.capBasis,cap:s(v.cap),receiptAbove:s(v.receiptAbove),cityCaps:cc,isActive:v.isActive}});await qc.invalidateQueries({queryKey:['claim-choices']});setEdit(undefined);message.success('Policy updated (versioned)');}catch(e){message.error(errorText(e));}};
 return <Space direction="vertical" className="full-width"><PageHeader title="Claim policy limits" sub="Per-category caps by city class (A / B / C), per day, per km or per claim; bills needed above the receipt limit. Changes apply to new / edited claims and are audited." crumbs={[CRUMB,{label:'Claims',to:'/hr/claims'},{label:'Policy'}]}/>
 {ch.error&&<Alert type="error" message={errorText(ch.error)}/>}
 <Card className="card"><Table rowKey="id" loading={ch.isLoading} dataSource={ch.data?.categories??[]} pagination={false} columns={[{title:'Category',render:(_:any,x:any)=><div className="vd-name"><b>{x.name}</b><small>{x.code}{x.travel?' · travel':''}{x.general?' · general':''}</small></div>},
  {title:'Basis',dataIndex:'capBasis',render:(v:string)=>label(v)},{title:'Default cap',dataIndex:'cap',render:(v:string)=>Number(v)?inr(v):'No cap'},{title:'City A / B / C',render:(_:any,x:any)=>['A','B','C'].map(k=>x.cityCaps?.[k]?inr(x.cityCaps[k]):'—').join(' / ')},
  {title:'Bill needed above',dataIndex:'receiptAbove',render:(v:string)=>Number(v)>=100000?'Not needed':inr(v)},{title:'v',dataIndex:'version'},
  {title:'',render:(_:any,x:any)=>can&&<Button size="small" icon={<EditOutlined/>} onClick={()=>{setEdit(x);form.setFieldsValue({capBasis:x.capBasis,cap:Number(x.cap),receiptAbove:Number(x.receiptAbove),isActive:x.isActive,cityA:x.cityCaps?.A,cityB:x.cityCaps?.B,cityC:x.cityCaps?.C});}}/>}]}/></Card>
 <Modal open={!!edit} onCancel={()=>setEdit(undefined)} title={edit?.name} onOk={()=>form.submit()} destroyOnHidden><Form form={form} layout="vertical" onFinish={go}>
  <Form.Item name="capBasis" label="Cap basis"><Select options={opt(['none','per_day','per_km','per_claim'])}/></Form.Item><Form.Item name="cap" label="Default cap (₹, 0 = none)"><InputNumber min={0} className="full-width"/></Form.Item>
  <Space>{['A','B','C'].map(k=><Form.Item key={k} name={`city${k}`} label={`City ${k}`}><InputNumber min={0}/></Form.Item>)}</Space>
  <Form.Item name="receiptAbove" label="Bill needed above (₹)"><InputNumber min={0} className="full-width"/></Form.Item><Form.Item name="isActive" label="Active" valuePropName="checked"><Switch/></Form.Item></Form></Modal></Space>;
}

// ---- HR-07 insurance -------------------------------------------------------------------------------------------------------
export function Insurance(){
 const [status,setStatus]=useState<string>(),nav=useNavigate();
 return <Register title="Insurance" crumb="Insurance" path="/insurance-policies" qkey="insurance-policies" extraQs={{status}}
  sub="Group health, accident, term life and project-wise Employees' Compensation policies. Members and dependants are kept by the benefits administrator; dependants and claims are restricted."
  actions={<Space><Button icon={<SafetyCertificateOutlined/>} onClick={()=>nav('/hr/my-cover')}>My cover</Button><Button type="primary" icon={<PlusOutlined/>} onClick={()=>nav('/hr/insurance/new')}>New policy</Button></Space>}
  filters={<Select allowClear placeholder="Any state" value={status} onChange={setStatus} style={{width:170}} options={opt(['draft','in_review','returned','approved'])}/>}
  metrics={(rows)=>[{label:'Active policies',value:rows.filter(x=>x.status==='approved'&&['active','expiring'].includes(x.coverState)).length},{label:'Expiring ≤ 30 days',value:rows.filter(x=>x.status==='approved'&&x.coverState==='expiring').length,tone:'amber'},
   {label:'Members covered',value:sum(rows.filter(x=>x.status==='approved'),'members')},{label:'Members to review',value:sum(rows,'flagged'),tone:sum(rows,'flagged')?'red':undefined}]}
  cols={[{title:'Policy',render:(_:any,x:any)=><DocCell to={`/hr/insurance/${x.id}`} d={x} sub={`${x.policyNo} · ${x.insurer}`}/>},{title:'Type',dataIndex:'kind',render:(v:string)=>POLICY[v]??label(v)},{title:'Project',render:(_:any,x:any)=>x.projectCode??'All'},
   {title:'Coverage',render:(_:any,x:any)=><div className="vd-name"><span>{day(x.coverageStart)} – {day(x.coverageEnd)}</span><Tag color={COVER[x.coverState]}>{label(x.coverState)}</Tag></div>},{title:'Sum insured',dataIndex:'sumInsured',render:(v:string)=>inr(v)},
   {title:'Members',render:(_:any,x:any)=><Space>{x.members}{x.flagged>0&&<Tag color="red">{x.flagged} to review</Tag>}</Space>},{title:'State',dataIndex:'status',render:tag}]}/>;
}

export function PolicyForm(){
 const {id}=useParams(),[form]=Form.useForm(),ch=useQuery({queryKey:['insurance-choices'],queryFn:()=>api('/insurance-policies/choices')});
 const renew=new URLSearchParams(location.search).get('renew');
 const r=useQuery({queryKey:['insurance-policy',id??renew],queryFn:()=>api(`/insurance-policies/${id??renew}`),enabled:!!(id||renew)});useRecordContext(id,r.data?.projectId,undefined,r.data?.entityId);
 const {save,busy,error}=useSave('/insurance-policies','/hr/insurance',id,r.data?.version),kind=Form.useWatch('kind',form),ent=Form.useWatch('entityId',form);
 useEffect(()=>{if(!r.data)return;const v={...r.data,sumInsured:Number(r.data.sumInsured),premium:Number(r.data.premium)};
  if(renew&&!id){const s=dayjs(r.data.coverageEnd).add(1,'day');Object.assign(v,{policyNo:'',coverageStart:s.format('YYYY-MM-DD'),coverageEnd:s.add(1,'year').subtract(1,'day').format('YYYY-MM-DD'),renewalOfId:renew});}form.setFieldsValue(v);},[r.data,form]);
 useEffect(()=>{if(ch.data&&!id&&!renew&&!form.getFieldValue('entityId'))form.setFieldValue('entityId',ch.data.entities[0]?.id);},[ch.data]);
 const submit=(v:any)=>{const b=nullify({...v,sumInsured:String(v.sumInsured),premium:String(v.premium??0)},['projectId','renewalOfId']);if(id){delete b.entityId;delete b.renewalOfId;}save(b);};
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Edit ${r.data?.documentNo??''}`:renew?`Renew ${r.data?.policyNo??''}`:'New insurance policy'} sub={renew?'Members and dependants are carried to the renewal draft; review before approval.':'Enrol members on the policy page, then send it to HR for approval.'} crumbs={[CRUMB,{label:'Insurance',to:'/hr/insurance'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={submit} initialValues={{kind:'group_health',coversDependants:true,eligibleTypes:[],eligibleGrades:[],projectOnly:false}}><Form.Item name="renewalOfId" hidden><Input/></Form.Item><div className="wo-form-grid">
  {!id&&<Form.Item name="entityId" label="Company" rules={[{required:true}]}><Select disabled={!!renew} options={(ch.data?.entities??[]).map((e:any)=>({value:e.id,label:e.name}))}/></Form.Item>}
  <Form.Item name="kind" label="Policy type" rules={[{required:true}]}><Select options={(ch.data?.kinds??[]).map((k:string)=>({value:k,label:POLICY[k]??label(k)}))}/></Form.Item>
  <Form.Item name="insurer" label="Insurer" rules={[{required:true}]}><Input maxLength={160} placeholder="New India Assurance"/></Form.Item>
  <Form.Item name="policyNo" label="Policy number" rules={[{required:true}]}><Input maxLength={60}/></Form.Item>
  <Form.Item name="tpa" label="TPA"><Input maxLength={160} placeholder="MD India / Medi Assist"/></Form.Item>
  <Form.Item name="coverageStart" label="Coverage from" rules={[{required:true}]}><Input type="date"/></Form.Item>
  <Form.Item name="coverageEnd" label="Coverage to" rules={[{required:true}]}><Input type="date"/></Form.Item>
  <Form.Item name="sumInsured" label="Sum insured per member (₹)" rules={[{required:true}]}><InputNumber min={1} className="full-width"/></Form.Item>
  <Form.Item name="premium" label="Annual premium (₹)"><InputNumber min={0} className="full-width"/></Form.Item>
  <Form.Item name="projectId" label="Project" rules={kind==='employees_compensation'?[{required:true,message:'EC policy is per project / site'}]:[]}><Select allowClear options={(ch.data?.projects??[]).filter((p:any)=>!ent||p.entityId===ent).map((p:any)=>({value:p.id,label:`${p.code} · ${p.name}`}))}/></Form.Item>
  <Form.Item name="eligibleTypes" label="Employment types (blank = all)"><Select mode="multiple" options={opt(ch.data?.employmentTypes)}/></Form.Item>
  <Form.Item name="eligibleGrades" label="Grades (blank = all)"><Select mode="multiple" options={(ch.data?.grades??[]).map((g:string)=>({value:g,label:g}))}/></Form.Item>
  <Form.Item name="coversDependants" label="Covers dependants" valuePropName="checked"><Switch/></Form.Item>
  <Form.Item name="projectOnly" label="Only staff of the project" valuePropName="checked"><Switch/></Form.Item></div>
  <Form.Item name="notes" label="Notes"><Input.TextArea rows={2} maxLength={500}/></Form.Item>
  <Button type="primary" htmlType="submit" loading={busy}>Save draft</Button></Form></Card></Space>;
}

function EnrollModal({p,onClose}:{p:any;onClose:()=>void}){
 const [form]=Form.useForm(),qc=useQueryClient(),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const ch=useQuery({queryKey:['insurance-choices'],queryFn:()=>api('/insurance-policies/choices')});
 const go=async(v:any)=>{setBusy(true);setError('');try{await api(`/insurance-policies/${p.id}/enroll`,{method:'POST',body:{...v,sumInsured:v.sumInsured?String(v.sumInsured):null,dependants:(v.dependants??[]).map((x:any)=>nullify({...x},['dateOfBirth']))}});await qc.invalidateQueries();onClose();}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 return <Modal open onCancel={onClose} title="Enrol member" footer={null} width={720} destroyOnHidden>{error&&<Alert type="error" showIcon message={error} style={{marginBottom:12}}/>}
 <Form form={form} layout="vertical" onFinish={go}><div className="wo-form-grid">
  <Form.Item name="employeeId" label="Employee" rules={[{required:true}]}><Select showSearch optionFilterProp="label" options={[...p.eligibleNotEnrolled,...p.enrollments.filter((x:any)=>x.status==='enrolled').map((x:any)=>x.employee)].map((e:any)=>({value:e.id,label:`${e.code} · ${e.name}`}))}/></Form.Item>
  <Form.Item name="sumInsured" label="Sum insured (₹)" extra={`Up to ${inr(p.sumInsured)}`}><InputNumber min={1} max={Number(p.sumInsured)} className="full-width"/></Form.Item>
  <Form.Item name="memberId" label="Insurer member ID"><Input maxLength={60}/></Form.Item></div>
  {p.coversDependants&&<Card size="small" className="nested-card" title="Dependants (restricted)"><Form.List name="dependants">{(fields,{add,remove})=><>{fields.map(f=><Space key={f.key} align="start" wrap className="crit-row">
   <Form.Item name={[f.name,'name']} rules={[{required:true}]}><Input placeholder="Name" maxLength={120}/></Form.Item>
   <Form.Item name={[f.name,'relation']} rules={[{required:true}]}><Select style={{width:140}} placeholder="Relation" options={opt(ch.data?.relations)}/></Form.Item>
   <Form.Item name={[f.name,'dateOfBirth']}><Input type="date" max={TODAY()}/></Form.Item><MinusCircleOutlined onClick={()=>remove(f.name)}/></Space>)}
   <Button icon={<PlusOutlined/>} onClick={()=>add()}>Add dependant</Button></>}</Form.List></Card>}
  <Button type="primary" htmlType="submit" loading={busy} style={{marginTop:12}}>Enrol</Button></Form></Modal>;
}

function InsClaimModal({p,en,onClose}:{p:any;en:any;onClose:()=>void}){
 const [form]=Form.useForm(),qc=useQueryClient(),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const go=async(v:any)=>{setBusy(true);setError('');try{await api(`/insurance-policies/${p.id}/claim`,{method:'POST',body:{...v,amount:String(v.amount),enrollmentId:en.id}});await qc.invalidateQueries();onClose();}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 return <Modal open onCancel={onClose} title={`Claim intimation — ${en.employee.code} · ${en.employee.name}`} footer={null} destroyOnHidden>{error&&<Alert type="error" showIcon message={error} style={{marginBottom:12}}/>}
 <Alert type="info" showIcon style={{marginBottom:12}} message="Record only the insurer / TPA reference — no medical details. The policy terms on the claim date are kept with it."/>
 <Form form={form} layout="vertical" onFinish={go} initialValues={{claimant:'self',claimDate:TODAY()}}>
  <Form.Item name="claimNo" label="Insurer / TPA claim no." rules={[{required:true}]}><Input maxLength={60}/></Form.Item>
  <Form.Item name="claimDate" label="Claim / incident date" rules={[{required:true}]}><Input type="date" max={TODAY()}/></Form.Item>
  <Form.Item name="claimant" label="Claimant"><Select options={[{value:'self',label:'Member'},...(en.dependants??[]).map((x:any)=>({value:x.relation,label:`${x.name} (${label(x.relation)})`}))]}/></Form.Item>
  <Form.Item name="amount" label="Claimed (₹)" rules={[{required:true}]}><InputNumber min={1} className="full-width"/></Form.Item>
  <Form.Item name="note" label="Note"><Input maxLength={300}/></Form.Item><Button type="primary" htmlType="submit" loading={busy}>Record</Button></Form></Modal>;
}

export function PolicyDetail(){
 const {id}=useParams(),nav=useNavigate(),qc=useQueryClient(),{message,modal}=App.useApp(),r=useQuery({queryKey:['insurance-policy',id],queryFn:()=>api(`/insurance-policies/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 const [enrol,setEnrol]=useState(false),[claimFor,setClaimFor]=useState<any>();
 if(!d)return <Loading r={r} what="policy"/>;
 const post=async(path:string,body:any,ok:string)=>{try{const x=await api(`/insurance-policies/${id}/${path}`,{method:'POST',body});await qc.invalidateQueries();message.success(x?.enrolled!==undefined?`${x.enrolled} member(s) enrolled`:ok);}catch(e){message.error(errorText(e));}};
 const exit=(en:any)=>{let reason='';modal.confirm({title:`Exit ${en.employee.code} · ${en.employee.name}?`,content:<Input.TextArea rows={2} placeholder="Reason (separated, moved project …)" onChange={e=>{reason=e.target.value;}}/>,onOk:()=>reason.trim()?post('exit',{enrollmentId:en.id,reason},'Member exited'):Promise.reject(message.error('Record the reason'))});};
 const claimStatus=(c:any,status:string)=>{let amt='';modal.confirm({title:`Mark ${c.claimNo} ${label(status)}`,content:status==='settled'?<InputNumber min={0} max={Number(c.amount)} className="full-width" placeholder="Settled amount" onChange={v=>{amt=String(v??'');}}/>:undefined,
  onOk:()=>post('claim-status',{claimId:c.id,status,settledAmount:amt||null},'Claim updated')});};
 const members=d.enrollments.filter((x:any)=>x.status==='enrolled');
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${d.policyNo}`} sub={`${POLICY[d.kind]??d.kind} · ${d.insurer}${d.tpa?` (TPA ${d.tpa})`:''} · ${day(d.coverageStart)} – ${day(d.coverageEnd)}${d.projectCode?` · ${d.projectCode}`:''}`}
  crumbs={[CRUMB,{label:'Insurance',to:'/hr/insurance'},{label:d.documentNo}]}
  actions={<Space wrap>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/hr/insurance/${id}/edit`)}>Edit</Button>}
   {d.canEnroll&&<><Button icon={<PlusOutlined/>} onClick={()=>setEnrol(true)}>Enrol member</Button><Button icon={<UsergroupAddOutlined/>} onClick={()=>post('enroll-eligible',{},'Enrolled')}>Enrol all eligible ({d.eligibleNotEnrolled.length})</Button></>}
   {d.status==='approved'&&d.canSeeDependants&&<Button onClick={()=>nav(`/hr/insurance/new?renew=${id}`)}>Renew</Button>}
   <Actions path={`/insurance-policies/${id}`} record={d} cfg={{submit:{label:'Send for approval'}}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Draft & enrolment'},{key:'in_review',label:'HR approval'},{key:'approved',label:'In force'}]} status={d.status}/>
 {d.coverState==='expired'&&<Alert type="error" showIcon message="Coverage has expired — members are flagged for review until an approved renewal covers them."/>}
 {d.coverState==='expiring'&&<Alert type="warning" showIcon message={`Coverage ends ${day(d.coverageEnd)} — start the renewal.`}/>}
 {d.renewalOf&&<Alert type="info" showIcon message={<>Renewal of <Link to={`/hr/insurance/${d.renewalOf.id}`}>{d.renewalOf.documentNo}</Link></>}/>}
 <RegisterOverview metrics={[{label:'Members',value:members.length},{label:'Sum insured',value:inr(d.sumInsured)},{label:'Premium',value:inr(d.premium)},{label:'To review',value:d.flagged,tone:d.flagged?'red':undefined},{label:'Eligible, not enrolled',value:d.eligibleNotEnrolled.length}] as any}/>
 <Tabs items={[{key:'m',label:`Members (${members.length})`,children:<Card className="card">{!d.canSeeDependants&&<Alert type="info" showIcon style={{marginBottom:12}} message="Dependants and claims are visible only to HR / benefits administration."/>}
  <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" size="small" dataSource={d.enrollments} scroll={{x:1000}} columns={[{title:'Employee',render:(_:any,x:any)=><EmpCell e={x.employee}/>},{title:'From',dataIndex:'fromDate',render:day},{title:'To',dataIndex:'toDate',render:day},{title:'Sum insured',dataIndex:'sumInsured',render:(v:string)=>inr(v)},
   {title:'Dependants',render:(_:any,x:any)=>x.dependants?x.dependants.map((y:any)=>`${y.name} (${label(y.relation)})`).join(', ')||'—':x.dependantCount},
   {title:'Claims',render:(_:any,x:any)=>x.claims?<Space direction="vertical" size={2}>{x.claims.map((c:any)=><Space key={c.id} size={4}><Tag color={c.status==='settled'?'green':c.status==='repudiated'?'red':'gold'}>{c.claimNo} · {inr(c.amount)}{c.settledAmount!=null?` → ${inr(c.settledAmount)}`:''}</Tag>
     {!['settled','repudiated'].includes(c.status)&&<Select size="small" placeholder="Status" style={{width:120}} onChange={(v)=>claimStatus(c,v)} options={opt(['approved','settled','repudiated'])}/>}</Space>)}</Space>:'—'},
   {title:'State',render:(_:any,x:any)=><Space direction="vertical" size={2}>{tag(x.status)}{x.reviewFlag&&<Tag color="red">{x.reviewFlag}</Tag>}</Space>},
   {title:'',render:(_:any,x:any)=>x.status==='enrolled'&&<Space>{d.canSeeDependants&&d.status==='approved'&&<Button size="small" onClick={()=>setClaimFor(x)}>Claim</Button>}{d.canEnroll&&<Button size="small" danger onClick={()=>exit(x)}>Exit</Button>}</Space>}]}/></Card>},
  {key:'e',label:`Eligible, not enrolled (${d.eligibleNotEnrolled.length})`,children:<Card className="card"><Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" size="small" dataSource={d.eligibleNotEnrolled} columns={[{title:'Employee',render:(_:any,x:any)=><EmpCell e={x}/>},{title:'Department',dataIndex:'department',render:(v:string)=>label(v)}]}/></Card>},
  {key:'t',label:'Terms',children:<Card className="card"><Descriptions bordered size="small" column={{xs:1,md:2}} items={[{label:'Employment types',children:d.eligibleTypes.map(label).join(', ')||'All'},{label:'Grades',children:d.eligibleGrades.join(', ')||'All'},
   {label:'Dependants',children:d.coversDependants?'Covered':'Member only'},{label:'Project only',children:d.projectOnly?'Yes':'No'},{label:'Notes',span:2,children:d.notes||'—'},
   {label:'Renewals',span:2,children:d.renewals.length?d.renewals.map((x:any)=><Link key={x.id} to={`/hr/insurance/${x.id}`} style={{marginRight:12}}>{x.documentNo} ({label(x.status)})</Link>):'—'}]}/></Card>},
  {key:'f',label:'Policy schedule',children:<Card className="card"><RecordAttachments record={d.id} entity={d.entityId} ownerType="hr.insurancepolicy" editable={d.canSeeDependants&&['draft','returned','rejected','approved'].includes(d.status)} basePath={`/hr/insurance/${id}`} backLabel="Back to policy" title="Policy schedule & endorsements"/></Card>},
  {key:'h',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/>
 {enrol&&<EnrollModal p={d} onClose={()=>setEnrol(false)}/>}{claimFor&&<InsClaimModal p={d} en={claimFor} onClose={()=>setClaimFor(undefined)}/>}</Space>;
}

export function MyCover(){
 const r=useQuery({queryKey:['my-cover'],queryFn:()=>api('/insurance-policies/my-cover')}),rows=r.data?.items??[];
 return <Space direction="vertical" className="full-width"><PageHeader title="My insurance cover" sub="Policies you and your dependants are enrolled in. Contact HR / benefits to add a dependant or for a claim." crumbs={[CRUMB,{label:'Insurance',to:'/hr/insurance'},{label:'My cover'}]}/>
 {r.error&&<Alert type="error" message={errorText(r.error)}/>}{!r.isLoading&&!rows.length&&<Card className="card"><Empty description="You are not enrolled in an active policy"/></Card>}
 {rows.map((x:any)=><Card key={x.id} className="card" title={`${POLICY[x.policy.kind]??x.policy.kind} — ${x.policy.insurer}`}><Descriptions bordered size="small" column={{xs:1,md:3}} items={[{label:'Policy no.',children:x.policy.policyNo},{label:'TPA',children:x.policy.tpa||'—'},{label:'Member ID',children:x.memberId||'—'},
  {label:'Coverage',children:`${day(x.policy.coverageStart)} – ${day(x.policy.coverageEnd)}`},{label:'Sum insured',children:inr(x.sumInsured)},{label:'Covered from',children:day(x.fromDate)},
  {label:'Dependants',span:3,children:x.dependants.map((y:any)=>`${y.name} (${label(y.relation)})`).join(', ')||'—'},{label:'Claims',span:3,children:x.claims.map((c:any)=>`${c.claimNo} · ${inr(c.amount)} · ${label(c.status)}`).join(' | ')||'—'}]}/></Card>)}</Space>;
}

// ---- HR-09 evaluation ------------------------------------------------------------------------------------------------------
function EvalTable({q,hr}:{q:string;hr?:boolean}){
 const r=useQuery({queryKey:['evaluations',q],queryFn:()=>api(`/evaluations?${q}`)}),rows=r.data?.items??[];
 return <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" size="small" loading={r.isLoading} dataSource={rows} locale={{emptyText:<Empty description="Nothing here"/>}} columns={[{title:'Employee',render:(_:any,x:any)=><EmpCell e={x.employee}/>},{title:'Cycle',render:(_:any,x:any)=><Link to={`/hr/evaluations/${x.id}`}>{x.cycle.name}</Link>},
  {title:'Reviewer',render:(_:any,x:any)=>x.reviewer?.name??<Tag color="red">Not assigned</Tag>},{title:'Score',render:(_:any,x:any)=>x.weightedScore??'—'},...(hr?[{title:'Final',render:(_:any,x:any)=>x.finalRating??'—'}]:[]),
  {title:'State',render:(_:any,x:any)=><Tag color={x.status==='published'?'green':'gold'}>{EVAL[x.status]??label(x.status)}</Tag>},{title:'',render:(_:any,x:any)=><Link to={`/hr/evaluations/${x.id}`}><Button size="small">Open</Button></Link>}]}/>;
}

export function Evaluation(){
 const nav=useNavigate(),ch=useQuery({queryKey:['review-choices'],queryFn:()=>api('/review-cycles/choices')}),hr=(ch.data?.entities??[]).length>0;
 const cy=useQuery({queryKey:['review-cycles'],queryFn:()=>api('/review-cycles'),enabled:hr}),cycles=cy.data?.items??[];
 return <Space direction="vertical" className="full-width"><PageHeader title="Performance evaluation" sub="Cycle → self review → reporting manager scores → HR calibration → publication → acknowledgement. Draft feedback stays inside the reviewer chain." crumbs={[CRUMB,{label:'Evaluation'}]}
  actions={hr&&<Button type="primary" icon={<PlusOutlined/>} onClick={()=>nav('/hr/reviews/new')}>New cycle</Button>}/>
 <Card className="card"><Tabs items={[{key:'me',label:'My evaluation',children:<EvalTable q="mine=1"/>},{key:'rv',label:'To review',children:<EvalTable q="toReview=1"/>},
  ...(hr?[{key:'cy',label:`Cycles (${cycles.length})`,children:<Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" size="small" dataSource={cycles} columns={[{title:'Cycle',render:(_:any,x:any)=><DocCell to={`/hr/reviews/${x.id}`} d={x} sub={x.name}/>},{title:'Period',render:(_:any,x:any)=>`${day(x.periodStart)} – ${day(x.periodEnd)}`},
   {title:'Self due',dataIndex:'selfDue',render:day},{title:'Manager due',dataIndex:'managerDue',render:day},{title:'Progress',render:(_:any,x:any)=>x.total?<Space size={4} wrap>{Object.entries(x.counts).map(([k,v])=><Tag key={k}>{EVAL[k]??k}: {v as number}</Tag>)}</Space>:'—'},{title:'State',dataIndex:'status',render:tag}]}/>},
   {key:'all',label:'All evaluations',children:<EvalTable q="" hr/>}]:[])]}/></Card></Space>;
}

export function CycleForm(){
 const {id}=useParams(),[form]=Form.useForm(),ch=useQuery({queryKey:['review-choices'],queryFn:()=>api('/review-cycles/choices')});
 const r=useQuery({queryKey:['review-cycle',id],queryFn:()=>api(`/review-cycles/${id}`),enabled:!!id});useRecordContext(id,undefined,undefined,r.data?.entityId);
 const {save,busy,error}=useSave('/review-cycles','/hr/reviews',id,r.data?.version),crit=Form.useWatch('criteria',form)??[];
 useEffect(()=>{if(r.data)form.setFieldsValue(r.data);},[r.data,form]);
 useEffect(()=>{if(ch.data&&!id){if(!form.getFieldValue('entityId'))form.setFieldValue('entityId',ch.data.entities[0]?.id);if(!form.getFieldValue('criteria')?.length)form.setFieldValue('criteria',ch.data.defaultCriteria);}},[ch.data]);
 const total=crit.reduce((a:number,x:any)=>a+Number(x?.weight??0),0);
 const submit=(v:any)=>{const b={...v};if(id)delete b.entityId;save(b);};
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Edit ${r.data?.documentNo??''}`:'New review cycle'} sub="On HR approval the cycle launches: one evaluation per eligible employee (≥ 90 days in the period) with the reporting manager as reviewer. Criteria are frozen at launch." crumbs={[CRUMB,{label:'Evaluation',to:'/hr/evaluation'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={submit} initialValues={{scaleMax:5,departments:[]}}><div className="wo-form-grid">
  {!id&&<Form.Item name="entityId" label="Company" rules={[{required:true}]}><Select options={(ch.data?.entities??[]).map((e:any)=>({value:e.id,label:e.name}))}/></Form.Item>}
  <Form.Item name="name" label="Name" rules={[{required:true}]}><Input maxLength={120} placeholder="Annual review FY 2026-27"/></Form.Item>
  <Form.Item name="periodStart" label="Period from" rules={[{required:true}]}><Input type="date"/></Form.Item><Form.Item name="periodEnd" label="Period to" rules={[{required:true}]}><Input type="date"/></Form.Item>
  <Form.Item name="selfDue" label="Self review due" rules={[{required:true}]}><Input type="date"/></Form.Item><Form.Item name="managerDue" label="Manager review due" rules={[{required:true}]}><Input type="date"/></Form.Item>
  <Form.Item name="scaleMax" label="Rating scale (1 – n)"><InputNumber min={3} max={10} className="full-width"/></Form.Item>
  <Form.Item name="departments" label="Departments (blank = all)"><Select mode="multiple" options={opt(ch.data?.departments)}/></Form.Item></div>
  <Card size="small" className="nested-card" title="Criteria" extra={<Tag color={total===100?'green':'red'}>Weights {total} / 100</Tag>}><Form.List name="criteria">{(fields,{add,remove})=><>{fields.map(f=><Space key={f.key} align="baseline" wrap>
   <Form.Item name={[f.name,'code']} rules={[{required:true}]}><Input placeholder="Code" style={{width:110}} maxLength={20}/></Form.Item><Form.Item name={[f.name,'name']} rules={[{required:true}]}><Input placeholder="Criterion" style={{width:380,maxWidth:'calc(100vw - 96px)'}} maxLength={160}/></Form.Item>
   <Form.Item name={[f.name,'weight']} rules={[{required:true}]}><InputNumber min={1} max={100} addonAfter="%"/></Form.Item><MinusCircleOutlined onClick={()=>remove(f.name)}/></Space>)}
   <Button icon={<PlusOutlined/>} onClick={()=>add({weight:10})}>Add criterion</Button></>}</Form.List></Card>
  <Button type="primary" htmlType="submit" loading={busy} style={{marginTop:16}}>Save draft</Button></Form></Card></Space>;
}

export function CycleDetail(){
 const {id}=useParams(),nav=useNavigate(),r=useQuery({queryKey:['review-cycle',id],queryFn:()=>api(`/review-cycles/${id}`)}),d=r.data;useRecordContext(id,undefined,undefined,d?.entityId);
 if(!d)return <Loading r={r} what="review cycle"/>;
 const c=d.counts??{};
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${d.name}`} sub={`${d.entity} · ${day(d.periodStart)} – ${day(d.periodEnd)} · self due ${day(d.selfDue)} · manager due ${day(d.managerDue)}`} crumbs={[CRUMB,{label:'Evaluation',to:'/hr/evaluation'},{label:d.documentNo}]}
  actions={<Space wrap>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/hr/reviews/${id}/edit`)}>Edit</Button>}
   <Actions path={`/review-cycles/${id}`} record={d} cfg={{submit:{label:'Send for launch approval'},approve:{label:'Approve & launch'},publish:{label:`Publish calibrated (${c.calibration??0})`,primary:true,note:'optional',hint:'Only evaluations with a final calibrated rating are published to employees.'},sync_reviewers:{label:'Sync reviewers',note:'none',hint:'Open reviews move to the current reporting manager; earlier scores stay recorded.'}}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Draft'},{key:'in_review',label:'HR approval'},{key:'approved',label:'Launched'}]} status={d.status}/>
 <RegisterOverview metrics={[{label:'Employees',value:d.total},{label:'Self review',value:c.self_review??0},{label:'Manager review',value:c.manager_review??0},{label:'Calibration',value:c.calibration??0,tone:'amber'},{label:'Published',value:c.published??0}] as any}/>
 <Tabs items={[{key:'e',label:`Evaluations (${d.evaluations.length})`,children:<Card className="card"><Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" size="small" dataSource={d.evaluations} columns={[{title:'Employee',render:(_:any,x:any)=><EmpCell e={x.employee}/>},{title:'Reviewer',render:(_:any,x:any)=>x.reviewer?.name??<Tag color="red">Not assigned</Tag>},
   {title:'Score',render:(_:any,x:any)=>x.weightedScore??'—'},{title:'Final',render:(_:any,x:any)=>x.finalRating??'—'},{title:'State',render:(_:any,x:any)=><Tag color={x.status==='published'?'green':'gold'}>{EVAL[x.status]??x.status}</Tag>},{title:'Acknowledged',dataIndex:'acknowledgedAt',render:dt},
   {title:'',render:(_:any,x:any)=><Link to={`/hr/evaluations/${x.id}`}><Button size="small">Open</Button></Link>}]}/></Card>},
  {key:'c',label:'Criteria',children:<Card className="card"><Table rowKey="code" size="small" pagination={false} dataSource={d.criteria} columns={[{title:'Code',dataIndex:'code'},{title:'Criterion',dataIndex:'name'},{title:'Weight',dataIndex:'weight',render:(v:number)=>`${v}%`}]}/><small className="muted">Scale 1 – {d.scaleMax} · template v{d.templateVersion}</small></Card>},
  {key:'h',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/></Space>;
}

export function EvaluationDetail(){
 const {id}=useParams(),qc=useQueryClient(),{message}=App.useApp(),r=useQuery({queryKey:['evaluation',id],queryFn:()=>api(`/evaluations/${id}`)}),d=r.data;
 const [selfF]=Form.useForm(),[scoreF]=Form.useForm(),[calF]=Form.useForm(),[ra,setRa]=useState(false),[raF]=Form.useForm();
 const users=useQuery({queryKey:['employee-choices'],queryFn:()=>api('/employees/choices'),enabled:!!d?.can?.reassign});
 useEffect(()=>{if(!d)return;selfF.setFieldsValue({goals:d.goals?.length?d.goals:[{title:'',weight:100}],comment:d.selfComment});scoreF.setFieldsValue({scores:d.scores??{},comment:d.managerComment??'',goals:d.goals});},[d]);
 if(!d)return <Loading r={r} what="evaluation"/>;
 const post=async(path:string,body:any,ok:string)=>{try{await api(`/evaluations/${id}/${path}`,{method:'POST',body:{expectedVersion:d.version,...body}});await qc.invalidateQueries();message.success(ok);setRa(false);}catch(e){message.error(errorText(e));}};
 const marks=Array.from({length:d.scaleMax},(_,i)=>({value:i+1,label:String(i+1)}));
 const step=d.status==='published'?'published':d.status;
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.employee.code} · ${d.employee.name}`} sub={`${d.cycle.name} (${d.cycle.documentNo}) · reviewer ${d.reviewer?.name??'not assigned'} · self due ${day(d.selfDue)} · manager due ${day(d.managerDue)}`} crumbs={[CRUMB,{label:'Evaluation',to:'/hr/evaluation'},{label:d.employee.code}]}
  actions={<Space>{d.can.reassign&&<Button onClick={()=>setRa(true)}>Reassign reviewer</Button>}{d.can.acknowledge&&<Button type="primary" onClick={()=>post('acknowledge',{},'Acknowledged')}>Acknowledge</Button>}</Space>}/>
 <DocSteps steps={[{key:'self_review',label:'Self review'},{key:'manager_review',label:'Manager review'},{key:'calibration',label:'HR calibration'},{key:'published',label:'Published'}]} status={step}/>
 {d.status==='published'&&<Alert type="success" showIcon message={`Final rating ${d.finalRating} / ${d.scaleMax}${d.weightedScore?` (reviewer score ${d.weightedScore})`:''}`} description={d.calibrationNote||(d.acknowledgedAt?`Acknowledged ${dt(d.acknowledgedAt)}`:undefined)}/>}
 {d.can.self?<Card className="card" title="Your objectives & self review"><Form form={selfF} layout="vertical" onFinish={(v)=>post('self-review',{...v,submit:v.submit??false},'Saved')}>
  <Form.List name="goals">{(fields,{add,remove})=><>{fields.map(f=><div key={f.key} className="wo-form-grid" style={{borderBottom:'1px solid #E9EDF5',marginBottom:8}}>
   <Form.Item name={[f.name,'title']} label="Objective" rules={[{required:true}]}><Input maxLength={200} placeholder="Complete P4–P6 pier caps by September"/></Form.Item><Form.Item name={[f.name,'weight']} label="Weight %"><InputNumber min={1} max={100} className="full-width"/></Form.Item>
   <Form.Item name={[f.name,'selfResult']} label="What you achieved"><Input.TextArea rows={2} maxLength={1000}/></Form.Item><Form.Item name={[f.name,'selfScore']} label="Self score"><Select options={marks}/></Form.Item>
   <Form.Item label=" "><Button danger icon={<MinusCircleOutlined/>} onClick={()=>remove(f.name)}/></Form.Item></div>)}<Button icon={<PlusOutlined/>} onClick={()=>add({weight:10})}>Add objective</Button></>}</Form.List>
  <Form.Item name="comment" label="Overall comment" style={{marginTop:12}}><Input.TextArea rows={3} maxLength={4000}/></Form.Item>
  <Space><Button htmlType="submit">Save draft</Button><Button type="primary" onClick={()=>{selfF.setFieldValue('submit',true);selfF.submit();}}>Submit to reviewer</Button></Space><Form.Item name="submit" hidden><Input/></Form.Item></Form></Card>
 :<Card className="card" title="Objectives"><Table rowKey={(x:any,i)=>`${i}`} size="small" pagination={false} dataSource={d.goals} locale={{emptyText:'Self review not submitted yet'}} columns={[{title:'Objective',dataIndex:'title'},{title:'Weight',dataIndex:'weight',render:(v:number)=>`${v}%`},{title:'Result',dataIndex:'selfResult'},{title:'Self',dataIndex:'selfScore'},
   ...(d.scores!==undefined?[{title:'Manager',dataIndex:'managerScore'},{title:'Comment',dataIndex:'managerComment'}]:[])]}/>{d.selfComment&&<p style={{marginTop:12}}><b>Self comment:</b> {d.selfComment}</p>}</Card>}
 {d.can.score&&<Card className="card" title="Your assessment (visible to the employee only after publication)"><Form form={scoreF} layout="vertical" onFinish={(v)=>post('score',{...v,submit:v.submit??false},'Saved')}>
  <div className="wo-form-grid">{d.criteria.map((c:any)=><Form.Item key={c.code} name={['scores',c.code]} label={`${c.name} (${c.weight}%)`}><Select allowClear options={marks}/></Form.Item>)}</div>
  {d.goals?.length>0&&<Form.List name="goals">{(fields)=>fields.map(f=><Space key={f.key} align="baseline" wrap><span style={{minWidth:260}}>{d.goals[f.name]?.title}</span><Form.Item name={[f.name,'managerScore']}><Select style={{width:90}} allowClear options={marks} placeholder="Score"/></Form.Item>
   <Form.Item name={[f.name,'managerComment']}><Input style={{width:360}} maxLength={1000} placeholder="Comment"/></Form.Item></Space>)}</Form.List>}
  <Form.Item name="comment" label="Overall comment"><Input.TextArea rows={3} maxLength={4000}/></Form.Item>
  <Space><Button htmlType="submit">Save draft</Button><Button type="primary" onClick={()=>{scoreF.setFieldValue('submit',true);scoreF.submit();}}>Submit for calibration</Button></Space><Form.Item name="submit" hidden><Input/></Form.Item></Form></Card>}
 {!d.can.score&&d.scores&&Object.keys(d.scores).length>0&&<Card className="card" title="Reviewer assessment"><Descriptions bordered size="small" column={{xs:1,md:2}} items={[...d.criteria.map((c:any)=>({label:`${c.name} (${c.weight}%)`,children:d.scores[c.code]??'—'})),
  {label:'Weighted score',children:d.weightedScore??'—'},{label:'Scored by',children:d.scoredBy?.name??'—'},{label:'Comment',span:2,children:d.managerComment||'—'}]}/></Card>}
 {d.can.calibrate&&<Card className="card" title="HR calibration"><Form form={calF} layout="inline" onFinish={(v)=>post('calibrate',{rating:String(v.rating),note:v.note??''},'Calibrated')} initialValues={{rating:d.weightedScore?Number(d.weightedScore):undefined}}>
  <Form.Item name="rating" label="Final rating" rules={[{required:true}]}><InputNumber min={1} max={d.scaleMax} step={0.25}/></Form.Item><Form.Item name="note" label="Note"><Input style={{width:360}} maxLength={500} placeholder="Needed when more than 0.5 from the reviewer score"/></Form.Item>
  <Button type="primary" htmlType="submit">Save</Button></Form>{d.finalRating&&<Alert style={{marginTop:12}} type="info" showIcon message={`Calibrated ${d.finalRating}${d.calibratedBy?` by ${d.calibratedBy.name}`:''} — published with the cycle.`}/>}</Card>}
 {d.reviewerHistory&&<Card className="card" title="Reviewer history"><Table rowKey={(x:any,i)=>`${i}`} size="small" pagination={false} dataSource={d.reviewerHistory} columns={[{title:'Reviewer',dataIndex:'name'},{title:'From',dataIndex:'from',render:day},{title:'To',dataIndex:'to',render:day},{title:'Reason',dataIndex:'reason'}]}/></Card>}
 <Modal open={ra} onCancel={()=>setRa(false)} title="Reassign reviewer" onOk={()=>raF.submit()} destroyOnHidden><Form form={raF} layout="vertical" onFinish={(v)=>post('reassign',v,'Reviewer changed')}>
  <Form.Item name="reviewerId" label="New reviewer" rules={[{required:true}]}><Select showSearch optionFilterProp="label" options={(users.data?.users??[]).map((u:any)=>({value:u.id,label:u.name}))}/></Form.Item>
  <Form.Item name="reason" label="Reason" rules={[{required:true}]}><Input maxLength={200} placeholder="Moved to the Metro package"/></Form.Item></Form></Modal></Space>;
}

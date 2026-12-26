import {useEffect,useRef,useState} from 'react';
import type {ReactNode} from 'react';
import dayjs from 'dayjs';
import { Alert, App, Button, Card, Checkbox, Descriptions, Empty, Form, Input, InputNumber, Modal, Select, Space, Switch, Tabs, Tag, Upload } from 'antd';
import { Table, type BulkAction } from '../../components/DataTable';
import {DeleteOutlined,DownloadOutlined,EditOutlined,PlusOutlined,SendOutlined,SwapOutlined,LogoutOutlined,FileProtectOutlined,DiffOutlined,UserAddOutlined,UploadOutlined,LinkOutlined,EyeOutlined} from '@ant-design/icons';
import {Link,Navigate,useNavigate,useParams,useSearchParams} from 'react-router-dom';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {api,errorText,newKey} from '../../lib/api';
import {useCtx,useRecordContext} from '../../lib/context';
import {selfServiceOnly} from '../../lib/nav';
import {PrintButton} from '../../components/PrintDoc';
import TempPasswordButton,{TempPasswordModal} from '../../components/TempPassword';
import PageHeader from '../../components/PageHeader';
import DocSteps from '../../components/DocSteps';
import RegisterOverview,{RegisterToolbar,titleStatus} from '../../components/RegisterOverview';
import RecordAttachments from '../../components/RecordAttachments';
import {ACCEPT_DOCS,ACCEPT_HINT,openFile} from '../../lib/documents';
import IncomeTax from './IncomeTax';
import Settlement from './Settlement';
import {downloadCsv,ApprovalHistory} from '../contracts/WorkOrders';

import {MatchCard,MatchPill,RoundsPanel,LettersPanel,BgvPanel,ScreeningCard,LetterTemplates} from './Hiring';
const CRUMB={label:'HR'};
const label=(v?:string)=>titleStatus(v??'');
const inr=(v:any,d=0)=>v===null||v===undefined||v===''?'—':`₹${Number(v).toLocaleString('en-IN',{minimumFractionDigits:d,maximumFractionDigits:d})}`;
const day=(v:any)=>v?dayjs(v).format('DD MMM YYYY'):'—';
const dt=(v:any)=>v?dayjs(v).format('DD MMM YYYY, HH:mm'):'—';
const TODAY=()=>dayjs().format('YYYY-MM-DD');
const GREEN=['approved','active','verified','applied','completed','open','filled','joined','selected','offer_accepted'],AMBER=['in_review','returned','draft','notice','on_hold','expiring','interview','offer','screening','pending','hold'],RED=['rejected','cancelled','separated','expired','withdrawn','no_show'];
const tag=(v:string)=><Tag color={GREEN.includes(v)?'green':AMBER.includes(v)?'gold':RED.includes(v)?'red':v==='superseded'||v==='closed'?'default':'blue'}>{label(v)}</Tag>;
const DEPT:Record<string,string>={qa_qc:'QA / QC',hr_admin:'HR & Admin',it:'IT'};
const dept=(v?:string)=>v?DEPT[v]??label(v):'—';
const opt=(xs:string[]=[],m?:Record<string,string>)=>xs.map(v=>({value:v,label:m?.[v]??label(v)}));
const nullify=(o:any,keys:string[])=>{for(const k of keys)if(o[k]===''||o[k]===undefined)o[k]=null;return o;};
const strs=(o:any,keys:string[])=>{for(const k of keys)if(o[k]!==null&&o[k]!==undefined&&o[k]!=='')o[k]=String(o[k]);return o;};
const qsOf=(o:Record<string,any>)=>new URLSearchParams(Object.entries(o).filter(([,v])=>v!==undefined&&v!==''&&v!==null&&v!==false) as [string,string][]).toString();
const EXIT:Record<string,string>={resignation:'Resignation',termination:'Termination',retirement:'Superannuation',contract_end:'Contract end',absconding:'Absconding',death:'Death in service'};
const KIND:Record<string,string>={designation:'Designation / promotion',grade:'Grade',department:'Department',supervisor:'Reporting manager',pay:'Pay revision',employment:'Employment terms',personal:'Personal details',bank:'Bank account'};
const FIELD:Record<string,string>={basic_monthly:'Basic (monthly)',hra_monthly:'HRA (monthly)',conveyance_monthly:'Conveyance (monthly)',special_monthly:'Special allowance',other_monthly:'Other allowance',ctc_annual:'CTC (annual)',pf_applicable:'PF applicable',esi_applicable:'ESI applicable',pf_wage_ceiling:'PF on ₹15,000 ceiling',employment_type:'Employment type',probation_end:'Probation end',contract_end:'Contract end',mobile:'Mobile',personal_email:'Personal email',address:'Address',emergency_name:'Emergency contact',emergency_phone:'Emergency phone',emergency_relation:'Emergency relation',qualification:'Qualification',qualification_year:'Year of passing',blood_group:'Blood group',marital_status:'Marital status',bank_name:'Bank',bank_account:'Account no.',ifsc:'IFSC',designation:'Designation',grade:'Grade',department:'Department',supervisor:'Reporting manager'};
const STATE:Record<string,[string,string]>={ok:['green','Valid'],expiring:['gold','Expiring ≤30 days'],expired:['red','Expired']};
const validity=(v:string)=><Tag color={STATE[v]?.[0]}>{STATE[v]?.[1]??label(v)}</Tag>;

function Loading({r,what}:{r:any;what:string}){return <Alert type={r.error?'error':'info'} message={r.error?errorText(r.error):`Loading ${what}…`}/>;}
function useExport(){const {message}=App.useApp();return (path:string,name:string)=>downloadCsv(path,name).catch(e=>message.error(errorText(e)));}
export function EmpCell({e}:{e:any}){return e?<div className="vd-name"><Link to={`/hr/employees/${e.id}`}>{e.code}</Link><b>{e.name}</b><small>{e.designation}</small></div>:<>—</>;}
function DocCell({to,d,sub}:{to:string;d:any;sub?:ReactNode}){return <div className="vd-name"><Link to={to}>{d.documentNo}</Link>{sub&&<small>{sub}</small>}</div>;}

type ActCfg={label?:string;primary?:boolean;danger?:boolean;note?:'required'|'optional'|'none';hint?:ReactNode};
function Actions({path,record,cfg={}}:{path:string;record:any;cfg?:Record<string,ActCfg>}){
 const qc=useQueryClient(),{message}=App.useApp(),[form]=Form.useForm(),[act,setAct]=useState<string>(),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const DEF:Record<string,ActCfg>={submit:{primary:true},approve:{primary:true},return:{note:'required'},reject:{danger:true,note:'required'},cancel:{danger:true,note:'required'},hold:{note:'required'},close:{danger:true,note:'required'}};
 const c=(a:string):ActCfg=>({...DEF[a],...cfg[a]});
 const run=async(v:any)=>{setBusy(true);setError('');try{await api(`${path}/transitions`,{method:'POST',body:{expectedVersion:record.version,action:act,note:v.note??''}});await qc.invalidateQueries();setAct(undefined);message.success(`${c(act!).label??label(act)} recorded`);}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const cur=act?c(act):undefined,nav=useNavigate(),{modal}=App.useApp();
 const del=()=>modal.confirm({title:`Delete ${record.documentNo??'this record'}?`,content:'This draft is removed permanently.',okText:'Delete',okButtonProps:{danger:true},onOk:async()=>{try{await api(path,{method:'DELETE'});await qc.invalidateQueries();message.success('Deleted');nav(-1);}catch(e){message.error(errorText(e));}}});
 return <>{record.canDelete&&!path.startsWith('/employees/')&&<Button danger icon={<DeleteOutlined/>} onClick={del}>Delete</Button>}{(record.permittedTransitions??[]).map((a:string)=>{const k=c(a);return <Button key={a} icon={a==='submit'?<SendOutlined/>:undefined} type={k.primary?'primary':'default'} danger={k.danger} onClick={()=>{setAct(a);setError('');form.resetFields();}}>{k.label??label(a)}</Button>;})}
 <Modal open={!!act} title={cur?.label??label(act)} onCancel={()=>setAct(undefined)} footer={null} destroyOnHidden>{error&&<Alert type="error" showIcon message={error} style={{marginBottom:12}}/>}{cur?.hint&&<Alert type="info" showIcon message={cur.hint} style={{marginBottom:12}}/>}
 <Form form={form} layout="vertical" onFinish={run}>{cur?.note!=='none'&&<Form.Item name="note" label="Note / reason" rules={cur?.note==='required'?[{required:true,message:'Record the reason'}]:[]}><Input.TextArea rows={3} maxLength={4000}/></Form.Item>}
 <Button type="primary" htmlType="submit" loading={busy}>Confirm</Button></Form></Modal></>;
}

function useSave(base:string,detail:string,id?:string,version?:number){
 const nav=useNavigate(),[key]=useState(newKey),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const save=async(body:any)=>{setBusy(true);setError('');try{const d=await api(id?`${base}/${id}`:base,{method:id?'PATCH':'POST',body:id?{...body,expectedVersion:version}:body,idempotencyKey:id?undefined:key});nav(`${detail}/${d.id}`);}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 return {save,busy,error};
}
const inr0=(v:any)=>Number(v||0).toLocaleString('en-IN',{maximumFractionDigits:0});
// an employee-only login opening Change / Resign / Upload document gets their own record (no need to find themselves first)
const useSelfEmployee=(need:boolean)=>{const {me}=useCtx();const on=need&&selfServiceOnly(me?.roles);const q=useQuery({queryKey:['employee-me'],queryFn:()=>api('/employees/me'),enabled:on});return on?(q.data as any)?.employee?.id as string|undefined:undefined;};
const useEmpChoices=()=>useQuery({queryKey:['employee-choices'],queryFn:()=>api('/employees/choices')});
const empOptions=(xs:any[]=[])=>xs.map((e:any)=>({value:e.id,label:`${e.code} · ${e.name} — ${e.designation}`}));

/** Register shell shared by HR lists. */
function Register({title,sub,crumb,path,qkey,cols,filters,actions,extraQs={},metrics,tabs,x=1000,deletable,bulk,onBulkDone}:{title:string;sub:string;crumb:string;path:string;qkey:string;cols:any[];filters?:ReactNode;actions?:ReactNode;extraQs?:Record<string,any>;metrics?:(items:any[])=>any[];tabs?:ReactNode;x?:number;deletable?:boolean;bulk?:BulkAction<any>[];onBulkDone?:()=>void}){
 const {entity}=useCtx(),exp=useExport(),[search,setSearch]=useState('');
 const qs=qsOf({entity:entity?.id,search,...extraQs}),r=useQuery({queryKey:[qkey,qs],queryFn:()=>api(`${path}?${qs}`)}),rows=r.data?.items??[];
 const canDel=deletable&&rows.some((x:any)=>x.canDelete);
 return <Space direction="vertical" className="full-width"><PageHeader title={title} sub={sub} crumbs={[CRUMB,{label:crumb}]} actions={actions}/>{r.error&&<Alert type="error" message={errorText(r.error)}/>}
 {metrics&&<RegisterOverview loading={r.isLoading} metrics={metrics(rows)}/>}
 <Card className="card register-card">{tabs}<RegisterToolbar title={title} count={rows.length} text={search} onSearch={setSearch} onRefresh={()=>r.refetch()} loading={r.isFetching} actions={<Button icon={<DownloadOutlined/>} onClick={()=>exp(`${path}/export?${qs}`,`${qkey}.csv`)}>Export CSV</Button>}>{filters&&<div className="register-filters">{filters}</div>}</RegisterToolbar>
 <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" dataSource={rows} loading={r.isLoading} scroll={{x}} columns={cols}
  bulk={[...(bulk??[]),...(canDel?[{key:'del',label:'Delete',danger:true,icon:<DeleteOutlined/>,when:(x:any)=>x.canDelete,
   form:<><Alert type="warning" showIcon message="Permanent — the record with its documents, attendance and leave is removed. Employees already paid through payroll are kept (use Offboard)." style={{marginBottom:12}}/>
    <Form.Item name="reason" label="Reason" rules={[{required:true,message:'Give a reason'}]}><Input.TextArea rows={2} placeholder="e.g. duplicate / test data"/></Form.Item></>,
   run:async(x:any,v:any)=>{const res:any=await api(`${path}/bulk-delete`,{method:'POST',body:{ids:[x.id],reason:v.reason}});if(res.failed?.length)throw new Error(res.failed[0].error);}}]:[])]}
  onBulkDone={()=>{r.refetch();onBulkDone?.();}}/></Card></Space>;
}

// ⭐ HR deletes wrong / duplicate / test employee records (salary-paid records are kept — use Offboard)
function DeleteModal({ids,path,name,onClose}:{ids:string[];path:string;name?:string;onClose:(done:boolean)=>void}){
 const {message}=App.useApp(),[reason,setReason]=useState(''),[typed,setTyped]=useState(''),[busy,setBusy]=useState(false),[failed,setFailed]=useState<any[]>([]);
 const many=ids.length>1,need=many?'DELETE':'';
 const go=async()=>{setBusy(true);try{const r:any=await api(`${path}/bulk-delete`,{method:'POST',body:{ids,reason}});message.success(`${r.deleted} deleted`);if(r.failed?.length)setFailed(r.failed);else onClose(true);}catch(e){message.error(errorText(e));}finally{setBusy(false);}};
 return <Modal open title={many?`Delete ${ids.length} employees`:`Delete ${name??'employee'}`} okText="Delete permanently" okButtonProps={{danger:true,disabled:!reason.trim()||(many&&typed!==need)}} confirmLoading={busy} onOk={go} onCancel={()=>onClose(failed.length>0)}>
  <Alert type="warning" showIcon message="Permanent — the record with its documents, attendance and leave is removed. Employees already paid through payroll are kept (use Offboard)." style={{marginBottom:12}}/>
  <Input.TextArea rows={2} placeholder="Reason (e.g. duplicate / test data)" value={reason} onChange={e=>setReason(e.target.value)}/>
  {many&&<Input style={{marginTop:8}} placeholder="Type DELETE to confirm" value={typed} onChange={e=>setTyped(e.target.value)}/>}
  {failed.length>0&&<Alert type="error" style={{marginTop:12}} message={`${failed.length} not deleted`} description={<ul style={{margin:0,paddingLeft:18}}>{failed.slice(0,10).map(f=><li key={f.id}>{f.error}</li>)}</ul>}/>}
 </Modal>;
}

// ---- HR-01 employees ---------------------------------------------------------------------------------------------------
export function Employees(){
 const nav=useNavigate(),ch=useEmpChoices(),[department,setDepartment]=useState<string>(),[status,setStatus]=useState<string>(),[type,setType]=useState<string>(),[login,setLogin]=useState<string|undefined>(new URLSearchParams(location.search).get('login')??undefined);
 // bulk "Create login": one temporary password per employee, listed once at the end (download for HR to share privately)
 const made=useRef<any[]>([]),[logins,setLogins]=useState<any[]>();
 const bulk:BulkAction<any>[]=[{key:'login',label:'Create login',icon:<UserAddOutlined/>,when:(x:any)=>x.canLinkUser&&!x.user&&x.hasEmail!==false,
  form:<><Alert type="info" showIcon style={{marginBottom:12}} message="Each login uses the employee's official email (or personal email when there is none) and gets employee self-service: own attendance, leave, claims, payslips. Employees with no email are reported and skipped."/>
   <Form.Item name="profile" label="Job profile" initialValue="suggested"><Select options={[{value:'suggested',label:'Suggested by designation'},{value:'staff',label:'Self-service only'}]}/></Form.Item></>,
  run:async(x:any,v:any)=>{const res:any=await api(`/employees/${x.id}/create-login`,{method:'POST',body:{expectedVersion:x.version,email:x.officialEmail||x.personalEmail||'',profile:v.profile==='staff'?'staff':(x.suggestedProfile||'staff')}});
   made.current.push({code:x.code,name:x.name,login:res.login??res.user?.email,temporaryPassword:res.temporaryPassword,validTill:res.expiresAt?dayjs(res.expiresAt).format('DD MMM YYYY'):''});}}];
 const doneLogins=()=>{if(made.current.length){setLogins(made.current);made.current=[];}};
 const csv=(xs:any[])=>{const q=(t:any)=>`"${String(t??'').replace(/"/g,'""')}"`;const body='\ufeffCode,Name,Login,Temporary password,Valid till,URL\n'+xs.map(x=>[x.code,x.name,x.login,x.temporaryPassword,x.validTill,`${location.origin}/login`].map(q).join(',')).join('\n');
  const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([body],{type:'text/csv'}));a.download=`employee-logins-${dayjs().format('YYYY-MM-DD')}.csv`;a.click();};
 return <>{logins&&<Modal open width={720} title={`${logins.length} logins created`} onCancel={()=>setLogins(undefined)} footer={<Space><Button icon={<DownloadOutlined/>} onClick={()=>csv(logins)}>Download list</Button><Button type="primary" onClick={()=>setLogins(undefined)}>Done</Button></Space>}>
  <Alert type="warning" showIcon style={{marginBottom:12}} message="Temporary passwords are shown only now. Download the list and share each one privately — employees set their own password at first sign-in."/>
  <Table size="small" rowKey="code" pagination={false} scroll={{y:360}} dataSource={logins} columns={[{title:'Employee',render:(_:any,x:any)=>`${x.code} · ${x.name}`},{title:'Login',dataIndex:'login'},{title:'Temporary password',dataIndex:'temporaryPassword',render:(v:string)=><code>{v}</code>}]}/></Modal>}
 <Register deletable bulk={bulk} onBulkDone={doneLogins} title="Employees" crumb="Employees" path="/employees" qkey="employees" sub="Employee master: activated after HR verification; roster fields for site supervisors, salary only for payroll, identity for HR — and every employee sees their own record. Aadhaar is kept masked (last 4 digits only)."
  extraQs={{department,status,type,login}} actions={<Space><Button onClick={()=>nav('/hr/me')}>My profile</Button>{(ch.data?.entities??[]).length>0&&<Button type="primary" icon={<PlusOutlined/>} onClick={()=>nav('/hr/employees/new')}>New employee</Button>}</Space>}
  metrics={(rows)=>[{label:'On rolls',value:rows.filter(e=>['active','notice'].includes(e.status)).length,hint:`${rows.filter(e=>e.status==='notice').length} serving notice`},{label:'Awaiting HR verification',value:rows.filter(e=>e.status==='in_review').length,tone:'amber'},
   {label:'Probation ending ≤30 days',value:rows.filter(e=>e.status==='active'&&e.probationEnd&&dayjs(e.probationEnd).diff(dayjs(),'day')<=30&&dayjs(e.probationEnd).isAfter(dayjs().subtract(1,'day'))).length,tone:'amber'},{label:'Separated',value:rows.filter(e=>e.status==='separated').length},
   {label:'No ERP login',value:rows.filter(e=>['active','notice'].includes(e.status)&&!e.user).length,hint:`${rows.filter(e=>['active','notice'].includes(e.status)&&!e.user&&e.hasEmail===false).length} without any email`,tone:'amber',onClick:()=>setLogin('no')}]}
  filters={<><Select aria-label="Department" allowClear placeholder="All departments" value={department} onChange={setDepartment} options={opt(ch.data?.departments,DEPT)} popupMatchSelectWidth={false}/>
   <Select aria-label="Type" allowClear placeholder="Any employment" value={type} onChange={setType} options={opt(ch.data?.employmentTypes)}/>
   <Select aria-label="Status" allowClear placeholder="Live records" value={status} onChange={setStatus} options={opt(['draft','in_review','returned','active','notice','separated'])}/>
   <Select aria-label="ERP login" allowClear placeholder="Any login" value={login} onChange={setLogin} options={[{value:'yes',label:'Has ERP login'},{value:'no',label:'No ERP login'},{value:'noemail',label:'No email (cannot get login)'}]} popupMatchSelectWidth={false}/></>}
  cols={[{title:'Employee',render:(_:any,e:any)=><EmpCell e={e}/>},{title:'Department',render:(_:any,e:any)=><div className="vd-name"><span>{dept(e.department)}</span><small>{e.grade||''} · {label(e.employmentType)}</small></div>},
   {title:'Assignment',render:(_:any,e:any)=><div className="vd-name"><span>{e.projectCode??'Head office'}{e.site?` · ${e.site}`:''}</span><small>{e.supervisor?`Reports to ${e.supervisor.name}`:''}</small></div>},
   {title:'Joined',dataIndex:'dateOfJoining',render:day},{title:'Mobile',dataIndex:'mobile'},{title:'Gross / month',render:(_:any,e:any)=>e.grossMonthly?inr(e.grossMonthly):<span className="muted">restricted</span>},
   {title:'ERP login',render:(_:any,e:any)=>e.user?<Tag color="green">Yes</Tag>:e.hasEmail===false?<Tag color="red">No email</Tag>:<Tag>Not yet</Tag>},
   {title:'State',render:(_:any,e:any)=><Space size={4} wrap>{tag(e.status)}{e.exitDate&&<Tag>LWD {day(e.exitDate)}</Tag>}</Space>}]}/></>;
}

export function MyProfile(){
 const r=useQuery({queryKey:['employee-me'],queryFn:()=>api('/employees/me')});
 if(r.isLoading||r.error)return <Loading r={r} what="your profile"/>;
 if(!r.data?.employee)return <Space direction="vertical" className="full-width"><PageHeader title="My profile" sub="Employee self-service" crumbs={[CRUMB,{label:'My profile'}]}/><Card className="card"><Empty description="Your login is not linked to an employee record yet — ask HR to link it."/></Card></Space>;
 return <Navigate to={`/hr/employees/${r.data.employee.id}`} replace/>;
}

export function EmployeeForm(){
 const {id}=useParams(),[sp]=useSearchParams(),{entity,project}=useCtx(),[form]=Form.useForm(),nav=useNavigate(),ch=useEmpChoices(),c=ch.data;
 const r=useQuery({queryKey:['employee',id],queryFn:()=>api(`/employees/${id}`),enabled:!!id});useRecordContext(id,r.data?.projectId,undefined,r.data?.entityId);
 const {save,busy,error}=useSave('/employees','/hr/employees',id,r.data?.version),qc=useQueryClient(),{message}=App.useApp();
 const correcting=!!id&&!!r.data&&!['draft','returned','rejected'].includes(r.data.status)&&!!r.data.canCorrect;
 const [cBusy,setCBusy]=useState(false),[cErr,setCErr]=useState('');
 const eid=Form.useWatch('entityId',form),pid=Form.useWatch('projectId',form),type=Form.useWatch('employmentType',form);
 const [split,setSplit]=useState<any>(),[gross,setGross]=useState<number|null>(null);
 /** HR-01f: fill Basic / HRA / conveyance / special + PF / ESI from the annual CTC (or a known monthly gross). */
 const autoPay=async(by:'ctc'|'gross',v?:number|null)=>{if(!v||v<=0)return;try{const x=await api(`/employees/salary-split?${by}=${v}&entityId=${eid??r.data?.entityId??''}&pf=${form.getFieldValue('pfApplicable')===false?0:1}`);
  form.setFieldsValue({ctcAnnual:Number(x.ctcAnnual),basicMonthly:Number(x.basicMonthly),hraMonthly:Number(x.hraMonthly),conveyanceMonthly:Number(x.conveyanceMonthly),specialMonthly:Number(x.specialMonthly),otherMonthly:0,pfApplicable:x.pfApplicable,pfWageCeiling:x.pfWageCeiling,esiApplicable:x.esiApplicable});setSplit(x);}catch(e){message.error(errorText(e));}};
 const money=['ctcAnnual','basicMonthly','hraMonthly','conveyanceMonthly','specialMonthly','otherMonthly'];
 useEffect(()=>{if(r.data){const d=r.data;form.setFieldsValue({...d,supervisorId:d.supervisor?.id??null,userId:d.user?.id??null,aadhaar:'',...Object.fromEntries(money.map(k=>[k,d[k]?Number(d[k]):0]))});}},[r.data,form]);
 useEffect(()=>{if(!id&&c&&!form.getFieldValue('entityId')){const e=(c.entities??[]).find((x:any)=>x.id===entity?.id)??c.entities?.[0];if(e)form.setFieldValue('entityId',e.id);if(project&&(c.projects??[]).some((p:any)=>p.id===project.id))form.setFieldValue('projectId',project.id);}},[id,c,entity?.id,project,form]);
 const submit=(v:any)=>{const b=nullify(strs({...v},money),['siteId','projectId','supervisorId','userId','probationEnd','contractEnd','dateOfBirth']);if(!b.aadhaar)delete b.aadhaar;if(id)delete b.entityId;
  if(correcting){for(const k of ['code','projectId','siteId','userId'])delete b[k];setCErr('');setCBusy(true);
   api(`/employees/${id}/correct`,{method:'POST',body:{...b,expectedVersion:r.data.version}}).then(async()=>{await qc.invalidateQueries();message.success('Employee details updated');nav(`/hr/employees/${id}`);}).catch(e=>setCErr(errorText(e))).finally(()=>setCBusy(false));return;}
  save(b);};
 const sites=(c?.projects??[]).find((p:any)=>p.id===pid)?.sites??[];
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Edit ${r.data?.code??''}`:'New employee'} sub={correcting?'Corrections apply immediately and are recorded in the audit trail. Use Transfer to move the employee to another project.':'Saved as a draft; a second HR admin verifies before the employee is activated (and their login gets self-service).'} crumbs={[CRUMB,{label:'Employees',to:'/hr/employees'}]}/>{(error||cErr)&&<Alert type="error" showIcon message={cErr||error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={submit} initialValues={{department:'execution',employmentType:sp.get('type')??'permanent',pfApplicable:true,pfWageCeiling:true,esiApplicable:false,dateOfJoining:TODAY(),...Object.fromEntries(money.map(k=>[k,0]))}}>
 <Card size="small" title="Employment & assignment" className="nested-card"><div className="wo-form-grid">
 {!id&&<Form.Item name="entityId" label="Company" rules={[{required:true}]}><Select options={(c?.entities??[]).map((e:any)=>({value:e.id,label:e.name}))}/></Form.Item>}
 {!correcting&&<Form.Item name="code" label="Employee ID" extra="Leave blank to number automatically"><Input maxLength={30} style={{textTransform:'uppercase'}}/></Form.Item>}
 <Form.Item name="firstName" label="First name" rules={[{required:true}]}><Input maxLength={80}/></Form.Item><Form.Item name="lastName" label="Last name"><Input maxLength={80}/></Form.Item>
 <Form.Item name="designation" label="Designation" rules={[{required:true}]}><Input maxLength={120} placeholder="Site Engineer (Structures)"/></Form.Item>
 <Form.Item name="department" label="Department"><Select options={opt(c?.departments,DEPT)}/></Form.Item><Form.Item name="grade" label="Grade"><Select allowClear options={opt(c?.grades)}/></Form.Item>
 <Form.Item name="employmentType" label="Employment type"><Select options={opt(c?.employmentTypes)}/></Form.Item>
 <Form.Item name="dateOfJoining" label="Date of joining" rules={[{required:true}]}><Input type="date"/></Form.Item>
 <Form.Item name="probationEnd" label="Probation ends"><Input type="date"/></Form.Item>
 {['contract','fixed_term'].includes(type)&&<Form.Item name="contractEnd" label="Contract ends" rules={[{required:true}]}><Input type="date"/></Form.Item>}
 {!correcting&&<><Form.Item name="projectId" label="Project (blank = head office)"><Select allowClear options={(c?.projects??[]).filter((p:any)=>!eid||p.entityId===eid).map((p:any)=>({value:p.id,label:`${p.code} · ${p.name}`}))} onChange={()=>form.setFieldValue('siteId',null)}/></Form.Item>
 <Form.Item name="siteId" label="Site"><Select allowClear disabled={!pid} options={sites.map((s:any)=>({value:s.id,label:`${s.code} · ${s.name}`}))}/></Form.Item></>}
 <Form.Item name="supervisorId" label="Reports to"><Select allowClear showSearch optionFilterProp="label" options={empOptions((c?.supervisors??[]).filter((e:any)=>e.id!==id))}/></Form.Item>
 <Form.Item name="workLocation" label="Work location"><Input maxLength={160}/></Form.Item>
 {!correcting&&<Form.Item name="userId" label="Login (self-service)" extra="Activation gives this login employee self-service"><Select allowClear showSearch optionFilterProp="label" options={(c?.users??[]).map((u:any)=>({value:u.id,label:u.name}))}/></Form.Item>}
 <Form.Item name="mobile" label="Mobile"><Input maxLength={10} inputMode="numeric"/></Form.Item><Form.Item name="officialEmail" label="Official email"><Input type="email"/></Form.Item></div></Card>
 <Card size="small" title="Personal & identity (HR only)" className="nested-card"><div className="wo-form-grid">
 <Form.Item name="dateOfBirth" label="Date of birth"><Input type="date"/></Form.Item><Form.Item name="gender" label="Gender"><Select allowClear options={opt(c?.genders)}/></Form.Item>
 <Form.Item name="fatherName" label="Father's / spouse name"><Input maxLength={120}/></Form.Item><Form.Item name="bloodGroup" label="Blood group"><Select allowClear options={opt(['A+','A-','B+','B-','AB+','AB-','O+','O-'],{})}/></Form.Item>
 <Form.Item name="maritalStatus" label="Marital status"><Select allowClear options={opt(['single','married','widowed','divorced'])}/></Form.Item><Form.Item name="personalEmail" label="Personal email"><Input type="email"/></Form.Item>
 <Form.Item name="pan" label="PAN"><Input maxLength={10} style={{textTransform:'uppercase'}} placeholder="ABCDE1234F"/></Form.Item>
 <Form.Item name="aadhaar" label="Aadhaar (12 digits)" extra={r.data?.aadhaar?`On file: ${r.data.aadhaar} — leave blank to keep`:'Only the last 4 digits are stored'}><Input maxLength={14} inputMode="numeric" autoComplete="off"/></Form.Item>
 <Form.Item name="qualification" label="Highest qualification"><Input maxLength={200} placeholder="B.E. Civil, Diploma, ITI, 12th…"/></Form.Item><Form.Item name="qualificationYear" label="Year of passing"><InputNumber min={1950} max={2100} className="full-width"/></Form.Item>
 <Form.Item name="emergencyName" label="Emergency contact name"><Input maxLength={120}/></Form.Item><Form.Item name="emergencyRelation" label="Relation"><Select allowClear showSearch options={['Father','Mother','Spouse','Brother','Sister','Son','Daughter','Friend','Other'].map(x=>({value:x,label:x}))}/></Form.Item>
 <Form.Item name="emergencyPhone" label="Emergency phone"><Input maxLength={10} inputMode="numeric"/></Form.Item></div>
 <Form.Item name="address" label="Address"><Input.TextArea rows={2} maxLength={500}/></Form.Item></Card>
 <Card size="small" title="Pay & statutory (payroll)" className="nested-card"><div className="wo-form-grid">
 <Form.Item name="ctcAnnual" label="CTC (annual ₹)" extra="Basic, HRA, allowances, PF and ESI fill automatically"><InputNumber min={0} className="full-width" onBlur={e=>autoPay('ctc',Number(String(e.target.value).replace(/[^0-9.]/g,'')))}/></Form.Item>
 <Form.Item label="Or monthly gross (₹)" extra="Current salary known? Enter it to work out the CTC"><InputNumber min={0} className="full-width" value={gross} onChange={v=>setGross(v as number|null)} onBlur={()=>autoPay('gross',gross)}/></Form.Item>
 <Form.Item name="basicMonthly" label="Basic (monthly ₹)" rules={[{required:true}]}><InputNumber min={0} className="full-width"/></Form.Item>
 <Form.Item name="hraMonthly" label="HRA (monthly ₹)"><InputNumber min={0} className="full-width"/></Form.Item><Form.Item name="conveyanceMonthly" label="Conveyance (monthly ₹)"><InputNumber min={0} className="full-width"/></Form.Item>
 <Form.Item name="specialMonthly" label="Special allowance (₹)"><InputNumber min={0} className="full-width"/></Form.Item><Form.Item name="otherMonthly" label="Site / other allowance (₹)"><InputNumber min={0} className="full-width"/></Form.Item>
 <Form.Item name="pfApplicable" label="PF member" valuePropName="checked"><Switch/></Form.Item><Form.Item name="pfWageCeiling" label="PF on ₹15,000 wage ceiling" valuePropName="checked"><Switch/></Form.Item><Form.Item name="esiApplicable" label="ESI applicable" valuePropName="checked"><Switch/></Form.Item>
 {split&&<Alert className="full-width" style={{gridColumn:'1/-1'}} type="success" showIcon message={`Gross ₹${inr0(split.grossMonthly)} / month · employer PF ₹${inr0(split.employerPf)}${split.esiApplicable?` · employer ESI ₹${inr0(split.employerEsi)}`:''} · take-home ≈ ₹${inr0(split.netMonthly)} (before PT / TDS)`}/>}
 <Form.Item name="uan" label="UAN"><Input maxLength={12} inputMode="numeric"/></Form.Item><Form.Item name="esicNo" label="ESIC IP no."><Input maxLength={17} inputMode="numeric"/></Form.Item>
 <Form.Item name="bankName" label="Bank"><Input maxLength={80}/></Form.Item><Form.Item name="bankAccount" label="Account no."><Input maxLength={18} inputMode="numeric"/></Form.Item><Form.Item name="ifsc" label="IFSC"><Input maxLength={11} style={{textTransform:'uppercase'}}/></Form.Item></div>
 <Form.Item name="notes" label="Notes"><Input.TextArea rows={2} maxLength={1000}/></Form.Item></Card>
 <Space><Button type="primary" htmlType="submit" loading={busy||cBusy}>{correcting?'Save changes':'Save draft'}</Button><Button onClick={()=>nav(id?`/hr/employees/${id}`:'/hr/employees')}>Cancel</Button></Space></Form></Card></Space>;
}

function LinkUserModal({d,open,onClose}:{d:any;open:boolean;onClose:()=>void}){
 const qc=useQueryClient(),{message}=App.useApp(),ch=useEmpChoices(),[userId,setUserId]=useState<string|null>(d.user?.id??null),[error,setError]=useState('');
 const go=async()=>{setError('');try{await api(`/employees/${d.id}/link-user`,{method:'POST',body:{expectedVersion:d.version,userId}});await qc.invalidateQueries();message.success('Login linked — self-service granted');onClose();}catch(e){setError(errorText(e));}};
 return <Modal open={open} title={`Link login · ${d.code}`} onCancel={onClose} onOk={go} okText="Link">{error&&<Alert type="error" showIcon message={error} style={{marginBottom:12}}/>}<p className="muted">The login sees only this employee's own record, documents and requests (self-service).</p>
 <Select aria-label="Login" className="full-width" allowClear showSearch optionFilterProp="label" value={userId} onChange={setUserId} options={(ch.data?.users??[]).map((u:any)=>({value:u.id,label:u.name}))}/></Modal>;
}

function CreateLoginModal({d,open,onClose}:{d:any;open:boolean;onClose:()=>void}){
 const qc=useQueryClient(),[email,setEmail]=useState<string>(d.officialEmail||d.personalEmail||''),[profile,setProfile]=useState<string>(d.suggestedProfile??'staff'),[error,setError]=useState(''),[busy,setBusy]=useState(false),[temp,setTemp]=useState<any>();
 const profiles=useQuery({queryKey:['access-profiles'],queryFn:()=>api('/access/job-profiles')}),p=(profiles.data?.items??[]).find((x:any)=>x.key===profile);
 const go=async()=>{setError('');setBusy(true);try{const r:any=await api(`/employees/${d.id}/create-login`,{method:'POST',body:{expectedVersion:d.version,email,profile}});setTemp(r);}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 if(temp)return <TempPasswordModal temp={temp} name={d.name} onClose={()=>{qc.invalidateQueries();onClose();}} note={temp.access?.pending?.length?'Finance / HR approval rights need an organisation admin: Settings → Roadmap & access → Who does what.':undefined}/>;
 return <Modal open={open} title={`Create login · ${d.code} ${d.name}`} onCancel={onClose} onOk={go} okText="Create login" confirmLoading={busy}>{error&&<Alert type="error" showIcon message={error} style={{marginBottom:12}}/>}
  <Form layout="vertical"><Form.Item label="Login email" required><Input type="email" value={email} onChange={e=>setEmail(e.target.value)} placeholder="name@apicon.in"/></Form.Item>
  <Form.Item label="Job profile" extra={p?p.summary:undefined}><Select value={profile} onChange={setProfile} options={(profiles.data?.items??[]).map((x:any)=>({value:x.key,label:`${x.label}${x.key===d.suggestedProfile?' — suggested':''}`}))}/></Form.Item></Form>
  <p className="muted" style={{marginBottom:0}}>A temporary password is shown next — share it with the employee.</p></Modal>;
}

export function EmployeeDetail(){
 const {id}=useParams(),nav=useNavigate(),[modal,setModal]=useState<string>(),[upDoc,setUpDoc]=useState<any>();
 const r=useQuery({queryKey:['employee',id],queryFn:()=>api(`/employees/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 if(!d)return <Loading r={r} what="employee"/>;
 const has=(s:string)=>d.sections.includes(s),go=(p:string)=>nav(`${p}?employee=${id}`),canDocs=has('personal')||!!d.canEdit;
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.code} · ${d.name}`} sub={`${d.designation} · ${dept(d.department)}${d.grade?` · ${d.grade}`:''} · ${label(d.employmentType)}${d.isSelf?' · your record':''}`} crumbs={[CRUMB,{label:'Employees',to:'/hr/employees'},{label:d.code}]}
  actions={<Space wrap>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/hr/employees/${id}/edit`)}>Edit draft</Button>}
  {!d.canEdit&&d.canCorrect&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/hr/employees/${id}/edit`)}>Edit details</Button>}
  {d.can?.change&&<Button icon={<DiffOutlined/>} onClick={()=>go('/hr/changes/new')}>{d.isSelf?'Request change':'Effective-dated change'}</Button>}
  {d.can?.document&&<Button icon={<FileProtectOutlined/>} onClick={()=>go('/hr/documents/new')}>Add document</Button>}
  {d.can?.transfer&&<Button icon={<SwapOutlined/>} onClick={()=>go('/hr/transfers/new')}>Transfer</Button>}
  {d.can?.exit&&d.status==='active'&&<Button danger icon={<LogoutOutlined/>} onClick={()=>go('/hr/exits/new')}>{d.isSelf?'Resign':'Offboard'}</Button>}
  {d.canLinkUser&&!d.user&&<Button type="primary" icon={<UserAddOutlined/>} onClick={()=>setModal('create-login')}>Create login</Button>}
  {d.canDelete&&<Button danger icon={<DeleteOutlined/>} onClick={()=>setModal('delete')}>Delete</Button>}
  {d.canLinkUser&&d.user&&!d.isSelf&&<TempPasswordButton path={`/employees/${id}/temporary-password`} name={d.name}/>}
  {d.canLinkUser&&<Button icon={<LinkOutlined/>} onClick={()=>setModal('link')}>{d.user?'Change login':'Link login'}</Button>}
  <Actions path={`/employees/${id}`} record={d} cfg={{submit:{label:'Send for HR verification'},approve:{label:'Verify & activate'}}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Draft'},{key:'in_review',label:'HR verification'},{key:'active',label:'Active'},{key:'notice',label:'Notice'},{key:'separated',label:'Separated'}]} status={d.status}/>
 {d.exitDate&&<Alert type={d.status==='separated'?'warning':'info'} showIcon message={`${EXIT[d.exitType]??label(d.exitType)} — last working day ${day(d.exitDate)}`} description={d.status==='separated'?`Separated ${dt(d.separatedAt)}. Login access ended after the last working day.`:'Login access ends automatically after the last working day.'}/>}
 <RegisterOverview metrics={[{label:'Assignment',value:d.projectCode??'HO',hint:d.site?`Site ${d.site}`:d.workLocation||'Head office'},{label:'Reports to',value:d.supervisor?.code??'—',hint:d.supervisor?.name??'No supervisor'},{label:'Joined',value:day(d.dateOfJoining),hint:d.probationEnd?`Probation to ${day(d.probationEnd)}`:label(d.employmentType)},
  ...(has('pay')?[{label:'Gross / month',value:inr(d.grossMonthly),hint:`CTC ${inr(d.ctcAnnual)} / yr`}]:[{label:'Documents',value:(d.documents??[]).length,hint:'Verified HR documents'}])]}/>
 <Tabs items={[{key:'o',label:'Profile',children:<Space direction="vertical" className="full-width"><Card className="card" title="Employment (roster)"><Descriptions bordered size="small" column={{xs:1,md:2}} items={[
   {label:'Company',children:d.entity},{label:'Project / site',children:d.projectCode?`${d.projectCode} · ${d.project}${d.site?` · ${d.site}`:''}`:'Head office'},{label:'Department',children:dept(d.department)},{label:'Grade',children:d.grade||'—'},
   {label:'Reports to',children:d.supervisor?<Link to={`/hr/employees/${d.supervisor.id}`}>{d.supervisor.code} · {d.supervisor.name}</Link>:'—'},{label:'Login',children:d.user?.name??'Not linked'},
   {label:'Mobile',children:d.mobile||'—'},{label:'Official email',children:d.officialEmail||'—'},{label:'Contract ends',children:day(d.contractEnd)},{label:'Source',children:d.sourceCandidate?<Link to={`/hr/candidates/${d.sourceCandidate.id}`}>{d.sourceCandidate.documentNo}</Link>:'Direct entry'}]}/></Card>
  {has('personal')&&<Card className="card" title="Personal & identity"><Descriptions bordered size="small" column={{xs:1,md:2}} items={[
   {label:'Date of birth',children:day(d.dateOfBirth)},{label:'Gender',children:label(d.gender)||'—'},{label:"Father's / spouse",children:d.fatherName||'—'},{label:'Blood group',children:d.bloodGroup||'—'},
   {label:'PAN',children:d.pan||'—'},{label:'Aadhaar',children:d.aadhaar||'—'},{label:'Personal email',children:d.personalEmail||'—'},{label:'Qualification',children:d.qualification?`${d.qualification}${d.qualificationYear?` (${d.qualificationYear})`:''}`:'—'},{label:'Emergency',children:d.emergencyName||d.emergencyPhone?[d.emergencyName,d.emergencyRelation&&`(${d.emergencyRelation})`,d.emergencyPhone].filter(Boolean).join(' · '):'—'},{label:'Address',children:d.address||'—'}]}/></Card>}
  {has('pay')&&<Card className="card" title="Pay & statutory"><Descriptions bordered size="small" column={{xs:1,md:2}} items={[
   {label:'CTC (annual)',children:inr(d.ctcAnnual)},{label:'Gross (monthly)',children:inr(d.grossMonthly)},{label:'Basic',children:inr(d.basicMonthly)},{label:'HRA',children:inr(d.hraMonthly)},
   {label:'Conveyance',children:inr(d.conveyanceMonthly)},{label:'Special / other',children:`${inr(d.specialMonthly)} / ${inr(d.otherMonthly)}`},
   {label:'PF',children:d.pfApplicable?`Member${d.pfWageCeiling?' · on ₹15,000 ceiling':' · on actual basic'} · UAN ${d.uan||'—'}`:'Not applicable'},{label:'ESI',children:d.esiApplicable?`Covered · IP ${d.esicNo||'—'}`:'Not applicable'},
   {label:'Bank',children:d.bankName?`${d.bankName} · ${d.bankAccount} · ${d.ifsc}`:'—'}]}/></Card>}
  {!has('personal')&&!has('pay')&&<Alert type="info" showIcon message="Personal identity and salary sections are restricted to HR, payroll and the employee."/>}</Space>},
  ...(has('pay')?[{key:'tax',label:'Income tax',children:<IncomeTax employeeId={d.id}/>}]:[]),
  {key:'h',label:`Assignments (${d.assignments.length})`,children:<Card className="card"><p className="muted">Time and payroll stay attributed to the assignment that was active on the day — transfers add a row, never rewrite one.</p><Table rowKey={(x:any)=>`${x.validFrom}-${x.source}`} size="small" pagination={false} dataSource={d.assignments} columns={[{title:'From',dataIndex:'validFrom',render:day},{title:'To',dataIndex:'validTo',render:(v:any)=>v?day(v):<Tag color="green">Current</Tag>},{title:'Project / site',render:(_:any,x:any)=>x.project?`${x.project.code}${x.site?` · ${x.site.code}`:''}`:'Head office'},{title:'Department',dataIndex:'department',render:dept},{title:'Reports to',render:(_:any,x:any)=>x.supervisor?.name??'—'},{title:'Source',dataIndex:'source'}]}/></Card>},
  {key:'c',label:`Changes (${d.changes.length})`,children:<Card className="card"><Table rowKey="id" size="small" pagination={false} dataSource={d.changes} locale={{emptyText:<Empty description="No changes"/>}} columns={[{title:'Change',render:(_:any,x:any)=><Link to={`/hr/changes/${x.id}`}>{x.documentNo}</Link>},{title:'What',dataIndex:'kind',render:(v:string)=>KIND[v]??label(v)},{title:'Fields',dataIndex:'fields',render:(f:string[])=>f.map(k=>FIELD[k]??k).join(', ')},{title:'Effective',dataIndex:'effectiveDate',render:day},{title:'Applied',dataIndex:'appliedAt',render:dt},{title:'State',dataIndex:'status',render:tag}]}/></Card>},
  {key:'d',label:`Documents (${d.documents.length})`,children:<Card className="card" title={`${d.documents.filter((x:any)=>x.files).length} of ${d.documents.length} with scanned copy`} extra={canDocs&&<Button type="primary" icon={<UploadOutlined/>} onClick={()=>setUpDoc({})}>Upload document</Button>}><DocChecklist docs={d.documents} canDocs={canDocs} onUpload={setUpDoc}/><Table rowKey="id" size="small" pagination={false} dataSource={d.documents} locale={{emptyText:<Empty description="No HR documents"/>}} columns={[{title:'Document',render:(_:any,x:any)=><Link to={`/hr/documents/${x.id}`}>{x.documentNo}</Link>},{title:'Type',dataIndex:'title'},{title:'Number',dataIndex:'docNumber',render:(v:string)=>v||'—'},
   {title:'File',render:(_:any,x:any)=><Space size={4}>{x.files?<FileViews files={x.fileList??[]}/>:<Tag color="orange">No file</Tag>}{(x.links??[]).map((l:string,i:number)=><a key={i} href={l} target="_blank" rel="noreferrer" title="Google Form upload"><LinkOutlined/></a>)}{canDocs&&x.editable&&<Button size="small" icon={<UploadOutlined/>} onClick={()=>setUpDoc(x)}>{x.files?'Add':'Upload'}</Button>}</Space>},
   {title:'Valid to',dataIndex:'validTo',render:day},{title:'State',dataIndex:'status',render:tag}]}/></Card>},
  {key:'t',label:`Transfers & exit (${d.transfers.length+d.separations.length})`,children:<Space direction="vertical" className="full-width"><Card className="card" title="Transfers"><Table rowKey="id" size="small" pagination={false} dataSource={d.transfers} locale={{emptyText:<Empty description="No transfers"/>}} columns={[{title:'Transfer',render:(_:any,x:any)=><Link to={`/hr/transfers/${x.id}`}>{x.documentNo}</Link>},{title:'To',render:(_:any,x:any)=>x.toProject?.code??'Head office'},{title:'Department',dataIndex:'toDepartment',render:dept},{title:'Effective',dataIndex:'effectiveDate',render:day},{title:'State',dataIndex:'status',render:tag}]}/></Card>
   <Card className="card" title="Exit"><Table rowKey="id" size="small" pagination={false} dataSource={d.separations} locale={{emptyText:<Empty description="No exit"/>}} columns={[{title:'Exit',render:(_:any,x:any)=><Link to={`/hr/exits/${x.id}`}>{x.documentNo}</Link>},{title:'Type',dataIndex:'exitType',render:(v:string)=>EXIT[v]},{title:'Last working day',dataIndex:'effectiveDate',render:day},{title:'State',dataIndex:'status',render:tag}]}/></Card></Space>},
  ...(d.reportees?.length?[{key:'r',label:`Team (${d.reportees.length})`,children:<Card className="card"><Table rowKey="id" size="small" pagination={false} dataSource={d.reportees} columns={[{title:'Employee',render:(_:any,e:any)=><EmpCell e={e}/>},{title:'Department',dataIndex:'department',render:dept},{title:'State',dataIndex:'status',render:tag}]}/></Card>}]:[]),
  {key:'f',label:'Joining kit',children:<RecordAttachments record={d.id} entity={d.entityId} ownerType="hr.employee" editable={!!d.canEdit||(d.sections.includes('personal')&&!d.isSelf&&['active','notice'].includes(d.status))} basePath={`/hr/employees/${id}`} backLabel="Back to employee" title="Photo, joining form, signed policies"/>},
  {key:'a',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/>
 {upDoc&&<DocUploadModal emp={d} doc={upDoc.id?upDoc:undefined} preset={upDoc.preset} onClose={()=>setUpDoc(undefined)}/>}{modal==='link'&&<LinkUserModal d={d} open onClose={()=>setModal(undefined)}/>}{modal==='create-login'&&<CreateLoginModal d={d} open onClose={()=>setModal(undefined)}/>}{modal==='delete'&&<DeleteModal ids={[d.id]} path="/employees" name={`${d.code} · ${d.name}`} onClose={(done)=>{setModal(undefined);if(done)nav('/hr/employees');}}/>}</Space>;
}

/** HR-07c: fields asked for each document type (label overrides; absent key = field hidden). */
type DF={num?:string;numRule?:RegExp;numHint?:string;title?:string;by?:string;on?:string;valid?:boolean};
const DOC_FIELDS:Record<string,DF>={
 aadhaar:{num:'Aadhaar last 4 digits',numRule:/^\d{4}$/,numHint:'Only the last 4 digits are kept'},
 pan:{num:'PAN number',numRule:/^[A-Z]{5}[0-9]{4}[A-Z]$/,numHint:'ABCDE1234F'},
 bank_proof:{num:'Account number (last 4)',numRule:/^\d{4}$/,title:'Bank & branch'},
 photo:{}, resume:{},
 education:{title:'Qualification / course',by:'Board / university',on:'Date of passing',num:'Roll / certificate no.'},
 experience:{by:'Previous employer',on:'Relieving date',title:'Designation held'},
 address_proof:{title:'Proof type (electricity bill, rent agreement…)',num:'Document no.'},
 offer_letter:{on:'Letter date'}, appointment:{on:'Letter date'}, contract:{on:'Signed on',valid:true},
 police_verification:{by:'Police station',on:'Verified on',num:'Reference no.',valid:true},
 medical_fitness:{by:'Doctor / hospital',on:'Examined on',valid:true},
 crane_operator:{num:'Licence no.',by:'Issuing authority',on:'Issued on',valid:true}, rigger:{num:'Certificate no.',by:'Training institute',on:'Issued on',valid:true},
 welder:{num:'WPQ no.',by:'Qualified by',on:'Tested on',valid:true}, driving_licence:{num:'DL number',by:'Issuing RTO',on:'Issued on',valid:true},
 safety_training:{title:'Training',by:'Trainer / institute',on:'Trained on',valid:true}, professional:{num:'Registration no.',by:'Council / institution',on:'Registered on',valid:true},
 other:{title:'Document name',num:'Document no.',by:'Issued by',on:'Issued on',valid:true},
};
const HR_ACCEPT='.pdf,.jpg,.jpeg,.png,.webp,.heic';
/** Fields for the chosen document type; Aadhaar / bank numbers are stored masked. */
function DocFields({type,validityRequired}:{type?:string;validityRequired?:boolean}){
 const f=DOC_FIELDS[type??'other']??DOC_FIELDS.other;
 return <div className="wo-form-grid">
  {f.title&&<Form.Item name="title" label={f.title}><Input maxLength={160}/></Form.Item>}
  {f.num&&<Form.Item name="docNumber" label={f.num} extra={f.numHint} normalize={(v:string)=>type==='pan'?(v||'').toUpperCase().replace(/\s/g,''):v} rules={f.numRule?[{pattern:f.numRule,message:`Enter a valid ${f.num.toLowerCase()}`}]:[]}><Input maxLength={60} inputMode={/digits|last 4/.test(f.num)?'numeric':undefined}/></Form.Item>}
  {f.by&&<Form.Item name="issuedBy" label={f.by}><Input maxLength={160}/></Form.Item>}
  {f.on&&<Form.Item name="issuedOn" label={f.on}><Input type="date"/></Form.Item>}
  {(f.valid||validityRequired)&&<Form.Item name="validTo" label="Valid to" rules={validityRequired?[{required:true,message:'Validity is required for this document'}]:[]}><Input type="date"/></Form.Item>}
 </div>;
}
const docBody=(type:string,v:any)=>{const b:any={docType:type,title:v.title||'',docNumber:v.docNumber||'',issuedBy:v.issuedBy||'',issuedOn:v.issuedOn||null,validTo:v.validTo||null,notes:v.notes||''};
 if(type==='aadhaar'&&/^\d{4}$/.test(b.docNumber))b.docNumber=`XXXX XXXX ${b.docNumber}`;if(type==='bank_proof'&&/^\d{4}$/.test(b.docNumber))b.docNumber=`XXXX${b.docNumber}`;return b;};
/** Upload chosen files against an HR document record. */
/** Every uploaded PDF / photo of a document as a View button (opens in a new tab). */
function FileViews({files}:{files:any[]}){const {message}=App.useApp();
 return <Space size={2} wrap>{files.map((f:any,i:number)=><Button key={f.id} size="small" type="link" icon={<EyeOutlined/>} title={f.filename} style={{paddingInline:4}}
  onClick={()=>openFile(api,f).catch(e=>message.error(errorText(e)))}>{files.length>1?`View ${i+1}`:'View'}</Button>)}</Space>;}
const uploadDocFiles=async(entityId:string,doc:any,files:File[])=>{for(const f0 of files){const b=new FormData();b.append('file',f0);b.append('operationId',newKey());b.append('entityId',entityId);b.append('ownerType','hr.employeedocument');b.append('ownerId',doc.id);b.append('docType',doc.docType);
 const f=await api('/files/uploads',{method:'POST',body:b});await api(`/files/${f.id}/complete`,{method:'POST',body:{checksum:f.checksum,expectedVersion:f.version}});}};
function DocFilePicker({files,setFiles}:{files:File[];setFiles:(f:(x:File[])=>File[])=>void}){
 const {message}=App.useApp();
 return <Upload.Dragger accept={HR_ACCEPT} multiple fileList={files.map((f,i)=>({uid:String(i),name:f.name,status:'done'}))} beforeUpload={f=>{if(f.size>25*1024*1024){message.error(`${f.name}: up to 25 MB`);return Upload.LIST_IGNORE;}setFiles(x=>[...x,f]);return false;}} onRemove={f=>setFiles(x=>x.filter((_,i)=>String(i)!==f.uid))}><UploadOutlined/><p>PDF or photo — choose, drop, or take a picture (front & back allowed)</p></Upload.Dragger>;
}

const DOC_KIT:[string,string][]=[['aadhaar','Aadhaar'],['pan','PAN'],['bank_proof','Bank proof'],['photo','Photo'],['education','Education'],['address_proof','Address proof'],['resume','Resume'],['offer_letter','Offer letter'],['appointment','Appointment letter'],['experience','Experience letter'],['police_verification','Police verification']];
/** Joining-document checklist: each standard document with its state and a one-tap upload. */
function DocChecklist({docs,canDocs,onUpload}:{docs:any[];canDocs:boolean;onUpload:(x:any)=>void}){
 const st=(t:string)=>{const xs=docs.filter(x=>x.docType===t);const v=xs.find(x=>x.status==='verified');if(v)return {c:'green',s:'Verified',x:v};const r=xs.find(x=>x.status==='in_review');if(r)return {c:'blue',s:'In verification',x:r};
  const f=xs.find(x=>x.files);if(f)return {c:'cyan',s:'Uploaded',x:f};const n=xs[0];return n?{c:'orange',s:'No file',x:n}:{c:'red',s:'Missing',x:null};};
 const rows=DOC_KIT.map(([t,l])=>({t,l,...st(t)})),done=rows.filter(r=>['green','blue','cyan'].includes(r.c)).length;
 return <div style={{marginBottom:12}}><div className="muted" style={{marginBottom:6}}>Joining documents: {done} of {rows.length} uploaded</div><div style={{display:'flex',flexWrap:'wrap',gap:8}}>
  {rows.map(r=><Tag key={r.t} color={r.c} style={{padding:'4px 8px',margin:0}}>{r.l}: {r.s==='Missing'||r.s==='No file'?<b>{r.s}</b>:r.s}{canDocs&&(r.s==='Missing'||(r.x?.editable&&!r.x?.files))&&<Button size="small" type="link" icon={<UploadOutlined/>} style={{height:18,padding:'0 4px'}} onClick={()=>onUpload(r.x?r.x:{preset:r.t})}>Upload</Button>}</Tag>)}</div></div>;
}

/** One-step HR document upload from the employee page: type + file(s) → draft document with scanned copy → (optionally) sent for verification. */
function DocUploadModal({emp,doc,preset,onClose}:{emp:any;doc?:any;preset?:string;onClose:()=>void}){
 const ch=useEmpChoices(),qc=useQueryClient(),{message}=App.useApp(),[form]=Form.useForm(),[files,setFiles]=useState<File[]>([]),[busy,setBusy]=useState(false),[error,setError]=useState(''),[key]=useState(newKey);
 const docType=Form.useWatch('docType',form)??doc?.docType??preset,t=(ch.data?.docTypes??[]).find((x:any)=>x.value===docType);
 const run=async(v:any)=>{if(!files.length){setError('Choose the PDF or photo');return;}setBusy(true);setError('');try{
  const rec=doc??await api('/employee-documents',{method:'POST',idempotencyKey:key,body:{employeeId:emp.id,...docBody(v.docType,v)}});
  await uploadDocFiles(emp.entityId,{id:rec.id,docType:rec.docType??v.docType},files);
  if(v.send){const cur=await api(`/employee-documents/${rec.id}`);await api(`/employee-documents/${rec.id}/transitions`,{method:'POST',body:{expectedVersion:cur.version,action:'submit',note:''}});}
  qc.invalidateQueries({queryKey:['employee',emp.id]});qc.invalidateQueries({queryKey:['employee-documents']});message.success(v.send?'Uploaded and sent for HR verification':'Uploaded');onClose();
 }catch(e){setError(errorText(e));}finally{setBusy(false);}};
 return <Modal open title={doc?`Upload ${doc.title} · ${doc.documentNo}`:`Upload document · ${emp.code} ${emp.name}`} onCancel={onClose} okText="Upload" okButtonProps={{loading:busy,icon:<UploadOutlined/>}} onOk={()=>form.submit()} destroyOnHidden width={640}>
  {error&&<Alert type="error" showIcon message={error} style={{marginBottom:12}}/>}
  <Form form={form} layout="vertical" onFinish={run} initialValues={{docType:preset??'aadhaar',send:true}}>
   {!doc&&<Form.Item name="docType" label="Document type" rules={[{required:true}]}><Select showSearch optionFilterProp="label" options={(ch.data?.docTypes??[]).map((x:any)=>({value:x.value,label:`${x.siteLicence?'⭐ ':''}${x.label}`}))}/></Form.Item>}
   <Form.Item required label="PDF / photo"><DocFilePicker files={files} setFiles={setFiles}/></Form.Item>
   {!doc&&<DocFields type={docType} validityRequired={t?.validity}/>}
   <Form.Item name="send" valuePropName="checked" style={{marginBottom:0}}><Checkbox>Send for HR verification</Checkbox></Form.Item>
  </Form></Modal>;
}

// ---- effective-dated changes -------------------------------------------------------------------------------------------
export function Changes(){
 const [status,setStatus]=useState<string>();
 return <Register title="Employee changes" crumb="Changes" path="/employee-changes" qkey="employee-changes" extraQs={{status}} sub="Promotions, pay revisions, department / manager moves and bank changes take effect on their date after HR approval — the earlier value is kept on the record."
  filters={<Select aria-label="Status" allowClear placeholder="Live records" value={status} onChange={setStatus} options={opt(['draft','in_review','approved','applied','returned','rejected'])}/>}
  cols={[{title:'Change',render:(_:any,x:any)=><DocCell to={`/hr/changes/${x.id}`} d={x} sub={KIND[x.kind]}/>},{title:'Employee',render:(_:any,x:any)=><EmpCell e={x.employee}/>},{title:'New values',render:(_:any,x:any)=>Object.entries(x.changes).map(([k,v])=>`${FIELD[k]??k}: ${v}`).join(' · ')},{title:'Effective',dataIndex:'effectiveDate',render:day},{title:'State',dataIndex:'status',render:tag}]}/>;
}

const shown=(v:any)=>v===true?'Yes':v===false?'No':String(v??'—');
function ChangeValue({field,choices,...p}:{field:string;choices:any;[k:string]:any}){
 if(['pf_applicable','esi_applicable','pf_wage_ceiling'].includes(field))return <Select {...p} options={[{value:true,label:'Yes'},{value:false,label:'No'}]}/>;
 if(field==='department')return <Select {...p} options={opt(choices?.departments,DEPT)}/>;
 if(field==='grade')return <Select {...p} options={opt(choices?.grades)}/>;
 if(field==='employment_type')return <Select {...p} options={opt(choices?.employmentTypes)}/>;
 if(field==='supervisor')return <Select {...p} showSearch optionFilterProp="label" options={empOptions(choices?.supervisors)}/>;
 if(['probation_end','contract_end'].includes(field))return <Input {...p} type="date"/>;
 if(field.endsWith('_monthly')||field==='ctc_annual')return <InputNumber {...p} min={0} className="full-width"/>;
 return <Input {...p}/>;
}

export function ChangeForm(){
 const {id}=useParams(),[sp]=useSearchParams(),[form]=Form.useForm(),nav=useNavigate(),ch=useEmpChoices(),c=ch.data;
 const r=useQuery({queryKey:['employee-change',id],queryFn:()=>api(`/employee-changes/${id}`),enabled:!!id});
 const mine=useSelfEmployee(!id&&!sp.get('employee')),empId=id?r.data?.employee?.id:(sp.get('employee')??mine),emp=useQuery({queryKey:['employee',empId],queryFn:()=>api(`/employees/${empId}`),enabled:!!empId});
 const {save,busy,error}=useSave('/employee-changes','/hr/changes',id,r.data?.version);
 const kind=Form.useWatch('kind',form),fields:string[]=c?.changeFields?.[kind]??[];
 const kinds=(emp.data?.isSelf&&!(emp.data?.sections??[]).includes('personal')?['personal','bank']:emp.data?.isSelf&&!id?['personal','bank']:c?.changeKinds)??[];
 useEffect(()=>{if(r.data)form.setFieldsValue({kind:r.data.kind,reason:r.data.reason,effectiveDate:r.data.effectiveDate,v:r.data.changes});},[r.data,form]);
 const submit=(v:any)=>{const changes=Object.fromEntries(Object.entries(v.v??{}).filter(([k,x])=>fields.includes(k)&&x!==undefined&&x!==null&&x!=='').map(([k,x])=>[k,typeof x==='number'?String(x):x]));save({...(id?{}:{employeeId:empId}),kind:v.kind,changes,reason:v.reason,effectiveDate:v.effectiveDate});};
 if(!empId)return <Alert type="info" message="Open an employee and choose “Effective-dated change”."/>;
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Edit ${r.data?.documentNo??''}`:'Effective-dated change'} sub={emp.data?`${emp.data.code} · ${emp.data.name} — ${emp.data.designation}`:''} crumbs={[CRUMB,{label:'Changes',to:'/hr/changes'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={submit} initialValues={{kind:kinds[0]==='personal'?'personal':'designation',effectiveDate:TODAY()}}><div className="wo-form-grid">
 <Form.Item name="kind" label="What is changing" rules={[{required:true}]}><Select options={kinds.map((k:string)=>({value:k,label:KIND[k]??label(k)}))} onChange={()=>form.setFieldValue('v',{})}/></Form.Item>
 <Form.Item name="effectiveDate" label="Effective from" rules={[{required:true}]} extra="Future dates apply automatically on the day"><Input type="date"/></Form.Item></div>
 <Card size="small" title="New values (leave blank to keep)" className="nested-card"><div className="wo-form-grid">{fields.map(f=><Form.Item key={f} name={['v',f]} label={FIELD[f]??f} extra={emp.data&&emp.data[f.replace(/_([a-z])/g,(_,x)=>x.toUpperCase())]!==undefined?`Now: ${shown(emp.data[f.replace(/_([a-z])/g,(_,x)=>x.toUpperCase())])}`:undefined}><ChangeValue field={f} choices={c}/></Form.Item>)}</div></Card>
 <Form.Item name="reason" label="Reason / authority" rules={[{required:true}]}><Input.TextArea rows={2} maxLength={500} placeholder="Annual appraisal 2026 · DPC minutes dated …"/></Form.Item>
 <Space><Button type="primary" htmlType="submit" loading={busy}>Save draft</Button><Button onClick={()=>nav(-1)}>Cancel</Button></Space></Form></Card></Space>;
}

export function ChangeDetail(){
 const {id}=useParams(),nav=useNavigate(),r=useQuery({queryKey:['employee-change',id],queryFn:()=>api(`/employee-changes/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 if(!d)return <Loading r={r} what="change"/>;
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${KIND[d.kind]??label(d.kind)}`} sub={`${d.employee.code} · ${d.employee.name} · effective ${day(d.effectiveDate)}`} crumbs={[CRUMB,{label:'Changes',to:'/hr/changes'},{label:d.documentNo}]}
  actions={<Space wrap>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/hr/changes/${id}/edit`)}>Edit draft</Button>}<Actions path={`/employee-changes/${id}`} record={d} cfg={{submit:{label:'Send for HR approval'}}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Draft'},{key:'in_review',label:'HR approval'},{key:'approved',label:'Approved (waiting for date)'},{key:'applied',label:'Applied'}]} status={d.status}/>
 <Card className="card"><Table rowKey="f" size="small" pagination={false} dataSource={Object.keys(d.changes).map(f=>({f,from:d.previous?.[f],to:d.changes[f]}))} columns={[{title:'Field',dataIndex:'f',render:(v:string)=>FIELD[v]??v},{title:'Before',dataIndex:'from',render:(v:any)=>v===undefined?<span className="muted">captured when applied</span>:String(v??'—')},{title:'After',dataIndex:'to',render:(v:any)=>String(v??'—')}]}/>
 <Descriptions size="small" column={1} style={{marginTop:12}} items={[{label:'Employee',children:<EmpCell e={d.employee}/>},{label:'Reason',children:d.reason},{label:'Applied',children:dt(d.appliedAt)}]}/></Card>
 <Tabs items={[{key:'f',label:'Evidence',children:<RecordAttachments record={d.id} entity={d.entityId} ownerType="hr.employeechange" editable={d.canEdit} basePath={`/hr/changes/${id}`} backLabel="Back to change" title="Increment letter, promotion order, bank proof"/>},{key:'a',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/></Space>;
}

// ---- HR-01 exits ---------------------------------------------------------------------------------------------------------
export function Exits(){
 const [status,setStatus]=useState<string>();
 return <Register title="Exits & offboarding" crumb="Exits" path="/employee-exits" qkey="employee-exits" extraQs={{status}} sub="Resignations and separations: reporting manager then HR approve; company assets must be returned first; login access ends automatically after the last working day."
  filters={<Select aria-label="Status" allowClear placeholder="Live records" value={status} onChange={setStatus} options={opt(['draft','in_review','approved','completed','returned','rejected'])}/>}
  cols={[{title:'Exit',render:(_:any,x:any)=><DocCell to={`/hr/exits/${x.id}`} d={x} sub={EXIT[x.exitType]}/>},{title:'Employee',render:(_:any,x:any)=><EmpCell e={x.employee}/>},{title:'Last working day',dataIndex:'effectiveDate',render:day},{title:'Notice shortfall',dataIndex:'noticeShortfallDays',render:(v:number)=>v?<Tag color="gold">{v} days</Tag>:'—'},{title:'State',dataIndex:'status',render:tag}]}/>;
}

export function ExitForm(){
 const {id}=useParams(),[sp]=useSearchParams(),[form]=Form.useForm(),nav=useNavigate(),ch=useEmpChoices();
 const r=useQuery({queryKey:['employee-exit',id],queryFn:()=>api(`/employee-exits/${id}`),enabled:!!id});
 const mine=useSelfEmployee(!id&&!sp.get('employee')),empId=id?r.data?.employee?.id:(sp.get('employee')??mine),emp=useQuery({queryKey:['employee',empId],queryFn:()=>api(`/employees/${empId}`),enabled:!!empId});
 const {save,busy,error}=useSave('/employee-exits','/hr/exits',id,r.data?.version),type=Form.useWatch('exitType',form);
 useEffect(()=>{if(r.data)form.setFieldsValue(r.data);},[r.data,form]);
 if(!empId)return <Alert type="info" message="Open an employee and choose Offboard / Resign."/>;
 const self=emp.data?.isSelf&&!(emp.data?.sections??[]).includes('personal')||emp.data?.isSelf;
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Edit ${r.data?.documentNo??''}`:self?'Resignation':'Offboard employee'} sub={emp.data?`${emp.data.code} · ${emp.data.name}`:''} crumbs={[CRUMB,{label:'Exits',to:'/hr/exits'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={v=>save(nullify({...(id?{}:{employeeId:empId}),...v},['resignationDate']))} initialValues={{exitType:'resignation',resignationDate:TODAY(),effectiveDate:dayjs().add(30,'day').format('YYYY-MM-DD'),noticeDaysRequired:30,rehireEligible:true}}><div className="wo-form-grid">
 <Form.Item name="exitType" label="Exit type" rules={[{required:true}]}><Select disabled={self} options={opt(ch.data?.exitTypes??['resignation'],EXIT)}/></Form.Item>
 {type==='resignation'&&<Form.Item name="resignationDate" label="Resignation date" rules={[{required:true}]}><Input type="date"/></Form.Item>}
 <Form.Item name="effectiveDate" label="Last working day" rules={[{required:true}]}><Input type="date"/></Form.Item>
 {!self&&<Form.Item name="noticeDaysRequired" label="Notice period (days)"><InputNumber min={0} max={180} className="full-width"/></Form.Item>}
 {!self&&<Form.Item name="rehireEligible" label="Eligible for rehire" valuePropName="checked"><Switch/></Form.Item>}</div>
 <Form.Item name="reason" label="Reason" rules={[{required:true}]}><Input.TextArea rows={3} maxLength={1000}/></Form.Item>
 <Space><Button type="primary" htmlType="submit" loading={busy}>Save draft</Button><Button onClick={()=>nav(-1)}>Cancel</Button></Space></Form></Card></Space>;
}

export function ExitDetail(){
 const {id}=useParams(),nav=useNavigate(),r=useQuery({queryKey:['employee-exit',id],queryFn:()=>api(`/employee-exits/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 if(!d)return <Loading r={r} what="exit"/>;
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${EXIT[d.exitType]}`} sub={`${d.employee.code} · ${d.employee.name} · last working day ${day(d.effectiveDate)}`} crumbs={[CRUMB,{label:'Exits',to:'/hr/exits'},{label:d.documentNo}]}
  actions={<Space wrap>{['approved','completed'].includes(d.status)&&<PrintButton to={`/print/relieving-letter/${id}`} label="Relieving letter PDF"/>}{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/hr/exits/${id}/edit`)}>Edit draft</Button>}<Actions path={`/employee-exits/${id}`} record={d} cfg={{submit:{label:'Submit for approval'}}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Draft'},{key:'in_review',label:'Manager → HR'},{key:'approved',label:'Serving notice'},{key:'completed',label:'Separated'}]} status={d.status}/>
 {d.openCustody?.length>0&&!['approved','completed'].includes(d.status)&&<Alert type="warning" showIcon message="Company assets still issued — return them before approval" description={d.openCustody.map((a:any)=>`${a.tag} · ${a.name} (${a.documentNo})`).join(', ')}/>}
 <Card className="card"><Descriptions bordered size="small" column={{xs:1,md:2}} items={[{label:'Employee',children:<EmpCell e={d.employee}/>},{label:'Exit type',children:EXIT[d.exitType]},{label:'Resignation date',children:day(d.resignationDate)},{label:'Last working day',children:day(d.effectiveDate)},
  {label:'Notice',children:`${d.noticeDaysRequired} days required${d.noticeShortfallDays?` · shortfall ${d.noticeShortfallDays} days (recover / waive in F&F)`:''}`},{label:'Rehire',children:d.rehireEligible?'Eligible':'Not eligible'},{label:'Reason',children:d.reason},{label:'Completed',children:dt(d.appliedAt)}]}/></Card>
 <Tabs items={[{key:'fnf',label:'Full & final',children:<Settlement exitId={d.id}/>},{key:'f',label:'Documents',children:<RecordAttachments record={d.id} entity={d.entityId} ownerType="hr.separation" editable={d.canEdit||d.status==='in_review'} basePath={`/hr/exits/${id}`} backLabel="Back to exit" title="Resignation letter, no-dues, relieving letter"/>},{key:'a',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/></Space>;
}

// ---- HR-14 documents -----------------------------------------------------------------------------------------------------
export function Documents(){
 const ch=useEmpChoices(),[tab,setTab]=useState('all'),[docType,setDocType]=useState<string>();
 return <Register title="HR documents" crumb="Documents" path="/employee-documents" qkey="employee-documents" extraQs={{docType,expiring:tab==='expiring'?1:undefined,licences:tab==='licences'?1:undefined}}
  sub="Verified and versioned employee documents with renewal alerts. Confidential documents open only with HR role and employee scope (or for the employee themself); revisions supersede the earlier verified copy."
  tabs={<Tabs activeKey={tab} onChange={setTab} items={[{key:'all',label:'All documents'},{key:'expiring',label:'Expiring / expired (30 days)'},{key:'licences',label:'⭐ Site licences & fitness'}]}/>}
  filters={<Select aria-label="Type" allowClear placeholder="All types" value={docType} onChange={setDocType} options={(ch.data?.docTypes??[]).map((t:any)=>({value:t.value,label:t.label}))} popupMatchSelectWidth={false}/>}
  cols={[{title:'Document',render:(_:any,x:any)=><DocCell to={`/hr/documents/${x.id}`} d={x} sub={`${x.docTypeLabel} · rev ${x.revision}`}/>},{title:'Employee',render:(_:any,x:any)=><EmpCell e={x.employee}/>},{title:'Number',dataIndex:'docNumber'},{title:'Valid to',dataIndex:'validTo',render:day},{title:'Validity',dataIndex:'state',render:validity},{title:'State',render:(_:any,x:any)=><Space size={4}>{tag(x.status)}{x.confidential&&<Tag>Confidential</Tag>}</Space>}]}/>;
}

export function DocumentForm(){
 const {id}=useParams(),[sp]=useSearchParams(),[form]=Form.useForm(),nav=useNavigate(),ch=useEmpChoices(),qc=useQueryClient(),{message}=App.useApp();
 const r=useQuery({queryKey:['employee-document',id],queryFn:()=>api(`/employee-documents/${id}`),enabled:!!id});
 const sup=sp.get('supersedes'),prior=useQuery({queryKey:['employee-document',sup],queryFn:()=>api(`/employee-documents/${sup}`),enabled:!!sup});
 const mine=useSelfEmployee(!id&&!sp.get('employee')),empId=id?r.data?.employee?.id:sp.get('employee')??prior.data?.employee?.id??mine,emp=useQuery({queryKey:['employee',empId],queryFn:()=>api(`/employees/${empId}`),enabled:!!empId});
 const [files,setFiles]=useState<File[]>([]),[busy,setBusy]=useState(false),[error,setError]=useState(''),[key]=useState(newKey);
 const docType=Form.useWatch('docType',form)??prior.data?.docType??r.data?.docType;
 const t=(ch.data?.docTypes??[]).find((x:any)=>x.value===docType);
 useEffect(()=>{if(r.data)form.setFieldsValue({...r.data,docNumber:r.data.docType==='aadhaar'?(r.data.docNumber||'').slice(-4):r.data.docNumber});if(prior.data)form.setFieldsValue({docType:prior.data.docType,title:prior.data.title,issuedBy:prior.data.issuedBy});},[r.data,prior.data,form]);
 if(!empId&&!sup)return <Alert type="info" message="Open an employee and choose Upload document."/>;
 const submit=async(v:any)=>{const type=v.docType??docType;if(!id&&!files.length){setError('Choose the PDF or photo of the document');return;}setBusy(true);setError('');try{
  const body={...docBody(type,v),confidential:!!v.confidential};
  let rec:any;
  if(id)rec=await api(`/employee-documents/${id}`,{method:'PATCH',body:{...body,docType:undefined,expectedVersion:r.data.version}});
  else if(sup){const {docType:_d,...rest}=body;rec=await api('/employee-documents',{method:'POST',idempotencyKey:key,body:{...rest,supersedesId:sup}});}
  else rec=await api('/employee-documents',{method:'POST',idempotencyKey:key,body:{...body,employeeId:empId}});
  if(files.length)await uploadDocFiles(rec.entityId??emp.data?.entityId,{id:rec.id,docType:rec.docType??type},files);
  if(v.send){const cur=await api(`/employee-documents/${rec.id}`);await api(`/employee-documents/${rec.id}/transitions`,{method:'POST',body:{expectedVersion:cur.version,action:'submit',note:''}});}
  qc.invalidateQueries();message.success(v.send?'Saved and sent for HR verification':'Saved');nav(`/hr/documents/${rec.id}`);
 }catch(e){setError(errorText(e));}finally{setBusy(false);}};
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Edit ${r.data?.documentNo??''}`:sup?`Revise ${prior.data?.documentNo??''}`:'Upload HR document'} sub={emp.data?`${emp.data.code} · ${emp.data.name}`:''} crumbs={[CRUMB,{label:'Documents',to:'/hr/documents'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 {sup&&<Alert type="info" showIcon message={`Revision ${(prior.data?.revision??0)+1} — once verified it supersedes the current copy (kept in history).`}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={submit} initialValues={{docType:sp.get('type')??'aadhaar',send:true}}>
 <div className="wo-form-grid"><Form.Item name="docType" label="Document type" rules={[{required:true}]}><Select disabled={!!sup||(!!id&&!!r.data?.supersedes)} showSearch optionFilterProp="label" options={(ch.data?.docTypes??[]).map((x:any)=>({value:x.value,label:`${x.siteLicence?'⭐ ':''}${x.label}`}))}/></Form.Item>
  <Form.Item label=" ">{t?.confidential?<Tag>Confidential — HR and the employee only</Tag>:<Form.Item name="confidential" valuePropName="checked" noStyle><Checkbox>Confidential</Checkbox></Form.Item>}</Form.Item></div>
 <Form.Item label={id?'Add more pages / files':'PDF / photo'} required={!id}><DocFilePicker files={files} setFiles={setFiles}/></Form.Item>
 <DocFields type={docType} validityRequired={t?.validity}/>
 <Form.Item name="notes" label="Notes"><Input maxLength={500}/></Form.Item>
 <Form.Item name="send" valuePropName="checked"><Checkbox>Send for HR verification after saving</Checkbox></Form.Item>
 <Space><Button type="primary" htmlType="submit" loading={busy} icon={<UploadOutlined/>}>{id?'Save':'Upload & save'}</Button><Button onClick={()=>nav(-1)}>Cancel</Button></Space></Form></Card></Space>;
}

export function DocumentDetail(){
 const {id}=useParams(),nav=useNavigate(),r=useQuery({queryKey:['employee-document',id],queryFn:()=>api(`/employee-documents/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 if(!d)return <Loading r={r} what="document"/>;
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${d.docTypeLabel}`} sub={`${d.employee.code} · ${d.employee.name} · revision ${d.revision}`} crumbs={[CRUMB,{label:'Documents',to:'/hr/documents'},{label:d.documentNo}]}
  actions={<Space wrap>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/hr/documents/${id}/edit`)}>Edit draft</Button>}{d.canRevise&&<Button icon={<UploadOutlined/>} onClick={()=>nav(`/hr/documents/new?supersedes=${id}`)}>Upload renewal / revision</Button>}<Actions path={`/employee-documents/${id}`} record={d} cfg={{submit:{label:'Send for verification'},approve:{label:'Verify'}}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Uploaded'},{key:'in_review',label:'HR verification'},{key:'verified',label:'Verified'},{key:'superseded',label:'Superseded'}]} status={d.status}/>
 {d.state!=='ok'&&<Alert type={d.state==='expired'?'error':'warning'} showIcon message={d.state==='expired'?`Expired on ${day(d.validTo)}`:`Expires on ${day(d.validTo)}`} description={d.siteLicence?'Site licence / fitness — renew before the employee is deployed on this work.':undefined}/>}
 <Card className="card"><Descriptions bordered size="small" column={{xs:1,md:2}} items={[{label:'Employee',children:<EmpCell e={d.employee}/>},{label:'Type',children:`${d.siteLicence?'⭐ ':''}${d.docTypeLabel}`},{label:'Number',children:d.docNumber||'—'},{label:'Issued by',children:d.issuedBy||'—'},{label:'Issued on',children:day(d.issuedOn)},{label:'Valid to',children:day(d.validTo)},
  {label:'Confidential',children:d.confidential?'Yes — opens only with HR role / employee scope':'No'},{label:'Supersedes',children:d.supersedes?<Link to={`/hr/documents/${d.supersedes.id}`}>{d.supersedes.documentNo}</Link>:'—'},{label:'Verified',children:dt(d.approvedAt)}]}/></Card>
 <Tabs items={[{key:'f',label:'Scanned copy',children:<RecordAttachments record={d.id} entity={d.entityId} ownerType="hr.employeedocument" editable={d.canEdit} basePath={`/hr/documents/${id}`} backLabel="Back to document" title="Scanned document"/>},
  {key:'h',label:`Revisions (${d.history.length})`,children:<Card className="card"><Table rowKey="id" size="small" pagination={false} dataSource={d.history} locale={{emptyText:<Empty description="No other revisions"/>}} columns={[{title:'Document',render:(_:any,x:any)=><Link to={`/hr/documents/${x.id}`}>{x.documentNo}</Link>},{title:'Rev',dataIndex:'revision'},{title:'Valid to',dataIndex:'validTo',render:day},{title:'State',dataIndex:'status',render:tag}]}/></Card>},
  {key:'a',label:'Verification trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/></Space>;
}

// ---- HR-04 transfers ------------------------------------------------------------------------------------------------------
export function Transfers(){
 const [status,setStatus]=useState<string>();
 return <Register title="Transfers & deputation" crumb="Transfers" path="/employee-transfers" qkey="employee-transfers" extraQs={{status}} sub="Releasing manager, receiving manager and HR approve. Site access moves on the effective date (unless explicitly retained); earlier time and payroll stay attributed to the old assignment."
  filters={<Select aria-label="Status" allowClear placeholder="Live records" value={status} onChange={setStatus} options={opt(['draft','in_review','approved','applied','returned','rejected'])}/>}
  cols={[{title:'Transfer',render:(_:any,x:any)=><DocCell to={`/hr/transfers/${x.id}`} d={x} sub={label(x.kind)}/>},{title:'Employee',render:(_:any,x:any)=><EmpCell e={x.employee}/>},{title:'From',render:(_:any,x:any)=>x.fromProject?.code??'Head office'},{title:'To',render:(_:any,x:any)=>x.toProject?.code??'Head office'},{title:'Effective',dataIndex:'effectiveDate',render:day},{title:'State',dataIndex:'status',render:tag}]}/>;
}

export function TransferForm(){
 const {id}=useParams(),[sp]=useSearchParams(),[form]=Form.useForm(),nav=useNavigate(),ch=useEmpChoices(),c=ch.data;
 const r=useQuery({queryKey:['employee-transfer',id],queryFn:()=>api(`/employee-transfers/${id}`),enabled:!!id});
 const empId=id?r.data?.employee?.id:sp.get('employee'),emp=useQuery({queryKey:['employee',empId],queryFn:()=>api(`/employees/${empId}`),enabled:!!empId});
 const {save,busy,error}=useSave('/employee-transfers','/hr/transfers',id,r.data?.version),pid=Form.useWatch('toProjectId',form),retain=Form.useWatch('retainOldAccess',form);
 useEffect(()=>{if(r.data){const d=r.data;form.setFieldsValue({...d,toProjectId:d.toProject?.id??null,toSiteId:d.toSite?.id??null,toSupervisorId:d.toSupervisor?.id??null});}},[r.data,form]);
 useEffect(()=>{if(!id&&emp.data)form.setFieldsValue({toDepartment:emp.data.department});},[id,emp.data,form]);
 if(!empId)return <Alert type="info" message="Open an employee and choose Transfer."/>;
 const sites=(c?.projects??[]).find((p:any)=>p.id===pid)?.sites??[];
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Edit ${r.data?.documentNo??''}`:'Transfer employee'} sub={emp.data?`${emp.data.code} · ${emp.data.name} — now ${emp.data.projectCode??'Head office'} · ${dept(emp.data.department)}`:''} crumbs={[CRUMB,{label:'Transfers',to:'/hr/transfers'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={v=>save(nullify({...(id?{}:{employeeId:empId}),...v},['toProjectId','toSiteId','toSupervisorId','retainUntil']))} initialValues={{kind:'transfer',effectiveDate:dayjs().add(7,'day').format('YYYY-MM-DD'),retainOldAccess:false}}><div className="wo-form-grid">
 <Form.Item name="kind" label="Kind"><Select options={[{value:'transfer',label:'Transfer'},{value:'deputation',label:'Deputation (temporary)'}]}/></Form.Item>
 <Form.Item name="effectiveDate" label="Effective from" rules={[{required:true}]}><Input type="date"/></Form.Item>
 <Form.Item name="toProjectId" label="To project (blank = head office)"><Select allowClear options={(c?.projects??[]).filter((p:any)=>!emp.data||p.entityId===emp.data.entityId).map((p:any)=>({value:p.id,label:`${p.code} · ${p.name}`}))} onChange={()=>form.setFieldValue('toSiteId',null)}/></Form.Item>
 <Form.Item name="toSiteId" label="To site"><Select allowClear disabled={!pid} options={sites.map((s:any)=>({value:s.id,label:`${s.code} · ${s.name}`}))}/></Form.Item>
 <Form.Item name="toDepartment" label="To department" rules={[{required:true}]}><Select options={opt(c?.departments,DEPT)}/></Form.Item>
 <Form.Item name="toSupervisorId" label="New reporting manager"><Select allowClear showSearch optionFilterProp="label" options={empOptions((c?.supervisors??[]).filter((e:any)=>e.id!==empId))}/></Form.Item>
 <Form.Item name="retainOldAccess" label="Retain old site access" valuePropName="checked" extra="Only for handover — otherwise access ends the day before"><Switch/></Form.Item>
 {retain&&<Form.Item name="retainUntil" label="Retain until"><Input type="date"/></Form.Item>}</div>
 <Form.Item name="reason" label="Reason" rules={[{required:true}]}><Input.TextArea rows={2} maxLength={500}/></Form.Item>
 <Space><Button type="primary" htmlType="submit" loading={busy}>Save draft</Button><Button onClick={()=>nav(-1)}>Cancel</Button></Space></Form></Card></Space>;
}

export function TransferDetail(){
 const {id}=useParams(),nav=useNavigate(),r=useQuery({queryKey:['employee-transfer',id],queryFn:()=>api(`/employee-transfers/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 if(!d)return <Loading r={r} what="transfer"/>;
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${label(d.kind)}`} sub={`${d.employee.code} · ${d.employee.name} · effective ${day(d.effectiveDate)}`} crumbs={[CRUMB,{label:'Transfers',to:'/hr/transfers'},{label:d.documentNo}]}
  actions={<Space wrap>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/hr/transfers/${id}/edit`)}>Edit draft</Button>}<Actions path={`/employee-transfers/${id}`} record={d} cfg={{submit:{label:'Submit for approvals'}}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Draft'},{key:'in_review',label:'Releasing → receiving → HR'},{key:'approved',label:'Approved (waiting for date)'},{key:'applied',label:'Applied'}]} status={d.status}/>
 <Card className="card"><Descriptions bordered size="small" column={{xs:1,md:2}} items={[{label:'Employee',children:<EmpCell e={d.employee}/>},{label:'Effective',children:day(d.effectiveDate)},
  {label:'From',children:`${d.fromProject?`${d.fromProject.code}${d.fromSite?` · ${d.fromSite.code}`:''}`:'Head office'} · ${dept(d.fromDepartment)}${d.fromSupervisor?` · reports to ${d.fromSupervisor.name}`:''}`},
  {label:'To',children:`${d.toProject?`${d.toProject.code}${d.toSite?` · ${d.toSite.code}`:''}`:'Head office'} · ${dept(d.toDepartment)}${d.toSupervisor?` · reports to ${d.toSupervisor.name}`:''}`},
  {label:'Old site access',children:d.retainOldAccess?`Retained${d.retainUntil?` until ${day(d.retainUntil)}`:''}`:'Ends the day before the effective date'},{label:'Reason',children:d.reason},{label:'Applied',children:dt(d.appliedAt)}]}/></Card>
 <Tabs items={[{key:'f',label:'Documents',children:<RecordAttachments record={d.id} entity={d.entityId} ownerType="hr.transfer" editable={d.canEdit} basePath={`/hr/transfers/${id}`} backLabel="Back to transfer" title="Transfer order, relieving / joining report"/>},{key:'a',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/></Space>;
}

// ---- HR-02 recruitment -----------------------------------------------------------------------------------------------------
export function Recruitment(){
 const nav=useNavigate(),[sp,setSp]=useSearchParams(),tab=sp.get('tab')??'vacancies',[stage,setStage]=useState<string>(),[source,setSource]=useState<string>();
 const ch=useQuery({queryKey:['candidate-choices'],queryFn:()=>api('/candidates/choices')});
 const tabs=<Tabs activeKey={tab} onChange={k=>setSp({tab:k})} items={[{key:'vacancies',label:'Vacancies'},{key:'candidates',label:'Candidates'},{key:'mine',label:'My interviews'},{key:'templates',label:'Letter templates'}]}/>;
 if(tab==='templates')return <Space direction="vertical" className="full-width"><PageHeader title="Letter templates" sub="Offer and joining letters per role" crumbs={[CRUMB,{label:'Recruitment'}]}/>{tabs}<LetterTemplates/></Space>;
 if(tab==='vacancies')return <Register key="v" title="Vacancies" crumb="Recruitment" path="/vacancies" qkey="vacancies" tabs={tabs} sub="Manpower requisitions raised by project managers / line managers, approved by HR, then filled through the candidate pipeline."
  actions={<Space><Button icon={<UploadOutlined/>} onClick={()=>nav('/hr/candidates/import')}>Import resumes</Button><Button onClick={()=>nav('/hr/candidates/new')}>Add candidate</Button><Button type="primary" icon={<PlusOutlined/>} onClick={()=>nav('/hr/vacancies/new')}>New requisition</Button></Space>}
  cols={[{title:'Vacancy',render:(_:any,v:any)=><DocCell to={`/hr/vacancies/${v.id}`} d={v} sub={v.title}/>},{title:'Designation',render:(_:any,v:any)=><div className="vd-name"><span>{v.designation}</span><small>{dept(v.department)} · {label(v.employmentType)}</small></div>},{title:'Project',render:(_:any,v:any)=>v.projectCode??'HO'},{title:'Positions',render:(_:any,v:any)=>`${v.filled} / ${v.positions} filled`},{title:'Pipeline',dataIndex:'pipeline',render:(p:any)=><Space size={4} wrap>{Object.entries(p).map(([k,n])=><Tag key={k}>{label(k)} {String(n)}</Tag>)}</Space>},{title:'Needed by',dataIndex:'requiredBy',render:day},{title:'State',dataIndex:'status',render:(v:string,x:any)=><Space size={4} wrap>{tag(v)}{v==='open'&&x.onWebsite&&<Tag color="blue">On website</Tag>}</Space>}]}/>;
 return <Register key={tab} title={tab==='mine'?'My interviews':'Candidates'} crumb="Recruitment" path="/candidates" qkey="candidates" tabs={tabs} extraQs={{stage,source,mine:tab==='mine'?1:undefined}} sub="Resume database with duplicate detection (email / mobile). Interviewers see only the candidates they are assigned to; offers need HR approval; a joined candidate converts once into an employee."
  actions={<Space><Button icon={<UploadOutlined/>} onClick={()=>nav('/hr/candidates/import')}>Import resumes</Button><Button type="primary" icon={<UserAddOutlined/>} onClick={()=>nav('/hr/candidates/new')}>Add candidate</Button></Space>}
  filters={<><Select aria-label="Stage" allowClear placeholder="Any stage" value={stage} onChange={setStage} options={opt(ch.data?.stages)}/><Select aria-label="Source" allowClear placeholder="Any source" value={source} onChange={setSource} options={opt(ch.data?.sources)}/></>}
  cols={[{title:'Candidate',render:(_:any,c:any)=><div className="vd-name"><Link to={`/hr/candidates/${c.id}`}>{c.documentNo}</Link><b>{c.name}</b><small>{c.currentDesignation}{c.currentCompany?` · ${c.currentCompany}`:''}</small></div>},{title:'Vacancy',render:(_:any,c:any)=>c.vacancy?<Link to={`/hr/vacancies/${c.vacancy.id}`}>{c.vacancy.title}</Link>:c.appliedFor||'—'},{title:'Experience',dataIndex:'experienceYears',render:(v:string)=>`${v} yrs`},{title:'Match',dataIndex:'matchScore',render:(v:any,c:any)=><MatchPill n={v} min={c.matchMin}/>},{title:'Contact',render:(_:any,c:any)=><div className="vd-name"><span>{c.email}</span><small>{c.mobile}</small></div>},{title:'Stage',dataIndex:'stage',render:tag},{title:'Offer',dataIndex:'status',render:(v:string,c:any)=>['offer','offer_accepted','joined'].includes(c.stage)||v==='in_review'?tag(v):'—'}]}/>;
}

export function VacancyForm(){
 const {id}=useParams(),{entity,project}=useCtx(),[form]=Form.useForm(),nav=useNavigate(),ch=useQuery({queryKey:['vacancy-choices'],queryFn:()=>api('/vacancies/choices')}),c=ch.data;
 const r=useQuery({queryKey:['vacancy',id],queryFn:()=>api(`/vacancies/${id}`),enabled:!!id});
 const {save,busy,error}=useSave('/vacancies','/hr/vacancies',id,r.data?.version),eid=Form.useWatch('entityId',form),pid=Form.useWatch('projectId',form);
 useEffect(()=>{if(r.data)form.setFieldsValue({...r.data,budgetCtc:r.data.budgetCtc?Number(r.data.budgetCtc):null});},[r.data,form]);
 useEffect(()=>{if(!id&&c&&!form.getFieldValue('entityId')){const e=(c.entities??[]).find((x:any)=>x.id===entity?.id)??c.entities?.[0];if(e)form.setFieldValue('entityId',e.id);if(project)form.setFieldValue('projectId',project.id);}},[id,c,entity?.id,project,form]);
 const sites=(c?.projects??[]).find((p:any)=>p.id===pid)?.sites??[];
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Edit ${r.data?.documentNo??''}`:'Manpower requisition'} sub="HR approves the requisition before candidates are added." crumbs={[CRUMB,{label:'Recruitment',to:'/hr/recruitment'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={v=>{const b=nullify(strs({...v},['budgetCtc']),['projectId','siteId','budgetCtc','requiredBy']);if(id)delete b.entityId;save(b);}} initialValues={{department:'execution',employmentType:'permanent',positions:1,minExperience:0}}><div className="wo-form-grid">
 {!id&&<Form.Item name="entityId" label="Company" rules={[{required:true}]}><Select options={(c?.entities??[]).map((e:any)=>({value:e.id,label:e.name}))}/></Form.Item>}
 <Form.Item name="title" label="Vacancy title" rules={[{required:true}]}><Input maxLength={160} placeholder="Structural engineer — segment launching"/></Form.Item>
 <Form.Item name="designation" label="Designation" rules={[{required:true}]}><Input maxLength={120}/></Form.Item>
 <Form.Item name="department" label="Department"><Select options={opt(c?.departments,DEPT)}/></Form.Item><Form.Item name="grade" label="Grade"><Select allowClear options={opt(c?.grades)}/></Form.Item>
 <Form.Item name="employmentType" label="Employment type"><Select options={opt(c?.employmentTypes)}/></Form.Item><Form.Item name="positions" label="Positions"><InputNumber min={1} max={500} className="full-width"/></Form.Item>
 <Form.Item name="projectId" label="Project (blank = head office)"><Select allowClear options={(c?.projects??[]).filter((p:any)=>!eid||p.entityId===eid).map((p:any)=>({value:p.id,label:`${p.code} · ${p.name}`}))} onChange={()=>form.setFieldValue('siteId',null)}/></Form.Item>
 <Form.Item name="siteId" label="Site"><Select allowClear disabled={!pid} options={sites.map((s:any)=>({value:s.id,label:`${s.code} · ${s.name}`}))}/></Form.Item>
 <Form.Item name="minExperience" label="Minimum experience (years)"><InputNumber min={0} max={50} className="full-width"/></Form.Item><Form.Item name="budgetCtc" label="Budget CTC (annual ₹)"><InputNumber min={0} className="full-width"/></Form.Item>
 <Form.Item name="requiredBy" label="Needed by"><Input type="date"/></Form.Item></div>
 <Form.Item name="qualification" label="Qualification"><Input maxLength={300} placeholder="B.E. Civil; PSC / segmental bridge experience"/></Form.Item>
 <Form.Item name="skills" label="Required skills (for resume match)"><Input maxLength={500} placeholder="PSC girders, segment launching, MIDAS"/></Form.Item>
 <Form.Item name="justification" label="Justification"><Input.TextArea rows={2} maxLength={1000}/></Form.Item>
 <Form.Item name="websiteText" label="About the job (for the website, optional)" extra="Start a line with - for a point. End a short line with : for a heading."><Input.TextArea rows={6} maxLength={3000} placeholder={"The work in one or two lines.\nWhat you will do:\n- Cable erection and deck fixing\n- Daily site records\nWe offer:\n- Stay at site"}/></Form.Item>
 <Space><Button type="primary" htmlType="submit" loading={busy}>Save draft</Button><Button onClick={()=>nav(-1)}>Cancel</Button></Space></Form></Card></Space>;
}

export function VacancyDetail(){
 const {id}=useParams(),nav=useNavigate(),r=useQuery({queryKey:['vacancy',id],queryFn:()=>api(`/vacancies/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 if(!d)return <Loading r={r} what="vacancy"/>;
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${d.title}`} sub={`${d.designation} · ${dept(d.department)} · ${d.projectCode??'Head office'} · ${d.filled}/${d.positions} filled`} crumbs={[CRUMB,{label:'Recruitment',to:'/hr/recruitment'},{label:d.documentNo}]}
  actions={<Space wrap>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/hr/vacancies/${id}/edit`)}>Edit draft</Button>}{d.canAddCandidate&&<Button icon={<UserAddOutlined/>} onClick={()=>nav(`/hr/candidates/new?vacancy=${id}`)}>Add candidate</Button>}<Actions path={`/vacancies/${id}`} record={d} cfg={{submit:{label:'Send to HR'},approve:{label:'Approve & open'},reopen:{note:'optional'},publish:{label:'Show on website',note:'none',hint:'Applicants will see this vacancy on the Careers page. Budget and justification stay hidden.'},unpublish:{label:'Remove from website',note:'none'}}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Requisition'},{key:'in_review',label:'HR approval'},{key:'open',label:'Open'},{key:'filled',label:'Filled / closed'}]} status={d.status==='closed'?'filled':d.status==='on_hold'?'open':d.status}/>
 <Card className="card"><Descriptions bordered size="small" column={{xs:1,md:2}} items={[{label:'Grade',children:d.grade||'—'},{label:'Employment',children:label(d.employmentType)},{label:'Experience',children:`${d.minExperience}+ years`},{label:'Budget CTC',children:inr(d.budgetCtc)},{label:'Needed by',children:day(d.requiredBy)},{label:'Qualification',children:d.qualification||'—'},{label:'Justification',children:d.justification||'—'},{label:'Website',children:d.onWebsite&&d.status==='open'?'Shown on the Careers page':'Not shown'},...(d.websiteText?[{label:'About the job',children:<span style={{whiteSpace:'pre-line'}}>{d.websiteText}</span>}]:[])]}/></Card>
 <ScreeningCard v={d}/>
 <Tabs items={[{key:'c',label:`Candidates (${d.candidates.length})`,children:<Card className="card"><Table rowKey="id" size="small" pagination={false} dataSource={d.candidates} locale={{emptyText:<Empty description="No candidates yet"/>}} columns={[{title:'Candidate',render:(_:any,c:any)=><Link to={`/hr/candidates/${c.id}`}>{c.documentNo} · {c.name}</Link>},{title:'Experience',dataIndex:'experienceYears',render:(v:string)=>`${v} yrs`},{title:'Match',dataIndex:'matchScore',defaultSortOrder:'descend',sorter:(a:any,b:any)=>(a.matchScore??-1)-(b.matchScore??-1),render:(v:any)=><MatchPill n={v} min={d.matchMin}/>},{title:'Stage',dataIndex:'stage',render:tag}]}/></Card>},
  {key:'a',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/></Space>;
}

export function CandidateForm(){
 const {id}=useParams(),[sp]=useSearchParams(),{entity}=useCtx(),[form]=Form.useForm(),nav=useNavigate(),ch=useQuery({queryKey:['candidate-choices'],queryFn:()=>api('/candidates/choices')}),c=ch.data;
 const r=useQuery({queryKey:['candidate',id],queryFn:()=>api(`/candidates/${id}`),enabled:!!id});
 const {save,busy,error}=useSave('/candidates','/hr/candidates',id,r.data?.version),[dup,setDup]=useState(false);
 const money=['currentCtc','expectedCtc','offerCtc','offerBasic'];
 useEffect(()=>{if(r.data)form.setFieldsValue({...r.data,vacancyId:r.data.vacancy?.id??null,experienceYears:Number(r.data.experienceYears),...Object.fromEntries(money.map(k=>[k,r.data[k]?Number(r.data[k]):null]))});},[r.data,form]);
 useEffect(()=>{if(!id&&c){if(sp.get('vacancy'))form.setFieldValue('vacancyId',sp.get('vacancy'));else if(!form.getFieldValue('entityId'))form.setFieldValue('entityId',((c.entities??[]).find((x:any)=>x.id===entity?.id)??c.entities?.[0])?.id);}},[id,c,sp,entity?.id,form]);
 useEffect(()=>{setDup(/DUPLICATE|already exists/i.test(error));},[error]);
 const vac=Form.useWatch('vacancyId',form),offer=id&&['interview','offer'].includes(r.data?.stage);
 const submit=(v:any)=>{const b=nullify(strs({...v},[...money,'experienceYears']),[...money,'vacancyId','noticeDays','joiningDate']);if(id){delete b.entityId;delete b.allowDuplicate;}else if(b.vacancyId)delete b.entityId;save(b);};
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Edit ${r.data?.documentNo??''}`:'Add candidate'} sub="Duplicates are checked on email and mobile against earlier candidates and current employees." crumbs={[CRUMB,{label:'Recruitment',to:'/hr/recruitment?tab=candidates'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={submit} initialValues={{source:'portal',experienceYears:0,allowDuplicate:false}}>
 <Card size="small" title="Profile" className="nested-card"><div className="wo-form-grid">
 {!id&&<Form.Item name="vacancyId" label="Vacancy"><Select allowClear showSearch optionFilterProp="label" options={(c?.vacancies??[]).map((v:any)=>({value:v.id,label:`${v.documentNo} · ${v.title}`}))}/></Form.Item>}
 {!id&&!vac&&<Form.Item name="entityId" label="Company" rules={[{required:true}]}><Select options={(c?.entities??[]).map((e:any)=>({value:e.id,label:e.name}))}/></Form.Item>}
 <Form.Item name="firstName" label="First name" rules={[{required:true}]}><Input maxLength={80}/></Form.Item><Form.Item name="lastName" label="Last name"><Input maxLength={80}/></Form.Item>
 <Form.Item name="email" label="Email"><Input type="email"/></Form.Item><Form.Item name="mobile" label="Mobile"><Input maxLength={10} inputMode="numeric"/></Form.Item>
 <Form.Item name="source" label="Source"><Select options={opt(c?.sources)}/></Form.Item><Form.Item name="experienceYears" label="Experience (years)"><InputNumber min={0} max={60} step={0.5} className="full-width"/></Form.Item>
 <Form.Item name="currentCompany" label="Current company"><Input maxLength={160}/></Form.Item><Form.Item name="currentDesignation" label="Current designation"><Input maxLength={120}/></Form.Item>
 <Form.Item name="currentCtc" label="Current CTC (₹)"><InputNumber min={0} className="full-width"/></Form.Item><Form.Item name="expectedCtc" label="Expected CTC (₹)"><InputNumber min={0} className="full-width"/></Form.Item>
 <Form.Item name="noticeDays" label="Notice period (days)"><InputNumber min={0} max={365} className="full-width"/></Form.Item>
 {dup&&!id&&<Form.Item name="allowDuplicate" label="Save anyway as a linked duplicate" valuePropName="checked"><Switch/></Form.Item>}</div>
 <Form.Item name="qualification" label="Qualification"><Input maxLength={300}/></Form.Item><Form.Item name="skills" label="Key skills"><Input maxLength={500} placeholder="PSC girders, segment launching, MIDAS, Primavera"/></Form.Item>
 <Form.Item name="notes" label="Notes"><Input.TextArea rows={2} maxLength={1000}/></Form.Item></Card>
 {offer&&<Card size="small" title="Offer (needs HR approval)" className="nested-card"><div className="wo-form-grid">
 <Form.Item name="offerDesignation" label="Offered designation"><Input maxLength={120}/></Form.Item><Form.Item name="offerGrade" label="Grade"><Select allowClear options={opt(c?.grades)}/></Form.Item>
 <Form.Item name="offerCtc" label="Offered CTC (annual ₹)"><InputNumber min={0} className="full-width"/></Form.Item><Form.Item name="offerBasic" label="Basic (monthly ₹)"><InputNumber min={0} className="full-width"/></Form.Item>
 <Form.Item name="joiningDate" label="Proposed joining date"><Input type="date"/></Form.Item></div></Card>}
 <Space><Button type="primary" htmlType="submit" loading={busy}>Save</Button><Button onClick={()=>nav(-1)}>Cancel</Button></Space></Form></Card></Space>;
}

export function CandidateImport(){
 const nav=useNavigate(),ch=useQuery({queryKey:['candidate-choices'],queryFn:()=>api('/candidates/choices')}),{entity}=useCtx();
 const [vacancyId,setVacancyId]=useState<string>(),[text,setText]=useState(''),[res,setRes]=useState<any>(),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const run=async()=>{setBusy(true);setError('');try{setRes(await api('/candidates/import',{method:'POST',body:{csv:text,vacancyId,entityId:vacancyId?undefined:entity?.id??ch.data?.entities?.[0]?.id}}));}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const file=(f:File)=>{f.text().then(setText);return false;};
 return <Space direction="vertical" className="full-width"><PageHeader title="Import resumes (CSV)" sub="Columns: First name, Last name, Email, Mobile, Current company, Current designation, Experience (years), Qualification, Skills, Notice (days), Source. Duplicates (same email / mobile, in the file or already in the database) are reported and not created." crumbs={[CRUMB,{label:'Recruitment',to:'/hr/recruitment?tab=candidates'}]}/>
 {error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Space direction="vertical" className="full-width"><Select aria-label="Vacancy" allowClear placeholder="Vacancy (optional)" className="full-width" value={vacancyId} onChange={setVacancyId} options={(ch.data?.vacancies??[]).map((v:any)=>({value:v.id,label:`${v.documentNo} · ${v.title}`}))}/>
 <input type="file" accept=".csv,text/csv" aria-label="CSV file" onChange={e=>e.target.files?.[0]&&file(e.target.files[0])}/>
 <Input.TextArea aria-label="CSV text" rows={8} value={text} onChange={e=>setText(e.target.value)} placeholder={'First name,Last name,Email,Mobile,Experience (years)\nAnita,Rao,anita@example.com,9811122233,6'}/>
 <Space><Button type="primary" disabled={!text.trim()} loading={busy} onClick={run}>Import</Button><Button onClick={()=>nav('/hr/recruitment?tab=candidates')}>Back</Button></Space>
 {res&&<Alert type={res.errors.length||res.duplicates.length?'warning':'success'} showIcon message={`${res.created.length} created · ${res.duplicates.length} duplicates skipped · ${res.errors.length} errors`}
  description={<>{res.duplicates.map((d:any)=><div key={`d${d.row}`}>Row {d.row} ({d.name}): {d.reason}</div>)}{res.errors.map((d:any)=><div key={`e${d.row}`}>Row {d.row}: {d.error}</div>)}</>}/>}</Space></Card></Space>;
}

export function CandidateDetail(){
 const {id}=useParams(),nav=useNavigate(),qc=useQueryClient(),{message}=App.useApp(),[stage,setStage]=useState<string>(),[note,setNote]=useState(''),[mailIt,setMailIt]=useState(true);
 const r=useQuery({queryKey:['candidate',id],queryFn:()=>api(`/candidates/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 if(!d)return <Loading r={r} what="candidate"/>;
 const move=async()=>{try{await api(`/candidates/${id}/stage`,{method:'POST',body:{expectedVersion:d.version,stage,note,email:mailIt}});setStage(undefined);setNote('');qc.invalidateQueries();message.success('Stage updated');}catch(e){message.error(errorText(e));}};
 const convert=async()=>{try{const x=await api(`/candidates/${id}/convert`,{method:'POST',body:{}});qc.invalidateQueries();message.success(x.created?'Employee draft created':'Already converted — opening the employee');nav(`/hr/employees/${x.employee.id}`);}catch(e){message.error(errorText(e));}};
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${d.name}`} sub={`${d.currentDesignation||'Candidate'}${d.currentCompany?` · ${d.currentCompany}`:''} · ${d.experienceYears} yrs${d.vacancy?` · for ${d.vacancy.title}`:''}`} crumbs={[CRUMB,{label:'Recruitment',to:'/hr/recruitment?tab=candidates'},{label:d.documentNo}]}
  actions={<Space wrap>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/hr/candidates/${id}/edit`)}>{['interview','offer'].includes(d.stage)?'Edit / offer terms':'Edit'}</Button>}
  {(d.nextStages??[]).map((s:string)=><Button key={s} danger={['rejected','withdrawn'].includes(s)} onClick={()=>setStage(s)}>{s==='screening'?'Shortlist':s==='offer_accepted'?'Offer accepted':s==='joined'?'Mark joined':s==='rejected'?'Reject':s==='withdrawn'?'Withdraw':label(s)}</Button>)}
  {d.canManage&&d.offerCtc&&<PrintButton to={`/print/offer-letter/${id}`} label="Offer letter PDF"/>}{d.canConvert&&<Button type="primary" icon={<UserAddOutlined/>} onClick={convert}>Create employee</Button>}{d.employee&&<Button onClick={()=>nav(`/hr/employees/${d.employee.id}`)}>Employee {d.employee.code}</Button>}
  <Actions path={`/candidates/${id}`} record={d} cfg={{submit:{label:'Send offer for approval'},approve:{label:'Approve offer'}}}/></Space>}/>
 <DocSteps steps={[{key:'applied',label:'Applied'},{key:'screening',label:'Shortlisted'},{key:'interview',label:'Interviews'},{key:'offer',label:'Offer'},{key:'offer_accepted',label:'Accepted'},{key:'bgv',label:'Documents'},{key:'joined',label:'Joined'}]} status={['rejected','withdrawn'].includes(d.stage)?'rejected':d.stage==='offer_accepted'&&d.bgvStatus?'bgv':d.stage}/>
 {d.duplicateOf&&<Alert type="warning" showIcon message={<>Linked duplicate of <Link to={`/hr/candidates/${d.duplicateOf.id}`}>{d.duplicateOf.documentNo} · {d.duplicateOf.name}</Link></>}/>}
 {['rejected','withdrawn'].includes(d.stage)&&<Alert type="error" showIcon message={label(d.stage)} description={d.rejectedReason}/>}
 {d.status==='in_review'&&<Alert type="info" showIcon message="Offer is awaiting HR approval"/>}
 <Card className="card"><Descriptions bordered size="small" column={{xs:1,md:2}} items={[{label:'Email',children:d.email||'—'},{label:'Mobile',children:d.mobile||'—'},{label:'Source',children:label(d.source)},{label:'Notice',children:d.noticeDays!=null?`${d.noticeDays} days`:'—'},{label:'Qualification',children:d.qualification||'—'},{label:'Skills',children:d.skills||'—'},...(d.appliedFor?[{label:'Applied for',children:d.appliedFor}]:[]),...(d.notes?[{label:'Notes',children:d.notes}]:[]),
  ...(d.canManage?[{label:'Current / expected CTC',children:`${inr(d.currentCtc)} / ${inr(d.expectedCtc)}`},{label:'Offer',children:d.offerCtc?`${d.offerDesignation} · ${d.offerGrade||''} · ${inr(d.offerCtc)} CTC · basic ${inr(d.offerBasic)} · joining ${day(d.joiningDate)}`:'Not set'}]:[])]}/></Card>
 <MatchCard d={d}/>
 {['offer','offer_accepted','joined','withdrawn'].includes(d.stage)||d.status==='in_review'?<LettersPanel d={d}/>:null}
 <Tabs items={[{key:'r',label:`Interviews (${d.rounds.length})`,children:<RoundsPanel d={d}/>},
  ...(d.canManage&&(d.bgvItems?.length||d.stage==='offer_accepted')?[{key:'b',label:`Background check${d.bgvItems?.length?` (${d.bgvItems.filter((i:any)=>i.status==='verified').length}/${d.bgvItems.length})`:''}`,children:<BgvPanel d={d}/>}]:[]),
  {key:'f',label:'Resume & offer letter',children:<RecordAttachments record={d.id} entity={d.entityId} ownerType="hr.candidate" editable={d.canEdit} basePath={`/hr/candidates/${id}`} backLabel="Back to candidate" title="Resume, certificates, signed offer letter"/>},
  {key:'a',label:'Offer approval',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/>
 <Modal open={!!stage} title={stage==='screening'?'Shortlist candidate':label(stage)} onCancel={()=>setStage(undefined)} onOk={move} okButtonProps={{disabled:['rejected','withdrawn'].includes(stage??'')&&!note.trim()}}>
  {stage==='joined'&&!d.joiningDate&&<Alert type="warning" showIcon message="Set the joining date in the offer first" style={{marginBottom:12}}/>}<Input.TextArea aria-label="Note" rows={3} value={note} onChange={e=>setNote(e.target.value)} placeholder={['rejected','withdrawn'].includes(stage??'')?'Reason (required, not shown to the candidate)':'Note (optional)'}/>
  {(stage==='screening'||(stage==='rejected'&&['applied','screening','interview'].includes(d.stage)))&&<Checkbox className="mt-8" checked={mailIt} onChange={e=>setMailIt(e.target.checked)}>{stage==='screening'?'Mail the candidate that they are shortlisted':'Send the candidate a polite regret mail'}{d.email?` (${d.email})`:' — no email on record'}</Checkbox>}</Modal></Space>;
}

// shared with Time.tsx (HR-10 / 11 / 13)
export {CRUMB,label,inr,day,dt,TODAY,tag,opt,nullify,qsOf,Loading,useExport,DocCell,Actions,useSave,empOptions,Register};

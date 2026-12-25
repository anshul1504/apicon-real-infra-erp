import {useEffect,useMemo,useState} from 'react';
import type {ReactNode} from 'react';
import dayjs from 'dayjs';
import { Alert, App, Button, Card, Descriptions, Empty, Form, Input, InputNumber, Modal, Radio, Select, Space, Switch, Tabs, Tag, Tooltip } from 'antd';
import { Table } from '../../components/DataTable';
import {DownloadOutlined,EditOutlined,PlusOutlined,SendOutlined,ToolOutlined,CalendarOutlined,WarningOutlined,FireOutlined,DashboardOutlined,FileDoneOutlined,ScheduleOutlined,SettingOutlined} from '@ant-design/icons';
import {Link,useNavigate,useParams,useSearchParams} from 'react-router-dom';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {api,errorText,newKey} from '../../lib/api';
import {useCtx,useRecordContext} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import DocSteps from '../../components/DocSteps';
import RegisterOverview,{RegisterToolbar,titleStatus} from '../../components/RegisterOverview';
import RecordAttachments from '../../components/RecordAttachments';
import {downloadCsv,ApprovalHistory} from '../contracts/WorkOrders';
import PrintDoc,{PrintButton,PrintState,approverOf} from '../../components/PrintDoc';

const CRUMB={label:'Plant & Machinery'};
const label=(v?:string)=>titleStatus(v??'');
const inr=(v:any,d=2)=>v===null||v===undefined||v===''?'—':`₹${Number(v).toLocaleString('en-IN',{minimumFractionDigits:d,maximumFractionDigits:d})}`;
const day=(v:any)=>v?dayjs(v).format('DD MMM YYYY'):'—';
const dt=(v:any)=>v?dayjs(v).format('DD MMM YYYY, HH:mm'):'—';
const TODAY=()=>dayjs().format('YYYY-MM-DD');
const local=(v:any)=>v?dayjs(v).format('YYYY-MM-DDTHH:mm'):'';
const iso=(v:any)=>v?dayjs(v).format():null;
const num=(v:any,u?:string)=>v===null||v===undefined||v===''?'—':`${Number(v).toLocaleString('en-IN')}${u?` ${u}`:''}`;
const unit=(u?:string)=>u==='km'?'km':'h';
const GREEN=['approved','active','available','confirmed','posted','closed','dispatched'],AMBER=['in_review','returned','draft','open','in_progress','completed','maintenance'],RED=['rejected','cancelled','breakdown','retired'];
const tag=(v:string)=><Tag color={GREEN.includes(v)?'green':AMBER.includes(v)?'gold':RED.includes(v)?'red':v==='superseded'||v==='inactive'?'default':'blue'}>{label(v)}</Tag>;
const AVAIL:Record<string,[string,string]>={available:['green','Available'],dispatched:['blue','Dispatched'],breakdown:['red','Breakdown'],maintenance:['orange','Under repair'],inactive:['default','Not active'],retired:['default','Retired']};
const avail=(v:string)=><Tag color={AVAIL[v]?.[0]}>{AVAIL[v]?.[1]??label(v)}</Tag>;
const FLAG:Record<string,[string,string]>={load_test_expired:['red','Load test expired'],load_test_due:['gold','Load test due'],fitness_expired:['red','Fitness expired'],fitness_due:['gold','Fitness due'],
 insurance_expired:['red','Insurance expired'],insurance_due:['gold','Insurance due'],rental_expired:['red','Hire expired'],rental_expiring:['gold','Hire expiring'],service_overdue:['red','Service overdue'],
 service_due:['gold','Service due'],no_spec:['default','No spec'],breakdown:['red','Breakdown'],maintenance:['orange','Under repair'],high_consumption:['red','High fuel use'],low_consumption:['gold','Low fuel use'],
 fuel_without_work:['red','Fuel without work'],no_norm:['default','No fuel norm'],meter_reset:['gold','After meter reset']};
const flags=(f:string[]=[],ok='OK')=>f.length?<Space size={4} wrap>{f.map(x=><Tag key={x} color={FLAG[x]?.[0]}>{FLAG[x]?.[1]??label(x)}</Tag>)}</Space>:<Tag color="green">{ok}</Tag>;
const opt=(xs:string[],m?:Record<string,string>)=>xs.map(v=>({value:v,label:m?.[v]??label(v)}));
const nullify=(o:any,keys:string[])=>{for(const k of keys)if(o[k]===''||o[k]===undefined)o[k]=null;return o;};
const strs=(o:any,keys:string[])=>{for(const k of keys)if(o[k]!==null&&o[k]!==undefined&&o[k]!=='')o[k]=String(o[k]);return o;};
const OWN:Record<string,string>={owned:'Owned (asset register)',rented:'Rented / hired'};
const BASIS:Record<string,string>={hour:'per hour',day:'per day',month:'per month',trip:'per trip'};
const READY:Record<string,string>={fit:'Fit for service',fit_restricted:'Fit with restriction',not_fit:'Not fit'};
const RESET:Record<string,string>={meter_replaced:'Meter replaced',rollover:'Meter rollover',correction:'Reading correction'};
const JOB:Record<string,string>={operation:'Operation at site',hire_out:'Hire-out / support',shifting:'Shifting / mobilisation',standby:'Standby'};

function Loading({r,what}:{r:any;what:string}){return <Alert type={r.error?'error':'info'} message={r.error?errorText(r.error):`Loading ${what}…`}/>;}
function useExport(){const {message}=App.useApp();return (path:string,name:string)=>downloadCsv(path,name).catch(e=>message.error(errorText(e)));}
function MachineCell({m}:{m:any}){return m?<div className="vd-name"><Link to={`/plant/machines/${m.id}`}>{m.code}</Link><b>{m.name}</b><small>{label(m.category)}</small></div>:<>—</>;}
function DocCell({to,d,sub}:{to:string;d:any;sub?:ReactNode}){return <div className="vd-name"><Link to={to}>{d.documentNo}</Link>{sub&&<small>{sub}</small>}</div>;}
const qsOf=(o:Record<string,any>)=>new URLSearchParams(Object.entries(o).filter(([,v])=>v!==undefined&&v!==''&&v!==null&&v!==false) as [string,string][]).toString();

/** Generic action buttons + modal. Each action may ask for extra fields (meter, dates, readiness, quantities…). */
type Field={name:string;label:string;type?:'text'|'area'|'number'|'datetime'|'date'|'select';required?:boolean;options?:{value:string;label:string}[];extra?:string;initial?:any};
type ActCfg={label?:string;primary?:boolean;danger?:boolean;fields?:Field[];note?:'required'|'optional'|'none';hint?:ReactNode};
function Actions({path,record,cfg={},only}:{path:string;record:any;cfg?:Record<string,ActCfg>;only?:string[]}){
 const qc=useQueryClient(),{message}=App.useApp(),[form]=Form.useForm(),[act,setAct]=useState<string>(),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const DEF:Record<string,ActCfg>={submit:{primary:true},approve:{primary:true},return:{note:'required'},reject:{danger:true,note:'required'},cancel:{danger:true,note:'required'}};
 const c=(a:string):ActCfg=>({...DEF[a],...cfg[a]});
 const list=(record.permittedTransitions??[]).filter((a:string)=>!only||only.includes(a));
 const open=(a:string)=>{setAct(a);setError('');form.resetFields();form.setFieldsValue(Object.fromEntries((c(a).fields??[]).filter(f=>f.initial!==undefined).map(f=>[f.name,f.initial])));};
 const run=async(v:any)=>{setBusy(true);setError('');try{const body:any={expectedVersion:record.version,action:act,note:v.note??''};
  for(const f of c(act!).fields??[]){let x=v[f.name];if(x===undefined||x==='')continue;if(f.type==='datetime')x=iso(x);if(f.type==='number')x=String(x);body[f.name]=x;}
  await api(`${path}/transitions`,{method:'POST',body});await qc.invalidateQueries();setAct(undefined);message.success(`${c(act!).label??label(act)} recorded`);}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const cur=act?c(act):undefined;
 return <>{list.map((a:string)=>{const k=c(a);return <Button key={a} icon={a==='submit'?<SendOutlined/>:undefined} type={k.primary?'primary':'default'} danger={k.danger} onClick={()=>open(a)}>{k.label??label(a)}</Button>;})}
 <Modal open={!!act} title={cur?.label??label(act)} onCancel={()=>setAct(undefined)} footer={null} destroyOnHidden>{error&&<Alert type="error" showIcon message={error} style={{marginBottom:12}}/>}{cur?.hint&&<Alert type="info" showIcon message={cur.hint} style={{marginBottom:12}}/>}
 <Form form={form} layout="vertical" onFinish={run}>{(cur?.fields??[]).map(f=><Form.Item key={f.name} name={f.name} label={f.label} extra={f.extra} rules={f.required?[{required:true,message:`${f.label} is required`}]:[]}>
  {f.type==='area'?<Input.TextArea rows={3}/>:f.type==='number'?<InputNumber min={0} className="full-width"/>:f.type==='datetime'?<Input type="datetime-local"/>:f.type==='date'?<Input type="date"/>:f.type==='select'?<Select showSearch optionFilterProp="label" options={f.options}/>:<Input/>}</Form.Item>)}
 {cur?.note!=='none'&&<Form.Item name="note" label="Note / reason" rules={cur?.note==='required'?[{required:true,message:'Record the reason'}]:[]}><Input.TextArea rows={3} maxLength={4000}/></Form.Item>}
 <Button type="primary" htmlType="submit" loading={busy}>Confirm</Button></Form></Modal></>;
}

function useSave(base:string,detail:string,id?:string,version?:number){
 const nav=useNavigate(),[key]=useState(newKey),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const save=async(body:any)=>{setBusy(true);setError('');try{const d=await api(id?`${base}/${id}`:base,{method:id?'PATCH':'POST',body:id?{...body,expectedVersion:version}:body,idempotencyKey:id?undefined:key});nav(`${detail}/${d.id}`);}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 return {save,busy,error};
}
function machineOptions(ms:any[]=[]){return ms.map((m:any)=>({value:m.id,label:`${m.code} · ${m.name}`}));}

// ---- MC-01 / MC-03 machine register -------------------------------------------------------------------------------------
export function Machines({mode='all'}:{mode?:'all'|'types'|'heavy'}){
 const {entity}=useCtx(),nav=useNavigate(),exp=useExport(),[search,setSearch]=useState(''),[availability,setAvailability]=useState<string>(),[category,setCategory]=useState<string>(),[status,setStatus]=useState<string>(),[flag,setFlag]=useState<string>();
 const [ownership,setOwnership]=useState<string|undefined>(mode==='types'?'rented':undefined),[tab,setTab]=useState('all');
 const qs=qsOf({entity:entity?.id,availability,category,status,search,flag,ownership,heavyLift:mode==='heavy'?1:undefined});
 const r=useQuery({queryKey:['machines',qs],queryFn:()=>api(`/machines?${qs}`)}),rows=r.data?.items??[],sm=r.data?.summary;
 const due=useQuery({queryKey:['machines-due',entity?.id],queryFn:()=>api(`/machines/due?${qsOf({entity:entity?.id})}`),enabled:tab==='due'});
 const ch=useQuery({queryKey:['machine-choices'],queryFn:()=>api('/machines/choices')});
 const title=mode==='types'?'Rent / owned machines':mode==='heavy'?'Cranes, launchers & piling rigs':'Machine master';
 const sub=mode==='types'?'Owned machines keep one identity with the asset register; hired machines carry vendor, agreement window and rate — bookings outside the window need PM-approved exception.':
  mode==='heavy'?'Heavy-lift and foundation equipment with load-test (competent person / third party) and RTO fitness validity — expired certificates block booking and dispatch.':
  'Fleet register: ownership / hire evidence, deployment, meter, certificates, service plan and live availability.';
 const certCols=[{title:'Load test',render:(_:any,m:any)=>m.loadTestRequired?<div className="vd-name"><span>{day(m.loadTestValidTo)}</span><small>{m.loadTestCert||'no cert no.'}</small></div>:'—'},{title:'Fitness',render:(_:any,m:any)=>m.fitnessRequired?day(m.fitnessValidTo):'—'},{title:'Insurance',dataIndex:'insuranceValidTo',render:day}];
 const hireCols=[{title:'Ownership',render:(_:any,m:any)=>m.ownership==='owned'?<div className="vd-name"><span>Owned</span><small>{m.asset?<Link to={`/assets/register/${m.asset.id}`}>{m.asset.tag}</Link>:'—'}</small></div>:<div className="vd-name"><span>{m.vendor?.name}</span><small>{m.agreementRef} · to {day(m.rentalTo)}</small></div>},{title:'Rate',render:(_:any,m:any)=>m.ownership==='rented'?`${inr(m.rentalRate,0)} ${BASIS[m.rateBasis]}`:Number(m.costRate)?`${inr(m.costRate,0)} ${BASIS[m.rateBasis]}`:'—'}];
 const cols:any[]=[{title:'Machine',render:(_:any,m:any)=><MachineCell m={m}/>},...(mode==='heavy'?certCols:hireCols),{title:'Deployed at',render:(_:any,m:any)=><div className="vd-name"><span>{m.projectCode}{m.site?` · ${m.site}`:''}</span><small>{m.deployment?`${m.deployment.documentNo} · ${m.deployment.activity}`:''}</small></div>},
  {title:'Meter',render:(_:any,m:any)=><div className="vd-name"><span>{num(m.currentMeter,unit(m.meterUnit))}</span><small>{m.service?.nextMeter?`service at ${num(m.service.nextMeter)}`:m.service?.nextOn?`service ${day(m.service.nextOn)}`:''}</small></div>},
  {title:'Availability',dataIndex:'availability',render:avail},{title:'Flags',dataIndex:'flags',render:(f:string[])=>flags(f)},{title:'State',dataIndex:'status',render:tag}];
 return <Space direction="vertical" className="full-width"><PageHeader title={title} sub={sub} crumbs={[CRUMB,{label:title}]} actions={ch.data?.canCreate&&<Button type="primary" icon={<PlusOutlined/>} onClick={()=>nav(`/plant/machines/new${mode==='types'?'?ownership=rented':''}`)}>Register machine</Button>}/>
 {r.error&&<Alert type="error" message={errorText(r.error)}/>}
 <RegisterOverview loading={r.isLoading} metrics={[{label:'Active machines',value:sm?.count??0,hint:`${sm?.owned??0} owned · ${sm?.rented??0} hired`},{label:'Available',value:sm?.availability?.available??0,tone:'green',hint:`${sm?.availability?.dispatched??0} dispatched now`},{label:'Breakdown / repair',value:(sm?.availability?.breakdown??0)+(sm?.availability?.maintenance??0),tone:'amber',hint:'Excluded from dispatch'},{label:'Expired / overdue',value:sm?.flagged??0,tone:'amber',hint:`${sm?.heavyLift??0} heavy-lift machines`}]}/>
 <Card className="card register-card"><Tabs activeKey={tab} onChange={setTab} items={[{key:'all',label:'Register'},{key:'due',label:'Due: certificates / hire / service'}]}/>
 {tab==='all'?<><RegisterToolbar title={title} count={rows.length} text={search} onSearch={setSearch} onRefresh={()=>r.refetch()} loading={r.isFetching} actions={<Button icon={<DownloadOutlined/>} onClick={()=>exp(`/machines/export?${qs}`,'machine-register.csv')}>Export CSV</Button>}><div className="register-filters">
 {mode!=='heavy'&&<Select aria-label="Ownership" allowClear placeholder="Owned + hired" value={ownership} onChange={setOwnership} options={opt(['owned','rented'],OWN)}/>}
 <Select aria-label="Availability" allowClear placeholder="Any availability" value={availability} onChange={setAvailability} options={Object.entries(AVAIL).map(([k,v])=>({value:k,label:v[1]}))}/>
 <Select aria-label="Category" allowClear placeholder="All categories" value={category} onChange={setCategory} options={(ch.data?.categories??[]).filter((c:any)=>mode!=='heavy'||c.heavyLift).map((c:any)=>({value:c.value,label:c.label}))} popupMatchSelectWidth={false}/>
 <Select aria-label="Status" allowClear placeholder="Live records" value={status} onChange={setStatus} options={opt(['draft','in_review','returned','active','retired'])}/>
 <Select aria-label="Flag" allowClear placeholder="Any flag" value={flag} onChange={setFlag} options={[{value:'load_test',label:'Load test'},{value:'fitness',label:'Fitness'},{value:'insurance',label:'Insurance'},{value:'rental',label:'Hire validity'},{value:'service',label:'Service'}]}/></div></RegisterToolbar>
 <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" dataSource={rows} loading={r.isLoading} scroll={{x:1150}} columns={cols}/></>:
 <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" dataSource={due.data?.items??[]} loading={due.isLoading} scroll={{x:900}} locale={{emptyText:<Empty description="Nothing due in the next 30 days"/>}} columns={[{title:'Machine',render:(_:any,m:any)=><MachineCell m={m}/>},...certCols,{title:'Hire to',render:(_:any,m:any)=>m.ownership==='rented'?day(m.rentalTo):'—'},{title:'Service',render:(_:any,m:any)=>m.service?.state==='ok'?'—':<span>{label(m.service.state)} ({m.service.basis.join(' + ')})</span>},{title:'Flags',dataIndex:'flags',render:(f:string[])=>flags(f)}]}/>}</Card></Space>;
}

export function MachineForm(){
 const {id}=useParams(),[sp]=useSearchParams(),{entity,project,site}=useCtx(),[form]=Form.useForm(),nav=useNavigate();
 const ch=useQuery({queryKey:['machine-choices'],queryFn:()=>api('/machines/choices')}),c=ch.data;
 const r=useQuery({queryKey:['machine',id],queryFn:()=>api(`/machines/${id}`),enabled:!!id});useRecordContext(id,r.data?.projectId,undefined,r.data?.entityId);
 const {save,busy,error}=useSave('/machines','/plant/machines',id,r.data?.version);
 const ownership=Form.useWatch('ownership',form),category=Form.useWatch('category',form),pid=Form.useWatch('projectId',form),eid=Form.useWatch('entityId',form);
 const cat=(c?.categories??[]).find((x:any)=>x.value===category);
 useEffect(()=>{if(r.data){const d=r.data;form.setFieldsValue({...d,assetId:d.asset?.id??null,vendorId:d.vendor?.id??null,custodianId:d.custodian?.id??null,currentMeter:Number(d.currentMeter),rentalRate:d.rentalRate?Number(d.rentalRate):null,costRate:Number(d.costRate),lastServiceMeter:d.lastServiceMeter?Number(d.lastServiceMeter):null});}},[r.data,form]);
 useEffect(()=>{if(!id&&c&&!form.getFieldValue('entityId')){const e=(c.entities??[]).find((x:any)=>x.id===entity?.id)??c.entities?.[0];if(e)form.setFieldValue('entityId',e.id);if(project&&(c.projects??[]).some((p:any)=>p.id===project.id)){form.setFieldValue('projectId',project.id);if(site)form.setFieldValue('siteId',site.id);}}},[id,c,entity?.id,project,site,form]);
 useEffect(()=>{if(!id&&cat){form.setFieldsValue({meterUnit:cat.meterUnit,...(cat.heavyLift?{loadTestRequired:true}:{}),...(cat.roadVehicle?{fitnessRequired:true}:{})});}},[id,cat,form]);
 const pickAsset=(v:string)=>{const a=(c?.assets??[]).find((x:any)=>x.id===v);if(a)form.setFieldsValue({make:form.getFieldValue('make')||a.make,modelNo:form.getFieldValue('modelNo')||a.modelNo,serialNo:form.getFieldValue('serialNo')||a.serialNo,name:form.getFieldValue('name')||a.name});};
 const submit=(v:any)=>{const b=nullify(strs({...v},['rentalRate','costRate','currentMeter','lastServiceMeter']),['assetId','vendorId','custodianId','siteId','rentalFrom','rentalTo','rentalRate','loadTestValidTo','fitnessValidTo','insuranceValidTo','serviceIntervalHours','serviceIntervalDays','lastServiceMeter','lastServiceOn','year']);if(id)delete b.entityId;save(b);};
 const sites=(c?.projects??[]).find((p:any)=>p.id===pid)?.sites??[];
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Edit ${r.data?.code??''}`:'Register machine'} sub="PM activates the machine after checking ownership (asset register) or hire evidence (agreement, vendor, validity, rate)." crumbs={[CRUMB,{label:'Machine master',to:'/plant/machines'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={submit} initialValues={{ownership:sp.get('ownership')??'owned',category:'excavator',rateBasis:'hour',meterUnit:'hours',currentMeter:0,costRate:0,loadTestRequired:false,fitnessRequired:false}}>
 <Card size="small" title="Identity & deployment" className="nested-card"><div className="wo-form-grid">
 {!id&&<Form.Item name="entityId" label="Company" rules={[{required:true}]}><Select options={(c?.entities??[]).map((e:any)=>({value:e.id,label:e.name}))}/></Form.Item>}
 <Form.Item name="code" label="Machine code" rules={[{required:true}]} extra="Unique within the company"><Input maxLength={30} style={{textTransform:'uppercase'}} placeholder="EX-01"/></Form.Item>
 <Form.Item name="name" label="Machine name" rules={[{required:true}]}><Input maxLength={160} placeholder="Tata Hitachi EX210 excavator"/></Form.Item>
 <Form.Item name="category" label="Category" rules={[{required:true}]}><Select options={(c?.categories??[]).map((x:any)=>({value:x.value,label:x.label}))} popupMatchSelectWidth={false}/></Form.Item>
 <Form.Item name="projectId" label="Home project / yard" rules={[{required:true}]}><Select options={(c?.projects??[]).filter((p:any)=>!eid||p.entityId===eid).map((p:any)=>({value:p.id,label:`${p.code} · ${p.name}`}))} onChange={()=>form.setFieldValue('siteId',null)}/></Form.Item>
 <Form.Item name="siteId" label="Site"><Select allowClear disabled={!pid} options={sites.map((s:any)=>({value:s.id,label:`${s.code} · ${s.name}`}))}/></Form.Item>
 <Form.Item name="custodianId" label="Custodian / in-charge"><Select allowClear showSearch optionFilterProp="label" options={(c?.users??[]).map((u:any)=>({value:u.id,label:u.name}))}/></Form.Item>
 <Form.Item name="make" label="Make"><Input maxLength={80}/></Form.Item><Form.Item name="modelNo" label="Model"><Input maxLength={80}/></Form.Item><Form.Item name="serialNo" label="Serial / chassis no."><Input maxLength={80}/></Form.Item>
 <Form.Item name="registrationNo" label="RTO registration no."><Input maxLength={20} style={{textTransform:'uppercase'}}/></Form.Item><Form.Item name="year" label="Year of manufacture"><InputNumber min={1960} max={dayjs().year()} className="full-width"/></Form.Item></div></Card>
 <Card size="small" title="Ownership (MC-03)" className="nested-card"><Form.Item name="ownership"><Radio.Group optionType="button" options={opt(['owned','rented'],OWN)}/></Form.Item><div className="wo-form-grid">
 {ownership==='owned'?<><Form.Item name="assetId" label="Asset (verified, not yet a machine)" rules={[{required:true}]} extra="Keeps one accounting identity"><Select showSearch optionFilterProp="label" onChange={pickAsset} options={(c?.assets??[]).filter((a:any)=>!eid||a.entityId===eid).map((a:any)=>({value:a.id,label:`${a.tag} · ${a.name}`}))}/></Form.Item>
  <Form.Item name="costRate" label="Internal charge rate (₹)" extra="Used to cost machine work orders"><InputNumber min={0} className="full-width"/></Form.Item></>:
 <><Form.Item name="vendorId" label="Hire vendor" rules={[{required:true}]}><Select showSearch optionFilterProp="label" options={(c?.vendors??[]).map((v:any)=>({value:v.id,label:v.name}))}/></Form.Item>
  <Form.Item name="agreementRef" label="Hire agreement / WO ref." rules={[{required:true}]}><Input maxLength={80}/></Form.Item>
  <Form.Item name="rentalFrom" label="Hire valid from" rules={[{required:true}]}><Input type="date"/></Form.Item><Form.Item name="rentalTo" label="Hire valid to" rules={[{required:true}]}><Input type="date"/></Form.Item>
  <Form.Item name="rentalRate" label="Hire rate (₹)" rules={[{required:true}]}><InputNumber min={1} className="full-width"/></Form.Item></>}
 <Form.Item name="rateBasis" label="Rate basis"><Select options={opt(['hour','day','month','trip'],BASIS)}/></Form.Item></div></Card>
 <Card size="small" title="Meter, certificates & service plan" className="nested-card"><div className="wo-form-grid">
 <Form.Item name="meterUnit" label="Meter unit"><Select disabled={!!id&&r.data?.status==='active'} options={[{value:'hours',label:'Hour meter (HMR)'},{value:'km',label:'Odometer (km)'}]}/></Form.Item>
 <Form.Item name="currentMeter" label="Opening meter reading"><InputNumber min={0} className="full-width"/></Form.Item>
 <Form.Item name="loadTestRequired" label="Load test required" valuePropName="checked" extra={cat?.heavyLift?'Always for heavy-lift equipment':undefined}><Switch disabled={!!cat?.heavyLift}/></Form.Item>
 <Form.Item name="loadTestCert" label="Load-test certificate no."><Input maxLength={60}/></Form.Item><Form.Item name="loadTestValidTo" label="Load test valid to"><Input type="date"/></Form.Item>
 <Form.Item name="fitnessRequired" label="RTO fitness required" valuePropName="checked"><Switch disabled={!!cat?.roadVehicle}/></Form.Item><Form.Item name="fitnessValidTo" label="Fitness valid to"><Input type="date"/></Form.Item>
 <Form.Item name="insurancePolicy" label="Insurance policy"><Input maxLength={60}/></Form.Item><Form.Item name="insuranceValidTo" label="Insurance valid to"><Input type="date"/></Form.Item>
 <Form.Item name="serviceIntervalHours" label="Service every (meter units)"><InputNumber min={1} className="full-width" placeholder="250"/></Form.Item><Form.Item name="serviceIntervalDays" label="Service every (days)"><InputNumber min={1} className="full-width" placeholder="90"/></Form.Item>
 <Form.Item name="lastServiceMeter" label="Last service at (meter)"><InputNumber min={0} className="full-width"/></Form.Item><Form.Item name="lastServiceOn" label="Last service on"><Input type="date" max={TODAY()}/></Form.Item></div>
 <Form.Item name="notes" label="Notes"><Input.TextArea rows={2} maxLength={1000}/></Form.Item></Card>
 <Space><Button type="primary" htmlType="submit" loading={busy}>Save draft</Button><Button onClick={()=>nav(id?`/plant/machines/${id}`:'/plant/machines')}>Cancel</Button></Space></Form></Card></Space>;
}

function DetailsModal({d,open,onClose}:{d:any;open:boolean;onClose:()=>void}){
 const qc=useQueryClient(),{message}=App.useApp(),[form]=Form.useForm(),[error,setError]=useState('');
 const ch=useQuery({queryKey:['machine-choices'],queryFn:()=>api('/machines/choices'),enabled:open}),c=ch.data,pid=Form.useWatch('projectId',form);
 useEffect(()=>{if(open)form.setFieldsValue({...d,custodianId:d.custodian?.id??null,costRate:Number(d.costRate),reason:''});},[open,d,form]);
 const go=async()=>{setError('');try{const v=nullify(strs(await form.validateFields(),['costRate']),['siteId','custodianId','loadTestValidTo','fitnessValidTo','insuranceValidTo','serviceIntervalHours','serviceIntervalDays']);await api(`/machines/${d.id}/details`,{method:'POST',body:{...v,expectedVersion:d.version}});await qc.invalidateQueries();message.success('Machine details updated');onClose();}catch(e:any){if(e?.errorFields)return;setError(errorText(e));}};
 const sites=(c?.projects??[]).find((p:any)=>p.id===pid)?.sites??[];
 return <Modal open={open} width={780} title={`Maintain details · ${d.code}`} onCancel={onClose} onOk={go} okText="Save">{error&&<Alert type="error" showIcon message={error} style={{marginBottom:12}}/>}<p className="muted">Ownership and hire evidence stay frozen after activation (use Renew hire for a new agreement). Changes are audited.</p>
 <Form form={form} layout="vertical"><div className="wo-form-grid">
 <Form.Item name="projectId" label="Home project / yard"><Select options={(c?.projects??[]).map((p:any)=>({value:p.id,label:p.code}))} onChange={()=>form.setFieldValue('siteId',null)}/></Form.Item>
 <Form.Item name="siteId" label="Site"><Select allowClear options={sites.map((s:any)=>({value:s.id,label:s.code}))}/></Form.Item>
 <Form.Item name="custodianId" label="Custodian / in-charge"><Select allowClear showSearch optionFilterProp="label" options={(c?.users??[]).map((u:any)=>({value:u.id,label:u.name}))}/></Form.Item>
 <Form.Item name="registrationNo" label="RTO registration no."><Input maxLength={20}/></Form.Item>
 <Form.Item name="loadTestCert" label="Load-test certificate no."><Input maxLength={60}/></Form.Item><Form.Item name="loadTestValidTo" label="Load test valid to"><Input type="date"/></Form.Item>
 <Form.Item name="fitnessValidTo" label="Fitness valid to"><Input type="date"/></Form.Item><Form.Item name="insurancePolicy" label="Insurance policy"><Input maxLength={60}/></Form.Item><Form.Item name="insuranceValidTo" label="Insurance valid to"><Input type="date"/></Form.Item>
 <Form.Item name="serviceIntervalHours" label="Service every (meter units)"><InputNumber min={1} className="full-width"/></Form.Item><Form.Item name="serviceIntervalDays" label="Service every (days)"><InputNumber min={1} className="full-width"/></Form.Item>
 <Form.Item name="costRate" label="Internal charge rate (₹)"><InputNumber min={0} className="full-width"/></Form.Item></div>
 <Form.Item name="reason" label="Reason for change"><Input maxLength={300} placeholder="Load test renewed by third-party inspector"/></Form.Item></Form></Modal>;
}

function RenewModal({d,open,onClose}:{d:any;open:boolean;onClose:()=>void}){
 const qc=useQueryClient(),{message}=App.useApp(),[form]=Form.useForm(),[error,setError]=useState('');
 useEffect(()=>{if(open)form.setFieldsValue({agreementRef:'',rentalTo:'',rentalRate:Number(d.rentalRate),rateBasis:d.rateBasis,note:''});},[open,d,form]);
 const go=async()=>{setError('');try{const v=strs(await form.validateFields(),['rentalRate']);await api(`/machines/${d.id}/renew`,{method:'POST',body:{...v,expectedVersion:d.version}});await qc.invalidateQueries();message.success('Hire agreement renewed');onClose();}catch(e:any){if(e?.errorFields)return;setError(errorText(e));}};
 return <Modal open={open} title={`Renew hire · ${d.code}`} onCancel={onClose} onOk={go} okText="Renew">{error&&<Alert type="error" showIcon message={error} style={{marginBottom:12}}/>}<p className="muted">Current agreement {d.agreementRef} valid to {day(d.rentalTo)}. The earlier agreement stays in the hire history.</p>
 <Form form={form} layout="vertical"><Form.Item name="agreementRef" label="Renewal agreement / WO ref." rules={[{required:true}]}><Input maxLength={80}/></Form.Item><div className="wo-form-grid">
 <Form.Item name="rentalTo" label="New valid to" rules={[{required:true}]}><Input type="date" min={d.rentalTo}/></Form.Item><Form.Item name="rentalRate" label="Hire rate (₹)"><InputNumber min={1} className="full-width"/></Form.Item>
 <Form.Item name="rateBasis" label="Basis"><Select options={opt(['hour','day','month','trip'],BASIS)}/></Form.Item></div><Form.Item name="note" label="Note"><Input maxLength={500}/></Form.Item></Form></Modal>;
}

export function MachineDetail(){
 const {id}=useParams(),nav=useNavigate(),qc=useQueryClient(),{message}=App.useApp(),[modal,setModal]=useState<string>(),[reason,setReason]=useState('');
 const r=useQuery({queryKey:['machine',id],queryFn:()=>api(`/machines/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 if(!d)return <Loading r={r} what="machine"/>;
 const retire=async()=>{try{await api(`/machines/${id}/retire`,{method:'POST',body:{expectedVersion:d.version,reason}});setModal(undefined);qc.invalidateQueries();message.success('Machine retired / de-hired');}catch(e){message.error(errorText(e));}};
 const u=unit(d.meterUnit),go=(p:string)=>nav(`${p}?machine=${id}`);
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.code} · ${d.name}`} sub={`${d.categoryLabel} · ${d.make||''} ${d.modelNo||''}${d.registrationNo?` · ${d.registrationNo}`:''} · ${d.documentNo}`} crumbs={[CRUMB,{label:'Machine master',to:'/plant/machines'},{label:d.code}]}
  actions={<Space wrap>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/plant/machines/${id}/edit`)}>Edit draft</Button>}
  {d.canBook&&<Button type="primary" icon={<CalendarOutlined/>} onClick={()=>go('/plant/schedule/new')}>Book slot</Button>}
  {d.canWorkOrder&&<Button icon={<ScheduleOutlined/>} onClick={()=>go('/plant/work-orders/new')}>Work order</Button>}
  {d.canLog&&<Button icon={<DashboardOutlined/>} onClick={()=>go('/plant/fuel/new')}>Daily log</Button>}
  {d.canFuel&&<Button icon={<FireOutlined/>} onClick={()=>go('/plant/fuel-issue/new')}>Issue fuel</Button>}
  {d.canReport&&d.availability!=='breakdown'&&<Button danger icon={<WarningOutlined/>} onClick={()=>go('/plant/downtime/new')}>Report breakdown</Button>}
  {d.canRepair&&<Button icon={<ToolOutlined/>} onClick={()=>go('/plant/repairs/new')}>Repair job</Button>}
  {d.canService&&<Button icon={<FileDoneOutlined/>} onClick={()=>go('/plant/servicing/new')}>Log service</Button>}
  {d.canSpec&&<Button icon={<SettingOutlined/>} onClick={()=>go('/plant/specs/new')}>New spec revision</Button>}
  {d.canReset&&<Button onClick={()=>go('/plant/meter-resets/new')}>Meter reset</Button>}
  {d.canMaintain&&<Button onClick={()=>setModal('details')}>Maintain details</Button>}
  {d.canRenew&&<Button onClick={()=>setModal('renew')}>Renew hire</Button>}
  {d.canRetire&&<Button danger onClick={()=>setModal('retire')}>{d.ownership==='rented'?'De-hire':'Retire'}</Button>}
  <PrintButton to={`/print/machine-card/${id}`} label="History card PDF"/><PrintButton to={`/print/machine-logbook/${id}?month=${dayjs().format('YYYY-MM')}`} label="Logbook PDF"/><Actions path={`/machines/${id}`} record={d} cfg={{submit:{label:'Submit for activation'},approve:{label:'Approve & activate'}}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Registered'},{key:'in_review',label:'PM verification'},{key:'active',label:'Active'},{key:'retired',label:d.ownership==='rented'?'De-hired':'Retired'}]} status={d.status}/>
 {d.status==='retired'&&<Alert type="warning" showIcon message={`Retired ${day(d.retiredAt)}`} description={d.retireReason}/>}
 {d.deployment&&<Alert type="info" showIcon message={<>Dispatched on <Link to={`/plant/schedule/${d.deployment.id}`}>{d.deployment.documentNo}</Link> — {d.deployment.activity} ({d.deployment.project}), till {dt(d.deployment.endAt)}</>}/>}
 {d.flags.length>0&&<Alert type={d.flags.some((f:string)=>f.endsWith('expired')||f==='breakdown')?'error':'warning'} showIcon message="Attention" description={flags(d.flags)}/>}
 <RegisterOverview metrics={[{label:'Availability',value:AVAIL[d.availability]?.[1]??d.availability,tone:d.availability==='available'?'green':'amber',hint:d.ownership==='rented'?`Hired till ${day(d.rentalTo)}`:`Asset ${d.asset?.tag??'—'}`},{label:'Meter',value:num(d.currentMeter,u),hint:d.meterOn?`Verified ${day(d.meterOn)}`:'Opening reading'},{label:'Next service',value:d.service?.nextMeter?num(d.service.nextMeter,u):day(d.service?.nextOn),tone:['due','overdue'].includes(d.service?.state)?'amber':undefined,hint:d.service?.state==='not_planned'?'No service plan':`${label(d.service?.state)}${d.service?.nextOn?` · by ${day(d.service.nextOn)}`:''}`},{label:'Fuel issued',value:num(d.fuelIssued,'L'),hint:d.spec?.fuelNorm?`Norm ${d.spec.fuelNorm} L/${u}`:'No fuel norm'}]}/>
 <Tabs items={[{key:'o',label:'Overview',children:<Card className="card"><Descriptions bordered size="small" column={{xs:1,md:2}} items={[
  {label:'Company',children:d.entity},{label:'Home project',children:`${d.projectCode}${d.site?` · ${d.site}`:''}`},{label:'Ownership',children:d.ownership==='owned'?<>Owned — asset <Link to={`/assets/register/${d.asset?.id}`}>{d.asset?.tag}</Link> (book value {inr(d.asset?.bookValue,0)})</>:<>{d.vendor?.name} · {d.agreementRef} · {day(d.rentalFrom)} – {day(d.rentalTo)}</>},
  {label:'Rate',children:d.ownership==='rented'?`${inr(d.rentalRate)} ${BASIS[d.rateBasis]}`:`${inr(d.costRate)} ${BASIS[d.rateBasis]} (internal)`},{label:'Custodian',children:d.custodian?.name??'—'},{label:'Serial / year',children:`${d.serialNo||'—'} / ${d.year??'—'}`},
  {label:'Active specification',children:d.spec?<>Rev {d.spec.revision} · {d.spec.capacity?`${d.spec.capacity} ${d.spec.capacityUnit}`:'—'} · {label(d.spec.fuelType)}{d.spec.tankLitres?` · tank ${d.spec.tankLitres} L`:''}</>:'None — add a specification'},
  {label:'Load test',children:d.loadTestRequired?`${d.loadTestCert||'—'} · valid to ${day(d.loadTestValidTo)}`:'Not required'},{label:'RTO fitness',children:d.fitnessRequired?`valid to ${day(d.fitnessValidTo)}`:'Not required'},
  {label:'Insurance',children:d.insurancePolicy||d.insuranceValidTo?`${d.insurancePolicy||'—'} · to ${day(d.insuranceValidTo)}`:'—'},
  {label:'Service plan',children:d.serviceIntervalHours||d.serviceIntervalDays?`Every ${d.serviceIntervalHours?`${d.serviceIntervalHours} ${u}`:''}${d.serviceIntervalHours&&d.serviceIntervalDays?' / ':''}${d.serviceIntervalDays?`${d.serviceIntervalDays} days`:''} · last ${num(d.lastServiceMeter,u)} on ${day(d.lastServiceOn)}`:'—'},{label:'Notes',children:d.notes||'—'}]}/></Card>},
  {key:'b',label:`Schedule (${d.bookings.length})`,children:<Card className="card"><Table rowKey="id" size="small" pagination={false} dataSource={d.bookings} locale={{emptyText:<Empty description="No bookings"/>}} columns={[{title:'Booking',render:(_:any,x:any)=><Link to={`/plant/schedule/${x.id}`}>{x.documentNo}</Link>},{title:'Activity',dataIndex:'activity'},{title:'Project',dataIndex:'project'},{title:'From',dataIndex:'startAt',render:dt},{title:'To',dataIndex:'endAt',render:dt},{title:'Operator',dataIndex:'operator'},{title:'State',dataIndex:'status',render:tag}]}/></Card>},
  {key:'l',label:`Logbook (${d.logs.length})`,children:<Card className="card"><Table rowKey="id" size="small" pagination={false} dataSource={d.logs} locale={{emptyText:<Empty description="No daily logs"/>}} columns={[{title:'Log',render:(_:any,x:any)=><Link to={`/plant/fuel/${x.id}`}>{x.documentNo}</Link>},{title:'Date',dataIndex:'date',render:day},{title:`Meter (${u})`,render:(_:any,x:any)=>`${x.start} → ${x.end}`},{title:'Hours',dataIndex:'hours',align:'right' as const},{title:'Fuel (L)',dataIndex:'fuel',align:'right' as const},{title:`L/${u}`,dataIndex:'efficiency',align:'right' as const},{title:'Flags',dataIndex:'flags',render:(f:string[])=>flags(f,'—')},{title:'State',dataIndex:'status',render:tag}]}/></Card>},
  {key:'d',label:`Downtime (${d.downtimes.length})`,children:<Card className="card"><Table rowKey="id" size="small" pagination={false} dataSource={d.downtimes} locale={{emptyText:<Empty description="No breakdowns"/>}} columns={[{title:'Downtime',render:(_:any,x:any)=><Link to={`/plant/downtime/${x.id}`}>{x.documentNo}</Link>},{title:'Fault',dataIndex:'fault'},{title:'From',dataIndex:'startAt',render:dt},{title:'To',dataIndex:'endAt',render:dt},{title:'Hours',dataIndex:'hours',align:'right' as const},{title:'State',dataIndex:'status',render:tag}]}/></Card>},
  {key:'m',label:'Repairs & service',children:<Space direction="vertical" className="full-width"><Card className="card" title="Repair jobs"><Table rowKey="id" size="small" pagination={false} dataSource={d.repairs} locale={{emptyText:<Empty description="No repairs"/>}} columns={[{title:'Job',render:(_:any,x:any)=><Link to={`/plant/repairs/${x.id}`}>{x.documentNo}</Link>},{title:'Fault',dataIndex:'fault'},{title:'Readiness',dataIndex:'readiness',render:(v:string)=>v?READY[v]:'—'},{title:'Cost',dataIndex:'total',align:'right' as const,render:(v:any)=>inr(v)},{title:'State',dataIndex:'status',render:tag}]}/></Card>
   <Card className="card" title="Services"><Table rowKey="id" size="small" pagination={false} dataSource={d.services} locale={{emptyText:<Empty description="No services"/>}} columns={[{title:'Service',render:(_:any,x:any)=><Link to={`/plant/servicing/${x.id}`}>{x.documentNo}</Link>},{title:'Type',dataIndex:'type'},{title:'Done on',dataIndex:'doneOn',render:day},{title:'Meter',dataIndex:'meter'},{title:'State',dataIndex:'status',render:tag}]}/></Card></Space>},
  {key:'s',label:`Specs & meter (${d.specs.length})`,children:<Space direction="vertical" className="full-width"><Card className="card" title="Specification revisions"><Table rowKey="id" size="small" pagination={false} dataSource={d.specs} locale={{emptyText:<Empty description="No specification yet"/>}} columns={[{title:'Spec',render:(_:any,x:any)=><Link to={`/plant/specs/${x.id}`}>{x.documentNo}</Link>},{title:'Rev',dataIndex:'revision'},{title:'Capacity',render:(_:any,x:any)=>x.capacity?`${x.capacity} ${x.capacityUnit}`:'—'},{title:'Fuel norm',render:(_:any,x:any)=>x.fuelNorm?`${x.fuelNorm} L/${unit(x.meterUnit)}`:'—'},{title:'Effective',dataIndex:'effectiveFrom',render:day},{title:'State',dataIndex:'status',render:tag}]}/></Card>
   <Card className="card" title="Meter resets / corrections"><Table rowKey="id" size="small" pagination={false} dataSource={d.resets} locale={{emptyText:<Empty description="No resets"/>}} columns={[{title:'Reset',render:(_:any,x:any)=><Link to={`/plant/meter-resets/${x.id}`}>{x.documentNo}</Link>},{title:'Kind',dataIndex:'kind',render:(v:string)=>RESET[v]},{title:'Date',dataIndex:'date',render:day},{title:'Reading',render:(_:any,x:any)=>`${x.old} → ${x.new}`},{title:'Service due',render:(_:any,x:any)=>x.dueBefore?`${x.dueBefore} → ${x.dueAfter}`:'—'},{title:'State',dataIndex:'status',render:tag}]}/></Card></Space>},
  ...(d.ownership==='rented'?[{key:'h',label:`Hire history (${d.rentals.length})`,children:<Card className="card"><Table rowKey="id" size="small" pagination={false} dataSource={d.rentals} columns={[{title:'Kind',dataIndex:'kind',render:label},{title:'Agreement',dataIndex:'agreementRef'},{title:'Valid',render:(_:any,x:any)=>`${day(x.from)} – ${day(x.to)}`},{title:'Rate',render:(_:any,x:any)=>`${inr(x.rate)} ${BASIS[x.basis]}`},{title:'By',dataIndex:'by'},{title:'Note',dataIndex:'note'}]}/></Card>}]:[]),
  {key:'f',label:'Documents',children:<RecordAttachments record={d.id} entity={d.entityId} ownerType="plant.machine" editable={d.canEdit||d.status==='active'} basePath={`/plant/machines/${id}`} backLabel="Back to machine" title="RC, hire agreement, insurance, load-test / fitness certificates, load chart, photos"/>},
  {key:'a',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/>
 <DetailsModal d={d} open={modal==='details'} onClose={()=>setModal(undefined)}/><RenewModal d={d} open={modal==='renew'} onClose={()=>setModal(undefined)}/>
 <Modal open={modal==='retire'} title={d.ownership==='rented'?'De-hire machine':'Retire machine'} onCancel={()=>setModal(undefined)} onOk={retire} okText="Confirm" okButtonProps={{disabled:!reason.trim(),danger:true}}><p className="muted">Open bookings, work orders and repairs must be closed first. History stays readable.</p><Input.TextArea aria-label="Reason" rows={3} value={reason} onChange={e=>setReason(e.target.value)}/></Modal></Space>;
}

// ---- MC-02 specifications -----------------------------------------------------------------------------------------------
export function Specs(){
 const {entity}=useCtx(),nav=useNavigate(),[search,setSearch]=useState('');
 const qs=qsOf({entity:entity?.id,search}),r=useQuery({queryKey:['machine-specs',qs],queryFn:()=>api(`/machine-specs?${qs}`)}),rows=r.data?.items??[];
 return <Space direction="vertical" className="full-width"><PageHeader title="Machine specifications" sub="Versioned capacity, fuel norm, tank, meter unit and inspection checklist. Approved revisions are used by scheduling, logs and services; earlier logs keep the revision they were recorded under." crumbs={[CRUMB,{label:'Specifications'}]} actions={<Button type="primary" icon={<PlusOutlined/>} onClick={()=>nav('/plant/specs/new')}>New revision</Button>}/>
 <Card className="card register-card"><RegisterToolbar title="Specification revisions" count={rows.length} text={search} onSearch={setSearch} onRefresh={()=>r.refetch()} loading={r.isFetching}/>
 <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" dataSource={rows} loading={r.isLoading} scroll={{x:900}} columns={[{title:'Spec',render:(_:any,x:any)=><DocCell to={`/plant/specs/${x.id}`} d={x} sub={`Revision ${x.revision}`}/>},{title:'Machine',render:(_:any,x:any)=><MachineCell m={x.machine}/>},{title:'Capacity',render:(_:any,x:any)=>x.capacity?`${x.capacity} ${x.capacityUnit}`:'—'},{title:'Fuel',render:(_:any,x:any)=>`${label(x.fuelType)}${x.fuelNorm?` · ${x.fuelNorm} L/${unit(x.meterUnit)} ±${x.tolerancePct}%`:''}`},{title:'Effective',dataIndex:'effectiveFrom',render:day},{title:'State',dataIndex:'status',render:tag}]}/></Card></Space>;
}

export function SpecForm(){
 const {id}=useParams(),[sp]=useSearchParams(),[form]=Form.useForm(),nav=useNavigate();
 const ch=useQuery({queryKey:['machine-spec-choices'],queryFn:()=>api('/machine-specs/choices')}),c=ch.data;
 const r=useQuery({queryKey:['machine-spec',id],queryFn:()=>api(`/machine-specs/${id}`),enabled:!!id});useRecordContext(id,r.data?.projectId,undefined,r.data?.entityId);
 const {save,busy,error}=useSave('/machine-specs','/plant/specs',id,r.data?.version);
 const mid=Form.useWatch('machineId',form),mu=Form.useWatch('meterUnit',form),m=(c?.machines??[]).find((x:any)=>x.id===mid);
 useEffect(()=>{if(r.data){const d=r.data;form.setFieldsValue({...d,machineId:d.machine.id,capacity:d.capacity?Number(d.capacity):null,tankLitres:d.tankLitres?Number(d.tankLitres):null,fuelNorm:d.fuelNorm?Number(d.fuelNorm):null,tolerancePct:Number(d.tolerancePct),conversionFactor:d.conversionFactor?Number(d.conversionFactor):null});}},[r.data,form]);
 useEffect(()=>{const x=sp.get('machine');if(!id&&x&&!form.getFieldValue('machineId'))form.setFieldValue('machineId',x);},[id,sp,form]);
 useEffect(()=>{if(!id&&m&&!form.getFieldValue('meterUnit'))form.setFieldValue('meterUnit',m.meterUnit);},[id,m,form]);
 const submit=(v:any)=>save(nullify(strs({...v},['capacity','tankLitres','fuelNorm','tolerancePct','conversionFactor']),['capacity','tankLitres','fuelNorm','conversionFactor']));
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Edit ${r.data?.documentNo??''}`:'New specification revision'} sub="Maintenance checker (plant engineer) verifies; approval supersedes the previous revision without changing earlier work logs." crumbs={[CRUMB,{label:'Specifications',to:'/plant/specs'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={submit} initialValues={{fuelType:'diesel',tolerancePct:20,effectiveFrom:TODAY()}}><div className="wo-form-grid">
 <Form.Item name="machineId" label="Machine" rules={[{required:true}]}><Select disabled={!!id} showSearch optionFilterProp="label" options={machineOptions(c?.machines)}/></Form.Item>
 <Form.Item name="make" label="Make"><Input maxLength={80}/></Form.Item><Form.Item name="modelNo" label="Model"><Input maxLength={80}/></Form.Item>
 <Form.Item name="capacity" label="Capacity / SWL"><InputNumber min={0} className="full-width"/></Form.Item><Form.Item name="capacityUnit" label="Capacity unit"><Input maxLength={20} placeholder="t / m³ / m³/h / kVA"/></Form.Item>
 <Form.Item name="fuelType" label="Fuel"><Select options={opt(c?.fuelTypes??['diesel','petrol','electric','none'])}/></Form.Item><Form.Item name="tankLitres" label="Tank capacity (L)"><InputNumber min={0} className="full-width"/></Form.Item>
 <Form.Item name="meterUnit" label="Meter unit"><Select options={[{value:'hours',label:'Hour meter'},{value:'km',label:'Odometer (km)'}]}/></Form.Item>
 <Form.Item name="fuelNorm" label={`Fuel norm (L per ${mu==='km'?'km':'hour'})`}><InputNumber min={0} step={0.1} className="full-width"/></Form.Item><Form.Item name="tolerancePct" label="Tolerance (±%)"><InputNumber min={1} max={100} className="full-width"/></Form.Item>
 {m&&mu&&mu!==m.meterUnit&&<Form.Item name="conversionFactor" label={`Conversion (${mu} per ${m.meterUnit})`} rules={[{required:true}]}><InputNumber min={0} step={0.0001} className="full-width"/></Form.Item>}
 <Form.Item name="effectiveFrom" label="Effective from" rules={[{required:true}]}><Input type="date"/></Form.Item></div>
 <Form.Item name="attachments" label="Attachments / tools"><Input maxLength={500} placeholder="Rock breaker, 1.2 m³ bucket"/></Form.Item>
 <Form.Item name="inspectionParams" label="Service / inspection checklist (one item per line)" extra="Blank uses the standard checklist; heavy-lift items are always added for cranes / gantries / rigs"><Input.TextArea rows={5}/></Form.Item>
 <Form.Item name="changeNote" label="Change note"><Input maxLength={500}/></Form.Item>
 <Space><Button type="primary" htmlType="submit" loading={busy}>Save draft</Button><Button onClick={()=>nav(id?`/plant/specs/${id}`:'/plant/specs')}>Cancel</Button></Space></Form></Card></Space>;
}

export function SpecDetail(){
 const {id}=useParams(),nav=useNavigate(),r=useQuery({queryKey:['machine-spec',id],queryFn:()=>api(`/machine-specs/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 if(!d)return <Loading r={r} what="specification"/>;
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${d.machine.code} rev ${d.revision}`} sub={d.machine.name} crumbs={[CRUMB,{label:'Specifications',to:'/plant/specs'},{label:d.documentNo}]}
  actions={<Space wrap>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/plant/specs/${id}/edit`)}>Edit draft</Button>}<Actions path={`/machine-specs/${id}`} record={d} cfg={{submit:{label:'Submit for verification'},approve:{label:'Verify & issue revision'}}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Draft'},{key:'in_review',label:'Plant engineer'},{key:'active',label:'Active'},{key:'superseded',label:'Superseded'}]} status={['returned','rejected'].includes(d.status)?'draft':d.status}/>
 {d.unitChange&&<Alert type="warning" showIcon message={`Meter unit changes to ${d.meterUnit} — readings and service interval are converted ×${d.conversionFactor} on approval (audited).`}/>}
 <Card className="card"><Descriptions bordered size="small" column={{xs:1,md:2}} items={[{label:'Machine',children:<Link to={`/plant/machines/${d.machine.id}`}>{d.machine.code} · {d.machine.name}</Link>},{label:'Make / model',children:`${d.make||'—'} / ${d.modelNo||'—'}`},{label:'Capacity',children:d.capacity?`${d.capacity} ${d.capacityUnit}`:'—'},{label:'Fuel',children:`${label(d.fuelType)}${d.tankLitres?` · tank ${d.tankLitres} L`:''}`},{label:'Fuel norm',children:d.fuelNorm?`${d.fuelNorm} L/${unit(d.meterUnit)} ±${d.tolerancePct}%`:'—'},{label:'Meter unit',children:d.meterUnit},{label:'Effective from',children:day(d.effectiveFrom)},{label:'Attachments',children:d.attachments||'—'},{label:'Checklist',children:<pre style={{margin:0,whiteSpace:'pre-wrap',fontFamily:'inherit'}}>{d.inspectionParams||'Standard checklist'}</pre>},{label:'Change note',children:d.changeNote||'—'}]}/></Card>
 <Tabs items={[{key:'f',label:'Spec sheet & load chart',children:<RecordAttachments record={d.id} entity={d.entityId} ownerType="plant.machinespec" editable={d.canEdit} basePath={`/plant/specs/${id}`} backLabel="Back to specification" title="OEM spec sheet, load chart, inspection format"/>},{key:'a',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/></Space>;
}

// ---- MC-04 scheduling ---------------------------------------------------------------------------------------------------
function Board({entity}:{entity?:string}){
 const [from,setFrom]=useState(TODAY());
 const r=useQuery({queryKey:['machine-board',entity,from],queryFn:()=>api(`/machines/calendar?${qsOf({entity,from,days:14})}`)}),d=r.data;
 const days=useMemo(()=>Array.from({length:14},(_,i)=>dayjs(from).add(i,'day')),[from]);
 if(!d)return <Loading r={r} what="schedule board"/>;
 const cell=(m:any,dd:any)=>{const s=dd.startOf('day'),e=dd.endOf('day');const bs=d.bookings.filter((b:any)=>b.machineId===m.id&&dayjs(b.startAt).isBefore(e)&&dayjs(b.endAt).isAfter(s));const down=d.downtime.some((x:any)=>x.machineId===m.id&&dayjs(x.startAt).isBefore(e)&&(!x.endAt||dayjs(x.endAt).isAfter(s)));
  return <td key={dd.format('MMDD')} className={`board-cell${down?' down':''}`}>{bs.map((b:any)=><Tooltip key={b.id} title={`${b.documentNo} · ${b.activity} · ${b.project} · ${dt(b.startAt)} – ${dt(b.endAt)}${b.operator?` · ${b.operator}`:''}`}><Link to={`/plant/schedule/${b.id}`} className={`board-chip ${b.status}`}>{b.project}</Link></Tooltip>)}{down&&<span className="board-down">Down</span>}</td>;};
 return <><Space style={{marginBottom:12}} wrap><Button onClick={()=>setFrom(dayjs(from).subtract(7,'day').format('YYYY-MM-DD'))}>← Week</Button><Input type="date" aria-label="Board from" value={from} onChange={e=>setFrom(e.target.value||TODAY())} style={{width:170}}/><Button onClick={()=>setFrom(dayjs(from).add(7,'day').format('YYYY-MM-DD'))}>Week →</Button><Space size={4} wrap><Tag color="green">Confirmed</Tag><Tag color="blue">Dispatched</Tag><Tag color="gold">Exception review</Tag><Tag color="red">Down</Tag></Space></Space>
 <div className="board-wrap"><table className="board"><thead><tr><th>Machine</th>{days.map(x=><th key={x.format('MMDD')} className={x.day()===0?'sun':''}>{x.format('ddd D')}</th>)}</tr></thead><tbody>{d.machines.length?d.machines.map((m:any)=><tr key={m.id}><th><Link to={`/plant/machines/${m.id}`}>{m.code}</Link><small>{m.name}</small></th>{days.map(x=>cell(m,x))}</tr>):<tr><td colSpan={15}><Empty description="No active machines"/></td></tr>}</tbody></table></div></>;
}

export function Schedule(){
 const {entity}=useCtx(),nav=useNavigate(),exp=useExport(),[search,setSearch]=useState(''),[status,setStatus]=useState<string>(),[tab,setTab]=useState('board');
 const qs=qsOf({entity:entity?.id,search,status}),r=useQuery({queryKey:['machine-bookings',qs],queryFn:()=>api(`/machine-bookings?${qs}`)}),rows=r.data?.items??[];
 return <Space direction="vertical" className="full-width"><PageHeader title="Machine scheduling" sub="Reserve a slot → dispatcher confirms (overlap, breakdown, repair and certificate checks under a machine lock) → dispatch → close. Hire bookings outside the agreement go to the PM as an exception." crumbs={[CRUMB,{label:'Scheduling'}]} actions={<Button type="primary" icon={<CalendarOutlined/>} onClick={()=>nav('/plant/schedule/new')}>Book slot</Button>}/>
 <RegisterOverview loading={r.isLoading} metrics={[{label:'Requested',value:rows.filter((b:any)=>['draft','returned'].includes(b.status)).length,hint:'Awaiting dispatcher'},{label:'Confirmed',value:rows.filter((b:any)=>b.status==='confirmed').length,tone:'green',hint:'Slots reserved'},{label:'Dispatched now',value:rows.filter((b:any)=>b.status==='dispatched').length,hint:'Machines out'},{label:'Exception review',value:rows.filter((b:any)=>b.status==='in_review').length,tone:'amber',hint:'Outside hire agreement'}]}/>
 <Card className="card register-card"><Tabs activeKey={tab} onChange={setTab} items={[{key:'board',label:'Board (14 days)',children:<Board entity={entity?.id}/>},{key:'list',label:'Bookings',children:<><RegisterToolbar title="Bookings" count={rows.length} text={search} onSearch={setSearch} onRefresh={()=>r.refetch()} loading={r.isFetching} actions={<Button icon={<DownloadOutlined/>} onClick={()=>exp(`/machine-bookings/export?${qs}`,'machine-schedule.csv')}>Export CSV</Button>}><div className="register-filters"><Select aria-label="Status" allowClear placeholder="Live bookings" value={status} onChange={setStatus} options={opt(['draft','in_review','confirmed','dispatched','closed','cancelled'])}/></div></RegisterToolbar>
 <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" dataSource={rows} loading={r.isLoading} scroll={{x:1000}} columns={[{title:'Booking',render:(_:any,b:any)=><DocCell to={`/plant/schedule/${b.id}`} d={b} sub={b.workOrder?`WO ${b.workOrder.documentNo}`:b.outsideRental?'Outside hire':undefined}/>},{title:'Machine',render:(_:any,b:any)=><MachineCell m={b.machine}/>},{title:'Activity',render:(_:any,b:any)=><div className="vd-name"><span>{b.activity}</span><small>{b.projectCode}{b.wbs?` · ${b.wbs.code}`:''}</small></div>},{title:'Slot',render:(_:any,b:any)=><div className="vd-name"><span>{dt(b.startAt)}</span><small>to {dt(b.endAt)} · {b.hours} h</small></div>},{title:'Operator',dataIndex:'operatorName'},{title:'State',dataIndex:'status',render:tag}]}/></>}]}/></Card></Space>;
}

export function BookingForm(){
 const {id}=useParams(),[sp]=useSearchParams(),{project}=useCtx(),[form]=Form.useForm(),nav=useNavigate();
 const ch=useQuery({queryKey:['machine-booking-choices'],queryFn:()=>api('/machine-bookings/choices')}),c=ch.data;
 const r=useQuery({queryKey:['machine-booking',id],queryFn:()=>api(`/machine-bookings/${id}`),enabled:!!id});useRecordContext(id,r.data?.projectId,undefined,r.data?.entityId);
 const {save,busy,error}=useSave('/machine-bookings','/plant/schedule',id,r.data?.version);
 const pid=Form.useWatch('projectId',form),mid=Form.useWatch('machineId',form),start=Form.useWatch('startAt',form),end=Form.useWatch('endAt',form);
 const m=(c?.machines??[]).find((x:any)=>x.id===mid),wbs=useQuery({queryKey:['wbs',pid],queryFn:()=>api(`/machines/wbs?project=${pid}`),enabled:!!pid});
 const outside=m?.rentalTo&&start&&end&&(dayjs(start).isBefore(dayjs(m.rentalFrom))||dayjs(end).isAfter(dayjs(m.rentalTo).endOf('day')));
 useEffect(()=>{if(r.data){const d=r.data;form.setFieldsValue({...d,machineId:d.machine.id,wbsId:d.wbs?.id??null,operatorId:d.operator?.id??null,startAt:local(d.startAt),endAt:local(d.endAt)});}},[r.data,form]);
 useEffect(()=>{if(!id&&c){const x=sp.get('machine');if(x&&!form.getFieldValue('machineId'))form.setFieldValue('machineId',x);if(!form.getFieldValue('projectId')){const p=(c.projects??[]).find((p:any)=>p.id===project?.id)??c.projects?.[0];if(p)form.setFieldValue('projectId',p.id);}}},[id,c,sp,project,form]);
 const submit=(v:any)=>save(nullify({...v,startAt:iso(v.startAt),endAt:iso(v.endAt)},['siteId','wbsId','operatorId']));
 const sites=(c?.projects??[]).find((p:any)=>p.id===pid)?.sites??[];
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Edit ${r.data?.documentNo??''}`:'Book machine slot'} sub="Saved as a request; the dispatcher confirms it under the overlap / availability guard." crumbs={[CRUMB,{label:'Scheduling',to:'/plant/schedule'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={submit} initialValues={{startAt:dayjs().add(1,'day').hour(8).minute(0).format('YYYY-MM-DDTHH:mm'),endAt:dayjs().add(1,'day').hour(18).minute(0).format('YYYY-MM-DDTHH:mm')}}><div className="wo-form-grid">
 <Form.Item name="machineId" label="Machine" rules={[{required:true}]}><Select disabled={!!id} showSearch optionFilterProp="label" options={machineOptions(c?.machines)}/></Form.Item>
 <Form.Item name="projectId" label="Project" rules={[{required:true}]}><Select options={(c?.projects??[]).map((p:any)=>({value:p.id,label:`${p.code} · ${p.name}`}))} onChange={()=>form.setFieldsValue({siteId:null,wbsId:null})}/></Form.Item>
 <Form.Item name="siteId" label="Site"><Select allowClear options={sites.map((s:any)=>({value:s.id,label:`${s.code} · ${s.name}`}))}/></Form.Item>
 <Form.Item name="wbsId" label="WBS activity"><Select allowClear showSearch optionFilterProp="label" options={(wbs.data?.items??[]).map((w:any)=>({value:w.id,label:`${w.code} · ${w.name}`}))}/></Form.Item>
 <Form.Item name="startAt" label="From" rules={[{required:true}]}><Input type="datetime-local"/></Form.Item><Form.Item name="endAt" label="To" rules={[{required:true}]}><Input type="datetime-local"/></Form.Item>
 <Form.Item name="operatorId" label="Operator"><Select allowClear showSearch optionFilterProp="label" options={(c?.users??[]).map((u:any)=>({value:u.id,label:u.name}))}/></Form.Item><Form.Item name="operatorName" label="Operator name (if not a user)"><Input maxLength={160}/></Form.Item></div>
 <Form.Item name="activity" label="Activity" rules={[{required:true}]}><Input maxLength={300} placeholder="Pier P4 pile cap excavation"/></Form.Item>
 {outside&&<Alert type="warning" showIcon style={{marginBottom:12}} message={`Outside the hire agreement (${day(m.rentalFrom)} – ${day(m.rentalTo)}) — confirmation needs PM exception approval.`}/>}
 {outside&&<Form.Item name="exceptionReason" label="Exception reason" rules={[{required:true}]}><Input maxLength={500}/></Form.Item>}
 <Space><Button type="primary" htmlType="submit" loading={busy}>Save request</Button><Button onClick={()=>nav(id?`/plant/schedule/${id}`:'/plant/schedule')}>Cancel</Button></Space></Form></Card></Space>;
}

export function BookingDetail(){
 const {id}=useParams(),nav=useNavigate(),r=useQuery({queryKey:['machine-booking',id],queryFn:()=>api(`/machine-bookings/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 const ch=useQuery({queryKey:['machine-booking-choices'],queryFn:()=>api('/machine-bookings/choices'),enabled:!!d});
 if(!d)return <Loading r={r} what="booking"/>;
 const u=unit(d.machine.meterUnit);
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${d.machine.code}`} sub={`${d.activity} · ${d.projectCode}`} crumbs={[CRUMB,{label:'Scheduling',to:'/plant/schedule'},{label:d.documentNo}]}
  actions={<Space wrap>{d.canEdit&&!d.workOrder&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/plant/schedule/${id}/edit`)}>Edit request</Button>}<Actions path={`/machine-bookings/${id}`} record={d} cfg={{
   confirm:{label:'Confirm slot',primary:true,note:'optional',hint:d.rentalWindow?`Hire agreement ${day(d.rentalWindow[0])} – ${day(d.rentalWindow[1])}. Outside it, the note becomes the exception reason for PM approval.`:undefined},
   approve:{label:'Approve exception',primary:true},dispatch:{label:'Dispatch',primary:true,note:'optional',fields:[{name:'meter',label:`Meter at dispatch (${u})`,type:'number'}]},
   close:{label:'Close dispatch',note:'optional',fields:[{name:'meter',label:`Meter at return (${u})`,type:'number'}]},cancel:{label:d.status==='confirmed'||d.status==='in_review'?'Release slot':'Cancel',danger:true,note:'required'},
   reschedule:{label:'Reschedule',note:'required',fields:[{name:'startAt',label:'New start',type:'datetime',required:true,initial:local(d.startAt)},{name:'endAt',label:'New end',type:'datetime',required:true,initial:local(d.endAt)}]},
   reassign:{label:'Reassign machine',note:'required',fields:[{name:'machineId',label:'Machine',type:'select',required:true,options:machineOptions((ch.data?.machines??[]).filter((m:any)=>m.id!==d.machine.id))}]}}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Requested'},{key:'confirmed',label:'Confirmed'},{key:'dispatched',label:'Dispatched'},{key:'closed',label:'Closed'}]} status={d.status==='in_review'?'draft':['returned','rejected'].includes(d.status)?'draft':d.status}/>
 {d.status==='in_review'&&<Alert type="warning" showIcon message="Outside the hire agreement — awaiting PM exception approval" description={d.exceptionReason}/>}
 {d.status==='cancelled'&&d.releaseReason&&<Alert type="warning" showIcon message="Released" description={d.releaseReason}/>}
 {d.workOrder&&<Alert type="info" showIcon message={<>Booked by work order <Link to={`/plant/work-orders/${d.workOrder.id}`}>{d.workOrder.documentNo}</Link> — dispatch / close from the work order or here.</>}/>}
 <Card className="card"><Descriptions bordered size="small" column={{xs:1,md:2}} items={[{label:'Machine',children:<Link to={`/plant/machines/${d.machine.id}`}>{d.machine.code} · {d.machine.name}</Link>},{label:'Availability now',children:avail(d.machine.availability)},{label:'Slot',children:`${dt(d.startAt)} → ${dt(d.endAt)} (${d.hours} h)`},{label:'Project / WBS',children:`${d.projectCode}${d.site?` · ${d.site}`:''}${d.wbs?` · ${d.wbs.code} ${d.wbs.name}`:''}`},{label:'Operator',children:d.operatorName||'—'},{label:'Confirmed',children:d.confirmedAt?`${dt(d.confirmedAt)} by ${d.confirmedBy}`:'—'},{label:'Dispatched',children:d.dispatchedAt?`${dt(d.dispatchedAt)} by ${d.dispatchedBy}${d.startMeter?` · meter ${d.startMeter}`:''}`:'—'},{label:'Closed',children:d.closedAt?`${dt(d.closedAt)}${d.endMeter?` · meter ${d.endMeter}`:''}`:'—'},{label:'Spec revision',children:d.spec?`Rev ${d.spec}`:'—'},{label:'Exception',children:d.outsideRental?d.exceptionReason:'—'}]}/></Card>
 <Tabs items={[{key:'f',label:'Documents',children:<RecordAttachments record={d.id} entity={d.entityId} ownerType="plant.machinebooking" editable={['draft','returned','rejected','confirmed','in_review'].includes(d.status)} basePath={`/plant/schedule/${id}`} backLabel="Back to booking" title="Lift plan, permit to work, operator licence"/>},{key:'a',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/></Space>;
}

// ---- MC-10 work orders --------------------------------------------------------------------------------------------------
export function WorkOrders(){
 const {entity}=useCtx(),nav=useNavigate(),exp=useExport(),[search,setSearch]=useState(''),[status,setStatus]=useState<string>();
 const qs=qsOf({entity:entity?.id,search,status}),r=useQuery({queryKey:['machine-work-orders',qs],queryFn:()=>api(`/machine-work-orders?${qs}`)}),rows=r.data?.items??[];
 const cost=rows.filter((w:any)=>w.status==='closed').reduce((a:number,w:any)=>a+Number(w.cost),0);
 return <Space direction="vertical" className="full-width"><PageHeader title="Machine work orders" sub="Plant coordinator drafts the job (site / WBS, operator, dates, rate) → PM approves and the slot is booked → dispatch → actual hours / charges → close posts ONE cost event to the project activity." crumbs={[CRUMB,{label:'Machine work orders'}]} actions={<Button type="primary" icon={<PlusOutlined/>} onClick={()=>nav('/plant/work-orders/new')}>New work order</Button>}/>
 <RegisterOverview loading={r.isLoading} metrics={[{label:'Awaiting approval',value:rows.filter((w:any)=>w.status==='in_review').length,tone:'amber',hint:'PM'},{label:'Approved / booked',value:rows.filter((w:any)=>w.status==='approved').length,hint:'Ready to dispatch'},{label:'Running',value:rows.filter((w:any)=>w.status==='dispatched').length,tone:'green',hint:'Dispatched'},{label:'Cost posted',value:inr(cost,0),hint:`${rows.filter((w:any)=>w.status==='closed').length} closed`}]}/>
 <Card className="card register-card"><RegisterToolbar title="Work orders" count={rows.length} text={search} onSearch={setSearch} onRefresh={()=>r.refetch()} loading={r.isFetching} actions={<Button icon={<DownloadOutlined/>} onClick={()=>exp(`/machine-work-orders/export?${qs}`,'machine-work-orders.csv')}>Export CSV</Button>}><div className="register-filters"><Select aria-label="Status" allowClear placeholder="Live" value={status} onChange={setStatus} options={opt(['draft','in_review','approved','dispatched','closed','cancelled'])}/></div></RegisterToolbar>
 <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" dataSource={rows} loading={r.isLoading} scroll={{x:1100}} columns={[{title:'Work order',render:(_:any,w:any)=><DocCell to={`/plant/work-orders/${w.id}`} d={w} sub={JOB[w.jobType]}/>},{title:'Machine',render:(_:any,w:any)=><MachineCell m={w.machine}/>},{title:'Job',render:(_:any,w:any)=><div className="vd-name"><span>{w.activity}</span><small>{w.projectCode}{w.wbs?` · ${w.wbs.code}`:''}</small></div>},{title:'Planned',render:(_:any,w:any)=><div className="vd-name"><span>{dt(w.plannedStart)}</span><small>to {dt(w.plannedEnd)}</small></div>},{title:'Rate',render:(_:any,w:any)=>`${inr(w.rate,0)} ${BASIS[w.rateBasis]}`},{title:'Cost',render:(_:any,w:any)=>w.status==='closed'?<b>{inr(w.cost)}</b>:<span className="muted">est. {inr(w.estimate,0)}</span>,align:'right' as const},{title:'State',dataIndex:'status',render:tag}]}/></Card></Space>;
}

export function WorkOrderForm(){
 const {id}=useParams(),[sp]=useSearchParams(),{project}=useCtx(),[form]=Form.useForm(),nav=useNavigate();
 const ch=useQuery({queryKey:['machine-wo-choices'],queryFn:()=>api('/machine-work-orders/choices')}),c=ch.data;
 const r=useQuery({queryKey:['machine-wo',id],queryFn:()=>api(`/machine-work-orders/${id}`),enabled:!!id});useRecordContext(id,r.data?.projectId,undefined,r.data?.entityId);
 const {save,busy,error}=useSave('/machine-work-orders','/plant/work-orders',id,r.data?.version);
 const pid=Form.useWatch('projectId',form),mid=Form.useWatch('machineId',form),start=Form.useWatch('plannedStart',form),end=Form.useWatch('plannedEnd',form),rate=Form.useWatch('rate',form),qty=Form.useWatch('estQty',form);
 const m=(c?.machines??[]).find((x:any)=>x.id===mid),wbs=useQuery({queryKey:['wbs',pid],queryFn:()=>api(`/machines/wbs?project=${pid}`),enabled:!!pid});
 const outside=m?.rentalTo&&start&&end&&(dayjs(start).isBefore(dayjs(m.rentalFrom))||dayjs(end).isAfter(dayjs(m.rentalTo).endOf('day')));
 useEffect(()=>{if(r.data){const d=r.data;form.setFieldsValue({...d,machineId:d.machine.id,wbsId:d.wbs?.id??null,operatorId:d.operator?.id??null,plannedStart:local(d.plannedStart),plannedEnd:local(d.plannedEnd),rate:Number(d.rate),estQty:Number(d.estQty)});}},[r.data,form]);
 useEffect(()=>{if(!id&&c){const x=sp.get('machine');if(x&&!form.getFieldValue('machineId'))form.setFieldValue('machineId',x);if(!form.getFieldValue('projectId')){const p=(c.projects??[]).find((p:any)=>p.id===project?.id)??c.projects?.[0];if(p)form.setFieldValue('projectId',p.id);}}},[id,c,sp,project,form]);
 useEffect(()=>{if(!id&&m){form.setFieldsValue({rate:m.rate?Number(m.rate):null,rateBasis:m.rateBasis});}},[id,m,form]);
 const submit=(v:any)=>save(nullify(strs({...v,plannedStart:iso(v.plannedStart),plannedEnd:iso(v.plannedEnd)},['rate','estQty']),['siteId','wbsId','operatorId','rate']));
 const sites=(c?.projects??[]).find((p:any)=>p.id===pid)?.sites??[];
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Edit ${r.data?.documentNo??''}`:'New machine work order'} sub="Rate defaults to the hire rate (hired) or internal charge rate (owned). PM approval books the slot." crumbs={[CRUMB,{label:'Machine work orders',to:'/plant/work-orders'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={submit} initialValues={{jobType:'operation',rateBasis:'hour',estQty:0,plannedStart:dayjs().add(1,'day').hour(8).minute(0).format('YYYY-MM-DDTHH:mm'),plannedEnd:dayjs().add(1,'day').hour(18).minute(0).format('YYYY-MM-DDTHH:mm')}}><div className="wo-form-grid">
 <Form.Item name="machineId" label="Machine" rules={[{required:true}]}><Select disabled={!!id} showSearch optionFilterProp="label" options={machineOptions(c?.machines)}/></Form.Item>
 <Form.Item name="jobType" label="Job type"><Select options={opt(c?.jobTypes??['operation'],JOB)}/></Form.Item>
 <Form.Item name="projectId" label="Project" rules={[{required:true}]}><Select options={(c?.projects??[]).map((p:any)=>({value:p.id,label:`${p.code} · ${p.name}`}))} onChange={()=>form.setFieldsValue({siteId:null,wbsId:null})}/></Form.Item>
 <Form.Item name="siteId" label="Site"><Select allowClear options={sites.map((s:any)=>({value:s.id,label:`${s.code} · ${s.name}`}))}/></Form.Item>
 <Form.Item name="wbsId" label="WBS activity (cost goes here)"><Select allowClear showSearch optionFilterProp="label" options={(wbs.data?.items??[]).map((w:any)=>({value:w.id,label:`${w.code} · ${w.name}`}))}/></Form.Item>
 <Form.Item name="operatorId" label="Operator"><Select allowClear showSearch optionFilterProp="label" options={(c?.users??[]).map((u:any)=>({value:u.id,label:u.name}))}/></Form.Item>
 <Form.Item name="plannedStart" label="Planned start" rules={[{required:true}]}><Input type="datetime-local"/></Form.Item><Form.Item name="plannedEnd" label="Planned end" rules={[{required:true}]}><Input type="datetime-local"/></Form.Item>
 <Form.Item name="rateBasis" label="Rate basis"><Select options={opt(['hour','day','month','trip'],BASIS)}/></Form.Item><Form.Item name="rate" label="Rate (₹)" rules={[{required:true}]}><InputNumber min={1} className="full-width"/></Form.Item>
 <Form.Item name="estQty" label="Estimated quantity" extra={rate&&qty?`Estimate ${inr(Number(rate)*Number(qty),0)}`:undefined}><InputNumber min={0} className="full-width"/></Form.Item></div>
 <Form.Item name="activity" label="Job description" rules={[{required:true}]}><Input maxLength={300} placeholder="P5 pile boring support — 30 m depth"/></Form.Item>
 {outside&&<Alert type="warning" showIcon style={{marginBottom:12}} message={`Outside the hire agreement (${day(m.rentalFrom)} – ${day(m.rentalTo)}) — give the exception reason for PM approval.`}/>}
 {outside&&<Form.Item name="exceptionReason" label="Exception reason" rules={[{required:true}]}><Input maxLength={500}/></Form.Item>}
 <Space><Button type="primary" htmlType="submit" loading={busy}>Save draft</Button><Button onClick={()=>nav(id?`/plant/work-orders/${id}`:'/plant/work-orders')}>Cancel</Button></Space></Form></Card></Space>;
}

export function WorkOrderDetail(){
 const {id}=useParams(),nav=useNavigate(),r=useQuery({queryKey:['machine-wo',id],queryFn:()=>api(`/machine-work-orders/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 if(!d)return <Loading r={r} what="work order"/>;
 const u=unit(d.machine.meterUnit);
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${d.machine.code}`} sub={`${JOB[d.jobType]} · ${d.activity}`} crumbs={[CRUMB,{label:'Machine work orders',to:'/plant/work-orders'},{label:d.documentNo}]}
  actions={<Space wrap>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/plant/work-orders/${id}/edit`)}>Edit draft</Button>}<PrintButton to={`/print/machine-wo/${id}`} label="Work order PDF"/><Actions path={`/machine-work-orders/${id}`} record={d} cfg={{
   submit:{label:'Submit to PM'},approve:{label:'Approve & book slot'},dispatch:{label:'Dispatch',primary:true,note:'optional',fields:[{name:'meter',label:`Meter at dispatch (${u})`,type:'number'}]},
   reschedule:{label:'Reschedule',note:'required',fields:[{name:'startAt',label:'New start',type:'datetime',required:true,initial:local(d.plannedStart)},{name:'endAt',label:'New end',type:'datetime',required:true,initial:local(d.plannedEnd)}]},
   close:{label:'Close & post cost',primary:true,note:'optional',hint:'Closing posts one cost event to the project / WBS. It cannot be posted again.',fields:[{name:'actualQty',label:`Actual ${d.rateBasis}s`,type:'number',required:true},{name:'otherCharges',label:'Other charges (₹)',type:'number'},{name:'chargesNote',label:'Other charges detail'},{name:'meter',label:`Meter at return (${u})`,type:'number'}]}}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Draft'},{key:'in_review',label:'PM approval'},{key:'approved',label:'Booked'},{key:'dispatched',label:'Dispatched'},{key:'closed',label:'Closed'}]} status={['returned','rejected'].includes(d.status)?'draft':d.status}/>
 {d.outsideRental&&d.status!=='closed'&&<Alert type="warning" showIcon message="Outside the hire agreement" description={d.exceptionReason||'Exception reason required'}/>}
 <RegisterOverview metrics={[{label:'Rate',value:inr(d.rate,0),hint:BASIS[d.rateBasis]},{label:'Estimate',value:inr(d.estimate,0),hint:`${d.estQty} ${d.rateBasis}s`},{label:'Actual',value:d.actualQty?`${d.actualQty} ${d.rateBasis}s`:'—',hint:Number(d.otherCharges)?`+ ${inr(d.otherCharges,0)} other`:'No other charges'},{label:'Cost',value:d.status==='closed'?inr(d.cost,0):'—',tone:d.costPosted?'green':undefined,hint:d.costPosted?`Posted ${day(d.closedAt)}`:'Posted on close'}]}/>
 <Card className="card"><Descriptions bordered size="small" column={{xs:1,md:2}} items={[{label:'Machine',children:<Link to={`/plant/machines/${d.machine.id}`}>{d.machine.code} · {d.machine.name}</Link>},{label:'Project / WBS',children:`${d.projectCode}${d.site?` · ${d.site}`:''}${d.wbs?` · ${d.wbs.code} ${d.wbs.name}`:''}`},{label:'Planned',children:`${dt(d.plannedStart)} → ${dt(d.plannedEnd)}`},{label:'Operator',children:d.operatorName||'—'},{label:'Booking',children:d.booking?<Link to={`/plant/schedule/${d.booking.id}`}>{d.booking.documentNo} ({label(d.booking.status)})</Link>:'Created on approval'},{label:'Dispatched',children:dt(d.dispatchedAt)},{label:'Closed',children:d.closedAt?`${dt(d.closedAt)} by ${d.closedBy}`:'—'},{label:'Other charges',children:d.chargesNote||'—'}]}/></Card>
 <Tabs items={[{key:'f',label:'Documents',children:<RecordAttachments record={d.id} entity={d.entityId} ownerType="plant.machineworkorder" editable={['draft','returned','rejected','approved','dispatched'].includes(d.status)} basePath={`/plant/work-orders/${id}`} backLabel="Back to work order" title="Logsheet, hire bill, permit"/>},{key:'a',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/></Space>;
}

// ---- MC-05 daily log + meter resets -------------------------------------------------------------------------------------
export function Logs(){
 const {entity}=useCtx(),nav=useNavigate(),exp=useExport(),[search,setSearch]=useState(''),[status,setStatus]=useState<string>(),[abnormal,setAbnormal]=useState(false);
 const qs=qsOf({entity:entity?.id,search,status,abnormal:abnormal?1:undefined}),r=useQuery({queryKey:['machine-logs',qs],queryFn:()=>api(`/machine-logs?${qs}`)}),rows=r.data?.items??[];
 const resets=useQuery({queryKey:['machine-resets',entity?.id],queryFn:()=>api(`/machine-meter-resets?${qsOf({entity:entity?.id})}`)});
 const hrs=rows.filter((l:any)=>l.status==='approved').reduce((a:number,l:any)=>a+Number(l.hours),0),fuel=rows.filter((l:any)=>l.status==='approved').reduce((a:number,l:any)=>a+Number(l.fuelLitres),0);
 return <Space direction="vertical" className="full-width"><PageHeader title="Fuel consumption & daily log" sub="Operator records opening / closing meter, hours and fuel; efficiency is compared with the spec norm in force. Abnormal use needs the site engineer's review note; lower or jumping readings need a reviewed meter reset." crumbs={[CRUMB,{label:'Fuel consumption'}]} actions={<Space><Button onClick={()=>nav('/plant/meter-resets/new')}>Meter reset</Button><Button type="primary" icon={<DashboardOutlined/>} onClick={()=>nav('/plant/fuel/new')}>Daily log</Button></Space>}/>
 <RegisterOverview loading={r.isLoading} metrics={[{label:'Awaiting verification',value:rows.filter((l:any)=>l.status==='in_review').length,tone:'amber',hint:'Site engineer'},{label:'Verified hours',value:hrs.toFixed(1),hint:'In this list'},{label:'Fuel consumed',value:`${fuel.toFixed(0)} L`,hint:hrs?`${(fuel/hrs).toFixed(2)} L/h average`:'—'},{label:'Abnormal',value:rows.filter((l:any)=>l.flags.some((f:string)=>['high_consumption','low_consumption','fuel_without_work'].includes(f))).length,tone:'amber',hint:'Outside norm ± tolerance'}]}/>
 <Card className="card register-card"><Tabs items={[{key:'l',label:'Daily logs',children:<><RegisterToolbar title="Machine logbook" count={rows.length} text={search} onSearch={setSearch} onRefresh={()=>r.refetch()} loading={r.isFetching} actions={<Button icon={<DownloadOutlined/>} onClick={()=>exp(`/machine-logs/export?${qs}`,'machine-logbook.csv')}>Export CSV</Button>}><div className="register-filters"><Select aria-label="Status" allowClear placeholder="Any status" value={status} onChange={setStatus} options={opt(['draft','in_review','returned','approved'])}/><Space><Switch checked={abnormal} onChange={setAbnormal}/><span>Abnormal only</span></Space></div></RegisterToolbar>
 <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" dataSource={rows} loading={r.isLoading} scroll={{x:1100}} columns={[{title:'Log',render:(_:any,l:any)=><DocCell to={`/plant/fuel/${l.id}`} d={l} sub={day(l.logDate)}/>},{title:'Machine',render:(_:any,l:any)=><MachineCell m={l.machine}/>},{title:'Meter',render:(_:any,l:any)=>`${l.startMeter} → ${l.endMeter} ${unit(l.meterUnit)}`},{title:'Hours',dataIndex:'hours',align:'right' as const},{title:'Fuel (L)',dataIndex:'fuelLitres',align:'right' as const},{title:'L / unit',render:(_:any,l:any)=>l.efficiency?<span>{l.efficiency}{l.norm&&<small className="muted"> / {l.norm}</small>}</span>:'—',align:'right' as const},{title:'Flags',dataIndex:'flags',render:(f:string[])=>flags(f,'Normal')},{title:'State',dataIndex:'status',render:tag}]}/></>},
  {key:'r',label:`Meter resets (${resets.data?.items?.length??0})`,children:<Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" dataSource={resets.data?.items??[]} loading={resets.isLoading} columns={[{title:'Reset',render:(_:any,x:any)=><DocCell to={`/plant/meter-resets/${x.id}`} d={x} sub={RESET[x.kind]}/>},{title:'Machine',render:(_:any,x:any)=><MachineCell m={x.machine}/>},{title:'Date',dataIndex:'readingDate',render:day},{title:'Reading',render:(_:any,x:any)=>`${x.oldReading} → ${x.newReading}`},{title:'Service due',render:(_:any,x:any)=>x.dueBefore?`${x.dueBefore} → ${x.dueAfter}`:'—'},{title:'State',dataIndex:'status',render:tag}]}/>}]}/></Card></Space>;
}

export function LogForm(){
 const {id}=useParams(),[sp]=useSearchParams(),[form]=Form.useForm(),nav=useNavigate();
 const ch=useQuery({queryKey:['machine-log-choices'],queryFn:()=>api('/machine-logs/choices')}),c=ch.data;
 const r=useQuery({queryKey:['machine-log',id],queryFn:()=>api(`/machine-logs/${id}`),enabled:!!id});useRecordContext(id,r.data?.projectId,undefined,r.data?.entityId);
 const {save,busy,error}=useSave('/machine-logs','/plant/fuel',id,r.data?.version);
 const mid=Form.useWatch('machineId',form),s0=Form.useWatch('startMeter',form),s1=Form.useWatch('endMeter',form),fl=Form.useWatch('fuelLitres',form),hrsIn=Form.useWatch('hours',form);
 const m=(c?.machines??[]).find((x:any)=>x.id===mid),km=m?.meterUnit==='km',delta=(Number(s1)||0)-(Number(s0)||0),eff=delta>0&&fl?(Number(fl)/delta):null;
 useEffect(()=>{if(r.data){const d=r.data;form.setFieldsValue({...d,machineId:d.machine.id,bookingId:d.booking?.id??null,operatorId:d.operator?.id??null,startMeter:Number(d.startMeter),endMeter:Number(d.endMeter),hours:Number(d.hours),idleHours:Number(d.idleHours),fuelLitres:Number(d.fuelLitres)});}},[r.data,form]);
 useEffect(()=>{const x=sp.get('machine');if(!id&&x&&!form.getFieldValue('machineId'))form.setFieldValue('machineId',x);},[id,sp,form]);
 useEffect(()=>{if(!id&&m){form.setFieldsValue({startMeter:Number(m.currentMeter),endMeter:Number(m.currentMeter)});}},[id,m,form]);
 const submit=(v:any)=>save(nullify(strs({...v},['startMeter','endMeter','hours','idleHours','fuelLitres']),['bookingId','operatorId','hours']));
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Edit ${r.data?.documentNo??''}`:'Machine daily log'} sub="Opening reading starts from the last verified reading. Submit sends it to the site engineer." crumbs={[CRUMB,{label:'Fuel consumption',to:'/plant/fuel'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={submit} initialValues={{logDate:TODAY(),idleHours:0,fuelLitres:0}}><div className="wo-form-grid">
 <Form.Item name="machineId" label="Machine" rules={[{required:true}]}><Select disabled={!!id} showSearch optionFilterProp="label" options={machineOptions(c?.machines)}/></Form.Item>
 <Form.Item name="logDate" label="Date" rules={[{required:true}]}><Input type="date" max={TODAY()}/></Form.Item>
 <Form.Item name="bookingId" label="Booking"><Select allowClear options={(c?.bookings??[]).filter((b:any)=>b.machineId===mid).map((b:any)=>({value:b.id,label:`${b.documentNo} · ${b.activity}`}))}/></Form.Item>
 <Form.Item name="operatorId" label="Operator"><Select allowClear showSearch optionFilterProp="label" options={(c?.users??[]).map((u:any)=>({value:u.id,label:u.name}))}/></Form.Item>
 <Form.Item name="startMeter" label={`Opening ${km?'odometer (km)':'hour meter'}`} rules={[{required:true}]} extra={m?`Last verified ${m.currentMeter}`:undefined}><InputNumber min={0} step={0.1} className="full-width"/></Form.Item>
 <Form.Item name="endMeter" label={`Closing ${km?'odometer (km)':'hour meter'}`} rules={[{required:true}]}><InputNumber min={0} step={0.1} className="full-width"/></Form.Item>
 {km&&<Form.Item name="hours" label="Working hours"><InputNumber min={0} max={24} step={0.5} className="full-width"/></Form.Item>}
 <Form.Item name="idleHours" label="Idle hours"><InputNumber min={0} max={24} step={0.5} className="full-width"/></Form.Item>
 <Form.Item name="fuelLitres" label="Fuel consumed (L)" extra="Tank dip / top-up method"><InputNumber min={0} step={0.5} className="full-width"/></Form.Item></div>
 {m&&<Alert type={delta<0?'error':eff&&m.fuelNorm&&(eff>Number(m.fuelNorm)*1.2||eff<Number(m.fuelNorm)*0.8)?'warning':'info'} showIcon style={{marginBottom:12}} message={delta<0?'Closing is below opening — record a meter reset instead':`${delta.toFixed(1)} ${km?'km':'h'}${km&&hrsIn?` in ${hrsIn} h`:''} · ${eff?`${eff.toFixed(2)} L/${km?'km':'h'}`:'no fuel'}${m.fuelNorm?` (norm ${m.fuelNorm})`:''}`}/>}
 <Form.Item name="activity" label="Work done"><Input maxLength={300}/></Form.Item><Form.Item name="remarks" label="Remarks"><Input.TextArea rows={2} maxLength={1000}/></Form.Item>
 <Space><Button type="primary" htmlType="submit" loading={busy}>Save draft</Button><Button onClick={()=>nav(id?`/plant/fuel/${id}`:'/plant/fuel')}>Cancel</Button></Space></Form></Card></Space>;
}

export function LogDetail(){
 const {id}=useParams(),nav=useNavigate(),r=useQuery({queryKey:['machine-log',id],queryFn:()=>api(`/machine-logs/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 if(!d)return <Loading r={r} what="log"/>;
 const u=unit(d.meterUnit),abn=d.flags.some((f:string)=>['high_consumption','low_consumption','fuel_without_work'].includes(f));
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${d.machine.code}`} sub={`${day(d.logDate)} · ${d.activity||'Daily log'}`} crumbs={[CRUMB,{label:'Fuel consumption',to:'/plant/fuel'},{label:d.documentNo}]}
  actions={<Space wrap>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/plant/fuel/${id}/edit`)}>Edit draft</Button>}<Actions path={`/machine-logs/${id}`} record={d} cfg={{submit:{label:'Submit for verification'},approve:{label:'Verify log',primary:true,note:abn?'required':'optional',hint:abn?'Abnormal fuel use is flagged — record your review note.':undefined}}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Recorded'},{key:'in_review',label:'Site engineer'},{key:'approved',label:'Verified'}]} status={['returned','rejected'].includes(d.status)?'draft':d.status}/>
 {abn&&<Alert type="warning" showIcon message="Abnormal fuel usage" description={flags(d.flags)}/>}
 <RegisterOverview metrics={[{label:'Meter',value:`${d.startMeter} → ${d.endMeter}`,hint:u==='km'?'km':'hour meter'},{label:'Working hours',value:d.hours,hint:`Idle ${d.idleHours} h`},{label:'Fuel',value:`${d.fuelLitres} L`,hint:d.operatorName||'—'},{label:`L/${u}`,value:d.efficiency??'—',tone:abn?'amber':'green',hint:d.norm?`Norm ${d.norm} ±${d.tolerancePct}% (spec rev ${d.specRevision})`:'No norm in spec'}]}/>
 <Card className="card"><Descriptions bordered size="small" column={{xs:1,md:2}} items={[{label:'Machine',children:<Link to={`/plant/machines/${d.machine.id}`}>{d.machine.code} · {d.machine.name}</Link>},{label:'Booking',children:d.booking?<Link to={`/plant/schedule/${d.booking.id}`}>{d.booking.documentNo}</Link>:'—'},{label:'Project',children:d.projectCode},{label:'Remarks',children:d.remarks||'—'}]}/></Card>
 <Tabs items={[{key:'f',label:'Logsheet photo',children:<RecordAttachments record={d.id} entity={d.entityId} ownerType="plant.machinelog" editable={d.canEdit} basePath={`/plant/fuel/${id}`} backLabel="Back to log" title="Signed logsheet, meter photo"/>},{key:'a',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/></Space>;
}

export function ResetForm(){
 const {id}=useParams(),[sp]=useSearchParams(),[form]=Form.useForm(),nav=useNavigate();
 const ch=useQuery({queryKey:['machine-log-choices'],queryFn:()=>api('/machine-logs/choices')}),c=ch.data;
 const r=useQuery({queryKey:['machine-reset',id],queryFn:()=>api(`/machine-meter-resets/${id}`),enabled:!!id});useRecordContext(id,r.data?.projectId,undefined,r.data?.entityId);
 const {save,busy,error}=useSave('/machine-meter-resets','/plant/meter-resets',id,r.data?.version);
 const mid=Form.useWatch('machineId',form),m=(c?.machines??[]).find((x:any)=>x.id===mid);
 useEffect(()=>{if(r.data){const d=r.data;form.setFieldsValue({...d,machineId:d.machine.id,newReading:Number(d.newReading)});}},[r.data,form]);
 useEffect(()=>{const x=sp.get('machine');if(!id&&x&&!form.getFieldValue('machineId'))form.setFieldValue('machineId',x);},[id,sp,form]);
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Edit ${r.data?.documentNo??''}`:'Meter reset / correction'} sub="Reviewed by the maintenance checker. Replaced / rolled-over meters keep the hours already run since the last service; corrections move the reading and the next service due is recomputed and recorded." crumbs={[CRUMB,{label:'Fuel consumption',to:'/plant/fuel'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={(v:any)=>save(strs({...v},['newReading']))} initialValues={{kind:'meter_replaced',readingDate:TODAY()}}><div className="wo-form-grid">
 <Form.Item name="machineId" label="Machine" rules={[{required:true}]}><Select disabled={!!id} showSearch optionFilterProp="label" options={machineOptions(c?.machines)}/></Form.Item>
 <Form.Item name="kind" label="Kind"><Select options={opt(['meter_replaced','rollover','correction'],RESET)}/></Form.Item>
 <Form.Item name="readingDate" label="Date" rules={[{required:true}]}><Input type="date" max={TODAY()}/></Form.Item>
 <Form.Item name="newReading" label="New reading" rules={[{required:true}]} extra={m?`Current verified ${m.currentMeter}`:undefined}><InputNumber min={0} step={0.1} className="full-width"/></Form.Item></div>
 <Form.Item name="reason" label="Reason & evidence" rules={[{required:true}]}><Input.TextArea rows={3} maxLength={500} placeholder="Hour meter replaced after cluster failure — job card 44, photo attached"/></Form.Item>
 <Space><Button type="primary" htmlType="submit" loading={busy}>Save draft</Button><Button onClick={()=>nav(id?`/plant/meter-resets/${id}`:'/plant/fuel')}>Cancel</Button></Space></Form></Card></Space>;
}

export function ResetDetail(){
 const {id}=useParams(),nav=useNavigate(),r=useQuery({queryKey:['machine-reset',id],queryFn:()=>api(`/machine-meter-resets/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 if(!d)return <Loading r={r} what="meter reset"/>;
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${d.machine.code}`} sub={`${RESET[d.kind]} · ${day(d.readingDate)}`} crumbs={[CRUMB,{label:'Fuel consumption',to:'/plant/fuel'},{label:d.documentNo}]}
  actions={<Space wrap>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/plant/meter-resets/${id}/edit`)}>Edit draft</Button>}<Actions path={`/machine-meter-resets/${id}`} record={d} cfg={{submit:{label:'Submit for review'},approve:{label:'Approve reset'}}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Draft'},{key:'in_review',label:'Maintenance review'},{key:'approved',label:'Applied'}]} status={['returned','rejected'].includes(d.status)?'draft':d.status}/>
 <RegisterOverview metrics={[{label:'Reading',value:`${d.oldReading} → ${d.newReading}`,hint:RESET[d.kind]},{label:'Service due before',value:d.dueBefore??'—',hint:'Meter'},{label:'Service due after',value:d.dueAfter??'—',tone:'green',hint:'Recomputed on approval'},{label:'Applied',value:day(d.approvedAt),hint:d.status==='approved'?'Machine meter moved':'Pending'}]}/>
 <Card className="card"><Descriptions bordered size="small" column={1} items={[{label:'Machine',children:<Link to={`/plant/machines/${d.machine.id}`}>{d.machine.code} · {d.machine.name}</Link>},{label:'Reason',children:d.reason}]}/></Card>
 <Tabs items={[{key:'f',label:'Evidence',children:<RecordAttachments record={d.id} entity={d.entityId} ownerType="plant.meterreset" editable={d.canEdit} basePath={`/plant/meter-resets/${id}`} backLabel="Back to reset" title="Old / new meter photos, job card"/>},{key:'a',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/></Space>;
}

// ---- MC-06 downtime -----------------------------------------------------------------------------------------------------
export function Downtimes(){
 const {entity}=useCtx(),nav=useNavigate(),exp=useExport(),[search,setSearch]=useState(''),[status,setStatus]=useState<string>();
 const qs=qsOf({entity:entity?.id,search,status}),r=useQuery({queryKey:['machine-downtime',qs],queryFn:()=>api(`/machine-downtime?${qs}`)}),rows=r.data?.items??[];
 const hrs=rows.filter((x:any)=>x.status==='closed').reduce((a:number,x:any)=>a+Number(x.hours||0),0);
 return <Space direction="vertical" className="full-width"><PageHeader title="Machine downtime" sub="Open breakdown takes the machine out of booking and dispatch and lists affected bookings to release or reassign. Return to service is verified by the maintenance checker." crumbs={[CRUMB,{label:'Downtime'}]} actions={<Button danger type="primary" icon={<WarningOutlined/>} onClick={()=>nav('/plant/downtime/new')}>Report breakdown</Button>}/>
 <RegisterOverview loading={r.isLoading} metrics={[{label:'Open breakdowns',value:rows.filter((x:any)=>x.status==='open').length,tone:'amber',hint:'Machines down now'},{label:'Return to service',value:rows.filter((x:any)=>x.status==='in_review').length,hint:'Awaiting verification'},{label:'Bookings affected',value:rows.reduce((a:number,x:any)=>a+x.impacted.length,0),tone:'amber',hint:'Release or reassign'},{label:'Downtime (closed)',value:`${hrs.toFixed(1)} h`,hint:'In this list'}]}/>
 <Card className="card register-card"><RegisterToolbar title="Downtime register" count={rows.length} text={search} onSearch={setSearch} onRefresh={()=>r.refetch()} loading={r.isFetching} actions={<Button icon={<DownloadOutlined/>} onClick={()=>exp(`/machine-downtime/export?${qs}`,'machine-downtime.csv')}>Export CSV</Button>}><div className="register-filters"><Select aria-label="Status" allowClear placeholder="Any status" value={status} onChange={setStatus} options={opt(['open','in_review','closed'])}/></div></RegisterToolbar>
 <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" dataSource={rows} loading={r.isLoading} scroll={{x:1000}} columns={[{title:'Downtime',render:(_:any,x:any)=><DocCell to={`/plant/downtime/${x.id}`} d={x} sub={`${label(x.severity)} · ${label(x.cause)}`}/>},{title:'Machine',render:(_:any,x:any)=><MachineCell m={x.machine}/>},{title:'Fault',dataIndex:'fault'},{title:'From',dataIndex:'startAt',render:dt},{title:'Hours',dataIndex:'hours',align:'right' as const},{title:'Affected',render:(_:any,x:any)=>x.impacted.length?<Tag color="orange">{x.impacted.length} booking(s)</Tag>:'—'},{title:'State',dataIndex:'status',render:tag}]}/></Card></Space>;
}

export function DowntimeForm(){
 const [sp]=useSearchParams(),[form]=Form.useForm(),{message}=App.useApp(),nav=useNavigate(),[key]=useState(newKey),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const ch=useQuery({queryKey:['machine-downtime-choices'],queryFn:()=>api('/machine-downtime/choices')}),c=ch.data,mid=Form.useWatch('machineId',form);
 useEffect(()=>{const x=sp.get('machine');if(x)form.setFieldValue('machineId',x);},[sp,form]);
 const go=async(v:any)=>{setBusy(true);setError('');try{const d=await api('/machine-downtime',{method:'POST',body:nullify({...v,startAt:iso(v.startAt)},['bookingId']),idempotencyKey:key});message.warning('Breakdown reported — machine is out of dispatch');nav(`/plant/downtime/${d.id}`);}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 return <Space direction="vertical" className="full-width"><PageHeader title="Report breakdown" sub="Takes effect immediately: the machine is excluded from new bookings and dispatch until returned to service." crumbs={[CRUMB,{label:'Downtime',to:'/plant/downtime'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={go} initialValues={{severity:'breakdown',cause:'mechanical',startAt:dayjs().format('YYYY-MM-DDTHH:mm')}}><div className="wo-form-grid">
 <Form.Item name="machineId" label="Machine" rules={[{required:true}]}><Select showSearch optionFilterProp="label" options={machineOptions(c?.machines)}/></Form.Item>
 <Form.Item name="startAt" label="Stopped at" rules={[{required:true}]}><Input type="datetime-local"/></Form.Item>
 <Form.Item name="severity" label="Severity"><Select options={opt(c?.severity??['minor','major','breakdown'])}/></Form.Item><Form.Item name="cause" label="Cause"><Select options={opt(c?.causes??['mechanical'])}/></Form.Item>
 <Form.Item name="bookingId" label="During booking"><Select allowClear options={(c?.bookings??[]).filter((b:any)=>b.machineId===mid).map((b:any)=>({value:b.id,label:`${b.documentNo} · ${b.activity}`}))}/></Form.Item></div>
 <Form.Item name="fault" label="Fault" rules={[{required:true}]}><Input.TextArea rows={2} maxLength={500} placeholder="Swing motor hose burst — oil leak"/></Form.Item>
 <Space><Button type="primary" danger htmlType="submit" loading={busy}>Report breakdown</Button><Button onClick={()=>nav('/plant/downtime')}>Cancel</Button></Space></Form></Card></Space>;
}

export function DowntimeDetail(){
 const {id}=useParams(),nav=useNavigate(),r=useQuery({queryKey:['machine-downtime',id],queryFn:()=>api(`/machine-downtime/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 if(!d)return <Loading r={r} what="downtime"/>;
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${d.machine.code}`} sub={d.fault} crumbs={[CRUMB,{label:'Downtime',to:'/plant/downtime'},{label:d.documentNo}]}
  actions={<Space wrap>{d.canRepair&&<Button icon={<ToolOutlined/>} onClick={()=>nav(`/plant/repairs/new?machine=${d.machine.id}&downtime=${id}`)}>Open repair job</Button>}<Actions path={`/machine-downtime/${id}`} record={d} cfg={{
   restore:{label:'Return to service',primary:true,note:'optional',fields:[{name:'endAt',label:'Back in service at',type:'datetime',required:true,initial:dayjs().format('YYYY-MM-DDTHH:mm')},{name:'actionTaken',label:'Repair / action taken',type:'area',required:true,initial:d.actionTaken}]},
   update:{label:'Update fault',note:'none',fields:[{name:'fault',label:'Fault',type:'area',required:true,initial:d.fault},{name:'severity',label:'Severity',type:'select',options:opt(['minor','major','breakdown']),initial:d.severity},{name:'cause',label:'Cause',type:'select',options:opt(['mechanical','hydraulic','electrical','tyre_track','structural','accident','operator','other']),initial:d.cause},{name:'actionTaken',label:'Action so far',type:'area',initial:d.actionTaken}]},
   approve:{label:'Verify return to service',primary:true},cancel:{label:'Withdraw (logged by mistake)',danger:true,note:'required'}}}/></Space>}/>
 <DocSteps steps={[{key:'open',label:'Down'},{key:'in_review',label:'Return to service check'},{key:'closed',label:'Back in service'}]} status={d.status}/>
 {d.status==='open'&&<Alert type="error" showIcon message="Machine is down — excluded from booking and dispatch"/>}
 <RegisterOverview metrics={[{label:'Downtime',value:`${d.hours} h`,tone:d.status==='closed'?'green':'amber',hint:d.endAt?`${dt(d.startAt)} → ${dt(d.endAt)}`:`Since ${dt(d.startAt)}`},{label:'Severity',value:label(d.severity),hint:label(d.cause)},{label:'Affected bookings',value:d.impacted.length,tone:d.impacted.length?'amber':undefined,hint:'Release or reassign'},{label:'Repairs',value:d.repairs.length,hint:d.repairs.map((x:any)=>x.documentNo).join(', ')||'None'}]}/>
 {d.impacted.length>0&&<Card className="card" title="Affected bookings"><Table rowKey="id" size="small" pagination={false} dataSource={d.impacted} columns={[{title:'Booking',render:(_:any,b:any)=><Link to={`/plant/schedule/${b.id}`}>{b.documentNo}</Link>},{title:'Activity',dataIndex:'activity'},{title:'Project',dataIndex:'project'},{title:'Slot',render:(_:any,b:any)=>`${dt(b.startAt)} → ${dt(b.endAt)}`},{title:'State',dataIndex:'status',render:tag},{title:'',render:(_:any,b:any)=><Button size="small" onClick={()=>nav(`/plant/schedule/${b.id}`)}>Release / reassign</Button>}]}/></Card>}
 <Card className="card"><Descriptions bordered size="small" column={{xs:1,md:2}} items={[{label:'Machine',children:<Link to={`/plant/machines/${d.machine.id}`}>{d.machine.code} · {d.machine.name}</Link>},{label:'During booking',children:d.booking?<Link to={`/plant/schedule/${d.booking.id}`}>{d.booking.documentNo}</Link>:'—'},{label:'Fault',children:d.fault},{label:'Action taken',children:d.actionTaken||'—'},{label:'Repair jobs',children:d.repairs.length?<Space>{d.repairs.map((x:any)=><Link key={x.id} to={`/plant/repairs/${x.id}`}>{x.documentNo} ({label(x.status)})</Link>)}</Space>:'—'}]}/></Card>
 <Tabs items={[{key:'f',label:'Photos',children:<RecordAttachments record={d.id} entity={d.entityId} ownerType="plant.machinedowntime" editable={d.status==='open'} basePath={`/plant/downtime/${id}`} backLabel="Back to downtime" title="Fault photos, inspection note"/>},{key:'a',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/></Space>;
}

// ---- MC-07 fuel issue ---------------------------------------------------------------------------------------------------
export function FuelIssues(){
 const {entity}=useCtx(),nav=useNavigate(),exp=useExport(),[search,setSearch]=useState(''),[status,setStatus]=useState<string>(),[from,setFrom]=useState(dayjs().startOf('month').format('YYYY-MM-DD')),[to,setTo]=useState(TODAY());
 const qs=qsOf({entity:entity?.id,search,status}),r=useQuery({queryKey:['machine-fuel',qs],queryFn:()=>api(`/machine-fuel?${qs}`)}),rows=r.data?.items??[];
 const rec=useQuery({queryKey:['fuel-reconcile',entity?.id,from,to],queryFn:()=>api(`/machine-fuel/reconcile?${qsOf({entity:entity?.id,from,to})}`)});
 const issued=rows.filter((f:any)=>f.status==='posted');
 return <Space direction="vertical" className="full-width"><PageHeader title="Fuel issue" sub="Store keeper issues diesel from a QC-accepted stock lot to a machine; the store checker's approval posts ONE inventory debit at weighted average cost with the machine as cost dimension. Reconcile issue vs logged consumption." crumbs={[CRUMB,{label:'Fuel issue'}]} actions={<Button type="primary" icon={<FireOutlined/>} onClick={()=>nav('/plant/fuel-issue/new')}>Issue fuel</Button>}/>
 <RegisterOverview loading={r.isLoading} metrics={[{label:'Awaiting approval',value:rows.filter((f:any)=>f.status==='in_review').length,tone:'amber',hint:'Store checker (qty held)'},{label:'Issued',value:`${issued.reduce((a:number,f:any)=>a+Number(f.qty),0).toFixed(0)} L`,hint:`${issued.length} issues`},{label:'Fuel cost',value:inr(issued.reduce((a:number,f:any)=>a+Number(f.amount),0),0),hint:'Posted'},{label:'Variance flags',value:(rec.data?.items??[]).filter((x:any)=>x.flag).length,tone:'amber',hint:'Issue vs consumption > 10%'}]}/>
 <Card className="card register-card"><Tabs items={[{key:'i',label:'Issues',children:<><RegisterToolbar title="Fuel issues" count={rows.length} text={search} onSearch={setSearch} onRefresh={()=>r.refetch()} loading={r.isFetching} actions={<Button icon={<DownloadOutlined/>} onClick={()=>exp(`/machine-fuel/export?${qs}`,'machine-fuel-issues.csv')}>Export CSV</Button>}><div className="register-filters"><Select aria-label="Status" allowClear placeholder="Any status" value={status} onChange={setStatus} options={opt(['draft','in_review','posted','returned'])}/></div></RegisterToolbar>
 <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" dataSource={rows} loading={r.isLoading} scroll={{x:1000}} columns={[{title:'Issue',render:(_:any,f:any)=><DocCell to={`/plant/fuel-issue/${f.id}`} d={f} sub={day(f.issueDate)}/>},{title:'Machine',render:(_:any,f:any)=><MachineCell m={f.machine}/>},{title:'Fuel lot',render:(_:any,f:any)=><div className="vd-name"><span>{f.lot.item}</span><small>{f.lot.batch} · {f.lot.bin}</small></div>},{title:'Qty',render:(_:any,f:any)=>`${f.qty} ${f.lot.uom}`,align:'right' as const},{title:'Received by',dataIndex:'receiverName'},{title:'Amount',dataIndex:'amount',render:(v:any)=>inr(v),align:'right' as const},{title:'State',dataIndex:'status',render:tag}]}/></>},
  {key:'r',label:'Issue vs consumption',children:<><Space style={{marginBottom:12}} wrap><span>From</span><Input type="date" aria-label="Reconcile from" value={from} onChange={e=>setFrom(e.target.value)} style={{width:160}}/><span>To</span><Input type="date" aria-label="Reconcile to" value={to} onChange={e=>setTo(e.target.value)} style={{width:160}}/></Space>
  <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="machineId" dataSource={rec.data?.items??[]} loading={rec.isLoading} locale={{emptyText:<Empty description="No fuel issued or consumed in this period"/>}} columns={[{title:'Machine',render:(_:any,x:any)=><Link to={`/plant/machines/${x.machineId}`}>{x.machine} · {x.name}</Link>},{title:'Issued (L)',dataIndex:'issued',align:'right' as const},{title:'Consumed (L, verified logs)',dataIndex:'consumed',align:'right' as const},{title:'Variance (L)',dataIndex:'variance',align:'right' as const},{title:'%',dataIndex:'variancePct',align:'right' as const,render:(v:any)=>v??'—'},{title:'Hours',dataIndex:'hours',align:'right' as const},{title:'Cost',dataIndex:'amount',align:'right' as const,render:(v:any)=>inr(v,0)},{title:'',dataIndex:'flag',render:(v:boolean)=>v?<Tag color="red">Investigate</Tag>:<Tag color="green">OK</Tag>}]}/></>}]}/></Card></Space>;
}

export function FuelForm(){
 const {id}=useParams(),[sp]=useSearchParams(),[form]=Form.useForm(),nav=useNavigate(),[term,setTerm]=useState('');
 const ch=useQuery({queryKey:['machine-fuel-choices',term],queryFn:()=>api(`/machine-fuel/choices?${qsOf({search:term})}`)}),c=ch.data;
 const r=useQuery({queryKey:['machine-fuel-one',id],queryFn:()=>api(`/machine-fuel/${id}`),enabled:!!id});useRecordContext(id,r.data?.projectId,undefined,r.data?.entityId);
 const {save,busy,error}=useSave('/machine-fuel','/plant/fuel-issue',id,r.data?.version);
 const mid=Form.useWatch('machineId',form),lid=Form.useWatch('lotId',form),m=(c?.machines??[]).find((x:any)=>x.id===mid),lots=(c?.lots??[]).filter((l:any)=>!m||l.projectId===m.projectId),lot=lots.find((l:any)=>l.id===lid)??(lid&&r.data?.lot?.id===lid?r.data.lot:undefined);
 useEffect(()=>{if(r.data){const d=r.data;form.setFieldsValue({...d,machineId:d.machine.id,lotId:d.lot.id,receiverId:d.receiver?.id??null,qty:Number(d.qty),meterReading:d.meterReading?Number(d.meterReading):null});}},[r.data,form]);
 useEffect(()=>{const x=sp.get('machine');if(!id&&x&&!form.getFieldValue('machineId'))form.setFieldValue('machineId',x);},[id,sp,form]);
 const submit=(v:any)=>save(nullify(strs({...v},['qty','meterReading']),['receiverId','meterReading']));
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Edit ${r.data?.documentNo??''}`:'Issue fuel to machine'} sub="Only QC-accepted, unreserved stock of the machine's project store. Submitting holds the quantity until the store checker approves." crumbs={[CRUMB,{label:'Fuel issue',to:'/plant/fuel-issue'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={submit} initialValues={{issueDate:TODAY()}}><div className="wo-form-grid">
 <Form.Item name="machineId" label="Machine" rules={[{required:true}]}><Select disabled={!!id} showSearch optionFilterProp="label" options={machineOptions(c?.machines)}/></Form.Item>
 <Form.Item name="lotId" label="Fuel stock lot" rules={[{required:true}]} extra={lot?`Available ${lot.available} ${lot.uom}`:'Diesel / HSD lots of the machine project; search for others'}><Select showSearch filterOption={false} onSearch={setTerm} options={lots.map((l:any)=>({value:l.id,label:`${l.item} · ${l.batch} · ${l.available} ${l.uom}`}))} notFoundContent={<Empty description="No accepted stock — search by item"/>}/></Form.Item>
 <Form.Item name="qty" label={`Quantity${lot?` (${lot.uom})`:''}`} rules={[{required:true}]} extra={m?.tankLitres?`Tank ${m.tankLitres} L`:undefined}><InputNumber min={0.001} step={1} className="full-width"/></Form.Item>
 <Form.Item name="issueDate" label="Issue date" rules={[{required:true}]}><Input type="date" max={TODAY()}/></Form.Item>
 <Form.Item name="meterReading" label="Meter at fill" extra={m?`Last verified ${m.currentMeter}`:undefined}><InputNumber min={0} step={0.1} className="full-width"/></Form.Item>
 <Form.Item name="receiverId" label="Received by (operator)"><Select allowClear showSearch optionFilterProp="label" options={(c?.users??[]).map((u:any)=>({value:u.id,label:u.name}))}/></Form.Item><Form.Item name="receiverName" label="Receiver name (if not a user)"><Input maxLength={160}/></Form.Item></div>
 <Form.Item name="note" label="Note"><Input maxLength={500}/></Form.Item>
 <Space><Button type="primary" htmlType="submit" loading={busy}>Save draft</Button><Button onClick={()=>nav(id?`/plant/fuel-issue/${id}`:'/plant/fuel-issue')}>Cancel</Button></Space></Form></Card></Space>;
}

export function FuelDetail(){
 const {id}=useParams(),nav=useNavigate(),r=useQuery({queryKey:['machine-fuel-one',id],queryFn:()=>api(`/machine-fuel/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 if(!d)return <Loading r={r} what="fuel issue"/>;
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${d.machine.code}`} sub={`${d.qty} ${d.lot.uom} ${d.lot.item} · ${day(d.issueDate)}`} crumbs={[CRUMB,{label:'Fuel issue',to:'/plant/fuel-issue'},{label:d.documentNo}]}
  actions={<Space wrap>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/plant/fuel-issue/${id}/edit`)}>Edit draft</Button>}<PrintButton to={`/print/machine-fuel/${id}`} label="Fuel slip PDF"/><Actions path={`/machine-fuel/${id}`} record={d} cfg={{submit:{label:'Submit (hold stock)'},approve:{label:'Approve & post issue'}}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Draft'},{key:'in_review',label:'Store checker'},{key:'posted',label:'Posted'}]} status={['returned','rejected'].includes(d.status)?'draft':d.status}/>
 <RegisterOverview metrics={[{label:'Quantity',value:`${d.qty} ${d.lot.uom}`,hint:d.lot.item},{label:'Lot',value:d.lot.batch,hint:`${d.lot.bin} · available ${d.lot.available}`},{label:'Unit cost',value:d.status==='posted'?inr(d.unitCost):'—',hint:'Weighted average'},{label:'Amount',value:d.status==='posted'?inr(d.amount,0):'—',tone:d.status==='posted'?'green':undefined,hint:d.postedAt?`Posted ${dt(d.postedAt)}`:'Posted on approval'}]}/>
 <Card className="card"><Descriptions bordered size="small" column={{xs:1,md:2}} items={[{label:'Machine',children:<Link to={`/plant/machines/${d.machine.id}`}>{d.machine.code} · {d.machine.name}</Link>},{label:'Project',children:d.projectCode},{label:'Received by',children:d.receiverName},{label:'Meter at fill',children:d.meterReading??'—'},{label:'Note',children:d.note||'—'}]}/></Card>
 <Tabs items={[{key:'f',label:'Documents',children:<RecordAttachments record={d.id} entity={d.entityId} ownerType="plant.fuelissue" editable={d.canEdit} basePath={`/plant/fuel-issue/${id}`} backLabel="Back to fuel issue" title="Signed fuel slip, meter photo"/>},{key:'a',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/></Space>;
}

// ---- MC-08 repairs ------------------------------------------------------------------------------------------------------
export function Repairs(){
 const {entity}=useCtx(),nav=useNavigate(),exp=useExport(),[search,setSearch]=useState(''),[status,setStatus]=useState<string>();
 const qs=qsOf({entity:entity?.id,search,status}),r=useQuery({queryKey:['machine-repairs',qs],queryFn:()=>api(`/machine-repairs?${qs}`)}),rows=r.data?.items??[];
 return <Space direction="vertical" className="full-width"><PageHeader title="Repair & maintenance" sub="Fault → estimate (PM approval) → spares issued from stock → work recorded with service-readiness outcome → maintenance checker verifies and closes; a fit outcome returns the machine to service." crumbs={[CRUMB,{label:'Repair & maintenance'}]} actions={<Button type="primary" icon={<ToolOutlined/>} onClick={()=>nav('/plant/repairs/new')}>Open repair job</Button>}/>
 <RegisterOverview loading={r.isLoading} metrics={[{label:'Estimate approval',value:rows.filter((x:any)=>x.status==='in_review').length,tone:'amber',hint:'PM'},{label:'In progress',value:rows.filter((x:any)=>['approved','in_progress'].includes(x.status)).length,hint:'Parts / work'},{label:'Awaiting verification',value:rows.filter((x:any)=>x.status==='completed').length,tone:'amber',hint:'Maintenance checker'},{label:'Repair cost (closed)',value:inr(rows.filter((x:any)=>x.status==='closed').reduce((a:number,x:any)=>a+Number(x.totals.total),0),0),hint:'Parts + labour'}]}/>
 <Card className="card register-card"><RegisterToolbar title="Repair jobs" count={rows.length} text={search} onSearch={setSearch} onRefresh={()=>r.refetch()} loading={r.isFetching} actions={<Button icon={<DownloadOutlined/>} onClick={()=>exp(`/machine-repairs/export?${qs}`,'machine-repairs.csv')}>Export CSV</Button>}><div className="register-filters"><Select aria-label="Status" allowClear placeholder="Any status" value={status} onChange={setStatus} options={opt(['draft','in_review','approved','in_progress','completed','closed'])}/></div></RegisterToolbar>
 <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" dataSource={rows} loading={r.isLoading} scroll={{x:1000}} columns={[{title:'Job',render:(_:any,x:any)=><DocCell to={`/plant/repairs/${x.id}`} d={x} sub={x.vendor?.name??'In-house'}/>},{title:'Machine',render:(_:any,x:any)=><MachineCell m={x.machine}/>},{title:'Fault',dataIndex:'fault'},{title:'Estimate',render:(_:any,x:any)=>inr(x.totals.estimate,0),align:'right' as const},{title:'Actual',render:(_:any,x:any)=>inr(x.totals.total,0),align:'right' as const},{title:'Readiness',dataIndex:'readiness',render:(v:string)=>v?<Tag color={v==='fit'?'green':v==='not_fit'?'red':'gold'}>{READY[v]}</Tag>:'—'},{title:'State',dataIndex:'status',render:tag}]}/></Card></Space>;
}

export function RepairForm(){
 const {id}=useParams(),[sp]=useSearchParams(),[form]=Form.useForm(),nav=useNavigate();
 const ch=useQuery({queryKey:['machine-repair-choices'],queryFn:()=>api('/machine-repairs/choices')}),c=ch.data,mid=Form.useWatch('machineId',form);
 const r=useQuery({queryKey:['machine-repair',id],queryFn:()=>api(`/machine-repairs/${id}`),enabled:!!id});useRecordContext(id,r.data?.projectId,undefined,r.data?.entityId);
 const {save,busy,error}=useSave('/machine-repairs','/plant/repairs',id,r.data?.version);
 useEffect(()=>{if(r.data){const d=r.data;form.setFieldsValue({...d,machineId:d.machine.id,downtimeId:d.downtime?.id??null,vendorId:d.vendor?.id??null,estimateParts:Number(d.estimateParts),estimateLabour:Number(d.estimateLabour)});}},[r.data,form]);
 useEffect(()=>{if(!id){const x=sp.get('machine'),y=sp.get('downtime');if(x&&!form.getFieldValue('machineId'))form.setFieldValue('machineId',x);if(y)form.setFieldValue('downtimeId',y);}},[id,sp,form]);
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Edit ${r.data?.documentNo??''}`:'Open repair job'} sub="The estimate goes to the PM. While the job is under approval or work, a holding job keeps the machine out of dispatch." crumbs={[CRUMB,{label:'Repair & maintenance',to:'/plant/repairs'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={(v:any)=>save(nullify(strs({...v},['estimateParts','estimateLabour']),['downtimeId','vendorId']))} initialValues={{holdsMachine:true,estimateParts:0,estimateLabour:0}}><div className="wo-form-grid">
 <Form.Item name="machineId" label="Machine" rules={[{required:true}]}><Select disabled={!!id} showSearch optionFilterProp="label" options={machineOptions(c?.machines)}/></Form.Item>
 <Form.Item name="downtimeId" label="From breakdown"><Select allowClear options={(c?.downtime??[]).filter((x:any)=>x.machineId===mid).map((x:any)=>({value:x.id,label:`${x.documentNo} · ${x.fault}`}))}/></Form.Item>
 <Form.Item name="vendorId" label="Repair vendor"><Select allowClear showSearch optionFilterProp="label" options={(c?.vendors??[]).map((v:any)=>({value:v.id,label:v.name}))} placeholder="In-house"/></Form.Item>
 <Form.Item name="holdsMachine" label="Hold machine (no dispatch)" valuePropName="checked"><Switch/></Form.Item>
 <Form.Item name="estimateParts" label="Estimate — parts (₹)"><InputNumber min={0} className="full-width"/></Form.Item><Form.Item name="estimateLabour" label="Estimate — labour / service (₹)"><InputNumber min={0} className="full-width"/></Form.Item></div>
 <Form.Item name="fault" label="Fault / repair scope" rules={[{required:true}]}><Input.TextArea rows={3} maxLength={500}/></Form.Item>
 <Space><Button type="primary" htmlType="submit" loading={busy}>Save draft</Button><Button onClick={()=>nav(id?`/plant/repairs/${id}`:'/plant/repairs')}>Cancel</Button></Space></Form></Card></Space>;
}

export function RepairDetail(){
 const {id}=useParams(),nav=useNavigate(),[term,setTerm]=useState('');
 const r=useQuery({queryKey:['machine-repair',id],queryFn:()=>api(`/machine-repairs/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 const lots=useQuery({queryKey:['repair-lots',id,term],queryFn:()=>api(`/machine-repairs/${id}/lots?${qsOf({search:term})}`),enabled:!!d&&(d.permittedTransitions??[]).includes('issue_part')});
 if(!d)return <Loading r={r} what="repair job"/>;
 const t=d.totals;
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${d.machine.code}`} sub={d.fault} crumbs={[CRUMB,{label:'Repair & maintenance',to:'/plant/repairs'},{label:d.documentNo}]}
  actions={<Space wrap>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/plant/repairs/${id}/edit`)}>Edit draft</Button>}<PrintButton to={`/print/machine-repair/${id}`} label="Job card PDF"/><Actions path={`/machine-repairs/${id}`} record={d} cfg={{
   submit:{label:'Submit estimate'},approve:{label:'Approve estimate'},start:{label:'Start work',note:'optional'},
   issue_part:{label:'Issue spare part',note:'optional',fields:[{name:'lotId',label:'Spare part stock lot',type:'select',required:true,options:(lots.data?.items??[]).map((l:any)=>({value:l.id,label:`${l.item} · ${l.batch} · ${l.available} ${l.uom}`}))},{name:'qty',label:'Quantity',type:'number',required:true}]},
   complete:{label:'Complete work',primary:true,note:'optional',fields:[{name:'workDone',label:'Work done',type:'area',required:true,initial:d.workDone},{name:'labourCost',label:'Labour / service charge (₹)',type:'number',initial:Number(d.labourCost)},{name:'outsidePartsCost',label:'Vendor-supplied parts (₹)',type:'number',initial:Number(d.outsidePartsCost)},{name:'vendorInvoice',label:'Vendor invoice',initial:d.vendorInvoice},{name:'readiness',label:'Service readiness',type:'select',required:true,options:opt(['fit','fit_restricted','not_fit'],READY)},{name:'readinessNote',label:'Restriction / reason (if not fully fit)',type:'area'}]},
   verify:{label:'Verify & close',primary:true,note:'optional',hint:d.readiness==='fit'||d.readiness==='fit_restricted'?'Closing returns the linked breakdown to service.':undefined},rework:{label:'Send back for rework',note:'required'}}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Estimate'},{key:'in_review',label:'PM approval'},{key:'in_progress',label:'Work & parts'},{key:'completed',label:'Readiness check'},{key:'closed',label:'Verified'}]} status={d.status==='approved'?'in_progress':['returned','rejected'].includes(d.status)?'draft':d.status}/>
 {d.holdsMachine&&['in_review','approved','in_progress','completed'].includes(d.status)&&<Alert type="warning" showIcon message="This job holds the machine — it cannot be booked or dispatched until verified."/>}
 <RegisterOverview metrics={[{label:'Estimate',value:inr(t.estimate,0),hint:`Parts ${inr(d.estimateParts,0)} · labour ${inr(d.estimateLabour,0)}`},{label:'Parts',value:inr(t.parts,0),hint:`From stock ${inr(t.partsIssued,0)}`},{label:'Labour',value:inr(t.labour,0),hint:d.vendorInvoice||'—'},{label:'Total',value:inr(t.total,0),tone:Number(t.variance)>0?'amber':'green',hint:`Variance ${inr(t.variance,0)}`}]}/>
 <Card className="card"><Descriptions bordered size="small" column={{xs:1,md:2}} items={[{label:'Machine',children:<Link to={`/plant/machines/${d.machine.id}`}>{d.machine.code} · {d.machine.name}</Link>},{label:'Breakdown',children:d.downtime?<Link to={`/plant/downtime/${d.downtime.id}`}>{d.downtime.documentNo} ({label(d.downtime.status)})</Link>:'—'},{label:'Vendor',children:d.vendor?.name??'In-house'},{label:'Work done',children:d.workDone||'—'},{label:'Readiness',children:d.readiness?<>{READY[d.readiness]}{d.readinessNote?` — ${d.readinessNote}`:''}</>:'—'},{label:'Completed',children:d.completedAt?`${dt(d.completedAt)} by ${d.completedBy}`:'—'},{label:'Verified',children:d.verifiedAt?`${dt(d.verifiedAt)} by ${d.verifiedBy}${d.verifyNote?` — ${d.verifyNote}`:''}`:'—'}]}/></Card>
 {(d.permittedTransitions??[]).includes('issue_part')&&<Input.Search aria-label="Find spare part" placeholder="Find spare part stock (item / batch)…" allowClear onSearch={setTerm} style={{maxWidth:420}}/>}
 <Tabs items={[{key:'p',label:`Spares issued (${d.parts.length})`,children:<Card className="card"><Table rowKey="id" size="small" pagination={false} dataSource={d.parts} locale={{emptyText:<Empty description="No spares issued from stock"/>}} columns={[{title:'Item',render:(_:any,p:any)=><div className="vd-name"><span>{p.lot.item}</span><small>{p.lot.batch}</small></div>},{title:'Qty',render:(_:any,p:any)=>`${p.qty} ${p.lot.uom}`,align:'right' as const},{title:'Unit cost',dataIndex:'unitCost',align:'right' as const,render:(v:any)=>inr(v)},{title:'Amount',dataIndex:'amount',align:'right' as const,render:(v:any)=>inr(v)},{title:'Issued',render:(_:any,p:any)=>`${dt(p.at)} · ${p.by}`}]}/></Card>},
  {key:'f',label:'Job card & invoices',children:<RecordAttachments record={d.id} entity={d.entityId} ownerType="plant.repairjob" editable={['draft','returned','rejected','approved','in_progress','completed'].includes(d.status)} basePath={`/plant/repairs/${id}`} backLabel="Back to repair" title="Estimate, job card, vendor invoice, trial-run note"/>},{key:'a',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/></Space>;
}

// ---- MC-09 servicing ----------------------------------------------------------------------------------------------------
export function Services(){
 const {entity}=useCtx(),nav=useNavigate(),[search,setSearch]=useState(''),[status,setStatus]=useState<string>();
 const qs=qsOf({entity:entity?.id,search,status}),r=useQuery({queryKey:['machine-services',qs],queryFn:()=>api(`/machine-services?${qs}`)}),rows=r.data?.items??[];
 const due=useQuery({queryKey:['machine-service-due',entity?.id],queryFn:()=>api(`/machine-services/due?${qsOf({entity:entity?.id})}`)}),dues=due.data?.items??[];
 return <Space direction="vertical" className="full-width"><PageHeader title="Machine servicing" sub="Next service is computed from meter and / or calendar thresholds. Completing the checklist and verification resets the next due; meter corrections go through a reviewed meter reset." crumbs={[CRUMB,{label:'Servicing'}]} actions={<Button type="primary" icon={<FileDoneOutlined/>} onClick={()=>nav('/plant/servicing/new')}>Log service</Button>}/>
 <RegisterOverview loading={r.isLoading||due.isLoading} metrics={[{label:'Overdue',value:dues.filter((x:any)=>x.service.state==='overdue').length,tone:'amber',hint:'Meter or calendar passed'},{label:'Due soon',value:dues.filter((x:any)=>x.service.state==='due').length,hint:'Within 10% / 7 days'},{label:'Awaiting verification',value:rows.filter((x:any)=>x.status==='in_review').length,hint:'Maintenance checker'},{label:'Completed',value:rows.filter((x:any)=>x.status==='closed').length,tone:'green',hint:'Verified services'}]}/>
 <Card className="card register-card"><Tabs items={[{key:'d',label:`Due list (${dues.length})`,children:<Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" dataSource={dues} loading={due.isLoading} locale={{emptyText:<Empty description="No service due"/>}} columns={[{title:'Machine',render:(_:any,m:any)=><MachineCell m={m}/>},{title:'Meter now',render:(_:any,m:any)=>num(m.currentMeter,unit(m.meterUnit))},{title:'Next due',render:(_:any,m:any)=><div className="vd-name"><span>{m.service.nextMeter?num(m.service.nextMeter,unit(m.meterUnit)):'—'}</span><small>{day(m.service.nextOn)}</small></div>},{title:'State',render:(_:any,m:any)=><Tag color={m.service.state==='overdue'?'red':'gold'}>{label(m.service.state)} · {m.service.basis.join(' + ')}</Tag>},{title:'Last service',render:(_:any,m:any)=>`${num(m.lastServiceMeter)} on ${day(m.lastServiceOn)}`},{title:'',render:(_:any,m:any)=>m.open?<Link to={`/plant/servicing/${m.open.id}`}>{m.open.documentNo}</Link>:<Button size="small" onClick={()=>nav(`/plant/servicing/new?machine=${m.id}`)}>Log service</Button>}]}/>},
  {key:'s',label:'Service records',children:<><RegisterToolbar title="Service records" count={rows.length} text={search} onSearch={setSearch} onRefresh={()=>r.refetch()} loading={r.isFetching}><div className="register-filters"><Select aria-label="Status" allowClear placeholder="Any status" value={status} onChange={setStatus} options={opt(['draft','in_review','returned','closed'])}/></div></RegisterToolbar>
  <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" dataSource={rows} loading={r.isLoading} scroll={{x:1000}} columns={[{title:'Service',render:(_:any,x:any)=><DocCell to={`/plant/servicing/${x.id}`} d={x} sub={x.serviceType}/>},{title:'Machine',render:(_:any,x:any)=><MachineCell m={x.machine}/>},{title:'Due',render:(_:any,x:any)=>`${x.dueMeter??'—'} / ${day(x.dueOn)}`},{title:'Done',render:(_:any,x:any)=>`${x.meterAtService??'—'} on ${day(x.doneOn)}`},{title:'Next',render:(_:any,x:any)=>x.status==='closed'?`${x.nextMeter??'—'} / ${day(x.nextOn)}`:'—'},{title:'Cost',dataIndex:'cost',align:'right' as const,render:(v:any)=>inr(v,0)},{title:'State',dataIndex:'status',render:tag}]}/></>}]}/></Card></Space>;
}

export function ServiceForm(){
 const {id}=useParams(),[sp]=useSearchParams(),[form]=Form.useForm(),nav=useNavigate(),[list,setList]=useState<any[]>([]);
 const ch=useQuery({queryKey:['machine-service-choices'],queryFn:()=>api('/machine-services/choices')}),c=ch.data;
 const r=useQuery({queryKey:['machine-service',id],queryFn:()=>api(`/machine-services/${id}`),enabled:!!id});useRecordContext(id,r.data?.projectId,undefined,r.data?.entityId);
 const {save,busy,error}=useSave('/machine-services','/plant/servicing',id,r.data?.version);
 const mid=Form.useWatch('machineId',form),m=(c?.machines??[]).find((x:any)=>x.id===mid);
 useEffect(()=>{if(r.data){const d=r.data;form.setFieldsValue({...d,machineId:d.machine.id,vendorId:d.vendor?.id??null,cost:Number(d.cost),meterAtService:d.meterAtService?Number(d.meterAtService):null});setList(d.checklist);}},[r.data,form]);
 useEffect(()=>{const x=sp.get('machine');if(!id&&x&&!form.getFieldValue('machineId'))form.setFieldValue('machineId',x);},[id,sp,form]);
 useEffect(()=>{if(!id&&m){setList(m.checklist.map((x:any)=>({...x})));form.setFieldsValue({meterAtService:Number(m.currentMeter)});}},[id,m,form]);
 const setRow=(i:number,k:string,v:any)=>setList(l=>l.map((x,j)=>j===i?{...x,[k]:v}:x));
 const submit=(v:any)=>save(nullify(strs({...v,checklist:list},['cost','meterAtService']),['vendorId','plannedOn','doneOn','meterAtService']));
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Edit ${r.data?.documentNo??''}`:'Log machine service'} sub="Every checklist item needs OK / attention / N/A; attention needs a remark. The maintenance checker verifies and the next due is recalculated." crumbs={[CRUMB,{label:'Servicing',to:'/plant/servicing'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={submit} initialValues={{doneOn:TODAY(),cost:0}}><div className="wo-form-grid">
 <Form.Item name="machineId" label="Machine" rules={[{required:true}]}><Select disabled={!!id} showSearch optionFilterProp="label" options={machineOptions(c?.machines)}/></Form.Item>
 <Form.Item name="serviceType" label="Service" rules={[{required:true}]}><Input maxLength={60} placeholder="250-hour service"/></Form.Item>
 <Form.Item name="plannedOn" label="Planned on"><Input type="date"/></Form.Item><Form.Item name="doneOn" label="Done on"><Input type="date" max={TODAY()}/></Form.Item>
 <Form.Item name="meterAtService" label="Meter at service" extra={m?`Last verified ${m.currentMeter} · due ${m.service?.nextMeter??'—'} / ${day(m.service?.nextOn)}`:undefined}><InputNumber min={0} step={0.1} className="full-width"/></Form.Item>
 <Form.Item name="vendorId" label="Service vendor"><Select allowClear showSearch optionFilterProp="label" options={(c?.vendors??[]).map((v:any)=>({value:v.id,label:v.name}))} placeholder="In-house"/></Form.Item>
 <Form.Item name="cost" label="Cost (₹)"><InputNumber min={0} className="full-width"/></Form.Item></div>
 <Card size="small" title="Service checklist" className="nested-card"><Table rowKey={(x:any)=>x.item} size="small" pagination={false} dataSource={list} locale={{emptyText:<Empty description="Choose a machine"/>}} columns={[{title:'Item',dataIndex:'item'},{title:'Result',render:(_:any,x:any,i:number)=><Radio.Group aria-label={`Result ${x.item}`} size="small" optionType="button" value={x.result} onChange={e=>setRow(i,'result',e.target.value)} options={[{value:'ok',label:'OK'},{value:'attention',label:'Attention'},{value:'na',label:'N/A'}]}/>},{title:'Remark',render:(_:any,x:any,i:number)=><Input aria-label={`Remark ${x.item}`} size="small" value={x.remark} status={x.result==='attention'&&!x.remark?'error':undefined} onChange={e=>setRow(i,'remark',e.target.value)}/>}]}/>
 {list.length>0&&<Button size="small" style={{marginTop:8}} onClick={()=>setList(l=>l.map(x=>({...x,result:x.result||'ok'})))}>Mark remaining OK</Button>}</Card>
 <Form.Item name="remarks" label="Remarks"><Input.TextArea rows={2} maxLength={1000}/></Form.Item>
 <Space><Button type="primary" htmlType="submit" loading={busy}>Save</Button><Button onClick={()=>nav(id?`/plant/servicing/${id}`:'/plant/servicing')}>Cancel</Button></Space></Form></Card></Space>;
}

export function ServiceDetail(){
 const {id}=useParams(),nav=useNavigate(),r=useQuery({queryKey:['machine-service',id],queryFn:()=>api(`/machine-services/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 if(!d)return <Loading r={r} what="service"/>;
 const u=unit(d.meterUnit);
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${d.machine.code}`} sub={d.serviceType} crumbs={[CRUMB,{label:'Servicing',to:'/plant/servicing'},{label:d.documentNo}]}
  actions={<Space wrap>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/plant/servicing/${id}/edit`)}>Update</Button>}<PrintButton to={`/print/machine-service/${id}`} label="Service report PDF"/><Actions path={`/machine-services/${id}`} record={d} cfg={{submit:{label:'Submit for verification'},approve:{label:'Verify service'}}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Recorded'},{key:'in_review',label:'Maintenance checker'},{key:'closed',label:'Verified'}]} status={['returned','rejected'].includes(d.status)?'draft':d.status}/>
 <RegisterOverview metrics={[{label:'Was due',value:d.dueMeter?num(d.dueMeter,u):day(d.dueOn),hint:d.dueBasis?`Basis: ${d.dueBasis}`:'No plan'},{label:'Done at',value:d.meterAtService?num(d.meterAtService,u):'—',hint:day(d.doneOn)},{label:'Next due',value:d.nextMeter?num(d.nextMeter,u):day(d.nextOn),tone:d.status==='closed'?'green':undefined,hint:d.status==='closed'?day(d.nextOn):'Set on verification'},{label:'Cost',value:inr(d.cost,0),hint:d.vendor?.name??'In-house'}]}/>
 <Card className="card" title="Checklist"><Table rowKey="item" size="small" pagination={false} dataSource={d.checklist} columns={[{title:'Item',dataIndex:'item'},{title:'Result',dataIndex:'result',render:(v:string)=>v?<Tag color={v==='ok'?'green':v==='attention'?'orange':'default'}>{v==='na'?'N/A':label(v)}</Tag>:<Tag>Pending</Tag>},{title:'Remark',dataIndex:'remark'}]}/></Card>
 <Tabs items={[{key:'f',label:'Documents',children:<RecordAttachments record={d.id} entity={d.entityId} ownerType="plant.servicerecord" editable={d.canEdit} basePath={`/plant/servicing/${id}`} backLabel="Back to service" title="Service report, invoice"/>},{key:'a',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/></Space>;
}

// ---- PDFs ---------------------------------------------------------------------------------------------------------------
export function MachineCardPrint(){
 const {id}=useParams(),r=useQuery({queryKey:['machine',id],queryFn:()=>api(`/machines/${id}`)}),d=r.data;
 if(!d)return <PrintState query={r} ready={false}/>;
 const u=unit(d.meterUnit);
 return <PrintDoc back={{to:`/plant/machines/${id}`,label:'Back to machine'}} docTitle={`Machine card ${d.code}`} title="MACHINE HISTORY CARD" entityId={d.entityId} projectId={d.projectId} watermark={d.status!=='active'?label(d.status):undefined}
  meta={[['Machine',`${d.code} · ${d.name}`],['Category',d.categoryLabel],['Make / model',`${d.make||'—'} / ${d.modelNo||'—'}`],['Serial / RTO',`${d.serialNo||'—'} / ${d.registrationNo||'—'}`],['Ownership',d.ownership==='owned'?`Owned · asset ${d.asset?.tag}`:`Hired · ${d.vendor?.name} · ${d.agreementRef} to ${day(d.rentalTo)}`],['Home project',d.projectCode],['Meter',`${d.currentMeter} ${u}`],['Load test',d.loadTestRequired?`${d.loadTestCert||'—'} to ${day(d.loadTestValidTo)}`:'N/A'],['Fitness / insurance',`${d.fitnessRequired?day(d.fitnessValidTo):'N/A'} / ${day(d.insuranceValidTo)}`],['Next service',`${d.service?.nextMeter??'—'} ${u} / ${day(d.service?.nextOn)}`]]}
  tables={[{title:'Repairs',cols:[{title:'Job',render:x=>x.documentNo},{title:'Fault',render:x=>x.fault},{title:'Readiness',render:x=>x.readiness?READY[x.readiness]:'—'},{title:'Cost',right:true,render:x=>inr(x.total)}],rows:d.repairs.slice(0,15),empty:'No repairs'},
   {title:'Services',cols:[{title:'Service',render:x=>x.documentNo},{title:'Type',render:x=>x.type},{title:'Done on',render:x=>day(x.doneOn)},{title:'Meter',right:true,render:x=>x.meter??'—'}],rows:d.services.slice(0,15),empty:'No services'},
   {title:'Breakdowns',cols:[{title:'Downtime',render:x=>x.documentNo},{title:'Fault',render:x=>x.fault},{title:'From',render:x=>dt(x.startAt)},{title:'Hours',right:true,render:x=>x.hours??'open'}],rows:d.downtimes.slice(0,15),empty:'No breakdowns'}]}
  signs={[{role:'Plant in-charge',name:d.custodian?.name},{role:'Activated by (PM)',name:approverOf(d)},{role:'Plant engineer'}]}/>;
}

export function LogbookPrint(){
 const {id}=useParams(),[sp]=useSearchParams(),month=sp.get('month')??dayjs().format('YYYY-MM'),from=dayjs(month+'-01'),to=from.endOf('month');
 const m=useQuery({queryKey:['machine',id],queryFn:()=>api(`/machines/${id}`)}),r=useQuery({queryKey:['machine-logbook',id,month],queryFn:()=>api(`/machine-logs?machine=${id}&from=${from.format('YYYY-MM-DD')}&to=${to.format('YYYY-MM-DD')}`)});
 if(!m.data||!r.data)return <PrintState query={m.error?m:r} ready={false}/>;
 const d=m.data,rows=[...r.data.items].reverse(),ok=rows.filter((l:any)=>l.status==='approved'),hrs=ok.reduce((a:number,l:any)=>a+Number(l.hours),0),fuel=ok.reduce((a:number,l:any)=>a+Number(l.fuelLitres),0),u=unit(d.meterUnit);
 return <PrintDoc landscape back={{to:`/plant/machines/${id}`,label:'Back to machine'}} docTitle={`Logbook ${d.code} ${from.format('MMM YYYY')}`} title="MACHINE LOGBOOK" entityId={d.entityId} projectId={d.projectId}
  meta={[['Machine',`${d.code} · ${d.name}`],['Month',from.format('MMMM YYYY')],['Ownership',d.ownership==='owned'?`Owned (${d.asset?.tag})`:`Hired · ${d.vendor?.name}`],['Fuel norm',d.spec?.fuelNorm?`${d.spec.fuelNorm} L/${u}`:'—']]}
  tables={[{cols:[{title:'Date',render:l=>day(l.logDate)},{title:'Log',render:l=>l.documentNo},{title:'Work done',render:l=>l.activity||'—'},{title:'Operator',render:l=>l.operatorName||'—'},{title:'Opening',right:true,render:l=>l.startMeter},{title:'Closing',right:true,render:l=>l.endMeter},{title:'Hours',right:true,render:l=>l.hours},{title:'Idle',right:true,render:l=>l.idleHours},{title:'Fuel (L)',right:true,render:l=>l.fuelLitres},{title:`L/${u}`,right:true,render:l=>l.efficiency??'—'},{title:'Status',render:l=>label(l.status)}],rows,empty:'No logs this month'}]}
  totals={[['Verified working hours',hrs.toFixed(1)],['Fuel consumed (verified)',`${fuel.toFixed(1)} L`],['Average',hrs?`${(fuel/hrs).toFixed(2)} L/h`:'—',true]]}
  signs={[{role:'Operator'},{role:'Site engineer (verified)'},{role:'Plant in-charge',name:d.custodian?.name}]}/>;
}

export function FuelSlipPrint(){
 const {id}=useParams(),r=useQuery({queryKey:['machine-fuel-one',id],queryFn:()=>api(`/machine-fuel/${id}`)}),d=r.data;
 if(!d)return <PrintState query={r} ready={false}/>;
 return <PrintDoc back={{to:`/plant/fuel-issue/${id}`,label:'Back to fuel issue'}} docTitle={`Fuel issue ${d.documentNo}`} title="FUEL ISSUE SLIP" entityId={d.entityId} projectId={d.projectId} watermark={d.status!=='posted'?label(d.status):undefined}
  meta={[['Slip no.',d.documentNo],['Date',day(d.issueDate)],['Machine',`${d.machine.code} · ${d.machine.name}`],['Project',d.projectCode],['Fuel',d.lot.item],['Lot / bin',`${d.lot.batch} / ${d.lot.bin}`],['Quantity',`${d.qty} ${d.lot.uom}`],['Meter at fill',d.meterReading??'—'],['Received by',d.receiverName],['Status',label(d.status)]]}
  totals={[['Unit cost (weighted average)',inr(d.unitCost)],['Amount',inr(d.amount),true]]} notes={d.note||undefined}
  signs={[{role:'Issued by (store keeper)',name:d.createdBy},{role:'Approved by (store checker)',name:approverOf(d)},{role:'Received by (operator)',name:d.receiverName}]}/>;
}

export function RepairCardPrint(){
 const {id}=useParams(),r=useQuery({queryKey:['machine-repair',id],queryFn:()=>api(`/machine-repairs/${id}`)}),d=r.data;
 if(!d)return <PrintState query={r} ready={false}/>;
 return <PrintDoc back={{to:`/plant/repairs/${id}`,label:'Back to repair'}} docTitle={`Repair job ${d.documentNo}`} title="MACHINE REPAIR JOB CARD" entityId={d.entityId} projectId={d.projectId} watermark={d.status!=='closed'?label(d.status):undefined}
  meta={[['Job no.',d.documentNo],['Machine',`${d.machine.code} · ${d.machine.name}`],['Breakdown',d.downtime?.documentNo??'—'],['Vendor',d.vendor?.name??'In-house'],['Started',dt(d.startedAt)],['Completed',dt(d.completedAt)],['Readiness',d.readiness?READY[d.readiness]:'—'],['Status',label(d.status)]]}
  intro={<><b>Fault:</b> {d.fault}<br/><b>Work done:</b> {d.workDone||'—'}{d.readinessNote&&<><br/><b>Restriction:</b> {d.readinessNote}</>}</>}
  tables={[{title:'Spares issued from stock',cols:[{title:'Item',render:p=>p.lot.item},{title:'Batch',render:p=>p.lot.batch},{title:'Qty',right:true,render:p=>`${p.qty} ${p.lot.uom}`},{title:'Rate',right:true,render:p=>inr(p.unitCost)},{title:'Amount',right:true,render:p=>inr(p.amount)}],rows:d.parts,empty:'No spares from stock'}]}
  totals={[['Estimate',inr(d.totals.estimate)],['Parts (stock + vendor)',inr(d.totals.parts)],['Labour / service',inr(d.totals.labour)],['Total repair cost',inr(d.totals.total),true]]}
  signs={[{role:'Plant coordinator',name:d.createdBy},{role:'Estimate approved (PM)',name:approverOf(d)},{role:'Completed by',name:d.completedBy},{role:'Verified (maintenance)',name:d.verifiedBy}]}/>;
}

export function ServiceReportPrint(){
 const {id}=useParams(),r=useQuery({queryKey:['machine-service',id],queryFn:()=>api(`/machine-services/${id}`)}),d=r.data;
 if(!d)return <PrintState query={r} ready={false}/>;
 const u=unit(d.meterUnit);
 return <PrintDoc back={{to:`/plant/servicing/${id}`,label:'Back to service'}} docTitle={`Service ${d.documentNo}`} title="MACHINE SERVICE REPORT" entityId={d.entityId} projectId={d.projectId} watermark={d.status!=='closed'?label(d.status):undefined}
  meta={[['Report no.',d.documentNo],['Machine',`${d.machine.code} · ${d.machine.name}`],['Service',d.serviceType],['Was due',`${d.dueMeter??'—'} ${u} / ${day(d.dueOn)} (${d.dueBasis||'—'})`],['Done',`${d.meterAtService??'—'} ${u} on ${day(d.doneOn)}`],['Next due',`${d.nextMeter??'—'} ${u} / ${day(d.nextOn)}`],['Vendor',d.vendor?.name??'In-house'],['Status',label(d.status)]]}
  tables={[{cols:[{title:'#',render:(_,i)=>i+1},{title:'Checklist item',render:x=>x.item},{title:'Result',render:x=>x.result==='na'?'N/A':label(x.result)},{title:'Remark',render:x=>x.remark||''}],rows:d.checklist}]}
  totals={[['Service cost',inr(d.cost),true]]} notes={d.remarks||undefined}
  signs={[{role:'Serviced by',name:d.vendor?.name??d.createdBy},{role:'Verified (maintenance checker)',name:approverOf(d)}]}/>;
}

export function WorkOrderPrint(){
 const {id}=useParams(),r=useQuery({queryKey:['machine-wo',id],queryFn:()=>api(`/machine-work-orders/${id}`)}),d=r.data;
 if(!d)return <PrintState query={r} ready={false}/>;
 return <PrintDoc back={{to:`/plant/work-orders/${id}`,label:'Back to work order'}} docTitle={`Machine work order ${d.documentNo}`} title="MACHINE WORK ORDER" entityId={d.entityId} projectId={d.projectId} watermark={['draft','in_review','returned','rejected','cancelled'].includes(d.status)?label(d.status):undefined}
  meta={[['Work order',d.documentNo],['Machine',`${d.machine.code} · ${d.machine.name}`],['Job type',JOB[d.jobType]],['Project / WBS',`${d.projectCode}${d.wbs?` · ${d.wbs.code}`:''}`],['Planned',`${dt(d.plannedStart)} → ${dt(d.plannedEnd)}`],['Operator',d.operatorName||'—'],['Booking',d.booking?.documentNo??'—'],['Status',label(d.status)]]}
  intro={<><b>Job:</b> {d.activity}{d.exceptionReason&&<><br/><b>Hire exception:</b> {d.exceptionReason}</>}</>}
  totals={[['Rate',`${inr(d.rate)} ${BASIS[d.rateBasis]}`],['Estimated',`${d.estQty} × = ${inr(d.estimate)}`],...(d.status==='closed'?[['Actual',`${d.actualQty} ${d.rateBasis}s`] as [string,string],['Other charges',inr(d.otherCharges)] as [string,string],['Cost posted',inr(d.cost),true] as [string,string,boolean]]:[])]}
  signs={[{role:'Plant coordinator',name:d.createdBy},{role:'Approved by (PM)',name:approverOf(d)},{role:'Closed by',name:d.closedBy}]}/>;
}

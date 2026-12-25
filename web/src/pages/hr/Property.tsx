import {useEffect,useState} from 'react';
import dayjs from 'dayjs';
import { Alert, App, Button, Card, Descriptions, Empty, Form, Input, InputNumber, Modal, Select, Space, Switch, Tabs, Tag, Timeline } from 'antd';
import { Table } from '../../components/DataTable';
import {EditOutlined,MinusCircleOutlined,PlusOutlined,HomeOutlined,CarOutlined} from '@ant-design/icons';
import {Link,useNavigate,useParams} from 'react-router-dom';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {api,errorText,newKey} from '../../lib/api';
import {useCtx,useRecordContext} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import DocSteps from '../../components/DocSteps';
import RegisterOverview from '../../components/RegisterOverview';
import RecordAttachments from '../../components/RecordAttachments';
import {ApprovalHistory} from '../contracts/WorkOrders';
import {CRUMB,label,inr,day,dt,TODAY,tag,opt,nullify,qsOf,Loading,DocCell,Actions,useSave,Register,EmpCell} from './Hr';

const MS:Record<string,string>={survey:'Survey / PAH registered',notice_served:'Notice served',eligibility_verified:'Eligibility verified',entitlement_approved:'Entitlement approved',vacated:'Origin structure vacated',transit:'In transit accommodation',allotted:'Rehab unit allotted',handed_over:'Possession handed over'};
const ELIG:Record<string,string>={pending:'gold',eligible:'green',ineligible:'red'};
const UNIT:Record<string,string>={available:'green',reserved:'gold',allotted:'blue',handed_over:'purple',blocked:'red'};
const BAY:Record<string,string>={free:'green',requested:'gold',occupied:'red'};

// ---- HR-17 R&R tenant cases ------------------------------------------------------------------------------------------------
export function Tenants(){
 const nav=useNavigate(),[status,setStatus]=useState<string>(),[elig,setElig]=useState<string>(),[tab,setTab]=useState('cases');
 return <Space direction="vertical" className="full-width"><Tabs activeKey={tab} onChange={setTab} items={[{key:'cases',label:'R&R cases'},{key:'units',label:'Rehab units'},{key:'allot',label:'Allotments'}]}/>
 {tab==='cases'&&<Register title="Tenant / R&R cases" crumb="Tenant Management" path="/tenant-cases" qkey="tenant-cases" extraQs={{status,eligibility:elig}}
  sub="Project-affected households and shops on the alignment (RFCTLARR 2013 / SRA): survey → eligibility on the cut-off date with proof → PM verification & entitlement → allotment → handover. Household PII is restricted."
  actions={<Button type="primary" icon={<PlusOutlined/>} onClick={()=>nav('/hr/tenants/new')}>Register case</Button>}
  filters={<Space wrap><Select allowClear placeholder="Any state" value={status} onChange={setStatus} style={{width:160}} options={opt(['draft','in_review','returned','approved','rejected'])}/>
   <Select allowClear placeholder="Eligibility" value={elig} onChange={setElig} style={{width:150}} options={opt(['pending','eligible','ineligible'])}/></Space>}
  metrics={(rows)=>[{label:'Cases',value:rows.length},{label:'Awaiting verification',value:rows.filter(x=>x.status==='in_review').length,tone:'amber'},{label:'Eligible',value:rows.filter(x=>x.eligibility==='eligible'&&x.status==='approved').length},
   {label:'Handed over',value:rows.filter(x=>x.milestones?.handed_over).length}]}
  cols={[{title:'Case',render:(_:any,x:any)=><DocCell to={`/hr/tenants/${x.id}`} d={x} sub={`${x.surveyRef} · ${x.projectCode??''}`}/>},{title:'Household / shop',dataIndex:'headName'},
   {title:'Origin',render:(_:any,x:any)=><div className="vd-name"><span>{x.originStructure}</span><small>{x.chainage}{x.ctsNo?` · ${x.ctsNo}`:''}</small></div>},{title:'Usage',render:(_:any,x:any)=>`${label(x.usage)} · ${label(x.occupancy)}`},
   {title:'Eligibility',dataIndex:'eligibility',render:(v:string)=><Tag color={ELIG[v]}>{label(v)}</Tag>},{title:'Entitlement',render:(_:any,x:any)=>Number(x.entitledArea)?`${x.entitledArea} sq m`:'—'},
   {title:'Allotment',render:(_:any,x:any)=>x.allotment?<Link to={`/hr/allotments/${x.allotment.id}`}>{x.allotment.unit} ({label(x.allotment.status)})</Link>:'—'},{title:'State',dataIndex:'status',render:tag}]}/>}
 {tab==='units'&&<Units/>}{tab==='allot'&&<Allotments/>}</Space>;
}

function Units(){
 const qc=useQueryClient(),{message}=App.useApp(),{entity}=useCtx(),r=useQuery({queryKey:['rehab-units'],queryFn:()=>api('/rehab-units')}),ch=useQuery({queryKey:['tenant-choices'],queryFn:()=>api('/tenant-cases/choices')});
 const [edit,setEdit]=useState<any>(),[form]=Form.useForm(),rows=r.data?.items??[];
 const save=async(v:any)=>{try{const b={...v,carpetArea:String(v.carpetArea)};if(edit?.id)await api(`/rehab-units/${edit.id}`,{method:'PATCH',body:{...b,expectedVersion:edit.version}});else await api('/rehab-units',{method:'POST',body:b});await qc.invalidateQueries({queryKey:['rehab-units']});setEdit(undefined);message.success('Unit saved');}catch(e){message.error(errorText(e));}};
 return <Card className="card" title="Rehab units" extra={<Button icon={<PlusOutlined/>} onClick={()=>{setEdit({});form.resetFields();}}>Add unit</Button>}>{r.error&&<Alert type="error" message={errorText(r.error)}/>}
 <RegisterOverview metrics={['available','reserved','allotted','handed_over','blocked'].map(s=>({label:label(s),value:rows.filter((x:any)=>x.status===s).length})) as any}/>
 <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" size="small" loading={r.isLoading} dataSource={rows} columns={[{title:'Unit',render:(_:any,x:any)=><div className="vd-name"><b>{x.label}</b><small>{x.project} · floor {x.floor||'—'}</small></div>},{title:'Usage',dataIndex:'usage',render:(v:string)=>label(v)},
  {title:'Carpet (sq m)',dataIndex:'carpetArea'},{title:'Allotments',render:(_:any,x:any)=>x.allotments.map((a:any)=><Link key={a.id} to={`/hr/allotments/${a.id}`} style={{marginRight:8}}>{a.documentNo} ({label(a.kind)}, {label(a.status)})</Link>)},
  {title:'State',render:(_:any,x:any)=><Space direction="vertical" size={2}><Tag color={UNIT[x.status]}>{label(x.status)}</Tag>{x.blockedReason&&<small>{x.blockedReason}</small>}</Space>},
  {title:'',render:(_:any,x:any)=><Button size="small" icon={<EditOutlined/>} onClick={()=>{setEdit(x);form.setFieldsValue({...x,carpetArea:Number(x.carpetArea),blocked:x.status==='blocked'});}}/>}]}/>
 <Modal open={!!edit} title={edit?.id?`Unit ${edit.label}`:'Add rehab unit'} onCancel={()=>setEdit(undefined)} onOk={()=>form.submit()} destroyOnHidden><Form form={form} layout="vertical" onFinish={save} initialValues={{usage:'residential'}}>
  {!edit?.id&&<Form.Item name="projectId" label="Project" rules={[{required:true}]}><Select options={(ch.data?.projects??[]).filter((p:any)=>!entity||p.entityId===entity.id).map((p:any)=>({value:p.id,label:`${p.code} · ${p.name}`}))}/></Form.Item>}
  <Space wrap><Form.Item name="building" label="Building / wing" rules={[{required:true}]}><Input maxLength={60} placeholder="R-1"/></Form.Item><Form.Item name="unitNo" label="Unit no." rules={[{required:true}]}><Input maxLength={30}/></Form.Item><Form.Item name="floor" label="Floor"><Input maxLength={10}/></Form.Item></Space>
  <Space wrap><Form.Item name="usage" label="Usage"><Select style={{width:160}} options={opt(ch.data?.usage)}/></Form.Item><Form.Item name="carpetArea" label="Carpet area (sq m)" rules={[{required:true}]}><InputNumber min={1}/></Form.Item></Space>
  {edit?.id&&<><Form.Item name="blocked" label="Blocked (not allottable)" valuePropName="checked"><Switch disabled={!['available','blocked'].includes(edit.status)}/></Form.Item><Form.Item name="blockedReason" label="Block reason"><Input maxLength={200}/></Form.Item></>}</Form></Modal></Card>;
}

function Allotments(){
 return <Register title="Allotments" crumb="Tenant Management" path="/tenant-allotments" qkey="tenant-allotments" sub="One active final allotment per unit (database-enforced). A conflicting allotment needs an override reason and the override authority's approval; the earlier allotment is superseded."
  cols={[{title:'Allotment',render:(_:any,x:any)=><DocCell to={`/hr/allotments/${x.id}`} d={x} sub={label(x.kind)}/>},{title:'Case',render:(_:any,x:any)=><Link to={`/hr/tenants/${x.case.id}`}>{x.case.documentNo} · {x.case.headName}</Link>},
   {title:'Unit',render:(_:any,x:any)=>`${x.unit.label} (${x.unit.carpetArea} sq m)`},{title:'Override',render:(_:any,x:any)=>x.overrideOf?<Tag color="red">of {x.overrideOf.documentNo}</Tag>:'—'},{title:'Handed over',dataIndex:'handedOverAt',render:dt},{title:'State',dataIndex:'status',render:tag}]}/>;
}

export function TenantForm(){
 const {id}=useParams(),[form]=Form.useForm(),{entity}=useCtx(),ch=useQuery({queryKey:['tenant-choices'],queryFn:()=>api('/tenant-cases/choices')});
 const r=useQuery({queryKey:['tenant-case',id],queryFn:()=>api(`/tenant-cases/${id}`),enabled:!!id});useRecordContext(id,r.data?.projectId,undefined,r.data?.entityId);
 const {save,busy,error}=useSave('/tenant-cases','/hr/tenants',id,r.data?.version),elig=Form.useWatch('eligibility',form);
 useEffect(()=>{if(r.data)form.setFieldsValue({...r.data,carpetArea:Number(r.data.carpetArea),entitledArea:Number(r.data.entitledArea),transitRent:Number(r.data.transitRent),shiftingAllowance:Number(r.data.shiftingAllowance)});},[r.data,form]);
 const submit=(v:any)=>{const b=nullify({...v},['occupiedSince','cutOffDate','siteId']);for(const k of ['carpetArea','entitledArea','transitRent','shiftingAllowance'])b[k]=String(b[k]??0);save(b);};
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Edit ${r.data?.documentNo??''}`:'Register R&R case'} sub="Saved as a draft. Attach the survey form, cut-off proof and ID on the case page before sending for verification." crumbs={[CRUMB,{label:'Tenant Management',to:'/hr/tenants'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={submit} initialValues={{usage:'residential',occupancy:'tenant',eligibility:'pending',members:[]}}>
  <Card size="small" className="nested-card" title="Origin structure"><div className="wo-form-grid">
   <Form.Item name="projectId" label="Project / alignment" rules={[{required:true}]}><Select disabled={!!id} options={(ch.data?.projects??[]).filter((p:any)=>!entity||p.entityId===entity.id).map((p:any)=>({value:p.id,label:`${p.code} · ${p.name}`}))}/></Form.Item>
   <Form.Item name="surveyRef" label="Survey / PAH no." rules={[{required:true}]}><Input maxLength={60}/></Form.Item><Form.Item name="originStructure" label="Structure / door no." rules={[{required:true}]}><Input maxLength={60}/></Form.Item>
   <Form.Item name="chainage" label="Chainage"><Input maxLength={30} placeholder="Km 12+340"/></Form.Item><Form.Item name="ctsNo" label="CTS / survey / gat no."><Input maxLength={60}/></Form.Item>
   <Form.Item name="usage" label="Usage"><Select options={opt(ch.data?.usage)}/></Form.Item><Form.Item name="occupancy" label="Occupancy"><Select options={opt(ch.data?.occupancy)}/></Form.Item>
   <Form.Item name="carpetArea" label="Carpet area (sq m)"><InputNumber min={0} className="full-width"/></Form.Item><Form.Item name="occupiedSince" label="Occupied since"><Input type="date" max={TODAY()}/></Form.Item>
   <Form.Item name="cutOffDate" label="Scheme cut-off date"><Input type="date"/></Form.Item></div>
   <Form.Item name="originAddress" label="Address"><Input maxLength={300}/></Form.Item></Card>
  <Card size="small" className="nested-card" title="Household (restricted)" style={{marginTop:12}}><div className="wo-form-grid">
   <Form.Item name="headName" label="Head of household / shop owner" rules={[{required:true}]}><Input maxLength={120}/></Form.Item><Form.Item name="contact" label="Mobile"><Input maxLength={15}/></Form.Item>
   <Form.Item name="idKind" label="ID type"><Select allowClear options={opt(['aadhaar','voter_id','ration_card','pan','other'])}/></Form.Item><Form.Item name="idLast4" label="ID last 4 digits"><Input maxLength={4}/></Form.Item>
   <Form.Item name="bankLast4" label="Bank a/c last 4"><Input maxLength={4}/></Form.Item></div>
   <Form.List name="members">{(fields,{add,remove})=><>{fields.map(f=><Space key={f.key} align="baseline" wrap><Form.Item name={[f.name,'name']} rules={[{required:true}]}><Input placeholder="Member name" maxLength={120}/></Form.Item>
    <Form.Item name={[f.name,'relation']} rules={[{required:true}]}><Select style={{width:130}} placeholder="Relation" options={opt(ch.data?.relations)}/></Form.Item><Form.Item name={[f.name,'age']}><InputNumber placeholder="Age" min={0} max={120}/></Form.Item><MinusCircleOutlined onClick={()=>remove(f.name)}/></Space>)}
    <Button icon={<PlusOutlined/>} onClick={()=>add()}>Add member</Button></>}</Form.List></Card>
  <Card size="small" className="nested-card" title="Eligibility & entitlement" style={{marginTop:12}}><div className="wo-form-grid">
   <Form.Item name="eligibility" label="Eligibility finding"><Select options={opt(ch.data?.eligibility)}/></Form.Item>
   {elig==='eligible'&&<><Form.Item name="entitledUsage" label="Entitled usage"><Select options={opt(ch.data?.usage)}/></Form.Item><Form.Item name="entitledArea" label="Entitled carpet area (sq m)"><InputNumber min={0} className="full-width"/></Form.Item>
    <Form.Item name="transitRent" label="Transit rent / month (₹)"><InputNumber min={0} className="full-width"/></Form.Item><Form.Item name="shiftingAllowance" label="Shifting allowance (₹)"><InputNumber min={0} className="full-width"/></Form.Item></>}</div>
   <Form.Item name="eligibilityNote" label="Basis / reason" extra="Required for ineligible cases and for occupancy after the cut-off date"><Input.TextArea rows={2} maxLength={500}/></Form.Item></Card>
  <Button type="primary" htmlType="submit" loading={busy} style={{marginTop:16}}>Save draft</Button></Form></Card></Space>;
}

function AllotModal({c,onClose}:{c:any;onClose:()=>void}){
 const [form]=Form.useForm(),nav=useNavigate(),[key]=useState(newKey),[busy,setBusy]=useState(false),[error,setError]=useState(''),[conflict,setConflict]=useState(false);
 const units=useQuery({queryKey:['rehab-units',c.projectId],queryFn:()=>api(`/rehab-units?project=${c.projectId}`)});
 const go=async(v:any)=>{setBusy(true);setError('');try{const d=await api('/tenant-allotments',{method:'POST',body:{...v,caseId:c.id},idempotencyKey:key});nav(`/hr/allotments/${d.id}`);}catch(e:any){setError(errorText(e));if(e?.code==='ALLOTMENT_CONFLICT'||String(errorText(e)).includes('override'))setConflict(true);}finally{setBusy(false);}};
 return <Modal open onCancel={onClose} title={`Allot a unit — ${c.documentNo}`} footer={null} destroyOnHidden>{error&&<Alert type="error" showIcon message={error} style={{marginBottom:12}}/>}
 <Alert type="info" showIcon style={{marginBottom:12}} message={`Entitlement: ${label(c.entitledUsage)} ${c.entitledArea} sq m`}/>
 <Form form={form} layout="vertical" onFinish={go} initialValues={{kind:'final'}}>
  <Form.Item name="unitId" label="Rehab unit" rules={[{required:true}]}><Select showSearch optionFilterProp="label" options={(units.data?.items??[]).filter((u:any)=>u.status!=='blocked'&&u.status!=='handed_over').map((u:any)=>({value:u.id,label:`${u.label} · ${label(u.usage)} · ${u.carpetArea} sq m · ${label(u.status)}`}))}/></Form.Item>
  <Form.Item name="kind" label="Allotment"><Select options={[{value:'final',label:'Final'},{value:'provisional',label:'Provisional (reserve)'}]}/></Form.Item>
  <Form.Item name="lotteryRef" label="Draw / committee ref."><Input maxLength={60}/></Form.Item>
  <Form.Item name="reason" label="Remarks" extra="Required if the unit is smaller than the entitlement"><Input maxLength={500}/></Form.Item>
  {conflict&&<Form.Item name="overrideReason" label="Override reason" rules={[{required:true}]} extra="Goes to the override authority; the existing final allotment is superseded on approval."><Input.TextArea rows={2} maxLength={500}/></Form.Item>}
  <Button type="primary" htmlType="submit" loading={busy}>Create allotment</Button></Form></Modal>;
}

export function TenantDetail(){
 const {id}=useParams(),nav=useNavigate(),qc=useQueryClient(),{message}=App.useApp(),r=useQuery({queryKey:['tenant-case',id],queryFn:()=>api(`/tenant-cases/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 const [allot,setAllot]=useState(false),[ms,setMs]=useState(false),[mf]=Form.useForm();
 if(!d)return <Loading r={r} what="case"/>;
 const mark=async(v:any)=>{try{await api(`/tenant-cases/${id}/milestone`,{method:'POST',body:{...v,expectedVersion:d.version}});await qc.invalidateQueries();setMs(false);message.success('Milestone recorded');}catch(e){message.error(errorText(e));}};
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${d.headName}`} sub={`${d.projectCode??''} · ${d.surveyRef} · structure ${d.originStructure}${d.chainage?` · ${d.chainage}`:''}`} crumbs={[CRUMB,{label:'Tenant Management',to:'/hr/tenants'},{label:d.documentNo}]}
  actions={<Space wrap>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/hr/tenants/${id}/edit`)}>Edit</Button>}{d.canManage&&<Button onClick={()=>setMs(true)}>Record milestone</Button>}
   {d.canAllot&&<Button type="primary" icon={<HomeOutlined/>} onClick={()=>setAllot(true)}>Allot unit</Button>}<Actions path={`/tenant-cases/${id}`} record={d} cfg={{submit:{label:'Send for verification'},approve:{label:'Verify & approve entitlement'}}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Survey & documents'},{key:'in_review',label:'PM verification'},{key:'approved',label:'Entitlement approved'}]} status={d.status}/>
 {!d.pii&&<Alert type="info" showIcon message="Household members, contact, ID and documents are restricted to the R&R officer and the project verifier."/>}
 <div className="wo-form-grid" style={{alignItems:"start"}}><Card className="card" title="Case"><Descriptions bordered size="small" column={1} items={[{label:'Eligibility',children:<Tag color={ELIG[d.eligibility]}>{label(d.eligibility)}</Tag>},{label:'Usage / occupancy',children:`${label(d.usage)} · ${label(d.occupancy)} · ${d.carpetArea} sq m`},
  {label:'Occupied since',children:day(d.occupiedSince)},{label:'Cut-off',children:day(d.cutOffDate)},{label:'Entitlement',children:d.eligibility==='eligible'?`${label(d.entitledUsage)} ${d.entitledArea} sq m · transit ${inr(d.transitRent)}/month · shifting ${inr(d.shiftingAllowance)}`:'—'},
  ...(d.pii?[{label:'Contact',children:d.contact||'—'},{label:'ID',children:d.idKind?`${label(d.idKind)} ••••${d.idLast4}`:'—'},{label:'Members',children:(d.members??[]).map((m:any)=>`${m.name} (${label(m.relation)}${m.age!=null?`, ${m.age}`:''})`).join(', ')||'—'},{label:'Basis',children:d.eligibilityNote||'—'},{label:'Address',children:d.originAddress||'—'}]:[])]}/></Card>
 <Card className="card" title="Milestones"><Timeline items={d.milestoneOrder.map((k:string)=>({color:d.milestones[k]?'green':'gray',children:<><b>{MS[k]}</b>{d.milestones[k]&&<div><small>{day(d.milestones[k].on)} {d.milestones[k].note}</small></div>}</>}))}/></Card></div>
 <Tabs items={[{key:'a',label:`Allotments (${d.allotments.length})`,children:<Card className="card"><Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" size="small" dataSource={d.allotments} locale={{emptyText:<Empty description="No allotment yet"/>}} columns={[{title:'Allotment',render:(_:any,x:any)=><Link to={`/hr/allotments/${x.id}`}>{x.documentNo}</Link>},{title:'Unit',dataIndex:'unit'},{title:'Kind',dataIndex:'kind',render:label},
   {title:'Override of',dataIndex:'overrideOf'},{title:'State',dataIndex:'status',render:tag}]}/></Card>},
  ...(d.pii?[{key:'f',label:'Documents',children:<Card className="card"><RecordAttachments record={d.id} entity={d.entityId} ownerType="hr.tenantcase" editable={['draft','returned','rejected','in_review','approved'].includes(d.status)&&d.canManage} basePath={`/hr/tenants/${id}`} backLabel="Back to case" title="Survey form, cut-off proof, ID"/></Card>}]:[]),
  {key:'h',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/>
 {allot&&<AllotModal c={d} onClose={()=>setAllot(false)}/>}
 <Modal open={ms} title="Record milestone" onCancel={()=>setMs(false)} onOk={()=>mf.submit()} destroyOnHidden><Form form={mf} layout="vertical" onFinish={mark} initialValues={{on:TODAY()}}>
  <Form.Item name="code" label="Milestone" rules={[{required:true}]}><Select options={(['survey','notice_served','vacated','transit']).map(k=>({value:k,label:MS[k]}))}/></Form.Item>
  <Form.Item name="on" label="Date"><Input type="date" max={TODAY()}/></Form.Item><Form.Item name="note" label="Note / reference"><Input maxLength={300}/></Form.Item></Form></Modal></Space>;
}

export function AllotmentDetail(){
 const {id}=useParams(),r=useQuery({queryKey:['tenant-allotment',id],queryFn:()=>api(`/tenant-allotments/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 if(!d)return <Loading r={r} what="allotment"/>;
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${d.unit.label}`} sub={`${label(d.kind)} allotment to ${d.case.documentNo} (${d.case.headName}) · entitlement ${d.case.entitledArea} sq m`} crumbs={[CRUMB,{label:'Tenant Management',to:'/hr/tenants'},{label:d.documentNo}]}
  actions={<Actions path={`/tenant-allotments/${id}`} record={d} cfg={{submit:{label:'Send for approval'},handover:{label:'Record handover',primary:true,note:'required',hint:'Attach the possession letter / key receipt first; enter its reference.'},revoke:{label:'Revoke',danger:true,note:'required'}}}/>}/>
 <DocSteps steps={[{key:'draft',label:'Draft'},{key:'in_review',label:d.overrideOf?'PM + override authority':'PM approval'},{key:'approved',label:'Allotted'},{key:'handed_over',label:'Handed over'}]} status={d.status}/>
 {d.overrideOf&&<Alert type="warning" showIcon message={`Override of ${d.overrideOf.documentNo} (${d.overrideOf.unit})`} description={d.overrideReason}/>}
 {d.conflicts?.length>0&&<Alert type="error" showIcon message={`Conflicts: ${d.conflicts.map((x:any)=>`${x.documentNo} → ${x.unit}`).join(', ')}`}/>}
 {d.status==='superseded'&&<Alert type="error" showIcon message={`Superseded ${dt(d.supersededAt)} by ${(d.overriddenBy??[]).map((x:any)=>x.documentNo).join(', ')}`}/>}
 <Descriptions bordered size="small" column={{xs:1,md:2}} items={[{label:'Unit',children:`${d.unit.label} · ${label(d.unit.usage)} · ${d.unit.carpetArea} sq m (${label(d.unit.status)})`},{label:'Case',children:<Link to={`/hr/tenants/${d.case.id}`}>{d.case.documentNo} · {d.case.surveyRef}</Link>},
  {label:'Draw / committee ref.',children:d.lotteryRef||'—'},{label:'Remarks',children:d.reason||'—'},{label:'Approved',children:dt(d.approvedAt)},{label:'Handed over',children:d.handedOverAt?`${dt(d.handedOverAt)} · ${d.handoverNote}`:'—'}]}/>
 <Tabs items={[{key:'f',label:'Handover proof',children:<Card className="card"><RecordAttachments record={d.id} entity={d.entityId} ownerType="hr.tenantallotment" editable={['draft','returned','rejected','approved'].includes(d.status)} basePath={`/hr/allotments/${id}`} backLabel="Back to allotment" title="Possession letter, key receipt, photos"/></Card>},
  {key:'h',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/></Space>;
}

// ---- HR-18 parking ---------------------------------------------------------------------------------------------------------
export function Parking(){
 const nav=useNavigate(),qc=useQueryClient(),{message}=App.useApp(),[tab,setTab]=useState('map'),[from,setFrom]=useState(TODAY()),[to,setTo]=useState(TODAY()),[cat,setCat]=useState<string>(),[bld,setBld]=useState<string>();
 const ch=useQuery({queryKey:['parking-choices'],queryFn:()=>api('/parking/choices')});
 const bays=useQuery({queryKey:['parking-bays',from,to,cat,bld],queryFn:()=>api(`/parking/bays?${qsOf({from,to,category:cat,building:bld})}`)}),items=bays.data?.items??[];
 const [edit,setEdit]=useState<any>(),[form]=Form.useForm();
 const save=async(v:any)=>{try{await api('/parking/bay',{method:'POST',body:nullify({...v,id:edit?.id,expectedVersion:edit?.version},['projectId','siteId'])});await qc.invalidateQueries({queryKey:['parking-bays']});setEdit(undefined);message.success('Bay saved');}catch(e){message.error(errorText(e));}};
 const groups:Record<string,any[]>={};items.forEach((b:any)=>{(groups[`${b.building}${b.level?` · ${b.level}`:''}`]??=[]).push(b);});
 return <Space direction="vertical" className="full-width"><PageHeader title="Parking" sub="HO and site parking inventory. Requests are confirmed only if no other confirmed allocation of the bay overlaps; extensions use the same check." crumbs={[CRUMB,{label:'Parking'}]}
  actions={<Space>{ch.data?.canManage&&<Button icon={<PlusOutlined/>} onClick={()=>{setEdit({});form.resetFields();}}>Add bay</Button>}<Button type="primary" icon={<CarOutlined/>} onClick={()=>nav('/hr/parking/new')}>Request bay</Button></Space>}/>
 <Tabs activeKey={tab} onChange={setTab} items={[{key:'map',label:'Bay map'},{key:'list',label:'Allocations'}]}/>
 {tab==='map'&&<Card className="card"><Space wrap style={{marginBottom:12}}><span>From</span><Input type="date" value={from} onChange={e=>setFrom(e.target.value)}/><span>To</span><Input type="date" value={to} min={from} onChange={e=>setTo(e.target.value)}/>
  <Select allowClear placeholder="Category" value={cat} onChange={setCat} style={{width:150}} options={opt(ch.data?.categories)}/><Select allowClear placeholder="Building" value={bld} onChange={setBld} style={{width:180}} options={(ch.data?.buildings??[]).map((b:string)=>({value:b,label:b}))}/></Space>
  <RegisterOverview metrics={[{label:'Bays',value:items.length},{label:'Free',value:items.filter((x:any)=>x.state==='free').length},{label:'Requested',value:items.filter((x:any)=>x.state==='requested').length,tone:'amber'},{label:'Occupied',value:items.filter((x:any)=>x.state==='occupied').length}] as any}/>
  {!items.length&&<Empty description="No bays yet"/>}
  {Object.entries(groups).map(([g,bs])=><Card key={g} size="small" className="nested-card" title={g} style={{marginBottom:12}}><Space wrap>{bs.map((b:any)=><Card key={b.id} size="small" style={{width:190,borderColor:b.state==='free'?'#367A3F':b.state==='occupied'?'#DC3545':'#FFB539'}}>
   <Space direction="vertical" size={2}><Space><b>{b.code}</b><Tag color={BAY[b.state]}>{label(b.state)}</Tag></Space><small>{label(b.category)}{b.covered?' · covered':''}{b.evCharger?' · EV':''}</small>
    {b.allocations.map((a:any)=><Link key={a.id} to={`/hr/parking/${a.id}`}><small>{a.vehicleNo} · {day(a.start)}–{day(a.end)}</small></Link>)}
    <Space>{b.state==='free'&&<Button size="small" onClick={()=>nav(`/hr/parking/new?bay=${b.id}&from=${from}&to=${to}`)}>Request</Button>}{ch.data?.canManage&&<Button size="small" icon={<EditOutlined/>} onClick={()=>{setEdit(b);form.setFieldsValue(b);}}/>}</Space></Space></Card>)}</Space></Card>)}</Card>}
 {tab==='list'&&<ParkingList/>}
 <Modal open={!!edit} title={edit?.id?`Bay ${edit.code}`:'Add bay'} onCancel={()=>setEdit(undefined)} onOk={()=>form.submit()} destroyOnHidden><Form form={form} layout="vertical" onFinish={save} initialValues={{category:'car',isActive:true}}>
  {!edit?.id&&<Form.Item name="entityId" label="Company" rules={[{required:true}]} initialValue={ch.data?.entities?.[0]?.id}><Select options={(ch.data?.entities??[]).map((e:any)=>({value:e.id,label:e.name}))}/></Form.Item>}
  <Form.Item name="projectId" label="Site / project (blank = HO)"><Select allowClear options={(ch.data?.projects??[]).map((p:any)=>({value:p.id,label:`${p.code} · ${p.name}`}))}/></Form.Item>
  <Space wrap><Form.Item name="building" label="Building / yard" rules={[{required:true}]}><Input maxLength={60} placeholder="Apicon House"/></Form.Item><Form.Item name="level" label="Level"><Input maxLength={20} placeholder="B1"/></Form.Item><Form.Item name="code" label="Bay code" rules={[{required:true}]}><Input maxLength={20}/></Form.Item></Space>
  <Form.Item name="category" label="Category"><Select options={opt(ch.data?.categories)}/></Form.Item>
  <Space><Form.Item name="covered" label="Covered" valuePropName="checked"><Switch/></Form.Item><Form.Item name="evCharger" label="EV charger" valuePropName="checked"><Switch/></Form.Item><Form.Item name="isActive" label="In use" valuePropName="checked"><Switch/></Form.Item></Space>
  <Form.Item name="notes" label="Notes"><Input maxLength={200}/></Form.Item></Form></Modal></Space>;
}

function ParkingList(){
 const [status,setStatus]=useState<string>(),[mine,setMine]=useState(false);
 return <Register title="Parking allocations" crumb="Parking" path="/parking" qkey="parking" extraQs={{status,mine:mine?1:''}} sub="Requests, confirmed allocations, releases and expiries with full history."
  filters={<Space wrap><Select allowClear placeholder="Any state" value={status} onChange={setStatus} style={{width:160}} options={opt(['draft','in_review','approved','released','expired','rejected'])}/><Space><span>Only mine</span><Switch checked={mine} onChange={setMine}/></Space></Space>}
  cols={[{title:'Allocation',render:(_:any,x:any)=><DocCell to={`/hr/parking/${x.id}`} d={x} sub={`${x.bay.building} · ${x.bay.code}`}/>},{title:'Party',render:(_:any,x:any)=>x.employee?<EmpCell e={x.employee}/>:<div className="vd-name"><b>{x.partyName}</b><small>{label(x.partyKind)}</small></div>},
   {title:'Vehicle',render:(_:any,x:any)=>`${x.vehicleNo} (${label(x.vehicleKind)})`},{title:'From',dataIndex:'startDate',render:day},{title:'To',dataIndex:'endDate',render:day},{title:'State',dataIndex:'status',render:tag}]}/>;
}

export function ParkingForm(){
 const {id}=useParams(),[form]=Form.useForm(),q=new URLSearchParams(location.search),ch=useQuery({queryKey:['parking-choices'],queryFn:()=>api('/parking/choices')});
 const r=useQuery({queryKey:['parking',id],queryFn:()=>api(`/parking/${id}`),enabled:!!id});useRecordContext(id,r.data?.projectId,undefined,r.data?.entityId);
 const {save,busy,error}=useSave('/parking','/hr/parking',id,r.data?.version),party=Form.useWatch('partyKind',form),s=Form.useWatch('startDate',form)??TODAY(),e=Form.useWatch('endDate',form)??TODAY();
 const bays=useQuery({queryKey:['parking-bays',s,e],queryFn:()=>api(`/parking/bays?${qsOf({from:s,to:e})}`)});
 useEffect(()=>{if(r.data)form.setFieldsValue({...r.data,bayId:r.data.bay.id,employeeId:r.data.employee?.id,tenantCaseId:r.data.tenantCase?.id});},[r.data,form]);
 const submit=(v:any)=>{const b=nullify({...v},['employeeId','tenantCaseId']);if(b.partyKind!=='employee')delete b.employeeId;if(b.partyKind!=='tenant')delete b.tenantCaseId;else delete b.partyName;save(b);};
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Edit ${r.data?.documentNo??''}`:'Parking request'} sub="Saved as a draft; send it for confirmation. Bays already confirmed for overlapping dates cannot be confirmed again." crumbs={[CRUMB,{label:'Parking',to:'/hr/parking'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={submit} initialValues={{partyKind:'employee',vehicleKind:'car',bayId:q.get('bay')??undefined,startDate:q.get('from')??TODAY(),endDate:q.get('to')??dayjs().add(30,'day').format('YYYY-MM-DD')}}><div className="wo-form-grid">
  <Form.Item name="startDate" label="From" rules={[{required:true}]}><Input type="date" min={TODAY()}/></Form.Item><Form.Item name="endDate" label="To" rules={[{required:true}]}><Input type="date" min={s}/></Form.Item>
  <Form.Item name="bayId" label="Bay" rules={[{required:true}]}><Select showSearch optionFilterProp="label" options={(bays.data?.items??[]).map((b:any)=>({value:b.id,label:`${b.building} · ${b.code} · ${label(b.category)} · ${label(b.state)}`,disabled:b.state==='occupied'}))}/></Form.Item>
  <Form.Item name="partyKind" label="For"><Select options={opt(ch.data?.partyKinds)}/></Form.Item>
  {party==='employee'?((ch.data?.staff??[]).length>0&&<Form.Item name="employeeId" label="Employee" extra={ch.data?.me?'Leave blank for yourself':undefined}><Select allowClear showSearch optionFilterProp="label" options={(ch.data?.staff??[]).map((x:any)=>({value:x.id,label:`${x.code} · ${x.name}`}))}/></Form.Item>)
   :party==='tenant'?<Form.Item name="tenantCaseId" label="R&R case" rules={[{required:true,message:'Choose the R&R case'}]} extra="Only verified cases with an allotted rehab unit. The bay shows the case no., not the household name."><Select showSearch optionFilterProp="label" options={(ch.data?.tenantCases??[]).map((x:any)=>({value:x.id,label:`${x.documentNo} · ${x.project}`}))}/></Form.Item>
   :<Form.Item name="partyName" label="Name / company" rules={[{required:true}]}><Input maxLength={120}/></Form.Item>}
  <Form.Item name="vehicleNo" label="Vehicle registration no." rules={[{required:true}]}><Input maxLength={15} placeholder="MH12AB1234"/></Form.Item>
  <Form.Item name="vehicleKind" label="Vehicle type"><Select options={opt(ch.data?.vehicleKinds)}/></Form.Item></div>
  <Form.Item name="purpose" label="Purpose"><Input maxLength={300} placeholder="Site visit by NHAI PD / daily commute"/></Form.Item>
  <Button type="primary" htmlType="submit" loading={busy}>Save draft</Button></Form></Card></Space>;
}

export function ParkingDetail(){
 const {id}=useParams(),nav=useNavigate(),qc=useQueryClient(),{message}=App.useApp(),r=useQuery({queryKey:['parking',id],queryFn:()=>api(`/parking/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 const [ext,setExt]=useState(false),[f]=Form.useForm();
 if(!d)return <Loading r={r} what="allocation"/>;
 const extend=async(v:any)=>{try{await api(`/parking/${id}/transitions`,{method:'POST',body:{expectedVersion:d.version,action:'extend',endDate:v.endDate,note:v.note??''}});await qc.invalidateQueries();setExt(false);message.success('Extended');}catch(e){message.error(errorText(e));}};
 const rec={...d,permittedTransitions:d.permittedTransitions.filter((a:string)=>a!=='extend')};
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · bay ${d.bay.code}`} sub={`${d.bay.building}${d.bay.level?` ${d.bay.level}`:''} · ${d.partyName} · ${d.vehicleNo} · ${day(d.startDate)} – ${day(d.endDate)}`} crumbs={[CRUMB,{label:'Parking',to:'/hr/parking'},{label:d.documentNo}]}
  actions={<Space wrap>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/hr/parking/${id}/edit`)}>Edit</Button>}{d.permittedTransitions.includes('extend')&&<Button onClick={()=>setExt(true)}>Extend</Button>}
   <Actions path={`/parking/${id}`} record={rec} cfg={{submit:{label:'Send for confirmation'},approve:{label:'Confirm allocation',hint:'Checked against other confirmed allocations of this bay.'},release:{label:'Release bay',note:'optional'}}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Request'},{key:'in_review',label:'Admin confirmation'},{key:'approved',label:'Confirmed'},{key:'released',label:'Released'}]} status={d.status==='expired'?'released':d.status}/>
 {d.overlaps?.length>0&&<Alert type="warning" showIcon message={`Overlaps a confirmed allocation: ${d.overlaps.map((x:any)=>`${x.documentNo} (${x.party} ${day(x.start)}–${day(x.end)})`).join(', ')} — confirmation will be refused.`}/>}
 <Descriptions bordered size="small" column={{xs:1,md:2}} items={[{label:'Bay',children:`${d.bay.building} · ${d.bay.code} (${label(d.bay.category)})`},{label:'For',children:d.employee?<EmpCell e={d.employee}/>:`${d.partyName} (${label(d.partyKind)})`},
  {label:'Vehicle',children:`${d.vehicleNo} · ${label(d.vehicleKind)}`},{label:'Period',children:`${day(d.startDate)} – ${day(d.endDate)}`},{label:'Purpose',span:2,children:d.purpose||'—'}]}/>
 <Card className="card" title="History"><Table rowKey={(x:any,i)=>`${i}`} size="small" pagination={false} dataSource={d.history} columns={[{title:'When',dataIndex:'at',render:dt},{title:'By',dataIndex:'by'},{title:'Action',dataIndex:'action',render:label},{title:'From',dataIndex:'from',render:day},{title:'To',dataIndex:'to',render:day},{title:'Note',dataIndex:'note'}]}/></Card>
 <Card className="card" title="Approval trail"><ApprovalHistory items={d.approvals}/></Card>
 <Modal open={ext} title="Extend allocation" onCancel={()=>setExt(false)} onOk={()=>f.submit()} destroyOnHidden><Form form={f} layout="vertical" onFinish={extend}>
  <Form.Item name="endDate" label="New end date" rules={[{required:true}]}><Input type="date" min={dayjs(d.endDate).add(1,'day').format('YYYY-MM-DD')}/></Form.Item><Form.Item name="note" label="Reason"><Input maxLength={300}/></Form.Item></Form></Modal></Space>;
}

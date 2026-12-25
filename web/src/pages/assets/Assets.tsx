import {useEffect,useState} from 'react';
import dayjs from 'dayjs';
import { Alert, App, Button, Card, Descriptions, Dropdown, Empty, Form, Input, InputNumber, Modal, QRCode, Radio, Select, Space, Switch, Tabs, Tag, Upload } from 'antd';
import { Table } from '../../components/DataTable';
import {DownloadOutlined,EditOutlined,PlusOutlined,SendOutlined,ToolOutlined,SwapOutlined,RollbackOutlined,ThunderboltOutlined,DeleteOutlined,UploadOutlined,QrcodeOutlined,ScanOutlined,AuditOutlined,PrinterOutlined} from '@ant-design/icons';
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

const CRUMB={label:'Assets'};
const label=(v?:string)=>titleStatus(v??'');
const inr=(v:any,d=2)=>v===null||v===undefined||v===''?'—':`₹${Number(v).toLocaleString('en-IN',{minimumFractionDigits:d,maximumFractionDigits:d})}`;
const day=(v:any)=>v?dayjs(v).format('DD MMM YYYY'):'—';
const TODAY=()=>dayjs().format('YYYY-MM-DD');
const GREEN=['approved','active','available','issued','posted','closed'],AMBER=['in_review','returned','reserved','maintenance','draft'],RED=['rejected','cancelled','disposed','reversed'];
const tag=(v:string)=><Tag color={GREEN.includes(v)?'green':AMBER.includes(v)?'gold':RED.includes(v)?'red':v==='archived'||v==='not_commissioned'?'default':'blue'}>{label(v)}</Tag>;
const AVAIL:Record<string,[string,string]>={available:['green','Available'],reserved:['gold','Reserved'],issued:['blue','Issued'],maintenance:['orange','Under maintenance'],disposed:['red','Disposed'],not_commissioned:['default','Not commissioned']};
const avail=(v:string)=><Tag color={AVAIL[v]?.[0]}>{AVAIL[v]?.[1]??label(v)}</Tag>;
const qsOf=(o:Record<string,any>)=>new URLSearchParams(Object.entries(o).filter(([,v])=>v!==undefined&&v!==''&&v!==null&&v!==false) as [string,string][]).toString();
const FLAG:Record<string,[string,string]>={calibration_expired:['red','Calibration expired'],calibration_due:['gold','Calibration due'],insurance_expired:['red','Insurance expired'],insurance_due:['gold','Insurance due'],
 service_overdue:['red','Service overdue'],service_due:['gold','Service due'],return_overdue:['red','Return overdue'],under_maintenance:['orange','Under maintenance'],
 overdue:['red','Overdue'],late_return:['gold','Late return'],damaged:['red','Damaged'],verification_missing:['red','Missing in verification'],verification_due:['gold','Verification due'],
 relocated:['gold','Found elsewhere'],found:['green','Found'],missing:['red','Missing'],pending:['default','Not counted']};
const flags=(f:string[]=[],ok='OK')=>f.length?<Space size={4} wrap>{f.map(x=><Tag key={x} color={FLAG[x]?.[0]}>{FLAG[x]?.[1]??label(x)}</Tag>)}</Space>:<Tag color="green">{ok}</Tag>;
const opt=(xs:string[],m?:Record<string,string>)=>xs.map(v=>({value:v,label:m?.[v]??label(v)}));
const METHOD:Record<string,string>={slm:'Straight line (SLM)',wdv:'Written down value (WDV)'};
const KIND:Record<string,string>={preventive:'Preventive service',corrective:'Corrective repair',breakdown:'Breakdown',calibration:'Calibration (NABL)'};
const DTYPE:Record<string,string>={sale:'Sale',scrap:'Scrap',write_off:'Write-off (lost / stolen / destroyed)'};
const RTYPE:Record<string,string>={employee:'Employee',subcontractor:'Sub-contractor',site:'Site / store'};

function Transition({path,record,label:lbl}:{path:string;record:any;label?:Record<string,string>}){
 const qc=useQueryClient(),{message}=App.useApp(),[form]=Form.useForm(),[act,setAct]=useState<string>(),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const run=async(v:any)=>{setBusy(true);setError('');try{await api(`${path}/transitions`,{method:'POST',body:{expectedVersion:record.version,action:act,note:v.note??''}});await qc.invalidateQueries();setAct(undefined);message.success(`${lbl?.[act??'']??label(act)} recorded`);}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 return <>{(record.permittedTransitions??[]).map((a:string)=><Button key={a} icon={a==='submit'?<SendOutlined/>:undefined} type={['submit','approve'].includes(a)?'primary':'default'} danger={['reject','cancel'].includes(a)} onClick={()=>{setAct(a);setError('');form.resetFields();}}>{lbl?.[a]??label(a)}</Button>)}
 <Modal open={!!act} title={lbl?.[act??'']??label(act)} onCancel={()=>setAct(undefined)} footer={null} destroyOnHidden>{error&&<Alert type="error" showIcon message={error} style={{marginBottom:12}}/>}<Form form={form} layout="vertical" onFinish={run}><Form.Item name="note" label="Note / reason" rules={['return','reject','cancel'].includes(act??'')?[{required:true,message:'Record the reason'}]:[]}><Input.TextArea rows={3} maxLength={4000}/></Form.Item><Button type="primary" htmlType="submit" loading={busy}>Confirm</Button></Form></Modal></>;
}
function Loading({r,what}:{r:any;what:string}){return <Alert type={r.error?'error':'info'} message={r.error?errorText(r.error):`Loading ${what}…`}/>;}
function useExport(){const {message}=App.useApp();return (path:string,name:string)=>downloadCsv(path,name).catch(e=>message.error(errorText(e)));}
function AssetCell({a}:{a:any}){return <div className="vd-name"><Link to={`/assets/register/${a.id}`}>{a.tag}</Link><b>{a.name}</b><small>{label(a.category)}</small></div>;}
function DocCell({to,d,sub}:{to:string;d:any;sub?:any}){return <div className="vd-name"><Link to={to}>{d.documentNo}</Link>{sub&&<small>{sub}</small>}</div>;}
const nullify=(o:any,keys:string[])=>{for(const k of keys)if(o[k]===''||o[k]===undefined)o[k]=null;return o;};

// ---- AS-01 Asset register ----------------------------------------------------------------------------------------------
export function AssetRegister(){
 const {entity}=useCtx(),nav=useNavigate(),exp=useExport(),[search,setSearch]=useState(''),[availability,setAvailability]=useState<string>(),[category,setCategory]=useState<string>(),[sp]=useSearchParams(),[status,setStatus]=useState<string|undefined>(sp.get('status')??undefined),[project,setProject]=useState<string>(),[flag,setFlag]=useState<string>(),[tab,setTab]=useState('all');
 const qs=qsOf({entity:entity?.id,availability,category,status,project,search,flag,due:tab==='due'?1:undefined});
 const r=useQuery({queryKey:['assets',qs],queryFn:()=>api(`/assets?${qs}`)}),rows=r.data?.items??[],sm=r.data?.summary;
 const ch=useQuery({queryKey:['asset-choices'],queryFn:()=>api('/assets/choices')});
 const qc=useQueryClient(),{message,modal}=App.useApp(),[sel,setSel]=useState<string[]>([]);
 const bulk=async(action:string)=>{try{const res=await api('/assets/bulk',{method:'POST',body:{action,ids:sel,note:action==='approve'?'Bulk verification of imported register':''}});await qc.invalidateQueries();
  if(res.failed)modal.warning({title:`${res.done} done, ${res.failed} not done`,content:<div style={{maxHeight:300,overflow:'auto'}}>{res.results.filter((x:any)=>!x.ok).map((x:any)=><div key={x.id}><b>{x.tag}</b>: {x.error}</div>)}</div>});else message.success(`${res.done} asset(s) updated`);setSel([]);}catch(e){message.error(errorText(e));}};
 return <Space direction="vertical" className="full-width"><PageHeader title="Asset master" sub="Fixed-asset register: one tag per company, finance-verified cost, commissioning, custody, calibration (survey / QC instruments), insurance, service plan and book value." crumbs={[CRUMB,{label:'Asset master'}]} actions={<Space wrap>{ch.data?.canCreate&&<Button icon={<UploadOutlined/>} onClick={()=>nav('/assets/import')}>Import register</Button>}{ch.data?.canCreate&&<Button type="primary" icon={<PlusOutlined/>} onClick={()=>nav('/assets/register/new')}>Register asset</Button>}</Space>}/>
 {r.error&&<Alert type="error" message={errorText(r.error)}/>}
 {sel.length>0&&<Alert type="info" showIcon message={`${sel.length} selected`} action={<Space wrap><Button size="small" icon={<QrcodeOutlined/>} onClick={()=>window.open(`/print/asset-labels?ids=${sel.join(',')}`,'_blank','noopener')}>Print QR labels</Button><Dropdown menu={{items:[{key:'submit',label:'Submit for verification'},{key:'approve',label:'Verify (finance)'},{key:'commission',label:'Commission on put-to-use date'}],onClick:({key})=>bulk(key)}}><Button size="small">Bulk action</Button></Dropdown><Button size="small" type="text" onClick={()=>setSel([])}>Clear</Button></Space>}/>}
 <RegisterOverview loading={r.isLoading} metrics={[{label:'Assets in use',value:sm?.count??0,hint:`Cost ${inr(sm?.cost,0)}`},{label:'Book value',value:inr(sm?.book,0),tone:'green',hint:`Accumulated dep. ${inr(sm?.accumulated,0)}`},{label:'Issued / reserved',value:(sm?.availability?.issued??0)+(sm?.availability?.reserved??0),hint:`${sm?.availability?.available??0} available`},{label:'Under maintenance',value:sm?.availability?.maintenance??0,tone:'amber',hint:`${rows.filter((a:any)=>a.flags.length).length} with due / overdue flags`}]}/>
 <Card className="card register-card"><Tabs activeKey={tab} onChange={setTab} items={[{key:'all',label:'Register'},{key:'due',label:'Due: calibration / insurance / service'}]}/>
 <RegisterToolbar title="Fixed asset register" count={rows.length} text={search} onSearch={setSearch} onRefresh={()=>r.refetch()} loading={r.isFetching} actions={<Button icon={<DownloadOutlined/>} onClick={()=>exp(`/assets/export?${qs}`,'fixed-asset-register.csv')}>Export CSV</Button>}><div className="register-filters">
 <Select aria-label="Availability" allowClear placeholder="Any availability" value={availability} onChange={setAvailability} options={Object.entries(AVAIL).map(([k,v])=>({value:k,label:v[1]}))}/>
 <Select aria-label="Category" allowClear placeholder="All categories" value={category} onChange={setCategory} options={(ch.data?.categories??[]).map((c:any)=>({value:c.value,label:c.label}))} popupMatchSelectWidth={false}/>
 <Select aria-label="Project" allowClear placeholder="All locations" value={project} onChange={setProject} options={(ch.data?.projects??[]).map((p:any)=>({value:p.id,label:p.code}))}/>
 <Select aria-label="Status" allowClear placeholder="Active records" value={status} onChange={setStatus} options={opt(['draft','in_review','returned','approved','active','disposed','archived'])}/>
 <Select aria-label="Flag" allowClear placeholder="Any flag" value={flag} onChange={setFlag} options={[{value:'calibration',label:'Calibration'},{value:'insurance',label:'Insurance'},{value:'service',label:'Service'},{value:'return_overdue',label:'Return overdue'}]}/></div></RegisterToolbar>
 <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" dataSource={rows} loading={r.isLoading} scroll={{x:1100}} rowSelection={{selectedRowKeys:sel,onChange:(k)=>setSel(k as string[])}} columns={[{title:'Tag / asset',render:(_:any,a:any)=><AssetCell a={a}/>},{title:'Location',render:(_:any,a:any)=><div className="vd-name"><span>{a.projectCode??'Head office'}{a.site?` · ${a.site}`:''}</span><small>{a.location||''}</small></div>},{title:'Holder',render:(_:any,a:any)=>a.holder?<div className="vd-name"><span>{a.holder.name}</span><small>{a.holder.dueReturn?`due ${day(a.holder.dueReturn)}`:a.holder.documentNo}</small></div>:a.custodian?.name??'—'},{title:'Cost',dataIndex:'cost',align:'right' as const,render:(v:any)=>inr(v,0)},{title:'Book value',dataIndex:'bookValue',align:'right' as const,render:(v:any)=>inr(v,0)},{title:'Availability',dataIndex:'availability',render:avail},{title:'Flags',dataIndex:'flags',render:(f:string[])=>flags(f)},{title:'State',dataIndex:'status',render:tag}]}/></Card></Space>;
}

export function AssetForm(){
 const {id}=useParams(),{entity,project,site}=useCtx(),nav=useNavigate(),[form]=Form.useForm(),[key]=useState(newKey),[busy,setBusy]=useState(false),[error,setError]=useState(''),[edited]=useState(()=>new Set<string>());
 const ch=useQuery({queryKey:['asset-choices'],queryFn:()=>api('/assets/choices')}),c=ch.data;
 const r=useQuery({queryKey:['asset',id],queryFn:()=>api(`/assets/${id}`),enabled:!!id});useRecordContext(id,r.data?.projectId,undefined,r.data?.entityId);
 const category=Form.useWatch('category',form),cost=Form.useWatch('cost',form),method=Form.useWatch('method',form),pid=Form.useWatch('projectId',form);
 const pol=useQuery({queryKey:['asset-policy',category,cost],queryFn:()=>api(`/assets/policy?category=${category}&cost=${cost??0}`),enabled:!!category});
 useEffect(()=>{if(r.data){const d=r.data;form.setFieldsValue({...d,custodianId:d.custodian?.id??null,vendorId:d.vendor?.id??null,cost:Number(d.cost),residualValue:Number(d.residualValue),wdvRate:Number(d.wdvRate),openingAccumulated:Number(d.openingAccumulated)});}},[r.data,form]);
 useEffect(()=>{if(!id&&!form.getFieldValue('entityId')){const es=c?.entities??[];const e=es.find((x:any)=>x.id===entity?.id)??es[0];if(e)form.setFieldValue('entityId',e.id);if(project&&!form.getFieldValue('projectId')&&(c?.projects??[]).some((p:any)=>p.id===project.id)){form.setFieldValue('projectId',project.id);if(site)form.setFieldValue('siteId',site.id);}}},[id,c,entity?.id,project,site,form]);
 const applyPolicy=(all=true)=>{const p=pol.data;if(!p)return;const v:any={lifeMonths:p.lifeMonths,residualValue:Number(p.residualValue),wdvRate:Number(p.wdvRate),calibrationRequired:p.calibrationRequired,policyBasis:p.policyBasis};
  if(all)edited.clear();form.setFieldsValue(Object.fromEntries(Object.entries(v).filter(([k])=>all||!edited.has(k))));};
 useEffect(()=>{if(!id&&pol.data)applyPolicy(false);},[pol.data]);// eslint-disable-line react-hooks/exhaustive-deps
 const save=async(v:any)=>{setBusy(true);setError('');try{const body=nullify({...v},['projectId','siteId','custodianId','vendorId','calibrationValidTo','insuranceValidTo','nextServiceDue','serviceIntervalDays','lifeMonths','residualValue','wdvRate','openingAsOf']);delete body.entityId;
  if(!id)for(const k of ['residualValue','wdvRate','lifeMonths','policyBasis'])if(!edited.has(k))body[k]=k==='policyBasis'?'':null;// untouched → server applies Schedule II default on the final cost
  for(const k of ['cost','residualValue','wdvRate','openingAccumulated'])if(body[k]!==null&&body[k]!==undefined)body[k]=String(body[k]);
  const d=await api(id?`/assets/${id}`:'/assets',{method:id?'PATCH':'POST',body:id?{...body,expectedVersion:r.data.version}:{...body,entityId:v.entityId},idempotencyKey:id?undefined:key});nav(`/assets/register/${d.id}`);}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const sites=(c?.projects??[]).find((p:any)=>p.id===pid)?.sites??[];
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Edit ${r.data?.tag??''}`:'Register asset'} sub="Finance verifies cost and acquisition evidence before the custodian commissions the asset. Useful life defaults to Companies Act Schedule II." crumbs={[CRUMB,{label:'Asset master',to:'/assets/register'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={save} onValuesChange={(ch)=>Object.keys(ch).forEach(k=>edited.add(k))} initialValues={{category:'survey_instrument',method:'slm',acquisitionDate:TODAY(),openingAccumulated:0,critical:false,calibrationRequired:true}}>
 <Card size="small" title="Identity & location" className="nested-card"><div className="wo-form-grid">
 {!id&&<Form.Item name="entityId" label="Owning company" rules={[{required:true}]}><Select options={(c?.entities??[]).map((e:any)=>({value:e.id,label:e.name}))}/></Form.Item>}
 <Form.Item name="tag" label="Asset tag" rules={[{required:true}]} extra="Unique within the company (printed on the QR label)"><Input maxLength={30} style={{textTransform:'uppercase'}} placeholder="TS-01"/></Form.Item>
 <Form.Item name="name" label="Asset name" rules={[{required:true}]}><Input maxLength={160} placeholder="Leica TS07 total station"/></Form.Item>
 <Form.Item name="category" label="Category" rules={[{required:true}]}><Select options={(c?.categories??[]).map((x:any)=>({value:x.value,label:x.label}))} popupMatchSelectWidth={false}/></Form.Item>
 <Form.Item name="make" label="Make"><Input maxLength={80}/></Form.Item><Form.Item name="modelNo" label="Model"><Input maxLength={80}/></Form.Item><Form.Item name="serialNo" label="Serial / chassis no."><Input maxLength={80}/></Form.Item>
 <Form.Item name="projectId" label="Home project" extra="Leave blank for head-office pool"><Select allowClear options={(c?.projects??[]).map((p:any)=>({value:p.id,label:`${p.code} · ${p.name}`}))} onChange={()=>form.setFieldValue('siteId',null)}/></Form.Item>
 <Form.Item name="siteId" label="Site"><Select allowClear disabled={!pid} options={sites.map((s:any)=>({value:s.id,label:`${s.code} · ${s.name}`}))}/></Form.Item>
 <Form.Item name="location" label="Location / store"><Input maxLength={200} placeholder="Site store, rack B"/></Form.Item>
 <Form.Item name="custodianId" label="Custodian"><Select allowClear showSearch optionFilterProp="label" options={(c?.users??[]).map((u:any)=>({value:u.id,label:u.name}))}/></Form.Item></div></Card>
 <Card size="small" title="Acquisition (verified by finance)" className="nested-card"><div className="wo-form-grid">
 <Form.Item name="vendorId" label="Supplier"><Select allowClear showSearch optionFilterProp="label" options={(c?.vendors??[]).map((v:any)=>({value:v.id,label:v.name}))}/></Form.Item>
 <Form.Item name="invoiceNo" label="Invoice no."><Input maxLength={60}/></Form.Item><Form.Item name="poRef" label="PO reference"><Input maxLength={60}/></Form.Item>
 <Form.Item name="acquisitionDate" label="Acquisition date" rules={[{required:true}]}><Input type="date" max={TODAY()}/></Form.Item>
 <Form.Item name="cost" label="Capitalised cost (₹)" rules={[{required:true}]} extra="Incl. freight, installation and non-recoverable tax"><InputNumber min={1} className="full-width"/></Form.Item>
 <Form.Item name="openingAccumulated" label="Opening accumulated dep. (₹)" extra="Only for assets migrated from the old register"><InputNumber min={0} className="full-width"/></Form.Item>
 <Form.Item name="openingAsOf" label="Opening dep. up to" extra="Date the opening figure is computed to"><Input type="date" max={TODAY()}/></Form.Item></div></Card>
 <Card size="small" title="Depreciation policy" className="nested-card" extra={<Button size="small" onClick={()=>applyPolicy(true)} disabled={!pol.data}>Apply Schedule II default</Button>}><div className="wo-form-grid">
 <Form.Item name="method" label="Method" rules={[{required:true}]}><Select options={opt(['slm','wdv'],METHOD)}/></Form.Item>
 <Form.Item name="lifeMonths" label="Useful life (months)" rules={[{required:true}]}><InputNumber min={1} max={600} className="full-width"/></Form.Item>
 <Form.Item name="residualValue" label="Residual value (₹)"><InputNumber min={0} className="full-width"/></Form.Item>
 {method==='wdv'&&<Form.Item name="wdvRate" label="WDV rate (% p.a.)"><InputNumber min={0} max={99.99} className="full-width"/></Form.Item>}
 <Form.Item name="policyBasis" label="Policy basis"><Input maxLength={300}/></Form.Item></div></Card>
 <Card size="small" title="Compliance & upkeep" className="nested-card"><div className="wo-form-grid">
 <Form.Item name="critical" label="Critical asset" valuePropName="checked" extra="Open blocking maintenance stops issue"><Switch/></Form.Item>
 <Form.Item name="calibrationRequired" label="Calibration required" valuePropName="checked" extra="Survey / QC instruments (NABL)"><Switch/></Form.Item>
 <Form.Item name="calibrationCertNo" label="Calibration certificate"><Input maxLength={60}/></Form.Item><Form.Item name="calibrationValidTo" label="Calibration valid to"><Input type="date"/></Form.Item>
 <Form.Item name="insurancePolicy" label="Insurance policy"><Input maxLength={60}/></Form.Item><Form.Item name="insuranceValidTo" label="Insurance valid to"><Input type="date"/></Form.Item>
 <Form.Item name="serviceIntervalDays" label="Service interval (days)"><InputNumber min={1} className="full-width"/></Form.Item><Form.Item name="nextServiceDue" label="Next service due"><Input type="date"/></Form.Item></div>
 <Form.Item name="notes" label="Notes"><Input.TextArea rows={2} maxLength={1000}/></Form.Item></Card>
 <Space><Button type="primary" htmlType="submit" loading={busy}>Save draft</Button><Button onClick={()=>nav(id?`/assets/register/${id}`:'/assets/register')}>Cancel</Button></Space></Form></Card></Space>;
}

function CommissionModal({d,open,onClose}:{d:any;open:boolean;onClose:()=>void}){
 const qc=useQueryClient(),{message}=App.useApp(),[on,setOn]=useState(TODAY()),[note,setNote]=useState(''),[error,setError]=useState('');
 const go=async()=>{setError('');try{await api(`/assets/${d.id}/commission`,{method:'POST',body:{expectedVersion:d.version,putToUseOn:on,note}});await qc.invalidateQueries();message.success('Asset commissioned — depreciation starts from the put-to-use date');onClose();}catch(e){setError(errorText(e));}};
 return <Modal open={open} title={`Commission ${d.tag}`} onCancel={onClose} onOk={go} okText="Commission">{error&&<Alert type="error" showIcon message={error} style={{marginBottom:12}}/>}{d.calibrationRequired&&<Alert type={d.calibrationValidTo?'info':'warning'} showIcon style={{marginBottom:12}} message={d.calibrationValidTo?`Calibration valid to ${day(d.calibrationValidTo)} (${d.calibrationCertNo||'no cert no.'})`:'Record the calibration certificate first ("Maintain details").'}/>}
 <Form layout="vertical"><Form.Item label="Put to use on" required htmlFor="commission-on"><Input id="commission-on" type="date" value={on} min={d.acquisitionDate} max={TODAY()} onChange={e=>setOn(e.target.value)}/></Form.Item><Form.Item label="Commissioning note" htmlFor="commission-note"><Input.TextArea id="commission-note" rows={2} value={note} onChange={e=>setNote(e.target.value)} placeholder="Installed and tested at Pier P3 store"/></Form.Item></Form></Modal>;
}

function DetailsModal({d,open,onClose}:{d:any;open:boolean;onClose:()=>void}){
 const qc=useQueryClient(),{message}=App.useApp(),[form]=Form.useForm(),[error,setError]=useState('');
 const ch=useQuery({queryKey:['asset-choices'],queryFn:()=>api('/assets/choices'),enabled:open}),c=ch.data,pid=Form.useWatch('projectId',form);
 useEffect(()=>{if(open)form.setFieldsValue({...d,custodianId:d.custodian?.id??null,reason:''});},[open,d,form]);
 const go=async()=>{setError('');try{const v=nullify(await form.validateFields(),['projectId','siteId','custodianId','calibrationValidTo','insuranceValidTo','nextServiceDue','serviceIntervalDays']);await api(`/assets/${d.id}/details`,{method:'POST',body:{...v,expectedVersion:d.version}});await qc.invalidateQueries();message.success('Asset details updated');onClose();}catch(e:any){if(e?.errorFields)return;setError(errorText(e));}};
 const sites=(c?.projects??[]).find((p:any)=>p.id===pid)?.sites??[];
 return <Modal open={open} width={760} title={`Maintain details · ${d.tag}`} onCancel={onClose} onOk={go} okText="Save">{error&&<Alert type="error" showIcon message={error} style={{marginBottom:12}}/>}<p className="muted">Cost and depreciation policy stay frozen after finance verification. Changes here are audited.</p>
 <Form form={form} layout="vertical"><div className="wo-form-grid">
 <Form.Item name="projectId" label="Home project"><Select allowClear options={(c?.projects??[]).map((p:any)=>({value:p.id,label:p.code}))} onChange={()=>form.setFieldValue('siteId',null)}/></Form.Item>
 <Form.Item name="siteId" label="Site"><Select allowClear options={sites.map((s:any)=>({value:s.id,label:s.code}))}/></Form.Item>
 <Form.Item name="location" label="Location / store"><Input maxLength={200}/></Form.Item>
 <Form.Item name="custodianId" label="Custodian"><Select allowClear showSearch optionFilterProp="label" options={(c?.users??[]).map((u:any)=>({value:u.id,label:u.name}))}/></Form.Item>
 <Form.Item name="calibrationCertNo" label="Calibration certificate"><Input maxLength={60}/></Form.Item><Form.Item name="calibrationValidTo" label="Calibration valid to"><Input type="date"/></Form.Item>
 <Form.Item name="insurancePolicy" label="Insurance policy"><Input maxLength={60}/></Form.Item><Form.Item name="insuranceValidTo" label="Insurance valid to"><Input type="date"/></Form.Item>
 <Form.Item name="serviceIntervalDays" label="Service interval (days)"><InputNumber min={1} className="full-width"/></Form.Item><Form.Item name="nextServiceDue" label="Next service due"><Input type="date"/></Form.Item>
 <Form.Item name="critical" label="Critical asset" valuePropName="checked"><Switch/></Form.Item></div>
 <Form.Item name="reason" label="Reason for change"><Input maxLength={300} placeholder="Shifted to Metro package store"/></Form.Item></Form></Modal>;
}

export function AssetDetail(){
 const {id}=useParams(),nav=useNavigate(),qc=useQueryClient(),{message}=App.useApp(),[modal,setModal]=useState<string>(),[reason,setReason]=useState('');
 const r=useQuery({queryKey:['asset',id],queryFn:()=>api(`/assets/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 if(!d)return <Loading r={r} what="asset"/>;
 const doArchive=async()=>{try{await api(`/assets/${id}/archive`,{method:'POST',body:{expectedVersion:d.version,reason}});setModal(undefined);qc.invalidateQueries();message.success('Asset archived');}catch(e){message.error(errorText(e));}};
 const steps=[{key:'draft',label:'Registered'},{key:'in_review',label:'Finance verification'},{key:'approved',label:'Verified'},{key:'active',label:'Commissioned'},{key:'disposed',label:'Disposed'}];
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.tag} · ${d.name}`} sub={`${d.categoryLabel} · ${d.make||''} ${d.modelNo||''} · S/N ${d.serialNo||'—'} · ${d.documentNo}`} crumbs={[CRUMB,{label:'Asset master',to:'/assets/register'},{label:d.tag}]}
  actions={<Space wrap>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/assets/register/${id}/edit`)}>Edit draft</Button>}
  {d.canCommission&&<Button type="primary" icon={<ThunderboltOutlined/>} onClick={()=>setModal('commission')}>Commission</Button>}
  {d.canIssue&&<Button type="primary" icon={<SwapOutlined/>} onClick={()=>nav(`/assets/issue/new?asset=${id}`)}>Issue</Button>}
  {d.canLogJob&&<Button icon={<ToolOutlined/>} onClick={()=>nav(`/assets/maintenance/new?asset=${id}`)}>Log maintenance</Button>}
  {d.canMaintain&&<Button onClick={()=>setModal('details')}>Maintain details</Button>}
  {d.canDispose&&<Button danger icon={<DeleteOutlined/>} onClick={()=>nav(`/assets/disposal/new?asset=${id}`)}>Sale / scrap</Button>}
  {d.canArchive&&<Button onClick={()=>setModal('archive')}>Archive</Button>}
  {d.lastVerification==='missing'&&d.canDispose&&<Button danger onClick={()=>nav(`/assets/disposal/new?asset=${id}&type=write_off`)}>Write off (missing)</Button>}
  <PrintButton to={`/print/asset-labels?ids=${id}`} label="QR label"/><PrintButton to={`/print/asset-card/${id}`} label="Asset card PDF"/><Transition path={`/assets/${id}`} record={d}/></Space>}/>
 <DocSteps steps={steps} status={d.status==='archived'?'disposed':d.status}/>
 {d.status==='archived'&&<Alert type="warning" showIcon message={`Archived ${day(d.archivedAt)}`} description={d.archiveReason}/>}
 {d.holder&&<Alert type="info" showIcon message={<>In custody of <b>{d.holder.name}</b> under <Link to={`/assets/issue/${d.holder.id}`}>{d.holder.documentNo}</Link> ({label(d.holder.status)}){d.holder.dueReturn?` — due back ${day(d.holder.dueReturn)}`:''}</>}/>}
 {d.flags.length>0&&<Alert type="warning" showIcon message="Attention" description={flags(d.flags)}/>}
 <RegisterOverview metrics={[{label:'Availability',value:AVAIL[d.availability]?.[1]??d.availability,tone:d.availability==='available'?'green':'amber',hint:d.putToUseOn?`In use since ${day(d.putToUseOn)}`:'Not commissioned'},{label:'Cost',value:inr(d.cost,0),hint:`Acquired ${day(d.acquisitionDate)}`},{label:'Accumulated dep.',value:inr(d.accumulated,0),hint:d.depPostedTo?`Posted to ${day(d.depPostedTo)}`:'Nothing posted'},{label:'Book value',value:inr(d.bookValue,0),tone:'green',hint:`Residual ${inr(d.residualValue,0)}`}]}/>
 <Tabs items={[{key:'o',label:'Overview',children:<Card className="card"><Descriptions bordered size="small" column={{xs:1,md:2}} items={[
  {label:'Owning company',children:d.entity},{label:'Location',children:`${d.projectCode??'Head office'}${d.site?` · ${d.site}`:''}${d.location?` — ${d.location}`:''}`},{label:'Custodian',children:d.custodian?.name??'—'},{label:'Supplier',children:d.vendor?.name??'—'},
  {label:'Invoice / PO',children:`${d.invoiceNo||'—'} / ${d.poRef||'—'}`},{label:'Depreciation',children:`${METHOD[d.method]} · ${d.lifeMonths} months${d.method==='wdv'?` · ${d.wdvRate}% p.a.`:''}`},{label:'Policy basis',children:d.policyBasis||'—'},{label:'Opening accumulated',children:inr(d.openingAccumulated)},
  {label:'Calibration',children:d.calibrationRequired?`${d.calibrationCertNo||'—'} · valid to ${day(d.calibrationValidTo)}`:'Not required'},{label:'Insurance',children:d.insurancePolicy?`${d.insurancePolicy} · to ${day(d.insuranceValidTo)}`:'—'},
  {label:'Service plan',children:d.serviceIntervalDays?`Every ${d.serviceIntervalDays} days · next ${day(d.nextServiceDue)}`:'—'},{label:'Critical',children:d.critical?'Yes — blocking maintenance stops issue':'No'},
  {label:'Physical verification',children:d.lastVerifiedOn?<>{day(d.lastVerifiedOn)} · {flags([d.lastVerification])}</>:'Not yet verified'},{label:'Opening dep. (migrated)',children:Number(d.openingAccumulated)?`${inr(d.openingAccumulated)} up to ${day(d.openingAsOf)}`:'—'},{label:'Commissioned',children:d.commissionedAt?`${day(d.putToUseOn)} by ${d.commissionedBy}${d.commissionNote?` — ${d.commissionNote}`:''}`:'—'},{label:'Notes',children:d.notes||'—'}]}/></Card>},
  {key:'c',label:`Custody (${d.custody.length})`,children:<Card className="card"><Table rowKey="id" size="small" pagination={false} dataSource={d.custody} locale={{emptyText:<Empty description="Never issued"/>}} columns={[{title:'Issue',render:(_:any,x:any)=><Link to={`/assets/issue/${x.id}`}>{x.documentNo}</Link>},{title:'Recipient',render:(_:any,x:any)=>`${x.recipient} (${RTYPE[x.recipientType]})`},{title:'Issued',dataIndex:'issueDate',render:day},{title:'Due',dataIndex:'dueReturn',render:day},{title:'Returned',dataIndex:'returnedOn',render:day},{title:'Condition',render:(_:any,x:any)=>`${label(x.conditionOut)} → ${x.conditionIn?label(x.conditionIn):'—'}`},{title:'Exceptions',dataIndex:'exceptions',render:(f:string[])=>flags(f,'—')},{title:'State',dataIndex:'status',render:tag}]}/></Card>},
  {key:'m',label:`Maintenance (${d.jobs.length})`,children:<Card className="card"><Table rowKey="id" size="small" pagination={false} dataSource={d.jobs} locale={{emptyText:<Empty description="No jobs"/>}} columns={[{title:'Job',render:(_:any,x:any)=><Link to={`/assets/maintenance/${x.id}`}>{x.documentNo}</Link>},{title:'Kind',dataIndex:'kind',render:(v:string)=>KIND[v]},{title:'Task',dataIndex:'task'},{title:'Stage',dataIndex:'stage',render:label},{title:'Blocks issue',dataIndex:'blocksIssue',render:(v:boolean)=>v?<Tag color="orange">Yes</Tag>:'No'},{title:'Cost',dataIndex:'totalCost',align:'right' as const,render:(v:any)=>inr(v)},{title:'State',dataIndex:'status',render:tag}]}/></Card>},
  {key:'d',label:'Depreciation',children:<Space direction="vertical" className="full-width"><Card className="card" title="Posted / previewed charges"><Table rowKey={(x:any)=>`${x.runId}${x.to}`} size="small" pagination={false} dataSource={d.depreciation} locale={{emptyText:<Empty description="No runs yet"/>}} columns={[{title:'Run',render:(_:any,x:any)=><Link to={`/assets/depreciation/${x.runId}`}>{x.documentNo}</Link>},{title:'Period',render:(_:any,x:any)=>`${day(x.from)} → ${day(x.to)}`},{title:'Days',dataIndex:'days',align:'right' as const},{title:'Opening',dataIndex:'opening',align:'right' as const,render:(v:any)=>inr(v)},{title:'Charge',dataIndex:'charge',align:'right' as const,render:(v:any)=><b>{inr(v)}</b>},{title:'Closing',dataIndex:'closing',align:'right' as const,render:(v:any)=>inr(v)},{title:'State',render:(_:any,x:any)=>x.posted?<Tag color="green">Posted</Tag>:x.reversed?<Tag color="red">Reversed</Tag>:<Tag>{label(x.status)}</Tag>}]}/></Card>
   <Card className="card" title="Projected schedule (financial years)"><Table rowKey="fy" size="small" pagination={false} dataSource={d.projection} locale={{emptyText:<Empty description="Commission the asset to see its schedule"/>}} columns={[{title:'FY',dataIndex:'fy'},{title:'Opening WDV',dataIndex:'opening',align:'right' as const,render:(v:any)=>inr(v)},{title:'Charge',dataIndex:'charge',align:'right' as const,render:(v:any)=>inr(v)},{title:'Closing WDV',dataIndex:'closing',align:'right' as const,render:(v:any)=>inr(v)}]}/></Card></Space>},
  {key:'x',label:'Disposal',children:<Card className="card"><Table rowKey="id" size="small" pagination={false} dataSource={d.disposals} locale={{emptyText:<Empty description="Not disposed"/>}} columns={[{title:'Disposal',render:(_:any,x:any)=><Link to={`/assets/disposal/${x.id}`}>{x.documentNo}</Link>},{title:'Type',dataIndex:'type',render:(v:string)=>DTYPE[v]},{title:'Effective',dataIndex:'effectiveDate',render:day},{title:'Proceeds',dataIndex:'value',align:'right' as const,render:(v:any)=>inr(v)},{title:'Gain / (loss)',dataIndex:'gainLoss',align:'right' as const,render:(v:any)=>inr(v)},{title:'State',dataIndex:'status',render:tag}]}/></Card>},
  {key:'f',label:'Documents',children:<RecordAttachments record={d.id} entity={d.entityId} ownerType="assets.asset" editable={d.canEdit||['approved','active'].includes(d.status)} basePath={`/assets/register/${id}`} backLabel="Back to asset" title="Invoice, warranty, calibration certificate, insurance, photos"/>},
  {key:'a',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/>
 <CommissionModal d={d} open={modal==='commission'} onClose={()=>setModal(undefined)}/><DetailsModal d={d} open={modal==='details'} onClose={()=>setModal(undefined)}/>
 <Modal open={modal==='archive'} title="Archive asset" onCancel={()=>setModal(undefined)} onOk={doArchive} okText="Archive" okButtonProps={{disabled:!reason.trim(),danger:true}}><p className="muted">Allowed after disposal (or for an uncommissioned registration error). History stays readable.</p><Input.TextArea rows={3} value={reason} onChange={e=>setReason(e.target.value)}/></Modal></Space>;
}

// ---- AS-02 / AS-03 custody ---------------------------------------------------------------------------------------------
export function AssetIssues({mode='issue'}:{mode?:'issue'|'return'}){
 const {entity}=useCtx(),nav=useNavigate(),exp=useExport(),[search,setSearch]=useState(''),[status,setStatus]=useState<string>(),[exception,setException]=useState(false);
 const isReturn=mode==='return';
 const qs=qsOf({entity:entity?.id,status,search,returnable:isReturn&&!status?1:undefined,exception:exception?1:undefined});
 const r=useQuery({queryKey:['asset-issues',qs],queryFn:()=>api(`/asset-issues?${qs}`)}),rows=r.data?.items??[];
 const ch=useQuery({queryKey:['asset-issue-choices'],queryFn:()=>api('/asset-issues/choices'),enabled:!isReturn});
 return <Space direction="vertical" className="full-width"><PageHeader title={isReturn?'Asset return':'Asset issue'} sub={isReturn?'Receive issued assets: record condition and damage; damaged returns are quarantined into a maintenance job automatically. Late and damaged returns stay visible as exceptions.':'Reserve an available asset, approve the custody change (PM), then hand over against the recipient’s signature. Only one open custody can exist per asset.'} crumbs={[CRUMB,{label:isReturn?'Asset return':'Asset issue'}]}
  actions={!isReturn&&(ch.data?.assets??[]).length>0&&<Button type="primary" icon={<SwapOutlined/>} onClick={()=>nav('/assets/issue/new')}>Issue asset</Button>}/>
 {r.error&&<Alert type="error" message={errorText(r.error)}/>}
 <RegisterOverview loading={r.isLoading} metrics={isReturn?[{label:'Out with holders',value:rows.filter((i:any)=>i.status==='issued').length,hint:'Awaiting return'},{label:'Overdue',value:rows.filter((i:any)=>i.exceptions.includes('overdue')).length,tone:'amber',hint:'Past due-return date'},{label:'Returned late',value:rows.filter((i:any)=>i.exceptions.includes('late_return')).length,hint:'Exception'},{label:'Damaged',value:rows.filter((i:any)=>i.exceptions.includes('damaged')).length,tone:'amber',hint:'Sent to maintenance'}]
  :[{label:'Custody records',value:rows.length,hint:entity?.name??''},{label:'Awaiting PM',value:rows.filter((i:any)=>i.status==='in_review').length,tone:'amber',hint:'Reserved'},{label:'Ready for handover',value:rows.filter((i:any)=>i.status==='approved').length,hint:'Recipient to sign'},{label:'Issued',value:rows.filter((i:any)=>i.status==='issued').length,tone:'green',hint:`${rows.filter((i:any)=>i.exceptions.includes('overdue')).length} overdue`}]}/>
 <Card className="card register-card"><RegisterToolbar title={isReturn?'Returnable & returned assets':'Custody register'} count={rows.length} text={search} onSearch={setSearch} onRefresh={()=>r.refetch()} loading={r.isFetching} actions={<Button icon={<DownloadOutlined/>} onClick={()=>exp(`/asset-issues/export?${qs}`,'asset-custody-register.csv')}>Export CSV</Button>}><div className="register-filters">
 <Select aria-label="Status" allowClear placeholder={isReturn?'Issued (returnable)':'All statuses'} value={status} onChange={setStatus} options={opt(isReturn?['issued','closed']:['draft','in_review','returned','approved','issued','closed','rejected'])}/>
 <Space><Switch checked={exception} onChange={setException}/><span>Exceptions only</span></Space></div></RegisterToolbar>
 <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" dataSource={rows} loading={r.isLoading} scroll={{x:1000}} columns={[{title:'Issue',render:(_:any,i:any)=><DocCell to={`/assets/issue/${i.id}`} d={i} sub={day(i.issueDate)}/>},{title:'Asset',render:(_:any,i:any)=><AssetCell a={i.asset}/>},{title:'Recipient',render:(_:any,i:any)=><div className="vd-name"><span>{i.recipientName}</span><small>{RTYPE[i.recipientType]}{i.projectCode?` · ${i.projectCode}`:''}</small></div>},{title:'Due return',dataIndex:'dueReturn',render:day},{title:isReturn?'Returned':'Condition',render:(_:any,i:any)=>isReturn?(i.returnedOn?`${day(i.returnedOn)} · ${label(i.conditionIn)}`:'—'):label(i.conditionOut)},{title:'Exceptions',dataIndex:'exceptions',render:(f:string[])=>flags(f,'—')},{title:'State',dataIndex:'status',render:tag}]}/></Card></Space>;
}

export function IssueForm(){
 const {id}=useParams(),[sp]=useSearchParams(),nav=useNavigate(),[form]=Form.useForm(),[key]=useState(newKey),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const ch=useQuery({queryKey:['asset-issue-choices'],queryFn:()=>api('/asset-issues/choices')}),c=ch.data;
 const r=useQuery({queryKey:['asset-issue',id],queryFn:()=>api(`/asset-issues/${id}`),enabled:!!id});useRecordContext(id,r.data?.projectId,undefined,r.data?.entityId);
 const assetId=Form.useWatch('assetId',form),rtype=Form.useWatch('recipientType',form),pid=Form.useWatch('projectId',form);
 const sel=(c?.assets??[]).find((a:any)=>a.id===assetId);
 useEffect(()=>{if(r.data){const d=r.data;form.setFieldsValue({...d,assetId:d.asset.id,recipientId:d.recipient?.id??null,recipientVendorId:d.recipientVendor?.id??null});}},[r.data,form]);
 useEffect(()=>{const a=sp.get('asset');if(!id&&a&&c&&!form.getFieldValue('assetId')){form.setFieldValue('assetId',a);const x=c.assets.find((y:any)=>y.id===a);if(x)form.setFieldsValue({projectId:x.projectId,siteId:x.siteId,location:x.location});}},[id,sp,c,form]);
 const save=async(v:any)=>{setBusy(true);setError('');try{const body=nullify({...v},['dueReturn','projectId','siteId','recipientId','recipientVendorId']);
  const d=await api(id?`/asset-issues/${id}`:'/asset-issues',{method:id?'PATCH':'POST',body:id?{...body,expectedVersion:r.data.version}:body,idempotencyKey:id?undefined:key});nav(`/assets/issue/${d.id}`);}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const sites=(c?.projects??[]).find((p:any)=>p.id===pid)?.sites??[];
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Edit ${r.data?.documentNo??''}`:'Issue asset'} sub="Submitting reserves the asset; PM approval confirms the custody change; the recipient signs at handover." crumbs={[CRUMB,{label:'Asset issue',to:'/assets/issue'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 {c&&!c.assets.length&&!id&&<Alert type="warning" showIcon message="No available asset in your scope — assets must be verified, commissioned and free of custody / blocking maintenance."/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={save} initialValues={{recipientType:'employee',issueDate:TODAY(),conditionOut:'good'}}><div className="wo-form-grid">
 <Form.Item name="assetId" label="Asset" rules={[{required:true}]}><Select disabled={!!id} showSearch optionFilterProp="label" options={(c?.assets??[]).map((a:any)=>({value:a.id,label:`${a.tag} · ${a.name}`}))} onChange={(v)=>{const x=c?.assets.find((y:any)=>y.id===v);if(x)form.setFieldsValue({projectId:x.projectId,siteId:x.siteId,location:x.location});}}/></Form.Item>
 <Form.Item name="recipientType" label="Issue to" rules={[{required:true}]}><Radio.Group options={opt(c?.recipientTypes??['employee','subcontractor','site'],RTYPE)} optionType="button"/></Form.Item>
 {rtype==='employee'&&<Form.Item name="recipientId" label="Employee" rules={[{required:true}]}><Select showSearch optionFilterProp="label" options={(c?.users??[]).map((u:any)=>({value:u.id,label:u.name}))}/></Form.Item>}
 {rtype==='subcontractor'&&<Form.Item name="recipientVendorId" label="Sub-contractor" rules={[{required:true}]}><Select showSearch optionFilterProp="label" options={(c?.vendors??[]).map((v:any)=>({value:v.id,label:v.name}))}/></Form.Item>}
 <Form.Item name="projectId" label="Project"><Select allowClear options={(c?.projects??[]).map((p:any)=>({value:p.id,label:`${p.code} · ${p.name}`}))} onChange={()=>form.setFieldValue('siteId',null)}/></Form.Item>
 <Form.Item name="siteId" label="Site" rules={rtype==='site'?[{required:true}]:[]}><Select allowClear options={sites.map((s:any)=>({value:s.id,label:`${s.code} · ${s.name}`}))}/></Form.Item>
 <Form.Item name="location" label="Work location"><Input maxLength={200} placeholder="Pier P3 – P5 layout"/></Form.Item>
 <Form.Item name="issueDate" label="Issue date" rules={[{required:true}]}><Input type="date"/></Form.Item><Form.Item name="dueReturn" label="Due return"><Input type="date"/></Form.Item>
 <Form.Item name="conditionOut" label="Condition at issue"><Select options={opt((c?.conditions??['new','good','fair']).filter((x:string)=>x!=='unserviceable'))}/></Form.Item>
 <Form.Item name="accessories" label="Accessories handed over"><Input maxLength={500} placeholder="Tripod, prism pole, 2 batteries, charger"/></Form.Item></div>
 {sel?.calibrationRequired&&<Alert type="info" showIcon style={{marginBottom:12}} message={`Calibration valid to ${day(sel.calibrationValidTo)}`}/>}
 <Form.Item name="purpose" label="Purpose"><Input.TextArea rows={2} maxLength={500}/></Form.Item>
 <Space><Button type="primary" htmlType="submit" loading={busy}>Save draft</Button><Button onClick={()=>nav(id?`/assets/issue/${id}`:'/assets/issue')}>Cancel</Button></Space></Form></Card></Space>;
}

export function IssueDetail(){
 const {id}=useParams(),nav=useNavigate(),qc=useQueryClient(),{message}=App.useApp(),[modal,setModal]=useState<string>(),[form]=Form.useForm(),[error,setError]=useState('');
 const r=useQuery({queryKey:['asset-issue',id],queryFn:()=>api(`/asset-issues/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 const cond=Form.useWatch('conditionIn',form);
 if(!d)return <Loading r={r} what="issue"/>;
 const open=(m:string)=>{setError('');form.resetFields();form.setFieldsValue(m==='handover'?{acknowledgedBy:d.recipientName,conditionOut:d.conditionOut}:{returnedOn:TODAY(),conditionIn:'good',outcome:'available'});setModal(m);};
 const go=async()=>{setError('');try{const v=await form.validateFields();await api(`/asset-issues/${id}/${modal}`,{method:'POST',body:{...v,expectedVersion:d.version}});await qc.invalidateQueries();message.success(modal==='handover'?'Handed over — custody active':'Return recorded');setModal(undefined);}catch(e:any){if(e?.errorFields)return;setError(errorText(e));}};
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${d.asset.tag}`} sub={`${d.asset.name} → ${d.recipientName} (${RTYPE[d.recipientType]})`} crumbs={[CRUMB,{label:'Asset issue',to:'/assets/issue'},{label:d.documentNo}]}
  actions={<Space wrap>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/assets/issue/${id}/edit`)}>Edit draft</Button>}{d.canHandover&&<Button type="primary" icon={<SwapOutlined/>} onClick={()=>open('handover')}>Handover</Button>}{d.canReturn&&<Button type="primary" icon={<RollbackOutlined/>} onClick={()=>open('return')}>Receive return</Button>}<PrintButton to={`/print/asset-issue/${id}`} label="Issue slip PDF"/><Transition path={`/asset-issues/${id}`} record={d} label={{submit:'Submit (reserve)',approve:'Approve custody'}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Draft'},{key:'in_review',label:'Reserved · PM'},{key:'approved',label:'Approved'},{key:'issued',label:'Handed over'},{key:'closed',label:'Returned'}]} status={d.status}/>
 {d.exceptions.length>0&&<Alert type="warning" showIcon message="Exceptions" description={flags(d.exceptions)}/>}
 {d.maintenanceJob&&<Alert type="info" showIcon message={<>Returned asset quarantined under maintenance job <Link to={`/assets/maintenance/${d.maintenanceJob.id}`}>{d.maintenanceJob.documentNo}</Link></>}/>}
 <Card className="card"><Descriptions bordered size="small" column={{xs:1,md:2}} items={[{label:'Asset',children:<Link to={`/assets/register/${d.asset.id}`}>{d.asset.tag} · {d.asset.name}</Link>},{label:'Recipient',children:d.recipientName},{label:'Project / site',children:`${d.projectCode??'—'}${d.site?` · ${d.site}`:''}`},{label:'Work location',children:d.location||'—'},
  {label:'Issue date',children:day(d.issueDate)},{label:'Due return',children:day(d.dueReturn)},{label:'Condition out',children:label(d.conditionOut)},{label:'Accessories',children:d.accessories||'—'},{label:'Purpose',children:d.purpose||'—'},
  {label:'Handed over',children:d.handedOverAt?`${day(d.handedOverAt)} by ${d.handedOverBy} · signed by ${d.acknowledgedBy}`:'—'},
  {label:'Returned',children:d.returnedOn?`${day(d.returnedOn)} · ${label(d.conditionIn)} · received by ${d.receivedBy}`:'—'},{label:'Damage / outcome',children:d.returnedOn?`${d.damageNote||'No damage'} → ${label(d.returnOutcome)}`:'—'}]}/></Card>
 <Tabs items={[{key:'f',label:'Signed slip & photos',children:<RecordAttachments record={d.id} entity={d.entityId} ownerType="assets.assetissue" editable={d.canEdit||['approved','issued'].includes(d.status)} basePath={`/assets/issue/${id}`} backLabel="Back to issue" title="Signed issue slip, handover / return photos"/>},{key:'a',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/>
 <Modal open={!!modal} title={modal==='handover'?'Handover to recipient':'Receive returned asset'} onCancel={()=>setModal(undefined)} onOk={go} okText="Record">{error&&<Alert type="error" showIcon message={error} style={{marginBottom:12}}/>}
 <Form form={form} layout="vertical">{modal==='handover'?<><Form.Item name="acknowledgedBy" label="Signed for by (recipient name)" rules={[{required:true}]}><Input maxLength={160}/></Form.Item><Form.Item name="conditionOut" label="Condition at handover"><Select options={opt(['new','good','fair','damaged'])}/></Form.Item><p className="muted">Upload the signed issue slip under “Signed slip & photos”.</p></>
 :<><Form.Item name="returnedOn" label="Returned on" rules={[{required:true}]}><Input type="date" max={TODAY()}/></Form.Item><Form.Item name="conditionIn" label="Condition on return" rules={[{required:true}]}><Select options={opt(['new','good','fair','damaged','unserviceable'])}/></Form.Item>
 <Form.Item name="damageNote" label="Damage / missing accessories" rules={['damaged','unserviceable'].includes(cond)?[{required:true,message:'Describe the damage'}]:[]}><Input.TextArea rows={2} maxLength={1000}/></Form.Item>
 {!['damaged','unserviceable'].includes(cond)&&<Form.Item name="outcome" label="After receiving"><Radio.Group options={[{value:'available',label:'Release to available'},{value:'maintenance',label:'Quarantine for check'}]}/></Form.Item>}
 {['damaged','unserviceable'].includes(cond)&&<Alert type="warning" showIcon message="A blocking corrective maintenance job will be opened automatically."/>}</>}</Form></Modal></Space>;
}

// ---- AS-04 Sale / scrap ------------------------------------------------------------------------------------------------
export function Disposals(){
 const {entity}=useCtx(),nav=useNavigate(),exp=useExport(),[search,setSearch]=useState(''),[status,setStatus]=useState<string>();
 const qs=qsOf({entity:entity?.id,status,search});
 const r=useQuery({queryKey:['asset-disposals',qs],queryFn:()=>api(`/asset-disposals?${qs}`)}),rows=r.data?.items??[];
 const ch=useQuery({queryKey:['asset-disposal-choices'],queryFn:()=>api('/asset-disposals/choices')});
 const done=rows.filter((x:any)=>x.status==='approved');
 return <Space direction="vertical" className="full-width"><PageHeader title="Asset sale / scrap" sub="Custody must be closed first. Book value is frozen on submission; finance approval retires the asset and raises the gain / loss event for accounts." crumbs={[CRUMB,{label:'Sale / scrap'}]} actions={(ch.data?.assets??[]).length>0&&<Button type="primary" danger icon={<PlusOutlined/>} onClick={()=>nav('/assets/disposal/new')}>New disposal</Button>}/>
 {r.error&&<Alert type="error" message={errorText(r.error)}/>}
 <RegisterOverview loading={r.isLoading} metrics={[{label:'Disposals',value:rows.length,hint:entity?.name??''},{label:'Awaiting finance',value:rows.filter((x:any)=>x.status==='in_review').length,tone:'amber',hint:'Finance checker'},{label:'Proceeds (approved)',value:inr(done.reduce((s:number,x:any)=>s+Number(x.value),0),0),tone:'green',hint:`${done.length} retired`},{label:'Net gain / (loss)',value:inr(done.reduce((s:number,x:any)=>s+Number(x.gainLoss),0),0),hint:'vs frozen book value'}]}/>
 <Card className="card register-card"><RegisterToolbar title="Disposal register" count={rows.length} text={search} onSearch={setSearch} onRefresh={()=>r.refetch()} loading={r.isFetching} actions={<Button icon={<DownloadOutlined/>} onClick={()=>exp(`/asset-disposals/export?${qs}`,'asset-disposals.csv')}>Export CSV</Button>}><div className="register-filters"><Select aria-label="Status" allowClear placeholder="All statuses" value={status} onChange={setStatus} options={opt(['draft','in_review','returned','approved','rejected'])}/></div></RegisterToolbar>
 <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" dataSource={rows} loading={r.isLoading} scroll={{x:900}} columns={[{title:'Disposal',render:(_:any,x:any)=><DocCell to={`/assets/disposal/${x.id}`} d={x} sub={day(x.effectiveDate)}/>},{title:'Asset',render:(_:any,x:any)=><AssetCell a={x.asset}/>},{title:'Type',dataIndex:'disposalType',render:(v:string)=>DTYPE[v]},{title:'Book value',dataIndex:'bookValueAt',align:'right' as const,render:(v:any)=>inr(v)},{title:'Proceeds',dataIndex:'value',align:'right' as const,render:(v:any)=>inr(v)},{title:'Gain / (loss)',dataIndex:'gainLoss',align:'right' as const,render:(v:any)=><span style={{color:Number(v)<0?'#DC3545':'#367A3F'}}>{inr(v)}</span>},{title:'State',dataIndex:'status',render:tag}]}/></Card></Space>;
}

export function DisposalForm(){
 const {id}=useParams(),[sp]=useSearchParams(),nav=useNavigate(),[form]=Form.useForm(),[key]=useState(newKey),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const ch=useQuery({queryKey:['asset-disposal-choices'],queryFn:()=>api('/asset-disposals/choices')}),c=ch.data;
 const r=useQuery({queryKey:['asset-disposal',id],queryFn:()=>api(`/asset-disposals/${id}`),enabled:!!id});useRecordContext(id,r.data?.projectId,undefined,r.data?.entityId);
 const assetId=Form.useWatch('assetId',form),type=Form.useWatch('disposalType',form),value=Form.useWatch('value',form);
 const a=(c?.assets??[]).find((x:any)=>x.id===assetId)??(r.data?{bookValue:r.data.bookValueAt,cost:r.data.costAt,accumulated:r.data.accumulatedAt}:undefined);
 useEffect(()=>{if(r.data)form.setFieldsValue({...r.data,assetId:r.data.asset.id,value:Number(r.data.value),gstRate:Number(r.data.gstRate)});},[r.data,form]);
 useEffect(()=>{const x=sp.get('asset');if(!id&&x&&!form.getFieldValue('assetId'))form.setFieldValue('assetId',x);const ty=sp.get('type');if(!id&&ty)form.setFieldsValue({disposalType:ty,value:0,reason:ty==='write_off'?'Not traced in physical verification':undefined});},[id,sp,form]);
 const save=async(v:any)=>{setBusy(true);setError('');try{const body={...v,value:String(v.value??0),gstRate:String(v.gstRate??0)};
  const d=await api(id?`/asset-disposals/${id}`:'/asset-disposals',{method:id?'PATCH':'POST',body:id?{...body,expectedVersion:r.data.version}:body,idempotencyKey:id?undefined:key});nav(`/assets/disposal/${d.id}`);}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const gl=a?Number(value??0)-Number(a.bookValue):undefined;
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Edit ${r.data?.documentNo??''}`:'New sale / scrap'} sub="Attach the disposal committee minutes / auction record / FIR (write-off). Values are frozen once submitted." crumbs={[CRUMB,{label:'Sale / scrap',to:'/assets/disposal'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={save} initialValues={{disposalType:'sale',effectiveDate:TODAY(),value:0,gstRate:18}}><div className="wo-form-grid">
 <Form.Item name="assetId" label="Asset" rules={[{required:true}]}><Select disabled={!!id} showSearch optionFilterProp="label" options={(c?.assets??[]).map((x:any)=>({value:x.id,label:`${x.tag} · ${x.name} (${AVAIL[x.availability]?.[1]??x.availability})`}))}/></Form.Item>
 <Form.Item name="disposalType" label="Disposal type" rules={[{required:true}]}><Select options={opt(['sale','scrap','write_off'],DTYPE)}/></Form.Item>
 <Form.Item name="effectiveDate" label="Effective date" rules={[{required:true}]}><Input type="date" max={TODAY()}/></Form.Item>
 {type!=='write_off'&&<Form.Item name="value" label={type==='sale'?'Sale value excl. GST (₹)':'Scrap realisation (₹)'}><InputNumber min={0} className="full-width"/></Form.Item>}
 {type!=='write_off'&&<Form.Item name="gstRate" label="GST rate (%)"><InputNumber min={0} max={28} className="full-width"/></Form.Item>}
 {type!=='write_off'&&<Form.Item name="buyerName" label="Buyer" rules={type==='sale'?[{required:true}]:[]}><Input maxLength={160}/></Form.Item>}
 {type!=='write_off'&&<Form.Item name="buyerGstin" label="Buyer GSTIN"><Input maxLength={15} style={{textTransform:'uppercase'}}/></Form.Item>}
 <Form.Item name="reference" label="Authority / reference"><Input maxLength={120} placeholder="Disposal committee minutes no. / auction lot / FIR no."/></Form.Item></div>
 <Form.Item name="reason" label="Reason" rules={[{required:true}]}><Input.TextArea rows={2} maxLength={1000}/></Form.Item>
 {a&&<Alert type="info" showIcon style={{marginBottom:12}} message={<>Cost {inr(a.cost)} · accumulated {inr(a.accumulated)} · book value <b>{inr(a.bookValue)}</b> → estimated {gl!==undefined&&gl<0?'loss':'gain'} <b>{inr(Math.abs(gl??0))}</b></>}/>}
 <Space><Button type="primary" htmlType="submit" loading={busy}>Save draft</Button><Button onClick={()=>nav(id?`/assets/disposal/${id}`:'/assets/disposal')}>Cancel</Button></Space></Form></Card></Space>;
}

export function DisposalDetail(){
 const {id}=useParams(),nav=useNavigate();
 const r=useQuery({queryKey:['asset-disposal',id],queryFn:()=>api(`/asset-disposals/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 if(!d)return <Loading r={r} what="disposal"/>;
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${DTYPE[d.disposalType]}`} sub={`${d.asset.tag} · ${d.asset.name} · effective ${day(d.effectiveDate)}`} crumbs={[CRUMB,{label:'Sale / scrap',to:'/assets/disposal'},{label:d.documentNo}]}
  actions={<Space wrap>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/assets/disposal/${id}/edit`)}>Edit draft</Button>}<PrintButton to={`/print/asset-disposal/${id}`} label="Disposal note PDF"/><Transition path={`/asset-disposals/${id}`} record={d} label={{approve:'Approve & retire asset'}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Draft'},{key:'in_review',label:'Finance'},{key:'approved',label:'Retired'}]} status={d.status}/>
 {d.openCustody&&<Alert type="error" showIcon message={<>Asset is in custody under <Link to={`/assets/issue/${d.openCustody.id}`}>{d.openCustody.documentNo}</Link> — receive the return before submitting.</>}/>}
 <RegisterOverview metrics={[{label:'Cost',value:inr(d.costAt,0),hint:`Acquired ${day(d.acquisitionDate)}`},{label:'Accumulated dep.',value:inr(d.accumulatedAt,0),hint:'Frozen'},{label:'Book value',value:inr(d.bookValueAt,0),hint:'At disposal'},{label:Number(d.gainLoss)<0?'Loss':'Gain',value:inr(Math.abs(Number(d.gainLoss)),0),tone:Number(d.gainLoss)<0?'amber':'green',hint:`Proceeds ${inr(d.value,0)} + GST ${inr(d.gstAmount,0)}`}]}/>
 <Card className="card"><Descriptions bordered size="small" column={{xs:1,md:2}} items={[{label:'Asset',children:<Link to={`/assets/register/${d.asset.id}`}>{d.asset.tag} · {d.asset.name}</Link>},{label:'Make / serial',children:`${d.assetMake||'—'} / ${d.assetSerial||'—'}`},{label:'Buyer',children:d.buyerName?`${d.buyerName}${d.buyerGstin?` · ${d.buyerGstin}`:''}`:'—'},{label:'Authority / reference',children:d.reference||'—'},{label:'Reason',children:d.reason},{label:'Approved',children:d.approvedAt?day(d.approvedAt):'—'}]}/></Card>
 <Tabs items={[{key:'f',label:'Evidence',children:<RecordAttachments record={d.id} entity={d.entityId} ownerType="assets.assetdisposal" editable={d.canEdit} basePath={`/assets/disposal/${id}`} backLabel="Back to disposal" title="Committee minutes, auction / sale invoice, FIR / survey report"/>},{key:'a',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/></Space>;
}

// ---- AS-05 Depreciation --------------------------------------------------------------------------------------------------
export function DepreciationRuns(){
 const {entity}=useCtx(),nav=useNavigate(),[status,setStatus]=useState<string>(),[search,setSearch]=useState('');
 const qs=qsOf({entity:entity?.id,status,search});
 const r=useQuery({queryKey:['asset-depreciation',qs],queryFn:()=>api(`/asset-depreciation?${qs}`)}),rows=r.data?.items??[];
 const ch=useQuery({queryKey:['asset-dep-choices'],queryFn:()=>api('/asset-depreciation/choices')});
 const posted=rows.filter((x:any)=>x.status==='posted');
 return <Space direction="vertical" className="full-width"><PageHeader title="Asset depreciation" sub="Preview a period run (day-based SLM / WDV on the approved policy), then the finance checker posts it. Each asset + period posts once; reversal restores the earlier basis." crumbs={[CRUMB,{label:'Depreciation'}]} actions={ch.data?.canCreate&&<Button type="primary" icon={<PlusOutlined/>} onClick={()=>nav('/assets/depreciation/new')}>New run</Button>}/>
 {r.error&&<Alert type="error" message={errorText(r.error)}/>}
 <RegisterOverview loading={r.isLoading} metrics={[{label:'Runs',value:rows.length,hint:entity?.name??''},{label:'Posted',value:posted.length,tone:'green',hint:inr(posted.reduce((s:number,x:any)=>s+Number(x.total),0),0)},{label:'Awaiting finance',value:rows.filter((x:any)=>x.status==='in_review').length,tone:'amber',hint:'Checker posts'},{label:'Reversed',value:rows.filter((x:any)=>x.status==='reversed').length,hint:'With reason'}]}/>
 <Card className="card register-card"><RegisterToolbar title="Depreciation runs" count={rows.length} text={search} onSearch={setSearch} onRefresh={()=>r.refetch()} loading={r.isFetching}><div className="register-filters"><Select aria-label="Status" allowClear placeholder="All statuses" value={status} onChange={setStatus} options={opt(['draft','in_review','returned','posted','reversed'])}/></div></RegisterToolbar>
 <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" dataSource={rows} loading={r.isLoading} columns={[{title:'Run',render:(_:any,x:any)=><DocCell to={`/assets/depreciation/${x.id}`} d={x} sub={x.entity}/>},{title:'Period',render:(_:any,x:any)=>`${day(x.periodStart)} → ${day(x.periodEnd)}`},{title:'Assets',dataIndex:'assetCount',align:'right' as const},{title:'Charge',dataIndex:'total',align:'right' as const,render:(v:any)=><b>{inr(v)}</b>},{title:'Prepared by',dataIndex:'createdBy'},{title:'State',dataIndex:'status',render:tag}]}/></Card></Space>;
}

export function DepreciationForm(){
 const {id}=useParams(),{entity}=useCtx(),nav=useNavigate(),[form]=Form.useForm(),[key]=useState(newKey),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const ch=useQuery({queryKey:['asset-dep-choices'],queryFn:()=>api('/asset-depreciation/choices')}),c=ch.data;
 const r=useQuery({queryKey:['asset-dep',id],queryFn:()=>api(`/asset-depreciation/${id}`),enabled:!!id});useRecordContext(id,undefined,undefined,r.data?.entityId);
 useEffect(()=>{if(r.data)form.setFieldsValue(r.data);},[r.data,form]);
 useEffect(()=>{if(!id&&c&&!form.getFieldValue('entityId')){const e=c.entities.find((x:any)=>x.id===entity?.id)??c.entities[0];form.setFieldsValue({entityId:e?.id,periodStart:c.suggested.periodStart,periodEnd:c.suggested.periodEnd});}},[id,c,entity?.id,form]);
 const save=async(v:any)=>{setBusy(true);setError('');try{const body={periodStart:v.periodStart,periodEnd:v.periodEnd,note:v.note??''};
  const d=await api(id?`/asset-depreciation/${id}`:'/asset-depreciation',{method:id?'PATCH':'POST',body:id?{...body,expectedVersion:r.data.version}:{...body,entityId:v.entityId},idempotencyKey:id?undefined:key});nav(`/assets/depreciation/${d.id}`);}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Recompute ${r.data?.documentNo??''}`:'New depreciation run'} sub="Eligible: commissioned assets, from the later of put-to-use date and last posted date, never below residual value." crumbs={[CRUMB,{label:'Depreciation',to:'/assets/depreciation'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={save}><div className="wo-form-grid">
 {!id&&<Form.Item name="entityId" label="Company" rules={[{required:true}]}><Select options={(c?.entities??[]).map((e:any)=>({value:e.id,label:e.name}))}/></Form.Item>}
 <Form.Item name="periodStart" label="Period from" rules={[{required:true}]}><Input type="date"/></Form.Item><Form.Item name="periodEnd" label="Period to" rules={[{required:true}]}><Input type="date"/></Form.Item>
 <Form.Item name="note" label="Note"><Input maxLength={500} placeholder="Monthly provision — Nov 2026"/></Form.Item></div>
 <Space><Button type="primary" htmlType="submit" loading={busy}>{id?'Recompute preview':'Compute preview'}</Button><Button onClick={()=>nav(id?`/assets/depreciation/${id}`:'/assets/depreciation')}>Cancel</Button></Space></Form></Card></Space>;
}

export function DepreciationDetail(){
 const {id}=useParams(),nav=useNavigate(),qc=useQueryClient(),{message}=App.useApp(),exp=useExport(),[rev,setRev]=useState(false),[reason,setReason]=useState('');
 const r=useQuery({queryKey:['asset-dep',id],queryFn:()=>api(`/asset-depreciation/${id}`)}),d=r.data;useRecordContext(id,undefined,undefined,d?.entityId);
 if(!d)return <Loading r={r} what="run"/>;
 const reverse=async()=>{try{await api(`/asset-depreciation/${id}/reverse`,{method:'POST',body:{expectedVersion:d.version,reason}});setRev(false);qc.invalidateQueries();message.success('Run reversed — assets restored to the previous basis');}catch(e){message.error(errorText(e));}};
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${day(d.periodStart)} → ${day(d.periodEnd)}`} sub={`${d.entity} · ${d.assetCount} assets · ${inr(d.total)}`} crumbs={[CRUMB,{label:'Depreciation',to:'/assets/depreciation'},{label:d.documentNo}]}
  actions={<Space wrap>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/assets/depreciation/${id}/edit`)}>Recompute</Button>}{d.canReverse&&<Button danger onClick={()=>setRev(true)}>Reverse</Button>}<Button icon={<DownloadOutlined/>} onClick={()=>exp(`/asset-depreciation/${id}/export`,`depreciation-${d.documentNo}.csv`)}>CSV</Button><PrintButton to={`/print/asset-depreciation/${id}`} label="Schedule PDF"/><Transition path={`/asset-depreciation/${id}`} record={d} label={{approve:'Approve & post'}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Preview'},{key:'in_review',label:'Finance checker'},{key:'posted',label:'Posted'}]} status={d.status==='reversed'?'posted':d.status}/>
 {d.status==='reversed'&&<Alert type="warning" showIcon message={`Reversed ${day(d.reversedAt)} by ${d.reversedBy}`} description={d.reversalReason}/>}
 {d.status==='draft'&&<Alert type="info" showIcon message="Preview only — nothing is posted until the finance checker approves. Submitting recomputes on the latest basis."/>}
 <RegisterOverview metrics={[{label:'Total charge',value:inr(d.total,0),tone:'green',hint:`${d.assetCount} assets`},...d.byCategory.slice(0,3).map((c:any)=>({label:label(c.category),value:inr(c.charge,0),hint:`${c.count} assets`}))]}/>
 <Tabs items={[{key:'l',label:'Asset lines',children:<Card className="card"><Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey={(x:any)=>x.assetId} size="small" dataSource={d.lines} scroll={{x:1000}} columns={[{title:'Asset',render:(_:any,x:any)=><div className="vd-name"><Link to={`/assets/register/${x.assetId}`}>{x.tag}</Link><small>{x.name}</small></div>},{title:'Project',dataIndex:'project'},{title:'From → to',render:(_:any,x:any)=>`${day(x.from)} → ${day(x.to)}`},{title:'Days',dataIndex:'days',align:'right' as const},{title:'Basis',dataIndex:'basis'},{title:'Opening WDV',dataIndex:'opening',align:'right' as const,render:(v:any)=>inr(v)},{title:'Charge',dataIndex:'charge',align:'right' as const,render:(v:any)=><b>{inr(v)}</b>},{title:'Closing WDV',dataIndex:'closing',align:'right' as const,render:(v:any)=>inr(v)},{title:'State',render:(_:any,x:any)=>x.posted?<Tag color="green">Posted</Tag>:x.reversed?<Tag color="red">Reversed</Tag>:<Tag>Preview</Tag>}]}/></Card>},
  {key:'a',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/>
 <Modal open={rev} title="Reverse depreciation run" onCancel={()=>setRev(false)} onOk={reverse} okText="Reverse" okButtonProps={{danger:true,disabled:!reason.trim()}}><p className="muted">Only the latest posting of each asset can be reversed; disposed assets keep their frozen basis.</p><Input.TextArea rows={3} value={reason} onChange={e=>setReason(e.target.value)}/></Modal></Space>;
}

// ---- AS-06 Maintenance -------------------------------------------------------------------------------------------------
export function MaintenanceJobs(){
 const {entity}=useCtx(),nav=useNavigate(),exp=useExport(),[search,setSearch]=useState(''),[status,setStatus]=useState<string>(),[kind,setKind]=useState<string>(),[openOnly,setOpenOnly]=useState(true);
 const qs=qsOf({entity:entity?.id,status,kind,search,open:openOnly&&!status?1:undefined});
 const r=useQuery({queryKey:['asset-maintenance',qs],queryFn:()=>api(`/asset-maintenance?${qs}`)}),rows=r.data?.items??[];
 const due=useQuery({queryKey:['asset-due',entity?.id],queryFn:()=>api(`/assets/due?${qsOf({entity:entity?.id})}`)});
 const ch=useQuery({queryKey:['asset-job-choices'],queryFn:()=>api('/asset-maintenance/choices')});
 return <Space direction="vertical" className="full-width"><PageHeader title="Asset maintenance" sub="Preventive service, corrective repair, breakdown and NABL calibration. Blocking jobs keep the asset unavailable until the maintenance checker verifies completion." crumbs={[CRUMB,{label:'Maintenance'}]} actions={(ch.data?.assets??[]).length>0&&<Button type="primary" icon={<ToolOutlined/>} onClick={()=>nav('/assets/maintenance/new')}>Log job</Button>}/>
 {r.error&&<Alert type="error" message={errorText(r.error)}/>}
 <RegisterOverview loading={r.isLoading} metrics={[{label:'Open jobs',value:rows.filter((j:any)=>['draft','returned','rejected','in_review'].includes(j.status)).length,hint:'Not yet verified'},{label:'Awaiting verification',value:rows.filter((j:any)=>j.status==='in_review').length,tone:'amber',hint:'Maintenance checker'},{label:'Overdue',value:rows.filter((j:any)=>j.overdue).length,tone:'amber',hint:'Past due date'},{label:'Due soon (assets)',value:due.data?.items?.length??0,hint:'Calibration / service / insurance'}]}/>
 <Tabs items={[{key:'j',label:'Jobs',children:<Card className="card register-card"><RegisterToolbar title="Maintenance jobs" count={rows.length} text={search} onSearch={setSearch} onRefresh={()=>r.refetch()} loading={r.isFetching} actions={<Button icon={<DownloadOutlined/>} onClick={()=>exp(`/asset-maintenance/export?${qs}`,'asset-maintenance.csv')}>Export CSV</Button>}><div className="register-filters">
 <Select aria-label="Kind" allowClear placeholder="All kinds" value={kind} onChange={setKind} options={opt(['preventive','corrective','breakdown','calibration'],KIND)}/>
 <Select aria-label="Status" allowClear placeholder="Any status" value={status} onChange={setStatus} options={opt(['draft','in_review','returned','closed','cancelled'])}/>
 <Space><Switch checked={openOnly} onChange={setOpenOnly}/><span>Open only</span></Space></div></RegisterToolbar>
 <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" dataSource={rows} loading={r.isLoading} scroll={{x:1000}} columns={[{title:'Job',render:(_:any,j:any)=><DocCell to={`/assets/maintenance/${j.id}`} d={j} sub={KIND[j.kind]}/>},{title:'Asset',render:(_:any,j:any)=><AssetCell a={j.asset}/>},{title:'Task',dataIndex:'task'},{title:'Due',render:(_:any,j:any)=>j.overdue?<Tag color="red">{day(j.dueDate)}</Tag>:day(j.dueDate)},{title:'Stage',dataIndex:'stage',render:label},{title:'Blocks issue',dataIndex:'blocksIssue',render:(v:boolean)=>v?<Tag color="orange">Yes</Tag>:'No'},{title:'Cost',dataIndex:'totalCost',align:'right' as const,render:(v:any)=>inr(v)},{title:'State',dataIndex:'status',render:tag}]}/></Card>},
  {key:'d',label:`Due list (${due.data?.items?.length??0})`,children:<Card className="card"><Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" size="small" dataSource={due.data?.items??[]} columns={[{title:'Asset',render:(_:any,a:any)=><AssetCell a={a}/>},{title:'Calibration to',dataIndex:'calibrationValidTo',render:day},{title:'Next service',dataIndex:'nextServiceDue',render:day},{title:'Insurance to',dataIndex:'insuranceValidTo',render:day},{title:'Flags',dataIndex:'flags',render:(f:string[])=>flags(f)},{title:'',render:(_:any,a:any)=><Button size="small" onClick={()=>nav(`/assets/maintenance/new?asset=${a.id}`)}>Log job</Button>}]}/></Card>}]}/></Space>;
}

export function JobForm(){
 const {id}=useParams(),[sp]=useSearchParams(),nav=useNavigate(),[form]=Form.useForm(),[key]=useState(newKey),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const ch=useQuery({queryKey:['asset-job-choices'],queryFn:()=>api('/asset-maintenance/choices')}),c=ch.data;
 const r=useQuery({queryKey:['asset-job',id],queryFn:()=>api(`/asset-maintenance/${id}`),enabled:!!id});useRecordContext(id,r.data?.projectId,undefined,r.data?.entityId);
 const kind=Form.useWatch('kind',form),priority=Form.useWatch('priority',form);
 useEffect(()=>{if(r.data){const d=r.data;form.setFieldsValue({...d,assetId:d.asset.id,vendorId:d.vendor?.id??null,partsCost:Number(d.partsCost),labourCost:Number(d.labourCost)});}},[r.data,form]);
 useEffect(()=>{const x=sp.get('asset');if(!id&&x&&!form.getFieldValue('assetId'))form.setFieldValue('assetId',x);},[id,sp,form]);
 const save=async(v:any)=>{setBusy(true);setError('');try{const body=nullify({...v,partsCost:String(v.partsCost??0),labourCost:String(v.labourCost??0)},['dueDate','scheduledOn','startedOn','completedOn','calibrationValidTo','vendorId']);
  const d=await api(id?`/asset-maintenance/${id}`:'/asset-maintenance',{method:id?'PATCH':'POST',body:id?{...body,expectedVersion:r.data.version}:body,idempotencyKey:id?undefined:key});nav(`/assets/maintenance/${d.id}`);}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Update ${r.data?.documentNo??''}`:'Log maintenance job'} sub="Any maintenance coordinator in scope can update the job card; submit sends it to the maintenance checker for completion verification." crumbs={[CRUMB,{label:'Maintenance',to:'/assets/maintenance'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={save} initialValues={{kind:'preventive',priority:'normal',blocksIssue:false,stage:'logged',partsCost:0,labourCost:0}}>
 <Card size="small" title="Requirement" className="nested-card"><div className="wo-form-grid">
 <Form.Item name="assetId" label="Asset" rules={[{required:true}]}><Select disabled={!!id} showSearch optionFilterProp="label" options={(c?.assets??[]).map((a:any)=>({value:a.id,label:`${a.tag} · ${a.name}`}))}/></Form.Item>
 <Form.Item name="kind" label="Kind" rules={[{required:true}]}><Select options={opt(['preventive','corrective','breakdown','calibration'],KIND)}/></Form.Item>
 <Form.Item name="priority" label="Priority"><Radio.Group options={opt(['normal','critical'])} optionType="button"/></Form.Item>
 <Form.Item name="blocksIssue" label="Hold asset (block issue)" valuePropName="checked" extra={priority==='critical'||kind==='breakdown'?'Always held for critical / breakdown':undefined}><Switch disabled={priority==='critical'||kind==='breakdown'}/></Form.Item>
 <Form.Item name="dueDate" label="Due date"><Input type="date"/></Form.Item><Form.Item name="vendorId" label="Service vendor"><Select allowClear showSearch optionFilterProp="label" options={(c?.vendors??[]).map((v:any)=>({value:v.id,label:v.name}))}/></Form.Item></div>
 <Form.Item name="task" label="Service task / fault" rules={[{required:true}]}><Input.TextArea rows={2} maxLength={500}/></Form.Item></Card>
 <Card size="small" title="Progress & completion" className="nested-card"><div className="wo-form-grid">
 <Form.Item name="stage" label="Stage"><Select options={opt(c?.stages??['logged','scheduled','in_progress','completed'])}/></Form.Item>
 <Form.Item name="scheduledOn" label="Scheduled on"><Input type="date"/></Form.Item><Form.Item name="startedOn" label="Started on"><Input type="date" max={TODAY()}/></Form.Item><Form.Item name="completedOn" label="Completed on"><Input type="date" max={TODAY()}/></Form.Item>
 <Form.Item name="partsCost" label="Parts cost (₹)"><InputNumber min={0} className="full-width"/></Form.Item><Form.Item name="labourCost" label="Labour / service charge (₹)"><InputNumber min={0} className="full-width"/></Form.Item>
 <Form.Item name="vendorInvoice" label="Vendor invoice"><Input maxLength={60}/></Form.Item>
 {kind==='calibration'&&<><Form.Item name="calibrationCertNo" label="Calibration certificate no."><Input maxLength={60}/></Form.Item><Form.Item name="calibrationValidTo" label="Calibration valid to"><Input type="date"/></Form.Item></>}</div>
 <Form.Item name="findings" label="Work done / completion check"><Input.TextArea rows={3} maxLength={2000}/></Form.Item></Card>
 <Space><Button type="primary" htmlType="submit" loading={busy}>Save</Button><Button onClick={()=>nav(id?`/assets/maintenance/${id}`:'/assets/maintenance')}>Cancel</Button></Space></Form></Card></Space>;
}

export function JobDetail(){
 const {id}=useParams(),nav=useNavigate();
 const r=useQuery({queryKey:['asset-job',id],queryFn:()=>api(`/asset-maintenance/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 if(!d)return <Loading r={r} what="job"/>;
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${KIND[d.kind]}`} sub={`${d.asset.tag} · ${d.asset.name}`} crumbs={[CRUMB,{label:'Maintenance',to:'/assets/maintenance'},{label:d.documentNo}]}
  actions={<Space wrap>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/assets/maintenance/${id}/edit`)}>Update job card</Button>}<PrintButton to={`/print/asset-job/${id}`} label="Job card PDF"/><Transition path={`/asset-maintenance/${id}`} record={d} label={{submit:'Submit for verification',approve:'Verify & release'}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:label(d.stage)},{key:'in_review',label:'Verification'},{key:'closed',label:'Verified'}]} status={['returned','rejected'].includes(d.status)?'draft':d.status}/>
 {d.blocksIssue&&['draft','returned','rejected','in_review'].includes(d.status)&&<Alert type="warning" showIcon message="This job holds the asset — it cannot be issued until the maintenance checker verifies completion."/>}
 {d.overdue&&<Alert type="error" showIcon message={`Overdue since ${day(d.dueDate)}`}/>}
 <RegisterOverview metrics={[{label:'Stage',value:label(d.stage),hint:d.scheduledOn?`Scheduled ${day(d.scheduledOn)}`:'Not scheduled'},{label:'Priority',value:label(d.priority),tone:d.priority==='critical'?'amber':undefined,hint:d.blocksIssue?'Holds asset':'Asset usable'},{label:'Total cost',value:inr(d.totalCost,0),hint:`Parts ${inr(d.partsCost,0)} · labour ${inr(d.labourCost,0)}`},{label:'Completed',value:day(d.completedOn),tone:d.status==='closed'?'green':undefined,hint:d.status==='closed'?`Verified ${day(d.approvedAt)}`:'Pending verification'}]}/>
 <Card className="card"><Descriptions bordered size="small" column={{xs:1,md:2}} items={[{label:'Asset',children:<Link to={`/assets/register/${d.asset.id}`}>{d.asset.tag} · {d.asset.name}</Link>},{label:'Task / fault',children:d.task},{label:'Vendor',children:d.vendor?.name??'In-house'},{label:'Vendor invoice',children:d.vendorInvoice||'—'},{label:'Due',children:day(d.dueDate)},{label:'Started',children:day(d.startedOn)},
  ...(d.kind==='calibration'?[{label:'Calibration certificate',children:`${d.calibrationCertNo||'—'} · valid to ${day(d.calibrationValidTo)}`}]:[]),{label:'Work done',children:d.findings||'—'}]}/></Card>
 <Tabs items={[{key:'f',label:'Job card & evidence',children:<RecordAttachments record={d.id} entity={d.entityId} ownerType="assets.maintenancejob" editable={d.canEdit} basePath={`/assets/maintenance/${id}`} backLabel="Back to job" title="Job card, invoice, calibration certificate, photos"/>},{key:'a',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/></Space>;
}

// ---- PDFs --------------------------------------------------------------------------------------------------------------
export function AssetCardPrint(){
 const {id}=useParams(),r=useQuery({queryKey:['asset',id],queryFn:()=>api(`/assets/${id}`)}),d=r.data;
 if(!d)return <PrintState query={r} ready={false}/>;
 return <PrintDoc back={{to:`/assets/register/${id}`,label:'Back to asset'}} docTitle={`Asset card ${d.tag}`} title="FIXED ASSET RECORD CARD" entityId={d.entityId} projectId={d.projectId} watermark={!['active','approved'].includes(d.status)?label(d.status):undefined}
  meta={[['Asset tag',d.tag],['Asset',d.name],['Category',d.categoryLabel],['Make / model',`${d.make||'—'} / ${d.modelNo||'—'}`],['Serial no.',d.serialNo||'—'],['Location',`${d.projectCode??'Head office'}${d.site?` · ${d.site}`:''}${d.location?` — ${d.location}`:''}`],['Custodian',d.custodian?.name??'—'],['Supplier / invoice',`${d.vendor?.name??'—'} / ${d.invoiceNo||'—'}`],['Acquired / put to use',`${day(d.acquisitionDate)} / ${day(d.putToUseOn)}`],['Policy',`${METHOD[d.method]} · ${d.lifeMonths} months · residual ${inr(d.residualValue)}`],['Calibration',d.calibrationRequired?`${d.calibrationCertNo||'—'} to ${day(d.calibrationValidTo)}`:'Not required'],['Status',`${label(d.status)} · ${AVAIL[d.availability]?.[1]}`]]}
  tables={[{cols:[{title:'Issue',render:x=>x.documentNo},{title:'Recipient',render:x=>x.recipient},{title:'Issued',render:x=>day(x.issueDate)},{title:'Returned',render:x=>day(x.returnedOn)},{title:'Condition',render:x=>`${label(x.conditionOut)} → ${x.conditionIn?label(x.conditionIn):'—'}`}],rows:d.custody.slice(0,12)},
   {cols:[{title:'Run',render:x=>x.documentNo},{title:'Period',render:x=>`${day(x.from)} – ${day(x.to)}`},{title:'Opening',right:true,render:x=>inr(x.opening)},{title:'Charge',right:true,render:x=>inr(x.charge)},{title:'Closing',right:true,render:x=>inr(x.closing)}],rows:d.depreciation.filter((x:any)=>x.posted).slice(0,12)}]}
  totals={[['Cost',inr(d.cost)],['Accumulated depreciation',inr(d.accumulated)],['Book value',inr(d.bookValue),true]]}
  signs={[{role:'Asset custodian',name:d.custodian?.name},{role:'Verified by (finance)',name:approverOf(d)},{role:'Physical verification'}]}/>;
}

export function IssueSlipPrint(){
 const {id}=useParams(),r=useQuery({queryKey:['asset-issue',id],queryFn:()=>api(`/asset-issues/${id}`)}),d=r.data;
 if(!d)return <PrintState query={r} ready={false}/>;
 return <PrintDoc back={{to:`/assets/issue/${id}`,label:'Back to issue'}} docTitle={`Asset issue slip ${d.documentNo}`} title="ASSET ISSUE / RETURN SLIP" entityId={d.entityId} projectId={d.projectId} watermark={['draft','in_review','returned','rejected'].includes(d.status)?label(d.status):undefined}
  meta={[['Issue no.',d.documentNo],['Asset',`${d.asset.tag} · ${d.asset.name}`],['Issued to',`${d.recipientName} (${RTYPE[d.recipientType]})`],['Project / site',`${d.projectCode??'—'}${d.site?` · ${d.site}`:''}`],['Work location',d.location||'—'],['Issue date',day(d.issueDate)],['Due return',day(d.dueReturn)],['Condition out',label(d.conditionOut)],['Accessories',d.accessories||'—'],['Purpose',d.purpose||'—'],['Returned',d.returnedOn?`${day(d.returnedOn)} · ${label(d.conditionIn)}`:'—'],['Status',label(d.status)]]}
  intro={<>I acknowledge receipt of the above asset in the stated condition and undertake to use it only for company work, keep it safe and return it on or before the due date. Loss or damage through negligence may be recovered as per company policy.</>}
  notes={d.damageNote?`Return remarks: ${d.damageNote}`:undefined}
  signs={[{role:'Issued by (custodian)',name:d.handedOverBy??d.createdBy},{role:'Approved by (PM)',name:approverOf(d)},{role:'Received by (recipient)',name:d.acknowledgedBy||undefined}]}/>;
}

export function DisposalPrint(){
 const {id}=useParams(),r=useQuery({queryKey:['asset-disposal',id],queryFn:()=>api(`/asset-disposals/${id}`)}),d=r.data;
 if(!d)return <PrintState query={r} ready={false}/>;
 return <PrintDoc back={{to:`/assets/disposal/${id}`,label:'Back to disposal'}} docTitle={`Asset disposal ${d.documentNo}`} title={`ASSET ${d.disposalType==='sale'?'SALE':d.disposalType==='scrap'?'SCRAP':'WRITE-OFF'} NOTE`} entityId={d.entityId} projectId={d.projectId} watermark={d.status!=='approved'?label(d.status):undefined}
  meta={[['Disposal no.',d.documentNo],['Asset',`${d.asset.tag} · ${d.asset.name}`],['Make / serial',`${d.assetMake||'—'} / ${d.assetSerial||'—'}`],['Acquired',day(d.acquisitionDate)],['Effective date',day(d.effectiveDate)],['Type',DTYPE[d.disposalType]],['Buyer',d.buyerName?`${d.buyerName}${d.buyerGstin?` · GSTIN ${d.buyerGstin}`:''}`:'—'],['Authority',d.reference||'—'],['Status',label(d.status)]]}
  intro={d.reason}
  totals={[['Original cost',inr(d.costAt)],['Accumulated depreciation',inr(d.accumulatedAt)],['Book value at disposal',inr(d.bookValueAt)],['Proceeds (excl. GST)',inr(d.value)],[`GST @ ${d.gstRate}%`,inr(d.gstAmount)],[Number(d.gainLoss)<0?'Loss on disposal':'Gain on disposal',inr(Math.abs(Number(d.gainLoss))),true]]}
  signs={[{role:'Initiated by (custodian)',name:d.createdBy},{role:'Disposal committee'},{role:'Approved by (finance)',name:approverOf(d)}]}/>;
}

export function DepreciationPrint(){
 const {id}=useParams(),r=useQuery({queryKey:['asset-dep',id],queryFn:()=>api(`/asset-depreciation/${id}`)}),d=r.data;
 if(!d)return <PrintState query={r} ready={false}/>;
 return <PrintDoc landscape back={{to:`/assets/depreciation/${id}`,label:'Back to run'}} docTitle={`Depreciation ${d.documentNo}`} title="DEPRECIATION SCHEDULE" entityId={d.entityId} watermark={d.status!=='posted'?label(d.status):undefined}
  meta={[['Run',d.documentNo],['Period',`${day(d.periodStart)} – ${day(d.periodEnd)}`],['Company',d.entity],['Assets',d.assetCount],['Status',label(d.status)],['Note',d.note||'—']]}
  intro="Day-based depreciation on the approved asset policy (Companies Act 2013 Schedule II unless stated); charge never reduces book value below residual value."
  tables={[{cols:[{title:'#',render:(_,i)=>i+1},{title:'Tag',render:l=>l.tag},{title:'Asset',render:l=>l.name},{title:'Project',render:l=>l.project},{title:'From – to',render:l=>`${day(l.from)} – ${day(l.to)}`},{title:'Days',right:true,render:l=>l.days},{title:'Basis',render:l=>l.basis},{title:'Opening WDV',right:true,render:l=>inr(l.opening)},{title:'Charge',right:true,render:l=>inr(l.charge)},{title:'Closing WDV',right:true,render:l=>inr(l.closing)}],rows:d.lines}]}
  totals={[...d.byCategory.map((c:any)=>[label(c.category),inr(c.charge)] as [string,string]),['Total depreciation',inr(d.total),true]]}
  signs={[{role:'Prepared by (accounts)',name:d.createdBy},{role:'Posted by (finance checker)',name:approverOf(d)}]}/>;
}

export function JobCardPrint(){
 const {id}=useParams(),r=useQuery({queryKey:['asset-job',id],queryFn:()=>api(`/asset-maintenance/${id}`)}),d=r.data;
 if(!d)return <PrintState query={r} ready={false}/>;
 return <PrintDoc back={{to:`/assets/maintenance/${id}`,label:'Back to job'}} docTitle={`Maintenance job ${d.documentNo}`} title="MAINTENANCE JOB CARD" entityId={d.entityId} projectId={d.projectId} watermark={d.status!=='closed'?label(d.status):undefined}
  meta={[['Job no.',d.documentNo],['Asset',`${d.asset.tag} · ${d.asset.name}`],['Kind',KIND[d.kind]],['Priority',label(d.priority)],['Holds asset',d.blocksIssue?'Yes':'No'],['Vendor',d.vendor?.name??'In-house'],['Due / scheduled',`${day(d.dueDate)} / ${day(d.scheduledOn)}`],['Started / completed',`${day(d.startedOn)} / ${day(d.completedOn)}`],...(d.kind==='calibration'?[['Calibration',`${d.calibrationCertNo||'—'} valid to ${day(d.calibrationValidTo)}`] as [string,string]]:[]),['Status',label(d.status)]]}
  intro={<><b>Task / fault:</b> {d.task}<br/><b>Work done:</b> {d.findings||'—'}</>}
  totals={[['Parts',inr(d.partsCost)],['Labour / service',inr(d.labourCost)],['Total cost',inr(d.totalCost),true]]}
  signs={[{role:'Maintenance coordinator',name:d.createdBy},{role:'Technician / vendor'},{role:'Verified by (maintenance checker)',name:approverOf(d)}]}/>;
}

// ---- ⭐ Import existing register ---------------------------------------------------------------------------------------
export function AssetImport(){
 const {entity}=useCtx(),nav=useNavigate(),{message}=App.useApp(),exp=useExport(),[entityId,setEntityId]=useState<string>(),[file,setFile]=useState<File>(),[res,setRes]=useState<any>(),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const ch=useQuery({queryKey:['asset-choices'],queryFn:()=>api('/assets/choices')}),es=ch.data?.entities??[];
 useEffect(()=>{if(!entityId&&es.length)setEntityId((es.find((e:any)=>e.id===entity?.id)??es[0]).id);},[es,entityId,entity?.id]);
 const run=async(commit:boolean)=>{if(!file||!entityId)return;setBusy(true);setError('');try{const fd=new FormData();fd.append('file',file);fd.append('entityId',entityId);fd.append('dryRun',commit?'false':'true');
  const d=await api('/assets/import',{method:'POST',body:fd});setRes(d);if(d.committed){message.success(`${d.rows} assets imported as drafts`);}}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 return <Space direction="vertical" className="full-width"><PageHeader title="Import asset register" sub="Bring the existing fixed-asset register (Excel → CSV UTF-8). Every row is checked with the same rules as the form; nothing is saved unless all rows are valid. Imported assets arrive as drafts → bulk submit → finance verifies → bulk commission." crumbs={[CRUMB,{label:'Asset master',to:'/assets/register'},{label:'Import'}]}/>
 {error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Space direction="vertical" className="full-width"><div className="wo-form-grid">
 <Form.Item label="Owning company" htmlFor="imp-entity"><Select id="imp-entity" value={entityId} onChange={setEntityId} options={es.map((e:any)=>({value:e.id,label:e.name}))}/></Form.Item>
 <Form.Item label="CSV file"><Upload accept=".csv,text/csv" maxCount={1} beforeUpload={(f)=>{setFile(f);setRes(undefined);return false;}} onRemove={()=>{setFile(undefined);setRes(undefined);}}><Button icon={<UploadOutlined/>}>Choose CSV</Button></Upload></Form.Item></div>
 <Alert type="info" showIcon message="Columns" description={<>Required: <b>tag, name, acquisition_date, cost</b>. Optional: category (e.g. survey_instrument, computer_it, vehicle, formwork, site_infrastructure, power_equipment), project_code, site_code, custodian_username, supplier (exact vendor name), life_months / residual_value / wdv_rate (blank = Schedule II default), <b>opening_accumulated + opening_as_of</b> for depreciation already charged in the old books, put_to_use_on, calibration and insurance dates. Dates as YYYY-MM-DD or DD-MM-YYYY.</>}/>
 <Space wrap><Button icon={<DownloadOutlined/>} onClick={()=>exp('/assets/import-template','asset-import-template.csv')}>Download template</Button><Button type="primary" disabled={!file} loading={busy} onClick={()=>run(false)}>Validate</Button><Button type="primary" disabled={!file||!res||res.errors>0||res.committed} loading={busy} onClick={()=>run(true)}>Import {res&&!res.errors?res.rows:''} assets</Button>{res?.committed&&<Button onClick={()=>nav('/assets/register?status=draft')}>Open register</Button>}</Space></Space></Card>
 {res&&<><RegisterOverview metrics={[{label:'Rows',value:res.rows,hint:'In file'},{label:'Valid',value:res.valid,tone:'green',hint:'Pass all checks'},{label:'Errors',value:res.errors,tone:res.errors?'amber':undefined,hint:res.errors?'Fix and re-upload':'Ready'},{label:'State',value:res.committed?'Imported':'Not saved',tone:res.committed?'green':undefined,hint:res.committed?'Drafts created':'Validation only'}]}/>
 <Card className="card"><Table rowKey="row" size="small" dataSource={res.results} pagination={{pageSize:50}} columns={[{title:'Row',dataIndex:'row',width:70},{title:'Tag',dataIndex:'tag'},{title:'Result',render:(_:any,x:any)=>x.ok?<Tag color="green">OK</Tag>:<Tag color="red">Error</Tag>},{title:'Detail',render:(_:any,x:any)=>x.ok?`Life ${x.lifeMonths} months · residual ${inr(x.residualValue)} · opening book ${inr(x.bookValue)}`:<span style={{color:'#DC3545'}}>{x.error}{x.fields?.length?` (${x.fields.join(', ')})`:''}</span>}]}/></Card></>}</Space>;
}

// ---- ⭐ QR labels -------------------------------------------------------------------------------------------------------
export function AssetLabelsPrint(){
 const [sp]=useSearchParams(),ids=sp.get('ids')??'';
 const r=useQuery({queryKey:['asset-labels',ids],queryFn:()=>api(`/assets?all=1&ids=${ids}`),enabled:!!ids}),rows=r.data?.items??[];
 useEffect(()=>{document.title=`Asset QR labels (${rows.length})`;},[rows.length]);
 if(!r.data)return <PrintState query={r} ready={false}/>;
 return <main className="po-print-wrap"><div className="po-print-bar"><Link to="/assets/register">← Back to register</Link><span className="t">{rows.length} QR label(s) · 3 per row on A4</span><Button type="primary" icon={<PrinterOutlined/>} onClick={()=>window.print()}>Print / Save PDF</Button></div>
 <div className="asset-labels">{rows.map((a:any)=><div key={a.id} className="asset-label"><QRCode type="svg" value={`${window.location.origin}/assets/register/${a.id}`} size={104} bordered={false} errorLevel="M"/>
  <div className="asset-label-text"><b>{a.tag}</b><span>{a.name}</span><small>{a.projectCode??'Head office'}{a.site?` · ${a.site}`:''}</small><small className="own">Property of {a.entity}</small></div></div>)}</div></main>;
}

// ---- ⭐ Physical verification -------------------------------------------------------------------------------------------
export function Verifications(){
 const {entity}=useCtx(),nav=useNavigate(),[status,setStatus]=useState<string>(),[search,setSearch]=useState('');
 const qs=qsOf({entity:entity?.id,status,search});
 const r=useQuery({queryKey:['asset-verifications',qs],queryFn:()=>api(`/asset-verifications?${qs}`)}),rows=r.data?.items??[];
 const ch=useQuery({queryKey:['asset-ver-choices'],queryFn:()=>api('/asset-verifications/choices')});
 const closed=rows.filter((v:any)=>v.status==='closed');
 return <Space direction="vertical" className="full-width"><PageHeader title="Physical verification" sub="Annual / surprise stock-take of fixed assets by location. Scan each QR label (or type the tag); anything not traced is recorded missing with a remark; finance accepts the result and missing assets go to write-off." crumbs={[CRUMB,{label:'Physical verification'}]} actions={ch.data?.canCreate&&<Button type="primary" icon={<AuditOutlined/>} onClick={()=>nav('/assets/verification/new')}>Start verification</Button>}/>
 {r.error&&<Alert type="error" message={errorText(r.error)}/>}
 <RegisterOverview loading={r.isLoading} metrics={[{label:'Verifications',value:rows.length,hint:entity?.name??''},{label:'Counting',value:rows.filter((v:any)=>['draft','returned'].includes(v.status)).length,tone:'amber',hint:'Open lists'},{label:'Accepted',value:closed.length,tone:'green',hint:'Finance'},{label:'Missing (accepted)',value:closed.reduce((s:number,v:any)=>s+v.summary.missing,0),hint:'Write-off candidates'}]}/>
 <Card className="card register-card"><RegisterToolbar title="Verification register" count={rows.length} text={search} onSearch={setSearch} onRefresh={()=>r.refetch()} loading={r.isFetching}><div className="register-filters"><Select aria-label="Status" allowClear placeholder="All statuses" value={status} onChange={setStatus} options={opt(['draft','in_review','returned','closed','cancelled'])}/></div></RegisterToolbar>
 <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" dataSource={rows} loading={r.isLoading} scroll={{x:900}} columns={[{title:'Verification',render:(_:any,v:any)=><DocCell to={`/assets/verification/${v.id}`} d={v} sub={day(v.asOf)}/>},{title:'Location',render:(_:any,v:any)=>`${v.projectCode??'All locations'}${v.site?` · ${v.site}`:''}`},{title:'Counted',render:(_:any,v:any)=>`${v.summary.listed+v.summary.extra-v.summary.pending} / ${v.summary.listed+v.summary.extra}`},{title:'Missing',render:(_:any,v:any)=>v.summary.missing?<Tag color="red">{v.summary.missing}</Tag>:'0'},{title:'Found elsewhere',render:(_:any,v:any)=>v.summary.relocated||'0'},{title:'Damaged',render:(_:any,v:any)=>v.summary.damaged||'0'},{title:'State',dataIndex:'status',render:tag}]}/></Card></Space>;
}

export function VerificationForm(){
 const {entity,project,site}=useCtx(),nav=useNavigate(),[form]=Form.useForm(),[key]=useState(newKey),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const ch=useQuery({queryKey:['asset-ver-choices'],queryFn:()=>api('/asset-verifications/choices')}),c=ch.data,pid=Form.useWatch('projectId',form);
 useEffect(()=>{if(c&&!form.getFieldValue('entityId')){const e=c.entities.find((x:any)=>x.id===entity?.id)??c.entities[0];form.setFieldsValue({entityId:e?.id});if(project&&c.projects.some((p:any)=>p.id===project.id))form.setFieldsValue({projectId:project.id,siteId:site?.id??null});}},[c,entity?.id,project,site,form]);
 const save=async(v:any)=>{setBusy(true);setError('');try{const d=await api('/asset-verifications',{method:'POST',body:nullify({...v},['projectId','siteId']),idempotencyKey:key});nav(`/assets/verification/${d.id}`);}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const sites=(c?.projects??[]).find((p:any)=>p.id===pid)?.sites??[];
 return <Space direction="vertical" className="full-width"><PageHeader title="Start physical verification" sub="The list of verified assets at the chosen location is frozen now; count it by scanning labels." crumbs={[CRUMB,{label:'Physical verification',to:'/assets/verification'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={save} initialValues={{asOf:TODAY()}}><div className="wo-form-grid">
 <Form.Item name="entityId" label="Company" rules={[{required:true}]}><Select options={(c?.entities??[]).map((e:any)=>({value:e.id,label:e.name}))}/></Form.Item>
 <Form.Item name="projectId" label="Project" extra="Blank = all assets of the company"><Select allowClear options={(c?.projects??[]).map((p:any)=>({value:p.id,label:`${p.code} · ${p.name}`}))} onChange={()=>form.setFieldValue('siteId',null)}/></Form.Item>
 <Form.Item name="siteId" label="Site"><Select allowClear disabled={!pid} options={sites.map((s:any)=>({value:s.id,label:`${s.code} · ${s.name}`}))}/></Form.Item>
 <Form.Item name="asOf" label="Verification date" rules={[{required:true}]}><Input type="date" max={TODAY()}/></Form.Item>
 <Form.Item name="team" label="Verification team"><Input maxLength={300} placeholder="Store keeper, accounts representative, site engineer"/></Form.Item></div>
 <Form.Item name="note" label="Note"><Input maxLength={500} placeholder="Annual verification FY 2026-27"/></Form.Item>
 <Space><Button type="primary" htmlType="submit" loading={busy}>Create count list</Button><Button onClick={()=>nav('/assets/verification')}>Cancel</Button></Space></Form></Card></Space>;
}

export function VerificationDetail(){
 const {id}=useParams(),qc=useQueryClient(),{message}=App.useApp(),exp=useExport(),[code,setCode]=useState(''),[cond,setCond]=useState('good'),[edits,setEdits]=useState<Record<number,any>>({}),[filter,setFilter]=useState<string>(),[busy,setBusy]=useState(false),[last,setLast]=useState<any>();
 const r=useQuery({queryKey:['asset-ver',id],queryFn:()=>api(`/asset-verifications/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 if(!d)return <Loading r={r} what="verification"/>;
 const scan=async()=>{if(!code.trim())return;setBusy(true);try{const res=await api(`/asset-verifications/${id}/scan`,{method:'POST',body:{code,condition:cond}});setLast({ok:true,...res});setCode('');qc.invalidateQueries({queryKey:['asset-ver',id]});}catch(e){setLast({ok:false,error:errorText(e)});}finally{setBusy(false);}};
 const edit=(l:any,patch:any)=>setEdits(x=>({...x,[l.id]:{id:l.id,result:l.result,condition:l.condition,foundLocation:l.foundLocation,note:l.note,...x[l.id],...patch}}));
 const saveCounts=async()=>{setBusy(true);try{await api(`/asset-verifications/${id}/lines`,{method:'POST',body:{expectedVersion:d.version,lines:Object.values(edits)}});setEdits({});await qc.invalidateQueries();message.success('Counts saved');}catch(e){message.error(errorText(e));}finally{setBusy(false);}};
 const val=(l:any,k:string)=>edits[l.id]?.[k]??l[k];
 const sm=d.summary,lines=d.lines.filter((l:any)=>!filter||l.outcome===filter);
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${d.projectCode??'All locations'}${d.site?` · ${d.site}`:''}`} sub={`As of ${day(d.asOf)}${d.team?` · team: ${d.team}`:''}`} crumbs={[CRUMB,{label:'Physical verification',to:'/assets/verification'},{label:d.documentNo}]}
  actions={<Space wrap><Button icon={<DownloadOutlined/>} onClick={()=>exp(`/asset-verifications/${id}/export`,`physical-verification-${d.documentNo}.csv`)}>CSV</Button><PrintButton to={`/print/asset-verification/${id}`} label="Verification report PDF"/><Transition path={`/asset-verifications/${id}`} record={d} label={{submit:'Submit count',approve:'Accept result'}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Counting'},{key:'in_review',label:'Finance review'},{key:'closed',label:'Accepted'}]} status={['returned','rejected'].includes(d.status)?'draft':d.status}/>
 <RegisterOverview metrics={[{label:'Counted',value:`${sm.listed+sm.extra-sm.pending} / ${sm.listed+sm.extra}`,tone:sm.pending?'amber':'green',hint:`${sm.pending} not counted`},{label:'Found',value:sm.found,tone:'green',hint:`${sm.relocated} found elsewhere · ${sm.extra} not on list`},{label:'Missing',value:sm.missing,tone:sm.missing?'amber':undefined,hint:`Book value ${inr(sm.bookValueMissing,0)}`},{label:'Damaged',value:sm.damaged,hint:'Raise maintenance / disposal'}]}/>
 {d.canCount&&<Card className="card" title={<Space><ScanOutlined/>Scan QR label or type tag</Space>}><Space wrap className="full-width"><Input autoFocus aria-label="Scan code" style={{minWidth:280}} placeholder="Scan label (URL) or type tag e.g. TS-01" value={code} onChange={e=>setCode(e.target.value)} onPressEnter={scan}/>
  <Select aria-label="Condition" value={cond} onChange={setCond} style={{width:150}} options={opt(['new','good','fair','damaged','unserviceable'])}/><Button type="primary" loading={busy} onClick={scan}>Mark found</Button></Space>
  {last&&<Alert style={{marginTop:12}} showIcon type={last.ok?(last.added?'warning':'success'):'error'} message={last.ok?`${last.line.tag} · ${last.line.name} — ${last.added?'found here but listed at '+last.line.expectedLocation:'found'}`:last.error}/>}</Card>}
 <Card className="card" title="Count list" extra={<Space wrap><Select aria-label="Outcome" allowClear placeholder="All outcomes" value={filter} onChange={setFilter} style={{width:170}} options={['pending','found','relocated','damaged','missing'].map(k=>({value:k,label:FLAG[k]?.[1]??label(k)}))}/>{d.canCount&&<Button type="primary" disabled={!Object.keys(edits).length} loading={busy} onClick={saveCounts}>Save counts ({Object.keys(edits).length})</Button>}</Space>}>
 <Table rowKey="id" size="small" dataSource={lines} pagination={{pageSize:100}} scroll={{x:1100}} columns={[{title:'Asset',render:(_:any,l:any)=><div className="vd-name"><Link to={`/assets/register/${l.assetId}`}>{l.tag}</Link><small>{l.name}</small>{!l.listed&&<Tag color="gold">Not on list</Tag>}</div>},{title:'Expected at',render:(_:any,l:any)=><div className="vd-name"><span>{l.expectedLocation}</span>{l.expectedHolder&&<small>With {l.expectedHolder}</small>}</div>},
  {title:'Result',render:(_:any,l:any)=>d.canCount?<Radio.Group size="small" value={val(l,'result')} onChange={e=>edit(l,{result:e.target.value})} optionType="button" options={[{value:'found',label:'Found'},{value:'missing',label:'Missing'}]}/>:flags([l.outcome])},
  {title:'Condition',render:(_:any,l:any)=>d.canCount&&val(l,'result')==='found'?<Select size="small" style={{width:130}} value={val(l,'condition')||undefined} placeholder="Condition" onChange={v=>edit(l,{condition:v})} options={opt(['new','good','fair','damaged','unserviceable'])}/>:(l.condition?label(l.condition):'—')},
  {title:'Found at / remarks',render:(_:any,l:any)=>d.canCount?<Space direction="vertical" size={4}>{val(l,'result')==='found'&&<Input size="small" placeholder="Found at (if different)" value={val(l,'foundLocation')} onChange={e=>edit(l,{foundLocation:e.target.value})}/>}<Input size="small" placeholder={val(l,'result')==='missing'?'Where last seen / why missing (required)':'Remarks'} value={val(l,'note')} onChange={e=>edit(l,{note:e.target.value})}/></Space>:<div className="vd-name"><span>{l.foundLocation||'—'}</span><small>{l.note}</small></div>},
  {title:'Checked',render:(_:any,l:any)=>l.checkedAt?<div className="vd-name"><span>{label(l.method)}</span><small>{l.checkedBy}</small></div>:'—'},{title:'Outcome',dataIndex:'outcome',render:(o:string)=>flags([o])}]}/></Card>
 <Tabs items={[{key:'f',label:'Signed count sheets',children:<RecordAttachments record={d.id} entity={d.entityId} ownerType="assets.assetverification" editable={d.canCount} basePath={`/assets/verification/${id}`} backLabel="Back to verification" title="Signed count sheets, photos"/>},{key:'a',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/></Space>;
}

export function VerificationPrint(){
 const {id}=useParams(),r=useQuery({queryKey:['asset-ver',id],queryFn:()=>api(`/asset-verifications/${id}`)}),d=r.data;
 if(!d)return <PrintState query={r} ready={false}/>;
 const sm=d.summary;
 return <PrintDoc landscape back={{to:`/assets/verification/${id}`,label:'Back to verification'}} docTitle={`Physical verification ${d.documentNo}`} title="PHYSICAL VERIFICATION OF FIXED ASSETS" entityId={d.entityId} projectId={d.projectId} watermark={d.status!=='closed'?label(d.status):undefined}
  meta={[['Verification',d.documentNo],['As of',day(d.asOf)],['Location',`${d.projectCode??'All locations'}${d.site?` · ${d.site}`:''}`],['Team',d.team||'—'],['Status',label(d.status)],['Note',d.note||'—']]}
  tables={[{cols:[{title:'#',render:(_,i)=>i+1},{title:'Tag',render:l=>l.tag},{title:'Asset',render:l=>l.name},{title:'Expected at',render:l=>`${l.expectedLocation}${l.expectedHolder?` (with ${l.expectedHolder})`:''}`},{title:'Outcome',render:l=>FLAG[l.outcome]?.[1]??label(l.outcome)},{title:'Condition',render:l=>l.condition?label(l.condition):'—'},{title:'Found at / remarks',render:l=>[l.foundLocation,l.note].filter(Boolean).join(' — ')||'—'},{title:'Book value',right:true,render:l=>inr(l.bookValue)}],rows:d.lines}]}
  totals={[['Listed assets',sm.listed],['Found (incl. elsewhere)',sm.found+sm.relocated+sm.damaged],['Not on list (found here)',sm.extra],['Missing',sm.missing],['Book value of missing assets',inr(sm.bookValueMissing),true]]}
  signs={[{role:'Counted by',name:d.createdBy},{role:'Verification team'},{role:'Accepted by (finance)',name:approverOf(d)}]}/>;
}

import {useEffect,useState} from 'react';
import dayjs from 'dayjs';
import { Alert, App, Button, Card, Checkbox, Descriptions, Empty, Form, Input, InputNumber, Modal, Segmented, Select, Space, Switch, Tabs, Tag, Timeline } from 'antd';
import { Table } from '../../components/DataTable';
import {CheckCircleFilled,CloseCircleFilled,DownloadOutlined,MinusCircleOutlined,PlusOutlined,SearchOutlined} from '@ant-design/icons';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {Link,useNavigate,useParams} from 'react-router-dom';
import {api,errorText,newKey} from '../../lib/api';
import {useCtx,useRecordContext} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import SiteLocationPicker from '../../components/SiteLocationPicker';
import {mapUrl} from '../../lib/geo';
import DocSteps from '../../components/DocSteps';
import RegisterOverview,{RegisterToolbar,searchRows,titleStatus} from '../../components/RegisterOverview';

const BASE='/projects/master';
const money=(v:any)=>v==null||v===''?'—':Number(v).toLocaleString('en-IN',{style:'currency',currency:'INR',maximumFractionDigits:0});
const label=(v?:string)=>v?titleStatus(v.toLowerCase()).replace(/\bNhai\b/,'NHAI').replace(/\bMorth\b/,'MoRTH').replace(/\bNhidcl\b/,'NHIDCL').replace(/\bPwd\b/,'PWD').replace(/\bRdc\b/,'RDC').replace(/\bRvnl\b/,'RVNL').replace(/\bRob\b/,'ROB').replace(/\bRub\b/,'RUB').replace(/\bEpc\b/,'EPC').replace(/\bHam\b/,'HAM').replace(/\bBot\b/,'BOT').replace(/^Fob$/,'Foot over bridge (FOB)'):'—';
const State=({value}:{value:string})=><Tag color={value==='active'?'green':value==='closed'?'default':value==='approved'?'green':['rejected','cancelled'].includes(value)?'red':value==='in_review'?'gold':'blue'}>{titleStatus(value)}</Tag>;
const DAYS=['Mon','Tue','Wed','Thu','Fri','Sat','Sun'];
const when=(v:string)=>v?new Date(v).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'}):'—';
async function download(){const blob=await api<Blob>('/project-master/export',{responseType:'blob'});const u=URL.createObjectURL(blob);const a=document.createElement('a');a.href=u;a.download='project-master.csv';a.click();setTimeout(()=>URL.revokeObjectURL(u),1000);}

export function ProjectMasterList(){
 const {entity}=useCtx();const [text,setText]=useState(''),[status,setStatus]=useState('all'),[workType,setWorkType]=useState('all');
 const q=useQuery({queryKey:['project-master',entity?.id],queryFn:()=>api(`/project-master${entity?`?entity=${entity.id}`:''}`)});
 const rows:any[]=q.data?.items??[];const visible=searchRows(rows.filter(r=>(status==='all'||r.status===status)&&(workType==='all'||r.workType===workType)),text);
 const canCreate=(q.data?.permissions.createEntities??[]).length>0;
 return <Space direction="vertical" size="middle" className="receiving-workspace"><PageHeader title="Projects" sub="Project master — client authority, package, sites, stores, team and calendar; activated after setup review, closed after open-item review." actions={<Space wrap><Button icon={<DownloadOutlined/>} onClick={()=>download()}>Export CSV</Button>{canCreate&&<Link to={BASE+'/new'}><Button type="primary" icon={<PlusOutlined/>}>New project</Button></Link>}</Space>}/>
 <RegisterOverview loading={q.isLoading} metrics={[
  {label:'Projects',value:rows.length,hint:'Visible in your scope',tone:'blue',onClick:()=>setStatus('all')},
  {label:'In setup (draft)',value:rows.filter(r=>r.status==='draft').length,hint:'Awaiting mandatory setup',tone:'amber',onClick:()=>setStatus('draft')},
  {label:'Active',value:rows.filter(r=>r.status==='active').length,hint:'Open for transactions',tone:'green',onClick:()=>setStatus('active')},
  ...(rows.some(r=>r.commercialHidden)?[]:[{label:'Contract value',value:money(rows.filter(r=>r.status!=='closed').reduce((n,r)=>n+Number(r.contractValue||0),0)),hint:'Draft + active · INR',tone:'slate' as const}]),
 ]}/>
 <Card className="card register-card">{q.isError&&<Alert type="error" message={errorText(q.error)}/>}<RegisterToolbar title="Project register" count={visible.length} text={text} onSearch={setText} onRefresh={()=>q.refetch()} loading={q.isFetching}><Select aria-label="Project status" value={status} onChange={setStatus} style={{minWidth:160}} options={[{value:'all',label:'All statuses'},{value:'draft',label:'Draft'},{value:'active',label:'Active'},{value:'closed',label:'Closed'}]}/><Select aria-label="Work type" value={workType} onChange={setWorkType} style={{minWidth:200}} options={[{value:'all',label:'All work types'},...((q.data?.choices?.workTypes??[]) as string[]).map(v=>({value:v,label:label(v)}))]}/></RegisterToolbar>
 <Table rowKey="id" loading={q.isLoading} dataSource={visible} scroll={{x:1000}} pagination={{pageSize:20,hideOnSinglePage:true}} columns={[
  {title:'Project',render:(_,r:any)=><div className="vd-name"><Link to={`${BASE}/${r.id}`}><b>{r.code}</b></Link><small>{r.name}</small></div>},
  {title:'Client',render:(_,r:any)=><div className="vd-name"><span>{label(r.clientAuthority)}</span><small>{r.clientName||'—'}</small></div>},
  {title:'Work type',render:(_,r:any)=>label(r.workType)},
  ...(rows.some(r=>r.commercialHidden)?[]:[{title:'Contract value',align:'right' as const,render:(_:any,r:any)=>money(r.contractValue)}]),
  {title:'Start → completion',render:(_,r:any)=>`${r.startDate||'—'} → ${r.endDate||'—'}`},
  {title:'Sites / stores',align:'center',render:(_,r:any)=>`${r.siteCount} / ${r.storeCount}`},
  {title:'Entity',dataIndex:'entity'},
  {title:'Status',render:(_,r:any)=><State value={r.status}/>},
 ]}/></Card></Space>;
}

const OPT=(xs:string[]=[])=>xs.map(v=>({value:v,label:label(v)}));
export function ProjectMasterForm(){
 const {id}=useParams(),nav=useNavigate();const {entities,entity}=useCtx();const [form]=Form.useForm();const [error,setError]=useState(''),[busy,setBusy]=useState(false);const [operation]=useState(newKey);
 const reg=useQuery({queryKey:['project-master','choices'],queryFn:()=>api('/project-master')});
 const q=useQuery({queryKey:['project-master',id],enabled:!!id,queryFn:()=>api(`/project-master/${id}`)});const d=q.data;
 useRecordContext(d?.id,d?.id,undefined,d?.entityId);
 useEffect(()=>{if(d)form.setFieldsValue({...d,contractValue:d.contractValue??undefined});else if(!id)form.setFieldsValue({entityId:(reg.data?.permissions.createEntities??[]).includes(entity?.id)?entity?.id:reg.data?.permissions.createEntities?.[0],clientAuthority:'NHAI',workType:'MAJOR_BRIDGE',contractMode:'ITEM_RATE',timezone:'Asia/Kolkata'});},[d,form,id,reg.data,entity]);
 if(q.isError)return <Alert type="error" message={errorText(q.error)}/>;if(id&&!d||reg.isLoading)return <Card loading/>;
 const ch=reg.data?.choices??{};const ents=entities.filter(e=>(reg.data?.permissions.createEntities??[]).includes(e.id));
 const save=async(v:any)=>{setBusy(true);setError('');try{
  const body={...v};Object.keys(body).forEach(k=>body[k]===undefined&&delete body[k]);if(body.contractValue!=null)body.contractValue=String(body.contractValue);
  const r=await api(id?`/project-master/${id}`:'/project-master',{method:id?'PATCH':'POST',body:id?{...body,expectedVersion:d.version}:body,idempotencyKey:id?undefined:operation});nav(`${BASE}/${r.id}`);
 }catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const fixed=!!id&&d?.status!=='draft';
 return <Space direction="vertical" size="middle" className="receiving-workspace"><PageHeader title={id?`Edit ${d.code}`:'New project'} sub={id?(fixed?'Project code and start date are fixed after activation.':'Draft project — every field can still change.'):'Creates a draft. Add sites, stores, team and calendar, then activate.'} actions={<Link to={id?`${BASE}/${id}`:BASE}><Button>Back</Button></Link>}/>{error&&<Alert type="error" message={error} showIcon/>}
 <Form form={form} layout="vertical" onFinish={save} disabled={!!id&&!d?.permissions.edit}>
 <Card className="card" title="Identity & client">
  <div className="receiving-fields">
   {!id&&<Form.Item name="entityId" label="Legal entity" rules={[{required:true}]}><Select options={ents.map(e=>({value:e.id,label:`${e.code} — ${e.name}`}))}/></Form.Item>}
   <Form.Item name="code" label="Project code" rules={[{required:true},{pattern:/^[A-Za-z0-9_-]{1,30}$/,message:'A–Z, 0–9, - and _ only'}]} extra="Unique within the legal entity"><Input maxLength={30} disabled={fixed} style={{textTransform:'uppercase'}}/></Form.Item>
   <Form.Item name="name" label="Project / package name" rules={[{required:true}]}><Input maxLength={200}/></Form.Item>
   <Form.Item name="clientAuthority" label="Client authority" rules={[{required:true}]}><Select options={OPT(ch.clientAuthorities)}/></Form.Item>
   <Form.Item name="clientName" label="Client office (PIU / division)" rules={[{required:true}]}><Input maxLength={200} placeholder="e.g. NHAI PIU Vadodara"/></Form.Item>
   <Form.Item name="clientDivision" label="Department / circle"><Input maxLength={200}/></Form.Item>
   <Form.Item name="engineer" label="Independent / Authority Engineer"><Input maxLength={200}/></Form.Item>
  </div></Card>
 <Card className="card" title="Contract & work">
  <div className="receiving-fields">
   <Form.Item name="workType" label="Structure / work type"><Select options={OPT(ch.workTypes)}/></Form.Item>
   <Form.Item name="contractMode" label="Contract mode"><Select options={OPT(ch.contractModes)}/></Form.Item>
   <Form.Item name="contractValue" label="Contract value (₹)"><InputNumber min={1} precision={2} style={{width:'100%'}}/></Form.Item>
   {id&&<Form.Item name="agreementId" label="Approved client agreement"><Select allowClear placeholder={d.agreements.length?'Link agreement':'No approved agreement yet'} options={d.agreements.map((a:any)=>({value:a.id,label:`${a.agreementNo} · ${money(a.contractValue)}`}))}/></Form.Item>}
   <Form.Item name="startDate" label="Start (appointed) date"><Input type="date" disabled={fixed}/></Form.Item>
   <Form.Item name="endDate" label="Scheduled completion"><Input type="date"/></Form.Item>
   <Form.Item name="timezone" label="Timezone"><Select options={[{value:'Asia/Kolkata',label:'Asia/Kolkata (IST)'}]}/></Form.Item>
  </div></Card>
 <Card className="card" title="Location">
  <div className="receiving-fields">
   <Form.Item name="state" label="State"><Input maxLength={100}/></Form.Item>
   <Form.Item name="district" label="District"><Input maxLength={100}/></Form.Item>
   <Form.Item name="location" label="Location / river / crossing"><Input maxLength={300}/></Form.Item>
   <Form.Item name="mapLink" label="Location map link" rules={[{type:'url',message:'Paste a full link, e.g. https://maps.app.goo.gl/…'}]}><Input maxLength={500} placeholder="https://maps.app.goo.gl/…"/></Form.Item>
  </div>
  <Form.Item name="description" label="Scope summary"><Input.TextArea rows={3} maxLength={5000}/></Form.Item>
  {id&&<Form.Item name="reason" label="Reason for change"><Input maxLength={2000}/></Form.Item>}
  <Button type="primary" htmlType="submit" loading={busy}>{id?'Save changes':'Create draft project'}</Button>
 </Card></Form></Space>;
}

function Readiness({d}:{d:any}){
 return <Card className="card" title={`Mandatory setup · ${d.readiness.score}%`} extra={d.readiness.ready?<Tag color="green">Ready to activate</Tag>:<Tag color="gold">Setup incomplete</Tag>}>
  <Table rowKey="key" pagination={false} size="small" dataSource={d.readiness.items} columns={[
   {title:'',width:36,render:(_,r:any)=>r.ok?<CheckCircleFilled style={{color:'#367A3F'}}/>:<CloseCircleFilled style={{color:r.blocking?'#DC3545':'#FFB539'}}/>},
   {title:'Check',dataIndex:'label'},{title:'Current',dataIndex:'detail'},
   {title:'',width:110,render:(_,r:any)=>r.blocking?<Tag>Mandatory</Tag>:<Tag color="blue">Advisory</Tag>},
  ]}/></Card>;
}

function SitesStores({d,refresh}:{d:any;refresh:()=>void}){
 const [open,setOpen]=useState<''|'site'|'store'>(''),[error,setError]=useState(''),[busy,setBusy]=useState(false),[form]=Form.useForm();const [op,setOp]=useState(newKey);
 const save=async(v:any)=>{setBusy(true);setError('');try{await api(`/project-master/${d.id}/${open==='site'?'sites':'stores'}`,{method:'POST',body:v,idempotencyKey:op});setOpen('');setOp(newKey());refresh();}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const edit=d.permissions.edit;
 return <><Card className="card" title="Sites" extra={edit&&<Button icon={<PlusOutlined/>} onClick={()=>{form.resetFields();setError('');setOpen('site');}}>Add site</Button>}>
  <Table rowKey="id" size="small" pagination={false} dataSource={d.sites} locale={{emptyText:'No sites yet'}} tableLayout="fixed" columns={[{title:'Code',dataIndex:'code',width:120},{title:'Name',dataIndex:'name',width:'28%'},{title:'Address',dataIndex:'address',ellipsis:true,render:(v:string)=>v||'—'},{title:'Location',width:220,render:(_,r:any)=>r.latitude?<a href={mapUrl(r.latitude,r.longitude)} target="_blank" rel="noreferrer">📍 On map · {r.geofenceM} m</a>:(edit?<Link to={`/settings/sites/${r.id}/edit`}>Set location</Link>:'—')},{title:'Status',width:110,render:(_,r:any)=>r.isActive?<Tag color="green">Active</Tag>:<Tag>Inactive</Tag>}]}/></Card>
 <Card className="card" title="Project stores" extra={edit&&<Button icon={<PlusOutlined/>} onClick={()=>{form.resetFields();setError('');setOpen('store');}}>Add store</Button>}>
  <Table rowKey="id" size="small" pagination={false} dataSource={d.stores} locale={{emptyText:'No stores yet'}} tableLayout="fixed" columns={[{title:'Code',dataIndex:'code',width:120},{title:'Name',dataIndex:'name',width:'28%'},{title:'Site',dataIndex:'site',render:(v:any)=>v||'Project-wide'},{title:'',width:220},{title:'Status',width:110,render:(_,r:any)=><State value={r.status}/>}]}/></Card>
 <Modal title={open==='site'?'Add site':'Add project store'} open={!!open} onCancel={()=>setOpen('')} footer={null} destroyOnHidden>{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}<Form form={form} layout="vertical" onFinish={save}>
  <Form.Item name="code" label="Code" rules={[{required:true},{pattern:/^[A-Za-z0-9_-]+$/,message:'A–Z, 0–9, - and _ only'}]} extra={open==='store'?'Unique within the legal entity':'Unique within the project'}><Input maxLength={open==='site'?30:20}/></Form.Item>
  <Form.Item name="name" label="Name" rules={[{required:true}]}><Input maxLength={open==='site'?200:100}/></Form.Item>
  {open==='site'?<><Form.Item name="address" label="Address"><Input.TextArea rows={2}/></Form.Item><div className="receiving-fields"><Form.Item name="latitude" label="Latitude"><InputNumber min={-90} max={90} precision={6} style={{width:'100%'}}/></Form.Item><Form.Item name="longitude" label="Longitude"><InputNumber min={-180} max={180} precision={6} style={{width:'100%'}}/></Form.Item><Form.Item name="geofenceM" label="Geo-fence (m)" initialValue={300}><InputNumber min={10} max={100000} style={{width:'100%'}}/></Form.Item></div><Form.Item noStyle shouldUpdate>{()=><SiteLocationPicker form={form}/>}</Form.Item><div style={{height:16}}/></>
  :<Form.Item name="siteId" label="Site"><Select allowClear placeholder="Project-wide" options={d.sites.map((s:any)=>({value:s.id,label:`${s.code} — ${s.name}`}))}/></Form.Item>}
  <Button type="primary" htmlType="submit" loading={busy}>Save</Button></Form></Modal></>;
}

function Team({d}:{d:any}){
 const qc=useQueryClient();const {message,modal}=App.useApp();
 const q=useQuery({queryKey:['project-master',d.id,'team'],queryFn:()=>api<any>(`/project-master/${d.id}/team`)});
 const [siteIds,setSiteIds]=useState<string[]>([]);const [sel,setSel]=useState<React.Key[]>([]),[search,setSearch]=useState(''),[tab,setTab]=useState<'team'|'add'>('team'),[busy,setBusy]=useState(false),[note,setNote]=useState('');
 const t=q.data;const people:any[]=t?.people??[];const manage=!!t?.manage;
 useEffect(()=>{setSel([]);},[tab,q.dataUpdatedAt]);
 const s=search.trim().toLowerCase();
 const match=(r:any)=>!s||`${r.name} ${r.designation} ${r.username}`.toLowerCase().includes(s);
 const team=people.filter(r=>r.onTeam),others=people.filter(r=>!r.onTeam);
 const rows=(tab==='team'?team:others).filter(match);
 const canPick=(r:any)=>tab==='team'?r.removable&&!r.companyWide:!(r.hasLogin===false&&!r.hasEmail);
 const run=async(body:any)=>{setBusy(true);setNote('');try{const r:any=await api(`/project-master/${d.id}/team/save`,{method:'POST',body});
   const msg=[r.added?.length?`${r.added.length} added to the team`:'',r.removed?.length?`${r.removed.length} removed`:'',r.sitesSet?.length?`Sites set for ${r.sitesSet.length}`:'',r.loginsCreated?.length?`${r.loginsCreated.length} new logins made`:''].filter(Boolean).join(' · ');if(msg)message.success(msg);
   if(r.skipped?.length)setNote(r.skipped.map((x:any)=>`${x.user}: ${x.reason}`).join(' · '));
   setSel([]);setSiteIds([]);if(body.add?.length)setTab('team');qc.invalidateQueries({queryKey:['project-master',d.id]});}catch(e){message.error(errorText(e));}finally{setBusy(false);}};
 const add=()=>run({add:sel,siteIds});
 const setSites=()=>run({setSites:sel,siteIds});
 const pickable=rows.filter(canPick);
 const siteOpts=(d.sites||[]).map((x:any)=>({value:x.id,label:`${x.code} · ${x.name}`}));
 const remove=()=>modal.confirm({title:`Remove ${sel.length} from this project?`,content:'They keep their company access; only this project is taken away.',okText:'Remove',okButtonProps:{danger:true},onOk:()=>run({remove:sel})});
 const mgmt=team.filter(r=>r.companyWide).length;
 const initials=(n:string)=>n.split(' ').filter(Boolean).slice(0,2).map(x=>x[0]).join('').toUpperCase();
 return <Card className="card pm-team" title={<div className="pm-team-head"><b>Project team</b><span className="pm-chip">{team.length} members</span>{mgmt>0&&<span className="pm-chip muted">{mgmt} management · all projects</span>}</div>}>
  <div className="pm-team-bar">
   <Segmented value={tab} onChange={v=>setTab(v as any)} options={[{label:`Team (${team.length})`,value:'team'},...(manage?[{label:<span><PlusOutlined/> Add people</span>,value:'add'}]:[])]}/>
   <Input allowClear prefix={<SearchOutlined/>} placeholder="Search name or designation" value={search} onChange={e=>setSearch(e.target.value)} className="pm-team-search"/>
   <span className="pm-grow"/>
   {manage&&pickable.length>0&&<Button onClick={()=>setSel(sel.length===pickable.length?[]:pickable.map(r=>r.userId))}>{sel.length===pickable.length?'Clear all':`Select all (${pickable.length})`}</Button>}
  </div>
  {manage&&sel.length>0&&<div className="pm-bulk">
   <b>{sel.length} selected</b><Button type="link" size="small" onClick={()=>setSel([])}>Clear</Button>
   <span className="pm-grow"/>
   {siteOpts.length>0&&<Select mode="multiple" allowClear size="middle" placeholder="All sites" value={siteIds} onChange={setSiteIds} options={siteOpts} maxTagCount="responsive" className="pm-bulk-sites"/>}
   {tab==='add'?<Button type="primary" icon={<PlusOutlined/>} loading={busy} onClick={add}>Add {sel.length} to team</Button>
    :<>{siteOpts.length>0&&<Button loading={busy} onClick={setSites}>Set sites</Button>}<Button danger loading={busy} onClick={remove}>Remove {sel.length}</Button></>}
  </div>}
  {q.isError&&<Alert type="error" message={errorText(q.error)}/>}
  {note&&<Alert type="warning" showIcon closable message={note} style={{marginBottom:10}} onClose={()=>setNote('')}/>}
  <Table rowKey="userId" size="middle" loading={q.isLoading} dataSource={rows} pagination={{pageSize:50,hideOnSinglePage:true}} scroll={{x:640}}
   rowSelection={manage?{selectedRowKeys:sel,onChange:setSel,getCheckboxProps:(r:any)=>({disabled:!canPick(r)}),columnTitle:undefined}:undefined}
   locale={{emptyText:tab==='team'?(manage?<span>No members yet — open <b>Add people</b></span>:'No members yet'):'Everyone is already on the team'}} columns={[
   {title:'Member',render:(_:any,r:any)=><div className="pm-person"><span className="pm-av">{initials(r.name||'?')}</span><span><b>{r.name}</b><small>{r.designation||r.username}</small></span></div>},
   {title:'Access',width:190,render:(_:any,r:any)=>r.companyWide?<Tag bordered={false} color="gold">Management · all projects</Tag>:r.onTeam?<Tag bordered={false} color="green">This project</Tag>
     :r.hasLogin===false?(r.hasEmail?<Tag bordered={false}>No login · made on add</Tag>:<Tag bordered={false} color="red">No email in HR</Tag>):<Tag bordered={false} color="blue">Has login</Tag>},
   ...(tab==='team'?[{title:'Sites',width:140,render:(_:any,r:any)=>r.sites.length?r.sites.join(', '):'All sites'},{title:'Since',width:120,render:(_:any,r:any)=>r.since?dayjs(r.since).format('DD MMM YYYY'):''}]:[]),
  ]}/>
 </Card>;
}

function Calendar({d,refresh}:{d:any;refresh:()=>void}){
 const q=useQuery({queryKey:['project-master',d.id,'calendar'],queryFn:()=>api(`/project-master/${d.id}/calendar`)});
 const [open,setOpen]=useState(false),[error,setError]=useState(''),[busy,setBusy]=useState(false),[form]=Form.useForm();const [op,setOp]=useState(newKey);
 const c=d.calendar;
 const save=async(v:any)=>{setBusy(true);setError('');try{await api(`/project-master/${d.id}/calendar`,{method:'POST',body:{...v,hoursPerDay:String(v.hoursPerDay),holidays:v.holidays??[]},idempotencyKey:op});setOpen(false);setOp(newKey());refresh();q.refetch();}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 return <Card className="card" title={c?`Working calendar · version ${c.version}`:'Working calendar'} extra={d.permissions.edit&&<Button icon={<PlusOutlined/>} onClick={()=>{setError('');form.setFieldsValue({weeklyOff:c?.weeklyOff??[7],hoursPerDay:Number(c?.hoursPerDay??8),holidays:c?.holidays??[],effectiveFrom:undefined,note:''});setOpen(true);}}>New version</Button>}>
  {c?<Descriptions size="small" column={{xs:1,sm:2}} items={[{key:'o',label:'Weekly off',children:c.weeklyOff.map((x:number)=>DAYS[x-1]).join(', ')||'None'},{key:'h',label:'Hours / day',children:c.hoursPerDay},{key:'e',label:'Effective from',children:c.effectiveFrom},{key:'w',label:'Working days in contract period',children:d.workingDays??'Set start and completion dates'},{key:'n',label:'Note',children:c.note||'—'},{key:'b',label:'Set by',children:`${c.createdBy} · ${when(c.createdAt)}`}]}/>:<Empty description="No calendar"/>}
  {c?.holidays.length>0&&<Table style={{marginTop:12}} rowKey="date" size="small" pagination={false} dataSource={c.holidays} columns={[{title:'Holiday date',dataIndex:'date',width:160},{title:'Name',dataIndex:'name'}]}/>}
  <h4 style={{marginTop:16}}>Version history</h4>
  <Table rowKey="id" size="small" pagination={false} loading={q.isLoading} dataSource={q.data?.items} columns={[{title:'Version',dataIndex:'version',width:90},{title:'Effective',dataIndex:'effectiveFrom'},{title:'Weekly off',render:(_,r:any)=>r.weeklyOff.map((x:number)=>DAYS[x-1]).join(', ')||'None'},{title:'Holidays',render:(_,r:any)=>r.holidays.length},{title:'By',dataIndex:'createdBy'}]}/>
  <Modal title="New calendar version" open={open} onCancel={()=>setOpen(false)} footer={null} width={640} destroyOnHidden>{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}<Form form={form} layout="vertical" onFinish={save}>
   <Form.Item name="weeklyOff" label="Weekly off days (max 3)"><Checkbox.Group options={DAYS.map((x,i)=>({label:x,value:i+1}))}/></Form.Item>
   <div className="receiving-fields"><Form.Item name="hoursPerDay" label="Working hours per day" rules={[{required:true}]}><InputNumber min={1} max={24} step={0.5} style={{width:'100%'}}/></Form.Item><Form.Item name="effectiveFrom" label="Effective from" rules={[{required:true}]}><Input type="date"/></Form.Item></div>
   <Form.List name="holidays">{(fields,{add,remove})=><>{fields.map(f=><Space key={f.key} align="baseline" style={{display:'flex'}}><Form.Item name={[f.name,'date']} rules={[{required:true}]}><Input type="date"/></Form.Item><Form.Item name={[f.name,'name']} rules={[{required:true}]}><Input placeholder="Holiday name" maxLength={120}/></Form.Item><MinusCircleOutlined onClick={()=>remove(f.name)}/></Space>)}<Button type="dashed" onClick={()=>add()} icon={<PlusOutlined/>} style={{marginBottom:12}}>Add holiday</Button></>}</Form.List>
   <Form.Item name="note" label="Note"><Input maxLength={1000}/></Form.Item>
   <Button type="primary" htmlType="submit" loading={busy}>Save version</Button></Form></Modal>
 </Card>;
}

function Closure({d,onDone}:{d:any;onDone:(r:any)=>void}){
 const q=useQuery({queryKey:['project-master',d.id,'closure',d.version],queryFn:()=>api(`/project-master/${d.id}/closure-review`)});
 const [error,setError]=useState(''),[busy,setBusy]=useState(false);
 if(q.isError)return <Alert type="error" message={errorText(q.error)}/>;const r=q.data;
 const close=async(v:any)=>{setBusy(true);setError('');try{onDone(await api(`/project-master/${d.id}/close`,{method:'POST',body:{expectedVersion:d.version,note:v.note,acknowledgeWarnings:!!v.ack}}));}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 return <Space direction="vertical" size="middle" style={{width:'100%'}}>
  <Card className="card" loading={q.isLoading} title={`Open-item review · as of ${r?.cutoff??''}`} extra={r&&(r.canClose?<Tag color="green">No blocking items</Tag>:<Tag color="red">{r.blocking} blocking</Tag>)}>
   {r?.groups.map((g:any)=><div key={g.key} style={{marginBottom:16}}><Space><b>{g.label}</b><Tag color={g.count===0?'green':g.blocking?'red':g.info?'blue':'gold'}>{g.count}</Tag>{g.blocking?<Tag>Blocks closure</Tag>:g.info?<Tag color="blue">Info</Tag>:<Tag color="gold">Acknowledge</Tag>}</Space>
    <div className="muted" style={{margin:'4px 0 8px'}}>{g.hint}</div>
    {g.count>0&&<Table rowKey={(x:any)=>[x.recordId,x.type,x.status,x.detail].join('|')} size="small" pagination={{pageSize:8,hideOnSinglePage:true}} dataSource={g.items} columns={[{title:'Document',render:(_,x:any)=>x.link?<Link to={x.link}>{x.documentNo}</Link>:x.documentNo},{title:'Type',dataIndex:'type'},{title:'Status',render:(_,x:any)=>titleStatus(x.status)},{title:'Detail',dataIndex:'detail'}]}/>}</div>)}
  </Card>
  {d.permissions.close&&r&&<Card className="card" title="Close project">{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}{!r.canClose&&<Alert type="warning" showIcon message="Resolve the blocking items above before closing." style={{marginBottom:12}}/>}
   <Form layout="vertical" onFinish={close} disabled={!r.canClose}><Form.Item name="note" label="Closure note (completion certificate / handover reference)" rules={[{required:true}]}><Input.TextArea rows={2} maxLength={2000}/></Form.Item>
   {r.warnings>0&&<Form.Item name="ack" valuePropName="checked" rules={[{validator:(_,v)=>v?Promise.resolve():Promise.reject(new Error('Acknowledge the warnings'))}]}><Checkbox>I acknowledge {r.warnings} open warning(s) — e.g. performance BG retained through the defect liability period.</Checkbox></Form.Item>}
   <Button danger type="primary" htmlType="submit" loading={busy}>Close project</Button></Form></Card>}
 </Space>;
}

function Corrections({d}:{d:any}){
 const q=useQuery({queryKey:['project-master',d.id,'corrections'],queryFn:()=>api(`/project-master/${d.id}/corrections`)});
 const [open,setOpen]=useState(false),[error,setError]=useState(''),[busy,setBusy]=useState(false);const [op,setOp]=useState(newKey);const nav=useNavigate();
 const save=async(v:any)=>{setBusy(true);setError('');try{const r=await api(`/project-master/${d.id}/corrections`,{method:'POST',body:v,idempotencyKey:op});setOp(newKey());nav(`${BASE}/corrections/${r.id}`);}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 return <Card className="card" title="Closed-project correction windows" extra={d.permissions.requestCorrection&&<Button icon={<PlusOutlined/>} onClick={()=>{setError('');setOpen(true);}}>Request correction</Button>}>
  {d.status!=='closed'&&<Alert type="info" showIcon message="Correction windows apply after closure. While a window is approved and open, project entries are accepted again." style={{marginBottom:12}}/>}
  <Table rowKey="id" size="small" loading={q.isLoading} dataSource={q.data?.items} pagination={false} locale={{emptyText:'No correction requests'}} columns={[{title:'Request',render:(_,r:any)=><Link to={`${BASE}/corrections/${r.id}`}>{r.documentNo}</Link>},{title:'Window',render:(_,r:any)=>`${r.validFrom} → ${r.validUntil}`},{title:'Reason',dataIndex:'reason'},{title:'Status',render:(_,r:any)=><Space><State value={r.status}/>{r.isOpen&&<Tag color="green">Open now</Tag>}</Space>}]}/>
  <Modal title="Request correction window" open={open} onCancel={()=>setOpen(false)} footer={null} destroyOnHidden>{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}<Form layout="vertical" onFinish={save}>
   <Form.Item name="reason" label="What must be corrected" rules={[{required:true}]}><Input.TextArea rows={3} maxLength={2000}/></Form.Item>
   <div className="receiving-fields"><Form.Item name="validFrom" label="From" rules={[{required:true}]}><Input type="date"/></Form.Item><Form.Item name="validUntil" label="Until (max 30 days)" rules={[{required:true}]}><Input type="date"/></Form.Item></div>
   <Button type="primary" htmlType="submit" loading={busy}>Save draft</Button></Form></Modal>
 </Card>;
}

const KIND:Record<string,string>={created:'Project created',updated:'Particulars updated',activated:'Activated',closed:'Closed',calendar:'Calendar version',team_added:'Member added',team_revoked:'Member removed',site_added:'Site added',store_added:'Store added',correction_opened:'Correction window opened',correction_ended:'Correction window ended'};
function History({d}:{d:any}){
 const q=useQuery({queryKey:['project-master',d.id,'history',d.version],queryFn:()=>api(`/project-master/${d.id}/history`)});
 const desc=(e:any)=>{const s=e.snapshot||{};if(e.kind==='updated')return Object.keys(s.changes||{}).join(', ');if(e.kind.startsWith('team'))return `${s.user} · ${s.role}`;if(e.kind==='site_added')return s.site;if(e.kind==='store_added')return s.store;if(e.kind==='calendar')return `v${s.version}`;if(e.kind==='closed')return `${s.review?.warnings??0} warning(s) acknowledged`;if(e.kind.startsWith('correction'))return `${s.documentNo} · ${s.from} → ${s.until}`;return '';};
 return <Card className="card" title="Lifecycle history" loading={q.isLoading}><Timeline items={(q.data?.items??[]).map((e:any)=>({color:e.kind==='closed'?'gray':e.kind==='activated'?'green':'blue',children:<><b>{KIND[e.kind]||titleStatus(e.kind)}</b> {desc(e)&&<span>· {desc(e)}</span>}<div className="muted">{e.actor} · {when(e.at)}{e.reason?` · ${e.reason}`:''}</div></>}))}/></Card>;
}

export function ProjectMasterDetail(){
 const {id}=useParams(),nav=useNavigate();const qc=useQueryClient();const {message}=App.useApp();
 const q=useQuery({queryKey:['project-master',id],queryFn:()=>api(`/project-master/${id}`)});const d=q.data;useRecordContext(d?.id,d?.id,undefined,d?.entityId);
 const [tab,setTab]=useState('setup'),[activate,setActivate]=useState(false),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const refresh=()=>qc.invalidateQueries({queryKey:['project-master',id]});
 if(q.isError)return <Alert type="error" message={errorText(q.error)}/>;if(!d)return <Card loading/>;
 const doActivate=async(v:any)=>{setBusy(true);setError('');try{const r=await api(`/project-master/${id}/activate`,{method:'POST',body:{expectedVersion:d.version,note:v.note||''}});qc.setQueryData(['project-master',id],r);qc.invalidateQueries();setActivate(false);message.success('Project activated');}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 return <Space direction="vertical" size="middle" className="receiving-workspace"><PageHeader docTitle={`${d.code} · Project`} title={<>{d.code} <State value={d.status}/></>} sub={`${d.name} · ${label(d.clientAuthority)} · ${d.clientName||'client not set'} · ${d.entity}`} actions={<Space wrap>{d.permissions.edit&&<Button onClick={()=>nav(`${BASE}/${id}/edit`)}>Edit</Button>}{d.permissions.activate&&<Button type="primary" disabled={!d.readiness.ready} title={d.readiness.ready?'':'Complete mandatory setup first'} onClick={()=>{setError('');setActivate(true);}}>Activate</Button>}{d.permissions.close&&<Button danger onClick={()=>setTab('closure')}>Close project…</Button>}</Space>}/>
  {d.openCorrection&&<Alert type="warning" showIcon message={`Correction window ${d.openCorrection.documentNo} is open until ${d.openCorrection.validUntil} — entries on this closed project are accepted.`}/>}
  <Card className="card doc-top"><DocSteps steps={[{key:'draft',label:'Setup'},{key:'active',label:'Active'},{key:'closed',label:'Closed'}]} status={d.status}/><div className="doc-stats">{!d.commercialHidden&&<div><span>Contract value</span><b>{money(d.contractValue)}</b></div>}<div><span>Start → completion</span><b>{d.startDate||'—'} → {d.endDate||'—'}</b></div><div><span>Working days</span><b>{d.workingDays??'—'}</b></div><div><span>Setup readiness</span><b>{d.readiness.score}%</b></div></div></Card>
  <Card className="card" title="Project particulars"><Descriptions size="small" column={{xs:1,sm:2,lg:3}} items={[
   {key:'w',label:'Work type',children:label(d.workType)},...(d.commercialHidden?[]:[{key:'m',label:'Contract mode',children:label(d.contractMode)}]),{key:'a',label:'Client agreement',children:d.agreementNo||'—'},
   {key:'div',label:'Department / circle',children:d.clientDivision||'—'},{key:'e',label:'Independent / Authority Engineer',children:d.engineer||'—'},{key:'loc',label:'Location',children:[d.location,d.district,d.state].filter(Boolean).join(', ')||'—'},
   {key:'map',label:'Location map',children:d.mapLink?<a href={d.mapLink} target="_blank" rel="noopener noreferrer">Open map</a>:'—'},{key:'tz',label:'Timezone',children:d.timezone},{key:'ent',label:'Legal entity',children:`${d.entity} — ${d.entityName}`},
  ]}/>{d.description&&<p style={{marginTop:8}}>{d.description}</p>}</Card>
  <Tabs activeKey={tab} onChange={setTab} items={[
   {key:'setup',label:'Setup readiness',children:<Readiness d={d}/>},
   {key:'sites',label:`Sites & stores (${d.sites.length}/${d.stores.length})`,children:<SitesStores d={d} refresh={refresh}/>},
   {key:'team',label:'Team',children:<Team d={d}/>},
   {key:'calendar',label:'Calendar',children:<Calendar d={d} refresh={refresh}/>},
   ...(d.status!=='draft'&&(d.permissions.close||d.permissions.export)?[{key:'closure',label:'Closure review',children:<Closure d={d} onDone={(r:any)=>{qc.setQueryData(['project-master',id],r);qc.invalidateQueries();message.success('Project closed');setTab('history');}}/>}]:[]),
   {key:'corrections',label:'Corrections',children:<Corrections d={d}/>},
   {key:'history',label:'History',children:<History d={d}/>},
  ]}/>
  <Modal title={`Activate ${d.code}`} open={activate} onCancel={()=>setActivate(false)} footer={null} destroyOnHidden>{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}<p>All mandatory setup checks pass. Activation opens the project for transactions and freezes the project code and start date.</p><Form layout="vertical" onFinish={doActivate}><Form.Item name="note" label="Note"><Input maxLength={2000}/></Form.Item><Button type="primary" htmlType="submit" loading={busy}>Activate project</Button></Form></Modal>
 </Space>;
}

export function CorrectionDetail(){
 const {id}=useParams();const qc=useQueryClient();const {message}=App.useApp();const [action,setAction]=useState(''),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const q=useQuery({queryKey:['project-correction',id],queryFn:()=>api(`/project-corrections/${id}`)});const d=q.data;useRecordContext(d?.id,d?.projectId,undefined,d?.entityId);
 if(q.isError)return <Alert type="error" message={errorText(q.error)}/>;if(!d)return <Card loading/>;
 const run=async(v:any)=>{setBusy(true);setError('');try{const r=await api(`/project-corrections/${id}/transitions`,{method:'POST',body:{action,expectedVersion:d.version,note:v.note||''}});qc.setQueryData(['project-correction',id],r);qc.invalidateQueries();setAction('');message.success('Updated');}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const names:Record<string,string>={submit:'Submit for approval',approve:'Approve window',return:'Return',reject:'Reject',cancel:'Cancel request',end:'End window now'};
 return <Space direction="vertical" size="middle" className="receiving-workspace"><PageHeader docTitle={`${d.documentNo} · Correction`} title={<>{d.documentNo} <State value={d.status}/>{d.isOpen&&<Tag color="green">Open now</Tag>}</>} sub={`Closed project ${d.project} · ${d.validFrom} → ${d.validUntil}`} actions={<Space wrap><Link to={`${BASE}/${d.projectId}`}><Button>Project</Button></Link>{d.permittedTransitions.map((a:string)=><Button key={a} type={['submit','approve'].includes(a)?'primary':'default'} danger={['reject','end','cancel'].includes(a)} onClick={()=>{setError('');setAction(a);}}>{names[a]}</Button>)}</Space>}/>
  <Card className="card doc-top"><DocSteps steps={[{key:'draft',label:'Request'},{key:'in_review',label:'Org admin approval'},{key:'approved',label:'Window open'},{key:'ended',label:'Ended'}]} status={d.status}/></Card>
  <Card className="card" title="Correction request"><Descriptions size="small" column={{xs:1,sm:2}} items={[{key:'r',label:'Reason',children:d.reason},{key:'w',label:'Window',children:`${d.validFrom} → ${d.validUntil}`},{key:'b',label:'Requested by',children:`${d.createdBy} · ${when(d.createdAt)}`},{key:'a',label:'Approved at',children:d.approvedAt?when(d.approvedAt):'—'}]}/></Card>
  <Card className="card" title="Approval history"><Timeline items={d.approvals.flatMap((a:any)=>a.tasks.map((t:any)=>({children:`${t.stage}: ${t.status} · ${t.decidedBy||'pending'} · ${t.note||''}`})))}/></Card>
  <Modal title={names[action]} open={!!action} onCancel={()=>setAction('')} footer={null} destroyOnHidden>{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}<Form layout="vertical" onFinish={run}><Form.Item name="note" label="Note" rules={['return','reject'].includes(action)?[{required:true}]:[]}><Input.TextArea rows={3} maxLength={2000}/></Form.Item><Button type="primary" htmlType="submit" loading={busy}>Confirm</Button></Form></Modal>
 </Space>;
}

import {useEffect,useMemo,useState} from 'react';
import dayjs from 'dayjs';
import { Alert, App, Button, Card, Checkbox, Descriptions, Empty, Form, Input, InputNumber, Modal, Radio, Select, Space, Switch, Tabs, Tag, Tooltip } from 'antd';
import { Table } from '../../components/DataTable';
import {ClockCircleOutlined,DownloadOutlined,EditOutlined,EnvironmentOutlined,LoginOutlined,LogoutOutlined,LockOutlined,PlusOutlined,ReloadOutlined} from '@ant-design/icons';
import {Link,useNavigate,useParams,useSearchParams} from 'react-router-dom';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {api,errorText,newKey} from '../../lib/api';
import {useCtx,useRecordContext} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import DocSteps from '../../components/DocSteps';
import RegisterOverview from '../../components/RegisterOverview';
import RecordAttachments from '../../components/RecordAttachments';
import {ApprovalHistory,downloadCsv} from '../contracts/WorkOrders';
import {CRUMB,label,day,dt,TODAY,tag,opt,nullify,qsOf,Loading,useExport,DocCell,Actions,useSave,empOptions,Register,EmpCell} from './Hr';

const hrs=(m?:number)=>m?`${Math.floor(m/60)}h ${String(m%60).padStart(2,'0')}m`:'—';
const tm=(v:any)=>v?dayjs(v).format('HH:mm'):'—';
const CODE_COLOR=(c:string)=>c==='P'?'green':c==='A'?'red':c==='HD'||c==='MP'?'gold':c==='H'||c==='WO'?'default':c==='LOP'||c.startsWith('LOP')?'volcano':c==='·'||!c?'':'blue';
const codeTag=(c:string)=>c?<Tag color={CODE_COLOR(c)} style={{marginInlineEnd:0,minWidth:30,textAlign:'center'}}>{c}</Tag>:<span className="muted">·</span>;
const DAYSTATE:Record<string,string>={present:'green',half_day:'gold',absent:'red',leave:'blue',holiday:'default',weekly_off:'default',missing_punch:'gold',pending:'processing',not_marked:'default',not_employed:'default'};
const dayTag=(s:string)=><Tag color={DAYSTATE[s]}>{s==='pending'?'On shift / pending':label(s)}</Tag>;
const excTags=(xs:any[]=[])=>xs.length?<Space size={4} wrap>{xs.map((x:any)=><Tag key={x.code} color={['missing_out','outside_geofence','location_denied'].includes(x.code)?'orange':'default'}>{x.label}</Tag>)}</Space>:<span className="muted">—</span>;
const LOC:Record<string,[string,string]>={ok:['green','Inside site'],outside:['orange','Outside boundary'],denied:['orange','Location denied'],not_checked:['default','Not checked'],approved:['blue','Approved'],missing:['red','Missing']};
/** Location tag; when the punch has GPS it opens Google Maps at that spot (phone: maps app). */
const locTag=(v?:string,m?:number,lat?:any,lng?:any)=>{if(!v)return null;const t=<Tag color={LOC[v]?.[0]} icon={lat&&lng?<EnvironmentOutlined/>:undefined} style={lat&&lng?{cursor:'pointer'}:undefined}>{LOC[v]?.[1]??v}{m!==null&&m!==undefined?` · ${m} m`:''}</Tag>;
 return lat&&lng?<a href={`https://www.google.com/maps?q=${lat},${lng}`} target="_blank" rel="noreferrer" title={`Open on map (${lat}, ${lng})`}>{t}</a>:t;};
const REG:Record<string,string>={missing_punch:'Missing out-punch',forgot_in:'Forgot to check in',on_duty:'On duty (outside site)',location:'Location exception',correction:'Time correction'};
const COMP:Record<string,string>={pay:'Pay overtime',comp_off:'Comp-off credit',split:'Split (part paid, part comp-off)'};
const SESS:Record<string,string>={full:'Full day',first_half:'First half',second_half:'Second half'};
const OUTCOME:Record<string,[any,string]>={ok:['success','Within balance'],lop:['warning','Excess will be leave without pay'],hr:['warning','Exceeds balance — needs HR approval (advance leave)'],blocked:['error','Insufficient balance — cannot be submitted']};
const WEEK=['Mon','Tue','Wed','Thu','Fri','Sat','Sun'];
const punchCols=[{title:'In',dataIndex:'inAt',render:dt},{title:'Out',render:(_:any,p:any)=>p.missingOut?<Tag color="red">Missing</Tag>:dt(p.outAt)},{title:'Source',dataIndex:'source',render:label},
 {title:'Site',render:(_:any,p:any)=>p.site?.code??'—'},{title:'In location',render:(_:any,p:any)=>locTag(p.inLocation,p.inDistanceM,p.inLat,p.inLng)},{title:'Out location',render:(_:any,p:any)=>locTag(p.outLocation,p.outDistanceM,p.outLat,p.outLng)},
 {title:'Marked by / reason',render:(_:any,p:any)=>p.markedBy?<div className="vd-name"><span>{p.markedBy.name}</span><small>{p.reason}</small></div>:'—'}];

function position():Promise<{lat?:string;lng?:string;note?:string}>{
 return new Promise(res=>{
  if(!('geolocation' in navigator)||!window.isSecureContext)return res({note:'Location needs a secure (HTTPS) connection — recorded as denied.'});
  navigator.geolocation.getCurrentPosition(p=>res({lat:p.coords.latitude.toFixed(6),lng:p.coords.longitude.toFixed(6)}),()=>res({note:'Location permission denied — recorded as an exception.'}),{enableHighAccuracy:true,timeout:10000,maximumAge:30000});
 });
}

// ---- HR-10 my attendance (QR / web punch) -------------------------------------------------------------------------------------
export function MyAttendance(){
 const [sp]=useSearchParams(),qc=useQueryClient(),{message}=App.useApp(),nav=useNavigate(),[month,setMonth]=useState(dayjs().format('YYYY-MM')),[busy,setBusy]=useState(false),[err,setErr]=useState(''),[now,setNow]=useState(dayjs());
 const qr=sp.get('qr')&&sp.get('qr')!=='{qr}'?sp.get('qr')!:undefined;
 const r=useQuery({queryKey:['attendance-me',month],queryFn:()=>api(`/attendance/me?month=${month}`)}),d=r.data;
 useEffect(()=>{const t=setInterval(()=>setNow(dayjs()),30000);return()=>clearInterval(t);},[]);
 const go=async(kind:'in'|'out')=>{setBusy(true);setErr('');try{const pos=await position();const res=await api('/attendance/punch',{method:'POST',body:{kind,qr,lat:pos.lat,lng:pos.lng,clientRef:newKey()}});
  await qc.invalidateQueries({queryKey:['attendance-me']});
  if(res.repeated)message.info(kind==='in'?`Already checked in at ${tm(res.punch.inAt)} — same shift`:`Already checked out at ${tm(res.punch.outAt)}`);
  else message.success(kind==='in'?`Checked in at ${tm(res.punch.inAt)}`:`Checked out at ${tm(res.punch.outAt)}`);
  if(pos.note)message.warning(pos.note);}catch(e){setErr(errorText(e));}finally{setBusy(false);}};
 if(r.isLoading||r.error)return <Loading r={r} what="your attendance"/>;
 if(!d?.employee)return <Space direction="vertical" className="full-width"><PageHeader title="My attendance" sub="Check in / out at site" crumbs={[CRUMB,{label:'My attendance'}]}/><Card className="card"><Empty description="Your login is not linked to an employee record — ask HR to link it."/></Card></Space>;
 const open=d.openPunch,td=d.todayDay;
 const first=dayjs(`${month}-01`),pad=(first.day()+6)%7,byDate:Record<string,any>=Object.fromEntries(d.days.map((x:any)=>[dayjs(x.date).format('YYYY-MM-DD'),x]));
 const cells=[...Array(pad).fill(null),...Array(first.daysInMonth()).fill(0).map((_,i)=>first.add(i,'day'))];
 return <Space direction="vertical" className="full-width"><PageHeader title="My attendance" sub={`${d.employee.code} · ${d.employee.name}${d.shift?` · ${d.shift.name} ${d.shift.start}–${d.shift.end}`:''}`} crumbs={[CRUMB,{label:'My attendance'}]}
  actions={<Space wrap><Button onClick={()=>nav('/hr/leaves/new')}>Apply leave</Button><Button onClick={()=>nav(`/hr/regularizations/new?date=${TODAY()}`)}>Regularise a day</Button><Button onClick={()=>nav('/hr/overtime/new')}>Claim OT / comp-off</Button></Space>}/>
 {err&&<Alert type="error" showIcon message={err}/>}
 <Card className="card"><div className="punch-panel">
  <div><div className="punch-clock"><ClockCircleOutlined/> {now.format('HH:mm')}</div><div className="muted">{now.format('dddd, DD MMM YYYY')}</div>
   <div style={{marginTop:8}}>{d.site?<Tag icon={<EnvironmentOutlined/>} color="blue">{d.site.project} · {d.site.code} {d.site.latitude?`· ${d.site.geofenceM} m boundary`:'· no site location set'}</Tag>:<Tag>Head office</Tag>}{qr&&<Tag color="green">Site QR scanned</Tag>}
   {!d.policy.webPunchAllowed&&!qr&&<Tag color="orange">Scan the site QR to punch</Tag>}{d.policy.geofenceMode==='block'&&<Tag color="orange">Location required</Tag>}</div></div>
  <div className="punch-status">{open?<><Tag color="processing">On shift since {tm(open.inAt)}</Tag>{locTag(open.inLocation,open.inDistanceM,open.inLat,open.inLng)}</>:<Tag>{td?.lastOut&&td.status==='pending'?`Checked out at ${tm(td.lastOut)}`:td?label(td.status):'Not checked in today'}</Tag>}
   {td&&<div className="muted" style={{marginTop:6}}>Worked {hrs(td.workedMinutes)}{td.extraMinutes?` · extra ${hrs(td.extraMinutes)}`:''}</div>}</div>
  <div>{open?<Button size="large" danger type="primary" icon={<LogoutOutlined/>} loading={busy} onClick={()=>go('out')}>Check out</Button>
   :<Button size="large" type="primary" icon={<LoginOutlined/>} loading={busy} disabled={!d.policy.webPunchAllowed&&!qr} onClick={()=>go('in')}>Check in</Button>}</div>
 </div>{td?.exceptions?.length>0&&<div style={{marginTop:12}}>Today: {excTags(td.exceptions)}</div>}</Card>
 {td?.punches?.length>0&&<Card className="card" title="Today's punches"><Table rowKey="id" size="small" pagination={false} scroll={{x:800}} dataSource={td.punches} columns={punchCols}/></Card>}
 <Card className="card" title="Month" extra={<Input type="month" aria-label="Month" value={month} onChange={e=>setMonth(e.target.value||dayjs().format('YYYY-MM'))} style={{width:170}}/>}>
  <div className="att-cal">{WEEK.map(w=><div key={w} className="att-cal-head">{w}</div>)}
  {cells.map((c,i)=>{if(!c)return <div key={`p${i}`}/>;const x=byDate[c.format('YYYY-MM-DD')];
   return <div key={i} className={`att-cal-cell${x?' has':''}`} onClick={()=>x&&nav(`/hr/attendance/${x.id}`)} role={x?'button':undefined}><b>{c.date()}</b>{x?<>{codeTag(x.code)}{x.exceptions.length>0&&<small className="att-exc">{x.exceptions.length} exc.</small>}</>:<span className="muted">·</span>}</div>;})}</div>
  <div className="muted" style={{marginTop:8}}>P present · HD half day · A absent · CL/SL/EL… leave · LOP unpaid · H holiday · WO weekly off · MP missing punch</div></Card></Space>;
}

// ---- HR-10 team day view + supervisor fallback ------------------------------------------------------------------------------
function MarkModal({emp,date,onClose}:{emp:any;date:string;onClose:()=>void}){
 const qc=useQueryClient(),{message}=App.useApp(),[busy,setBusy]=useState(false),[err,setErr]=useState('');
 const run=async(v:any)=>{setBusy(true);setErr('');try{await api('/attendance/mark',{method:'POST',body:{employeeId:emp.id,date:v.date,inTime:v.inTime,outTime:v.outTime||null,outNextDay:!!v.outNextDay,reason:v.reason}});await qc.invalidateQueries();message.success('Attendance marked — recorded as a supervisor exception');onClose();}catch(e){setErr(errorText(e));}finally{setBusy(false);}};
 return <Modal open title={`Mark attendance · ${emp.code} ${emp.name}`} onCancel={onClose} footer={null} destroyOnHidden>
 <Alert type="info" showIcon message="Fallback for staff without a phone / QR. It is flagged as an exception for HR review." style={{marginBottom:12}}/>{err&&<Alert type="error" showIcon message={err} style={{marginBottom:12}}/>}
 <Form layout="vertical" onFinish={run} initialValues={{date,inTime:'09:00',outTime:'18:00'}}><Form.Item name="date" label="Date" rules={[{required:true}]}><Input type="date" max={TODAY()}/></Form.Item>
 <Space wrap><Form.Item name="inTime" label="In" rules={[{required:true}]}><Input type="time"/></Form.Item><Form.Item name="outTime" label="Out"><Input type="time"/></Form.Item><Form.Item name="outNextDay" valuePropName="checked" label=" "><Checkbox>Out next day (night shift)</Checkbox></Form.Item></Space>
 <Form.Item name="reason" label="Reason" rules={[{required:true}]}><Input.TextArea rows={2} maxLength={500} placeholder="Phone not working at pier P4"/></Form.Item><Button type="primary" htmlType="submit" loading={busy}>Mark</Button></Form></Modal>;
}

export function TeamAttendance(){
 const {entity,project}=useCtx(),nav=useNavigate(),[date,setDate]=useState(TODAY()),[search,setSearch]=useState(''),[state,setState]=useState<string>(),[mark,setMark]=useState<any>();
 const qs=qsOf({date,entity:entity?.id,project:project?.id,search}),r=useQuery({queryKey:['attendance-team',qs],queryFn:()=>api(`/attendance/team?${qs}`)}),rows=(r.data?.items??[]).filter((x:any)=>!state||x.status===state||(state==='exceptions'&&x.exceptions?.length));
 const all=r.data?.items??[],n=(s:string)=>all.filter((x:any)=>x.status===s).length;
 return <Space direction="vertical" className="full-width"><PageHeader title="Team attendance" sub="Who is on site today: punches from the site QR (or approved fallback), late / location / missing-punch exceptions, and leave. Supervisors mark staff without a phone — recorded as an exception." crumbs={[CRUMB,{label:'Team attendance'}]}
  actions={<Space wrap><Button onClick={()=>nav('/hr/attendance/register')}>Monthly register</Button><Button onClick={()=>nav('/hr/regularizations')}>Regularisations</Button></Space>}/>{r.error&&<Alert type="error" message={errorText(r.error)}/>}
 <RegisterOverview loading={r.isLoading} metrics={([{label:'Present / on shift',value:n('present')+n('pending')+n('half_day'),hint:`${n('half_day')} half day`},{label:'Absent / not marked',value:n('absent')+n('not_marked'),tone:'amber'},{label:'On leave',value:n('leave')},{label:'With exceptions',value:all.filter((x:any)=>x.exceptions?.length).length,tone:'amber'}] as any)}/>
 <Card className="card register-card"><Space wrap className="register-filters" style={{marginBottom:12}}><Input type="date" aria-label="Date" value={date} max={TODAY()} onChange={e=>setDate(e.target.value||TODAY())} style={{width:170}}/>
  <Input.Search allowClear placeholder="Search employee" onSearch={setSearch} style={{width:240}}/><Select allowClear placeholder="Any state" value={state} onChange={setState} style={{width:200}} options={[...['present','pending','half_day','absent','not_marked','leave','missing_punch','holiday','weekly_off'].map(v=>({value:v,label:v==='pending'?'On shift':label(v)})),{value:'exceptions',label:'With exceptions'}]}/>
  <Button icon={<ReloadOutlined/>} onClick={()=>r.refetch()} loading={r.isFetching}/></Space>
 <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey={(x:any)=>x.employee.id} dataSource={rows} loading={r.isLoading} scroll={{x:1100}} columns={[{title:'Employee',render:(_:any,x:any)=><EmpCell e={x.employee}/>},
  {title:'Project / site',render:(_:any,x:any)=>x.project?`${x.project.code}${x.site?` · ${x.site.code}`:''}`:'Head office'},{title:'State',render:(_:any,x:any)=><Space size={4} wrap>{dayTag(x.status)}{x.holiday&&<Tag>{x.holiday}</Tag>}{x.leaveCode&&<Tag color="blue">{x.leaveCode}</Tag>}</Space>},
  {title:'In',dataIndex:'firstIn',render:tm},{title:'Out',dataIndex:'lastOut',render:tm},{title:'Worked',dataIndex:'workedMinutes',render:hrs},{title:'Exceptions',dataIndex:'exceptions',render:excTags},
  {title:'',render:(_:any,x:any)=><Space>{x.id&&<Link to={`/hr/attendance/${x.id}`}>Open</Link>}{x.canMark&&<Button size="small" onClick={()=>setMark(x.employee)}>Mark</Button>}</Space>}]}/></Card>
 {mark&&<MarkModal emp={mark} date={date} onClose={()=>setMark(undefined)}/>}</Space>;
}

export function AttendanceDay(){
 const {id}=useParams(),nav=useNavigate(),[mark,setMark]=useState(false),r=useQuery({queryKey:['attendance-day',id],queryFn:()=>api(`/attendance/${id}`)}),d=r.data;useRecordContext(id,d?.project?.id);
 if(!d)return <Loading r={r} what="attendance day"/>;
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.employee.code} · ${day(d.date)}`} sub={`${d.employee.name} · ${d.project?`${d.project.code}${d.site?` · ${d.site.code}`:''}`:'Head office'}${d.shift?` · ${d.shift.name} ${d.shift.start}–${d.shift.end}`:''}`} crumbs={[CRUMB,{label:'Attendance',to:'/hr/attendance'},{label:day(d.date)}]}
  actions={<Space wrap>{!d.frozen&&<Button onClick={()=>nav(`/hr/regularizations/new?date=${dayjs(d.date).format('YYYY-MM-DD')}&employee=${d.employee.id}`)}>Regularise</Button>}{d.extraMinutes>0&&!d.frozen&&<Button onClick={()=>nav(`/hr/overtime/new?date=${dayjs(d.date).format('YYYY-MM-DD')}&employee=${d.employee.id}`)}>Claim OT / comp-off</Button>}{d.canMark&&<Button onClick={()=>setMark(true)}>Mark attendance</Button>}</Space>}/>
 {d.frozen&&<Alert type="info" showIcon icon={<LockOutlined/>} message="This month is frozen — changes go through payroll adjustment."/>}
 <Card className="card"><Descriptions bordered size="small" column={{xs:1,md:3}} items={[{label:'State',children:<Space>{dayTag(d.status)}{codeTag(d.code)}</Space>},{label:'First in',children:dt(d.firstIn)},{label:'Last out',children:dt(d.lastOut)},
  {label:'Worked',children:hrs(d.workedMinutes)},{label:'Late',children:d.lateMinutes?`${d.lateMinutes} min`:'—'},{label:'Early out',children:d.earlyMinutes?`${d.earlyMinutes} min`:'—'},
  {label:'Beyond shift (OT-eligible)',children:hrs(d.extraMinutes)},{label:'Leave',children:Number(d.leaveUnits)?`${d.leaveCode} · ${d.leaveUnits} day`:'—'},{label:'Holiday',children:d.holiday||'—'},{label:'Exceptions',span:3,children:excTags(d.exceptions)}]}/></Card>
 <Card className="card" title="Punches"><Table rowKey="id" size="small" pagination={false} scroll={{x:900}} dataSource={d.punches} locale={{emptyText:<Empty description="No punches"/>}} columns={punchCols}/></Card>
 {(d.regularizations.length>0||d.overtime.length>0)&&<Card className="card" title="Linked records"><Space wrap>{d.regularizations.map((x:any)=><Link key={x.id} to={`/hr/regularizations/${x.id}`}><Tag>{x.documentNo} · {REG[x.kind]} · {label(x.status)}</Tag></Link>)}
  {d.overtime.map((x:any)=><Link key={x.id} to={`/hr/overtime/${x.id}`}><Tag>{x.documentNo} · OT · {label(x.status)}</Tag></Link>)}</Space></Card>}
 {mark&&<MarkModal emp={d.employee} date={dayjs(d.date).format('YYYY-MM-DD')} onClose={()=>setMark(false)}/>}</Space>;
}

// ---- HR-10 monthly register + freeze -----------------------------------------------------------------------------------------
export function AttendanceRegister(){
 const {entity,project}=useCtx(),nav=useNavigate(),{message}=App.useApp(),exp=useExport(),[month,setMonth]=useState(dayjs().subtract(dayjs().date()<6?1:0,'month').format('YYYY-MM')),[busy,setBusy]=useState(false);
 const qs=qsOf({month,entity:entity?.id,project:project?.id}),r=useQuery({queryKey:['attendance-register',qs],queryFn:()=>api(`/attendance/register?${qs}`)}),d=r.data;
 const over=dayjs(`${month}-01`).endOf('month').isBefore(dayjs(),'day');
 const freeze=async()=>{setBusy(true);try{const p=await api('/attendance-periods',{method:'POST',body:{entityId:entity?.id,month},idempotencyKey:newKey()});nav(`/hr/attendance-periods/${p.id}`);}catch(e){message.error(errorText(e));}finally{setBusy(false);}};
 const cols=useMemo(()=>[{title:'Employee',fixed:'left' as const,width:210,render:(_:any,x:any)=><EmpCell e={x.employee}/>},{title:'Project',dataIndex:'project',width:80},
  ...(d?.dates??[]).map((dd:string,i:number)=>({title:<span className={[5,6].includes((dayjs(dd).day()+6)%7)?'muted':''}>{dayjs(dd).format('D')}<br/><small>{dayjs(dd).format('dd')}</small></span>,width:46,align:'center' as const,
   render:(_:any,x:any)=>{const c=x.codes[i];return c.id?<Link to={`/hr/attendance/${c.id}`}><Tooltip title={c.exceptions?`${c.exceptions} exception(s)`:undefined}><span className={c.exceptions?'att-exc-dot':''}>{codeTag(c.code)}</span></Tooltip></Link>:codeTag(c.code);}})),
  ...[['P','Present'],['A','Absent'],['L','Paid leave'],['LOP','LOP'],['H','Hol.'],['WO','WO']].map(([k,t])=>({title:t,width:64,align:'right' as const,render:(_:any,x:any)=>x.totals[k]})),
  {title:'Extra h',width:70,align:'right' as const,render:(_:any,x:any)=>(x.totals.OT/60).toFixed(1)}],[d]);
 return <Space direction="vertical" className="full-width"><PageHeader title="Monthly attendance register" sub="Employee × day muster with totals. Freezing a month locks punches, regularisations, leave and OT for those dates and hands the summary to payroll." crumbs={[CRUMB,{label:'Attendance',to:'/hr/attendance'},{label:'Register'}]}
  actions={<Space wrap><Button onClick={()=>nav('/hr/attendance-periods')}>Freeze history</Button>{d?.period?<Button type="primary" icon={<LockOutlined/>} onClick={()=>nav(`/hr/attendance-periods/${d.period.id}`)}>{d.period.documentNo} · {label(d.period.status)}</Button>
   :<Tooltip title={!entity?'Choose a company in the context bar':!over?'The month is not over yet':undefined}><Button type="primary" icon={<LockOutlined/>} disabled={!entity||!over} loading={busy} onClick={freeze}>Start freeze</Button></Tooltip>}</Space>}/>
 {r.error&&<Alert type="error" message={errorText(r.error)}/>}
 <Card className="card register-card"><Space wrap style={{marginBottom:12}}><Input type="month" aria-label="Month" value={month} onChange={e=>setMonth(e.target.value||dayjs().format('YYYY-MM'))} style={{width:170}}/>
  <Button icon={<DownloadOutlined/>} onClick={()=>exp(`/attendance/export?${qs}`,`attendance-${month}.csv`)}>Export CSV</Button><Button icon={<ReloadOutlined/>} onClick={()=>r.refetch()} loading={r.isFetching}/></Space>
 <Table rowKey={(x:any)=>x.employee.id} size="small" dataSource={d?.rows??[]} loading={r.isLoading} pagination={{pageSize:50}} scroll={{x:400+(d?.dates?.length??30)*46+450}} columns={cols}/></Card></Space>;
}

export function AttendancePeriods(){
 return <Register title="Attendance freezes" crumb="Attendance freezes" path="/attendance-periods" qkey="attendance-periods" sub="Monthly freeze: unresolved missing punches and pending regularisations / leave / OT block submission; a second HR admin or the payroll checker approves and the month is locked."
  cols={[{title:'Freeze',render:(_:any,x:any)=><DocCell to={`/hr/attendance-periods/${x.id}`} d={x} sub={x.month}/>},{title:'Company',dataIndex:'entity'},{title:'Employees',render:(_:any,x:any)=>x.totals?.employees??'—'},
   {title:'Paid days',render:(_:any,x:any)=>x.totals?.paidDays??'—'},{title:'LOP days',render:(_:any,x:any)=>x.totals?.lopDays??'—'},{title:'OT paid (h)',render:(_:any,x:any)=>x.totals?.otPayHours??'—'},{title:'Locked',dataIndex:'lockedAt',render:dt},{title:'State',dataIndex:'status',render:tag}]}/>;
}

export function AttendancePeriodDetail(){
 const {id}=useParams(),qc=useQueryClient(),{message}=App.useApp(),exp=useExport(),r=useQuery({queryKey:['attendance-period',id],queryFn:()=>api(`/attendance-periods/${id}`)}),d=r.data;useRecordContext(id,undefined,undefined,d?.entityId);
 const [busy,setBusy]=useState(false);
 if(!d)return <Loading r={r} what="attendance freeze"/>;
 const refresh=async()=>{setBusy(true);try{await api(`/attendance-periods/${id}/refresh`,{method:'POST',body:{expectedVersion:d.version}});await qc.invalidateQueries();message.success('Recomputed from attendance');}catch(e){message.error(errorText(e));}finally{setBusy(false);}};
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${d.month}`} sub={`${d.entity} · ${day(d.periodStart)} – ${day(d.periodEnd)}`} crumbs={[CRUMB,{label:'Attendance freezes',to:'/hr/attendance-periods'},{label:d.documentNo}]}
  actions={<Space wrap><Button icon={<DownloadOutlined/>} onClick={()=>exp(`/attendance-periods/${id}/lines-export`,`attendance-freeze-${d.month}.csv`)}>Export summary</Button>{d.canEdit&&<Button icon={<ReloadOutlined/>} loading={busy} onClick={refresh}>Recompute</Button>}
   <Actions path={`/attendance-periods/${id}`} record={d} cfg={{submit:{label:'Submit for freeze'},approve:{label:'Approve & freeze'}}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Draft'},{key:'in_review',label:'Freeze review (locked)'},{key:'approved',label:'Frozen'}]} status={d.status}/>
 {d.blockers?.length>0&&<Alert type="warning" showIcon message={`${d.blockers.length} item(s) must be resolved before the freeze`} description={<ul style={{margin:0,paddingLeft:18}}>{d.blockers.slice(0,15).map((b:string)=><li key={b}>{b}</li>)}</ul>}/>}
 {d.status==='approved'&&<Alert type="success" showIcon icon={<LockOutlined/>} message={`Frozen ${dt(d.lockedAt)} — payroll reads these lines; later corrections need a supplementary payroll adjustment.`}/>}
 <RegisterOverview metrics={([{label:'Employees',value:d.totals?.employees??0},{label:'Paid days',value:d.totals?.paidDays??'0'},{label:'LOP days',value:d.totals?.lopDays??'0',tone:'amber'},{label:'OT paid (h)',value:d.totals?.otPayHours??'0'}] as any)}/>
 <Tabs items={[{key:'l',label:`Summary (${d.lines.length})`,children:<Card className="card"><Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="employeeId" size="small" dataSource={d.lines} scroll={{x:1300}} columns={[{title:'Employee',fixed:'left' as const,render:(_:any,x:any)=><div className="vd-name"><Link to={`/hr/employees/${x.employeeId}`}>{x.code}</Link><b>{x.name}</b></div>},
  {title:'Days',dataIndex:'calendarDays'},{title:'Present',dataIndex:'present'},{title:'Half days',dataIndex:'halfDays'},{title:'Absent',dataIndex:'absent'},{title:'Paid leave',dataIndex:'paidLeave'},{title:'Unpaid',dataIndex:'unpaidLeave'},
  {title:'Hol.',dataIndex:'holidays'},{title:'WO',dataIndex:'weeklyOffs'},{title:'Paid days',dataIndex:'paidDays',render:(v:string)=><b>{v}</b>},{title:'LOP',dataIndex:'lopDays'},{title:'OT paid',dataIndex:'otPayMinutes',render:hrs},
  {title:'Comp-off',dataIndex:'compOffCredited'},{title:'Late',dataIndex:'late'},{title:'Project split (paid days)',render:(_:any,x:any)=>Object.entries(x.projects).map(([k,v])=>`${k}: ${v}`).join(' · ')}]}/></Card>},
  {key:'a',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/></Space>;
}

// ---- HR-10 regularisation ---------------------------------------------------------------------------------------------------
export function Regularizations(){
 const [status,setStatus]=useState<string>(),nav=useNavigate();
 return <Register title="Regularisations" crumb="Regularisations" path="/attendance-regularizations" qkey="attendance-regularizations" sub="Missing out-punch, forgotten check-in, on-duty outside the site and location exceptions — reviewed by the site supervisor; approved corrections rewrite the day, never silently."
  extraQs={{status}} actions={<Button type="primary" icon={<PlusOutlined/>} onClick={()=>nav('/hr/regularizations/new')}>New regularisation</Button>}
  filters={<Select allowClear placeholder="Any state" value={status} onChange={setStatus} options={opt(['draft','in_review','returned','approved','rejected'])} style={{width:180}}/>}
  metrics={(rows)=>[{label:'Awaiting review',value:rows.filter(x=>x.status==='in_review').length,tone:'amber'},{label:'Approved',value:rows.filter(x=>x.status==='approved').length},{label:'Returned / rejected',value:rows.filter(x=>['returned','rejected'].includes(x.status)).length}]}
  cols={[{title:'Request',render:(_:any,x:any)=><DocCell to={`/hr/regularizations/${x.id}`} d={x} sub={REG[x.kind]}/>},{title:'Employee',render:(_:any,x:any)=><EmpCell e={x.employee}/>},{title:'Date',dataIndex:'date',render:day},
   {title:'Times',render:(_:any,x:any)=>`${x.inTime??'—'} → ${x.outTime??'—'}${x.outNextDay?' (+1)':''}`},{title:'Reason',dataIndex:'reason',ellipsis:true},{title:'State',dataIndex:'status',render:tag}]}/>;
}

function StaffPicker({ch,name='employeeId'}:{ch:any;name?:string}){
 const staff=(ch?.staff??[]).filter((e:any)=>e.id!==ch?.me?.id);
 if(!staff.length)return null;
 return <Form.Item name={name} label="Employee" extra={ch?.me?'Leave blank for yourself':'Choose the employee'}><Select allowClear showSearch optionFilterProp="label" placeholder={ch?.me?`${ch.me.code} · ${ch.me.name} (me)`:'Choose'} options={empOptions(staff)}/></Form.Item>;
}

export function RegularizationForm(){
 const {id}=useParams(),[sp]=useSearchParams(),[form]=Form.useForm(),ch=useQuery({queryKey:['reg-choices'],queryFn:()=>api('/attendance-regularizations/choices')});
 const r=useQuery({queryKey:['attendance-regularization',id],queryFn:()=>api(`/attendance-regularizations/${id}`),enabled:!!id});useRecordContext(id,r.data?.projectId,undefined,r.data?.entityId);
 const {save,busy,error}=useSave('/attendance-regularizations','/hr/regularizations',id,r.data?.version),kind=Form.useWatch('kind',form);
 useEffect(()=>{if(r.data)form.setFieldsValue({...r.data,date:dayjs(r.data.date).format('YYYY-MM-DD')});},[r.data,form]);
 const submit=(v:any)=>{const b=nullify({...v,outNextDay:!!v.outNextDay},['employeeId','inTime','outTime']);if(id){delete b.employeeId;delete b.date;}save(b);};
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Edit ${r.data?.documentNo??''}`:'New regularisation'} sub="Saved as a draft; send it to the site supervisor for review." crumbs={[CRUMB,{label:'Regularisations',to:'/hr/regularizations'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={submit} initialValues={{kind:'missing_punch',date:sp.get('date')??TODAY(),employeeId:sp.get('employee')??undefined}}><div className="wo-form-grid">
 {!id&&<StaffPicker ch={ch.data}/>}
 <Form.Item name="date" label="Date" rules={[{required:true}]}><Input type="date" max={TODAY()} disabled={!!id}/></Form.Item>
 <Form.Item name="kind" label="What needs correcting" rules={[{required:true}]}><Select options={Object.entries(REG).map(([value,l])=>({value,label:l}))}/></Form.Item>
 {kind!=='location'&&<Form.Item name="inTime" label="In time" extra={kind==='missing_punch'?'Only if there is no check-in at all':undefined} rules={['forgot_in','on_duty'].includes(kind)?[{required:true}]:[]}><Input type="time"/></Form.Item>}
 {kind!=='location'&&<Form.Item name="outTime" label="Out time" rules={['missing_punch','forgot_in','on_duty'].includes(kind)?[{required:true}]:[]}><Input type="time"/></Form.Item>}
 {kind!=='location'&&<Form.Item name="outNextDay" valuePropName="checked" label=" "><Checkbox>Out time is the next day (night shift)</Checkbox></Form.Item>}</div>
 <Form.Item name="reason" label="Reason" rules={[{required:true}]}><Input.TextArea rows={2} maxLength={500} placeholder="Stayed with the pour team at P4, phone battery died"/></Form.Item>
 <Button type="primary" htmlType="submit" loading={busy}>Save draft</Button></Form></Card></Space>;
}

export function RegularizationDetail(){
 const {id}=useParams(),nav=useNavigate(),r=useQuery({queryKey:['attendance-regularization',id],queryFn:()=>api(`/attendance-regularizations/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 if(!d)return <Loading r={r} what="regularisation"/>;
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${REG[d.kind]}`} sub={`${d.employee.code} · ${d.employee.name} · ${day(d.date)}`} crumbs={[CRUMB,{label:'Regularisations',to:'/hr/regularizations'},{label:d.documentNo}]}
  actions={<Space wrap>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/hr/regularizations/${id}/edit`)}>Edit draft</Button>}<Actions path={`/attendance-regularizations/${id}`} record={d} cfg={{submit:{label:'Send to supervisor'}}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Draft'},{key:'in_review',label:'Supervisor review'},{key:'approved',label:'Applied to attendance'}]} status={d.status}/>
 <Card className="card"><Descriptions bordered size="small" column={{xs:1,md:3}} items={[{label:'Employee',children:<EmpCell e={d.employee}/>},{label:'Date',children:day(d.date)},{label:'Kind',children:REG[d.kind]},
  {label:'In',children:d.inTime??'—'},{label:'Out',children:`${d.outTime??'—'}${d.outNextDay?' (next day)':''}`},{label:'Applied',children:dt(d.approvedAt)},{label:'Reason',span:3,children:d.reason}]}/></Card>
 <Tabs items={[{key:'d',label:'Attendance day',children:d.day?<Card className="card" extra={<Link to={`/hr/attendance/${d.day.id}`}>Open day</Link>}><Space wrap style={{marginBottom:8}}>{dayTag(d.day.status)}<span>Worked {hrs(d.day.workedMinutes)}</span>{excTags(d.day.exceptions)}</Space>
  <Table rowKey="id" size="small" pagination={false} scroll={{x:900}} dataSource={d.day.punches} columns={punchCols}/></Card>:<Empty description="No punches recorded for this date"/>},
  {key:'f',label:'Evidence',children:<RecordAttachments record={d.id} entity={d.entityId} ownerType="hr.regularization" editable={d.canEdit} basePath={`/hr/regularizations/${id}`} backLabel="Back to regularisation" title="Evidence (site photo, gate entry)"/>},
  {key:'a',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/></Space>;
}

// ---- HR-11 leave -----------------------------------------------------------------------------------------------------------
const useLeaveChoices=()=>useQuery({queryKey:['leave-choices'],queryFn:()=>api('/leave-requests/choices')});
const period=(x:any)=>x.leaveType?.hourly?`${day(x.fromDate)} · ${x.hours} h`:x.fromDate===x.toDate?`${day(x.fromDate)}${x.fromSession!=='full'?` (${SESS[x.fromSession]})`:''}`:`${day(x.fromDate)} → ${day(x.toDate)}`;

export function Leaves(){
 const nav=useNavigate(),[sp,setSp]=useSearchParams(),tab=sp.get('tab')??'mine',ch=useLeaveChoices(),[status,setStatus]=useState<string>(),[type,setType]=useState<string>();
 const tabs=<Tabs activeKey={tab} onChange={k=>setSp({tab:k})} items={[{key:'mine',label:'My leaves'},{key:'all',label:'Team / company'}]}/>;
 return <Register key={tab} title={tab==='mine'?'My leaves':'Leave requests'} crumb="Leaves" path="/leave-requests" qkey="leave-requests" tabs={tabs} extraQs={{status,type,mine:tab==='mine'?1:undefined}}
  sub="Working-day / half-day units from the shift calendar and holidays, balance reserved on submission and released on rejection. Overlaps are blocked; insufficient balance follows the leave type's policy — block, excess as LOP, or advance with HR approval. Approved leave updates attendance."
  actions={<Space wrap><Button onClick={()=>nav('/hr/leave-balances')}>Balances</Button><Button type="primary" icon={<PlusOutlined/>} onClick={()=>nav('/hr/leaves/new')}>Apply leave</Button></Space>}
  filters={<><Select allowClear placeholder="Any type" value={type} onChange={setType} style={{width:200}} options={[...new Map((ch.data?.types??[]).map((t:any)=>[t.code,{value:t.code,label:`${t.code} · ${t.name}`}])).values()] as any[]}/>
   <Select allowClear placeholder="Any state" value={status} onChange={setStatus} style={{width:180}} options={opt(['draft','in_review','returned','approved','rejected','withdrawn'])}/></>}
  metrics={(rows)=>[{label:'Awaiting approval',value:rows.filter(x=>x.status==='in_review').length,tone:'amber'},{label:'Approved days',value:rows.filter(x=>x.status==='approved').reduce((a,x)=>a+Number(x.units)+Number(x.lopUnits),0)},
   {label:'LOP days',value:rows.filter(x=>x.status==='approved').reduce((a,x)=>a+Number(x.lopUnits),0),tone:'amber'},{label:'Advance (HR)',value:rows.filter(x=>Number(x.shortfall)>0&&['in_review','approved'].includes(x.status)).length}]}
  cols={[{title:'Request',render:(_:any,x:any)=><DocCell to={`/hr/leaves/${x.id}`} d={x} sub={`${x.leaveType.code} · ${x.leaveType.name}`}/>},{title:'Employee',render:(_:any,x:any)=><EmpCell e={x.employee}/>},{title:'Period',render:(_:any,x:any)=>period(x)},
   {title:'Days',render:(_:any,x:any)=>x.leaveType.hourly?'—':<Space size={4}>{x.units}{Number(x.lopUnits)>0&&<Tag color="volcano">+{x.lopUnits} LOP</Tag>}{Number(x.shortfall)>0&&<Tag color="orange">{x.shortfall} advance</Tag>}</Space>},
   {title:'Reason',dataIndex:'reason',ellipsis:true},{title:'State',dataIndex:'status',render:tag}]}/>;
}

export function LeaveForm(){
 const {id}=useParams(),[form]=Form.useForm(),ch=useLeaveChoices(),c=ch.data;
 const r=useQuery({queryKey:['leave-request',id],queryFn:()=>api(`/leave-requests/${id}`),enabled:!!id});useRecordContext(id,r.data?.projectId,undefined,r.data?.entityId);
 const {save,busy,error}=useSave('/leave-requests','/hr/leaves',id,r.data?.version);
 const v=Form.useWatch([],form),[pv,setPv]=useState<any>(),[pvErr,setPvErr]=useState('');
 const emp=(c?.staff??[]).find((e:any)=>e.id===v?.employeeId),entityId=emp?.entityId??r.data?.entityId??c?.meEntityId;
 const types=(c?.types??[]).filter((t:any)=>t.entityId===entityId&&t.isActive),lt=types.find((t:any)=>t.id===v?.leaveTypeId);
 useEffect(()=>{if(r.data){const d=r.data;form.setFieldsValue({leaveTypeId:d.leaveType.id,fromDate:dayjs(d.fromDate).format('YYYY-MM-DD'),toDate:dayjs(d.toDate).format('YYYY-MM-DD'),fromSession:d.fromSession,toSession:d.toSession,hours:d.hours?Number(d.hours):undefined,reason:d.reason,contact:d.contact});}},[r.data,form]);
 useEffect(()=>{if(!v?.leaveTypeId||!v?.fromDate||!v?.toDate){setPv(undefined);return;}let live=true;const t=setTimeout(()=>{api('/leave-requests/preview',{method:'POST',body:nullify({employeeId:id?undefined:v.employeeId,leaveTypeId:v.leaveTypeId,fromDate:v.fromDate,toDate:v.toDate,fromSession:v.fromSession??'full',toSession:v.toSession??'full',hours:v.hours,excludeId:id},['employeeId','hours'])})
  .then(x=>{if(live){setPv(x);setPvErr('');}}).catch(e=>{if(live){setPv(undefined);setPvErr(errorText(e));}});},350);return()=>{live=false;clearTimeout(t);};},[v?.leaveTypeId,v?.fromDate,v?.toDate,v?.fromSession,v?.toSession,v?.hours,v?.employeeId,id]);
 const multi=v?.fromDate&&v?.toDate&&v.fromDate!==v.toDate;
 const submit=(x:any)=>{const b=nullify({...x,hours:x.hours!=null?String(x.hours):null},['employeeId','hours']);if(!lt?.hourly)delete b.hours;if(id)delete b.employeeId;save(b);};
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Edit ${r.data?.documentNo??''}`:'Apply leave'} sub="The preview shows working days, half days, holidays and the balance outcome before you save." crumbs={[CRUMB,{label:'Leaves',to:'/hr/leaves'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={submit} initialValues={{fromDate:TODAY(),toDate:TODAY(),fromSession:'full',toSession:'full'}}><div className="wo-form-grid">
 {!id&&c?.canApplyForOthers&&<StaffPicker ch={c}/>}
 <Form.Item name="leaveTypeId" label="Leave type" rules={[{required:true}]}><Select options={types.map((t:any)=>({value:t.id,label:`${t.code} · ${t.name}${t.paid?'':' (unpaid)'}`}))} onChange={(x)=>{const t=types.find((y:any)=>y.id===x);if(t?.hourly)form.setFieldValue('toDate',form.getFieldValue('fromDate'));}}/></Form.Item>
 <Form.Item name="fromDate" label="From" rules={[{required:true}]}><Input type="date" onChange={e=>{if(lt?.hourly||!form.getFieldValue('toDate')||form.getFieldValue('toDate')<e.target.value)form.setFieldValue('toDate',e.target.value);}}/></Form.Item>
 {!lt?.hourly&&<Form.Item name="toDate" label="To" rules={[{required:true}]}><Input type="date" min={v?.fromDate}/></Form.Item>}
 {!lt?.hourly&&lt?.halfDayAllowed!==false&&<Form.Item name="fromSession" label={multi?'Starts':'Session'}><Select options={(multi?['full','second_half']:['full','first_half','second_half']).map(s=>({value:s,label:SESS[s]}))}/></Form.Item>}
 {!lt?.hourly&&multi&&lt?.halfDayAllowed!==false&&<Form.Item name="toSession" label="Ends"><Select options={['full','first_half'].map(s=>({value:s,label:SESS[s]}))}/></Form.Item>}
 {lt?.hourly&&<Form.Item name="hours" label="Hours" rules={[{required:true}]} extra={`Up to ${lt.maxHoursPerMonth} h a month`}><InputNumber min={0.5} max={4} step={0.5} className="full-width"/></Form.Item>}
 <Form.Item name="contact" label="Contact while away"><Input maxLength={120} placeholder="Mobile / address"/></Form.Item></div>
 <Form.Item name="reason" label="Reason" rules={[{required:true}]}><Input.TextArea rows={2} maxLength={500}/></Form.Item>
 {pvErr&&<Alert type="error" showIcon message={pvErr} style={{marginBottom:12}}/>}
 {pv&&<Card size="small" className="nested-card" title="Preview" style={{marginBottom:12}}>
  <Space wrap style={{marginBottom:8}}>{!lt?.hourly&&<Tag color="blue">{pv.units} day(s) from balance</Tag>}{Number(pv.lopUnits)>0&&<Tag color="volcano">{pv.lopUnits} day(s) LOP</Tag>}{Number(pv.shortfall)>0&&<Tag color="orange">{pv.shortfall} day(s) advance</Tag>}
   {pv.available!==null&&<Tag>Available {pv.available}</Tag>}{pv.hours&&<Tag color="blue">{pv.hours} h</Tag>}{pv.evidenceRequired&&<Tag color="gold">Attach evidence (e.g. medical certificate) before sending</Tag>}</Space>
  {pv.outcome&&<Alert type={OUTCOME[pv.outcome][0]} showIcon message={OUTCOME[pv.outcome][1]} style={{marginBottom:8}}/>}
  {pv.conflicts.length>0&&<Alert type="error" showIcon message={`Overlaps ${pv.conflicts.map((x:any)=>`${x.documentNo} (${label(x.status)})`).join(', ')}`} style={{marginBottom:8}}/>}
  {!lt?.hourly&&<Table rowKey="date" size="small" pagination={false} dataSource={pv.days} columns={[{title:'Date',dataIndex:'date',render:(x:string)=>dayjs(x).format('ddd, DD MMM')},{title:'Counts',dataIndex:'units',render:(u:string)=>Number(u)?u:<span className="muted">0</span>},{title:'Note',dataIndex:'note'}]}/>}</Card>}
 <Button type="primary" htmlType="submit" loading={busy} disabled={pv?.outcome==='blocked'}>Save draft</Button></Form></Card></Space>;
}

export function LeaveDetail(){
 const {id}=useParams(),nav=useNavigate(),r=useQuery({queryKey:['leave-request',id],queryFn:()=>api(`/leave-requests/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 if(!d)return <Loading r={r} what="leave"/>;
 const hrStage=Number(d.shortfall)>0;
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${d.leaveType.name}`} sub={`${d.employee.code} · ${d.employee.name} · ${period(d)}`} crumbs={[CRUMB,{label:'Leaves',to:'/hr/leaves'},{label:d.documentNo}]}
  actions={<Space wrap>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/hr/leaves/${id}/edit`)}>Edit draft</Button>}<Actions path={`/leave-requests/${id}`} record={d} cfg={{submit:{label:'Send for approval'},withdraw:{danger:true,note:'required',hint:'Withdrawing returns the days to the balance and clears attendance.'}}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Draft'},{key:'in_review',label:hrStage?'Manager → HR approval':'Manager approval'},{key:'approved',label:'Approved'},{key:'withdrawn',label:'Withdrawn'}]} status={d.status}/>
 {Number(d.lopUnits)>0&&<Alert type="warning" showIcon message={`${d.lopUnits} day(s) beyond the balance are booked as leave without pay`}/>}
 {hrStage&&<Alert type="warning" showIcon message={`${d.shortfall} day(s) beyond the balance — advance leave needs HR approval after the manager`}/>}
 <Card className="card"><Descriptions bordered size="small" column={{xs:1,md:3}} items={[{label:'Employee',children:<EmpCell e={d.employee}/>},{label:'Type',children:`${d.leaveType.code} · ${d.leaveType.name}`},{label:'Period',children:period(d)},
  {label:'Days from balance',children:d.leaveType.hourly?'—':d.units},{label:'LOP days',children:d.lopUnits},{label:'Balance now',children:d.balance??'—'},{label:'Contact',children:d.contact||'—'},{label:'Approved',children:dt(d.approvedAt)},{label:'Withdrawn',children:dt(d.withdrawnAt)},{label:'Reason',span:3,children:d.reason}]}/></Card>
 <Tabs items={[{key:'d',label:'Days',children:<Card className="card"><Table rowKey="date" size="small" pagination={false} dataSource={d.days} columns={[{title:'Date',dataIndex:'date',render:(x:string)=>dayjs(x).format('ddd, DD MMM YYYY')},{title:'Counts',dataIndex:'units'},{title:'Paid',dataIndex:'paid',render:(p:string,x:any)=>Number(x.units)?(Number(p)>=Number(x.units)?<Tag color="green">Paid</Tag>:<Tag color="volcano">LOP</Tag>):'—'},{title:'Note',dataIndex:'note'}]}/></Card>},
  {key:'f',label:'Evidence',children:<RecordAttachments record={d.id} entity={d.entityId} ownerType="hr.leaverequest" editable={d.canEdit} basePath={`/hr/leaves/${id}`} backLabel="Back to leave" title="Supporting evidence"/>},
  {key:'a',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/></Space>;
}

export function LeaveBalances(){
 const [sp,setSp]=useSearchParams(),emp=sp.get('employee')??undefined,qc=useQueryClient(),{message}=App.useApp(),ch=useLeaveChoices(),[adj,setAdj]=useState(false),[busy,setBusy]=useState(false),[err,setErr]=useState('');
 const r=useQuery({queryKey:['leave-balances',emp],queryFn:()=>api(`/leave-balances${emp?`?employee=${emp}`:''}`)}),d=r.data;
 const run=async(v:any)=>{setBusy(true);setErr('');try{await api('/leave-balances/adjust',{method:'POST',body:{...v,units:String(v.units),employeeId:d.employee.id}});await qc.invalidateQueries({queryKey:['leave-balances']});message.success('Balance adjusted');setAdj(false);}catch(e){setErr(errorText(e));}finally{setBusy(false);}};
 return <Space direction="vertical" className="full-width"><PageHeader title="Leave balances" sub="Balances are a ledger — entitlement, carry forward, comp-off credits, reservations, consumption and lapses are all separate dated entries." crumbs={[CRUMB,{label:'Leaves',to:'/hr/leaves'},{label:'Balances'}]}
  actions={<Space wrap>{(ch.data?.staff??[]).length>0&&<Select allowClear showSearch optionFilterProp="label" placeholder="My balances" style={{width:300}} value={emp} onChange={(x)=>setSp(x?{employee:x}:{})} options={empOptions(ch.data.staff)}/>}{d?.canAdjust&&<Button onClick={()=>setAdj(true)}>Adjust / opening balance</Button>}</Space>}/>
 {r.error&&<Alert type="error" message={errorText(r.error)}/>}
 {d&&<><Card className="card" title={`${d.employee.code} · ${d.employee.name}`}><Table rowKey="code" size="small" pagination={false} dataSource={d.balances} columns={[{title:'Type',render:(_:any,b:any)=><div className="vd-name"><b>{b.code}</b><small>{b.name}{b.paid?'':' · unpaid'}</small></div>},
  {title:'Credited',dataIndex:'credited',render:(v:string,b:any)=>b.tracksBalance?v:'—'},{title:'Used',dataIndex:'used',render:(v:string,b:any)=>b.tracksBalance?v:'—'},{title:'Reserved (pending)',dataIndex:'reserved',render:(v:string,b:any)=>b.tracksBalance?v:'—'},
  {title:'Lapsed',dataIndex:'lapsed',render:(v:string,b:any)=>b.tracksBalance?v:'—'},{title:'Available',dataIndex:'available',render:(v:string|null)=>v===null?<span className="muted">No balance</span>:<b style={{color:Number(v)<0?'#DC3545':undefined}}>{v}</b>},
  {title:'Next expiry',dataIndex:'nextExpiry',render:(v:any)=>v?<Tag color="gold">{day(v)}</Tag>:'—'}]}/></Card>
 <Card className="card" title="Ledger"><Table rowKey="id" size="small" dataSource={d.ledger} pagination={{pageSize:20}} columns={[{title:'Date',dataIndex:'onDate',render:day},{title:'Type',dataIndex:'type'},{title:'Entry',dataIndex:'kind',render:label},{title:'Units',dataIndex:'units',render:(v:string)=><span style={{color:Number(v)<0?'#DC3545':'#367A3F'}}>{Number(v)>0?'+':''}{v}</span>},{title:'Expires',dataIndex:'expiresOn',render:day},{title:'Source',dataIndex:'source'},{title:'Note',dataIndex:'note'}]}/></Card></>}
 {adj&&d&&<Modal open title="Adjust leave balance" onCancel={()=>setAdj(false)} footer={null} destroyOnHidden>{err&&<Alert type="error" showIcon message={err} style={{marginBottom:12}}/>}
  <Form layout="vertical" onFinish={run} initialValues={{kind:'adjust'}}><Form.Item name="leaveTypeId" label="Leave type" rules={[{required:true}]}><Select options={d.balances.filter((b:any)=>b.tracksBalance).map((b:any)=>({value:b.leaveTypeId,label:`${b.code} · ${b.name}`}))}/></Form.Item>
  <Form.Item name="kind" label="Entry"><Radio.Group options={[{value:'adjust',label:'Adjustment'},{value:'opening',label:'Opening balance (migration)'}]}/></Form.Item>
  <Form.Item name="units" label="Units (+ add / − deduct)" rules={[{required:true}]}><InputNumber step={0.5} className="full-width"/></Form.Item><Form.Item name="reason" label="Reason / authority" rules={[{required:true}]}><Input maxLength={300}/></Form.Item>
  <Button type="primary" htmlType="submit" loading={busy}>Post entry</Button></Form></Modal>}</Space>;
}

// ---- HR-13 overtime / comp-off ------------------------------------------------------------------------------------------------
export function Overtime(){
 const nav=useNavigate(),[status,setStatus]=useState<string>(),[comp,setComp]=useState<string>();
 return <Register title="Comp off & overtime" crumb="Comp off & OT" path="/overtime-claims" qkey="overtime-claims" extraQs={{status,compensation:comp}} sub="Overtime is checked against attendance (time beyond the shift, or all time on a holiday). Supervisor then HR approve; paid OT goes to payroll at the policy rate, comp-off is credited to the leave ledger with an expiry. One hour cannot be both paid and credited."
  actions={<Button type="primary" icon={<PlusOutlined/>} onClick={()=>nav('/hr/overtime/new')}>New claim</Button>}
  filters={<><Select allowClear placeholder="Any compensation" value={comp} onChange={setComp} style={{width:200}} options={Object.entries(COMP).map(([value,l])=>({value,label:l}))}/><Select allowClear placeholder="Any state" value={status} onChange={setStatus} style={{width:180}} options={opt(['draft','in_review','returned','approved','rejected'])}/></>}
  metrics={(rows)=>[{label:'Awaiting approval',value:rows.filter(x=>x.status==='in_review').length,tone:'amber'},{label:'Paid OT approved (h)',value:(rows.filter(x=>x.status==='approved').reduce((a,x)=>a+x.payMinutes,0)/60).toFixed(1)},
   {label:'Comp-off credited (days)',value:rows.filter(x=>x.status==='approved').reduce((a,x)=>a+Number(x.creditUnits),0)}]}
  cols={[{title:'Claim',render:(_:any,x:any)=><DocCell to={`/hr/overtime/${x.id}`} d={x} sub={COMP[x.compensation]}/>},{title:'Employee',render:(_:any,x:any)=><EmpCell e={x.employee}/>},{title:'Work date',dataIndex:'workDate',render:day},
   {title:'Eligible',dataIndex:'eligibleMinutes',render:hrs},{title:'Paid',dataIndex:'payMinutes',render:(v:number,x:any)=>v?`${hrs(v)} @ ${x.rateMultiplier}×`:'—'},{title:'Comp-off',render:(_:any,x:any)=>Number(x.creditUnits)?`${x.creditUnits} day · till ${day(x.creditExpires)}`:'—'},
   {title:'Work done',dataIndex:'workDone',ellipsis:true},{title:'State',dataIndex:'status',render:tag}]}/>;
}

export function OvertimeForm(){
 const {id}=useParams(),[sp]=useSearchParams(),[form]=Form.useForm(),ch=useQuery({queryKey:['ot-choices'],queryFn:()=>api('/overtime-claims/choices')});
 const r=useQuery({queryKey:['overtime-claim',id],queryFn:()=>api(`/overtime-claims/${id}`),enabled:!!id});useRecordContext(id,r.data?.projectId,undefined,r.data?.entityId);
 const {save,busy,error}=useSave('/overtime-claims','/hr/overtime',id,r.data?.version);
 const emp=Form.useWatch('employeeId',form),wd=Form.useWatch('workDate',form),comp=Form.useWatch('compensation',form),pay=Form.useWatch('payMinutes',form)??0,credit=Form.useWatch('creditMinutes',form)??0;
 const who=id?r.data?.employee?.id:emp;
 const el=useQuery({queryKey:['ot-eligible',who,wd],queryFn:()=>api(`/overtime-claims/eligible?${qsOf({employee:who,date:wd})}`),enabled:!!wd});
 const e=el.data,pol=e?.policy,eligible=e?.eligibleMinutes??0;
 useEffect(()=>{if(r.data)form.setFieldsValue({...r.data,workDate:dayjs(r.data.workDate).format('YYYY-MM-DD')});},[r.data,form]);
 useEffect(()=>{if(!id&&e&&!form.isFieldTouched('payMinutes')&&!form.isFieldTouched('creditMinutes')){const c=form.getFieldValue('compensation');form.setFieldsValue(c==='comp_off'?{creditMinutes:eligible,payMinutes:0}:c==='pay'?{payMinutes:Math.min(eligible,pol?.otDailyCapMinutes??eligible),creditMinutes:0}:{});}},[e,id]);
 const over=pol&&!pol.allowPayAndCredit&&pay+credit>eligible;
 const units=pol&&credit?(credit>=pol.compOffFullDayMinutes?1:credit>=pol.compOffHalfDayMinutes?0.5:0):0;
 const submit=(v:any)=>{const b=nullify({...v},['employeeId']);if(id){delete b.employeeId;delete b.workDate;}if(b.compensation==='pay')b.creditMinutes=0;if(b.compensation==='comp_off')b.payMinutes=0;save(b);};
 return <Space direction="vertical" className="full-width"><PageHeader title={id?`Edit ${r.data?.documentNo??''}`:'Overtime / comp-off claim'} sub="Pick the date — the eligible time comes from attendance. Choose paid OT, comp-off or a split." crumbs={[CRUMB,{label:'Comp off & OT',to:'/hr/overtime'}]}/>{error&&<Alert type="error" showIcon message={error}/>}
 <Card className="card"><Form form={form} layout="vertical" onFinish={submit} initialValues={{workDate:sp.get('date')??dayjs().subtract(1,'day').format('YYYY-MM-DD'),employeeId:sp.get('employee')??undefined,compensation:'pay',payMinutes:0,creditMinutes:0}}><div className="wo-form-grid">
 {!id&&<StaffPicker ch={ch.data}/>}
 <Form.Item name="workDate" label="Work date" rules={[{required:true}]}><Input type="date" max={TODAY()} disabled={!!id}/></Form.Item>
 <Form.Item name="compensation" label="Compensation" rules={[{required:true}]}><Select options={Object.entries(COMP).map(([value,l])=>({value,label:l}))}/></Form.Item>
 {comp!=='comp_off'&&<Form.Item name="payMinutes" label="Paid OT (minutes)" extra={pol?`Cap ${pol.otDailyCapMinutes/60} h/day · ${pol.otMonthlyCapMinutes/60} h/month · paid at ${pol.otRateMultiplier}×`:undefined}><InputNumber min={0} max={1440} step={30} className="full-width"/></Form.Item>}
 {comp!=='pay'&&<Form.Item name="creditMinutes" label="Comp-off (minutes)" extra={pol?`${pol.compOffHalfDayMinutes/60} h = half day · ${pol.compOffFullDayMinutes/60} h = full day · expires in ${pol.compOffExpiryDays} days`:undefined}><InputNumber min={0} max={1440} step={30} className="full-width"/></Form.Item>}</div>
 {wd&&<Alert style={{marginBottom:12}} showIcon type={e?.claimed&&!id?'error':eligible?'info':'warning'} message={e?.claimed&&!id?`Already claimed in ${e.claimed}`:eligible?`Attendance shows ${hrs(eligible)} beyond the shift on ${day(wd)}${e?.day?` (${label(e.day.status)}, worked ${hrs(e.day.workedMinutes)})`:''}`:`No time beyond the shift in attendance on ${day(wd)}`}
  description={<Space wrap>{units>0&&<Tag color="blue">Comp-off {units} day</Tag>}{over&&<Tag color="red">Paid + comp-off exceeds eligible time — one hour cannot be both</Tag>}</Space>}/>}
 <Form.Item name="workDone" label="Work done" rules={[{required:true}]}><Input.TextArea rows={2} maxLength={500} placeholder="Deck slab pour P4–P5 continued till 9 pm"/></Form.Item>
 <Button type="primary" htmlType="submit" loading={busy} disabled={!!over}>Save draft</Button></Form></Card></Space>;
}

export function OvertimeDetail(){
 const {id}=useParams(),nav=useNavigate(),r=useQuery({queryKey:['overtime-claim',id],queryFn:()=>api(`/overtime-claims/${id}`)}),d=r.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 if(!d)return <Loading r={r} what="claim"/>;
 return <Space direction="vertical" className="full-width"><PageHeader title={`${d.documentNo} · ${COMP[d.compensation]}`} sub={`${d.employee.code} · ${d.employee.name} · ${day(d.workDate)}`} crumbs={[CRUMB,{label:'Comp off & OT',to:'/hr/overtime'},{label:d.documentNo}]}
  actions={<Space wrap>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/hr/overtime/${id}/edit`)}>Edit draft</Button>}<Actions path={`/overtime-claims/${id}`} record={d} cfg={{submit:{label:'Send to supervisor'}}}/></Space>}/>
 <DocSteps steps={[{key:'draft',label:'Draft'},{key:'in_review',label:'Supervisor → HR'},{key:'approved',label:'Approved'}]} status={d.status}/>
 <Card className="card"><Descriptions bordered size="small" column={{xs:1,md:3}} items={[{label:'Employee',children:<EmpCell e={d.employee}/>},{label:'Work date',children:day(d.workDate)},{label:'Eligible (attendance)',children:hrs(d.eligibleMinutes)},
  {label:'Paid OT',children:d.payMinutes?`${hrs(d.payMinutes)} at ${d.rateMultiplier}×`:'—'},{label:'Comp-off',children:Number(d.creditUnits)?`${d.creditUnits} day (${hrs(d.creditMinutes)})`:'—'},{label:'Comp-off expires',children:day(d.creditExpires)},
  {label:'Approved',children:dt(d.approvedAt)},{label:'Work done',span:2,children:d.workDone}]}/></Card>
 <Tabs items={[{key:'d',label:'Attendance',children:<Card className="card" extra={<Link to={`/hr/attendance/${d.day.id}`}>Open day</Link>}><Space wrap style={{marginBottom:8}}>{dayTag(d.day.status)}<span>Worked {hrs(d.day.workedMinutes)} · beyond shift {hrs(d.day.extraMinutes)}</span>{excTags(d.day.exceptions)}</Space>
  <Table rowKey="id" size="small" pagination={false} scroll={{x:900}} dataSource={d.day.punches} columns={punchCols}/></Card>},
  {key:'f',label:'Evidence',children:<RecordAttachments record={d.id} entity={d.entityId} ownerType="hr.overtimeclaim" editable={d.canEdit} basePath={`/hr/overtime/${id}`} backLabel="Back to claim" title="Evidence (pour card, site diary)"/>},
  {key:'a',label:'Approval trail',children:<Card className="card"><ApprovalHistory items={d.approvals}/></Card>}]}/></Space>;
}

// ---- setup -------------------------------------------------------------------------------------------------------------------
export function TimeSetup(){
 const {entity}=useCtx(),qc=useQueryClient(),{message}=App.useApp(),[sp,setSp]=useSearchParams(),tab=sp.get('tab')??'shifts',[year,setYear]=useState(dayjs().year()),[modal,setModal]=useState<{kind:string;row?:any}>(),[busy,setBusy]=useState(false),[err,setErr]=useState('');
 const r=useQuery({queryKey:['hr-time-setup',entity?.id,year],queryFn:()=>api(`/hr-time-setup?${qsOf({entity:entity?.id,year})}`)}),d=r.data,can=!!d?.canManage;
 const staff=useQuery({queryKey:['employee-choices'],queryFn:()=>api('/employees/choices'),enabled:can});
 const post=async(path:string,body:any,msg:string)=>{setBusy(true);setErr('');try{await api(`/hr-time-setup/${path}`,{method:'POST',body:{entityId:d.entityId,...body}});await qc.invalidateQueries({queryKey:['hr-time-setup']});message.success(msg);setModal(undefined);}catch(e){setErr(errorText(e));}finally{setBusy(false);}};
 const [pform]=Form.useForm();
 useEffect(()=>{if(d?.policy)pform.setFieldsValue(d.policy);},[d?.policy,pform]);
 if(!d)return <Loading r={r} what="time settings"/>;
 const shiftOpts=d.shifts.filter((s:any)=>s.isActive).map((s:any)=>({value:s.id,label:`${s.code} · ${s.name} (${s.start}–${s.end})`}));
 return <Space direction="vertical" className="full-width"><PageHeader title="Shifts, holidays & leave policy" sub={`${d.entities.find((e:any)=>e.id===d.entityId)?.name??''} — HR maintains these; employees and supervisors can view them.`} crumbs={[CRUMB,{label:'Time setup'}]}/>
 {!can&&<Alert type="info" showIcon message="Read only — only HR can change time settings."/>}
 <Tabs activeKey={tab} onChange={k=>setSp({tab:k})} items={[
  {key:'shifts',label:'Shifts',children:<Card className="card" extra={can&&<Space><Button onClick={()=>setModal({kind:'assign'})}>Assign shift</Button><Button type="primary" icon={<PlusOutlined/>} onClick={()=>setModal({kind:'shift'})}>New shift</Button></Space>}>
   <Table rowKey="id" size="small" pagination={false} dataSource={d.shifts} columns={[{title:'Shift',render:(_:any,s:any)=><div className="vd-name"><b>{s.code}</b><small>{s.name}</small></div>},{title:'Timing',render:(_:any,s:any)=><Space>{s.start}–{s.end}{s.overnight&&<Tag color="purple">Overnight</Tag>}</Space>},
    {title:'Grace',dataIndex:'graceMinutes',render:(v:number)=>`${v} min`},{title:'Half / full day',render:(_:any,s:any)=>`${hrs(s.halfDayMinutes)} / ${hrs(s.fullDayMinutes)}`},{title:'OT after',dataIndex:'otAfterMinutes',render:(v:number)=>`${v} min`},
    {title:'Weekly off',render:(_:any,s:any)=>s.weeklyOff.map((w:number)=>WEEK[w]).join(', ')||'—'},{title:'',render:(_:any,s:any)=><Space>{s.isDefault&&<Tag color="blue">Default</Tag>}{!s.isActive&&<Tag>Inactive</Tag>}{can&&<Button size="small" onClick={()=>setModal({kind:'shift',row:s})}>Edit</Button>}</Space>}]}/></Card>},
  {key:'holidays',label:'Holidays',children:<Card className="card" extra={<Space><InputNumber value={year} min={2020} max={2100} onChange={v=>setYear(Number(v)||dayjs().year())}/>{can&&<Button type="primary" icon={<PlusOutlined/>} onClick={()=>setModal({kind:'holiday'})}>Add holiday</Button>}</Space>}>
   <Table rowKey="id" size="small" pagination={false} dataSource={d.holidays} locale={{emptyText:<Empty description="No holidays"/>}} columns={[{title:'Date',dataIndex:'date',render:(x:string)=>dayjs(x).format('ddd, DD MMM YYYY')},{title:'Holiday',dataIndex:'name'},{title:'Kind',dataIndex:'kind',render:(k:string)=><Tag color={k==='national'?'blue':undefined}>{label(k)}</Tag>},
    {title:'Applies to',render:(_:any,h:any)=>h.project?`${h.project.code} only`:'Whole company'},{title:'',render:(_:any,h:any)=>can&&h.kind!=='national'&&<Button size="small" danger onClick={()=>Modal.confirm({title:`Remove ${h.name}?`,onOk:()=>post('holiday-delete',{id:h.id},'Holiday removed')})}>Remove</Button>}]}/></Card>},
  {key:'policy',label:'Attendance & OT policy',children:<Card className="card"><Form form={pform} layout="vertical" disabled={!can} onFinish={(v)=>post('policy',{...v,otRateMultiplier:String(v.otRateMultiplier),expectedVersion:d.policy.version},'Policy saved')}>{err&&tab==='policy'&&<Alert type="error" showIcon message={err} style={{marginBottom:12}}/>}<div className="wo-form-grid">
   <Form.Item name="geofenceMode" label="Location outside site / denied"><Select options={[{value:'flag',label:'Record as exception (supervisor reviews)'},{value:'block',label:'Refuse the punch'}]}/></Form.Item>
   <Form.Item name="webPunchAllowed" label="Punch without scanning the site QR" valuePropName="checked"><Switch/></Form.Item>
   <Form.Item name="staleOpenHours" label="Open punch becomes 'missing out' after (h)"><InputNumber min={8} max={36} className="full-width"/></Form.Item>
   <Form.Item name="otDailyCapMinutes" label="Paid OT cap per day (min)"><InputNumber min={0} max={720} step={30} className="full-width"/></Form.Item>
   <Form.Item name="otMonthlyCapMinutes" label="Paid OT cap per month (min)"><InputNumber min={0} max={9000} step={60} className="full-width"/></Form.Item>
   <Form.Item name="otRateMultiplier" label="OT rate (× ordinary wage)" extra="Factories Act s.59 / BOCW s.29: twice the ordinary rate"><InputNumber min={1} max={3} step={0.25} className="full-width"/></Form.Item>
   <Form.Item name="compOffExpiryDays" label="Comp-off expires after (days)"><InputNumber min={7} max={365} className="full-width"/></Form.Item>
   <Form.Item name="compOffHalfDayMinutes" label="Comp-off half day needs (min)"><InputNumber min={60} max={720} step={30} className="full-width"/></Form.Item>
   <Form.Item name="compOffFullDayMinutes" label="Comp-off full day needs (min)"><InputNumber min={120} max={960} step={30} className="full-width"/></Form.Item>
   <Form.Item name="allowPayAndCredit" label="Allow the same hour to be paid AND credited" valuePropName="checked" extra="Off by default (SRS HR-13)"><Switch/></Form.Item></div>
   {can&&<Button type="primary" htmlType="submit" loading={busy}>Save policy</Button>}</Form></Card>},
  {key:'leave',label:'Leave types',children:<Card className="card" extra={can&&<Button type="primary" icon={<PlusOutlined/>} onClick={()=>setModal({kind:'leave'})}>New leave type</Button>}>
   <Table rowKey="id" size="small" pagination={false} scroll={{x:1000}} dataSource={d.leaveTypes} columns={[{title:'Type',render:(_:any,t:any)=><div className="vd-name"><b>{t.code}</b><small>{t.name}</small></div>},{title:'Paid',dataIndex:'paid',render:(v:boolean)=>v?'Yes':'No'},
    {title:'Entitlement',render:(_:any,t:any)=>!t.tracksBalance?(t.hourly?`${t.maxHoursPerMonth} h / month`:'No balance'):t.isCompOff?'Earned from OT':`${t.annualQuota} / yr · ${label(t.accrual)}`},{title:'Carry fwd',dataIndex:'carryForwardMax'},
    {title:'Rules',render:(_:any,t:any)=><Space size={4} wrap>{t.halfDayAllowed&&<Tag>Half day</Tag>}{t.countHolidays&&<Tag>Sandwich</Tag>}{t.evidenceAfterDays&&<Tag>Evidence &gt; {t.evidenceAfterDays} d</Tag>}{t.maxConsecutiveDays&&<Tag>Max {t.maxConsecutiveDays} d</Tag>}{t.gender&&<Tag>{label(t.gender)}</Tag>}{t.minServiceDays>0&&<Tag>{t.minServiceDays} d service</Tag>}</Space>},
    {title:'If balance is short',dataIndex:'insufficient',render:(v:string,t:any)=>t.tracksBalance?{block:'Block',lop:'Excess as LOP',hr:'Advance with HR approval'}[v]:'—'},{title:'',render:(_:any,t:any)=><Space>{!t.isActive&&<Tag>Inactive</Tag>}{can&&<Button size="small" onClick={()=>setModal({kind:'leave',row:t})}>Edit</Button>}</Space>}]}/></Card>}]}/>
 {modal?.kind==='shift'&&<Modal open title={modal.row?`Edit ${modal.row.code}`:'New shift'} onCancel={()=>setModal(undefined)} footer={null} destroyOnHidden width={640}>{err&&<Alert type="error" showIcon message={err} style={{marginBottom:12}}/>}
  <Form layout="vertical" initialValues={modal.row??{graceMinutes:10,halfDayMinutes:240,fullDayMinutes:480,otAfterMinutes:30,weeklyOff:[6],isActive:true,start:'09:00',end:'18:00'}} onFinish={(v)=>post('shift',{...v,id:modal.row?.id},'Shift saved')}><div className="wo-form-grid">
  <Form.Item name="code" label="Code" rules={[{required:true}]}><Input maxLength={20} style={{textTransform:'uppercase'}}/></Form.Item><Form.Item name="name" label="Name" rules={[{required:true}]}><Input maxLength={80}/></Form.Item>
  <Form.Item name="start" label="Start" rules={[{required:true}]}><Input type="time"/></Form.Item><Form.Item name="end" label="End (earlier = overnight)" rules={[{required:true}]}><Input type="time"/></Form.Item>
  <Form.Item name="graceMinutes" label="Late grace (min)"><InputNumber min={0} max={120} className="full-width"/></Form.Item><Form.Item name="otAfterMinutes" label="OT counts after (min)"><InputNumber min={0} max={240} className="full-width"/></Form.Item>
  <Form.Item name="halfDayMinutes" label="Half day (min)"><InputNumber min={60} max={720} className="full-width"/></Form.Item><Form.Item name="fullDayMinutes" label="Full day (min)"><InputNumber min={120} max={960} className="full-width"/></Form.Item>
  <Form.Item name="weeklyOff" label="Weekly off"><Select mode="multiple" maxCount={3} options={WEEK.map((w,i)=>({value:i,label:w}))}/></Form.Item>
  <Form.Item name="isDefault" label="Company default" valuePropName="checked"><Switch/></Form.Item><Form.Item name="isActive" label="Active" valuePropName="checked"><Switch/></Form.Item></div>
  <Button type="primary" htmlType="submit" loading={busy}>Save</Button></Form></Modal>}
 {modal?.kind==='assign'&&<Modal open title="Assign shift" onCancel={()=>setModal(undefined)} footer={null} destroyOnHidden>{err&&<Alert type="error" showIcon message={err} style={{marginBottom:12}}/>}
  <Form layout="vertical" initialValues={{validFrom:TODAY()}} onFinish={async(v)=>{setBusy(true);setErr('');try{const x=await api('/hr-time-setup/assign-shift',{method:'POST',body:v});message.success(`Shift assigned to ${x.assigned} employee(s)`);setModal(undefined);}catch(e){setErr(errorText(e));}finally{setBusy(false);}}}>
  <Form.Item name="employeeIds" label="Employees" rules={[{required:true}]}><Select mode="multiple" showSearch optionFilterProp="label" options={empOptions((staff.data?.supervisors??[]).filter((e:any)=>e.entityId===d.entityId))}/></Form.Item>
  <Form.Item name="shiftId" label="Shift" rules={[{required:true}]}><Select options={shiftOpts}/></Form.Item><Form.Item name="validFrom" label="From" rules={[{required:true}]} extra="History is kept — the previous shift ends the day before"><Input type="date"/></Form.Item>
  <Button type="primary" htmlType="submit" loading={busy}>Assign</Button></Form></Modal>}
 {modal?.kind==='holiday'&&<Modal open title="Add holiday" onCancel={()=>setModal(undefined)} footer={null} destroyOnHidden>{err&&<Alert type="error" showIcon message={err} style={{marginBottom:12}}/>}
  <Form layout="vertical" initialValues={{kind:'festival'}} onFinish={(v)=>post('holiday',nullify({...v},['projectId']),'Holiday added')}>
  <Form.Item name="date" label="Date" rules={[{required:true}]}><Input type="date"/></Form.Item><Form.Item name="name" label="Holiday" rules={[{required:true}]}><Input maxLength={120} placeholder="Diwali"/></Form.Item>
  <Form.Item name="kind" label="Kind"><Select options={['festival','restricted','local'].map(v=>({value:v,label:label(v)}))}/></Form.Item>
  <Form.Item name="projectId" label="Only for project (state / local holiday)"><Select allowClear options={d.projects.map((p:any)=>({value:p.id,label:`${p.code} · ${p.name}`}))}/></Form.Item>
  <Button type="primary" htmlType="submit" loading={busy}>Add</Button></Form></Modal>}
 {modal?.kind==='leave'&&<Modal open title={modal.row?`Edit ${modal.row.code}`:'New leave type'} onCancel={()=>setModal(undefined)} footer={null} destroyOnHidden width={720}>{err&&<Alert type="error" showIcon message={err} style={{marginBottom:12}}/>}
  <Form layout="vertical" initialValues={modal.row?{...modal.row,annualQuota:Number(modal.row.annualQuota),carryForwardMax:Number(modal.row.carryForwardMax),evidenceAfterDays:modal.row.evidenceAfterDays!=null?Number(modal.row.evidenceAfterDays):null,maxConsecutiveDays:modal.row.maxConsecutiveDays!=null?Number(modal.row.maxConsecutiveDays):null}:{paid:true,tracksBalance:true,annualQuota:0,accrual:'yearly',carryForwardMax:0,halfDayAllowed:true,insufficient:'block',gender:'',minServiceDays:0,isActive:true}}
   onFinish={(v)=>post('leave-type',nullify({...v,id:modal.row?.id,annualQuota:String(v.annualQuota??0),carryForwardMax:String(v.carryForwardMax??0),evidenceAfterDays:v.evidenceAfterDays!=null?String(v.evidenceAfterDays):null,maxConsecutiveDays:v.maxConsecutiveDays!=null?String(v.maxConsecutiveDays):null},['evidenceAfterDays','maxConsecutiveDays']),'Leave type saved')}><div className="wo-form-grid">
  <Form.Item name="code" label="Code" rules={[{required:true}]}><Input maxLength={10} disabled={!!modal.row} style={{textTransform:'uppercase'}}/></Form.Item><Form.Item name="name" label="Name" rules={[{required:true}]}><Input maxLength={80}/></Form.Item>
  <Form.Item name="annualQuota" label="Days per year"><InputNumber min={0} max={365} step={0.5} className="full-width"/></Form.Item><Form.Item name="accrual" label="Credited"><Select options={[{value:'yearly',label:'Yearly (pro-rata on joining)'},{value:'monthly',label:'Monthly'},{value:'none',label:'Not credited'}]}/></Form.Item>
  <Form.Item name="carryForwardMax" label="Carry forward max"><InputNumber min={0} max={365} step={0.5} className="full-width"/></Form.Item>
  <Form.Item name="insufficient" label="If balance is short"><Select options={[{value:'block',label:'Block'},{value:'lop',label:'Excess as LOP'},{value:'hr',label:'Advance with HR approval'}]}/></Form.Item>
  <Form.Item name="evidenceAfterDays" label="Evidence needed above (days)"><InputNumber min={0} max={365} step={0.5} className="full-width"/></Form.Item><Form.Item name="maxConsecutiveDays" label="Max at a time (days)"><InputNumber min={0.5} max={365} step={0.5} className="full-width"/></Form.Item>
  <Form.Item name="gender" label="Applies to"><Select options={[{value:'',label:'Everyone'},{value:'female',label:'Women'},{value:'male',label:'Men'}]}/></Form.Item><Form.Item name="minServiceDays" label="Min service (days)"><InputNumber min={0} max={3650} className="full-width"/></Form.Item>
  <Form.Item name="paid" label="Paid" valuePropName="checked"><Switch/></Form.Item><Form.Item name="tracksBalance" label="Tracks a balance" valuePropName="checked"><Switch/></Form.Item>
  <Form.Item name="halfDayAllowed" label="Half day allowed" valuePropName="checked"><Switch/></Form.Item><Form.Item name="countHolidays" label="Sandwich (offs inside count)" valuePropName="checked"><Switch/></Form.Item>
  <Form.Item name="isActive" label="Active" valuePropName="checked"><Switch/></Form.Item></div>
  <Button type="primary" htmlType="submit" loading={busy}>Save</Button></Form></Modal>}</Space>;
}



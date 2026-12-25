import RecordAttachments from '../../components/RecordAttachments';
import {useMemo,useState} from 'react';
import { Alert, App, Button, Card, Collapse, Descriptions, Empty, Form, Input, InputNumber, Modal, Select, Space, Tabs, Tag, Timeline, Tooltip } from 'antd';
import { Table } from '../../components/DataTable';
import {PlusOutlined} from '@ant-design/icons';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {Link,useNavigate,useParams} from 'react-router-dom';
import {api,errorText,newKey} from '../../lib/api';
import {useCtx,useRecordContext} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import DocSteps from '../../components/DocSteps';
import RegisterOverview,{titleStatus} from '../../components/RegisterOverview';

const BASE='/projects/budget';
const money=(v:any)=>v==null?'—':Number(v).toLocaleString('en-IN',{style:'currency',currency:'INR',maximumFractionDigits:0});
const when=(v:string)=>v?new Date(v).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'}):'—';
const State=({b}:{b:any})=><Space size={4}><Tag color={b.status==='approved'?'green':b.status==='superseded'?'default':['rejected','cancelled'].includes(b.status)?'red':b.status==='in_review'?'gold':'blue'}>{titleStatus(b.status)}</Tag>{b.isBaseline&&<Tag color="purple">Original baseline</Tag>}{b.isCurrent&&<Tag color="green">Current</Tag>}</Space>;

function Curve({rows}:{rows:any[]}){
 if(!rows.length)return <Empty description="No budget or actuals yet"/>;
 const max=Math.max(...rows.map(r=>Math.max(Number(r.cumulativePlanned),Number(r.cumulativeActual))),1);
 const short=(v:any)=>{const n=Number(v);return n>=1e7?`₹${(n/1e7).toFixed(2)} Cr`:n>=1e5?`₹${(n/1e5).toFixed(2)} L`:money(n);};
 return <div><div className="budget-curve" role="table" aria-label="Cumulative budget vs actual by month">{rows.map(r=><div key={r.period} className="budget-curve-col" role="row">
  <Tooltip title={`${r.period}: budget ${money(r.cumulativePlanned)} · actual ${money(r.cumulativeActual)}`}><div className="budget-curve-bars">
   <span className="p" style={{height:`${Number(r.cumulativePlanned)/max*100}%`}}/><span className="a" style={{height:`${Number(r.cumulativeActual)/max*100}%`}}/></div></Tooltip>
  <small role="cell">{new Date(r.period+'-01T00:00:00').toLocaleDateString('en-IN',{month:'short',year:'2-digit'})}</small><small className="v">{short(r.cumulativeActual)}</small></div>)}</div>
  <div className="budget-curve-legend"><span><i className="p"/>Cumulative budget</span><span><i className="a"/>Cumulative actual</span><span className="muted">Peak {short(max)}</span></div></div>;
}

export function BudgetPage(){
 const {project}=useCtx();const nav=useNavigate();const qc=useQueryClient();const {message}=App.useApp();
 const [open,setOpen]=useState(false),[fc,setFc]=useState(false),[error,setError]=useState(''),[busy,setBusy]=useState(false);const [op,setOp]=useState(newKey);
 const q=useQuery({queryKey:['project-budgets',project?.id],enabled:!!project,queryFn:()=>api(`/project-budgets/${project!.id}`)});
 const ctl=useQuery({queryKey:['project-budgets',project?.id,'controls'],enabled:!!project,queryFn:()=>api(`/project-budgets/${project!.id}/controls`)});
 const fcs=useQuery({queryKey:['project-budgets',project?.id,'forecasts'],enabled:!!project,queryFn:()=>api(`/project-budgets/${project!.id}/forecasts`)});
 if(!project)return <Card className="card"><Empty description="Select a project in the context switcher"/></Card>;
 const d=q.data,c=ctl.data;
 const create=async(v:any)=>{setBusy(true);setError('');try{const r=await api(`/project-budgets/${project.id}/revisions`,{method:'POST',body:{reason:v.reason,fromEstimate:!!v.fromEstimate},idempotencyKey:op});setOp(newKey());nav(`${BASE}/${r.id}`);}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const publish=async(v:any)=>{setBusy(true);setError('');try{await api(`/project-budgets/${project.id}/forecasts`,{method:'POST',body:{name:v.name,assumptions:v.assumptions,asOf:v.asOf||null},idempotencyKey:op});setOp(newKey());setFc(false);message.success('Forecast version frozen');qc.invalidateQueries({queryKey:['project-budgets']});}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 return <Space direction="vertical" size="middle" className="receiving-workspace">
  <PageHeader title="Budget & Forecast" sub={`${project.code} · Versioned WBS budget; actuals, commitments and forecast to complete with explicit inclusion rules; frozen forecast versions.`} actions={<Space wrap>{d?.permissions.forecast&&d.current&&<Button onClick={()=>{setError('');setFc(true);}}>Publish forecast</Button>}{d?.permissions.create&&!d.open&&<Button type="primary" icon={<PlusOutlined/>} onClick={()=>{setError('');setOpen(true);}}>{d.current?'New budget revision':'Prepare budget'}</Button>}{d?.open&&<Link to={`${BASE}/${d.open.id}`}><Button type="primary">Continue {d.open.documentNo}</Button></Link>}</Space>}/>
  {(q.isError||ctl.isError)&&<Alert type="error" message={errorText(q.error||ctl.error)}/>}
  <RegisterOverview loading={ctl.isLoading} metrics={[
   {label:'Original baseline',value:money(c?.totals.baseline),hint:c?.baseline??'Not approved',tone:'slate'},
   {label:'Current budget',value:money(c?.totals.budget),hint:c?.budget??'Not approved',tone:'blue'},
   {label:'Actual + open commitment',value:money(Number(c?.totals.actual??0)+Number(c?.totals.openCommitment??0)),hint:`Actual ${money(c?.totals.actual)}`,tone:'amber'},
   {label:'Estimate at completion',value:money(c?.totals.eac),hint:!c?.budget?'Budget not approved yet':c?.overruns?`${c.overruns} WBS over budget`:'Within budget',tone:c?.overruns?'amber':'green'},
  ]}/>
  <Tabs items={[
   {key:'controls',label:'Cost controls',children:<Space direction="vertical" size="middle" style={{width:'100%'}}><Card className="card register-card" title={`Budget vs actual / committed / forecast · as of ${c?.asOf??''}`}>
    <Table rowKey={(r:any)=>r.wbsId??`unallocated-${r.name}`} size="small" loading={ctl.isLoading} dataSource={c?.rows} pagination={false} scroll={{x:1100}} locale={{emptyText:'No budget yet'}} columns={[
     {title:'WBS',render:(_,r:any)=><div className="vd-name"><b>{r.wbs}</b><small>{r.name}</small></div>},{title:'Original baseline',align:'right',render:(_,r:any)=>money(r.baseline)},
     {title:'Budget',align:'right',render:(_,r:any)=>money(r.budget)},{title:'Actual',align:'right',render:(_,r:any)=>{const b=Object.entries(r.actualByCategory??{});return b.length?<Tooltip title={b.map(([k,v])=>`${k}: ${money(v)}`).join(' · ')}>{money(r.actual)}</Tooltip>:money(r.actual);}},{title:'Committed',align:'right',render:(_,r:any)=>money(r.committed)},
     {title:'Open commitment',align:'right',render:(_,r:any)=>money(r.openCommitment)},{title:'Forecast to complete',align:'right',render:(_,r:any)=><Tooltip title={r.etcBasis}>{money(r.forecastToComplete)}</Tooltip>},
     {title:'EAC',align:'right',render:(_,r:any)=><b>{money(r.eac)}</b>},{title:'Variance',align:'right',render:(_,r:any)=><span style={{color:Number(r.variance)<0?'#DC3545':undefined}}>{money(r.variance)}</span>},
     {title:'',render:(_,r:any)=>r.overrun&&(Number(r.budget)===0?<Tooltip title="Cost recorded where no budget exists"><Tag color="orange">Unbudgeted</Tag></Tooltip>:<Tag color="red">Overrun</Tag>)}]}/>
    {c&&<Collapse ghost size="small" style={{marginTop:8}} items={[{key:'r',label:'How these figures are calculated',children:<Descriptions size="small" bordered column={{xs:1,md:2}} items={Object.entries(c.rules).map(([k,v])=>({key:k,label:titleStatus(k.replace(/([A-Z])/g,'_$1').toLowerCase()),children:String(v)}))}/>}]}/>}</Card>
    <Card className="card" title="Cumulative budget vs actual">{c&&<Curve rows={c.curve}/>}{c&&!c.budget&&<Alert style={{marginTop:12}} type="info" showIcon message="No approved budget yet — only actuals are shown."/>}</Card></Space>},
   {key:'revisions',label:`Budget revisions (${d?.revisions.length??0})`,children:<Card className="card register-card"><Table rowKey="id" dataSource={d?.revisions} pagination={false} locale={{emptyText:'No budget yet'}} columns={[
    {title:'Budget',render:(_,r:any)=><div className="vd-name"><Link to={`${BASE}/${r.id}`}><b>{r.documentNo}</b></Link><small>Rev {r.revision}{r.sourceEstimate?` · from ${r.sourceEstimate}`:''}</small></div>},{title:'Reason',dataIndex:'reason',ellipsis:true},
    {title:'Total',align:'right',render:(_,r:any)=>money(r.total)},{title:'Status',render:(_,r:any)=><State b={r}/>}]}/></Card>},
   {key:'forecasts',label:`Forecast versions (${fcs.data?.items.length??0})`,children:<Card className="card register-card"><Table rowKey="id" dataSource={fcs.data?.items} pagination={false} locale={{emptyText:'No forecast published'}} columns={[
    {title:'Forecast',render:(_,r:any)=><div className="vd-name"><Link to={`${BASE}/forecasts/${r.id}`}><b>{r.name}</b></Link><small>as of {r.asOf} · {r.budget}</small></div>},{title:'Assumptions',dataIndex:'assumptions',ellipsis:true},
    {title:'EAC',align:'right',render:(_,r:any)=>money(r.eac)},{title:'Budget',align:'right',render:(_,r:any)=>money(r.budgetTotal)},{title:'Frozen',render:(_,r:any)=>`${r.by} · ${when(r.at)}`}]}/></Card>},
  ]}/>
  <Modal title={d?.current?'New budget revision':'Prepare budget'} open={open} onCancel={()=>setOpen(false)} footer={null} destroyOnHidden>{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}<Form layout="vertical" onFinish={create}>
   <Form.Item name="reason" label="Reason" rules={[{required:true}]}><Input.TextArea rows={2} maxLength={2000}/></Form.Item>{!d?.current&&<Form.Item name="fromEstimate" label="Start from"><Select allowClear placeholder="Empty budget" options={[{value:true,label:'Approved estimate (spread evenly over contract months)'}]}/></Form.Item>}
   <Button type="primary" htmlType="submit" loading={busy}>Create</Button></Form></Modal>
  <Modal title="Publish forecast version" open={fc} onCancel={()=>setFc(false)} footer={null} destroyOnHidden>{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}<p className="muted">Freezes today's controls table (remaining-budget basis for forecast to complete) under a name with a fingerprint.</p><Form layout="vertical" onFinish={publish}>
   <Form.Item name="name" label="Name" rules={[{required:true}]}><Input maxLength={120} placeholder="e.g. Dec-26 monthly forecast"/></Form.Item><Form.Item name="assumptions" label="Assumptions" rules={[{required:true}]}><Input.TextArea rows={3} maxLength={5000}/></Form.Item><Form.Item name="asOf" label="Cut-off"><Input type="date"/></Form.Item>
   <Button type="primary" htmlType="submit" loading={busy}>Freeze forecast</Button></Form></Modal>
 </Space>;
}

export function BudgetDetail(){
 const {id}=useParams();const qc=useQueryClient();const {message}=App.useApp();const [action,setAction]=useState(''),[error,setError]=useState(''),[busy,setBusy]=useState(false),[edits,setEdits]=useState<Record<string,number|null>>({}),[addRow,setAddRow]=useState(false);
 const q=useQuery({queryKey:['budget',id],queryFn:()=>api(`/budgets/${id}`)});const d=q.data;useRecordContext(d?.id,d?.projectId,undefined,d?.entityId);
 const grid=useMemo(()=>{if(!d)return {rows:[],periods:[]};const periods=[...new Set([...(d.periods??[]),...d.lines.map((l:any)=>l.period)])].sort();const by:Record<string,any>={};
  d.lines.forEach((l:any)=>{const k=`${l.wbsId}|${l.category}`;(by[k]??={key:k,wbsId:l.wbsId,wbs:l.wbs,wbsName:l.wbsName,category:l.category,cells:{}}).cells[l.period]=l.amount;});
  Object.keys(edits).forEach(k=>{const [w,c,p]=k.split('|');const rk=`${w}|${c}`;if(!by[rk]){const n=d.wbs.find((x:any)=>x.id===w);by[rk]={key:rk,wbsId:w,wbs:n?.code,wbsName:n?.name,category:c,cells:{}};}if(!periods.includes(p))periods.push(p);});
  return {rows:Object.values(by).sort((a:any,b:any)=>(a.wbs+a.category).localeCompare(b.wbs+b.category)),periods:periods.sort()};},[d,edits]);
 if(q.isError)return <Alert type="error" message={errorText(q.error)}/>;if(!d)return <Card loading/>;
 const ed=d.permissions.edit;
 const save=async()=>{setBusy(true);setError('');try{const cells=Object.entries(edits).map(([k,v])=>{const [wbsId,category,period]=k.split('|');return {wbsId,category,period,amount:String(v??0)};});
  const r=await api(`/budgets/${id}`,{method:'PATCH',body:{expectedVersion:d.version,cells}});qc.setQueryData(['budget',id],r);setEdits({});message.success('Budget saved');}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const run=async(v:any)=>{setBusy(true);setError('');try{const r=await api(`/budgets/${id}/transitions`,{method:'POST',body:{action,expectedVersion:d.version,note:v.note||''}});qc.setQueryData(['budget',id],r);qc.invalidateQueries();setAction('');message.success('Updated');}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const names:Record<string,string>={submit:'Submit to finance',approve:'Approve budget',return:'Return',reject:'Reject',cancel:'Cancel'};
 const rowTotal=(r:any)=>grid.periods.reduce((n:number,p:string)=>n+Number(edits[`${r.wbsId}|${r.category}|${p}`]??r.cells[p]??0),0);
 return <Space direction="vertical" size="middle" className="receiving-workspace"><PageHeader docTitle={`${d.documentNo} · Budget`} title={<>{d.documentNo} <State b={d}/></>} sub={`${d.project} · Rev ${d.revision} · ${d.reason}`} actions={<Space wrap><Link to={BASE}><Button>Budget & forecast</Button></Link>{ed&&Object.keys(edits).length>0&&<Button type="primary" loading={busy} onClick={save}>Save {Object.keys(edits).length} change(s)</Button>}{d.permittedTransitions.map((a:string)=><Button key={a} type={['submit','approve'].includes(a)?'primary':'default'} danger={['reject','cancel'].includes(a)} disabled={Object.keys(edits).length>0} onClick={()=>{setError('');setAction(a);}}>{names[a]}</Button>)}</Space>}/>
  <Card className="card doc-top"><DocSteps steps={[{key:'draft',label:'Project controls'},{key:'in_review',label:'Finance review'},{key:'approved',label:d.revision===0?'Original baseline':'Current budget'}]} status={d.status==='superseded'?'approved':d.status}/><div className="doc-stats"><div><span>Total</span><b>{money(d.total)}</b></div><div><span>Previous</span><b>{d.previous??'—'}</b></div><div><span>Source estimate</span><b>{d.sourceEstimate??'—'}</b></div></div></Card>
  {error&&<Alert type="error" message={error} showIcon/>}
  <Card className="card register-card" title="WBS × category × month" extra={ed&&<Button icon={<PlusOutlined/>} onClick={()=>setAddRow(true)}>Add budget row</Button>}>
   <Table rowKey="key" size="small" dataSource={grid.rows} pagination={false} scroll={{x:Math.max(900,260+grid.periods.length*120)}} locale={{emptyText:'No budget lines'}} columns={[
    {title:'WBS / category',fixed:'left',width:220,render:(_,r:any)=><div className="vd-name"><b>{r.wbs} · {titleStatus(r.category)}</b><small>{r.wbsName}</small></div>},
    ...grid.periods.map((p:string)=>({title:p,width:120,align:'right' as const,render:(_:any,r:any)=>{const k=`${r.wbsId}|${r.category}|${p}`;const v=edits[k]!==undefined?edits[k]:r.cells[p];return ed?<InputNumber size="small" min={0} precision={0} value={v==null?null:Number(v)} onChange={(x)=>setEdits(e=>({...e,[k]:x??0}))} style={{width:'100%'}}/>:money(v);}})),
    {title:'Total',fixed:'right',width:130,align:'right',render:(_,r:any)=><b>{money(rowTotal(r))}</b>}]}/></Card>
  <RecordAttachments inline record={d.id} entity={d.entityId} ownerType="projects.budget" basePath={`/projects/budget/${d.id}`} editable={!['cancelled','void','voided'].includes(d.status)} title="Supporting documents"/>
  <Card className="card" title="Approval history"><Timeline items={d.approvals.flatMap((a:any)=>a.tasks.map((t:any)=>({children:`${t.stage}: ${t.status} · ${t.decidedBy||'pending'} · ${t.note||''}`})))}/></Card>
  <Modal title="Add budget row" open={addRow} onCancel={()=>setAddRow(false)} footer={null} destroyOnHidden><Form layout="vertical" onFinish={(v)=>{setEdits(e=>({...e,[`${v.wbsId}|${v.category}|${v.period}`]:v.amount}));setAddRow(false);}}>
   <Form.Item name="wbsId" label="WBS" rules={[{required:true}]}><Select showSearch optionFilterProp="label" options={d.wbs.map((w:any)=>({value:w.id,label:`${w.code} ${w.name}`}))}/></Form.Item>
   <div className="receiving-fields"><Form.Item name="category" label="Category" rules={[{required:true}]}><Select options={d.categories.map((c:string)=>({value:c,label:titleStatus(c)}))}/></Form.Item><Form.Item name="period" label="Month" rules={[{required:true,pattern:/^\d{4}-\d{2}$/,message:'YYYY-MM'}]}><Input type="month"/></Form.Item><Form.Item name="amount" label="Amount (₹)" rules={[{required:true}]}><InputNumber min={0} style={{width:'100%'}}/></Form.Item></div>
   <Button type="primary" htmlType="submit">Add</Button></Form></Modal>
  <Modal title={names[action]} open={!!action} onCancel={()=>setAction('')} footer={null} destroyOnHidden>{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}{action==='approve'&&<p>{d.revision===0?'This becomes the original baseline and is never rewritten.':'This becomes the current budget; the original baseline stays as approved.'}</p>}<Form layout="vertical" onFinish={run}><Form.Item name="note" label="Note" rules={['return','reject'].includes(action)?[{required:true}]:[]}><Input.TextArea rows={3} maxLength={2000}/></Form.Item><Button type="primary" htmlType="submit" loading={busy}>Confirm</Button></Form></Modal>
 </Space>;
}

export function ForecastDetail(){
 const {id}=useParams();const q=useQuery({queryKey:['forecast',id],queryFn:()=>api(`/forecasts/${id}`)});const d=q.data;useRecordContext(undefined,d?.projectId);
 if(q.isError)return <Alert type="error" message={errorText(q.error)}/>;if(!d)return <Card loading/>;
 return <Space direction="vertical" size="middle" className="receiving-workspace"><PageHeader docTitle={`${d.name} · Forecast`} title={<>{d.name} <Tag color="purple">Frozen</Tag></>} sub={`${d.project} · as of ${d.asOf} · ${d.budget} · ${d.by} · ${when(d.at)}`} actions={<Link to={BASE}><Button>Budget & forecast</Button></Link>}/>
  <Card className="card"><Descriptions size="small" column={1} items={[{key:'a',label:'Assumptions',children:d.assumptions},{key:'m',label:'Forecast basis',children:d.method==='manual'?'Manual forecast to complete':'Remaining budget'},{key:'f',label:'Fingerprint',children:<code>{d.fingerprint}</code>}]}/></Card>
  <Card className="card register-card"><Table rowKey={(r:any)=>r.wbsId??'unallocated'} size="small" dataSource={d.rows} pagination={false} scroll={{x:1000}} columns={[{title:'WBS',render:(_,r:any)=>`${r.wbs} ${r.name}`},{title:'Budget',align:'right',render:(_,r:any)=>money(r.budget)},{title:'Actual',align:'right',render:(_,r:any)=>{const b=Object.entries(r.actualByCategory??{});return b.length?<Tooltip title={b.map(([k,v])=>`${k}: ${money(v)}`).join(' · ')}>{money(r.actual)}</Tooltip>:money(r.actual);}},{title:'Open commitment',align:'right',render:(_,r:any)=>money(r.openCommitment)},{title:'Forecast to complete',align:'right',render:(_,r:any)=>money(r.forecastToComplete)},{title:'EAC',align:'right',render:(_,r:any)=><b>{money(r.eac)}</b>},{title:'',render:(_,r:any)=>r.overrun&&<Tag color="red">Overrun</Tag>}]}/></Card>
 </Space>;
}

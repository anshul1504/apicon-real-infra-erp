import {useEffect,useMemo,useState} from 'react';
import {Alert,App,Button,Card,DatePicker,Descriptions,Empty,Form,Input,InputNumber,Modal,Select,Space,Tabs,Tag,Timeline,Tooltip,Typography} from 'antd';
import { Table } from '../../components/DataTable';
import {DeleteOutlined,DownloadOutlined,PlusOutlined,ReloadOutlined,RollbackOutlined,InboxOutlined,FileDoneOutlined} from '@ant-design/icons';
import {useMutation,useQuery,useQueryClient} from '@tanstack/react-query';
import {Link,useNavigate,useParams,useSearchParams} from 'react-router-dom';
import dayjs from 'dayjs';
import {api,errorText,newKey as key} from '../../lib/api';
import {useCtx,useRecordContext} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import RegisterOverview from '../../components/RegisterOverview';
import {money,compactMoney} from '../purchaseReturns/shared';

async function saveCsv(path:string,name:string){const blob=await api<Blob>(path,{responseType:'blob'});const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
const qty=(v?:string|null,u?:string)=>v==null?'—':`${Number(v).toLocaleString('en-IN',{maximumFractionDigits:3})}${u?` ${u}`:''}`;
const n=(v?:string|null)=>Number(v??0);
const label=(s:string)=>s.replace(/_/g,' ').replace(/^./,(c:string)=>c.toUpperCase());
const DOC_TAG:Record<string,string>={draft:'default',returned:'orange',in_review:'blue',approved:'green',superseded:'purple',rejected:'red',cancelled:'default',posted:'green'};
const FLAG:Record<string,[string,string]>={SHORT_RECEIVED:['orange','Short received'],BEYOND_AGREED:['gold','Beyond agreed qty'],UNACCOUNTED:['red','Unaccounted'],
 EXCESS_CONSUMPTION:['red','Excess consumption'],BELOW_THEORETICAL:['blue','Below theoretical']};
const flags=(fs:string[])=>fs?.length?<Space size={4} wrap>{fs.map(f=><Tag key={f} color={FLAG[f]?.[0]}>{FLAG[f]?.[1]??f}</Tag>)}</Space>:<span className="muted">—</span>;
const statusTag=(s:string)=><Tag color={DOC_TAG[s]}>{s==='approved'?'Approved · in force':label(s)}</Tag>;

/** Received / consumed progress against the agreed schedule quantity. */
function Progress({r}:{r:any}){
 const agreed=n(r.agreedQty)||1;const rec=Math.min(n(r.receivedQty)/agreed*100,100);const con=Math.min(n(r.consumedQty)/agreed*100,100);
 return <Tooltip title={`Received ${qty(r.receivedQty,r.uom)} · consumed ${qty(r.consumedQty,r.uom)} of ${qty(r.agreedQty,r.uom)} agreed`}>
  <div style={{minWidth:140}}><div style={{position:'relative',height:8,borderRadius:4,background:'#E9EDF5',overflow:'hidden'}}>
   <div style={{position:'absolute',inset:0,width:`${rec}%`,background:'#C9D1EC'}}/><div style={{position:'absolute',inset:0,width:`${con}%`,background:'#465AA3'}}/></div>
   <small className="muted">{rec.toFixed(0)}% received · {con.toFixed(0)}% consumed</small></div></Tooltip>;
}

function Trail({history}:{history:any[]}){
 if(!history?.length)return null;
 return <Card className="card" title="Approval trail">
  <Timeline items={history.flatMap((h:any)=>[{color:'blue',children:<div><b>Submitted</b> · {h.submittedBy} <small className="muted">{dayjs(h.submittedAt).format('DD MMM YYYY HH:mm')}</small></div>},
   ...h.tasks.map((t:any)=>({color:t.status==='approved'?'green':t.status==='pending'?'gray':'red',children:<div><b>{t.stage}</b> · {t.decidedBy?`${label(t.status)} by ${t.decidedBy}`:`Awaiting ${t.roles.join(', ').replaceAll('_',' ').toLowerCase()}`} <small className="muted">{t.decidedAt?dayjs(t.decidedAt).format('DD MMM YYYY HH:mm'):''}</small>{t.note&&<div className="muted">{t.note}</div>}</div>}))])}/>
 </Card>;
}

function useTransition(path:string,version:number|undefined,done:(r:any)=>void,docNo:string){
 const {message,modal}=App.useApp();
 const act=useMutation({mutationFn:({action,note}:{action:string;note?:string})=>api<any>(`${path}/transitions`,{method:'POST',body:{action,expectedVersion:version,note:note??''}}),
  onSuccess:r=>{done(r);message.success(`${r.documentNo} ${label(r.status)}`);},onError:e=>message.error(errorText(e))});
 const ask=(action:string)=>{let note='';modal.confirm({title:`${label(action)} ${docNo}?`,content:<Input.TextArea rows={3} placeholder={action==='approve'?'Approval note (optional)':'Reason'} onChange={e=>{note=e.target.value;}}/>,
  okText:label(action),okButtonProps:{danger:['reject','cancel'].includes(action)},onOk:()=>act.mutateAsync({action,note})});};
 return {act,ask};
}

// ---------------------------------------------------------------------------------------------------------------------
export default function FreeIssue(){
 const {project,entity}=useCtx();const nav=useNavigate();const {message}=App.useApp();const qc=useQueryClient();
 const q=useQuery({queryKey:['free-issue',project?.id],enabled:!!project,queryFn:()=>api<any>(`/projects/${project!.id}/free-issue`)});
 const [open,setOpen]=useState(false);const [form]=Form.useForm();
 const create=useMutation({mutationFn:(v:any)=>api<any>(`/projects/${project!.id}/free-issue`,{method:'POST',body:v,idempotencyKey:key()}),
  onSuccess:r=>{qc.invalidateQueries({queryKey:['free-issue']});setOpen(false);form.resetFields();nav(`/procurement/free-issue/schedules/${r.id}`);},onError:e=>message.error(errorText(e))});
 if(!entity||!project)return <Alert type="info" showIcon message="Select a company and project in the header to see the free-issue register."/>;
 const d=q.data;const ags=d?.agreements??[];const mats=ags.flatMap((a:any)=>a.materials);
 const recovery=ags.reduce((s:number,a:any)=>s+n(a.lastStatement?.totalRecovery),0);
 const unacc=mats.filter((r:any)=>n(r.unaccountedQty)>0).length;
 return <Space direction="vertical" size="middle" className="receiving-workspace">
  <PageHeader title="Client free-issue material" docTitle="Free-issue Material" sub={`${project.code} · ${project.name} · govt-supplied steel / cement received from the client department, its use and reconciliation with penal recovery.`}
   crumbs={[{label:'Procurement'},{label:'Free-issue Material'}]}
   actions={<Space><Tooltip title="Refresh"><Button icon={<ReloadOutlined spin={q.isFetching}/>} onClick={()=>q.refetch()}/></Tooltip>
    {d?.permissions.create&&<Button type="primary" icon={<PlusOutlined/>} onClick={()=>setOpen(true)}>New agreement schedule</Button>}</Space>}/>
  {q.isError&&<Alert type="error" showIcon message={errorText(q.error)} action={<Button onClick={()=>q.refetch()}>Retry</Button>}/>}
  <RegisterOverview loading={q.isLoading} metrics={[
   {label:'Agreements',value:String(ags.length),hint:`${ags.filter((a:any)=>a.status==='approved').length} with an approved schedule`,tone:'blue'},
   {label:'Materials tracked',value:String(mats.length),hint:'Quantities in item base UOM · zero book value',tone:'slate'},
   {label:'Unaccounted lines',value:String(unacc),hint:'Received − consumed − returned − on hand − in transit',tone:unacc?'amber':'green'},
   {label:'Recovery to date',value:compactMoney(String(recovery)),hint:'Latest approved statements · penal rate',tone:recovery?'amber':'green'},
  ]}/>
  {!q.isLoading&&ags.length===0&&<Card className="card"><Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={<span>No free-issue agreement for this project yet.<br/>The planner records the department’s schedule (agreed qty, issue rate, wastage, penal rate); the project manager approves it.</span>}/></Card>}
  {ags.map((a:any)=><Card key={a.family} className="card register-card" title={<div className="vd-name"><Link to={`/procurement/free-issue/${a.family}`}><b>{a.department}</b></Link><small>Agreement {a.agreementRef}{a.clause?` · ${a.clause}`:''} · {a.documentNo} rev {a.revision}</small></div>}
   extra={<Space>{statusTag(a.status)}{a.latestStatus!==a.status&&<Tag color="blue">Rev in {label(a.latestStatus)}</Tag>}<Link to={`/procurement/free-issue/${a.family}`}><Button>Open register</Button></Link></Space>}>
   <Table rowKey="itemId" size="small" dataSource={a.materials} pagination={false} scroll={{x:1100}} locale={{emptyText:'No materials on the schedule yet'}} columns={[
    {title:'Material',render:(_,r:any)=><div className="vd-name"><b>{r.item}</b><small>{r.itemCode}</small></div>},
    {title:'Agreed',align:'right',render:(_,r:any)=>qty(r.agreedQty,r.uom)},
    {title:'Received',align:'right',render:(_,r:any)=><span>{qty(r.receivedQty,r.uom)}{n(r.shortReceivedQty)>0&&<div><small style={{color:'#DC3545'}}>{qty(r.shortReceivedQty,r.uom)} short on vouchers</small></div>}</span>},
    {title:'Net consumed',align:'right',render:(_,r:any)=>qty(r.consumedQty,r.uom)},
    {title:'Returned to dept.',align:'right',render:(_,r:any)=>qty(r.returnedToClientQty,r.uom)},
    {title:'On hand',align:'right',render:(_,r:any)=>qty(r.onHandQty,r.uom)},
    {title:'Unaccounted',align:'right',render:(_,r:any)=>n(r.unaccountedQty)?<b style={{color:'#DC3545'}}>{qty(r.unaccountedQty,r.uom)}</b>:<span className="muted">0</span>},
    {title:'Progress',render:(_,r:any)=><Progress r={r}/>},
   ]}/>
   {a.lastStatement&&<Typography.Paragraph type="secondary" style={{margin:'12px 0 0'}}>Last approved statement <Link to={`/procurement/free-issue/statements/${a.lastStatement.id}`}>{a.lastStatement.documentNo}</Link> as of {dayjs(a.lastStatement.asOf).format('DD MMM YYYY')} · recovery to date <b>{money(a.lastStatement.totalRecovery)}</b></Typography.Paragraph>}
  </Card>)}
  <Modal title="New free-issue agreement schedule" open={open} onCancel={()=>setOpen(false)} onOk={()=>form.submit()} okText="Create draft" confirmLoading={create.isPending} destroyOnHidden>
   <Typography.Paragraph type="secondary">Record the materials the client department issues free of cost under the agreement. Materials, rates and wastage are added on the next screen.</Typography.Paragraph>
   <Form form={form} layout="vertical" onFinish={v=>create.mutate(v)} requiredMark="optional">
    <Form.Item name="department" label="Client department / division" rules={[{required:true,whitespace:true}]}><Input maxLength={200} placeholder="e.g. PWD NH Division-II, Jaipur"/></Form.Item>
    <Form.Item name="agreementRef" label="Agreement / LOA reference" rules={[{required:true,whitespace:true}]}><Input maxLength={120} placeholder="e.g. PWD/NH/2026/14"/></Form.Item>
    <Form.Item name="clause" label="Contract clause"><Input maxLength={300} placeholder="e.g. GCC clause 42 — materials issued by the department"/></Form.Item>
    <Form.Item name="depot" label="Issuing store / depot"><Input maxLength={200} placeholder="e.g. Divisional store, Sikar"/></Form.Item>
   </Form>
  </Modal>
 </Space>;
}

// ---------------------------------------------------------------------------------------------------------------------
export function FreeIssueAgreement(){
 const {family}=useParams();const nav=useNavigate();const {message}=App.useApp();const qc=useQueryClient();
 const [sp,setSp]=useSearchParams();const tab=sp.get('tab')||'position';
 const q=useQuery({queryKey:['free-issue-agreement',family],queryFn:()=>api<any>(`/free-issue/agreements/${family}`)});
 const d=q.data;useRecordContext(family,d?.project.id,undefined,d?.project.entityId);
 const [recOpen,setRecOpen]=useState(false);const [retOpen,setRetOpen]=useState(false);const [stOpen,setStOpen]=useState(false);
 const [rf]=Form.useForm();const [tf]=Form.useForm();const [sf]=Form.useForm();
 const refresh=()=>{qc.invalidateQueries({queryKey:['free-issue-agreement',family]});qc.invalidateQueries({queryKey:['free-issue']});};
 const receive=useMutation({mutationFn:(v:any)=>api<any>(`/free-issue/agreements/${family}/receipts`,{method:'POST',idempotencyKey:key(),body:{...v,voucherDate:v.voucherDate.format('YYYY-MM-DD'),voucherQty:String(v.voucherQty),receivedQty:String(v.receivedQty)}}),
  onSuccess:r=>{refresh();setRecOpen(false);rf.resetFields();message.success(`${r.documentNo} posted to quarantine — QC task raised`);},onError:e=>message.error(errorText(e))});
 const giveBack=useMutation({mutationFn:(v:any)=>api<any>(`/free-issue/agreements/${family}/returns`,{method:'POST',idempotencyKey:key(),body:{...v,returnDate:v.returnDate.format('YYYY-MM-DD'),qty:String(v.qty)}}),
  onSuccess:r=>{refresh();setRetOpen(false);tf.resetFields();message.success(`${r.documentNo} posted`);},onError:e=>message.error(errorText(e))});
 const statement=useMutation({mutationFn:(v:any)=>api<any>(`/free-issue/agreements/${family}/statements`,{method:'POST',idempotencyKey:key(),body:{asOf:v.asOf.format('YYYY-MM-DD'),basis:v.basis,
   lines:(d.current?.lines??[]).map((l:any)=>({itemId:l.itemId,theoreticalQty:'0'}))}}),
  onSuccess:r=>{refresh();nav(`/procurement/free-issue/statements/${r.id}`);},onError:e=>message.error(errorText(e))});
 const revise=useMutation({mutationFn:()=>api<any>(`/free-issue/schedules/${d.current.id}/revise`,{method:'POST',body:{},idempotencyKey:key()}),
  onSuccess:r=>{refresh();nav(`/procurement/free-issue/schedules/${r.id}`);},onError:e=>message.error(errorText(e))});
 const retLot=Form.useWatch('lotId',tf);const retCond=Form.useWatch('condition',tf);
 if(q.isError)return <Alert type="error" showIcon message={errorText(q.error)}/>;
 if(!d)return <Card loading className="card"/>;
 const pos=d.position;const lot=d.lots.find((l:any)=>l.id===retLot);
 const sumBy=(k:string)=>pos.reduce((s:number,r:any)=>s+n(r[k]),0);
 const itemOpts=(d.current?.lines??[]).map((l:any)=>({value:l.itemId,label:`${l.itemCode} — ${l.item} (${l.uom})`}));
 return <Space direction="vertical" size="middle" className="receiving-workspace">
  <PageHeader title={d.department} docTitle={`Free-issue · ${d.agreementRef}`} sub={`${d.project.code} · Agreement ${d.agreementRef}${d.clause?` · ${d.clause}`:''}${d.depot?` · issued from ${d.depot}`:''}`}
   crumbs={[{label:'Procurement'},{label:'Free-issue Material',to:'/procurement/free-issue'},{label:d.agreementRef}]}
   actions={<Space wrap>
    {d.permissions.export&&<Button icon={<DownloadOutlined/>} onClick={()=>saveCsv(`/free-issue/agreements/${family}/export`,`free-issue-${d.project.code}-${dayjs().format('YYYY-MM-DD')}.csv`).catch(e=>message.error(errorText(e)))}>Export CSV</Button>}
    {d.permissions.returnClient&&d.lots.length>0&&<Button icon={<RollbackOutlined/>} onClick={()=>setRetOpen(true)}>Return to department</Button>}
    {d.permissions.statement&&<Button icon={<FileDoneOutlined/>} onClick={()=>setStOpen(true)}>New statement</Button>}
    {d.permissions.receive&&<Button type="primary" icon={<InboxOutlined/>} onClick={()=>setRecOpen(true)}>Record voucher receipt</Button>}
   </Space>}/>
  {!d.current&&<Alert type="warning" showIcon message="The schedule is not approved yet" description={<span>Material can be received only against an approved schedule. {d.openRevision&&<Link to={`/procurement/free-issue/schedules/${d.openRevision.id}`}>Open {d.openRevision.documentNo}</Link>}</span>}/>}
  <RegisterOverview metrics={[
   {label:'Received from department',value:String(sumBy('vouchers')),hint:`voucher${sumBy('vouchers')===1?'':'s'} · ${sumBy('shortReceivedQty')?`${qty(String(sumBy('shortReceivedQty')))} short on vouchers`:'no voucher shortfall'}`,tone:'blue'},
   {label:'Consumed value at issue rate',value:compactMoney(String(pos.reduce((s:number,r:any)=>s+n(r.valueAtIssueRate),0))),hint:'Memo only — client stock has zero book value',tone:'slate'},
   {label:'Unaccounted',value:String(pos.filter((r:any)=>n(r.unaccountedQty)>0).length),hint:'materials with count / transit losses',tone:pos.some((r:any)=>n(r.unaccountedQty)>0)?'amber':'green'},
   {label:'Recovery to date',value:compactMoney(d.lastApprovedRecovery),hint:d.lastApprovedAsOf?`Approved statement as of ${dayjs(d.lastApprovedAsOf).format('DD MMM YYYY')}`:'No approved statement yet',tone:n(d.lastApprovedRecovery)?'amber':'green'},
  ]}/>
  <Tabs activeKey={tab} onChange={k=>setSp(k==='position'?{}:{tab:k})} items={[
   {key:'position',label:'Position',children:<Card className="card register-card">
    <Table rowKey="itemId" dataSource={pos} pagination={false} scroll={{x:1600}} columns={[
     {title:'Material',fixed:'left',width:200,render:(_,r:any)=><div className="vd-name"><b>{r.item}</b><small>{r.itemCode} · {r.uom}{!r.onSchedule&&' · not on schedule'}</small></div>},
     {title:'Agreed',align:'right',render:(_,r:any)=>qty(r.agreedQty)},
     {title:'Voucher qty',align:'right',render:(_,r:any)=>qty(r.voucherQty)},
     {title:'Received',align:'right',render:(_,r:any)=><b>{qty(r.receivedQty)}</b>},
     {title:'Balance to receive',align:'right',render:(_,r:any)=>qty(r.balanceToReceive)},
     {title:'Issued to WBS',align:'right',render:(_,r:any)=>qty(r.issuedQty)},
     {title:'Back from site',align:'right',render:(_,r:any)=>qty(r.siteReturnedQty)},
     {title:'Net consumed',align:'right',render:(_,r:any)=><b>{qty(r.consumedQty)}</b>},
     {title:'Returned to dept.',align:'right',render:(_,r:any)=>qty(r.returnedToClientQty)},
     {title:'On hand',align:'right',render:(_,r:any)=><Tooltip title={`Accepted ${qty(r.acceptedQty)} · quarantine ${qty(r.quarantineQty)} · hold ${qty(r.holdQty)} · rejected ${qty(r.rejectedQty)}`}><span style={{borderBottom:'1px dotted #8A94A6'}}>{qty(r.onHandQty)}</span></Tooltip>},
     {title:'In transit',align:'right',render:(_,r:any)=>qty(r.inTransitQty)},
     {title:'Unaccounted',align:'right',render:(_,r:any)=>n(r.unaccountedQty)?<b style={{color:'#DC3545'}}>{qty(r.unaccountedQty)}</b>:<span className="muted">0</span>},
     {title:'Value at issue rate',align:'right',render:(_,r:any)=>money(r.valueAtIssueRate)},
     {title:'Progress',width:170,render:(_,r:any)=><Progress r={r}/>},
    ]}/>
    <Typography.Paragraph type="secondary" style={{margin:'12px 0 0'}}>Received − net consumed − returned to department − on hand − in transit = unaccounted. Issues and returns from site go through Material Issue / Return; client batches are issued FIFO among client stock only and are never averaged with purchased stock.</Typography.Paragraph>
   </Card>},
   {key:'receipts',label:`Receipts (${d.receipts.length})`,children:<Card className="card register-card">
    <Table rowKey="id" dataSource={d.receipts} pagination={{defaultPageSize:20,hideOnSinglePage:true}} scroll={{x:1500}} locale={{emptyText:<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No department voucher received yet"/>}} columns={[
     {title:'Receipt',width:210,render:(_,r:any)=><div className="vd-name"><b style={{whiteSpace:'nowrap'}}>{r.documentNo}</b><small>{dayjs(r.createdAt).format('DD MMM YYYY')} · {r.createdBy}</small></div>},
     {title:'Department voucher',render:(_,r:any)=><div className="vd-name"><b>{r.voucherNo}</b><small>{dayjs(r.voucherDate).format('DD MMM YYYY')}{r.vehicle?` · ${r.vehicle}`:''}</small></div>},
     {title:'Material',render:(_,r:any)=>r.item},
     {title:'Voucher',align:'right',render:(_,r:any)=>qty(r.voucherQty,r.uom)},
     {title:'Received',align:'right',render:(_,r:any)=><b>{qty(r.receivedQty,r.uom)}</b>},
     {title:'Batch / heat',render:(_,r:any)=><div className="vd-name"><b>{r.batch}</b><small>{r.heat||'—'} · {r.bin}</small></div>},
     {title:'QC',render:(_,r:any)=>r.qcId?<Link to={`/procurement/quality-check/${r.qcId}`}><Tag color={r.qcStatus==='posted'?'green':'blue'}>{label(r.qcStatus)}</Tag></Link>:r.qcStatus?<Tag>{label(r.qcStatus)}</Tag>:'—'},
     {title:'Flags',width:240,render:(_,r:any)=><div>{flags(r.flags)}{r.remarks&&<div><small className="muted">{r.remarks}</small></div>}</div>},
    ]}/></Card>},
   {key:'returns',label:`Returns to department (${d.returns.length})`,children:<Card className="card register-card">
    <Table rowKey="id" dataSource={d.returns} pagination={{defaultPageSize:20,hideOnSinglePage:true}} scroll={{x:1000}} locale={{emptyText:<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="Nothing returned to the department"/>}} columns={[
     {title:'Return',render:(_,r:any)=><div className="vd-name"><b>{r.documentNo}</b><small>{dayjs(r.returnDate).format('DD MMM YYYY')} · {r.createdBy}</small></div>},
     {title:'Acknowledgement',dataIndex:'acknowledgementNo'},
     {title:'Material',render:(_,r:any)=><div className="vd-name"><b>{r.item}</b><small>{r.lotNo}</small></div>},
     {title:'Qty',align:'right',render:(_,r:any)=><b>{qty(r.qty,r.uom)}</b>},
     {title:'Condition',render:(_,r:any)=><Tag color={r.condition==='accepted'?'green':'red'}>{label(r.condition)}</Tag>},
     {title:'Reason',dataIndex:'reason',ellipsis:true},
    ]}/></Card>},
   {key:'statements',label:`Reconciliation statements (${d.statements.length})`,children:<Card className="card register-card">
    <Table rowKey="id" dataSource={d.statements} pagination={false} scroll={{x:900}} onRow={(r:any)=>({onClick:()=>nav(`/procurement/free-issue/statements/${r.id}`),style:{cursor:'pointer'}})}
     locale={{emptyText:<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No statement yet — prepare one with each RA bill: theoretical requirement from measured work, allowable wastage and recovery"/>}} columns={[
     {title:'Statement',render:(_,r:any)=><div className="vd-name"><a><b>{r.documentNo}</b></a><small>As of {dayjs(r.asOf).format('DD MMM YYYY')} · {r.createdBy}</small></div>},
     {title:'Status',render:(_,r:any)=>statusTag(r.status)},
     {title:'Basis',dataIndex:'basis',ellipsis:true},
     {title:'Recovery to date',align:'right',render:(_,r:any)=><b>{money(r.totalRecovery)}</b>},
    ]}/></Card>},
   {key:'schedule',label:'Schedule',children:<Space direction="vertical" size="middle" style={{width:'100%'}}>
    {d.current?<Card className="card register-card" title={<span>{d.current.documentNo} · Rev {d.current.revision} {statusTag(d.current.status)}</span>}
     extra={<Space>{d.openRevision&&<Link to={`/procurement/free-issue/schedules/${d.openRevision.id}`}><Button>Open revision {d.openRevision.revision} ({label(d.openRevision.status)})</Button></Link>}
      {d.permissions.revise&&<Button icon={<PlusOutlined/>} loading={revise.isPending} onClick={()=>revise.mutate()}>Revise schedule</Button>}</Space>}>
     <Table rowKey="id" size="small" dataSource={d.current.lines} pagination={false} scroll={{x:900}} columns={[
      {title:'Material',render:(_,l:any)=><div className="vd-name"><b>{l.item}</b><small>{l.itemCode}</small></div>},
      {title:'Agreed qty',align:'right',render:(_,l:any)=>qty(l.agreedQty,l.uom)},
      {title:'Issue rate',align:'right',render:(_,l:any)=>`${money(l.issueRate)} / ${l.uom}`},
      {title:'Wastage allowed',align:'right',render:(_,l:any)=>`${Number(l.wastagePct)}%`},
      {title:'Penal rate',align:'right',render:(_,l:any)=>`${money(l.penalRate)} / ${l.uom}`},
      {title:'Agreed value',align:'right',render:(_,l:any)=><b>{money(l.agreedValue)}</b>},
     ]}/></Card>:d.openRevision&&<Card className="card"><Link to={`/procurement/free-issue/schedules/${d.openRevision.id}`}>Open {d.openRevision.documentNo} ({label(d.openRevision.status)})</Link></Card>}
    <Card className="card" title="Revisions"><Table rowKey="id" size="small" dataSource={d.revisions} pagination={false} onRow={(r:any)=>({onClick:()=>nav(`/procurement/free-issue/schedules/${r.id}`),style:{cursor:'pointer'}})} columns={[
     {title:'Schedule',render:(_,r:any)=><a><b>{r.documentNo}</b></a>},{title:'Revision',dataIndex:'revision'},{title:'Status',render:(_,r:any)=>statusTag(r.status)},
     {title:'Approved',render:(_,r:any)=>r.approvedAt?dayjs(r.approvedAt).format('DD MMM YYYY'):<span className="muted">—</span>}]}/></Card>
   </Space>},
  ]}/>
  <Modal title="Record department voucher receipt" open={recOpen} onCancel={()=>setRecOpen(false)} onOk={()=>rf.submit()} okText="Post to quarantine" confirmLoading={receive.isPending} width={640} destroyOnHidden>
   <Typography.Paragraph type="secondary">Client material is held at zero book value and goes to raw-material QC before it can be issued. Enter quantities in the material’s base UOM.</Typography.Paragraph>
   <Form form={rf} layout="vertical" requiredMark="optional" onFinish={v=>receive.mutate(v)} initialValues={{voucherDate:dayjs(),depot:d.depot}}>
    <Form.Item name="itemId" label="Material" rules={[{required:true}]}><Select options={itemOpts} placeholder="Material on the approved schedule"/></Form.Item>
    <div style={{display:'grid',gridTemplateColumns:'1fr 1fr',columnGap:16}}><Form.Item name="voucherNo" label="Department voucher no." rules={[{required:true,whitespace:true}]}><Input maxLength={80}/></Form.Item>
     <Form.Item name="voucherDate" label="Voucher date" rules={[{required:true}]}><DatePicker format="DD MMM YYYY" style={{width:'100%'}} disabledDate={x=>x.isAfter(dayjs(),'day')}/></Form.Item></div>
    <div style={{display:'grid',gridTemplateColumns:'1fr 1fr',columnGap:16}}><Form.Item name="voucherQty" label="Qty on voucher" rules={[{required:true}]}><InputNumber min={0.001} style={{width:'100%'}}/></Form.Item>
     <Form.Item name="receivedQty" label="Qty counted at site" rules={[{required:true}]}><InputNumber min={0.001} style={{width:'100%'}}/></Form.Item></div>
    <Form.Item name="binId" label="Store / bin" rules={[{required:true}]}><Select options={d.bins.map((b:any)=>({value:b.id,label:b.label}))}/></Form.Item>
    <div style={{display:'grid',gridTemplateColumns:'1fr 1fr',columnGap:16}}><Form.Item name="batch" label="Batch / lot ref." rules={[{required:true,whitespace:true}]}><Input maxLength={100}/></Form.Item>
     <Form.Item name="heat" label="Heat no. / week"><Input maxLength={100}/></Form.Item></div>
    <div style={{display:'grid',gridTemplateColumns:'1fr 1fr',columnGap:16}}><Form.Item name="depot" label="Issuing depot"><Input maxLength={200}/></Form.Item>
     <Form.Item name="vehicle" label="Vehicle"><Input maxLength={40}/></Form.Item></div>
    <Form.Item name="remarks" label="Remarks" extra="Required when the count is short of the voucher or receipts go beyond the agreed quantity."><Input.TextArea rows={2} maxLength={500}/></Form.Item>
   </Form>
  </Modal>
  <Modal title="Return material to the department" open={retOpen} onCancel={()=>setRetOpen(false)} onOk={()=>tf.submit()} okText="Post return" confirmLoading={giveBack.isPending} destroyOnHidden>
   <Form form={tf} layout="vertical" requiredMark="optional" onFinish={v=>giveBack.mutate(v)} initialValues={{condition:'accepted',returnDate:dayjs()}}>
    <Form.Item name="lotId" label="Client batch" rules={[{required:true}]}><Select options={d.lots.map((l:any)=>({value:l.id,label:`${l.lotNo} · ${l.item} · ${l.batch} · ${l.bin}`}))}/></Form.Item>
    <Form.Item name="condition" label="Stock condition"><Select options={[{value:'accepted',label:'Accepted (unused)'},{value:'rejected',label:'QC rejected'}]}/></Form.Item>
    <Form.Item name="qty" label={`Quantity${lot?` (max ${qty(retCond==='rejected'?lot.rejectedQty:lot.availableQty,lot.uom)})`:''}`} rules={[{required:true}]}><InputNumber min={0.001} style={{width:'100%'}}/></Form.Item>
    <div style={{display:'grid',gridTemplateColumns:'1fr 1fr',columnGap:16}}><Form.Item name="acknowledgementNo" label="Department acknowledgement no." rules={[{required:true,whitespace:true}]}><Input maxLength={80}/></Form.Item>
     <Form.Item name="returnDate" label="Return date" rules={[{required:true}]}><DatePicker format="DD MMM YYYY" style={{width:'100%'}} disabledDate={x=>x.isAfter(dayjs(),'day')}/></Form.Item></div>
    <Form.Item name="reason" label="Reason" rules={[{required:true,whitespace:true}]}><Input.TextArea rows={2} maxLength={500} placeholder="e.g. Surplus after completion of piers P1–P6"/></Form.Item>
   </Form>
  </Modal>
  <Modal title="New reconciliation statement" open={stOpen} onCancel={()=>setStOpen(false)} onOk={()=>sf.submit()} okText="Create draft" confirmLoading={statement.isPending} destroyOnHidden>
   <Typography.Paragraph type="secondary">A cumulative statement to date — usually with each RA bill. Enter the theoretical requirement per material (measured work × norm) on the next screen.</Typography.Paragraph>
   <Form form={sf} layout="vertical" requiredMark="optional" onFinish={v=>statement.mutate(v)} initialValues={{asOf:dayjs()}}>
    <Form.Item name="asOf" label="Statement as of" rules={[{required:true}]}><DatePicker format="DD MMM YYYY" style={{width:'100%'}} disabledDate={x=>x.isAfter(dayjs(),'day')}/></Form.Item>
    <Form.Item name="basis" label="Basis" rules={[{required:true,whitespace:true}]}><Input maxLength={500} placeholder="e.g. RA bill 05 — work measured up to 30 Nov"/></Form.Item>
   </Form>
  </Modal>
 </Space>;
}

// ---------------------------------------------------------------------------------------------------------------------
type SLine={key:string;itemId?:string;agreedQty?:number|null;issueRate?:number|null;wastagePct?:number|null;penalRate?:number|null};

export function FreeIssueSchedule(){
 const {id}=useParams();const {message}=App.useApp();const qc=useQueryClient();
 const q=useQuery({queryKey:['free-issue-schedule',id],queryFn:()=>api<any>(`/free-issue/schedules/${id}`)});
 const d=q.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 const items=useQuery({queryKey:['items'],enabled:!!d?.editable,queryFn:()=>api<any[]>('/items')});
 const [lines,setLines]=useState<SLine[]>([]);const [head,setHead]=useState<any>({});const [dirty,setDirty]=useState(false);
 useEffect(()=>{if(d&&!dirty){setHead({department:d.department,agreementRef:d.agreementRef,clause:d.clause,depot:d.depot});
  setLines(d.lines.map((l:any)=>({key:l.id,itemId:l.itemId,agreedQty:Number(l.agreedQty),issueRate:Number(l.issueRate),wastagePct:Number(l.wastagePct),penalRate:Number(l.penalRate)})));}},[d,dirty]);
 const itemMap=useMemo(()=>Object.fromEntries((items.data??[]).map(i=>[i.id,i])),[items.data]);
 const edit=(k:string,p:Partial<SLine>)=>{setDirty(true);setLines(ls=>ls.map(l=>l.key===k?{...l,...p}:l));};
 const done=(r:any)=>{qc.setQueryData(['free-issue-schedule',id],r);qc.invalidateQueries({queryKey:['free-issue']});qc.invalidateQueries({queryKey:['free-issue-agreement']});setDirty(false);};
 const save=useMutation({mutationFn:()=>api<any>(`/free-issue/schedules/${id}`,{method:'PATCH',body:{expectedVersion:d.version,...head,
  lines:lines.filter(l=>l.itemId).map(l=>({itemId:l.itemId,agreedQty:String(l.agreedQty??0),issueRate:String(l.issueRate??0),wastagePct:String(l.wastagePct??0),penalRate:String(l.penalRate??0)}))}}),
  onSuccess:r=>{done(r);message.success('Schedule saved');},onError:e=>message.error(errorText(e))});
 const {act,ask}=useTransition(`/free-issue/schedules/${id}`,d?.version,done,d?.documentNo);
 if(q.isError)return <Alert type="error" showIcon message={errorText(q.error)}/>;
 if(!d)return <Card loading className="card"/>;
 const total=d.editable?lines.reduce((s,l)=>s+(l.agreedQty??0)*(l.issueRate??0),0):d.lines.reduce((s:number,l:any)=>s+n(l.agreedValue),0);
 const actions=<Space>{d.editable&&<Button disabled={!dirty} loading={save.isPending} onClick={()=>save.mutate()}>Save draft</Button>}
  {d.actions.map((a:string)=><Button key={a} type={['submit','approve'].includes(a)?'primary':'default'} danger={['reject','cancel'].includes(a)} disabled={a==='submit'&&dirty} loading={act.isPending}
   onClick={()=>a==='submit'?act.mutate({action:a}):ask(a)}>{label(a)}</Button>)}</Space>;
 const h=(k:string,ph:string,max:number)=>d.editable?<Input value={head[k]} maxLength={max} placeholder={ph} disabled={k==='agreementRef'&&d.revision>0} onChange={e=>{setDirty(true);setHead({...head,[k]:e.target.value});}}/>:(d[k]||<span className="muted">—</span>);
 return <Space direction="vertical" size="middle" className="receiving-workspace">
  <PageHeader title={`${d.documentNo} · Rev ${d.revision}`} docTitle={d.documentNo} sub={<Space size={8}>{statusTag(d.status)}<span>{d.project} · free-issue schedule prepared by {d.createdBy} on {dayjs(d.createdAt).format('DD MMM YYYY')}</span></Space> as any}
   crumbs={[{label:'Procurement'},{label:'Free-issue Material',to:'/procurement/free-issue'},{label:d.agreementRef,to:`/procurement/free-issue/${d.family}?tab=schedule`},{label:d.documentNo}]} actions={actions}/>
  {['approved','superseded'].includes(d.status)&&<Alert type={d.status==='approved'?'success':'info'} showIcon message={d.status==='approved'?`Frozen — approved ${dayjs(d.approvedAt).format('DD MMM YYYY HH:mm')}. Supplementary quantities or rate changes need a new revision.`:'Superseded by a later approved revision — kept unchanged for audit.'}/>}
  <RegisterOverview metrics={[
   {label:'Agreed value at issue rate',value:compactMoney(String(total)),hint:'Memo — material is supplied free of cost',tone:'blue'},
   {label:'Materials',value:String(d.editable?lines.length:d.lines.length),hint:'Quantities in item base UOM',tone:'slate'},
  ]}/>
  <Card className="card" title="Agreement">
   <Descriptions column={{xs:1,md:2}} size="small" items={[{label:'Client department',children:h('department','Department / division',200)},{label:'Agreement / LOA',children:h('agreementRef','Agreement reference',120)},
    {label:'Contract clause',children:h('clause','e.g. GCC clause 42',300)},{label:'Issuing depot',children:h('depot','Department store',200)}]}/>
  </Card>
  <Card className="card" title="Free-issue materials" extra={d.editable&&<Button icon={<PlusOutlined/>} onClick={()=>{setDirty(true);setLines(ls=>[...ls,{key:key(),wastagePct:0}]);}}>Add material</Button>}>
   <Table rowKey="key" size="small" dataSource={d.editable?lines:d.lines.map((l:any)=>({...l,key:l.id}))} pagination={false} scroll={{x:1100}} locale={{emptyText:<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="Add the materials the department issues (e.g. TMT steel, OPC cement)"/>}}
    columns={d.editable?[
     {title:'Material',width:280,render:(_,l:SLine)=><Select showSearch aria-label="Material" value={l.itemId} onChange={v=>edit(l.key,{itemId:v})} optionFilterProp="label" style={{width:'100%'}} placeholder="Material"
      options={(items.data??[]).filter(i=>i.is_active||i.id===l.itemId).map(i=>({value:i.id,label:`${i.code} — ${i.name}`}))}/>},
     {title:'Agreed qty',width:180,render:(_,l:SLine)=><InputNumber aria-label="Agreed quantity" min={0} value={l.agreedQty} onChange={v=>edit(l.key,{agreedQty:v})} style={{width:'100%'}} suffix={itemMap[l.itemId??'']?.baseUom?.code}/>},
     {title:'Issue rate (₹)',width:150,render:(_,l:SLine)=><InputNumber aria-label="Issue rate" min={0} value={l.issueRate} onChange={v=>edit(l.key,{issueRate:v})} style={{width:'100%'}}/>},
     {title:'Wastage %',width:120,render:(_,l:SLine)=><InputNumber aria-label="Wastage percent" min={0} max={100} value={l.wastagePct} onChange={v=>edit(l.key,{wastagePct:v})} style={{width:'100%'}}/>},
     {title:'Penal rate (₹)',width:150,render:(_,l:SLine)=><InputNumber aria-label="Penal rate" min={0} value={l.penalRate} onChange={v=>edit(l.key,{penalRate:v})} style={{width:'100%'}}/>},
     {title:'Agreed value',align:'right',width:140,render:(_,l:SLine)=>money(String((l.agreedQty??0)*(l.issueRate??0)))},
     {title:'',width:48,render:(_,l:SLine)=><Button type="text" danger aria-label="Remove material" icon={<DeleteOutlined/>} onClick={()=>{setDirty(true);setLines(ls=>ls.filter(x=>x.key!==l.key));}}/>},
    ]:[
     {title:'Material',render:(_,l:any)=><div className="vd-name"><b>{l.item}</b><small>{l.itemCode}</small></div>},
     {title:'Agreed qty',align:'right',render:(_,l:any)=>qty(l.agreedQty,l.uom)},
     {title:'Issue rate',align:'right',render:(_,l:any)=>`${money(l.issueRate)} / ${l.uom}`},
     {title:'Wastage allowed',align:'right',render:(_,l:any)=>`${Number(l.wastagePct)}%`},
     {title:'Penal rate',align:'right',render:(_,l:any)=>`${money(l.penalRate)} / ${l.uom}`},
     {title:'Agreed value',align:'right',render:(_,l:any)=><b>{money(l.agreedValue)}</b>},
    ]}/>
   <Typography.Paragraph type="secondary" style={{margin:'12px 0 0'}}>Penal rate applies to consumption beyond theoretical × (1 + wastage %) and to unaccounted quantity. A revision cannot drop a material already received or set its agreed quantity below what was received.</Typography.Paragraph>
  </Card>
  <Trail history={d.history}/>
 </Space>;
}

// ---------------------------------------------------------------------------------------------------------------------
type RLine={key:string;itemId:string;theoreticalQty:number|null;norm:string};

export function FreeIssueStatement(){
 const {id}=useParams();const {message}=App.useApp();const qc=useQueryClient();
 const q=useQuery({queryKey:['free-issue-statement',id],queryFn:()=>api<any>(`/free-issue/statements/${id}`)});
 const d=q.data;useRecordContext(id,d?.projectId,undefined,d?.entityId);
 const [lines,setLines]=useState<RLine[]>([]);const [basis,setBasis]=useState('');const [asOf,setAsOf]=useState<any>(null);const [dirty,setDirty]=useState(false);
 useEffect(()=>{if(d&&!dirty){setBasis(d.basis);setAsOf(dayjs(d.asOf));setLines(d.lines.map((l:any)=>({key:l.id,itemId:l.itemId,theoreticalQty:Number(l.theoreticalQty),norm:l.norm})));}},[d,dirty]);
 const done=(r:any)=>{qc.setQueryData(['free-issue-statement',id],r);qc.invalidateQueries({queryKey:['free-issue']});qc.invalidateQueries({queryKey:['free-issue-agreement']});setDirty(false);};
 const save=useMutation({mutationFn:()=>api<any>(`/free-issue/statements/${id}`,{method:'PATCH',body:{expectedVersion:d.version,basis,asOf:asOf.format('YYYY-MM-DD'),
  lines:lines.map(l=>({itemId:l.itemId,theoreticalQty:String(l.theoreticalQty??0),norm:l.norm}))}}),onSuccess:r=>{done(r);message.success('Statement saved — figures refreshed');},onError:e=>message.error(errorText(e))});
 const {act,ask}=useTransition(`/free-issue/statements/${id}`,d?.version,done,d?.documentNo);
 if(q.isError)return <Alert type="error" showIcon message={errorText(q.error)}/>;
 if(!d)return <Card loading className="card"/>;
 const byKey=Object.fromEntries(d.lines.map((l:any)=>[l.id,l]));
 const edit=(k:string,p:Partial<RLine>)=>{setDirty(true);setLines(ls=>ls.map(l=>l.key===k?{...l,...p}:l));};
 const actions=<Space>{d.permissions.export&&<Button icon={<DownloadOutlined/>} onClick={()=>saveCsv(`/free-issue/statements/${id}/export`,`${d.documentNo.replaceAll('/','-')}.csv`).catch(e=>message.error(errorText(e)))}>Export CSV</Button>}
  {d.editable&&<Button disabled={!dirty} loading={save.isPending} onClick={()=>save.mutate()}>Save & recalculate</Button>}
  {d.actions.map((a:string)=><Button key={a} type={['submit','approve'].includes(a)?'primary':'default'} danger={['reject','cancel'].includes(a)} disabled={a==='submit'&&dirty} loading={act.isPending}
   onClick={()=>a==='submit'?act.mutate({action:a}):ask(a)}>{label(a)}</Button>)}</Space>;
 const inc=n(d.incrementalRecovery);
 return <Space direction="vertical" size="middle" className="receiving-workspace">
  <PageHeader title={`${d.documentNo} · Free-issue reconciliation`} docTitle={d.documentNo} sub={<Space size={8}>{statusTag(d.status)}<span>{d.project} · {d.department} · agreement {d.agreementRef} · terms {d.scheduleNo}</span></Space> as any}
   crumbs={[{label:'Procurement'},{label:'Free-issue Material',to:'/procurement/free-issue'},{label:d.agreementRef,to:`/procurement/free-issue/${d.family}?tab=statements`},{label:d.documentNo}]} actions={actions}/>
  {d.frozen?<Alert type={d.status==='approved'?'success':'info'} showIcon message={d.status==='approved'?`Approved ${dayjs(d.approvedAt).format('DD MMM YYYY HH:mm')} — figures frozen. Carry the recovery into the RA bill.`:'Figures were frozen at submission. Approval re-checks them and is refused if stock moved meanwhile.'}/>
   :<Alert type="info" showIcon message="Draft — figures are live and are frozen when you submit."/>}
  <RegisterOverview metrics={[
   {label:'Recovery to date',value:money(d.totalRecovery),hint:`Cumulative as of ${dayjs(d.asOf).format('DD MMM YYYY')}`,tone:n(d.totalRecovery)?'amber':'green'},
   {label:'Previous approved',value:money(d.previousRecovery),hint:d.previousStatement??'No earlier approved statement',tone:'slate'},
   {label:inc<0?'Credit this statement':'Recovery this statement',value:money(String(Math.abs(inc))),hint:'To deduct in / refund through the RA bill',tone:inc>0?'amber':'green'},
  ]}/>
  <Card className="card" title="Basis">
   {d.editable?<Space wrap style={{width:'100%'}}><DatePicker aria-label="As of" value={asOf} format="DD MMM YYYY" disabledDate={x=>x.isAfter(dayjs(),'day')} onChange={v=>{setDirty(true);setAsOf(v);}}/>
     <Input aria-label="Basis" style={{width:520,maxWidth:'100%'}} value={basis} maxLength={500} onChange={e=>{setDirty(true);setBasis(e.target.value);}}/></Space>
    :<Typography.Paragraph style={{margin:0}}>As of <b>{dayjs(d.asOf).format('DD MMM YYYY')}</b> · {d.basis}</Typography.Paragraph>}
  </Card>
  <Card className="card register-card" title="Material reconciliation">
   <Table rowKey="id" dataSource={d.lines} pagination={false} scroll={{x:1750}} columns={[
    {title:'Material',fixed:'left',width:190,render:(_,l:any)=><div className="vd-name"><b>{l.item}</b><small>{l.itemCode} · {l.uom}</small></div>},
    {title:'Theoretical requirement',width:200,render:(_,l:any)=>{const e=lines.find(x=>x.key===l.id);return d.editable&&e?<InputNumber aria-label="Theoretical quantity" min={0} value={e.theoreticalQty} onChange={v=>edit(l.id,{theoreticalQty:v})} style={{width:'100%'}} suffix={l.uom}/>:<b>{qty(l.theoreticalQty)}</b>;}},
    {title:'Norm / measured basis',width:220,render:(_,l:any)=>{const e=lines.find(x=>x.key===l.id);return d.editable&&e?<Input aria-label="Norm" value={e.norm} maxLength={300} onChange={x=>edit(l.id,{norm:x.target.value})} placeholder="e.g. 410 cum × 120 kg/cum"/>:(l.norm||<span className="muted">—</span>);}},
    {title:'Received',align:'right',render:(_,l:any)=>qty(byKey[l.id].receivedQty)},
    {title:'Consumed',align:'right',width:110,render:(_,l:any)=><b>{qty(byKey[l.id].consumedQty)}</b>},
    {title:'Returned',align:'right',render:(_,l:any)=>qty(byKey[l.id].returnedToClientQty)},
    {title:'On hand',align:'right',render:(_,l:any)=>qty(byKey[l.id].onHandQty)},
    {title:'Wastage',align:'right',render:(_,l:any)=>byKey[l.id].wastagePct!=null?`${Number(byKey[l.id].wastagePct)}%`:'—'},
    {title:'Allowable',align:'right',render:(_,l:any)=>qty(byKey[l.id].allowableQty)},
    {title:'Excess',align:'right',render:(_,l:any)=>n(byKey[l.id].excessQty)?<b style={{color:'#DC3545'}}>{qty(byKey[l.id].excessQty)}</b>:<span className="muted">0</span>},
    {title:'Unaccounted',align:'right',render:(_,l:any)=>n(byKey[l.id].unaccountedQty)?<b style={{color:'#DC3545'}}>{qty(byKey[l.id].unaccountedQty)}</b>:<span className="muted">0</span>},
    {title:'Penal rate',align:'right',render:(_,l:any)=>byKey[l.id].penalRate?money(byKey[l.id].penalRate):'—'},
    {title:'Recovery',align:'right',render:(_,l:any)=><b>{byKey[l.id].recovery?money(byKey[l.id].recovery):'—'}</b>},
    {title:'Flags',width:200,render:(_,l:any)=>flags(byKey[l.id].flags)},
   ]}/>
   <Typography.Paragraph type="secondary" style={{margin:'12px 0 0'}}>Allowable = theoretical × (1 + wastage %). Recovery = (excess over allowable + unaccounted) × penal rate. “Below theoretical” asks the engineer to confirm the work was built to drawing.{dirty&&' Save to recalculate.'}</Typography.Paragraph>
  </Card>
  <Trail history={d.history}/>
 </Space>;
}

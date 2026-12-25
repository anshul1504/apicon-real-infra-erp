import {useState} from 'react';
import { Alert, App, AutoComplete, Button, Card, Empty, Form, Input, InputNumber, Modal, Segmented, Select, Space, Tabs, Tag, Timeline, Upload } from 'antd';
import { Table } from '../../components/DataTable';
import {DeleteOutlined,DownloadOutlined,EditOutlined,PlusOutlined,ReloadOutlined,UploadOutlined} from '@ant-design/icons';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {Link,useNavigate,useParams} from 'react-router-dom';
import {api,errorText,newKey} from '../../lib/api';
import {useCtx,useRecordContext} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import DocSteps from '../../components/DocSteps';
import RegisterOverview,{RegisterToolbar,searchRows,titleStatus} from '../../components/RegisterOverview';

const BASE='/projects/estimates';
const money=(v:any)=>v==null?'—':Number(v).toLocaleString('en-IN',{style:'currency',currency:'INR',maximumFractionDigits:2});
const fmt=(v?:string|null)=>v?new Date(v+'T00:00:00').toLocaleDateString('en-IN',{day:'2-digit',month:'short',year:'numeric'}):'—';
const State=({value}:{value:string})=><Tag color={value==='approved'?'green':value==='superseded'?'default':['rejected','cancelled'].includes(value)?'red':value==='in_review'?'gold':'blue'}>{titleStatus(value)}</Tag>;
const TYPES=['material','labour','equipment','subcontract'];

export function EstimateList(){
 const {project}=useCtx();const nav=useNavigate();const [open,setOpen]=useState(false),[error,setError]=useState(''),[busy,setBusy]=useState(false);const [op,setOp]=useState(newKey);
 const q=useQuery({queryKey:['project-estimates',project?.id],enabled:!!project,queryFn:()=>api(`/project-estimates/${project!.id}`)});const d=q.data;
 if(!project)return <Card className="card"><Empty description="Select a project in the context switcher"/></Card>;
 const create=async(v:any)=>{setBusy(true);setError('');try{const r=await api(`/project-estimates/${project.id}/revisions`,{method:'POST',body:{...v,overheadPct:String(v.overheadPct??0),fromBoq:!!v.fromBoq,rateDate:v.rateDate||null},idempotencyKey:op});setOp(newKey());nav(`${BASE}/${r.id}`);}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const revs:any[]=d?.revisions??[];
 return <Space direction="vertical" size="middle" className="receiving-workspace">
  <PageHeader title="Material, Labour & Manpower Estimate" sub={`${project.code} · Resource build-up per BOQ / WBS item with snapshotted rates; PM approves and freezes the baseline.`} actions={<Space wrap><Link to="/projects/rate-analysis"><Button>Rate master</Button></Link>{d?.permissions.create&&!d.open&&<Button type="primary" icon={<PlusOutlined/>} onClick={()=>{setError('');setOpen(true);}}>{d.approved?'New revision':'New estimate'}</Button>}{d?.open&&<Link to={`${BASE}/${d.open.id}`}><Button type="primary">Continue {d.open.documentNo}</Button></Link>}</Space>}/>
  {q.isError&&<Alert type="error" message={errorText(q.error)}/>}
  <RegisterOverview loading={q.isLoading} metrics={[
   {label:'Approved baseline',value:d?.approved?money(d.approved.total):'—',hint:d?.approved?`${d.approved.documentNo} · rev ${d.approved.revision}`:'Not approved yet',tone:'green'},
   {label:'Direct cost',value:d?.approved?money(d.approved.directCost):'—',hint:'Approved baseline',tone:'blue'},
   {label:'Overhead',value:d?.approved?`${d.approved.overheadPct}%`:'—',hint:'On direct cost',tone:'slate'},
   {label:'Revisions',value:revs.length,hint:d?.open?`${d.open.documentNo} open`:'None open',tone:'amber'},
  ]}/>
  <Card className="card register-card" title="Estimate revisions"><Table rowKey="id" loading={q.isLoading} dataSource={revs} pagination={false} locale={{emptyText:'No estimate yet'}} scroll={{x:900}} columns={[
   {title:'Estimate',render:(_,r:any)=><div className="vd-name"><Link to={`${BASE}/${r.id}`}><b>{r.documentNo}</b></Link><small>Rev {r.revision} · {r.title}</small></div>},
   {title:'Rate date',render:(_,r:any)=>fmt(r.rateDate)},{title:'Direct cost',align:'right',render:(_,r:any)=>money(r.directCost)},{title:'Total',align:'right',render:(_,r:any)=><b>{money(r.total)}</b>},
   {title:'Status',render:(_,r:any)=><State value={r.status}/>}]}/></Card>
  <Modal title={d?.approved?'New estimate revision':'New estimate'} open={open} onCancel={()=>setOpen(false)} footer={null} destroyOnHidden>{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}
   <p className="muted">{d?.approved?'The approved estimate is copied with its frozen rates; refresh rates as of the new rate date if required and explain the variance.':'Start empty, import a spreadsheet, or seed one line per approved client BOQ item.'}</p>
   <Form layout="vertical" onFinish={create} initialValues={{overheadPct:10}}><Form.Item name="title" label="Title" rules={[{required:true}]}><Input maxLength={200}/></Form.Item>
    <div className="receiving-fields"><Form.Item name="rateDate" label="Rate date"><Input type="date"/></Form.Item><Form.Item name="overheadPct" label="Overhead % on direct cost"><InputNumber min={0} max={100} style={{width:'100%'}}/></Form.Item></div>
    {!d?.approved&&<Form.Item name="fromBoq" label="Seed lines"><Select allowClear placeholder="Empty" options={[{value:true,label:'From the approved client BOQ'}]}/></Form.Item>}<Button type="primary" htmlType="submit" loading={busy}>Create</Button></Form></Modal>
 </Space>;
}

export function EstimateDetail(){
 const {id}=useParams();const qc=useQueryClient();const {message,modal}=App.useApp();
 const q=useQuery({queryKey:['estimate',id],queryFn:()=>api(`/estimates/${id}`)});const d=q.data;useRecordContext(d?.id,d?.projectId,undefined,d?.entityId);
 const [tab,setTab]=useState('buildup'),[group,setGroup]=useState('resource'),[line,setLine]=useState<any>(null),[res,setRes]=useState<any>(null),[action,setAction]=useState(''),[imp,setImp]=useState(false),[file,setFile]=useState<File>(),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const [lf]=Form.useForm(),[rf]=Form.useForm();
 const variance=useQuery({queryKey:['estimate',id,'variance',d?.version],enabled:!!d?.previous&&tab==='variance',queryFn:()=>api(`/estimates/${id}/variance`)});
 const req=useQuery({queryKey:['estimate',id,'req',group,d?.version],enabled:!!d&&tab==='requirement',queryFn:()=>api(`/estimates/${id}/requirements?group=${group}`)});
 if(q.isError)return <Alert type="error" message={errorText(q.error)}/>;if(!d)return <Card loading/>;
 const set=(r:any)=>{qc.setQueryData(['estimate',id],r);qc.invalidateQueries({queryKey:['project-estimates']});};
 const call=async(fn:()=>Promise<any>,done?:()=>void)=>{setBusy(true);setError('');try{const r=await fn();set(r.estimate??r);done?.();}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const ed=d.permissions.edit;const s2=(v:any)=>v==null||v===''?undefined:String(v);
 const saveLine=(v:any)=>call(()=>api(line.id?`/estimates/${id}/lines/${line.id}`:`/estimates/${id}/lines`,{method:line.id?'PATCH':'POST',body:{...v,quantity:String(v.quantity),wbsId:v.wbsId||null,siteId:v.siteId||null}}),()=>setLine(null));
 const saveRes=(v:any)=>call(()=>api(res.id?`/estimates/${id}/resources/${res.id}`:`/estimates/${id}/lines/${res.lineId}/resources`,{method:res.id?'PATCH':'POST',body:{...v,norm:s2(v.norm)??null,productivity:s2(v.productivity)??null,wastagePct:s2(v.wastagePct)??'0',rate:s2(v.rate)??null}}),()=>setRes(null));
 const del=(url:string,label:string)=>modal.confirm({title:`Remove ${label}?`,okButtonProps:{danger:true},onOk:async()=>{try{set(await api(url,{method:'DELETE'}));}catch(e){message.error(errorText(e));}}});
 const doImport=async()=>{if(!file)return;setBusy(true);setError('');try{const fd=new FormData();fd.append('file',file);const r=await api(`/estimates/${id}/import`,{method:'POST',body:fd});set(r.estimate);setImp(false);message.success(`Imported ${r.lines} item(s), ${r.resources} resource(s)`);}catch(e:any){setError([errorText(e),...(e?.fieldErrors?.file??[])].join('\n'));}finally{setBusy(false);}};
 const exportCsv=async()=>{const blob=await api<Blob>(`/estimates/${id}/export`,{responseType:'blob'});const u=URL.createObjectURL(blob);const a=document.createElement('a');a.href=u;a.download=`${d.documentNo.replace(/\//g,'-')}-build-up.csv`;a.click();setTimeout(()=>URL.revokeObjectURL(u),1000);};
 const names:Record<string,string>={submit:'Submit for budget review',approve:'Approve baseline',return:'Return',reject:'Reject',cancel:'Cancel'};
 return <Space direction="vertical" size="middle" className="receiving-workspace">
  <PageHeader docTitle={`${d.documentNo} · Estimate`} title={<>{d.documentNo} <State value={d.status}/></>} sub={`${d.project} · Rev ${d.revision} · ${d.title} · rates as of ${fmt(d.rateDate)}`} actions={<Space wrap><Link to={BASE}><Button>Revisions</Button></Link><Button icon={<DownloadOutlined/>} onClick={exportCsv}>Export build-up</Button>{ed&&<><Button icon={<UploadOutlined/>} onClick={()=>{setError('');setImp(true);}}>Import CSV</Button><Button icon={<ReloadOutlined/>} onClick={()=>call(()=>api(`/estimates/${id}/refresh-rates`,{method:'POST',body:{}}))}>Refresh master rates</Button></>}{d.permittedTransitions.map((a:string)=><Button key={a} type={['submit','approve'].includes(a)?'primary':'default'} danger={['reject','cancel'].includes(a)} onClick={()=>{setError('');setAction(a);}}>{names[a]}</Button>)}</Space>}/>
  <Card className="card doc-top"><DocSteps steps={[{key:'draft',label:'Build-up'},{key:'in_review',label:'Budget review'},{key:'approved',label:'Frozen baseline'}]} status={d.status==='superseded'?'approved':d.status}/><div className="doc-stats"><div><span>Direct cost</span><b>{money(d.directCost)}</b></div><div><span>Overhead ({d.overheadPct}% on direct)</span><b>{money(d.overhead)}</b></div><div><span>Estimate total</span><b>{money(d.total)}</b></div><div><span>Items</span><b>{d.lines.length}</b></div></div></Card>
  {error&&!imp&&!line&&!res&&!action&&<Alert type="error" message={error} showIcon/>}
  {d.issues.length>0&&<Alert type={d.issues.some((i:any)=>i.level==='error')?'error':'warning'} showIcon message={`${d.issues.length} rate analysis check(s)`} description={d.issues.slice(0,8).map((i:any)=>`${i.key}: ${i.text}`).join(' · ')}/>}
  {d.previous&&ed&&<Card className="card" title={`Variance explanation vs ${d.previous}`}><Form layout="vertical" initialValues={{varianceNote:d.varianceNote}} onFinish={(v)=>call(()=>api(`/estimates/${id}`,{method:'PATCH',body:{expectedVersion:d.version,varianceNote:v.varianceNote||''}}))}><Form.Item name="varianceNote" rules={[{required:true}]}><Input.TextArea rows={2} maxLength={5000} placeholder="Explain quantity, norm and rate changes from the approved estimate"/></Form.Item><Button htmlType="submit" loading={busy}>Save explanation</Button></Form></Card>}
  <Tabs activeKey={tab} onChange={setTab} items={[
   {key:'buildup',label:'Resource build-up',children:<Card className="card register-card" title="Items" extra={ed&&<Button icon={<PlusOutlined/>} onClick={()=>{lf.resetFields();setError('');setLine({});}}>Add item</Button>}>
    <Table rowKey="id" dataSource={d.lines} pagination={false} scroll={{x:1000}} expandable={{defaultExpandAllRows:true,expandedRowRender:(l:any)=><Space direction="vertical" style={{width:'100%'}}>
     <Table rowKey="id" size="small" pagination={false} dataSource={l.resources} locale={{emptyText:'No resources yet'}} columns={[
      {title:'Resource',render:(_,r:any)=><div className="vd-name"><b>{r.code} {r.name}</b><small>{titleStatus(r.resourceType)}</small></div>},
      {title:'Norm / unit',render:(_,r:any)=>r.productivity?`1 ÷ ${r.productivity} = ${r.norm}`:r.norm},{title:'Wastage',render:(_,r:any)=>`${r.wastagePct}%`},
      {title:'Qty (before → incl. wastage)',align:'right',render:(_,r:any)=>`${r.qtyBeforeWastage} → ${r.qty} ${r.uom}`},
      {title:'Rate',render:(_,r:any)=>r.rate==null?<Tag color="red">Missing rate</Tag>:<div className="vd-name"><b>{money(r.rate)} / {r.uom}</b><small>{r.fromMaster?`Master · ${fmt(r.rateDate)}`:'Manual'} · {r.rateSource}</small></div>},
      {title:'Cost',align:'right',render:(_,r:any)=>money(r.cost)},
      {title:'',width:80,render:(_,r:any)=>ed&&<Space size={2}><Button size="small" type="text" icon={<EditOutlined/>} onClick={()=>{rf.setFieldsValue({...r,rate:r.fromMaster?undefined:r.rate});setError('');setRes({...r,lineId:l.id});}}/><Button size="small" type="text" danger icon={<DeleteOutlined/>} onClick={()=>del(`/estimates/${id}/resources/${r.id}`,r.code)}/></Space>}]}/>
     {ed&&<Button size="small" icon={<PlusOutlined/>} onClick={()=>{rf.resetFields();rf.setFieldsValue({resourceType:'material',wastagePct:0});setError('');setRes({lineId:l.id});}}>Add resource</Button>}
     <small className="muted">Quantity source: {l.qtySource}. Direct {money(l.directCost)} + overhead {d.overheadPct}% = {money(l.amount)}; unit rate = amount ÷ {l.quantity} {l.uom}.</small></Space>}} columns={[
     {title:'Item',render:(_,l:any)=><div className="vd-name"><b>{l.key}</b><small>{l.description}</small></div>},{title:'WBS / site',render:(_,l:any)=>[l.wbs,l.site].filter(Boolean).join(' · ')||'—'},
     {title:'Quantity',align:'right',render:(_,l:any)=>`${l.quantity} ${l.uom}`},{title:'Direct cost',align:'right',render:(_,l:any)=>money(l.directCost)},
     {title:'Unit rate',align:'right',render:(_,l:any)=>money(l.unitRate)},{title:'Amount',align:'right',render:(_,l:any)=><b>{money(l.amount)}</b>},
     {title:'',width:80,render:(_,l:any)=>ed&&<Space size={2}><Button size="small" type="text" icon={<EditOutlined/>} onClick={()=>{lf.setFieldsValue({...l,quantity:Number(l.quantity)});setError('');setLine(l);}}/><Button size="small" type="text" danger icon={<DeleteOutlined/>} onClick={()=>del(`/estimates/${id}/lines/${l.id}`,l.key)}/></Space>}]}/></Card>},
   {key:'requirement',label:'Resource requirement',children:<Card className="card register-card" title="Resource requirement" extra={<Segmented value={group} onChange={(v)=>setGroup(v as string)} options={[{label:'By resource',value:'resource'},{label:'By WBS',value:'wbs'},{label:'By site',value:'site'}]}/>}>
    <Table rowKey={(r:any)=>`${r.group}-${r.code}`} size="small" loading={req.isLoading} dataSource={req.data?.items} pagination={false} scroll={{x:900}} columns={[
     ...(group!=='resource'?[{title:group==='wbs'?'WBS':'Site',dataIndex:'group',render:(v:string)=>v||'Unassigned'}]:[]),
     {title:'Resource',render:(_,r:any)=>`${r.code} ${r.name}`},{title:'Type',dataIndex:'type',render:(v:string)=>titleStatus(v)},
     {title:'Before wastage',align:'right',render:(_,r:any)=>`${r.qtyBeforeWastage} ${r.uom}`},{title:'Required',align:'right',render:(_,r:any)=><b>{r.qty} {r.uom}</b>},
     {title:'Rate basis',render:(_,r:any)=>r.missingRate?<Tag color="red">Missing</Tag>:`${money(r.rate)} · ${fmt(r.rateDate)} · ${r.rateSource}`},{title:'Cost',align:'right',render:(_,r:any)=>money(r.cost)}]}/></Card>},
   ...(d.previous?[{key:'variance',label:`Variance vs ${d.previous}`,children:<Card className="card" loading={variance.isLoading}>{variance.data&&<Space direction="vertical" style={{width:'100%'}}>
    <p>Total {money(variance.data.total.previous)} → {money(variance.data.total.current)} (<b>{Number(variance.data.total.diff)>=0?'+':''}{money(variance.data.total.diff)}</b>)</p>
    <Table rowKey="type" size="small" pagination={false} dataSource={variance.data.byType} columns={[{title:'Resource type',dataIndex:'type',render:(v:string)=>titleStatus(v)},{title:'Approved',align:'right',render:(_,r:any)=>money(r.previous)},{title:'This revision',align:'right',render:(_,r:any)=>money(r.current)},{title:'Difference',align:'right',render:(_,r:any)=>money(r.diff)}]}/>
    <Table rowKey="key" size="small" pagination={false} dataSource={variance.data.lines} locale={{emptyText:'No item changes'}} columns={[{title:'Item',render:(_,r:any)=>`${r.key} ${r.description}`},{title:'Change',dataIndex:'change',render:(v:string)=><Tag>{titleStatus(v)}</Tag>},{title:'Qty',render:(_,r:any)=>`${r.previousQty??'—'} → ${r.currentQty??'—'}`},{title:'Amount',align:'right',render:(_,r:any)=>`${money(r.previousAmount)} → ${money(r.currentAmount)}`},{title:'Difference',align:'right',render:(_,r:any)=>money(r.diff)}]}/></Space>}</Card>}]:[]),
   {key:'history',label:'Approval history',children:<Card className="card"><Timeline items={d.approvals.flatMap((a:any)=>a.tasks.map((t:any)=>({children:`${t.stage}: ${t.status} · ${t.decidedBy||'pending'} · ${t.note||''}`})))}/></Card>},
  ]}/>
  <Modal title={line?.id?`Edit ${line.key}`:'Add item'} open={!!line} onCancel={()=>setLine(null)} footer={null} width={640} destroyOnHidden>{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}<Form form={lf} layout="vertical" onFinish={saveLine}>
   <div className="receiving-fields"><Form.Item name="key" label="Item code" rules={[{required:true}]}><Input maxLength={40}/></Form.Item><Form.Item name="uom" label="UOM" rules={[{required:true}]}><Input maxLength={10}/></Form.Item><Form.Item name="quantity" label="Quantity" rules={[{required:true}]}><InputNumber min={0.001} precision={3} style={{width:'100%'}}/></Form.Item>
   <Form.Item name="wbsId" label="WBS"><Select allowClear showSearch optionFilterProp="label" options={d.wbs.map((w:any)=>({value:w.id,label:`${w.code} ${w.name}`}))}/></Form.Item><Form.Item name="siteId" label="Site"><Select allowClear options={d.sites.map((s:any)=>({value:s.id,label:s.code}))}/></Form.Item></div>
   <Form.Item name="description" label="Description" rules={[{required:true}]}><Input maxLength={500}/></Form.Item><Form.Item name="qtySource" label="Quantity source" rules={[{required:true}]}><Input maxLength={200} placeholder="Client BOQ item / drawing take-off / WBS"/></Form.Item><Button type="primary" htmlType="submit" loading={busy}>Save</Button></Form></Modal>
  <Modal title={res?.id?`Edit ${res.code}`:'Add resource'} open={!!res} onCancel={()=>setRes(null)} footer={null} width={640} destroyOnHidden>{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}<Form form={rf} layout="vertical" onFinish={saveRes}>
   <div className="receiving-fields"><Form.Item name="resourceType" label="Type"><Select options={TYPES.map(t=>({value:t,label:titleStatus(t)}))}/></Form.Item><Form.Item name="code" label="Resource code" rules={[{required:true}]}><AutoComplete maxLength={40} filterOption={(i,o)=>String(o?.label??'').toUpperCase().includes(i.toUpperCase())} options={d.rates.map((r:any)=>({value:r.code,label:`${r.code} — ${r.name} (${r.uom})`}))}/></Form.Item>
   <Form.Item name="name" label="Name (if not in master)"><Input maxLength={200}/></Form.Item><Form.Item name="uom" label="UOM (if not in master)"><Input maxLength={10}/></Form.Item>
   <Form.Item name="norm" label="Norm per unit of work"><InputNumber min={0} precision={6} style={{width:'100%'}}/></Form.Item><Form.Item name="productivity" label="or Productivity (work per resource unit)"><InputNumber min={0} precision={6} style={{width:'100%'}}/></Form.Item>
   <Form.Item name="wastagePct" label="Wastage %"><InputNumber min={0} max={100} style={{width:'100%'}}/></Form.Item><Form.Item name="rate" label="Manual rate (blank = master)"><InputNumber min={0} precision={4} style={{width:'100%'}}/></Form.Item></div>
   <Form.Item name="rateSource" label="Manual rate basis"><Input maxLength={300} placeholder="Quote / analysis reference"/></Form.Item><Button type="primary" htmlType="submit" loading={busy}>Save</Button></Form></Modal>
  <Modal title="Import resource build-up (CSV)" open={imp} onCancel={()=>setImp(false)} footer={null} destroyOnHidden>{error&&<Alert type="error" message={<pre style={{whiteSpace:'pre-wrap',margin:0,fontFamily:'inherit'}}>{error}</pre>} style={{marginBottom:12}}/>}
   <p className="muted">Columns: item_code, description, uom, quantity, qty_source, wbs_code, resource_type, resource_code, resource_name, resource_uom, norm, productivity, wastage_pct. One row per resource; every row is validated and nothing is imported if any row fails.</p>
   <Upload beforeUpload={(f)=>{setFile(f);return false;}} maxCount={1} accept=".csv"><Button icon={<UploadOutlined/>}>Choose CSV</Button></Upload><Button type="primary" style={{marginTop:12}} disabled={!file} loading={busy} onClick={doImport}>Import</Button></Modal>
  <Modal title={names[action]} open={!!action} onCancel={()=>setAction('')} footer={null} destroyOnHidden>{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}<Form layout="vertical" onFinish={(v)=>call(()=>api(`/estimates/${id}/transitions`,{method:'POST',body:{action,expectedVersion:d.version,note:v.note||''}}),()=>setAction(''))}><Form.Item name="note" label="Note" rules={['return','reject'].includes(action)?[{required:true}]:[]}><Input.TextArea rows={3} maxLength={2000}/></Form.Item><Button type="primary" htmlType="submit" loading={busy}>Confirm</Button></Form></Modal>
 </Space>;
}

export function RateMaster(){
 const {entity}=useCtx();const {message}=App.useApp();const qc=useQueryClient();const [text,setText]=useState(''),[type,setType]=useState('all'),[open,setOpen]=useState(false),[error,setError]=useState(''),[busy,setBusy]=useState(false);const [op,setOp]=useState(newKey);
 const q=useQuery({queryKey:['resource-rates',entity?.id],queryFn:()=>api(`/resource-rates${entity?`?entity=${entity.id}`:''}`)});
 const rows:any[]=q.data?.items??[];const latest=rows.filter((r,i)=>rows.findIndex(x=>x.code===r.code)===i);const visible=searchRows(type==='all'?latest:latest.filter(r=>r.resourceType===type),text);
 const create=async(v:any)=>{setBusy(true);setError('');try{await api('/resource-rates',{method:'POST',body:{...v,rate:String(v.rate),entityId:entity?.id},idempotencyKey:op});setOp(newKey());setOpen(false);message.success('Rate recorded');qc.invalidateQueries({queryKey:['resource-rates']});}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const can=!!entity&&(q.data?.permissions.createEntities??[]).includes(entity.id);
 return <Space direction="vertical" size="middle" className="receiving-workspace">
  <PageHeader title="Resources & Rate Analysis" sub="Dated resource rate master (material, labour, equipment, subcontract). New rates add a dated row; approved estimates keep the rate they snapshotted." actions={<Space wrap><Link to={BASE}><Button>Estimates</Button></Link>{can&&<Button type="primary" icon={<PlusOutlined/>} onClick={()=>{setError('');setOpen(true);}}>Add / revise rate</Button>}</Space>}/>
  <RegisterOverview loading={q.isLoading} metrics={TYPES.map((t,i)=>({label:titleStatus(t),value:latest.filter(r=>r.resourceType===t).length,hint:'Resources with a current rate',tone:(['blue','green','amber','slate'] as const)[i]}))}/>
  <Card className="card register-card">{q.isError&&<Alert type="error" message={errorText(q.error)}/>}<RegisterToolbar title="Current rates" count={visible.length} text={text} onSearch={setText} onRefresh={()=>q.refetch()} loading={q.isFetching}><Select aria-label="Resource type" value={type} onChange={setType} style={{minWidth:160}} options={[{value:'all',label:'All types'},...TYPES.map(t=>({value:t,label:titleStatus(t)}))]}/></RegisterToolbar>
   <Table rowKey="id" loading={q.isLoading} dataSource={visible} scroll={{x:900}} pagination={{pageSize:25,hideOnSinglePage:true}} expandable={{expandedRowRender:(r:any)=><Table rowKey="id" size="small" pagination={false} dataSource={rows.filter(x=>x.code===r.code)} columns={[{title:'Effective from',render:(_,x:any)=>fmt(x.effectiveFrom)},{title:'Rate',align:'right',render:(_,x:any)=>money(x.rate)},{title:'Source',dataIndex:'source'},{title:'By',dataIndex:'createdBy'}]}/>}} columns={[
    {title:'Resource',render:(_,r:any)=><div className="vd-name"><b>{r.code}</b><small>{r.name}</small></div>},{title:'Type',dataIndex:'resourceType',render:(v:string)=>titleStatus(v)},
    {title:'Rate',align:'right',render:(_,r:any)=><b>{money(r.rate)} / {r.uom}</b>},{title:'Effective from',render:(_,r:any)=>fmt(r.effectiveFrom)},{title:'Basis',dataIndex:'source'}]}/></Card>
  <Modal title="Add / revise rate" open={open} onCancel={()=>setOpen(false)} footer={null} destroyOnHidden>{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}<Form layout="vertical" onFinish={create} initialValues={{resourceType:'material'}}>
   <div className="receiving-fields"><Form.Item name="resourceType" label="Type"><Select options={TYPES.map(t=>({value:t,label:titleStatus(t)}))}/></Form.Item><Form.Item name="code" label="Code" rules={[{required:true}]}><Input maxLength={40}/></Form.Item>
   <Form.Item name="name" label="Name" rules={[{required:true}]}><Input maxLength={200}/></Form.Item><Form.Item name="uomId" label="UOM" rules={[{required:true}]}><Select showSearch optionFilterProp="label" options={(q.data?.uoms??[]).map((u:any)=>({value:u.id,label:u.code}))}/></Form.Item>
   <Form.Item name="rate" label="Rate (₹)" rules={[{required:true}]}><InputNumber min={0} precision={4} style={{width:'100%'}}/></Form.Item><Form.Item name="effectiveFrom" label="Effective from" rules={[{required:true}]}><Input type="date"/></Form.Item></div>
   <Form.Item name="source" label="Rate basis / source" rules={[{required:true}]}><Input maxLength={300} placeholder="PO average, labour notification, hire quote…"/></Form.Item><Button type="primary" htmlType="submit" loading={busy}>Save</Button></Form></Modal>
 </Space>;
}

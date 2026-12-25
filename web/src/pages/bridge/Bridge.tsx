import {useState} from 'react';
import { Alert, App, Button, Card, Descriptions, Empty, Form, Input, InputNumber, Modal, Progress, Select, Space, Tag, Timeline, Tooltip } from 'antd';
import { Table } from '../../components/DataTable';
import {MinusCircleOutlined,PlusOutlined,SafetyCertificateOutlined,WarningOutlined} from '@ant-design/icons';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {Link,useNavigate,useParams} from 'react-router-dom';
import {api,errorText} from '../../lib/api';
import {useCtx,useRecordContext} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import DocSteps from '../../components/DocSteps';
import RegisterOverview,{RegisterToolbar,searchRows,titleStatus} from '../../components/RegisterOverview';
import { PrintButton } from '../../components/PrintDoc';

type Mode='structures'|'piling'|'bbs'|'prestressing'|'launching';
const fmt=(v?:string|null)=>v?new Date(v+'T00:00:00').toLocaleDateString('en-IN',{day:'2-digit',month:'short',year:'2-digit'}):'—';
const label=(v:string)=>titleStatus(v);
const rec=(e:any,s:string)=>(e.records??[]).find((r:any)=>r.stage===s);
const TITLES:Record<Mode,[string,string]>={structures:['Spans, Piers & Abutments','Bridge structure register — foundations, piles, wells, pile caps, piers, pier caps, abutments, bearings, spans, girders and deck with stage-wise progress.'],
 piling:['Piling register','Bore log, founding level vs design, cage, concreting volumes and integrity tests per pile; deviations need IE approval.'],
 bbs:['Bar Bending Schedule','PM-approved BBS per element (IS 2502 shapes, d²/162 kg/m) and approved steel by diameter.'],
 prestressing:['Prestressing & grouting','Cable-wise jacking, theoretical vs measured elongation (±5%), jack calibration and grouting tests.'],
 launching:['Girder casting & launching','Casting bed → stressing → grouting → launching with the 28-day strength gate.']};

export function BridgeRegister({mode}:{mode:Mode}){
 const {project}=useCtx();const nav=useNavigate();const qc=useQueryClient();const {message}=App.useApp();
 const [text,setText]=useState(''),[open,setOpen]=useState(false),[error,setError]=useState(''),[busy,setBusy]=useState(false);const [form]=Form.useForm();
 const q=useQuery({queryKey:['project-bridge',project?.id],enabled:!!project,queryFn:()=>api(`/project-bridge/${project!.id}`)});
 const details=useQuery({queryKey:['project-bridge',project?.id,'details',mode],enabled:!!q.data&&mode!=='structures'&&mode!=='bbs',queryFn:async()=>{
  const want=q.data.items.filter((e:any)=>mode==='piling'?e.type==='pile':e.type==='girder');return Promise.all(want.map((e:any)=>api(`/structure-elements/${e.id}`)));}});
 if(!project)return <Card className="card"><Empty description="Select a project in the context switcher"/></Card>;
 const d=q.data;const all:any[]=d?.items??[];
 const create=async(v:any)=>{setBusy(true);setError('');try{const design:any={};(v.designKv??[]).forEach((x:any)=>{if(x?.k)design[x.k]=isNaN(Number(x.v))?x.v:Number(x.v);});
  const r=await api(`/project-bridge/${project.id}/elements`,{method:'POST',body:{elementType:v.elementType,code:v.code,name:v.name,chainage:v.chainage,spanLengthM:v.spanLengthM==null?null:String(v.spanLengthM),parentId:v.parentId||null,wbsId:v.wbsId||null,drawingId:v.drawingId||null,design}});
  setOpen(false);message.success(`${r.code} added`);qc.invalidateQueries({queryKey:['project-bridge']});}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const [title,sub]=TITLES[mode];
 const items=mode==='structures'?all:mode==='bbs'?all.filter((e:any)=>!['pile','bearing','expansion_joint'].includes(e.type)||true):(details.data??[]);
 const visible=searchRows(items,text);
 const flagged=all.filter(e=>e.flags>0).length;
 const pileCols=[{title:'Pile',render:(_:any,e:any)=><Link to={`/projects/structures/${e.id}`}><b>{e.code}</b></Link>},{title:'Group',dataIndex:'parent'},
  {title:'Dia / design founding',render:(_:any,e:any)=>`${e.design?.dia_mm??'—'} mm · ${e.design?.founding_level??'—'} m`},
  {title:'Actual founding',render:(_:any,e:any)=>{const b=rec(e,'boring');return b?<span>{b.data.actual_founding_level} m {b.ieApprovalRef&&<Tooltip title={`IE approval ${b.ieApprovalRef}`}><SafetyCertificateOutlined/></Tooltip>}</span>:'—';}},
  {title:'Concrete theo. / actual',render:(_:any,e:any)=>{const c=rec(e,'concreting');return c?`${c.data.theoretical_m3} / ${c.data.actual_m3} m³ (${c.data.overconsumption_pct}%)`:'—';}},
  {title:'Integrity',render:(_:any,e:any)=>{const t=rec(e,'integrity_test');return t?<Tag color={t.data.result==='ok'?'green':'red'}>{t.data.method} · {t.data.result}</Tag>:'—';}},
  {title:'Progress',render:(_:any,e:any)=><Progress percent={e.progress.percent} size="small" style={{width:120}}/>},{title:'Flags',render:(_:any,e:any)=>e.flags?<Tag color="orange" icon={<WarningOutlined/>}>{e.flags}</Tag>:'—'}];
 const girderCols=mode==='prestressing'?[{title:'Girder',render:(_:any,e:any)=><Link to={`/projects/structures/${e.id}`}><b>{e.code}</b></Link>},
  {title:'Stressed',render:(_:any,e:any)=>fmt(rec(e,'stressing')?.completedOn)},{title:'Jack calibration',render:(_:any,e:any)=>rec(e,'stressing')?.data.jack_calibration_ref??'—'},
  {title:'Cables (Δ elongation)',render:(_:any,e:any)=>(rec(e,'stressing')?.data.cables??[]).map((c:any)=><Tag key={c.cable} color={Math.abs(Number(c.difference_pct))>5?'red':'default'}>{c.cable} {c.difference_pct}%</Tag>)},
  {title:'Grouted',render:(_:any,e:any)=>{const g=rec(e,'grouting');return g?`${fmt(g.completedOn)} · flow ${g.data.flow_cone_s}s · ${g.data.cube_strength_mpa} MPa`:'—';}}]
  :[{title:'Girder',render:(_:any,e:any)=><Link to={`/projects/structures/${e.id}`}><b>{e.code}</b></Link>},{title:'Span',render:(_:any,e:any)=>e.spanLengthM?`${e.spanLengthM} m`:'—'},
  ...['casting','stressing','grouting','launching'].map(s=>({title:label(s),render:(_:any,e:any)=>{const r=rec(e,s);return r?<Tag color="green">{fmt(r.completedOn)}</Tag>:e.progress.next===s?<Tag color="gold">Next</Tag>:<Tag>Pending</Tag>;}})),
  {title:'28-day cube',render:(_:any,e:any)=>{const c=rec(e,'casting')?.data.cube_28d_mpa;const need=e.design?.required_strength_mpa;return c==null?'—':<Tag color={need&&Number(c)<Number(need)?'red':'green'}>{c} / {need??'—'} MPa</Tag>;}}];
 return <Space direction="vertical" size="middle" className="receiving-workspace">
  <PageHeader title={title} sub={`${project.code} · ${sub}`} actions={d?.permissions.element&&mode!=='bbs'&&<Button type="primary" icon={<PlusOutlined/>} onClick={()=>{form.resetFields();form.setFieldsValue({elementType:mode==='piling'?'pile':['prestressing','launching'].includes(mode)?'girder':'pier',designKv:mode==='piling'?[{k:'dia_mm'},{k:'founding_level'},{k:'design_length_m'}]:['prestressing','launching'].includes(mode)?[{k:'required_strength_mpa'}]:[]});setError('');setOpen(true);}}>Add {mode==='piling'?'pile':['prestressing','launching'].includes(mode)?'girder':'element'}</Button>}/>
  {q.isError&&<Alert type="error" message={errorText(q.error)}/>}
  <RegisterOverview loading={q.isLoading} metrics={mode==='bbs'?[
   {label:'Elements with approved BBS',value:all.length,hint:'Structure elements',tone:'blue'},
   ...(d?.steel??[]).slice(0,3).map((s:any,i:number)=>({label:`Ø${s.diaMm} mm steel`,value:`${s.mt} MT`,hint:`${Number(s.lengthM).toLocaleString('en-IN')} m approved`,tone:(['green','amber','slate'] as const)[i]}))]:[
   {label:'Elements',value:all.length,hint:'Registered',tone:'blue'},
   {label:'Completed',value:all.filter(e=>e.progress.percent===100).length,hint:'All planned stages',tone:'green'},
   {label:'Records to verify',value:all.reduce((n,e)=>n+e.unverified,0),hint:'QA verification pending',tone:'amber'},
   {label:'Flagged elements',value:flagged,hint:'Deviations recorded',tone:'slate'}]}/>
  <Card className="card register-card"><RegisterToolbar exportRows={visible} title={title} count={visible.length} text={text} onSearch={setText} onRefresh={()=>{q.refetch();details.refetch();}} loading={q.isFetching||details.isFetching}/>
   {mode==='structures'&&<Table rowKey="id" loading={q.isLoading} dataSource={visible} scroll={{x:1000}} pagination={{pageSize:25,hideOnSinglePage:true}} columns={[
    {title:'Element',render:(_,e:any)=><div className="vd-name"><Link to={`/projects/structures/${e.id}`}><b>{e.code}</b></Link><small>{label(e.type)}{e.name?` · ${e.name}`:''}</small></div>},
    {title:'Parent',dataIndex:'parent',render:(v:string)=>v||'—'},{title:'Chainage / span',render:(_,e:any)=>[e.chainage,e.spanLengthM&&`${e.spanLengthM} m`].filter(Boolean).join(' · ')||'—'},
    {title:'WBS / drawing',render:(_,e:any)=>[e.wbs,e.drawing].filter(Boolean).join(' · ')||'—'},{title:'Next stage',render:(_,e:any)=>e.progress.next?label(e.progress.next):<Tag color="green">Complete</Tag>},
    {title:'Progress',render:(_,e:any)=><Progress percent={e.progress.percent} size="small" style={{width:120}}/>},
    {title:'',render:(_,e:any)=><Space size={4}>{e.flags>0&&<Tag color="orange" icon={<WarningOutlined/>}>{e.flags}</Tag>}{e.unverified>0&&<Tag color="gold">{e.unverified} to verify</Tag>}</Space>}]}/>}
   {mode==='bbs'&&<><Table rowKey="id" loading={q.isLoading} dataSource={visible} pagination={{pageSize:25,hideOnSinglePage:true}} columns={[
    {title:'Element',render:(_,e:any)=><div className="vd-name"><Link to={`/projects/structures/${e.id}`}><b>{e.code}</b></Link><small>{label(e.type)}</small></div>},{title:'Drawing',dataIndex:'drawing',render:(v:string)=>v||'—'},
    {title:'',render:(_,e:any)=><Link to={`/projects/structures/${e.id}#bbs`}><Button size="small">BBS</Button></Link>}]}/>
    {(d?.steel??[]).length>0&&<Table style={{marginTop:16}} size="small" rowKey="diaMm" pagination={false} dataSource={d.steel} columns={[{title:'Diameter',render:(_,s:any)=>`Ø${s.diaMm} mm`},{title:'Length (m)',dataIndex:'lengthM',align:'right'},{title:'Weight (kg)',dataIndex:'kg',align:'right'},{title:'MT',dataIndex:'mt',align:'right'}]}/>}</>}
   {mode==='piling'&&<Table rowKey="id" loading={details.isLoading} dataSource={visible} scroll={{x:1100}} pagination={{pageSize:25,hideOnSinglePage:true}} columns={pileCols}/>}
   {['prestressing','launching'].includes(mode)&&<Table rowKey="id" loading={details.isLoading} dataSource={visible} scroll={{x:1000}} pagination={{pageSize:25,hideOnSinglePage:true}} columns={girderCols}/>}
  </Card>
  <Modal title="Add structure element" open={open} onCancel={()=>setOpen(false)} footer={null} width={680} destroyOnHidden>{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}<Form form={form} layout="vertical" onFinish={create}>
   <div className="receiving-fields"><Form.Item name="elementType" label="Type" rules={[{required:true}]}><Select options={(d?.types??[]).map((t:string)=>({value:t,label:label(t)}))}/></Form.Item><Form.Item name="code" label="Code" rules={[{required:true}]}><Input maxLength={40} placeholder="P3-P1"/></Form.Item><Form.Item name="name" label="Description"><Input maxLength={200}/></Form.Item>
   <Form.Item name="parentId" label="Part of"><Select allowClear showSearch optionFilterProp="label" options={all.map((e:any)=>({value:e.id,label:`${e.code} (${label(e.type)})`}))}/></Form.Item><Form.Item name="chainage" label="Chainage"><Input maxLength={30}/></Form.Item><Form.Item name="spanLengthM" label="Span length (m)"><InputNumber min={0} style={{width:'100%'}}/></Form.Item>
   <Form.Item name="wbsId" label="WBS"><Select allowClear showSearch optionFilterProp="label" options={(d?.wbs??[]).map((w:any)=>({value:w.id,label:w.code}))}/></Form.Item><Form.Item name="drawingId" label="Drawing"><Select allowClear showSearch optionFilterProp="label" options={(d?.drawings??[]).map((w:any)=>({value:w.id,label:w.number}))}/></Form.Item></div>
   <Form.List name="designKv">{(f,{add,remove})=><><div className="field-label">Design parameters</div>{f.map(x=><Space key={x.key} align="baseline"><Form.Item name={[x.name,'k']}><Input placeholder="parameter" style={{width:200}}/></Form.Item><Form.Item name={[x.name,'v']}><Input placeholder="value" style={{width:160}}/></Form.Item><MinusCircleOutlined onClick={()=>remove(x.name)}/></Space>)}<Button type="dashed" size="small" icon={<PlusOutlined/>} onClick={()=>add()} style={{marginBottom:12}}>Add parameter</Button></>}</Form.List>
   <Button type="primary" htmlType="submit" loading={busy}>Add</Button></Form></Modal>
 </Space>;
}

const STAGE_FIELDS:Record<string,[string,string,string][]>={
 boring:[['actual_founding_level','Actual founding level (m)','num'],['rig','Rig','text'],['rock_socket_m','Rock socket (m)','num']],
 concreting:[['grade','Concrete grade','text'],['theoretical_m3','Theoretical volume (m³)','num'],['actual_m3','Actual volume (m³)','num'],['slump_mm','Slump (mm)','num'],['cube_ids','Cube IDs','text']],
 integrity_test:[['method','Method (PIT / CSL)','text'],['result','Result (ok / defect)','text']],
 casting:[['bed','Casting bed','text'],['grade','Concrete grade','text'],['cube_7d_mpa','7-day cube (MPa)','num'],['cube_28d_mpa','28-day cube (MPa)','num']],
 stressing:[['jack_calibration_ref','Jack calibration certificate','text']],
 grouting:[['flow_cone_s','Flow-cone (s)','num'],['bleeding_pct','Bleeding (%)','num'],['cube_strength_mpa','Grout cube (MPa)','num']],
 launching:[['span','Span position','text'],['method','Method','text'],['bearing','Bearing placed','text']],
};

export function ElementDetail(){
 const {id}=useParams();const qc=useQueryClient();const {message}=App.useApp();
 const q=useQuery({queryKey:['structure-element',id],queryFn:()=>api(`/structure-elements/${id}`)});const e=q.data;
 useRecordContext(e?.id,e?.projectId,undefined,e?.entityId);
 const [stage,setStage]=useState(''),[upd,setUpd]=useState<any>(null),[bbsOpen,setBbsOpen]=useState(false),[error,setError]=useState(''),[busy,setBusy]=useState(false);const [form]=Form.useForm();
 if(q.isError)return <Alert type="error" message={errorText(q.error)}/>;if(!e)return <Card loading/>;
 const perm=e.permissions??{};
 const refresh=(r:any)=>{qc.setQueryData(['structure-element',id],r);qc.invalidateQueries({queryKey:['project-bridge']});};
 const call=async(fn:()=>Promise<any>,done:()=>void)=>{setBusy(true);setError('');try{refresh(await fn());done();}catch(x){setError(errorText(x));}finally{setBusy(false);}};
 const save=(v:any)=>{const data:any={};(STAGE_FIELDS[stage]??[]).forEach(([k,,t])=>{if(v[k]!==undefined&&v[k]!==null&&v[k]!=='')data[k]=t==='num'?Number(v[k]):v[k];});
  if(stage==='boring')data.strata=(v.strata??[]).map((s:any)=>({from_m:Number(s.from_m),to_m:Number(s.to_m),soil:s.soil}));
  if(stage==='stressing')data.cables=(v.cables??[]).map((c:any)=>({cable:c.cable,strands:Number(c.strands),jack_force_kn:Number(c.jack_force_kn||0),theoretical_mm:Number(c.theoretical_mm),measured_mm:Number(c.measured_mm)}));
  call(()=>api(`/structure-elements/${id}/stages`,{method:'POST',body:{stage,completedOn:v.completedOn,reference:v.reference||'',ieApprovalRef:v.ieApprovalRef||'',remarks:v.remarks||'',data}}),()=>{setStage('');message.success('Stage recorded');});};
 const verify=(r:any)=>call(()=>api(`/structure-elements/${id}/records/${r.id}/verify`,{method:'POST',body:{}}),()=>message.success('Verified'));
 const createBbs=(v:any)=>{setBusy(true);setError('');api(`/structure-elements/${id}/bbs`,{method:'POST',body:{lines:v.lines??[]}}).then(()=>{setBbsOpen(false);q.refetch();message.success('BBS drafted');}).catch(x=>setError(errorText(x))).finally(()=>setBusy(false));};
 return <Space direction="vertical" size="middle" className="receiving-workspace">
  <PageHeader docTitle={`${e.code} · Structure`} title={<>{e.code} <Tag>{label(e.type)}</Tag></>} sub={[e.name,e.parent&&`part of ${e.parent}`,e.chainage&&`Ch ${e.chainage}`,e.wbs&&`WBS ${e.wbs}`,e.drawing&&`Drawing ${e.drawing}`].filter(Boolean).join(' · ')} actions={<Space wrap><Link to="/projects/structures"><Button>Register</Button></Link>{perm.record&&e.progress.next&&<Button type="primary" onClick={()=>{form.resetFields();setError('');setStage(e.progress.next);}}>Record {label(e.progress.next)}</Button>}{perm.bbs&&!['pile','bearing','expansion_joint'].includes(e.type)&&<Button onClick={()=>{setError('');setBbsOpen(true);}}>New BBS</Button>}</Space>}/>
  <Card className="card doc-top"><DocSteps steps={e.stages.map((s:string)=>({key:s,label:label(s)}))} status={e.progress.next??e.stages[e.stages.length-1]}/></Card>
  {Object.keys(e.design??{}).length>0&&<Card className="card" title="Design parameters"><Descriptions size="small" column={{xs:1,sm:3}} items={Object.entries(e.design).map(([k,v])=>({key:k,label:label(k),children:String(v)}))}/></Card>}
  <Card className="card" title="Stage records">{e.records.length===0?<Empty description="No stage recorded yet"/>:<Timeline items={e.records.map((r:any)=>({color:r.flags.length?'orange':r.verifiedAt?'green':'blue',children:<div>
   <Space wrap><b>{label(r.stage)}</b><span>{fmt(r.completedOn)}</span>{r.reference&&<Tag>{r.reference}</Tag>}{r.ieApprovalRef&&<Tag color="purple">IE {r.ieApprovalRef}</Tag>}{r.verifiedAt?<Tag color="green">Verified · {r.verifiedBy}</Tag>:perm.verify?<Button size="small" onClick={()=>verify(r)}>Verify</Button>:<Tag color="gold">Awaiting QA</Tag>}{!r.verifiedAt&&perm.record&&<Button size="small" type="link" onClick={()=>{setError('');setUpd(r);}}>Add results</Button>}</Space>
   {r.flags.map((f:string)=><Alert key={f} style={{marginTop:6}} type="warning" showIcon message={f}/>)}
   <Descriptions style={{marginTop:6}} size="small" column={{xs:1,sm:3}} items={Object.entries(r.data).filter(([k])=>!['strata','cables'].includes(k)).map(([k,v])=>({key:k,label:label(k),children:String(v)}))}/>
   {r.data.strata&&<Table size="small" rowKey="from_m" pagination={false} dataSource={r.data.strata} columns={[{title:'From (m)',dataIndex:'from_m'},{title:'To (m)',dataIndex:'to_m'},{title:'Strata',dataIndex:'soil'}]}/>}
   {r.data.cables&&<Table size="small" rowKey="cable" pagination={false} dataSource={r.data.cables} columns={[{title:'Cable',dataIndex:'cable'},{title:'Strands',dataIndex:'strands'},{title:'Theoretical (mm)',dataIndex:'theoretical_mm'},{title:'Measured (mm)',dataIndex:'measured_mm'},{title:'Δ %',render:(_,c:any)=><Tag color={Math.abs(Number(c.difference_pct))>5?'red':'green'}>{c.difference_pct}%</Tag>}]}/>}
   <small className="muted">{r.by}{r.remarks?` · ${r.remarks}`:''}</small></div>}))}/>}</Card>
  {e.bbs.length>0&&<Card className="card" id="bbs" title="Bar bending schedules"><Table rowKey="id" size="small" pagination={false} dataSource={e.bbs} columns={[{title:'BBS',render:(_,b:any)=><Link to={`/projects/bbs/${b.id}`}>{b.documentNo}</Link>},{title:'Revision',dataIndex:'revision'},{title:'Steel (kg)',dataIndex:'totalKg',align:'right'},{title:'Status',render:(_,b:any)=><Tag color={b.status==='approved'?'green':b.status==='superseded'?'default':'blue'}>{label(b.status)}</Tag>}]}/></Card>}
  <Modal title={`Record ${label(stage)}`} open={!!stage} onCancel={()=>setStage('')} footer={null} width={720} destroyOnHidden>{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}<Form form={form} layout="vertical" onFinish={save}>
   <div className="receiving-fields"><Form.Item name="completedOn" label="Completed on" rules={[{required:true}]}><Input type="date"/></Form.Item><Form.Item name="reference" label="Pour card / DPR / report ref"><Input maxLength={200}/></Form.Item><Form.Item name="ieApprovalRef" label="IE / AE approval ref (for deviations)"><Input maxLength={200}/></Form.Item>
   {(STAGE_FIELDS[stage]??[]).map(([k,l,t])=><Form.Item key={k} name={k} label={l}>{t==='num'?<InputNumber style={{width:'100%'}}/>:<Input/>}</Form.Item>)}</div>
   {stage==='boring'&&<Form.List name="strata" initialValue={[{from_m:0}]}>{(f,{add,remove})=><><div className="field-label">Bore log (continuous from 0 m)</div>{f.map(x=><Space key={x.key} align="baseline"><Form.Item name={[x.name,'from_m']} rules={[{required:true}]}><InputNumber placeholder="From m"/></Form.Item><Form.Item name={[x.name,'to_m']} rules={[{required:true}]}><InputNumber placeholder="To m"/></Form.Item><Form.Item name={[x.name,'soil']} rules={[{required:true}]}><Input placeholder="Strata description" style={{width:240}}/></Form.Item><MinusCircleOutlined onClick={()=>remove(x.name)}/></Space>)}<Button size="small" type="dashed" icon={<PlusOutlined/>} onClick={()=>add()} style={{marginBottom:12}}>Add layer</Button></>}</Form.List>}
   {stage==='stressing'&&<Form.List name="cables" initialValue={[{}]}>{(f,{add,remove})=><><div className="field-label">Cables</div>{f.map(x=><Space key={x.key} align="baseline" wrap><Form.Item name={[x.name,'cable']} rules={[{required:true}]}><Input placeholder="Cable" style={{width:80}}/></Form.Item><Form.Item name={[x.name,'strands']} rules={[{required:true}]}><InputNumber placeholder="Strands"/></Form.Item><Form.Item name={[x.name,'jack_force_kn']}><InputNumber placeholder="Force kN"/></Form.Item><Form.Item name={[x.name,'theoretical_mm']} rules={[{required:true}]}><InputNumber placeholder="Theo. mm"/></Form.Item><Form.Item name={[x.name,'measured_mm']} rules={[{required:true}]}><InputNumber placeholder="Measured mm"/></Form.Item><MinusCircleOutlined onClick={()=>remove(x.name)}/></Space>)}<Button size="small" type="dashed" icon={<PlusOutlined/>} onClick={()=>add()} style={{marginBottom:12}}>Add cable</Button></>}</Form.List>}
   <Form.Item name="remarks" label="Remarks"><Input maxLength={1000}/></Form.Item><Button type="primary" htmlType="submit" loading={busy}>Record</Button></Form></Modal>
  <Modal title={`Add results · ${label(upd?.stage??'')}`} open={!!upd} onCancel={()=>setUpd(null)} footer={null} destroyOnHidden>{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}<Form layout="vertical" onFinish={(v)=>{const data:any={};Object.entries(v).forEach(([k,x])=>{if(x!==undefined&&x!==null&&x!=='')data[k]=typeof x==='number'?x:x;});call(()=>api(`/structure-elements/${id}/records/${upd.id}/update`,{method:'POST',body:{data}}),()=>setUpd(null));}}>
   <p className="muted">Only blank values can be added (e.g. 28-day cubes); recorded values are kept.</p>{(STAGE_FIELDS[upd?.stage]??[]).filter(([k])=>upd?.data[k]==null).map(([k,l,t])=><Form.Item key={k} name={k} label={l}>{t==='num'?<InputNumber style={{width:'100%'}}/>:<Input/>}</Form.Item>)}<Button type="primary" htmlType="submit" loading={busy}>Save</Button></Form></Modal>
  <Modal title="New bar bending schedule" open={bbsOpen} onCancel={()=>setBbsOpen(false)} footer={null} width={900} destroyOnHidden>{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}<Form layout="vertical" onFinish={createBbs} initialValues={{lines:[{dia_mm:16,members:1}]}}>
   <Form.List name="lines">{(f,{add,remove})=><>{f.map(x=><Space key={x.key} align="baseline" wrap><Form.Item name={[x.name,'bar_mark']} rules={[{required:true}]}><Input placeholder="Bar mark" style={{width:90}}/></Form.Item><Form.Item name={[x.name,'dia_mm']} rules={[{required:true}]}><Select style={{width:90}} options={[8,10,12,16,20,25,28,32,36,40].map(n=>({value:n,label:`Ø${n}`}))}/></Form.Item><Form.Item name={[x.name,'shape_code']}><Input placeholder="Shape" style={{width:70}}/></Form.Item><Form.Item name={[x.name,'members']} rules={[{required:true}]}><InputNumber min={1} placeholder="Members"/></Form.Item><Form.Item name={[x.name,'bars_per_member']} rules={[{required:true}]}><InputNumber min={1} placeholder="Bars/member"/></Form.Item><Form.Item name={[x.name,'cut_length_mm']} rules={[{required:true}]}><InputNumber min={100} placeholder="Cut length mm"/></Form.Item><MinusCircleOutlined onClick={()=>remove(x.name)}/></Space>)}<Button type="dashed" icon={<PlusOutlined/>} onClick={()=>add({members:1})} style={{marginBottom:12}}>Add bar mark</Button></>}</Form.List>
   <Button type="primary" htmlType="submit" loading={busy}>Save draft</Button></Form></Modal>
 </Space>;
}

export function BbsDetail(){
 const {id}=useParams();const qc=useQueryClient();const {message}=App.useApp();const [action,setAction]=useState(''),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const q=useQuery({queryKey:['bbs',id],queryFn:()=>api(`/bbs/${id}`)});const b=q.data;useRecordContext(b?.id,b?.projectId,undefined,b?.entityId);
 if(q.isError)return <Alert type="error" message={errorText(q.error)}/>;if(!b)return <Card loading/>;
 const run=async(v:any)=>{setBusy(true);setError('');try{qc.setQueryData(['bbs',id],await api(`/bbs/${id}/transitions`,{method:'POST',body:{action,expectedVersion:b.version,note:v.note||''}}));setAction('');message.success('Updated');}catch(x){setError(errorText(x));}finally{setBusy(false);}};
 return <Space direction="vertical" size="middle" className="receiving-workspace"><PageHeader docTitle={`${b.documentNo} · BBS`} title={<>{b.documentNo} <Tag color={b.status==='approved'?'green':'blue'}>{label(b.status)}</Tag></>} sub={`${b.element} · rev ${b.revision}${b.drawing?` · ${b.drawing}`:''} · ${Number(b.totalKg).toLocaleString('en-IN')} kg`} actions={<Space wrap><PrintButton to={`/print/bbs/${id}`} label="BBS PDF"/><Link to={`/projects/structures/${b.elementId}`}><Button>Element</Button></Link>{b.permittedTransitions.map((a:string)=><Button key={a} type={['submit','approve'].includes(a)?'primary':'default'} danger={['reject','cancel'].includes(a)} onClick={()=>{setError('');setAction(a);}}>{label(a)}</Button>)}</Space>}/>
  <Card className="card register-card" title="Bar schedule"><Table rowKey="barMark" size="small" pagination={false} dataSource={b.lines} scroll={{x:900}} columns={[{title:'Bar mark',dataIndex:'barMark'},{title:'Ø mm',dataIndex:'diaMm'},{title:'Shape',dataIndex:'shapeCode'},{title:'Members',dataIndex:'members',align:'right'},{title:'Bars / member',dataIndex:'barsPerMember',align:'right'},{title:'Cut length (mm)',dataIndex:'cutLengthMm',align:'right'},{title:'Total length (m)',dataIndex:'totalLengthM',align:'right'},{title:'kg/m',dataIndex:'unitWeight',align:'right'},{title:'Weight (kg)',dataIndex:'weightKg',align:'right'}]}/>
   <Table style={{marginTop:12}} rowKey="diaMm" size="small" pagination={false} dataSource={b.byDia} columns={[{title:'Diameter',render:(_,r:any)=>`Ø${r.diaMm}`},{title:'Weight (kg)',dataIndex:'kg',align:'right'}]}/></Card>
  <Card className="card" title="Approval history"><Timeline items={b.approvals.flatMap((a:any)=>a.tasks.map((t:any)=>({children:`${t.stage}: ${t.status} · ${t.decidedBy||'pending'} · ${t.note||''}`})))}/></Card>
  <Modal title={label(action)} open={!!action} onCancel={()=>setAction('')} footer={null} destroyOnHidden>{error&&<Alert type="error" message={error} style={{marginBottom:12}}/>}<Form layout="vertical" onFinish={run}><Form.Item name="note" label="Note" rules={['return','reject'].includes(action)?[{required:true}]:[]}><Input.TextArea rows={2}/></Form.Item><Button type="primary" htmlType="submit" loading={busy}>Confirm</Button></Form></Modal>
 </Space>;
}

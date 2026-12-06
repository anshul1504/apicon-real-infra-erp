import {useEffect,useRef,useState} from 'react';
import {Alert,App,Button,Card,Form,Input,Select,Space} from 'antd';
import {PrinterOutlined} from '@ant-design/icons';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {Link,useNavigate,useParams} from 'react-router-dom';
import {api,errorText,newKey} from '../../lib/api';
import {useRecordContext} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import RecordAttachments from '../../components/RecordAttachments';
import {BASE,State} from './shared';
const ist=(v:string)=>new Date(v).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'});
export function ReturnPassDocument({data:d}:{data:any}){
 return <article className="return-pass-document"><header><div className="return-pass-brand"><img src="/logo.png" alt="Apicon"/><div><b>{d.entityName}</b><span>{d.projectCode} · Supplier return / outward material authority</span></div></div><h1>OUTWARD RETURN PASS</h1></header>
 <div className="return-pass-reference"><b>{d.documentNo}</b><span>{d.status==='consumed'?'DISPATCHED':d.status==='cancelled'?'CANCELLED':'AUTHORISED FOR ONE EXIT'}</span></div>
 <dl className="return-pass-facts"><div><dt>Supplier</dt><dd>{d.vendor}</dd></div><div><dt>Purchase return</dt><dd>{d.returnNo}</dd></div><div><dt>Vehicle</dt><dd>{d.vehicle}</dd></div><div><dt>Driver / identity</dt><dd>{d.driverName}</dd></div><div><dt>Direction</dt><dd>Outward</dd></div><div><dt>Return challan / docket</dt><dd>{d.dispatchRef}</dd></div><div><dt>Valid from (IST)</dt><dd>{ist(d.validFrom)}</dd></div><div><dt>Valid until (IST)</dt><dd>{ist(d.validUntil)}</dd></div></dl>
 <table className="po-tbl"><thead><tr><th>Material</th><th>Batch / heat</th><th>Condition</th><th className="r">Quantity</th></tr></thead><tbody>{d.lines.map((l:any)=><tr key={l.id}><td>{l.item}</td><td>{l.batch}<small>Heat {l.heat||'—'}</small></td><td>{l.condition}</td><td className="r">{l.qty} {l.uom}</td></tr>)}</tbody></table>
 <p className="return-pass-instruction">Verify the vehicle, driver, batch, quantity, validity and outward direction before releasing material. This pass authorises one exit against the approved purchase return.</p>
 <footer><div><span>Store / dispatch authority</span><b>{d.returnNo}</b></div><div><span>Gate verification</span><b>{d.consumedBy||'Pending gate confirmation'}</b>{d.consumedAt&&<small>{ist(d.consumedAt)} IST</small>}</div></footer>{d.gateNote&&<p>{d.gateNote}</p>}
 </article>;
}
export function ReturnPassDetail(){
 const {id}=useParams();const qc=useQueryClient();const {message}=App.useApp();const [busy,setBusy]=useState(false);const [error,setError]=useState('');const [cancelNote,setCancelNote]=useState('');const key=useRef(newKey());
 const q=useQuery({queryKey:['return-pass',id],queryFn:()=>api(`/purchase-return-passes/${id}`)});const d=q.data;
 useRecordContext(d?.id,d?.projectId,d?.siteId);
 if(q.isError)return <Alert type="error" message={errorText(q.error)}/>;if(!d)return <Card loading/>;
 const expired=new Date(d.validUntil).getTime()<Date.now();
 const refresh=()=>{['return-pass','purchase-return','purchase-return-passes','purchase-returns','stock-lots','purchase-return-credits'].forEach(k=>qc.invalidateQueries({queryKey:[k]}));};
 return <Space direction="vertical" className="receiving-workspace" size="middle"><PageHeader title={<>{d.documentNo} <State value={d.status}/></>} sub={`${d.vehicle} · ${d.driverName} · ${d.returnNo}`} crumbs={[{label:'Procurement'},{label:'Purchase Returns',to:BASE},{label:d.documentNo}]} actions={<Button icon={<PrinterOutlined/>} onClick={()=>window.open(`/print/return-pass/${id}`,'_blank')}>Print gate pass</Button>}/>
 {error&&<Alert type="error" showIcon message={error}/>}{expired&&d.status==='active'&&<Alert type="warning" message="This pass has expired. Cancel it and issue a replacement before dispatch."/>}
 <Card className="card doc-top"><div className="doc-stats"><div><span>Direction</span><b>Outward</b></div><div><span>Vehicle</span><b>{d.vehicle}</b></div><div><span>Material batches</span><b>{d.lines.length}</b></div><div><span>Gate status</span><b>{d.status==='consumed'?'Exit posted':'Not dispatched'}</b></div></div><Link to={`${BASE}/${d.returnId}`}>Open approved purchase return</Link></Card>
 <Card className="card po-document-card" title="Printable outward pass"><div className="po-document-stage"><div className="po-document-sheet"><ReturnPassDocument data={d}/></div></div></Card>
 {d.permittedTransitions.includes('dispatch')&&<Card className="card" title="Gate verification"><Form layout="vertical" initialValues={{direction:'outward'}} onFinish={async v=>{setBusy(true);setError('');try{await api(`/purchase-return-passes/${id}/dispatch`,{method:'POST',idempotencyKey:key.current,body:{...v,expectedVersion:d.version}});message.success('Gate exit posted once; vendor credit case opened');refresh();}catch(e){setError(errorText(e));}finally{setBusy(false);}}}>
 <div className="receiving-fields"><Form.Item label="Observed vehicle registration" name="vehicle" rules={[{required:true}]}><Input maxLength={40}/></Form.Item><Form.Item label="Observed driver name / identity" name="driverName" rules={[{required:true}]}><Input maxLength={100}/></Form.Item><Form.Item label="Observed direction" name="direction" rules={[{required:true}]}><Select options={[{value:'outward',label:'Outward'}]}/></Form.Item></div>
 <Form.Item label="Gate verification findings" name="note" rules={[{required:true}]}><Input.TextArea maxLength={1000} rows={3} placeholder="Confirm physical load, batch quantities and vehicle/driver match"/></Form.Item><Alert type="info" message="Upload dispatch proof below before confirming exit." style={{marginBottom:16}}/><Button type="primary" htmlType="submit" loading={busy} disabled={expired}>Verify & post gate exit</Button></Form></Card>}
 <RecordAttachments record={d.id} entity={d.entityId} editable={d.permissions.edit} ownerType="procurement.purchasereturnpass" basePath={`${BASE}/passes/${d.id}`} backLabel="Back to gate pass" title="Gate evidence / dispatch proof"/>
 {d.permittedTransitions.includes('cancel')&&<Card className="card" title="Cancel unused pass"><p>To change the vehicle or validity, cancel this unused pass and issue a replacement from the approved return.</p><Input.TextArea aria-label="Gate pass cancellation reason" value={cancelNote} onChange={e=>setCancelNote(e.target.value)} placeholder="Cancellation reason" maxLength={1000}/><Button danger style={{marginTop:14}} disabled={!cancelNote.trim()} loading={busy} onClick={async()=>{setBusy(true);try{await api(`/purchase-return-passes/${id}/cancel`,{method:'POST',body:{expectedVersion:d.version,note:cancelNote}});refresh();message.success('Unused pass cancelled; return stock remains reserved');}catch(e){setError(errorText(e));}finally{setBusy(false);}}}>Cancel unused pass</Button></Card>}
 </Space>;
}
export function ReturnPassPrint(){
 const {id}=useParams();const nav=useNavigate();const done=useRef(false);const q=useQuery({queryKey:['return-pass-print',id],queryFn:()=>api(`/purchase-return-passes/${id}`)});
 useEffect(()=>{if(!q.data||done.current)return;done.current=true;document.title=q.data.documentNo+' — outward return pass';document.fonts.ready.then(()=>window.print());},[q.data]);
 if(q.isError)return <Alert type="error" message={errorText(q.error)}/>;if(!q.data)return <Card loading/>;
 return <div className="po-print-wrap"><div className="po-print-bar"><Button onClick={()=>nav(`${BASE}/passes/${id}`)}>Back to gate pass</Button><b>{q.data.documentNo}</b><Button type="primary" icon={<PrinterOutlined/>} onClick={()=>window.print()}>Print / Save as PDF</Button></div><div className="po-print"><ReturnPassDocument data={q.data}/></div></div>;
}

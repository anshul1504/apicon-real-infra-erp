import {useEffect,useRef,useState} from 'react';
import {Alert,Button,Card,Form,Input,InputNumber,Select,Space} from 'antd';
import {useQuery} from '@tanstack/react-query';
import {useNavigate,useParams} from 'react-router-dom';
import {api,errorText,newKey} from '../../lib/api';
import {useCtx,useRecordContext} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import {BASE} from './shared';
export default function PurchaseReturnForm(){
 const {id}=useParams();const {project}=useCtx();const nav=useNavigate();const [form]=Form.useForm();const [loaded,setLoaded]=useState<number>();const [busy,setBusy]=useState(false);const [error,setError]=useState('');const key=useRef(newKey());
 const record=useQuery({queryKey:['purchase-return',id],enabled:!!id,queryFn:()=>api(`/purchase-returns/${id}`)});
 useRecordContext(record.data?.id,record.data?.projectId,record.data?.siteId);
 const source=useQuery({queryKey:['purchase-return-sources',project?.id],enabled:!id,queryFn:()=>api('/purchase-returns/sources'+(project?`?project=${project.id}`:''))});
 const vendorId=Form.useWatch('vendorId',form);const rows=source.data?.items??[];
 const vendors=[...new Map(rows.map((r:any)=>[r.vendorId,{value:r.vendorId,label:r.vendor}])).values()] as {value:string;label:string}[];
 useEffect(()=>{if(record.data&&loaded===undefined){form.setFieldsValue({...record.data,vendorId:record.data.vendor.id});setLoaded(record.data.version);}},[record.data,loaded,form]);
 if(record.isError)return <Alert type="error" message={errorText(record.error)}/>;
 if(id&&!record.data)return <Card loading/>;
 if(id&&!record.data.permissions.edit)return <Alert type="warning" message="This return can no longer be edited."/>;
 return <><PageHeader title={id?'Edit purchase return':'New purchase return'} sub="Select accepted or rejected GRN stock. Quarantine and held quantities must first receive QA disposition." crumbs={[{label:'Procurement'},{label:'Purchase Returns',to:BASE},{label:id?'Edit':'New return'}]}/><Card title="Supplier & eligible batches" className="card">{(error||source.isError)&&<Alert type="error" message={error||errorText(source.error)} style={{marginBottom:20}}/>}
 <Form form={form} layout="vertical" initialValues={{lines:[{}]}} onFinish={async v=>{setBusy(true);setError('');try{
 let result;
 if(id)result=await api(`/purchase-returns/${id}`,{method:'PATCH',body:{expectedVersion:loaded,reason:v.reason,notes:v.notes||'',lines:record.data.lines.map((l:any,i:number)=>({lineId:l.id,qty:v.lines[i].qty}))}});
 else result=await api('/purchase-returns',{method:'POST',idempotencyKey:key.current,body:{vendorId:v.vendorId,reason:v.reason,notes:v.notes||'',lines:v.lines.map((l:any)=>{const [lotId,condition]=l.source.split('|');return {lotId,condition,qty:l.qty};})}});
 nav(`${BASE}/${result.id}`);
 }catch(e){setError(errorText(e));}finally{setBusy(false);}}}>
 <Form.Item name="vendorId" label="Supplier" rules={[{required:true}]}><Select showSearch optionFilterProp="label" disabled={!!id} options={id?[{value:record.data.vendor.id,label:record.data.vendor.name}]:vendors} onChange={()=>form.setFieldValue('lines',[{}])}/></Form.Item>
 <Form.List name="lines">{(fields,{add,remove})=><>{fields.map(f=><Card className="purchase-return-line" size="small" key={f.key} title={`Return batch ${f.name+1}`} extra={!id&&fields.length>1&&<Button onClick={()=>remove(f.name)}>Remove</Button>}>
 {id?<p><b>{record.data.lines[f.name].item}</b> · {record.data.lines[f.name].lotNo} · {record.data.lines[f.name].batch} · {record.data.lines[f.name].condition}<br/>Original GRN {record.data.lines[f.name].grnNo}</p>:<Form.Item name={[f.name,'source']} label="GRN batch / stock condition" rules={[{required:true}]}><Select showSearch optionFilterProp="label" disabled={!vendorId} options={rows.filter((r:any)=>r.vendorId===vendorId).map((r:any)=>({value:`${r.lotId}|${r.condition}`,label:`${r.item} · ${r.grnNo} · ${r.batch} · ${r.condition} · available ${r.available} ${r.uom}`}))}/></Form.Item>}
 <Form.Item name={[f.name,'qty']} label="Return quantity (base UOM)" rules={[{required:true}]}><InputNumber stringMode min="0.001" precision={3}/></Form.Item></Card>)}{!id&&<Button onClick={()=>add({})} disabled={!vendorId}>Add batch</Button>}</>}</Form.List>
 <Form.Item label="Return reason" name="reason" rules={[{required:true}]}><Input.TextArea maxLength={500} rows={3}/></Form.Item><Form.Item label="Supporting notes" name="notes"><Input.TextArea maxLength={5000} rows={3}/></Form.Item>
 <Space wrap><Button type="primary" htmlType="submit" loading={busy}>{id?'Save changes':'Save & reserve stock'}</Button><Button onClick={()=>nav(id?`${BASE}/${id}`:BASE)}>Cancel</Button></Space>
 </Form></Card></>;
}

import {useEffect} from 'react';
import {Alert,App,Button,Card,Col,Form,Input,InputNumber,Row,Space,Typography} from 'antd';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {useNavigate} from 'react-router-dom';
import {api,errorText} from '../../lib/api';
import {useCtx} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import {BASE} from './shared';
export default function BillPolicy(){
 const {entity}=useCtx();const nav=useNavigate();const qc=useQueryClient();const {message}=App.useApp();const [form]=Form.useForm();
 const q=useQuery({queryKey:['material-bill-policy',entity?.id],enabled:!!entity,queryFn:()=>api(`/material-bills/policy?entity=${entity!.id}`)});const p=q.data;
 useEffect(()=>{if(p)form.setFieldsValue({...p,reason:''});},[p,form]);
 const save=async(v:any)=>{try{await api('/material-bills/policy',{method:'POST',body:{entityId:entity!.id,expectedVersion:p.version,reason:v.reason,...Object.fromEntries(['rateTolerancePct','taxToleranceAmount','freightToleranceAmount','additionalChargeLimit'].map(k=>[k,String(v[k]??0)]))}});message.success('Match tolerances updated');qc.invalidateQueries({queryKey:['material-bill-policy']});}catch(e){message.error(errorText(e));}};
 return <Space direction="vertical" size="middle" className="receiving-workspace"><PageHeader title="Invoice match tolerances" sub={`Three-way match limits applied to new matches for ${entity?.name??'the entity'}. Each bill keeps a snapshot of the policy it was matched with.`} crumbs={[{label:'Procurement'},{label:'Material Billing',to:BASE},{label:'Match tolerances'}]}/>
 {q.isError&&<Alert type="error" showIcon message={errorText(q.error)}/>}
 <Card className="card" loading={q.isLoading} title={`Policy version ${p?.version??0}`} extra={<Typography.Text type="secondary">Zero means exact match required</Typography.Text>}>
 <Form form={form} layout="vertical" onFinish={save} disabled={!p?.canConfigure}><Row gutter={16}>
  <Col xs={24} md={6}><Form.Item name="rateTolerancePct" label="Rate tolerance (%)" rules={[{required:true}]}><InputNumber min={0} max={100} precision={2} style={{width:'100%'}}/></Form.Item></Col>
  <Col xs={24} md={6}><Form.Item name="taxToleranceAmount" label="GST tolerance per line (₹)" rules={[{required:true}]}><InputNumber min={0} precision={2} style={{width:'100%'}}/></Form.Item></Col>
  <Col xs={24} md={6}><Form.Item name="freightToleranceAmount" label="Freight tolerance per line (₹)" rules={[{required:true}]}><InputNumber min={0} precision={2} style={{width:'100%'}}/></Form.Item></Col>
  <Col xs={24} md={6}><Form.Item name="additionalChargeLimit" label="Additional charge limit (₹)" rules={[{required:true}]}><InputNumber min={0} precision={2} style={{width:'100%'}}/></Form.Item></Col>
  <Col xs={24}><Form.Item name="reason" label="Reason for change" rules={[{required:true,whitespace:true}]}><Input.TextArea rows={2} maxLength={1000} placeholder="Recorded in the audit trail"/></Form.Item></Col>
 </Row>{!p?.canConfigure&&<Alert type="info" showIcon style={{marginBottom:16}} message="Only a finance checker can change match tolerances."/>}
 <Space><Button type="primary" htmlType="submit">Save tolerances</Button><Button disabled={false} onClick={()=>nav(BASE)}>Back to invoices</Button></Space></Form></Card></Space>;
}

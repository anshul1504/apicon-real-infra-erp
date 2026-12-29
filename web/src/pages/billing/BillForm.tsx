import {useEffect,useMemo,useRef,useState} from 'react';
import { Alert, Button, Card, Checkbox, Col, DatePicker, Form, Input, InputNumber, Row, Select, Space, Typography, Upload } from 'antd';
import { Table } from '../../components/DataTable';
import {FileSearchOutlined,PlusOutlined,UploadOutlined} from '@ant-design/icons';
import {useQuery} from '@tanstack/react-query';
import {useNavigate,useParams,useSearchParams} from 'react-router-dom';
import dayjs from 'dayjs';
import {api,errorText,newKey} from '../../lib/api';
import {useCtx,useRecordContext} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import {BASE,money} from './shared';
const r2=(n:number)=>Math.round(n*100)/100;
const num=(v:any)=>Number(v||0);
/** PO-basis freight and GST for a quantity — the same arithmetic the server's 3-way match expects. */
function poBasis(src:any,qty:number){
 const tax=r2(r2(qty*num(src.rate))*num(src.taxPct)/100);const half=r2(tax/2);
 return {freight:r2(num(src.freightPerQty)*qty),...src.interstate?{cgst:0,sgst:0,igst:tax}:{cgst:half,sgst:r2(tax-half),igst:0}};
}
export default function BillForm(){
 const {id}=useParams();const {project,entity}=useCtx();const nav=useNavigate();const [form]=Form.useForm();const key=useRef(newKey());
 const [loaded,setLoaded]=useState<number>();const [busy,setBusy]=useState(false);const [error,setError]=useState('');
 const [file,setFile]=useState<File>();const [uploaded,setUploaded]=useState<{id:string;version:number;filename:string}>();const [ocr,setOcr]=useState<any>();const [reading,setReading]=useState(false);
 const record=useQuery({queryKey:['material-bill',id],enabled:!!id,queryFn:()=>api(`/material-bills/${id}`)});const d=record.data;
 useRecordContext(d?.id,d?.projectId,d?.siteId);
 const source=useQuery({queryKey:['material-bill-sources',id?d?.projectId:project?.id],enabled:!id||!!d,queryFn:()=>api(`/material-bills/sources?project=${id?d.projectId:project?.id??''}`)});
 const rows:any[]=source.data?.items??[];
 const vendorId=Form.useWatch('vendorId',form);const lines=Form.useWatch('lines',form)??[];const values=Form.useWatch([],form)??{};
 const vendors=[...new Map(rows.map(r=>[r.vendorId,{value:r.vendorId,label:r.vendor}])).values()] as {value:string;label:string}[];
 const byId=useMemo(()=>new Map(rows.map(r=>[r.id,r])),[rows]);
 const [sp]=useSearchParams();const grn=sp.get('grn');const [grnDone,setGrnDone]=useState(false);
 useEffect(()=>{if(id||!grn||grnDone||!rows.length)return;const rs=rows.filter(r=>r.receiptId===grn);if(!rs.length)return;setGrnDone(true);
  form.setFieldsValue({vendorId:rs[0].vendorId,lines:rs.map(s=>{const qty=num(s.availableQty)||num(s.acceptedQty);return {receiptLineId:s.id,qty,rate:num(s.rate),...poBasis(s,qty)};})});},[rows,grn,grnDone,id,form]);
 useEffect(()=>{if(d&&loaded===undefined){form.setFieldsValue({...d,invoiceDate:dayjs(d.invoiceDate),dueDate:d.dueDate?dayjs(d.dueDate):undefined,additionalCharges:num(d.additionalCharges),tdsAmount:num(d.tdsAmount),retentionOverride:d.retentionOverride??undefined,lines:d.lines.map((l:any)=>({receiptLineId:l.receiptLineId,qty:l.qty,rate:l.rate,freight:l.freight,cgst:l.cgst,sgst:l.sgst,igst:l.igst}))});setLoaded(d.version);}},[d,loaded,form]);
 const pick=(i:number,lineId:string)=>{const s=byId.get(lineId);if(!s)return;const qty=num(s.availableQty)||num(s.acceptedQty);form.setFieldValue(['lines',i],{receiptLineId:lineId,qty,rate:num(s.rate),...poBasis(s,qty)});};
 const reQty=(i:number,qty:number|null)=>{const s=byId.get(form.getFieldValue(['lines',i,'receiptLineId']));if(s&&qty)form.setFieldValue(['lines',i],{...form.getFieldValue(['lines',i]),qty,...poBasis(s,qty)});};
 const totals=useMemo(()=>{const t={sub:0,freight:0,tax:0};lines.forEach((l:any)=>{if(!l)return;t.sub+=r2(num(l.qty)*num(l.rate));t.freight+=num(l.freight);t.tax+=num(l.cgst)+num(l.sgst)+num(l.igst);});const gross=t.sub+t.freight+t.tax+num(values.additionalCharges);return {...t,gross,tds:num(values.tdsAmount)};},[lines,values.additionalCharges,values.tdsAmount]);
 const readInvoice=async()=>{if(!file||!entity)return;setReading(true);setError('');try{
  const body=new FormData();body.append('file',file);body.append('operationId',newKey());body.append('entityId',d?.entityId??entity.id);
  const f=await api<any>('/files/uploads',{method:'POST',body});const done=await api<any>(`/files/${f.id}/complete`,{method:'POST',body:{checksum:f.checksum,expectedVersion:f.version}});
  setUploaded({id:done.id,version:done.version,filename:done.filename});
  const res=await api<any>('/material-bills/extract-upload',{method:'POST',body:{fileId:done.id,expectedVersion:done.version}});setOcr(res);
  if(res.proposedInvoiceNo&&!form.getFieldValue('invoiceNo'))form.setFieldValue('invoiceNo',res.proposedInvoiceNo);
 }catch(e){setError(errorText(e));}finally{setReading(false);}};
 const save=async(v:any)=>{setBusy(true);setError('');try{
  const body:any={invoiceNo:v.invoiceNo,invoiceDate:v.invoiceDate.format('YYYY-MM-DD'),dueDate:v.dueDate?v.dueDate.format('YYYY-MM-DD'):null,notes:v.notes||'',exceptionReason:v.exceptionReason||'',
   additionalCharges:String(v.additionalCharges??0),chargeReason:v.chargeReason||'',retentionOverride:v.retentionOverride==null||v.retentionOverride===''?null:String(v.retentionOverride),retentionReason:v.retentionReason||'',
   tdsAmount:String(v.tdsAmount??0),tdsReference:v.tdsReference||'',invoiceReviewed:!!v.invoiceReviewed,
   lines:v.lines.map((l:any)=>({receiptLineId:l.receiptLineId,qty:String(l.qty),rate:String(l.rate),freight:String(l.freight??0),cgst:String(l.cgst??0),sgst:String(l.sgst??0),igst:String(l.igst??0)}))};
  const res=id?await api<any>(`/material-bills/${id}`,{method:'PATCH',body:{...body,expectedVersion:loaded}})
   :await api<any>('/material-bills',{method:'POST',idempotencyKey:key.current,body:{...body,vendorId:v.vendorId,...uploaded?{invoiceFileId:uploaded.id,invoiceFileVersion:uploaded.version}:{}}});
  nav(`${BASE}/${res.id}`);
 }catch(e){setError(errorText(e));}finally{setBusy(false);}};
 if(record.isError)return <Alert type="error" message={errorText(record.error)}/>;
 if(id&&!d)return <Card loading/>;
 if(id&&!d.permissions.edit)return <Alert type="warning" showIcon message="This invoice is under review or posted and can no longer be edited."/>;
 const optionsFor=(vid:string)=>rows.filter(r=>r.vendorId===vid).map(r=>({value:r.id,label:`${r.poNo} · ${r.grnNo} · ${r.item}${r.batch?` · ${r.batch}`:''} · open ${r.availableQty} of ${r.acceptedQty} ${r.uom} accepted`}));
 return <Space direction="vertical" size="middle" className="receiving-workspace">
 <PageHeader title={id?`Edit ${d.documentNo}`:'New supplier invoice'} sub="Attach the supplier invoice, verify OCR proposals and allocate it against QC-accepted GRN quantities." crumbs={[{label:'Procurement'},{label:'Material Billing',to:BASE},{label:id?d.documentNo:'New invoice'}]}/>
 {(error||source.isError)&&<Alert type="error" showIcon message={error||errorText(source.error)} closable onClose={()=>setError('')}/>}
 <Form form={form} layout="vertical" onFinish={save} initialValues={{lines:[{}],additionalCharges:0,tdsAmount:0,invoiceDate:dayjs()}}>
 <Space direction="vertical" size="middle" style={{width:'100%'}}>
 {!id&&<Card className="card" title="1 · Supplier invoice document" extra={<Typography.Text type="secondary">OCR proposes values only — every field is verified by the AP clerk</Typography.Text>}>
  <Row gutter={20}><Col xs={24} md={10}><Upload.Dragger accept=".pdf,.jpg,.jpeg,.png,.webp" maxCount={1} beforeUpload={f=>{if(f.size>25*1024*1024){setError('Choose a file up to 25 MB.');return Upload.LIST_IGNORE;}setFile(f);setUploaded(undefined);setOcr(undefined);return false;}} onRemove={()=>{setFile(undefined);setUploaded(undefined);setOcr(undefined);}}><p className="ant-upload-drag-icon"><UploadOutlined/></p><p>Drop the supplier tax invoice (PDF / scan)</p><Typography.Text type="secondary">Up to 25 MB · kept as AP evidence</Typography.Text></Upload.Dragger>
  <Button style={{marginTop:12}} icon={<FileSearchOutlined/>} type="primary" ghost disabled={!file||!!uploaded} loading={reading} onClick={readInvoice}>{uploaded?'Invoice attached & read':'Attach & read invoice'}</Button></Col>
  <Col xs={24} md={14}>{ocr?<><Alert type="info" showIcon message={ocr.notice} style={{marginBottom:12}}/>{ocr.proposedInvoiceNo&&<p>Proposed invoice no.: <b>{ocr.proposedInvoiceNo}</b></p>}<pre className="ocr-text">{ocr.text||'No readable text found — enter values from the document.'}</pre></>:<Alert type="warning" showIcon message="The supplier invoice must be attached before the bill can be submitted to finance." description="You can still save a draft now and attach the invoice later from the bill."/>}</Col></Row>
 </Card>}
 <Card className="card" title={id?'Supplier invoice':'2 · Supplier invoice'}><Row gutter={16}>
  <Col xs={24} md={8}><Form.Item name="vendorId" label="Supplier" rules={[{required:true}]}><Select showSearch optionFilterProp="label" disabled={!!id} loading={source.isLoading} options={id?[{value:d.vendorId,label:d.vendor}]:vendors} onChange={()=>form.setFieldValue('lines',[{}])} placeholder="Suppliers with posted GRNs"/></Form.Item></Col>
  <Col xs={24} md={6}><Form.Item name="invoiceNo" label="Vendor invoice no." rules={[{required:true,whitespace:true}]} extra="Duplicates in this entity are blocked"><Input maxLength={100}/></Form.Item></Col>
  <Col xs={12} md={5}><Form.Item name="invoiceDate" label="Invoice date" rules={[{required:true}]}><DatePicker format="DD MMM YYYY" disabledDate={x=>x.isAfter(dayjs(),'day')} style={{width:'100%'}}/></Form.Item></Col>
  <Col xs={12} md={5}><Form.Item name="dueDate" label="Due date"><DatePicker format="DD MMM YYYY" style={{width:'100%'}}/></Form.Item></Col>
 </Row></Card>
 <Card className="card" title={id?'GRN allocation':'3 · Allocate against accepted GRN lines'} extra={<Typography.Text type="secondary">Freight & GST are pre-filled on PO basis — key invoice values where they differ</Typography.Text>}>
  <Form.List name="lines">{(fields,{add,remove})=><><Table size="small" pagination={false} dataSource={fields} rowKey="key" scroll={{x:1150}} columns={[
   {title:'PO · GRN · material',width:360,render:(_,f)=><Form.Item name={[f.name,'receiptLineId']} rules={[{required:true,message:'Select a GRN line'}]} style={{margin:0}}><Select showSearch optionFilterProp="label" disabled={!vendorId} options={optionsFor(vendorId)} onChange={v=>pick(f.name,v)} placeholder={vendorId?'Select accepted GRN line':'Select supplier first'} popupMatchSelectWidth={520}/></Form.Item>},
   {title:'Invoice qty',render:(_,f)=><Form.Item name={[f.name,'qty']} rules={[{required:true}]} style={{margin:0}}><InputNumber min={0.001} precision={3} onChange={v=>reQty(f.name,v as number)}/></Form.Item>},
   {title:'Rate',render:(_,f)=><Form.Item name={[f.name,'rate']} rules={[{required:true}]} style={{margin:0}}><InputNumber min={0} precision={4}/></Form.Item>},
   ...(['freight','cgst','sgst','igst'] as const).map(k=>({title:k==='freight'?'Freight':k.toUpperCase(),render:(_:any,f:any)=><Form.Item name={[f.name,k]} style={{margin:0}}><InputNumber min={0} precision={2}/></Form.Item>})),
   {title:'Taxable',align:'right' as const,render:(_,f)=>money(r2(num(lines[f.name]?.qty)*num(lines[f.name]?.rate)))},
   {title:'',width:50,render:(_,f)=>fields.length>1&&<Button type="text" danger onClick={()=>remove(f.name)}>✕</Button>},
  ]}/>{<Button icon={<PlusOutlined/>} style={{marginTop:12}} disabled={!vendorId} onClick={()=>add({})}>Add GRN line</Button>}</>}</Form.List>
 </Card>
 <Card className="card" title="Charges, deductions & review"><Row gutter={16}>
  <Col xs={12} md={6}><Form.Item name="additionalCharges" label="Additional charges (₹)"><InputNumber min={0} precision={2} style={{width:'100%'}}/></Form.Item></Col>
  <Col xs={12} md={6}><Form.Item name="chargeReason" label="Charge basis" rules={[{validator:(_,v)=>num(form.getFieldValue('additionalCharges'))>0&&!v?.trim()?Promise.reject('Explain the additional charge'):Promise.resolve()}]}><Input maxLength={500} placeholder="Loading / unloading, insurance…"/></Form.Item></Col>
  <Col xs={12} md={6}><Form.Item name="tdsAmount" label="TDS / withholding (₹)"><InputNumber min={0} precision={2} style={{width:'100%'}}/></Form.Item></Col>
  <Col xs={12} md={6}><Form.Item name="tdsReference" label="TDS section / reference" rules={[{validator:(_,v)=>num(form.getFieldValue('tdsAmount'))>0&&!v?.trim()?Promise.reject('Record the withholding basis'):Promise.resolve()}]}><Input maxLength={200} placeholder="e.g. 194Q @ 0.1%"/></Form.Item></Col>
  <Col xs={12} md={6}><Form.Item name="retentionOverride" label="Retention override (₹)" extra="Blank = PO retention %"><InputNumber min={0} precision={2} style={{width:'100%'}}/></Form.Item></Col>
  <Col xs={12} md={6}><Form.Item name="retentionReason" label="Override reason" rules={[{validator:(_,v)=>form.getFieldValue('retentionOverride')!=null&&!v?.trim()?Promise.reject('Explain the retention override'):Promise.resolve()}]}><Input maxLength={500}/></Form.Item></Col>
  <Col xs={24} md={12}><Form.Item name="exceptionReason" label="Exception explanation" extra="Required by finance when rate / freight / tax / charges vary from PO"><Input.TextArea rows={2} maxLength={1000}/></Form.Item></Col>
  <Col xs={24}><Form.Item name="notes" label="Notes"><Input.TextArea rows={2} maxLength={5000}/></Form.Item></Col>
 </Row>
 <div className="doc-stats"><div><span>Taxable value</span><b>{money(totals.sub)}</b></div><div><span>Freight</span><b>{money(totals.freight)}</b></div><div><span>GST</span><b>{money(totals.tax)}</b></div><div><span>Invoice gross</span><b>{money(totals.gross)}</b></div><div><span>TDS</span><b>{money(totals.tds)}</b></div></div>
 <Typography.Paragraph type="secondary" style={{marginTop:8}}>Retention and the final net payable are calculated by the server during the three-way match.</Typography.Paragraph>
 <Form.Item name="invoiceReviewed" valuePropName="checked" style={{marginBottom:12}}><Checkbox>I have verified the invoice number, date, quantities, rates, tax, charges and deductions against the original supplier invoice.</Checkbox></Form.Item>
 <Space wrap><Button type="primary" htmlType="submit" loading={busy}>{id?'Save changes':'Save draft'}</Button><Button onClick={()=>nav(id?`${BASE}/${id}`:BASE)}>Cancel</Button></Space>
 </Card>
 </Space></Form></Space>;
}

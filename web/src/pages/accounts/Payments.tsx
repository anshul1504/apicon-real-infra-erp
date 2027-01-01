import RecordAttachments from '../../components/RecordAttachments';
import {useEffect,useMemo,useState} from 'react';
import type {ReactNode} from 'react';
import dayjs from 'dayjs';
import { Alert, App, Button, Card, Checkbox, DatePicker, Descriptions, Empty, Form, Input, InputNumber, Modal, Segmented, Select, Space, Tabs, Tag, Timeline, Tooltip, Typography, Upload } from 'antd';
import { Table } from '../../components/DataTable';
import {BankOutlined,CheckOutlined,DownloadOutlined,EditOutlined,LinkOutlined,MinusCircleOutlined,PlusOutlined,RollbackOutlined,SendOutlined,UploadOutlined,WarningOutlined} from '@ant-design/icons';
import {Link,useNavigate,useParams,useSearchParams} from 'react-router-dom';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {api,errorText,newKey} from '../../lib/api';
import {openFile} from '../../lib/documents';
import {useCtx} from '../../lib/context';
import {PrintButton} from '../../components/PrintDoc';
import PageHeader from '../../components/PageHeader';
import RegisterOverview,{RegisterToolbar} from '../../components/RegisterOverview';
import {downloadCsv} from '../contracts/WorkOrders';
import {LoadMore,usePagedList} from '../../lib/paged';
import {label,day,dt,tag,opt,qsOf,Loading,Actions} from '../hr/Hr';

const CRUMB={label:'Accounts & Tally',to:'/accounts'};
const money=(v:any)=>v===null||v===undefined||v===''?'—':Number(v).toLocaleString('en-IN',{minimumFractionDigits:2,maximumFractionDigits:2});
const amt=(v:any)=>Number(v)?money(v):<span className="muted">—</span>;
const useEntity=()=>{const {entity}=useCtx();return entity?.id;};
const PSTATE:Record<string,string>={draft:'gold',returned:'gold',in_review:'gold',approved:'blue',released:'geekblue',paid:'green',failed:'red',voided:'default',rejected:'red',cancelled:'default'};
const ptag=(s:string)=><Tag color={PSTATE[s]??'default'}>{label(s)}</Tag>;
function Shell({title,sub,actions,children,crumb}:{title:string;sub:ReactNode;actions?:ReactNode;children:ReactNode;crumb?:string}){
 return <Space direction="vertical" className="full-width"><PageHeader title={title} sub={sub} crumbs={[CRUMB,{label:crumb??title}]} actions={actions}/>{children}</Space>;
}
function History({items=[]}:{items?:any[]}){return items.length?<Timeline items={items.map((h:any)=>({children:<span><b>{label(h.action)}</b> · {h.by??'System'} · {dt(h.at)}{h.note&&<div className="muted">{h.note}</div>}</span>}))}/>:<Empty description="No activity yet"/>;}
const Ledger=({l}:{l:any})=>!l?<span className="muted">Not yet in books</span>:l.voucher?<Link to={`/accounts/journals/${l.voucher.id}`}>{l.voucher.documentNo}</Link>:<Tooltip title={l.error}><Tag color="red">{l.errorCode||label(l.status)}</Tag></Tooltip>;

// ---- AC-03 customer payments (SL-07 receipts — one record) -----------------------------------------------------------------
export function CustomerPayments(){
 const entity=useEntity(),nav=useNavigate(),{message}=App.useApp(),[search,setSearch]=useState(''),[status,setStatus]=useState<string>(),[unrec,setUnrec]=useState(false);
 const qs=qsOf({entity,search,status,reconciled:unrec?'0':''}),r=usePagedList(['customer-payments',qs],`/customer-payments?${qs}`),d=r.first,rows=r.items;
 return <Shell title="Customer payments" crumb="Customer Payment" sub="Client receipts (RTGS / NEFT / PFMS) are one record shared with Sales › Payment collection: record it here or there, it is checked once by finance, posts one ledger voucher on the chosen bank account and is reconciled against the bank statement."
  actions={<Space>{d?.canCreate&&<Button type="primary" icon={<PlusOutlined/>} onClick={()=>nav('/accounts/customer-payments/new')}>Record receipt</Button>}
   <Button icon={<DownloadOutlined/>} onClick={()=>downloadCsv(`/customer-payments?${qs}&export=csv`,'customer-payments.csv').catch(e=>message.error(errorText(e)))}>CSV</Button></Space>}>
  {r.error&&<Alert type="error" message={errorText(r.error)}/>}
  <RegisterOverview loading={r.isLoading} metrics={[{label:'Posted receipts',value:`₹${money(d?.summary.posted)}`,hint:'finance-confirmed',tone:'green'},{label:'On-account credit',value:`₹${money(d?.summary.onAccount)}`,hint:'not yet applied to bills'},
   {label:'Awaiting finance',value:d?.summary.inReview??0,hint:'finance checker posts',tone:'amber'},{label:'Not bank-reconciled',value:d?.summary.unreconciled??0,hint:'match in Bank reconciliation',tone:d?.summary.unreconciled?'amber':'slate',onClick:()=>nav('/accounts/bank-reco')}]}/>
  {!!d?.summary.notInBooks&&<Alert type="warning" showIcon message={`${d.summary.notInBooks} posted receipt(s) are not in the ledger yet`} description="Run Sync on Module postings, or map the bank label in the posting policy." action={<Button onClick={()=>nav('/accounts/postings?source=receivable')}>Module postings</Button>}/>}
  <Card className="card register-card"><RegisterToolbar title="Receipt register" count={r.total} text={search} onSearch={setSearch} onRefresh={()=>r.refetch()} loading={r.isFetching}>
   <div className="register-filters"><Space wrap><Select allowClear placeholder="Any state" style={{width:150}} value={status} onChange={setStatus} options={opt(['draft','in_review','returned','posted','reversed','rejected','cancelled'])}/>
    <Checkbox checked={unrec} onChange={e=>setUnrec(e.target.checked)}>Only unreconciled</Checkbox></Space></div></RegisterToolbar>
   <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" dataSource={rows} loading={r.isLoading} scroll={{x:1100}} columns={[{title:'Receipt',render:(_:any,x:any)=><div className="vd-name"><Link to={`/sales/collections/${x.id}`}>{x.documentNo}</Link><b>{x.bankRef}</b><small>{x.project} · {x.agreementNo}</small></div>},
    {title:'Credited',dataIndex:'receivedOn',render:day,width:110},{title:'Bank account',dataIndex:'bankAccount',ellipsis:true},{title:'Amount',dataIndex:'amount',align:'right' as const,render:money},{title:'On account',dataIndex:'onAccount',align:'right' as const,render:amt},
    {title:'Ledger',render:(_:any,x:any)=>x.status==='posted'||x.status==='reversed'?<Ledger l={x.ledger}/>:'—'},{title:'Bank reconciled',render:(_:any,x:any)=>x.reconciledOn?<Tooltip title={x.statementRef}>{day(x.reconciledOn)}</Tooltip>:x.status==='posted'?<Tag color="gold">Pending</Tag>:'—'},{title:'State',dataIndex:'status',render:tag}]}/><LoadMore q={r}/></Card>
 </Shell>;
}

// The same SL-07 form; bank account picked from approved ledger bank accounts so the voucher hits that account.
export function CustomerPaymentForm(){
 const {project,entity}=useCtx(),nav=useNavigate(),[form]=Form.useForm(),[key]=useState(newKey),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const ag=useQuery({queryKey:['receipt-agreements',project?.id],queryFn:()=>api(`/client-receipts/agreements?project=${project?.id}`),enabled:!!project});
 const banks=useQuery({queryKey:['receipt-banks',entity?.id],queryFn:()=>api(`/customer-payments/banks?${qsOf({entity:entity?.id})}`)});
 const agreementId=Form.useWatch('agreementId',form),amount=Form.useWatch('amount',form),allocs=Form.useWatch('allocations',form);
 const certs=useQuery({queryKey:['receipt-choices',agreementId],queryFn:()=>api(`/client-receipts/choices?agreement=${agreementId}`),enabled:!!agreementId});
 const allocated=(allocs??[]).reduce((s:number,a:any)=>s+Number(a?.amount??0),0);
 const save=async(v:any)=>{setBusy(true);setError('');try{const d=await api('/client-receipts',{method:'POST',idempotencyKey:key,body:{agreementId:v.agreementId,bankRef:v.bankRef,receivedOn:v.receivedOn.format('YYYY-MM-DD'),amount:String(v.amount),mode:v.mode,bankAccount:v.bankAccount,payer:v.payer??'',remarks:v.remarks??'',
  allocations:(v.allocations??[]).filter((a:any)=>a?.certificateId&&a.amount).map((a:any)=>({certificateId:a.certificateId,amount:String(a.amount)}))}});nav(`/sales/collections/${d.id}`);}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 return <Shell title="Record customer payment" crumb="Customer Payment" sub="Creates the same receipt as Sales › Payment collection (one record, posts once per bank reference). Upload the bank advice on the next screen and submit for finance.">
  {!project&&<Alert type="info" showIcon message="Select the project in the context switcher — receipts are allocated against that project's certified bills."/>}{error&&<Alert type="error" showIcon message={error}/>}
  {project&&<Card className="card"><Form form={form} layout="vertical" onFinish={save} initialValues={{receivedOn:dayjs(),mode:'RTGS'}}><div className="wo-form-grid">
   <Form.Item name="agreementId" label="Client agreement" rules={[{required:true}]}><Select options={(ag.data?.agreements??[]).map((a:any)=>({value:a.id,label:`${a.agreementNo} · ${a.orderNo}`}))}/></Form.Item>
   <Form.Item name="bankRef" label="Bank / UTR / PFMS reference" rules={[{required:true}]}><Input maxLength={100}/></Form.Item>
   <Form.Item name="receivedOn" label="Credited on" rules={[{required:true}]}><DatePicker format="DD MMM YYYY" className="full-width" disabledDate={c=>c.isAfter(dayjs(),'day')}/></Form.Item>
   <Form.Item name="amount" label="Amount received (₹)" rules={[{required:true}]}><InputNumber min={0.01} className="full-width"/></Form.Item>
   <Form.Item name="mode" label="Mode"><Select options={['RTGS','NEFT','PFMS','CHEQUE','DD','OTHER'].map(m=>({value:m,label:m}))}/></Form.Item>
   <Form.Item name="bankAccount" label="Receiving bank account" rules={[{required:true}]} extra="Ledger bank accounts — the voucher debits this account"><Select options={(banks.data?.items??[]).map((b:any)=>({value:b.label,label:`${b.label}${b.last4?` ••${b.last4}`:''}`}))}/></Form.Item>
   <Form.Item name="payer" label="Paying office / DDO"><Input maxLength={200}/></Form.Item></div>
   <Form.List name="allocations">{(fields,{add,remove})=><Card size="small" className="nested-card" title={`Allocation to certificates · allocated ₹${money(allocated)} · on account ₹${money(Math.max(Number(amount??0)-allocated,0))}`} extra={<Button icon={<PlusOutlined/>} onClick={()=>add()} disabled={!certs.data}>Add allocation</Button>}>
    {fields.map(f=><div key={f.key} className="wo-form-grid sales-line-row"><Form.Item name={[f.name,'certificateId']} label="Certificate" rules={[{required:true}]}><Select options={(certs.data?.certificates??[]).map((c:any)=>({value:c.id,label:`${c.documentNo} · RA ${c.raNo} · outstanding ₹${money(c.outstanding)}`}))}/></Form.Item>
     <Form.Item name={[f.name,'amount']} label="Amount (₹)" rules={[{required:true}]}><InputNumber min={0.01} className="full-width"/></Form.Item><Button aria-label="Remove allocation" icon={<MinusCircleOutlined/>} onClick={()=>remove(f.name)}/></div>)}
    {certs.data&&!certs.data.certificates.length&&<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No outstanding certificates — the whole receipt becomes on-account credit"/>}</Card>}</Form.List>
   <Form.Item name="remarks" label="Remarks"><Input.TextArea rows={2}/></Form.Item>
   <Space><Button type="primary" htmlType="submit" loading={busy}>Save draft receipt</Button><Button onClick={()=>nav('/accounts/customer-payments')}>Cancel</Button></Space></Form></Card>}
 </Shell>;
}

// ---- AC-04 vendor payments -------------------------------------------------------------------------------------------------
export function VendorPayments(){
 const entity=useEntity(),nav=useNavigate(),{message}=App.useApp(),[search,setSearch]=useState(''),[status,setStatus]=useState<string>(),[party,setParty]=useState<string>();
 const qs=qsOf({entity,search,status,party}),r=useQuery({queryKey:['vendor-payments',qs],queryFn:()=>api(`/vendor-payments?${qs}`)}),rows=r.data?.items??[];
 const sum=(f:(x:any)=>boolean)=>rows.filter(f).reduce((a:number,x:any)=>a+Number(x.amount),0);
 return <Shell title="Vendor payments" crumb="Vendor Payment" sub="Pay approved supplier and contractor bills: allocate to open payables (retention stays held), record debit notes / recoveries, finance approves, treasury releases with the UTR and the bank result posts one voucher. Paying beyond the open payable needs an on-account approval."
  actions={<Space><Button type="primary" icon={<PlusOutlined/>} onClick={()=>nav('/accounts/vendor-payments/new')}>New payment</Button>
   <Button icon={<DownloadOutlined/>} onClick={()=>downloadCsv(`/vendor-payments?${qs}&export=csv`,'vendor-payments.csv').catch(e=>message.error(errorText(e)))}>CSV</Button></Space>}>
  <RegisterOverview loading={r.isLoading} metrics={[{label:'Paid this month',value:`₹${money(sum((x:any)=>x.status==='paid'&&dayjs(x.clearedOn||x.payDate).isSame(dayjs(),'month')))}`,hint:`${rows.filter((x:any)=>x.status==='paid'&&dayjs(x.clearedOn||x.payDate).isSame(dayjs(),'month')).length} payment(s)`,tone:'blue'},
   {label:'Waiting',value:rows.filter((x:any)=>['draft','in_review','approved','released'].includes(x.status)).length,hint:'not yet paid',tone:'amber'},{label:'Failed',value:rows.filter((x:any)=>x.status==='failed').length,hint:'retry or void',tone:rows.some((x:any)=>x.status==='failed')?'amber':'slate'}]}/>
  <Card className="card register-card"><RegisterToolbar title="Payments" count={rows.length} text={search} onSearch={setSearch} onRefresh={()=>r.refetch()} loading={r.isFetching}>
   <div className="register-filters"><Space wrap><Select allowClear placeholder="Any state" style={{width:150}} value={status} onChange={setStatus} options={opt(Object.keys(PSTATE))}/>
    <Select allowClear placeholder="Supplier / contractor" style={{width:190}} value={party} onChange={setParty} options={opt(['supplier','contractor'])}/></Space></div></RegisterToolbar>
   <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" dataSource={rows} loading={r.isLoading} scroll={{x:1100}} columns={[{title:'Payment',render:(_:any,x:any)=><div className="vd-name"><Link to={`/accounts/vendor-payments/${x.id}`}>{x.documentNo}</Link><b>{x.vendor}</b></div>},
    {title:'Date',render:(_:any,x:any)=>day(x.clearedOn||x.payDate),width:110},{title:'Amount',dataIndex:'amount',align:'right' as const,render:(v:any)=><b>₹{money(v)}</b>},{title:'Mode',dataIndex:'mode',width:90},
    {title:'UTR',dataIndex:'utr',render:(v:string)=>v||'—'},{title:'Paid from',dataIndex:'bankLabel',render:(v:string)=>v||'—'},{title:'PO',render:(_:any,x:any)=>x.po?<Link to={`/procurement/purchase-orders/${x.po.id}`}>{x.po.documentNo}</Link>:'—'},
    {title:'Status',render:(_:any,x:any)=><Space size={4}>{ptag(x.status)}{x.reconciledOn&&<Tooltip title={`Bank reconciled ${day(x.reconciledOn)}`}><BankOutlined/></Tooltip>}</Space>}]}/></Card>
 </Shell>;
}

export function VendorPaymentForm(){
 const {id}=useParams(),entity=useEntity(),[sp]=useSearchParams();
 const ch=useQuery({queryKey:['vp-choices',entity,'supplier',sp.get('vendor')],queryFn:()=>api<any>(`/vendor-payments/choices?${qsOf({entity,party:'supplier',vendor:sp.get('vendor')??undefined})}`),enabled:!id&&!!entity});
 if(id)return <FullVendorPaymentForm/>;
 if(!ch.data)return <Loading r={ch} what="payment form"/>;
 return <QuickPayment canPay={!!ch.data.canRecordPaid}/>;
}

/** Client 2026-12-31: make payment = pay to, vendor (fixed from the PO), paid-from bank, date, mode, amount, UTR or screenshot. Nothing else. */
function QuickPayment({canPay}:{canPay:boolean}){
 const [sp]=useSearchParams(),selEntity=useEntity(),nav=useNavigate(),[form]=Form.useForm(),[key]=useState(newKey),[busy,setBusy]=useState(false),[error,setError]=useState(''),[proof,setProof]=useState<File|null>(null);
 const party=Form.useWatch('party',form)??'supplier',vendorId=Form.useWatch('vendorId',form),bankId=Form.useWatch('bankAccountId',form),amount=Form.useWatch('amountPaid',form);
 const fixedVendor0=sp.get('vendor'),poId=sp.get('poId'),advance=!!(sp.get('advance')||sp.get('advanceId'));
 const poq=useQuery({queryKey:['po-paybank',poId],queryFn:()=>api<any>(`/purchase-orders/${poId}`),enabled:!!poId});
 const entity=poq.data?.entityId??selEntity,fixedVendor=fixedVendor0;
 const ch=useQuery({queryKey:['vp-choices',entity,party,fixedVendor],queryFn:()=>api<any>(`/vendor-payments/choices?${qsOf({entity,party,vendor:fixedVendor??undefined})}`),enabled:!!entity});
 const pk=useQuery({queryKey:['po-paypack',poId],queryFn:()=>api<any>(`/purchase-orders/${poId}/payment-pack`),enabled:!!poId});
 const pb=(poq.data?.paymentBank&&Object.keys(poq.data.paymentBank).length?poq.data.paymentBank:pk.data?.vendorBank)??null;
 const oi=useQuery({queryKey:['vp-open',entity,party,vendorId],queryFn:()=>api<any>(`/vendor-payments/open-items?${qsOf({entity,party,vendor:vendorId})}`),enabled:!!entity&&!!vendorId});
 const banks=(ch.data?.banks??[]).filter((b:any)=>b.kind==='bank'),vendor=(ch.data?.vendors??[]).find((v:any)=>v.id===vendorId);
 const vendorName=vendor?.name??poq.data?.vendor?.name??poq.data?.vendorName??(fixedVendor?'…':'');
 useEffect(()=>{if(banks.length===1&&!form.getFieldValue('bankAccountId'))form.setFieldValue('bankAccountId',banks[0].id);},[banks,form]);
 const open=Number(oi.data?.available??0),extra=Math.max(Number(amount??0)-(advance?0:open),0);
 const submit=async(v:any)=>{setBusy(true);setError('');try{
  const x=await api<any>(canPay?'/vendor-payments/record-paid':'/vendor-payments',{method:'POST',idempotencyKey:key,body:{entityId:entity,party:v.party,vendorId:v.vendorId,bankAccountId:v.bankAccountId,payDate:v.payDate.format('YYYY-MM-DD'),mode:v.mode,
   amountPaid:String(v.amountPaid),advanceOnly:advance,reference:v.reference??'',hasProof:!!proof,remarks:sp.get('po')?`PO ${sp.get('po')}`:'',
   onAccountReason:sp.get('po')?(advance?`Advance against ${sp.get('po')}`:`Payment against ${sp.get('po')}`):'',...(poId?{poId,...(sp.get('advanceId')?{advanceId:sp.get('advanceId')}:{})}:{})}});
  if(!canPay){try{await api(`/vendor-payments/${x.id}/transitions`,{method:'POST',body:{action:'submit',expectedVersion:x.version,note:''}});}catch(e){setError(`Saved as draft, not sent: ${errorText(e)}`);return;}}
  if(proof){try{const fd=new FormData();fd.append('file',proof);fd.append('operationId',newKey());fd.append('entityId',x.entityId);fd.append('ownerType','accounting.vendorpayment');fd.append('ownerId',x.id);fd.append('docType','payment_proof');
   const f=await api<any>('/files/uploads',{method:'POST',body:fd});await api(`/files/${f.id}/complete`,{method:'POST',body:{checksum:f.checksum,expectedVersion:f.version}});}catch(e){setError(`Payment recorded, screenshot did not upload: ${errorText(e)}`);return;}}
  if(canPay)api(`/vendor-payments/${x.id}/notify-vendor`,{method:'POST'}).catch(()=>{});
  nav(`/accounts/vendor-payments/${x.id}`);}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 return <Shell title={canPay?'Make payment':'Payment request'} crumb="Vendor Payment" sub="">
  <div className="qp-wrap"><Card className="card qp-card">
   {ch.data&&!ch.data.booksReady&&<Alert type="warning" showIcon style={{marginBottom:12}} message="Books are not set up for this company"/>}{error&&<Alert type="error" showIcon style={{marginBottom:12}} message={error}/>}
   <Form form={form} layout="vertical" requiredMark={false} onFinish={submit} initialValues={{party:'supplier',payDate:dayjs(),mode:'RTGS',vendorId:fixedVendor??undefined,amountPaid:Number(sp.get('amount'))||undefined}}>
    <Form.Item name="party" label="Payment to"><Segmented block disabled={!!fixedVendor} onChange={()=>{if(!fixedVendor)form.setFieldValue('vendorId',undefined);}} options={[{value:'supplier',label:'Supplier'},{value:'contractor',label:'RA bill (contractor)'}]}/></Form.Item>
    <Form.Item name="vendorId" label="Vendor" rules={[{required:true,message:'Choose the vendor'}]}>
     {fixedVendor?<div className="qp-vendor"><div><b>{vendorName}</b>{sp.get('po')&&<Tag color="blue" style={{marginLeft:8}}>{sp.get('po')}</Tag>}{advance&&<Tag color="gold">Advance</Tag>}</div>
       {pb&&Object.keys(pb).length?<small>Pay to: {pb.accountName||'—'} · A/c {pb.accountNo||'—'} · IFSC {pb.ifsc||'—'}{pb.bankName?` · ${pb.bankName}`:''}</small>:null}</div>
      :<Select showSearch optionFilterProp="label" placeholder="Vendor name" loading={ch.isLoading} options={(ch.data?.vendors??[]).map((x:any)=>({value:x.id,label:x.name}))}/>}
    </Form.Item>
    <Form.Item name="bankAccountId" label="Paid from (our bank account)" rules={[{required:true,message:'Choose the bank account'}]}>
     {banks.length?<div className="qp-banks">{banks.map((b:any)=><div key={b.id} role="button" tabIndex={0} className={`qp-bank${bankId===b.id?' on':''}`} onClick={()=>form.setFieldValue('bankAccountId',b.id)} onKeyDown={e=>{if(e.key==='Enter')form.setFieldValue('bankAccountId',b.id);}}>
       <BankOutlined/><div><b>{b.bankName||b.name}</b><small>{b.last4?`A/c ••${b.last4}`:b.name}{b.ifsc?` · ${b.ifsc}`:''}</small></div>{bankId===b.id&&<CheckOutlined className="qp-tick"/>}</div>)}</div>
      :<Alert type="warning" showIcon message="No company bank account registered" action={<Link to="/accounts/coa">Add bank account</Link>}/>}
    </Form.Item>
    <div className="qp-row"><Form.Item name="payDate" label="Payment date" rules={[{required:true}]}><DatePicker format="DD MMM YYYY" className="full-width" allowClear={false} disabledDate={c=>c.isAfter(dayjs(),'day')}/></Form.Item>
     <Form.Item name="mode" label="Payment mode" rules={[{required:true}]}><Select options={(ch.data?.modes??['NEFT','RTGS','IMPS','CHEQUE']).map((m:string)=>({value:m,label:m==='CHEQUE'?'Cheque':m}))}/></Form.Item></div>
    <Form.Item name="amountPaid" label="Amount paid" rules={[{required:true,message:'Enter the amount paid'}]}
     extra={vendorId&&oi.data?(advance?'Advance against the PO':extra>0?`Open bills ₹${money(open)} · ₹${money(extra)} goes as advance`:`Settles open bills (₹${money(open)} due)`):undefined}>
     <InputNumber className="full-width qp-amount" min={0.01} prefix="₹" size="large" formatter={v=>v?Number(v).toLocaleString('en-IN'):''} parser={v=>Number((v??'').replace(/[^0-9.]/g,'')) as any}/></Form.Item>
    {canPay&&<div className="qp-row"><Form.Item name="reference" label="UTR / cheque no." rules={[{validator:(_,v)=>proof||(v??'').replace(/[^A-Za-z0-9]/g,'').length>=4?Promise.resolve():Promise.reject(new Error('Enter UTR or attach the screenshot'))}]}><Input maxLength={100} placeholder="UTR / reference no."/></Form.Item>
     <Form.Item label="or payment screenshot"><Upload maxCount={1} accept=".pdf,.jpg,.jpeg,.png,.webp" beforeUpload={f=>{setProof(f);form.validateFields(['reference']).catch(()=>{});return false;}} onRemove={()=>{setProof(null);}} fileList={proof?[{uid:'p',name:proof.name,status:'done'} as any]:[]}><Button icon={<UploadOutlined/>} block>Attach screenshot</Button></Upload></Form.Item></div>}
    <Button type="primary" size="large" block htmlType="submit" loading={busy} icon={canPay?<CheckOutlined/>:<SendOutlined/>} disabled={!banks.length}>{canPay?'Submit — payment done':'Send for approval'}</Button>
   </Form></Card></div>
 </Shell>;
}

function FullVendorPaymentForm(){
 const [sp]=useSearchParams();const {id}=useParams(),entity=useEntity(),nav=useNavigate(),[form]=Form.useForm(),[key]=useState(newKey),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const r=useQuery({queryKey:['vendor-payment',id],queryFn:()=>api(`/vendor-payments/${id}`),enabled:!!id}),d=r.data;
 const party=Form.useWatch('party',form)??'supplier',vendorId=Form.useWatch('vendorId',form),lines=Form.useWatch('lines',form),adj=Form.useWatch('adjustments',form),onAcc=Form.useWatch('onAccount',form);
 const ent=d?.entityId??entity;
 const poId=!id?sp.get('poId'):null;
 const poq=useQuery({queryKey:['po-paybank',poId],queryFn:()=>api<any>(`/purchase-orders/${poId}`),enabled:!!poId});
 const pk=useQuery({queryKey:['po-paypack',poId],queryFn:()=>api<any>(`/purchase-orders/${poId}/payment-pack`),enabled:!!poId});
 const pb=(poq.data?.paymentBank&&Object.keys(poq.data.paymentBank).length?poq.data.paymentBank:pk.data?.vendorBank)??null;
 const ch=useQuery({queryKey:['vp-choices',ent,party,sp.get('vendor')],queryFn:()=>api(`/vendor-payments/choices?${qsOf({entity:ent,party,vendor:sp.get('vendor')??undefined})}`),enabled:!!ent});
 const oi=useQuery({queryKey:['vp-open',ent,party,vendorId,id],queryFn:()=>api(`/vendor-payments/open-items?${qsOf({entity:ent,party,vendor:vendorId,payment:id})}`),enabled:!!ent&&!!vendorId});
 useEffect(()=>{if(d)form.setFieldsValue({party:d.party,vendorId:d.vendorId,bankAccountId:d.bankAccountId,payDate:dayjs(d.payDate),mode:d.mode,onAccount:Number(d.onAccount)||undefined,onAccountReason:d.onAccountReason,remarks:d.remarks,
  lines:d.lines.map((l:any)=>({billId:l.billId,amount:Number(l.amount)})),adjustments:d.adjustments.map((a:any)=>({accountId:a.accountId,amount:Number(a.amount),note:a.note}))});},[d,form]);
 const items=oi.data?.items??[],byId=useMemo(()=>Object.fromEntries(items.map((i:any)=>[i.billId,i])),[items]);
 const alloc=(lines??[]).reduce((s:number,l:any)=>s+Number(l?.amount??0),0),adjT=(adj??[]).reduce((s:number,a:any)=>s+Number(a?.amount??0),0),cash=alloc-adjT+Number(onAcc??0);
 const fillAll=()=>form.setFieldValue('lines',items.filter((i:any)=>Number(i.available)>0).map((i:any)=>({billId:i.billId,amount:Number(i.available)})));
 const quick=!id&&!!ch.data?.canRecordPaid,[proof,setProof]=useState<File|null>(null),[asDraft,setAsDraft]=useState(false);
 const save=async(v:any)=>{setBusy(true);setError('');try{const body={party:v.party,vendorId:v.vendorId,bankAccountId:v.bankAccountId,payDate:v.payDate.format('YYYY-MM-DD'),mode:v.mode,onAccount:String(v.onAccount??0),onAccountReason:v.onAccountReason??'',...(!id&&sp.get('poId')?{poId:sp.get('poId'),...(sp.get('advanceId')?{advanceId:sp.get('advanceId')}:{})}:{}),remarks:v.remarks??'',
  lines:(v.lines??[]).filter((l:any)=>l?.billId).map((l:any)=>({billId:l.billId,amount:String(l.amount)})),adjustments:(v.adjustments??[]).filter((a:any)=>a?.accountId).map((a:any)=>({accountId:a.accountId,amount:String(a.amount),note:a.note??''}))};
  if(quick&&!asDraft){
   const x=await api<any>('/vendor-payments/record-paid',{method:'POST',body:{...body,entityId:ent,reference:v.reference??'',hasProof:!!proof},idempotencyKey:key});
   if(proof){try{const fd=new FormData();fd.append('file',proof);fd.append('operationId',newKey());fd.append('entityId',x.entityId);fd.append('ownerType','accounting.vendorpayment');fd.append('ownerId',x.id);fd.append('docType','payment_proof');
    const f=await api<any>('/files/uploads',{method:'POST',body:fd});await api(`/files/${f.id}/complete`,{method:'POST',body:{checksum:f.checksum,expectedVersion:f.version}});}catch(e){setError(`Payment recorded, screenshot did not upload: ${errorText(e)}`);}}
   nav(`/accounts/vendor-payments/${x.id}`);return;}
  const x=await api(id?`/vendor-payments/${id}`:'/vendor-payments',{method:id?'PATCH':'POST',body:id?{...body,expectedVersion:d.version}:{...body,entityId:ent},idempotencyKey:id?undefined:key});nav(`/accounts/vendor-payments/${x.id}`);}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 if(id&&!d)return <Loading r={r} what="payment"/>;
 return <Shell title={id?`Edit ${d.documentNo}`:'New vendor payment'} crumb="Vendor Payment" sub="">
  {poId&&(pb&&Object.keys(pb).length?<Alert type="info" showIcon style={{marginBottom:12}} message={<span><b>Pay to:</b> {pb.accountName||'—'} · A/c {pb.accountNo||'—'} · IFSC {pb.ifsc||'—'}{pb.bankName?` · ${pb.bankName}`:''}</span>}
    description={<span>{poq.data?.paymentBank&&Object.keys(poq.data.paymentBank).length?'As sent with the PO payment request':'From vendor master'}{(pk.data?.bankProof??[]).length?<> · {(pk.data.bankProof as any[]).map((f:any)=><a key={f.id} style={{marginLeft:6}} onClick={()=>openFile(api,f)}>{f.filename||'Cheque / passbook'}</a>)}</>:null}</span>}/>
   :(poq.data||pk.data)&&<Alert type="warning" showIcon style={{marginBottom:12}} message="No bank details on the vendor or the payment request — get them before paying"/>)}
  {ch.data&&!ch.data.booksReady&&<Alert type="warning" showIcon message="Books are not set up for this company"/>}{error&&<Alert type="error" showIcon message={error}/>}
  <Card className="card"><Form form={form} layout="vertical" onFinish={save} initialValues={{party:'supplier',payDate:dayjs(),mode:'RTGS',...(!id&&sp.get('vendor')?{vendorId:sp.get('vendor'),onAccount:Number(sp.get('amount'))||undefined,onAccountReason:sp.get('po')?(sp.get('advance')?`Advance against ${sp.get('po')} (approved)`:`Balance payable against ${sp.get('po')} (PO closed, material received)`):undefined,remarks:sp.get('po')?`PO ${sp.get('po')}`:undefined}:{})}}>
   <div className="wo-form-grid"><Form.Item name="party" label="Pay to" rules={[{required:true}]}><Select disabled={!!id} onChange={()=>form.setFieldsValue({vendorId:undefined,lines:[]})} options={[{value:'supplier',label:'Supplier (material bills)'},{value:'contractor',label:'Contractor (RA bills)'}]}/></Form.Item>
    <Form.Item name="vendorId" label="Vendor" rules={[{required:true}]}><Select showSearch optionFilterProp="label" loading={ch.isLoading} onChange={()=>form.setFieldValue('lines',[])} options={(ch.data?.vendors??[]).map((v:any)=>({value:v.id,label:`${v.name}${v.hasOpenBills?'':' (no open bills)'}`}))}/></Form.Item>
    <Form.Item name="bankAccountId" label="Paid from bank account" rules={[{required:true,message:'Choose the bank account'}]} extra={ch.data&&!(ch.data.banks??[]).some((b:any)=>b.kind==='bank')?<Link to="/accounts/coa">Add company bank account</Link>:undefined}><Select placeholder="Company bank account" options={(ch.data?.banks??[]).map((b:any)=>({value:b.id,label:b.label}))}/></Form.Item>
    <Form.Item name="payDate" label="Payment date" rules={[{required:true}]}><DatePicker format="DD MMM YYYY" className="full-width" disabledDate={c=>c.isAfter(dayjs(),'day')}/></Form.Item>
    <Form.Item name="mode" label="Payment mode" rules={[{required:true}]}><Select options={(ch.data?.modes??['NEFT','RTGS']).map((m:string)=>({value:m,label:m}))}/></Form.Item></div>
   {vendorId&&<Card size="small" className="nested-card" title={`Open payables · available ₹${money(oi.data?.available)} · retention held ₹${money(oi.data?.retentionHeld)}`} extra={<Button onClick={fillAll} disabled={!items.length}>Pay all available</Button>}>
    <Table size="small" rowKey="billId" pagination={false} dataSource={items} locale={{emptyText:'No approved open bills for this vendor'}} scroll={{x:900}} columns={[{title:'Bill',render:(_:any,x:any)=><div className="vd-name"><b>{x.documentNo}</b><small>{x.invoiceNo} · {x.project}{x.workOrder?` · ${x.workOrder}`:''}</small></div>},
     {title:'Bill date',dataIndex:'billDate',render:day},{title:'Due',dataIndex:'dueDate',render:(v:any)=>v?<span className={dayjs(v).isBefore(dayjs(),'day')?'text-danger':''}>{day(v)}</span>:'—'},{title:'Net payable',dataIndex:'netPayable',align:'right' as const,render:money},
     {title:'Retention held',dataIndex:'retentionHeld',align:'right' as const,render:amt},{title:'Paid',dataIndex:'paid',align:'right' as const,render:amt},{title:'In other payments',dataIndex:'reserved',align:'right' as const,render:amt},{title:'Available',dataIndex:'available',align:'right' as const,render:(v:any)=><b>{money(v)}</b>}]}/></Card>}
   <Form.List name="lines">{(fields,{add,remove})=><Card size="small" className="nested-card" title={`Allocation to bills · ₹${money(alloc)}`} extra={<Button icon={<PlusOutlined/>} onClick={()=>add()} disabled={!items.length}>Add bill</Button>}>
    {fields.map(f=>{const it=byId[lines?.[f.name]?.billId];return <div key={f.key} className="wo-form-grid sales-line-row"><Form.Item name={[f.name,'billId']} label="Bill" rules={[{required:true}]}><Select options={items.map((i:any)=>({value:i.billId,label:`${i.documentNo} · ${i.invoiceNo} · available ₹${money(i.available)}`}))}/></Form.Item>
     <Form.Item name={[f.name,'amount']} label="Amount (₹)" rules={[{required:true}]} extra={it&&Number(lines?.[f.name]?.amount)>Number(it.available)?<span className="text-danger">More than available ₹{money(it.available)}</span>:undefined}><InputNumber min={0.01} className="full-width"/></Form.Item>
     <Button aria-label="Remove bill" icon={<MinusCircleOutlined/>} onClick={()=>remove(f.name)}/></div>;})}</Card>}</Form.List>
   <Form.List name="adjustments">{(fields,{add,remove})=><Card size="small" className="nested-card" title={`Adjustments (debit note, LD, recovery) · ₹${money(adjT)}`} extra={<Button icon={<PlusOutlined/>} onClick={()=>add()}>Add adjustment</Button>}>
    {fields.map(f=><div key={f.key} className="wo-form-grid sales-line-row"><Form.Item name={[f.name,'accountId']} label="Credit account" rules={[{required:true}]}><Select showSearch optionFilterProp="label" options={(ch.data?.adjustmentAccounts??[]).map((a:any)=>({value:a.id,label:`${a.code} · ${a.name}`}))}/></Form.Item>
     <Form.Item name={[f.name,'amount']} label="Amount (₹)" rules={[{required:true}]}><InputNumber min={0.01} className="full-width"/></Form.Item><Form.Item name={[f.name,'note']} label="Reason" rules={[{required:true}]}><Input maxLength={200}/></Form.Item>
     <Button aria-label="Remove adjustment" icon={<MinusCircleOutlined/>} onClick={()=>remove(f.name)}/></div>)}</Card>}</Form.List>
   <div className="wo-form-grid"><Form.Item name="onAccount" label="On-account / advance (₹)" extra="Beyond the open payable — needs org-admin approval"><InputNumber min={0} className="full-width"/></Form.Item>
    <Form.Item name="onAccountReason" label="On-account reason" rules={[{required:Number(onAcc)>0,message:'Explain the advance'}]}><Input maxLength={500}/></Form.Item></div>
   {quick&&<div className="wo-form-grid"><Form.Item name="reference" label="UTR / cheque no." rules={[{validator:(_,v)=>asDraft||proof||(v??'').replace(/[^A-Za-z0-9]/g,'').length>=4?Promise.resolve():Promise.reject(new Error('Enter UTR or attach the screenshot'))}]}><Input maxLength={100} placeholder="UTR / reference"/></Form.Item>
    <Form.Item label="Payment screenshot"><Upload maxCount={1} accept=".pdf,.jpg,.jpeg,.png,.webp" beforeUpload={f=>{setProof(f);return false;}} onRemove={()=>{setProof(null);}} fileList={proof?[{uid:'p',name:proof.name,status:'done'} as any]:[]}><Button icon={<UploadOutlined/>}>Attach</Button></Upload></Form.Item></div>}
   {quick&&<div className="wo-form-grid"><Form.Item name="reference" label="UTR / cheque no." rules={[{validator:(_,v)=>asDraft||proof||(v??'').replace(/[^A-Za-z0-9]/g,'').length>=4?Promise.resolve():Promise.reject(new Error('Enter UTR or attach the screenshot'))}]}><Input maxLength={100} placeholder="UTR / reference"/></Form.Item>
    <Form.Item label="Payment screenshot"><Upload maxCount={1} accept=".pdf,.jpg,.jpeg,.png,.webp" beforeUpload={f=>{setProof(f);return false;}} onRemove={()=>{setProof(null);}} fileList={proof?[{uid:'p',name:proof.name,status:'done'} as any]:[]}><Button icon={<UploadOutlined/>}>Attach</Button></Upload></Form.Item></div>}
   <Form.Item name="remarks" label="Remarks"><Input.TextArea rows={2}/></Form.Item>
   <Alert type={cash>0?'info':'warning'} showIcon style={{marginBottom:12}} message={<>Cash from bank: <b>₹{money(cash)}</b> = bills ₹{money(alloc)} − adjustments ₹{money(adjT)} + on-account ₹{money(onAcc??0)}</>}/>
   <Space>{quick?<><Button type="primary" htmlType="submit" loading={busy&&!asDraft} onClick={()=>setAsDraft(false)} icon={<CheckOutlined/>}>Submit — payment done</Button><Button htmlType="submit" loading={busy&&asDraft} onClick={()=>setAsDraft(true)}>Save draft</Button></>:<Button type="primary" htmlType="submit" loading={busy}>Save draft</Button>}<Button onClick={()=>nav(id?`/accounts/vendor-payments/${id}`:'/accounts/vendor-payments')}>Cancel</Button></Space></Form></Card>
 </Shell>;
}

export function VendorPaymentDetail(){
 const {id}=useParams(),nav=useNavigate(),qc=useQueryClient(),{message}=App.useApp(),[form]=Form.useForm(),[modal,setModal]=useState<string>(),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const r=useQuery({queryKey:['vendor-payment',id],queryFn:()=>api(`/vendor-payments/${id}`)}),d=r.data;
 if(!d)return <Loading r={r} what="payment"/>;
 const std=(d.permittedTransitions??[]).filter((a:string)=>['submit','approve','return','reject','cancel'].includes(a)),has=(a:string)=>d.permittedTransitions?.includes(a);
 const open=(m:string)=>{setModal(m);setError('');form.resetFields();};
 const run=async(v:any)=>{setBusy(true);setError('');try{const on=v.on?.format('YYYY-MM-DD');
  if(modal==='release')await api(`/vendor-payments/${id}/release`,{method:'POST',body:{expectedVersion:d.version,reference:v.reference,on}});
  else if(modal==='void')await api(`/vendor-payments/${id}/void`,{method:'POST',body:{expectedVersion:d.version,reason:v.reason}});
  else {const x=await api(`/vendor-payments/${id}/outcome`,{method:'POST',body:{expectedVersion:d.version,outcome:modal,on,reason:v.reason??''}});if(modal==='paid'&&x.ledger?.status!=='posted')message.warning('Paid — the ledger posting is waiting in Module postings');}
  await qc.invalidateQueries();setModal(undefined);message.success('Payment updated');}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const steps=['draft','in_review','approved','released','paid'];
 const simple=!d.lines.length&&!d.adjustments.length;
 return <Shell title={`${d.documentNo} · ${d.vendor}`} crumb="Vendor Payment" sub={`${label(d.party)} · ${d.mode} from ${d.bankLabel||d.bankAccount?.name||''} · ${day(d.payDate)}`}
  actions={<Space wrap><Actions path={`/vendor-payments/${id}`} record={{...d,permittedTransitions:std}} cfg={{approve:{label:d.stage?.roles?.includes('ORG_ADMIN')?'Approve on-account':'Approve payment',hint:'Bill balances are re-checked; the payment is then released by treasury.'}}}/>
   <PrintButton to={`/print/payment-voucher/${id}`} label="Payment voucher PDF"/>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/accounts/vendor-payments/${id}/edit`)}>Edit</Button>}
   {has('release')&&<Button type="primary" icon={<SendOutlined/>} onClick={()=>open('release')}>{d.status==='failed'?'Retry release':'Record bank release'}</Button>}
   {has('paid')&&<Button type="primary" icon={<CheckOutlined/>} onClick={()=>open('paid')}>Bank confirmed paid</Button>}{has('failed')&&<Button danger icon={<WarningOutlined/>} onClick={()=>open('failed')}>Transfer failed</Button>}
   {has('void')&&<Button danger onClick={()=>open('void')}>Void</Button>}</Space>}>
  {!d.recordedPaid&&simple&&<Card className="card" title={label(d.status)}><Descriptions column={{xs:1,md:3}} items={[
   {label:'Vendor',children:<b>{d.vendor}</b>},{label:'Amount',children:<b>₹{money(d.amount)}</b>},{label:'Payment date',children:day(d.payDate)},{label:'Mode',children:d.mode},{label:'Paid from',children:d.bankLabel||'—'},
   {label:'PO',children:d.sourcePo?<Link to={`/procurement/purchase-orders/${d.sourcePo.id}`}>{d.sourcePo.documentNo}</Link>:'—'},{label:'With',children:d.stage?d.stage.name:'—'},{label:'UTR',children:d.utr||'—'},{label:'Prepared by',children:d.createdBy}]}/></Card>}
  {d.recordedPaid&&<Card className="card" title={<Space><CheckOutlined style={{color:'#367A3F'}}/>Payment done</Space>}><Descriptions column={{xs:1,md:3}} items={[
   {label:'Vendor',children:<b>{d.vendor}</b>},{label:'Amount paid',children:<b>₹{money(d.amount)}</b>},{label:'Payment date',children:day(d.payDate)},
   {label:'Mode',children:d.mode},{label:'Paid from',children:d.bankLabel||'—'},{label:'UTR / cheque no.',children:d.recordedPaid.reference&&d.recordedPaid.reference!=='screenshot'?d.recordedPaid.reference:'—'},
   {label:'Payment screenshot',children:(d.proofs??[]).length?<Space wrap>{d.proofs.map((f:any)=><a key={f.id} onClick={()=>openFile(api,f)}>{f.filename}</a>)}</Space>:'—'},
   {label:'Against PO',children:d.sourcePo?<Link to={`/procurement/purchase-orders/${d.sourcePo.id}`}>{d.sourcePo.documentNo}</Link>:'—'},
   {label:'Recorded by',children:`${d.recordedPaid.by} · ${dt(d.recordedPaid.at)}`},{label:'Voucher',children:d.voucher?<Link to={`/accounts/journals/${d.voucher.id}`}>{d.voucher.documentNo}</Link>:'—'},
   ...(Number(d.onAccount)?[{label:'Advance / on-account',children:`₹${money(d.onAccount)}${d.onAccountReason?` · ${d.onAccountReason}`:''}`}]:[]),...(d.remarks?[{label:'Remarks',children:d.remarks}]:[])]}/></Card>}
  {!d.recordedPaid&&!simple&&<><Card className="card"><Space wrap size={6}>{steps.map((s,i)=><Tag key={s} color={steps.indexOf(d.status)>=i?'blue':'default'}>{i+1}. {label(s)}</Tag>)}{['failed','voided','rejected','cancelled'].includes(d.status)&&ptag(d.status)}</Space></Card>
  {d.status==='failed'&&<Alert type="error" showIcon message={`Bank transfer failed: ${d.failureReason}`} description="The attempt is kept below. Bills are free again — retry with a new UTR, or void the payment."/>}
  {d.ledger&&d.ledger.status!=='posted'&&<Alert type="warning" showIcon message={`Ledger posting waiting: ${d.ledger.error}`} action={<Button onClick={()=>nav('/accounts/postings?source=vendor_payment')}>Module postings</Button>}/>}
  <RegisterOverview metrics={[{label:'Bills settled',value:`₹${money(d.allocated)}`,hint:`${d.lines.length} bill(s)`},{label:'Adjustments',value:`₹${money(d.adjustmentsTotal)}`,hint:'debit notes / recoveries'},{label:'On account',value:`₹${money(d.onAccount)}`,hint:Number(d.onAccount)?'extra approval':'none',tone:Number(d.onAccount)?'amber':'slate'},
   {label:'Cash from bank',value:`₹${money(d.amount)}`,hint:d.clearingRef?`UTR ${d.clearingRef}`:'not released',tone:'blue'}]}/>
  <Card className="card"><Descriptions column={{xs:1,md:4}} items={[{label:'Status',children:ptag(d.status)},{label:'Approval',children:d.stage?`With ${d.stage.name}`:'—'},{label:'Cleared on',children:day(d.clearedOn)},{label:'Voucher',children:d.voucher?<Link to={`/accounts/journals/${d.voucher.id}`}>{d.voucher.documentNo}</Link>:'—'},
   {label:'Bank reconciled',children:d.reconciledOn?day(d.reconciledOn):'—'},{label:'Prepared by',children:d.createdBy},{label:'On-account reason',children:d.onAccountReason||'—'},{label:'Remarks',children:d.remarks||'—'}]}/></Card></>}
  <Tabs items={[...((d.recordedPaid||simple)&&!d.lines.length?[]:[{key:'bills',label:'Bills',children:<Card className="card"><Table size="small" rowKey="id" pagination={false} dataSource={d.lines} locale={{emptyText:'On-account payment only'}} columns={[{title:'Bill',render:(_:any,x:any)=><div className="vd-name"><Link to={x.link}>{x.documentNo}</Link><small>{x.invoiceNo} · {x.project}</small></div>},
    {title:'Net payable',dataIndex:'netPayable',align:'right' as const,render:money},{title:'Retention held',dataIndex:'retentionHeld',align:'right' as const,render:amt},{title:'Paid now',dataIndex:'amount',align:'right' as const,render:(v:any)=><b>{money(v)}</b>},{title:'',render:(_:any,x:any)=>x.effective?<Tag color="green">Settled</Tag>:x.active?<Tag>Reserved</Tag>:<Tag>Released</Tag>}]}/></Card>}]),
   ...((d.recordedPaid||simple)&&!d.adjustments.length?[]:[{key:'adj',label:`Adjustments · ${d.adjustments.length}`,children:<Card className="card"><Table size="small" rowKey="accountId" pagination={false} dataSource={d.adjustments} locale={{emptyText:'No adjustments'}} columns={[{title:'Account',render:(_:any,a:any)=><span><b>{a.accountCode}</b> {a.accountName}</span>},{title:'Reason',dataIndex:'note'},{title:'Amount',dataIndex:'amount',align:'right' as const,render:money}]}/></Card>}]),
   ...(d.recordedPaid?[]:[{key:'attempts',label:`Bank attempts · ${d.attempts.length}`,children:<Card className="card"><Table size="small" rowKey="at" pagination={false} dataSource={d.attempts} locale={{emptyText:'Not released yet'}} columns={[{title:'UTR / cheque',dataIndex:'reference'},{title:'Released',render:(_:any,a:any)=>`${day(a.releasedOn)} · ${a.releasedBy}`},
    {title:'Result',render:(_:any,a:any)=>a.outcome==='paid'?<Tag color="green">Paid</Tag>:a.outcome==='failed'?<Tooltip title={a.reason}><Tag color="red">Failed</Tag></Tooltip>:<Tag color="gold">Awaiting bank</Tag>},{title:'Reason',dataIndex:'reason'},{title:'Recorded by',dataIndex:'decidedBy'}]}/></Card>}]),
   {key:'history',label:'History',children:<Card className="card"><History items={d.history}/></Card>}]}/>
  <RecordAttachments inline record={d.id} entity={d.entityId} ownerType="accounting.vendorpayment" basePath={`/accounts/vendor-payments/${d.id}`} editable={!['cancelled','void','voided'].includes(d.status)} title="Supporting documents"/>
  <Modal open={!!modal} title={modal==='release'?'Record bank release':modal==='paid'?'Bank confirmed — mark paid':modal==='failed'?'Transfer failed':'Void payment'} onCancel={()=>setModal(undefined)} footer={null} destroyOnHidden>{error&&<Alert type="error" showIcon message={error} style={{marginBottom:12}}/>}
   <Form form={form} layout="vertical" onFinish={run}>
    {modal==='release'&&<><Form.Item name="reference" label="UTR / cheque / instruction no." rules={[{required:true}]} extra="Never reused in this company — not even a failed one"><Input maxLength={100}/></Form.Item><Form.Item name="on" label="Released on"><DatePicker format="DD MMM YYYY"/></Form.Item></>}
    {modal==='paid'&&<><Alert type="info" showIcon style={{marginBottom:12}} message="Bills are settled and one voucher posts: Dr payable / Cr bank (and adjustment accounts)."/><Form.Item name="on" label="Debited by bank on" extra="Default today"><DatePicker format="DD MMM YYYY"/></Form.Item></>}
    {(modal==='failed'||modal==='void')&&<Form.Item name="reason" label="Reason" rules={[{required:true}]}><Input.TextArea rows={3} maxLength={500}/></Form.Item>}
    <Button type="primary" danger={modal==='failed'||modal==='void'} htmlType="submit" loading={busy}>Confirm</Button></Form></Modal>
 </Shell>;
}

// ---- AC-05 bank reconciliation ---------------------------------------------------------------------------------------------
export function BankReco(){
 const entity=useEntity(),nav=useNavigate(),qc=useQueryClient(),{message}=App.useApp(),[acct,setAcct]=useState<string>(),[selS,setSelS]=useState<string[]>([]),[selL,setSelL]=useState<string[]>([]),[busy,setBusy]=useState(false);
 const [imp,setImp]=useState(false),[file,setFile]=useState<File>(),[rev,setRev]=useState<any>(),[fee,setFee]=useState<any>(),[brs,setBrs]=useState(false),[err,setErr]=useState(''),[form]=Form.useForm(),[showAll,setShowAll]=useState(false),[brsKey]=useState(newKey);
 const base=useQuery({queryKey:['bank-reco',entity],queryFn:()=>api(`/bank-reco?${qsOf({entity})}`)}),b=base.data;
 const account=acct??b?.accounts?.[0]?.id;
 const ws=useQuery({queryKey:['bank-ws',entity,account,showAll],queryFn:()=>api(`/bank-reco/workspace?${qsOf({entity,account,show:showAll?'all':'',matches:showAll?'all':''})}`),enabled:!!account}),w=ws.data;
 const list=useQuery({queryKey:['brs',account],queryFn:()=>api(`/bank-reconciliations?${qsOf({account})}`),enabled:!!account});
 const refresh=async()=>{setSelS([]);setSelL([]);await qc.invalidateQueries();};
 const call=async(fn:()=>Promise<any>,ok:string)=>{setBusy(true);setErr('');try{await fn();message.success(ok);await refresh();return true;}catch(e){setErr(errorText(e));message.error(errorText(e));return false;}finally{setBusy(false);}};
 if(!b)return <Loading r={base} what="bank accounts"/>;
 const ent=b.entity.id;
 const sTot=(w?.statement??[]).filter((s:any)=>selS.includes(s.id)).reduce((a:number,s:any)=>a+Number(s.deposit)-Number(s.withdrawal),0);
 const lTot=(w?.ledger??[]).filter((l:any)=>selL.includes(l.id)).reduce((a:number,l:any)=>a+Number(l.debit)-Number(l.credit),0);
 const match=(statementIds:string[],ledgerIds:string[])=>call(()=>api('/bank-reco/match',{method:'POST',body:{entityId:ent,accountId:account,statementIds,ledgerIds}}),'Match proposed — a checker accepts it');
 const doImport=async()=>{if(!file)return;const fd=new FormData();fd.append('file',file);fd.append('entityId',ent);fd.append('accountId',account!);setBusy(true);setErr('');try{const x=await api('/bank-reco/import',{method:'POST',body:fd});message.success(`${x.new} new line(s), ${x.duplicates} already imported (left as they were)`);setImp(false);setFile(undefined);await refresh();}catch(e:any){setErr([errorText(e),...(e?.fieldErrors?.file??[])].join('\n'));}finally{setBusy(false);}};
 const acc=(b.accounts??[]).find((a:any)=>a.id===account);
 return <Shell title="Bank reconciliation" crumb="Bank Reconciliation" sub="Import the bank statement (CSV) — rows are fingerprinted, so re-importing never disturbs a match. Accept 1:1 and split suggestions, book bank charges through a journal, a checker accepts each match, and the month's BRS must tie before it is locked."
  actions={<Space wrap><Select style={{width:300}} value={account} onChange={v=>{setAcct(v);setSelS([]);setSelL([]);}} options={(b.accounts??[]).map((a:any)=>({value:a.id,label:`${a.code} · ${a.name}`}))} placeholder="Bank account"/>
   {b.can.import&&<Button icon={<UploadOutlined/>} onClick={()=>{setImp(true);setErr('');}} disabled={!account}>Import statement</Button>}
   {b.can.import&&<Button type="primary" onClick={()=>{setBrs(true);setErr('');form.resetFields();}} disabled={!account}>New monthly BRS</Button>}</Space>}>
  {!b.accounts.length&&<Alert type="info" showIcon message="No bank accounts in the chart yet" description="Add a ledger account of kind Bank under Cash & cash equivalents (Chart of accounts)."/>}
  {acc&&<RegisterOverview metrics={[{label:'Book balance',value:`₹${money(acc.bookBalance)}`,hint:`${acc.code} ${acc.name}`,tone:'blue'},{label:'Unmatched statement lines',value:acc.unmatchedStatement,hint:acc.lastStatement?`statement to ${day(acc.lastStatement)}`:'no statement yet',tone:acc.unmatchedStatement?'amber':'slate'},
   {label:'Unmatched ledger lines',value:acc.unmatchedLedger,hint:'issued / deposited, not yet on statement'},{label:'Proposed matches',value:acc.proposed,hint:acc.lastReconciled?`last BRS ${day(acc.lastReconciled)}`:'no BRS locked yet',tone:acc.proposed?'amber':'slate'}]}/>}
  {account&&w&&<Tabs items={[
   {key:'work',label:'Match',children:<Space direction="vertical" className="full-width">
    {(w.suggestions??[]).length>0&&<Card className="card" title={`Suggestions · ${w.suggestions.length}`} extra={b.can.match&&<Button loading={busy} onClick={async()=>{for(const s of w.suggestions.filter((x:any)=>x.kind==='one'&&x.referenceMatch))await api('/bank-reco/match',{method:'POST',body:{entityId:ent,accountId:account,statementIds:s.statementIds,ledgerIds:s.ledgerIds}}).catch(()=>null);message.success('Reference matches proposed');await refresh();}}>Propose all with matching reference</Button>}>
     <Table size="small" rowKey={(s:any)=>s.statementIds.join()+s.ledgerIds.join()} pagination={{pageSize:10}} dataSource={w.suggestions} scroll={{x:900}} columns={[{title:'Type',render:(_:any,s:any)=><Space size={4}><Tag color={s.kind==='one'?'blue':'purple'}>{s.kind==='one'?'1 : 1':'Split'}</Tag>{s.referenceMatch&&<Tag color="green">Ref</Tag>}</Space>},
      {title:'Statement',render:(_:any,s:any)=>s.statement.map((x:any)=><div key={x.id}>{day(x.date)} · {x.description||x.reference} · <b>{money(Number(x.deposit)||Number(x.withdrawal))}</b></div>)},
      {title:'Ledger',render:(_:any,s:any)=>s.ledger.map((x:any)=><div key={x.id}><Link to={`/accounts/journals/${x.voucherId}`}>{x.voucherNo}</Link> · {day(x.date)} · {money(Number(x.debit)||Number(x.credit))}</div>)},
      {title:'Amount',dataIndex:'amount',align:'right' as const,render:money},{title:'',render:(_:any,s:any)=>b.can.match&&<Button size="small" icon={<LinkOutlined/>} loading={busy} onClick={()=>match(s.statementIds,s.ledgerIds)}>Propose</Button>}]}/></Card>}
    {(w.exceptions??[]).length>0&&<Alert type="warning" showIcon message={`${w.exceptions.length} statement line(s) look like bank charges / interest with no entry in books`} description="Create the journal (approved like any JV), then match it."/>}
    <div className="bank-reco-grid">
     <Card className="card" title={<Space>Bank statement<Checkbox checked={showAll} onChange={e=>setShowAll(e.target.checked)}>show matched</Checkbox></Space>}>
      <Table size="small" rowKey="id" pagination={{pageSize:15}} dataSource={w.statement} scroll={{x:620}} rowSelection={b.can.match?{selectedRowKeys:selS,onChange:k=>setSelS(k as string[]),getCheckboxProps:(x:any)=>({disabled:!!x.matchId})}:undefined}
       columns={[{title:'Date',dataIndex:'date',render:day,width:100},{title:'Narration',render:(_:any,x:any)=><div className="vd-name"><span>{x.description}</span><small>{x.reference}</small></div>},{title:'Withdrawal',dataIndex:'withdrawal',align:'right' as const,render:amt},{title:'Deposit',dataIndex:'deposit',align:'right' as const,render:amt},
        {title:'',render:(_:any,x:any)=>x.matchId?<Tag color="green">Matched</Tag>:w.exceptions.some((e:any)=>e.id===x.id)&&b.can.journal?<Button size="small" onClick={()=>{setFee(x);setErr('');form.resetFields();}}>Journal</Button>:null}]}/></Card>
     <Card className="card" title="Books (this bank account)"><Table size="small" rowKey="id" pagination={{pageSize:15}} dataSource={w.ledger} scroll={{x:620}} rowSelection={b.can.match?{selectedRowKeys:selL,onChange:k=>setSelL(k as string[])}:undefined}
       columns={[{title:'Date',dataIndex:'date',render:day,width:100},{title:'Voucher',render:(_:any,x:any)=><div className="vd-name"><Link to={`/accounts/journals/${x.voucherId}`}>{x.voucherNo}</Link><small>{x.sourceRef||x.narrative}</small></div>},{title:'Receipt (Dr)',dataIndex:'debit',align:'right' as const,render:amt},{title:'Payment (Cr)',dataIndex:'credit',align:'right' as const,render:amt}]}/></Card></div>
    {b.can.match&&(selS.length>0||selL.length>0)&&<Card className="card bank-reco-bar"><Space wrap><span>Statement <b>₹{money(sTot)}</b> · Books <b>₹{money(lTot)}</b> · Difference <b className={Math.abs(sTot-lTot)>0.001?'text-danger':''}>₹{money(sTot-lTot)}</b></span>
     <Button type="primary" icon={<LinkOutlined/>} disabled={!selS.length||!selL.length||Math.abs(sTot-lTot)>0.001} loading={busy} onClick={()=>match(selS,selL)}>Propose match</Button><Button onClick={()=>{setSelS([]);setSelL([]);}}>Clear</Button></Space></Card>}
   </Space>},
   {key:'matches',label:`Matches · ${(w.matches??[]).filter((m:any)=>m.status==='proposed').length} to accept`,children:<Card className="card"><Table rowKey="id" dataSource={w.matches} pagination={{pageSize:15}} scroll={{x:1000}} columns={[{title:'Cleared',dataIndex:'clearedOn',render:day,width:110},{title:'Type',dataIndex:'kind',render:(v:string)=>v==='one'?'1 : 1':'Split'},
     {title:'Statement',render:(_:any,m:any)=>m.statement.map((x:any)=><div key={x.id}>{x.description||x.reference}</div>)},{title:'Ledger',render:(_:any,m:any)=>m.ledger.map((x:any)=><div key={x.id}><Link to={`/accounts/journals/${x.voucherId}`}>{x.voucherNo}</Link></div>)},
     {title:'Amount',dataIndex:'amount',align:'right' as const,render:money},{title:'State',render:(_:any,m:any)=><div className="vd-name">{m.status==='accepted'?<Tag color="green">Accepted</Tag>:m.status==='reversed'?<Tooltip title={m.reverseReason}><Tag>Reversed</Tag></Tooltip>:<Tag color="gold">Proposed</Tag>}<small>{m.proposedBy}{m.acceptedBy?` → ${m.acceptedBy}`:''}</small></div>},
     {title:'',render:(_:any,m:any)=>m.status!=='reversed'&&<Space>{m.canAccept&&<Button size="small" type="primary" loading={busy} onClick={()=>call(()=>api(`/bank-reco/matches/${m.id}/accept`,{method:'POST',body:{}}),'Match accepted')}>Accept</Button>}
      <Button size="small" danger icon={<RollbackOutlined/>} onClick={()=>{setRev(m);setErr('');form.resetFields();}}>Unmatch</Button></Space>}]}/></Card>},
   {key:'brs',label:'Monthly BRS',children:<Card className="card"><Table rowKey="id" dataSource={list.data?.items??[]} pagination={false} locale={{emptyText:'No reconciliation statements yet'}} columns={[{title:'BRS',render:(_:any,x:any)=><Link to={`/accounts/brs/${x.id}`}>{x.documentNo}</Link>},{title:'Month',dataIndex:'label'},
     {title:'Statement balance',dataIndex:'statementBalance',align:'right' as const,render:money},{title:'Book balance',dataIndex:'bookBalance',align:'right' as const,render:money},{title:'Difference',dataIndex:'difference',align:'right' as const,render:(v:any)=>Number(v)?<span className="text-danger">{money(v)}</span>:'0.00'},
     {title:'State',dataIndex:'status',render:(v:string)=>v==='approved'?<Tag color="green">Locked</Tag>:tag(v)}]}/></Card>},
   {key:'imports',label:'Imports',children:<Card className="card"><Table size="small" rowKey="id" pagination={false} dataSource={w.statements} locale={{emptyText:'No statement imported'}} columns={[{title:'File',dataIndex:'fileName'},{title:'Period',render:(_:any,s:any)=>`${day(s.from)} – ${day(s.to)}`},{title:'Rows',dataIndex:'rows'},{title:'New',dataIndex:'new'},{title:'Already imported',dataIndex:'duplicates'},{title:'By',render:(_:any,s:any)=>`${s.by} · ${dt(s.at)}`}]}/></Card>}]}/>}
  <Modal open={imp} title="Import bank statement (CSV)" onCancel={()=>setImp(false)} footer={null} destroyOnHidden>{err&&<Alert type="error" showIcon message={<pre className="pre-wrap">{err}</pre>} style={{marginBottom:12}}/>}
   <Alert type="info" showIcon style={{marginBottom:12}} message="Columns: Date, Narration / Description, Ref / Chq no., Withdrawal (Debit), Deposit (Credit), Balance. Dates dd-mm-yyyy, dd/mm/yyyy or yyyy-mm-dd. Rows already imported are skipped and keep their match."/>
   <Upload accept=".csv,text/csv" maxCount={1} beforeUpload={f=>{setFile(f);return false;}} onRemove={()=>setFile(undefined)}><Button icon={<UploadOutlined/>}>Choose CSV</Button></Upload>
   <div style={{marginTop:12}}><Button type="primary" disabled={!file} loading={busy} onClick={doImport}>Import</Button></div></Modal>
  <Modal open={!!rev} title="Unmatch" onCancel={()=>setRev(undefined)} footer={null} destroyOnHidden>{err&&<Alert type="error" showIcon message={err} style={{marginBottom:12}}/>}
   <Form form={form} layout="vertical" onFinish={async(v:any)=>{if(await call(()=>api(`/bank-reco/matches/${rev.id}/reverse`,{method:'POST',body:{reason:v.reason}}),'Match reversed'))setRev(undefined);}}><Form.Item name="reason" label="Why is the match wrong?" rules={[{required:true}]}><Input.TextArea rows={3} maxLength={500}/></Form.Item><Button danger type="primary" htmlType="submit" loading={busy}>Unmatch</Button></Form></Modal>
  <Modal open={!!fee} title="Journal for bank charge / interest" onCancel={()=>setFee(undefined)} footer={null} destroyOnHidden>{err&&<Alert type="error" showIcon message={err} style={{marginBottom:12}}/>}
   {fee&&<Alert type="info" showIcon style={{marginBottom:12}} message={`${day(fee.date)} · ${fee.description} · ₹${money(Number(fee.withdrawal)||Number(fee.deposit))}`} description="A draft journal is created; submit it for the finance checker, then match it here."/>}
   <Form form={form} layout="vertical" initialValues={{accountId:(b.chargeAccounts??[]).find((a:any)=>a.code==='5400')?.id}} onFinish={async(v:any)=>{setBusy(true);setErr('');try{const x=await api('/bank-reco/charge-journal',{method:'POST',body:{statementId:fee.id,accountId:v.accountId,narrative:v.narrative??''}});setFee(undefined);message.success(`Draft ${x.documentNo} created`);nav(`/accounts/journals/${x.id}`);}catch(e){setErr(errorText(e));}finally{setBusy(false);}}}>
    <Form.Item name="accountId" label={Number(fee?.withdrawal)?'Charge to (debit)':'Income account (credit)'} rules={[{required:true}]}><Select showSearch optionFilterProp="label" options={(b.chargeAccounts??[]).map((a:any)=>({value:a.id,label:`${a.code} · ${a.name}`}))}/></Form.Item>
    <Form.Item name="narrative" label="Narration"><Input maxLength={300}/></Form.Item><Button type="primary" htmlType="submit" loading={busy}>Create draft journal</Button></Form></Modal>
  <Modal open={brs} title="New monthly bank reconciliation" onCancel={()=>setBrs(false)} footer={null} destroyOnHidden>{err&&<Alert type="error" showIcon message={err} style={{marginBottom:12}}/>}
   <Form form={form} layout="vertical" initialValues={{month:dayjs().subtract(1,'month')}} onFinish={async(v:any)=>{setBusy(true);setErr('');try{const x=await api('/bank-reconciliations',{method:'POST',idempotencyKey:brsKey,body:{entityId:ent,accountId:account,month:v.month.startOf('month').format('YYYY-MM-DD'),statementBalance:v.statementBalance!=null?String(v.statementBalance):null}});setBrs(false);nav(`/accounts/brs/${x.id}`);}catch(e){setErr(errorText(e));}finally{setBusy(false);}}}>
    <Form.Item name="month" label="Month" rules={[{required:true}]}><DatePicker picker="month" format="MMM YYYY" disabledDate={c=>!c.endOf('month').isBefore(dayjs(),'day')}/></Form.Item>
    <Form.Item name="statementBalance" label="Statement closing balance (₹)" extra="Leave blank to read it from the imported statement"><InputNumber className="full-width"/></Form.Item><Button type="primary" htmlType="submit" loading={busy}>Prepare BRS</Button></Form></Modal>
 </Shell>;
}

export function BrsDetail(){
 const {id}=useParams(),qc=useQueryClient(),{message}=App.useApp(),[busy,setBusy]=useState(false),[reopen,setReopen]=useState(false),[form]=Form.useForm(),[err,setErr]=useState('');
 const r=useQuery({queryKey:['brs-doc',id],queryFn:()=>api(`/bank-reconciliations/${id}`)}),d=r.data;
 if(!d)return <Loading r={r} what="reconciliation"/>;
 const s=d.snapshot??{},it=s.items??{};
 const act=async(action:string,note='')=>{setBusy(true);setErr('');try{await api(`/bank-reconciliations/${id}/transitions`,{method:'POST',body:{expectedVersion:d.version,action,note}});await qc.invalidateQueries();message.success(`${label(action)} done`);setReopen(false);}catch(e){setErr(errorText(e));message.error(errorText(e));}finally{setBusy(false);}};
 const std=(d.permittedTransitions??[]).filter((a:string)=>['submit','approve','return','reject','cancel'].includes(a));
 const row=(k:string,v:any,b?:boolean)=><tr><td>{k}</td><td className="num">{b?<b>{money(v)}</b>:money(v)}</td></tr>;
 const lt=(xs:any[]=[],side:'debit'|'credit')=><Table size="small" rowKey="id" pagination={false} dataSource={xs} locale={{emptyText:'None'}} columns={[{title:'Date',dataIndex:'date',render:day,width:100},{title:'Voucher',render:(_:any,x:any)=><Link to={`/accounts/journals/${x.voucherId}`}>{x.voucherNo}</Link>},{title:'Narration',dataIndex:'narrative',ellipsis:true},{title:'Amount',dataIndex:side,align:'right' as const,render:money}]}/>;
 return <Shell title={`${d.documentNo} · ${d.label}`} crumb="Bank Reconciliation" sub={`${d.account.code} ${d.account.name} · ${day(d.periodStart)} – ${day(d.periodEnd)}`}
  actions={<Space wrap><PrintButton to={`/print/brs/${id}`} label="BRS PDF"/>{d.permittedTransitions?.includes('refresh')&&<Button loading={busy} onClick={()=>act('refresh')}>Refresh figures</Button>}<Actions path={`/bank-reconciliations/${id}`} record={{...d,permittedTransitions:std}} cfg={{submit:{label:'Submit BRS',hint:'Needs nil difference and every match accepted.'},approve:{label:'Approve & lock',hint:'Matches inside this month are frozen until reopened.'}}}/>
   {d.permittedTransitions?.includes('reopen')&&<Button danger onClick={()=>{setReopen(true);form.resetFields();}}>Reopen</Button>}</Space>}>
  {err&&<Alert type="error" showIcon message={err}/>}
  {d.status==='approved'&&<Alert type="success" showIcon message={`Locked ${dt(d.approvedAt)} — matches dated in this month cannot be changed until it is reopened.`}/>}
  {d.status==='reopened'&&<Alert type="warning" showIcon message={`Reopened: ${d.reopenReason}`}/>}
  <RegisterOverview metrics={[{label:'Statement balance',value:`₹${money(d.statementBalance)}`,hint:`as on ${day(d.periodEnd)}`},{label:'Book balance',value:`₹${money(d.bookBalance)}`,hint:'posted ledger'},{label:'Cleared this month',value:`₹${money(d.clearedTotal)}`,hint:'accepted matches',tone:'green'},
   {label:'Difference',value:`₹${money(d.difference)}`,hint:Number(d.difference)?'does not tie':'ties',tone:Number(d.difference)?'amber':'green'}]}/>
  {!!s.proposedMatches&&<Alert type="warning" showIcon message={`${s.proposedMatches} proposed match(es) still need a checker`}/>}
  <Card className="card" title="Reconciliation statement"><table className="brs-table"><tbody>
   {row('Balance as per books',s.bookBalance,true)}{row('Add: cheques / transfers issued, not yet debited by bank',s.unpresentedPayments)}{row('Less: deposits not yet credited by bank',s.uncreditedReceipts)}
   {row('Less: bank debits not in books (charges, etc.)',s.bankDebitsNotInBooks)}{row('Add: bank credits not in books',s.bankCreditsNotInBooks)}{row('Adjusted balance',s.adjustedBalance,true)}{row('Balance as per bank statement',s.statementBalance,true)}
   <tr><td><b>Difference</b></td><td className={`num ${Number(s.difference)?'text-danger':''}`}><b>{money(s.difference)}</b></td></tr></tbody></table></Card>
  <Tabs items={[{key:'u',label:`Issued, not presented · ${it.unpresented?.length??0}`,children:<Card className="card">{lt(it.unpresented,'credit')}</Card>},{key:'c',label:`Deposited, not credited · ${it.uncredited?.length??0}`,children:<Card className="card">{lt(it.uncredited,'debit')}</Card>},
   {key:'s',label:`On statement, not in books · ${it.statementOnly?.length??0}`,children:<Card className="card"><Table size="small" rowKey="id" pagination={false} dataSource={it.statementOnly??[]} locale={{emptyText:'None'}} columns={[{title:'Date',dataIndex:'date',render:day},{title:'Narration',dataIndex:'description'},{title:'Withdrawal',dataIndex:'withdrawal',align:'right' as const,render:amt},{title:'Deposit',dataIndex:'deposit',align:'right' as const,render:amt}]}/></Card>},
   {key:'h',label:'History',children:<Card className="card"><History items={d.history}/></Card>}]}/>
  <Modal open={reopen} title="Reopen reconciliation" onCancel={()=>setReopen(false)} footer={null} destroyOnHidden><Form form={form} layout="vertical" onFinish={(v:any)=>act('reopen',v.note)}><Form.Item name="note" label="Reason" rules={[{required:true}]}><Input.TextArea rows={3}/></Form.Item><Button danger type="primary" htmlType="submit" loading={busy}>Reopen</Button></Form></Modal>
 </Shell>;
}

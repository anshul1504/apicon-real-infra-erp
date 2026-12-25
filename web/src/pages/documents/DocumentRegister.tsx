import {useState} from 'react';
import { Alert, App, Button, Card, Input, Select, Space, Switch, Tag, Tooltip, Typography } from 'antd';
import { Table } from '../../components/DataTable';
import {DownloadOutlined,SafetyCertificateOutlined} from '@ant-design/icons';
import {useInfiniteQuery} from '@tanstack/react-query';
import {Link} from 'react-router-dom';
import dayjs from 'dayjs';
import {api,errorText} from '../../lib/api';
import {useCtx} from '../../lib/context';
import {DOC_TYPES,downloadFile} from '../../lib/documents';
import PageHeader from '../../components/PageHeader';
import RegisterOverview from '../../components/RegisterOverview';
import {State} from '../purchaseReturns/shared';
/** PR-15 procurement document register — every attachment the user can reach through its owning record. */
export default function DocumentRegister(){
 const {project}=useCtx();const {message}=App.useApp();
 const [ownerType,setOwnerType]=useState('');const [docType,setDocType]=useState('');const [history,setHistory]=useState(false);const [text,setText]=useState('');
 const params=(cursor:string)=>new URLSearchParams({...project?{project:project.id}:{},...ownerType?{ownerType}:{},...docType?{docType}:{},...history?{history:'1'}:{},...text?{q:text}:{},...cursor?{cursor}:{},limit:'50'});
 const q=useInfiniteQuery({queryKey:['documents',project?.id,ownerType,docType,history,text],initialPageParam:'',queryFn:({pageParam})=>api<any>(`/documents?${params(pageParam as string)}`),getNextPageParam:(last:any)=>last.nextCursor||undefined});
 const rows:any[]=q.data?.pages.flatMap(p=>p.items)??[];const first=q.data?.pages[0];const s=first?.summary;
 return <Space direction="vertical" size="middle" className="receiving-workspace">
 <PageHeader title="Procurement documents" sub="Signed copies, invoices, challans, certificates and evidence across POs, GRNs, QC, invoices, returns and transfers — each opened only through its owning record." crumbs={[{label:'Procurement'},{label:'Documents'}]}/>
 <RegisterOverview loading={q.isLoading} metrics={[
  {label:'Current documents',value:s?.documents??0,hint:'Latest revision on each record',tone:'blue'},
  {label:'Signed copies',value:s?.signedCopies??0,hint:'Signed PO / agreement copies',tone:'green',onClick:()=>setDocType('signed_copy')},
  {label:'Earlier revisions kept',value:s?.superseded??0,hint:'Superseded — still readable for audit',tone:'slate',onClick:()=>setHistory(true)},
  {label:'Approval evidence',value:s?.approvalEvidence??0,hint:'Frozen on an approval route',tone:'amber'},
 ]}/>
 <Card className="card register-card">{q.isError&&<Alert type="error" showIcon message={errorText(q.error)} action={<Button onClick={()=>q.refetch()}>Retry</Button>}/>}
  <div className="register-filters">
   <Input.Search allowClear placeholder="File name or record no. (PO, GRN, bill…)" aria-label="Search documents" onSearch={v=>setText(v.trim())} style={{maxWidth:320}}/>
   <Select aria-label="Owning record type" value={ownerType} onChange={setOwnerType} style={{minWidth:210}} options={[{value:'',label:'All record types'},...(first?.ownerTypes??[])]}/>
   <Select aria-label="Document type" value={docType} onChange={setDocType} style={{minWidth:220}} options={[{value:'',label:'All document types'},...DOC_TYPES]}/>
   <Space size={6}><Switch size="small" checked={history} onChange={setHistory} aria-label="Include earlier revisions"/><Typography.Text>Include earlier revisions</Typography.Text></Space>
   <Typography.Text type="secondary" style={{marginLeft:'auto'}}>{rows.length} shown</Typography.Text>
  </div>
  <Table rowKey="id" loading={q.isLoading} dataSource={rows} pagination={false} scroll={{x:1050}} rowClassName={r=>r.isCurrent?'':'row-superseded'} columns={[
   {title:'Document',render:(_,r:any)=><div className="vd-name"><b>{r.filename}</b><small><Space size={4} wrap><Tag>{r.docTypeLabel}</Tag>{!r.isCurrent&&<Tag>Superseded</Tag>}{r.approvalLinked&&<Tag color="blue" icon={<SafetyCertificateOutlined/>}>Approval evidence</Tag>}</Space></small></div>},
   {title:'Owning record',render:(_,r:any)=><div className="vd-name"><Link to={r.link}><b>{r.ownerNo}</b></Link><small>{r.ownerLabel}</small></div>},
   {title:'Record status',render:(_,r:any)=><State value={r.ownerStatus}/>},
   {title:'Revision',render:(_,r:any)=><div className="vd-name"><b>Rev {r.revision}</b>{r.ownerRevision!=null&&<small>Record rev {r.ownerRevision}</small>}</div>},
   {title:'Uploaded',render:(_,r:any)=><div className="vd-name"><span>{r.uploadedBy}</span><small>{dayjs(r.createdAt).format('DD MMM YYYY, h:mm A')} · {Math.ceil(r.size/1024)} KB</small></div>},
   {title:'',width:60,render:(_,r:any)=><Tooltip title="Download"><Button type="text" aria-label={'Download '+r.filename} icon={<DownloadOutlined/>} onClick={async()=>{try{await downloadFile(api,r);}catch(e){message.error(errorText(e));}}}/></Tooltip>},
  ]}/>
  {q.hasNextPage&&<Button style={{marginTop:12}} loading={q.isFetchingNextPage} onClick={()=>q.fetchNextPage()}>Load more documents</Button>}
 </Card></Space>;
}

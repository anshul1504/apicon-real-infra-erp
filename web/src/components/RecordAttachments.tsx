import {useEffect,useRef,useState} from 'react';
import { Alert, App, Button, Card, Dropdown, Empty, Input, Select, Space, Tag, Tooltip, Typography, Upload } from 'antd';
import {ArrowLeftOutlined,DeleteOutlined,DownloadOutlined,EyeOutlined,FileImageOutlined,FileOutlined,FilePdfOutlined,HistoryOutlined,MoreOutlined,SafetyCertificateOutlined,ScanOutlined,UploadOutlined} from '@ant-design/icons';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {useLocation,useNavigate} from 'react-router-dom';
import dayjs from 'dayjs';
import {api,errorText,newKey} from '../lib/api';
import {ACCEPT_DOCS,ACCEPT_HINT,DOC_TYPES,DEFAULT_DOC_TYPE,downloadFile,openFile} from '../lib/documents';
type FileRow={id:string;filename:string;size:number;version:number;revision:number;docType:string;docTypeLabel:string;isCurrent:boolean;ownerRevision:number|null;uploadedBy:string;createdAt:string;approvalLinked:boolean;retainedFor?:string|null;supersedesId:string|null;checksum:string;contentType?:string};
import DocumentCapture from './DocumentCapture';
/** PR-15 record documents: classified uploads, revision chain (prior revisions stay readable), approval-evidence lock. */
export default function RecordAttachments({record,entity,editable,ownerType='procurement.materialrequest',basePath,backLabel='Back to request',title='Attachments',inline=false,quickButtons}:{record:string;entity:string;editable:boolean;ownerType?:string;basePath?:string;inline?:boolean;backLabel?:string;title?:string;quickButtons?:{label:string;type:string;accept?:string;capture?:boolean}[]}){
 const [reading,setReading]=useState<FileRow>();
 const nav=useNavigate(),loc=useLocation();const {message}=App.useApp();const qc=useQueryClient();
 const [file,setFile]=useState<File>(),[busy,setBusy]=useState(false),[error,setError]=useState(''),[reason,setReason]=useState(''),[docType,setDocType]=useState(DEFAULT_DOC_TYPE[ownerType]??'other'),[history,setHistory]=useState(false);
 const operation=useRef(newKey());const base=basePath??`/procurement/material-requests/${record}`;
 /** inline: add / revise / withdraw steps live in component state (no route change), for pages without an /attachments route. */
 const [mode,setMode]=useState('');
 const path=inline?(mode?`${base}/attachments/${mode}`:base):loc.pathname;
 const go=(to:string)=>inline?setMode(to.startsWith(base+'/attachments/')?to.slice(base.length+'/attachments/'.length):''):nav(to);
 const rest=path.startsWith(base+'/attachments/')?path.slice(base.length+'/attachments/'.length).split('/'):[];
 const adding=rest[0]==='new';const deleting=rest[1]==='delete';const revising=rest[1]==='revise';const targetId=deleting||revising?rest[0]:undefined;
 useEffect(()=>{operation.current=newKey();setFile(undefined);setError('');setReason('');setDocType(DEFAULT_DOC_TYPE[ownerType]??'other');},[path,ownerType]);
 const q=useQuery({queryKey:['attachments',record,history],queryFn:()=>api<{items:FileRow[]}>(`/files?ownerType=${ownerType}&ownerId=${record}${history?'&history=1':''}`)});
 const all=useQuery({queryKey:['attachments',record,true],enabled:!!targetId,queryFn:()=>api<{items:FileRow[]}>(`/files?ownerType=${ownerType}&ownerId=${record}&history=1`)});
 const selected=(all.data?.items??q.data?.items)?.find(r=>r.id===targetId);
 const refresh=()=>qc.invalidateQueries({queryKey:['attachments',record]});
 const [files,setFiles]=useState<File[]>([]),[quickType,setQuickType]=useState(DEFAULT_DOC_TYPE[ownerType]??'other'),[quick,setQuick]=useState<{done:number;total:number}|null>(null);
 const uploadOne=async(f0:File,type:string)=>{const body=new FormData();body.append('file',f0);body.append('operationId',newKey());body.append('entityId',entity);body.append('ownerType',ownerType);body.append('ownerId',record);body.append('docType',type);
  const f=await api<FileRow>('/files/uploads',{method:'POST',body});await api(`/files/${f.id}/complete`,{method:'POST',body:{checksum:(f as any).checksum,expectedVersion:f.version}});};
 /** Many files at once (drag & drop or phone gallery); each is its own upload so one bad file never blocks the rest. */
 const uploadMany=async(list:File[],type:string,after?:()=>void)=>{if(!list.length)return;setBusy(true);setError('');setQuick({done:0,total:list.length});const bad:string[]=[];
  for(let i=0;i<list.length;i++){try{await uploadOne(list[i],type);}catch(e){bad.push(`${list[i].name}: ${errorText(e)}`);}setQuick({done:i+1,total:list.length});}
  refresh();setBusy(false);setQuick(null);setFiles([]);if(bad.length)setError(bad.join(' · '));else{message.success(list.length>1?`${list.length} documents uploaded`:'Document uploaded');after?.();}};
 const upload=async()=>{if(!revising&&files.length){await uploadMany(files,docType,()=>go(base));return;}if(!file)return;setBusy(true);setError('');try{
  const body=new FormData();body.append('file',file);body.append('operationId',operation.current);body.append('entityId',entity);body.append('ownerType',ownerType);body.append('ownerId',record);
  if(revising&&selected){body.append('supersedesId',selected.id);body.append('supersedesVersion',String(selected.version));}else body.append('docType',docType);
  const f=await api<FileRow>('/files/uploads',{method:'POST',body});await api(`/files/${f.id}/complete`,{method:'POST',body:{checksum:f.checksum,expectedVersion:f.version}});
  refresh();message.success(revising?`Revision ${f.revision} published — earlier revision kept in history`:'Document uploaded');go(base);
 }catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const remove=async()=>{setBusy(true);try{await api(`/files/${selected!.id}`,{method:'DELETE',body:{expectedVersion:selected!.version,reason}});refresh();message.success('Document removed');go(base);}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const download=async(row:FileRow)=>{try{await downloadFile(api,row);}catch(e){message.error(errorText(e));}};
 const dragger=<Upload.Dragger accept={ACCEPT_DOCS} multiple={!revising} maxCount={revising?1:undefined} beforeUpload={f=>{if(f.size>25*1024*1024){message.error(`${f.name}: choose a file up to 25 MB.`);return Upload.LIST_IGNORE;}if(revising)setFile(f);else setFiles(x=>[...x,f]);return false;}} onRemove={f=>{if(revising)setFile(undefined);else setFiles(x=>x.filter(y=>y.name!==f.name));}}><UploadOutlined/><p>{revising?'Choose the new revision':'Choose or drop one or more files'} · {ACCEPT_HINT}</p><Typography.Text type="secondary">Scanned on upload; active content is rejected</Typography.Text></Upload.Dragger>;
 const form=()=>{
  if(!editable)return <Alert type="warning" message="This record can no longer be edited."/>;
  if(adding)return <><Typography.Text strong>Document type</Typography.Text><Select aria-label="Document type" value={docType} onChange={setDocType} options={DOC_TYPES} style={{width:'100%',margin:'6px 0 16px'}}/>{dragger}<Button type="primary" disabled={!files.length} loading={busy} onClick={upload} style={{marginTop:20}}>{quick?`Uploading ${quick.done}/${quick.total}…`:files.length>1?`Upload ${files.length} documents`:'Upload'}</Button></>;
  if(!selected)return <Empty description="Document unavailable"/>;
  if(revising)return <><Alert type="info" showIcon style={{marginBottom:16}} message={`Publishing revision ${selected.revision+1} of “${selected.filename}” (${selected.docTypeLabel})`} description="The current revision stays downloadable in history and on any approval it is linked to."/>{dragger}<Button type="primary" disabled={!file} loading={busy} onClick={upload} style={{marginTop:20}}>Upload new version</Button></>;
  return <><p>{selected.filename} · revision {selected.revision}</p><Input.TextArea aria-label="Attachment removal reason" placeholder="Reason for removing" rows={3} value={reason} onChange={e=>setReason(e.target.value)}/><Button danger type="primary" disabled={!reason.trim()} loading={busy} onClick={remove} style={{marginTop:20}}>Remove</Button></>;
 };
 const view=async(row:FileRow)=>{try{await openFile(api,row);}catch(e){message.error(errorText(e));}};
 const icon=(r:FileRow)=>/^image\//.test(r.contentType??'')||/\.(png|jpe?g|webp)$/i.test(r.filename)?<FileImageOutlined/>:/pdf/.test(r.contentType??'')||/\.pdf$/i.test(r.filename)?<FilePdfOutlined/>:<FileOutlined/>;
 const readable=(r:FileRow)=>r.contentType?.startsWith('image/')||r.contentType==='application/pdf'||/\.(pdf|png|jpe?g|webp)$/i.test(r.filename);
 const pick=(type:string)=><Upload accept={ACCEPT_DOCS} multiple showUploadList={false} disabled={busy} beforeUpload={(f,list)=>{if(f===list[list.length-1])uploadMany(list.filter(x=>x.size<=25*1024*1024),type);return false;}}>
   <Button type="primary" ghost icon={<UploadOutlined/>} loading={busy}>{quick?`Uploading ${quick.done}/${quick.total}…`:'Upload'}</Button></Upload>;
 const items=q.data?.items??[];
 return <Card className="card att-card" title={adding?'Upload document':revising?'Upload new version':deleting?'Remove document':<>{title}{items.length?<span className="att-count">{items.filter(r=>r.isCurrent).length}</span>:null}</>}
  extra={!adding&&!deleting&&!revising&&editable&&<Space size={6}><Select aria-label="Document type" size="middle" value={quickType} onChange={setQuickType} options={DOC_TYPES} showSearch optionFilterProp="label" popupMatchSelectWidth={260} style={{width:190}}/>{pick(quickType)}</Space>}>
  {(error||q.isError)&&<Alert type="error" message={error||errorText(q.error)} style={{marginBottom:16}}/>}
  {adding||deleting||revising?<><Button icon={<ArrowLeftOutlined/>} onClick={()=>go(base)} style={{marginBottom:20}}>{backLabel}</Button>{form()}</>
  :<>{editable&&quickButtons&&<div className="att-buttons">{quickButtons.map(q=><Upload key={q.type} accept={q.accept||ACCEPT_DOCS} multiple showUploadList={false} disabled={busy} beforeUpload={(f,list)=>{if(f===list[list.length-1])uploadMany(list.filter(x=>x.size<=25*1024*1024),q.type);return false;}}><Button icon={<UploadOutlined/>} loading={busy}>{q.label}</Button></Upload>)}</div>}
   {q.isLoading?<Typography.Text type="secondary">Loading…</Typography.Text>:!items.length?<div className="att-empty">{editable?<Upload.Dragger accept={ACCEPT_DOCS} multiple showUploadList={false} disabled={busy} beforeUpload={(f,list)=>{if(f===list[list.length-1])uploadMany(list.filter(x=>x.size<=25*1024*1024),quickType);return false;}}><UploadOutlined/><p>No documents yet — drop files here or click to upload</p><Typography.Text type="secondary" style={{fontSize:12}}>{ACCEPT_HINT}</Typography.Text></Upload.Dragger>:<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No documents"/>}</div>
   :<div className="att-grid">{items.map(r=><div key={r.id} className={`att-file${r.isCurrent?'':' old'}`}>
     <button type="button" className="att-main" onClick={()=>view(r)} title="Open"><span className="att-icon">{icon(r)}</span>
      <span className="att-text"><b>{r.filename}</b><small>{r.docTypeLabel} · {r.uploadedBy} · {dayjs(r.createdAt).format('DD MMM, h:mm A')}</small>
       {(!r.isCurrent||r.approvalLinked)&&<span>{!r.isCurrent&&<Tag>Old version</Tag>}{r.approvalLinked&&<Tag icon={<SafetyCertificateOutlined/>} color="blue">Approval evidence</Tag>}</span>}</span></button>
     <Space size={0} className="att-actions"><Tooltip title="Open"><Button type="text" aria-label={'Open '+r.filename} icon={<EyeOutlined/>} onClick={()=>view(r)}/></Tooltip>
      <Tooltip title="Download"><Button type="text" aria-label={'Download '+r.filename} icon={<DownloadOutlined/>} onClick={()=>download(r)}/></Tooltip>
      {r.isCurrent&&<Dropdown trigger={['click']} menu={{items:[...(readable(r)?[{key:'read',icon:<ScanOutlined/>,label:'Read values from document'}]:[]),...(editable?[{key:'rev',icon:<HistoryOutlined/>,label:'Upload new version'}]:[]),...(editable&&!r.approvalLinked&&!r.retainedFor?[{key:'del',icon:<DeleteOutlined/>,danger:true,label:'Remove'}]:[])],
        onClick:({key})=>key==='read'?setReading(r):key==='rev'?go(`${base}/attachments/${r.id}/revise`):go(`${base}/attachments/${r.id}/delete`)}}><Button type="text" aria-label="More" icon={<MoreOutlined/>}/></Dropdown>}</Space>
    </div>)}</div>}
   {!!items.length&&<div className="att-foot"><a onClick={()=>setHistory(!history)}>{history?'Hide old versions':'Show old versions'}</a></div>}
  </>}
  <DocumentCapture file={reading} open={!!reading} onClose={()=>setReading(undefined)}/>
 </Card>;
}

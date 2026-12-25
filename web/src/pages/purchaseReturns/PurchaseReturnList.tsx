import {useState} from 'react';
import { Alert, Button, Card, Select, Space, Tabs } from 'antd';
import { Table } from '../../components/DataTable';
import {PlusOutlined} from '@ant-design/icons';
import {useInfiniteQuery} from '@tanstack/react-query';
import {Link,useSearchParams} from 'react-router-dom';
import dayjs from 'dayjs';
import {api,errorText} from '../../lib/api';
import {useCtx} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import RegisterOverview,{RegisterToolbar,searchRows} from '../../components/RegisterOverview';
import {BASE,money,State,label} from './shared';
export default function PurchaseReturnList(){
 const {project,me}=useCtx();const [sp,setSp]=useSearchParams();const [text,setText]=useState('');const [status,setStatus]=useState('all');
 const has=(...roles:string[])=>me?.roles.some(r=>r==='SUPER_ADMIN'||roles.includes(r));
 const passesAllowed=has('STORE_KEEPER','STORE_CHECKER','GATE_OPERATOR','PROCUREMENT_BUYER','PROCUREMENT_APPROVER','MANAGEMENT_VIEWER','AUDITOR');
 const creditsAllowed=has('AP_AR_MAKER','FINANCE_CHECKER','MANAGEMENT_VIEWER','AUDITOR');
 const tab=sp.get('tab')==='credits'&&creditsAllowed?'credits':sp.get('tab')==='passes'&&passesAllowed?'passes':'returns';
 const query=(path:string,enabled=true)=>({queryKey:[path,project?.id],initialPageParam:'',enabled,queryFn:({pageParam}:{pageParam:string})=>api(`/${path}?${new URLSearchParams({...project?{project:project.id}:{},...pageParam?{cursor:pageParam}:{}})}`),getNextPageParam:(last:any)=>last.nextCursor||undefined});
 const returns=useInfiniteQuery(query('purchase-returns'));
 const passes=useInfiniteQuery(query('purchase-return-passes',!!passesAllowed));
 const credits=useInfiniteQuery(query('purchase-return-credits',!!creditsAllowed));
 const rows=returns.data?.pages.flatMap(p=>p.items)??[];const passRows=passes.data?.pages.flatMap(p=>p.items)??[];const creditRows=credits.data?.pages.flatMap(p=>p.items)??[];
 const current=tab==='passes'?passes:tab==='credits'?credits:returns;
 const source=tab==='passes'?passRows:tab==='credits'?creditRows:rows;
 const visible=searchRows(status==='all'?source:source.filter((r:any)=>r.status===status),text);
 const states=tab==='passes'?['active','consumed','cancelled']:tab==='credits'?['awaiting_credit','in_review','returned','reconciled','rejected']:['draft','in_review','returned','approved','dispatched','cancelled','rejected'];
 const change=(next:string)=>{setStatus('all');setText('');setSp({tab:next});};
 return <Space direction="vertical" size="middle" className="receiving-workspace"><PageHeader title="Purchase returns" sub="Reserve supplier batches, authorise outward dispatch and reconcile vendor credit independently." crumbs={[{label:'Procurement'},{label:'Purchase Returns'}]} actions={has('STORE_KEEPER')&&<Link to={BASE+'/new'}><Button type="primary" icon={<PlusOutlined/>}>New purchase return</Button></Link>}/>
 <RegisterOverview loading={returns.isLoading} metrics={[
 {label:'Supplier returns',value:rows.length,hint:'Loaded project return documents',tone:'blue'},
 {label:'Awaiting purchase approval',value:rows.filter((r:any)=>r.status==='in_review').length,hint:'Reserved stock awaiting review',tone:'amber'},
 {label:'Ready for dispatch',value:rows.filter((r:any)=>r.status==='approved').length,hint:'Outward authority required',tone:'slate'},
 {label:'Awaiting vendor credit',value:rows.filter((r:any)=>r.status==='dispatched'&&r.creditStatus!=='reconciled').length,hint:'Stock exited; finance follow-up open',tone:'green'},
 ]}/>
 <Card className="card register-card">{current.isError&&<Alert type="error" showIcon message={errorText(current.error)} action={<Button onClick={()=>current.refetch()}>Retry</Button>}/>}
 <RegisterToolbar exportRows={visible} title={tab==='passes'?'Outward pass register':tab==='credits'?'Vendor credit queue':'Supplier return register'} count={visible.length} text={text} onSearch={setText} onRefresh={()=>current.refetch()} loading={current.isFetching}>
 <Tabs activeKey={tab} onChange={change} items={[{key:'returns',label:'Supplier returns'},...passesAllowed?[{key:'passes',label:'Outward gate passes'}]:[],...creditsAllowed?[{key:'credits',label:'Vendor credit reconciliation'}]:[]]}/>
 <Select aria-label="Return register status" value={status} onChange={setStatus} options={[{value:'all',label:'All statuses'},...states.map(s=>({value:s,label:label(s)}))]} style={{minWidth:200}}/>
 </RegisterToolbar>
 {tab==='returns'?<Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" loading={current.isLoading} dataSource={visible} scroll={{x:960}} columns={[
 {title:'Return',render:(_,r:any)=><div className="vd-name"><Link to={`${BASE}/${r.id}`}><b>{r.documentNo}</b></Link><small>{dayjs(r.createdAt).format('DD MMM YYYY')} · {r.createdBy}</small></div>},
 {title:'Supplier',render:(_,r:any)=>r.vendor.name},{title:'Batch lines',dataIndex:'lineCount'},{title:'Expected credit',align:'right',render:(_,r:any)=>money(r.expectedCredit)},
 {title:'Status',render:(_,r:any)=><State value={r.status}/>},{title:'Credit follow-up',render:(_,r:any)=><State value={r.creditStatus}/>},
 ]}/>:tab==='passes'?<Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" loading={current.isLoading} dataSource={visible} scroll={{x:820}} columns={[
 {title:'Pass',render:(_,p:any)=><Link to={`${BASE}/passes/${p.id}`}>{p.documentNo}</Link>},{title:'Return',dataIndex:'returnNo'},{title:'Vehicle',dataIndex:'vehicle'},{title:'Driver',dataIndex:'driverName'},
 {title:'Valid until (IST)',render:(_,p:any)=>new Date(p.validUntil).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'})},{title:'Status',render:(_,p:any)=><State value={p.status}/>},
 ]}/>:<Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" loading={current.isLoading} dataSource={visible} scroll={{x:850}} columns={[
 {title:'Credit case',render:(_,c:any)=><Link to={`${BASE}/credits/${c.id}`}>{c.documentNo}</Link>},{title:'Supplier',dataIndex:'vendor'},{title:'Return',dataIndex:'returnNo'},
 {title:'Expected',align:'right',render:(_,c:any)=>money(c.expectedAmount)},{title:'Vendor credit',render:(_,c:any)=>c.creditNoteNo||'Awaiting note'},{title:'Status',render:(_,c:any)=><State value={c.status}/>},
 ]}/>}
 {current.hasNextPage&&<Button loading={current.isFetchingNextPage} onClick={()=>current.fetchNextPage()}>Load more records</Button>}
 </Card></Space>;
}

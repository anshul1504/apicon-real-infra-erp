import {useState} from 'react';
import { Alert, Button, Card, Select, Space, Tabs } from 'antd';
import { Table } from '../../components/DataTable';
import {PlusOutlined,SettingOutlined} from '@ant-design/icons';
import {useInfiniteQuery} from '@tanstack/react-query';
import {Link,useSearchParams} from 'react-router-dom';
import dayjs from 'dayjs';
import {api,errorText} from '../../lib/api';
import {useCtx} from '../../lib/context';
import PageHeader from '../../components/PageHeader';
import RegisterOverview,{RegisterToolbar,searchRows} from '../../components/RegisterOverview';
import {BASE,money,State,label,Flags} from './shared';
const TABS:Record<string,string[]>={open:['draft','on_hold','returned'],review:['in_review'],posted:['posted'],closed:['cancelled','rejected','reversed']};
export default function BillList(){
 const {project,me}=useCtx();const [sp,setSp]=useSearchParams();const [text,setText]=useState('');const [status,setStatus]=useState('all');
 const has=(...roles:string[])=>me?.roles.some(r=>r==='SUPER_ADMIN'||roles.includes(r));
 const tab=TABS[sp.get('tab')||'']?sp.get('tab')!:'all';
 const q=useInfiniteQuery({queryKey:['material-bills',project?.id],initialPageParam:'',queryFn:({pageParam})=>api(`/material-bills?${new URLSearchParams({...project?{project:project.id}:{},...pageParam?{cursor:pageParam as string}:{}})}`),getNextPageParam:(last:any)=>last.nextCursor||undefined});
 const rows:any[]=q.data?.pages.flatMap(p=>p.items)??[];
 const inTab=tab==='all'?rows:rows.filter(r=>TABS[tab].includes(r.status));
 const visible=searchRows(status==='all'?inTab:inTab.filter(r=>r.status===status),text);
 const sum=(list:any[])=>money(list.reduce((a,r)=>a+Number(r.netPayable),0));
 const posted=rows.filter(r=>r.status==='posted');
 return <Space direction="vertical" size="middle" className="receiving-workspace">
 <PageHeader title="Material billing" sub="Capture supplier invoices, three-way match PO ↔ accepted GRN ↔ invoice, and post AP only after finance approval." crumbs={[{label:'Procurement'},{label:'Material Billing'}]} actions={<Space wrap>{has('FINANCE_CHECKER')&&<Link to={BASE+'/policy'}><Button icon={<SettingOutlined/>}>Match tolerances</Button></Link>}{has('AP_AR_MAKER')&&<Link to={BASE+'/new'}><Button type="primary" icon={<PlusOutlined/>}>New supplier invoice</Button></Link>}</Space>}/>
 <RegisterOverview loading={q.isLoading} metrics={[
 {label:'Match exceptions on hold',value:rows.filter(r=>r.status==='on_hold').length,hint:'Qty, rate, tax or charge breach',tone:'amber',onClick:()=>{setSp({tab:'open'});setStatus('on_hold');}},
 {label:'Awaiting finance approval',value:rows.filter(r=>r.status==='in_review').length,hint:'Submitted by AP clerk',tone:'blue',onClick:()=>setSp({tab:'review'})},
 {label:'Posted to AP',value:posted.length,hint:`Net payable ${sum(posted)}`,tone:'green',onClick:()=>setSp({tab:'posted'})},
 {label:'Open invoice value',value:sum(rows.filter(r=>!['posted','cancelled','rejected','reversed'].includes(r.status))),hint:'Not yet posted (net of deductions)',tone:'slate'},
 ]}/>
 <Card className="card register-card">{q.isError&&<Alert type="error" showIcon message={errorText(q.error)} action={<Button onClick={()=>q.refetch()}>Retry</Button>}/>}
 <RegisterToolbar exportRows={visible} title="Supplier invoice register" count={visible.length} text={text} onSearch={setText} onRefresh={()=>q.refetch()} loading={q.isFetching}>
 <Tabs activeKey={tab} onChange={k=>{setStatus('all');setSp(k==='all'?{}:{tab:k});}} items={[{key:'all',label:'All invoices'},{key:'open',label:'Open / on hold'},{key:'review',label:'Finance review'},{key:'posted',label:'Posted'},{key:'closed',label:'Closed'}]}/>
 <Select aria-label="Invoice status" value={status} onChange={setStatus} style={{minWidth:180}} options={[{value:'all',label:'All statuses'},...(tab==='all'?Object.values(TABS).flat():TABS[tab]).map(s=>({value:s,label:label(s)}))]}/>
 </RegisterToolbar>
 <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" loading={q.isLoading} dataSource={visible} scroll={{x:1100}} columns={[
 {title:'Bill',render:(_,r:any)=><div className="vd-name"><Link to={`${BASE}/${r.id}`}><b>{r.documentNo}</b></Link><small>{r.project}</small></div>},
 {title:'Supplier invoice',render:(_,r:any)=><div className="vd-name"><b>{r.invoiceNo}</b><small>{dayjs(r.invoiceDate).format('DD MMM YYYY')}{r.dueDate&&` · due ${dayjs(r.dueDate).format('DD MMM')}`}</small></div>},
 {title:'Supplier',dataIndex:'vendor'},
 {title:'Gross',align:'right',render:(_,r:any)=>money(r.gross)},
 {title:'Net payable',align:'right',render:(_,r:any)=><b>{money(r.netPayable)}</b>},
 {title:'Match',render:(_,r:any)=>r.status==='draft'?<span className="muted">Not matched</span>:<Flags codes={(r.flags??[]).map((f:any)=>f.code)}/>},
 {title:'Status',render:(_,r:any)=><State value={r.status}/>},
 ]}/>
 {q.hasNextPage&&<Button loading={q.isFetchingNextPage} onClick={()=>q.fetchNextPage()}>Load more records</Button>}
 </Card></Space>;
}

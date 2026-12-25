import RecordAttachments from '../../components/RecordAttachments';
import {useEffect,useState} from 'react';
import type {ReactNode} from 'react';
import dayjs from 'dayjs';
import { Alert, App, Button, Card, DatePicker, Descriptions, Empty, Form, Input, InputNumber, Modal, Popconfirm, Select, Space, Switch, Tabs, Tag, Timeline, Tooltip, Typography } from 'antd';
import { Table } from '../../components/DataTable';
import {BookOutlined,CheckCircleOutlined,DeleteOutlined,DownloadOutlined,EditOutlined,LockOutlined,MinusCircleOutlined,PlusOutlined,RollbackOutlined,SyncOutlined,UnlockOutlined,WarningOutlined} from '@ant-design/icons';
import {Link,useNavigate,useParams,useSearchParams} from 'react-router-dom';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {api,errorText,newKey} from '../../lib/api';
import {useCtx} from '../../lib/context';
import {PrintButton} from '../../components/PrintDoc';
import PageHeader from '../../components/PageHeader';
import RegisterOverview,{RegisterToolbar} from '../../components/RegisterOverview';
import {downloadCsv} from '../contracts/WorkOrders';
import {label,day,dt,tag,opt,qsOf,Loading,Actions} from '../hr/Hr';

const CRUMB={label:'Accounts & Tally',to:'/accounts'};
const money=(v:any)=>v===null||v===undefined||v===''?'—':Number(v).toLocaleString('en-IN',{minimumFractionDigits:2,maximumFractionDigits:2});
const amt=(v:any)=>Number(v)?money(v):<span className="muted">—</span>;
const KIND:Record<string,string>={ledger:'Ledger',bank:'Bank',cash:'Cash',receivable:'Receivable (control)',payable:'Payable (control)',tax:'Duties & taxes',control:'Control (module-posted)'};
const NATURE:Record<string,string>={asset:'Asset',liability:'Liability',equity:'Equity',income:'Income',expense:'Expense'};
const LINES:Record<string,string>={equity_share_capital:'Equity share capital',other_equity:'Other equity',long_term_borrowings:'Long-term borrowings',other_non_current_liabilities:'Other non-current liabilities',short_term_borrowings:'Short-term borrowings',
 trade_payables:'Trade payables',other_current_liabilities:'Other current liabilities',short_term_provisions:'Short-term provisions',ppe:'Property, plant & equipment',cwip:'Capital work-in-progress',non_current_investments:'Non-current investments',
 long_term_loans_advances:'Long-term loans & advances',inventories:'Inventories',trade_receivables:'Trade receivables',cash_and_equivalents:'Cash & cash equivalents',short_term_loans_advances:'Short-term loans & advances',other_current_assets:'Other current assets',
 revenue_from_operations:'Revenue from operations',other_income:'Other income',cost_of_materials:'Cost of materials consumed',subcontract_cost:'Sub-contract cost',employee_benefits:'Employee benefits expense',finance_costs:'Finance costs',depreciation:'Depreciation & amortisation',other_expenses:'Other expenses',tax_expense:'Tax expense'};
const VKIND:Record<string,string>={manual:'Journal',opening:'Opening balance',system:'Module posting',reversal:'Reversal'};
const STATE:Record<string,string>={open:'green',closing:'gold',closed:'default',draft:'gold',in_review:'gold',returned:'gold',rejected:'red'};
const SRC:Record<string,string>={pending:'gold',exception:'red',posted:'green',ignored:'default'};
const ERR:Record<string,string>={NO_POLICY:'Posting policy not signed',UNMAPPED_KEY:'Key not mapped',PERIOD_LOCKED:'Period locked',ACCOUNT_CLOSED:'Account closed',PROJECT_REQUIRED:'Project missing',NO_BOOKS:'Books not set up',UNBALANCED:'Unbalanced source'};
const useEntity=()=>{const {entity}=useCtx();return entity?.id;};
const fyStart=()=>{const t=dayjs();return (t.month()>=3?t:t.subtract(1,'year')).month(3).date(1).format('YYYY-MM-DD');};

function History({items=[]}:{items?:any[]}){return items.length?<Timeline items={items.map((h:any)=>({children:<span><b>{label(h.action)}</b> · {h.by??'System'} · {dt(h.at)}{h.note&&<div className="muted">{h.note}</div>}</span>}))}/>:<Empty description="No activity yet"/>;}
function Shell({title,sub,actions,children,crumb}:{title:string;sub:ReactNode;actions?:ReactNode;children:ReactNode;crumb?:string}){
 return <Space direction="vertical" className="full-width"><PageHeader title={title} sub={sub} crumbs={[CRUMB,{label:crumb??title}]} actions={actions}/>{children}</Space>;
}
function NoBooks({entity}:{entity?:string}){
 const nav=useNavigate();const r=useQuery({queryKey:['books',entity],queryFn:()=>api(`/ledger?${qsOf({entity})}`)});
 if(!r.data||r.data.booksReady)return null;
 return <Alert type="warning" showIcon message="Books are not set up for this company" description="Install the default construction chart of accounts and posting policy first." action={<Button onClick={()=>nav('/accounts')}>Set up books</Button>}/>;
}

// ---- Books overview (setup, module postings, exceptions) ---------------------------------------------------------------
export function AccountsHome(){
 const entity=useEntity(),qc=useQueryClient(),nav=useNavigate(),{message}=App.useApp(),[busy,setBusy]=useState(false);
 const r=useQuery({queryKey:['books',entity],queryFn:()=>api(`/ledger?${qsOf({entity})}`)});const d=r.data;
 const run=async(path:string,body:any,ok:(x:any)=>string,go?:(x:any)=>string)=>{setBusy(true);try{const x=await api(path,{method:'POST',body});message.success(ok(x));await qc.invalidateQueries();if(go)nav(go(x));}catch(e){message.error(errorText(e));}finally{setBusy(false);}};
 if(!d)return <Loading r={r} what="books"/>;
 const posted=d.sources.reduce((a:number,s:any)=>a+s.posted,0),ex=d.sources.reduce((a:number,s:any)=>a+s.exception+s.pending,0);
 return <Shell title="Books" crumb="Overview" sub="In-house ledger: every approved module posting (material bills, contractor bills, client certificates & receipts, payroll) lands here exactly once through the finance-signed posting policy."
  actions={<Space>{d.canSync&&d.booksReady&&<Button icon={<SyncOutlined/>} loading={busy} onClick={()=>run('/ledger/sync',{entityId:d.entityId},(x:any)=>`${x.posted} posted · ${x.exceptions} exception(s)`)}>Sync module postings</Button>}
   <Button type="primary" icon={<PlusOutlined/>} onClick={()=>nav('/accounts/journals/new')} disabled={!d.booksReady}>New journal</Button></Space>}>
  {!d.booksReady&&<Card className="card"><Space direction="vertical"><Typography.Title level={5} style={{margin:0}}>Set up the books</Typography.Title>
   <span>Installs the Schedule III group tree and a construction-contractor chart (contract revenue, sub-contract cost, retention, TDS 194C, GST input / output, GST-TDS credit, BOCW cess, PF / ESI / PT, bank clearing…) and a <b>draft</b> posting policy that maps every module key to an account. Nothing posts until the finance checker signs that policy.</span>
   {d.canSetUp?<Button type="primary" icon={<BookOutlined/>} loading={busy} onClick={()=>run('/gl-accounts/install',{entityId:d.entityId},()=>'Books set up — review and submit the posting policy',(x:any)=>`/accounts/policy/${x.policyId}`)}>Install default chart & policy</Button>
    :<Alert type="info" message="Ask the accountant or finance checker to set up the books."/>}</Space></Card>}
  {d.booksReady&&<>
   {!d.policy&&<Alert type="warning" showIcon message="No signed posting policy — module postings wait as exceptions" action={d.draftPolicy&&<Button onClick={()=>nav(`/accounts/policy/${d.draftPolicy.id}`)}>Open {d.draftPolicy.documentNo}</Button>}/>}
   <RegisterOverview metrics={[{label:'Module postings in ledger',value:posted,hint:'one voucher per source event',tone:'green'},{label:'Waiting / exceptions',value:ex,hint:'nothing posted for these',tone:ex?'amber':'slate',onClick:()=>nav('/accounts/postings?status=exception')},
    {label:'Unmapped keys',value:d.unmapped.length,hint:'add them to the posting policy',tone:d.unmapped.length?'amber':'slate'},{label:'Posting policy',value:d.policy?d.policy.documentNo:'Not signed',hint:d.policy?`effective ${day(d.policy.effectiveFrom)}`:'finance checker signs off',tone:d.policy?'blue':'amber',onClick:()=>nav('/accounts/policy')}]}/>
   <Card className="card" title="Module postings by source"><Table rowKey="type" pagination={false} dataSource={d.sources} columns={[{title:'Source',dataIndex:'label'},{title:'In ledger',dataIndex:'posted'},
    {title:'Waiting',render:(_:any,x:any)=>x.pending+x.exception?<Link to={`/accounts/postings?source=${x.type}&status=exception`}><Tag color="red">{x.pending+x.exception}</Tag></Link>:'0'}]}/></Card>
   {d.unmapped.length>0&&<Card className="card" title="Keys without an account" extra={<Link to="/accounts/policy">Posting policy</Link>}><Space wrap>{d.unmapped.map((u:any)=><Tag key={u.key} color="gold">{u.key} · {u.events} event(s)</Tag>)}</Space></Card>}
   <Card className="card" title="Books"><Space wrap>{[['/accounts/coa','Chart of accounts'],['/accounts/ledgers','Groups & roll-up'],['/accounts/journals','Journals (JV)'],['/accounts/trial-balance','Trial balance'],['/accounts/periods','Periods & lock'],['/accounts/postings','Module postings']].map(([to,l])=><Button key={to} onClick={()=>nav(to)}>{l}</Button>)}</Space></Card></>}
 </Shell>;
}

// ---- AC-01 chart of accounts ------------------------------------------------------------------------------------------
export function ChartOfAccounts(){
 const entity=useEntity(),nav=useNavigate(),[search,setSearch]=useState(''),[nature,setNature]=useState<string>(),[kind,setKind]=useState<string>(),[status,setStatus]=useState<string>();
 const qs=qsOf({entity,search,nature,kind,status}),r=useQuery({queryKey:['gl-accounts',qs],queryFn:()=>api(`/gl-accounts?${qs}`)}),ch=useQuery({queryKey:['gl-choices',entity],queryFn:()=>api(`/gl-accounts/choices?${qsOf({entity})}`)});
 const rows=r.data?.items??[];
 return <Shell title="Chart of Accounts" sub="Accountant drafts, finance checker approves (opens it for posting). Accounts with postings are never deleted — they are closed from a date. Control accounts are posted only by their module."
  actions={ch.data?.canCreate&&<Button type="primary" icon={<PlusOutlined/>} onClick={()=>nav('/accounts/coa/new')} disabled={!ch.data?.booksReady}>New account</Button>}>
  <NoBooks entity={entity}/>
  <RegisterOverview loading={r.isLoading} metrics={[{label:'Open accounts',value:rows.filter((x:any)=>x.state==='open').length,hint:'approved, accepting postings',tone:'green'},{label:'Awaiting approval',value:rows.filter((x:any)=>x.status==='in_review').length,hint:'finance checker',tone:'amber'},
   {label:'Bank & cash',value:rows.filter((x:any)=>['bank','cash'].includes(x.kind)).length,hint:'reconciled accounts'},{label:'Closed',value:rows.filter((x:any)=>x.closedFrom).length,hint:'history kept',tone:'slate'}]}/>
  <Card className="card register-card"><RegisterToolbar title="Accounts" count={rows.length} text={search} onSearch={setSearch} onRefresh={()=>r.refetch()} loading={r.isFetching}>
   <div className="register-filters"><Space wrap><Select allowClear placeholder="Nature" style={{width:150}} value={nature} onChange={setNature} options={opt(Object.keys(NATURE),NATURE)}/>
    <Select allowClear placeholder="Type" style={{width:200}} value={kind} onChange={setKind} options={opt(Object.keys(KIND),KIND)}/><Select allowClear placeholder="Any state" style={{width:150}} value={status} onChange={setStatus} options={opt(['draft','in_review','approved','rejected'])}/></Space></div></RegisterToolbar>
   <Table rowKey="id" dataSource={rows} loading={r.isLoading} scroll={{x:1000}} pagination={{pageSize:50}} columns={[
    {title:'Code',dataIndex:'code',width:90,render:(v:string,x:any)=><Link to={`/accounts/coa/${x.id}`}><b>{v}</b></Link>},{title:'Account',dataIndex:'name',render:(v:string,x:any)=><div className="vd-name"><b>{v}</b><small>{x.groupPath.join(' › ')}</small></div>},
    {title:'Type',dataIndex:'kind',render:(v:string)=>KIND[v]??v},{title:'Nature',dataIndex:'nature',render:(v:string)=>NATURE[v]},
    {title:'Balance',align:'right' as const,render:(_:any,x:any)=>Number(x.balance?.amount)?<Link to={`/accounts/ledger/${x.id}`}>{money(x.balance.amount)} {x.balance.side}</Link>:<span className="muted">—</span>},
    {title:'State',render:(_:any,x:any)=><Space size={4}><Tag color={STATE[x.state]??'blue'}>{x.state==='closing'?`Closes ${day(x.closedFrom)}`:label(x.state)}</Tag>{!x.postingAllowed&&<Tooltip title="Posted only by its module"><Tag>Control</Tag></Tooltip>}{x.requiresProject&&<Tag color="blue">Project</Tag>}</Space>}]}/></Card>
 </Shell>;
}

export function AccountForm(){
 const {id}=useParams(),entity=useEntity(),nav=useNavigate(),[form]=Form.useForm(),[key]=useState(newKey),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const r=useQuery({queryKey:['gl-account',id],queryFn:()=>api(`/gl-accounts/${id}`),enabled:!!id}),d=r.data;
 const ch=useQuery({queryKey:['gl-choices',d?.entityId??entity],queryFn:()=>api(`/gl-accounts/choices?${qsOf({entity:d?.entityId??entity})}`)});
 const kind=Form.useWatch('kind',form);
 useEffect(()=>{if(d)form.setFieldsValue(d);},[d,form]);
 if(id&&!d)return <Loading r={r} what="account"/>;
 const save=async(v:any)=>{setBusy(true);setError('');try{const x=await api(id?`/gl-accounts/${id}`:'/gl-accounts',{method:id?'PATCH':'POST',body:id?{...v,expectedVersion:d.version}:{...v,entityId:ch.data?.entityId},idempotencyKey:id?undefined:key});nav(`/accounts/coa/${x.id}`);}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const groups=(ch.data?.groups??[]).filter((g:any)=>g.leaf);
 return <Shell title={id?`Edit ${d.code}`:'New account'} crumb="Chart of Accounts" sub="Choose the lowest-level group; its statement line decides where the account appears in the balance sheet or P&L.">
  {error&&<Alert type="error" showIcon message={error}/>}
  <Card className="card"><Form form={form} layout="vertical" onFinish={save} initialValues={{kind:'ledger',postingAllowed:true,requiresProject:false}}><div className="wo-form-grid">
   <Form.Item name="code" label="Account code" rules={[{required:true}]}><Input maxLength={30} placeholder="e.g. 3420"/></Form.Item>
   <Form.Item name="name" label="Account name" rules={[{required:true}]}><Input maxLength={160}/></Form.Item>
   <Form.Item name="groupId" label="Group" rules={[{required:true}]}><Select showSearch optionFilterProp="label" options={groups.map((g:any)=>({value:g.id,label:`${g.path} (${NATURE[g.nature]})`}))}/></Form.Item>
   <Form.Item name="kind" label="Account type"><Select options={opt(Object.keys(KIND),KIND)}/></Form.Item>
   <Form.Item name="postingAllowed" label="Manual journals allowed" valuePropName="checked" tooltip="Off = control account, posted only by its module"><Switch/></Form.Item>
   <Form.Item name="requiresProject" label="Project dimension required" valuePropName="checked" tooltip="Income / expense accounts only"><Switch/></Form.Item>
   {kind==='bank'&&<><Form.Item name="bankName" label="Bank" rules={[{required:true}]}><Input maxLength={120}/></Form.Item><Form.Item name="bankAccountLast4" label="Account no. (last 4 digits)"><Input maxLength={4}/></Form.Item>
    <Form.Item name="ifsc" label="IFSC"><Input maxLength={11} style={{textTransform:'uppercase'}}/></Form.Item></>}
   <Form.Item name="description" label="Description" style={{gridColumn:'1 / -1'}}><Input maxLength={300}/></Form.Item></div>
   <Space><Button type="primary" htmlType="submit" loading={busy}>Save draft</Button><Button onClick={()=>nav(-1)}>Cancel</Button></Space></Form></Card>
 </Shell>;
}

export function AccountDetail(){
 const {id}=useParams(),nav=useNavigate(),qc=useQueryClient(),{message}=App.useApp(),[open,setOpen]=useState<'close'|'reopen'>(),[form]=Form.useForm(),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const r=useQuery({queryKey:['gl-account',id],queryFn:()=>api(`/gl-accounts/${id}`)}),d=r.data;
 if(!d)return <Loading r={r} what="account"/>;
 const act=async(v:any)=>{setBusy(true);setError('');try{await api(`/gl-accounts/${id}/${open}`,{method:'POST',body:{expectedVersion:d.version,reason:v.reason,closedFrom:v.closedFrom?.format('YYYY-MM-DD')}});await qc.invalidateQueries();setOpen(undefined);message.success(open==='close'?'Account closed from the date':'Account reopened');}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const del=async()=>{try{await api(`/gl-accounts/${id}`,{method:'DELETE'});message.success('Draft account deleted');await qc.invalidateQueries();nav('/accounts/coa');}catch(e){message.error(errorText(e));}};
 return <Shell title={`${d.code} · ${d.name}`} crumb="Chart of Accounts" sub={d.groupPath.join(' › ')}
  actions={<Space wrap><Actions path={`/gl-accounts/${id}`} record={d}/>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/accounts/coa/${id}/edit`)}>Edit</Button>}
   {d.canClose&&(d.closedFrom?<Button icon={<UnlockOutlined/>} onClick={()=>{setOpen('reopen');form.resetFields();}}>Reopen</Button>:<Button danger icon={<LockOutlined/>} onClick={()=>{setOpen('close');form.resetFields();}}>Close account</Button>)}
   {d.canDelete&&<Popconfirm title="Delete this draft account?" onConfirm={del}><Button danger icon={<DeleteOutlined/>}>Delete</Button></Popconfirm>}
   {d.status==='approved'&&<Button type="primary" icon={<BookOutlined/>} onClick={()=>nav(`/accounts/ledger/${id}`)}>Open ledger</Button>}</Space>}>
  {d.closedFrom&&<Alert type="warning" showIcon message={`Closed from ${day(d.closedFrom)} — postings dated on or after are refused`} description={d.closeReason}/>}
  <Card className="card"><Descriptions column={{xs:1,md:3}} items={[{label:'Status',children:<Tag color={STATE[d.state]??'blue'}>{label(d.state)}</Tag>},{label:'Nature',children:NATURE[d.nature]},{label:'Type',children:KIND[d.kind]},
   {label:'Balance (all posted)',children:<b>{money(d.balance.amount)} {d.balance.side}</b>},{label:'Last posting',children:day(d.lastPostingOn)},{label:'Manual journals',children:d.postingAllowed?'Allowed':'No — control account'},
   {label:'Project dimension',children:d.requiresProject?'Required':'Optional'},...(d.kind==='bank'?[{label:'Bank',children:`${d.bankName}${d.bankAccountLast4?` · XXXX${d.bankAccountLast4}`:''}${d.ifsc?` · ${d.ifsc}`:''}`}]:[]),
   {label:'Module keys mapped here',children:d.mappedKeys.length?<Space wrap size={4}>{d.mappedKeys.map((k:string)=><Tag key={k}>{k}</Tag>)}</Space>:'—'},{label:'Approval',children:d.stage?`With ${d.stage.name}`:d.status==='approved'?'Approved':'—'},
   {label:'Description',children:d.description||'—'}]}/></Card>
  {d.hasPostings&&!d.canDelete&&<Alert type="info" showIcon message="This account has journal lines — it can only be closed, never deleted."/>}
  <Card className="card" title="History"><History items={d.history}/></Card>
  <Modal open={!!open} title={open==='close'?'Close account':'Reopen account'} onCancel={()=>setOpen(undefined)} footer={null} destroyOnHidden>{error&&<Alert type="error" showIcon message={error} style={{marginBottom:12}}/>}
   <Form form={form} layout="vertical" onFinish={act}>{open==='close'&&<Form.Item name="closedFrom" label="Closed from" rules={[{required:true}]} extra="Must be after the last posting; history stays"><DatePicker format="DD MMM YYYY" disabledDate={c=>c.isBefore(dayjs(),'day')}/></Form.Item>}
    <Form.Item name="reason" label="Reason" rules={[{required:true}]}><Input.TextArea rows={3} maxLength={300}/></Form.Item><Button type="primary" htmlType="submit" loading={busy}>Confirm</Button></Form></Modal>
 </Shell>;
}

// ---- AC-02 groups & roll-up -------------------------------------------------------------------------------------------
export function Groups(){
 const entity=useEntity(),qc=useQueryClient(),{message}=App.useApp(),[edit,setEdit]=useState<any>(),[form]=Form.useForm(),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const r=useQuery({queryKey:['account-groups',entity],queryFn:()=>api(`/account-groups?${qsOf({entity})}`)}),ch=useQuery({queryKey:['gl-choices',entity],queryFn:()=>api(`/gl-accounts/choices?${qsOf({entity})}`)});
 const d=r.data;
 const parent=Form.useWatch('parentId',form),natureW=Form.useWatch('nature',form);
 if(!d)return <><NoBooks entity={entity}/><Loading r={r} what="groups"/></>;
 const byId:Record<string,any>=Object.fromEntries(d.items.map((g:any)=>[g.id,g]));
 const nature=parent?byId[parent]?.nature:natureW;
 const lines=(ch.data?.statementLines??{})[['income','expense'].includes(nature)?'pl':'bs']??[];
 const save=async(v:any)=>{setBusy(true);setError('');try{if(edit?.id)await api(`/account-groups/${edit.id}`,{method:'PATCH',body:{...v,expectedVersion:edit.version}});else await api('/account-groups',{method:'POST',body:{...v,entityId:d.entityId}});await qc.invalidateQueries();setEdit(undefined);message.success('Group saved');}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const tree=(xs:any[]):any[]=>xs.map(n=>({...n,key:n.id,children:n.children?.length?tree(n.children):undefined}));
 return <Shell title="Ledgers & Groups" sub="Acyclic roll-up: each group totals its accounts and sub-groups, so the group view always equals the account view. Leaf groups carry the Schedule III statement line."
  actions={d.canConfigure&&<Button type="primary" icon={<PlusOutlined/>} onClick={()=>{setEdit({});form.resetFields();setError('');}}>New group</Button>}>
  <Card className="card" title={`Roll-up as of ${day(d.asOf)} (this financial year)`} extra={<Tag color={d.totals.closingDr===d.accountTotals.closingDr?'green':'red'}>Group total = account total</Tag>}>
   <Table rowKey="id" pagination={false} dataSource={tree(d.tree)} columns={[{title:'Group',render:(_:any,x:any)=><span><b>{x.name}</b> <small className="muted">{x.code}</small></span>},{title:'Accounts',dataIndex:'accounts',width:90},
    {title:'Debit',dataIndex:'debit',align:'right' as const,render:amt},{title:'Credit',dataIndex:'credit',align:'right' as const,render:amt},{title:'Closing Dr',dataIndex:'closingDr',align:'right' as const,render:amt},{title:'Closing Cr',dataIndex:'closingCr',align:'right' as const,render:amt}]}
    summary={()=><Table.Summary.Row><Table.Summary.Cell index={0}><b>Total</b></Table.Summary.Cell><Table.Summary.Cell index={1}/><Table.Summary.Cell index={2} align="right"><b>{money(d.totals.debit)}</b></Table.Summary.Cell><Table.Summary.Cell index={3} align="right"><b>{money(d.totals.credit)}</b></Table.Summary.Cell><Table.Summary.Cell index={4} align="right"><b>{money(d.totals.closingDr)}</b></Table.Summary.Cell><Table.Summary.Cell index={5} align="right"><b>{money(d.totals.closingCr)}</b></Table.Summary.Cell></Table.Summary.Row>}/></Card>
  <Card className="card" title="Group master"><Table rowKey="id" size="small" pagination={false} dataSource={d.items} columns={[{title:'Code',dataIndex:'code'},{title:'Name',dataIndex:'name'},{title:'Parent',render:(_:any,x:any)=>byId[x.parentId]?.name??'—'},
   {title:'Nature',dataIndex:'nature',render:(v:string)=>NATURE[v]},{title:'Statement line',dataIndex:'line',render:(v:string)=>v?LINES[v]??label(v):'—'},{title:'Accounts',dataIndex:'accounts'},{title:'',render:(_:any,x:any)=>x.isActive?null:<Tag>Inactive</Tag>},
   ...(d.canConfigure?[{title:'',render:(_:any,x:any)=><Button size="small" icon={<EditOutlined/>} onClick={()=>{setEdit(x);setError('');form.setFieldsValue(x);}}/>}]:[])]}/></Card>
  <Modal open={!!edit} title={edit?.id?`Edit ${edit.code}`:'New group'} onCancel={()=>setEdit(undefined)} footer={null} destroyOnHidden>{error&&<Alert type="error" showIcon message={error} style={{marginBottom:12}}/>}
   <Form form={form} layout="vertical" onFinish={save}><Form.Item name="code" label="Code" rules={[{required:true}]}><Input maxLength={30} disabled={!!edit?.id}/></Form.Item><Form.Item name="name" label="Name" rules={[{required:true}]}><Input maxLength={160}/></Form.Item>
    <Form.Item name="parentId" label="Parent group" extra="A group that already holds accounts cannot take sub-groups; loops are refused"><Select allowClear showSearch optionFilterProp="label" options={d.items.filter((g:any)=>g.id!==edit?.id).map((g:any)=>({value:g.id,label:`${g.code} · ${g.name}`}))}/></Form.Item>
    {!parent&&<Form.Item name="nature" label="Nature" rules={[{required:true}]}><Select options={opt(Object.keys(NATURE),NATURE)}/></Form.Item>}
    <Form.Item name="line" label="Statement line"><Select allowClear options={lines.map((l:string)=>({value:l,label:LINES[l]??label(l)}))}/></Form.Item>
    {edit?.id&&<Form.Item name="isActive" label="Active" valuePropName="checked"><Switch/></Form.Item>}<Button type="primary" htmlType="submit" loading={busy}>Save</Button></Form></Modal>
 </Shell>;
}

// ---- E2E-07 posting policy --------------------------------------------------------------------------------------------
export function Policies(){
 const entity=useEntity(),nav=useNavigate();const r=useQuery({queryKey:['posting-policies',entity],queryFn:()=>api(`/posting-policies?${qsOf({entity})}`)});
 return <Shell title="Posting Policy" sub="Module posting key → ledger account, signed off by the finance checker before production (E2E-07). The latest signed version effective on the voucher date applies.">
  <NoBooks entity={entity}/>
  <Card className="card"><Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" loading={r.isLoading} dataSource={r.data?.items??[]} columns={[{title:'Version',render:(_:any,x:any)=><Link to={`/accounts/policy/${x.id}`}>{x.documentNo}</Link>},{title:'Effective from',dataIndex:'effectiveFrom',render:day},
   {title:'Keys mapped',dataIndex:'rules'},{title:'Status',dataIndex:'status',render:(v:string)=>v==='approved'?<Tag color="green">Signed</Tag>:tag(v)},{title:'Signed',dataIndex:'approvedAt',render:dt},{title:'Notes',dataIndex:'notes',ellipsis:true}]}
   onRow={(x:any)=>({onClick:()=>nav(`/accounts/policy/${x.id}`),style:{cursor:'pointer'}})}/></Card>
 </Shell>;
}

export function PolicyDetail(){
 const {id}=useParams(),nav=useNavigate(),qc=useQueryClient(),{message}=App.useApp(),[rules,setRules]=useState<any[]>(),[eff,setEff]=useState<string>(),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const r=useQuery({queryKey:['posting-policy',id],queryFn:()=>api(`/posting-policies/${id}`)}),d=r.data;
 const ac=useQuery({queryKey:['gl-postable',d?.entityId],queryFn:()=>api(`/gl-accounts?${qsOf({entity:d?.entityId,status:'approved'})}`),enabled:!!d});
 useEffect(()=>{if(d){setRules(d.rules);setEff(d.effectiveFrom);}},[d]);
 if(!d||!rules)return <Loading r={r} what="posting policy"/>;
 const accts=(ac.data?.items??[]).filter((a:any)=>!a.closedFrom).map((a:any)=>({value:a.id,label:`${a.code} · ${a.name}`}));
 const dirty=JSON.stringify(rules.map(x=>[x.key,x.accountId]))!==JSON.stringify(d.rules.map((x:any)=>[x.key,x.accountId]))||eff!==d.effectiveFrom;
 const save=async()=>{setBusy(true);setError('');try{await api(`/posting-policies/${id}`,{method:'PATCH',body:{expectedVersion:d.version,effectiveFrom:eff,rules:rules.map(x=>({key:x.key,accountId:x.accountId,note:x.note??''}))}});await qc.invalidateQueries();message.success('Policy saved');}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const revise=async()=>{try{const x=await api('/posting-policies/revise',{method:'POST',body:{fromId:id}});nav(`/accounts/policy/${x.id}`);}catch(e){message.error(errorText(e));}};
 const missing=d.unmapped.filter((u:any)=>!rules.some(x=>x.key===u.key));
 return <Shell title={`Posting policy ${d.documentNo}`} crumb="Posting Policy" sub={d.notes||'Module key → ledger account'}
  actions={<Space wrap><Actions path={`/posting-policies/${id}`} record={d} cfg={{approve:{label:'Sign off',hint:'Signing makes this map effective: pending module postings are posted with it.'}}}/>{d.status==='approved'&&<Button icon={<EditOutlined/>} onClick={revise}>Revise</Button>}</Space>}>
  {error&&<Alert type="error" showIcon message={error}/>}
  {d.status==='approved'&&<Alert type="success" showIcon message={`Signed ${dt(d.approvedAt)} — effective from ${day(d.effectiveFrom)}`}/>}
  {missing.length>0&&<Alert type="warning" showIcon message={`${missing.length} module key(s) have no account`} description={<Space wrap>{missing.map((u:any)=><Tag key={u.key} color="gold" style={{cursor:d.canEdit?'pointer':undefined}} onClick={()=>d.canEdit&&setRules([...rules,{key:u.key,accountId:undefined,note:''}])}>{d.canEdit&&<PlusOutlined/>} {u.key} ({u.events})</Tag>)}</Space>}/>}
  <Card className="card" title={<Space>Rules <Tag>{rules.length}</Tag></Space>} extra={d.canEdit&&<Space><DatePicker value={eff?dayjs(eff):undefined} format="DD MMM YYYY" onChange={v=>setEff(v?.format('YYYY-MM-DD'))} placeholder="Effective from"/>
   <Button icon={<PlusOutlined/>} onClick={()=>setRules([...rules,{key:'',accountId:undefined,note:''}])}>Add key</Button><Button type="primary" disabled={!dirty} loading={busy} onClick={save}>Save</Button></Space>}>
   <Table rowKey={(_:any,i?:number)=>String(i)} size="small" pagination={false} dataSource={rules} columns={[
    {title:'Module posting key',width:'35%',render:(_:any,x:any,i:number)=>d.canEdit?<Input value={x.key} onChange={e=>setRules(rules.map((y,j)=>j===i?{...y,key:e.target.value}:y))} placeholder="e.g. Bank · *"/>:<code>{x.key}</code>},
    {title:'Ledger account',render:(_:any,x:any,i:number)=>d.canEdit?<Select showSearch optionFilterProp="label" style={{width:'100%'}} value={x.accountId} options={accts} onChange={v=>setRules(rules.map((y,j)=>j===i?{...y,accountId:v}:y))}/>:<span><b>{x.accountCode}</b> {x.accountName}</span>},
    {title:'Note',dataIndex:'note',render:(v:string,x:any,i:number)=>d.canEdit?<Input value={v} onChange={e=>setRules(rules.map((y,j)=>j===i?{...y,note:e.target.value}:y))}/>:v},
    ...(d.canEdit?[{title:'',width:40,render:(_:any,__:any,i:number)=><Button type="text" icon={<MinusCircleOutlined/>} onClick={()=>setRules(rules.filter((_,j)=>j!==i))}/>}]:[])]}/>
   <small className="muted">A key ending in * matches any key with that prefix (e.g. every client-receipt bank label).</small></Card>
  <Card className="card" title="History"><History items={d.history}/></Card>
 </Shell>;
}

// ---- AC-13 journals ---------------------------------------------------------------------------------------------------
export function Journals(){
 const entity=useEntity(),nav=useNavigate(),[sp]=useSearchParams(),[search,setSearch]=useState(''),[status,setStatus]=useState<string>(),[kind,setKind]=useState<string|undefined>(sp.get('kind')??undefined),[mine,setMine]=useState(false);
 const qs=qsOf({entity,search,status,kind,mine:mine?1:''}),r=useQuery({queryKey:['journals',qs],queryFn:()=>api(`/journals?${qs}`)}),rows=r.data?.items??[];
 return <Shell title="Journals (JV)" crumb="JV Entry" sub="Accountant enters balanced debit / credit lines, finance checker approves and the voucher posts atomically. Unbalanced or locked-period journals are refused with nothing posted; mistakes are corrected by reversal."
  actions={<Button type="primary" icon={<PlusOutlined/>} onClick={()=>nav('/accounts/journals/new')}>New journal</Button>}>
  <NoBooks entity={entity}/>
  <RegisterOverview loading={r.isLoading} metrics={[{label:'Awaiting approval',value:rows.filter((x:any)=>x.status==='in_review').length,hint:'finance checker',tone:'amber'},{label:'Posted',value:rows.filter((x:any)=>x.status==='posted').length,hint:'in the ledger',tone:'green'},
   {label:'Module postings',value:rows.filter((x:any)=>x.kind==='system').length,hint:'system vouchers'},{label:'Reversed',value:rows.filter((x:any)=>x.status==='reversed').length,hint:'kept with their reversal',tone:'slate'}]}/>
  <Card className="card register-card"><RegisterToolbar title="Vouchers" count={rows.length} text={search} onSearch={setSearch} onRefresh={()=>r.refetch()} loading={r.isFetching}>
   <div className="register-filters"><Space wrap><Select allowClear placeholder="Any state" style={{width:150}} value={status} onChange={setStatus} options={opt(['draft','in_review','returned','posted','reversed','rejected'])}/>
    <Select allowClear placeholder="Any kind" style={{width:170}} value={kind} onChange={setKind} options={opt(Object.keys(VKIND),VKIND)}/><Space><span>Only mine</span><Switch checked={mine} onChange={setMine}/></Space></Space></div></RegisterToolbar>
   <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" dataSource={rows} loading={r.isLoading} scroll={{x:1000}} columns={[{title:'Voucher',render:(_:any,x:any)=><div className="vd-name"><Link to={`/accounts/journals/${x.id}`}>{x.documentNo}</Link><small>{VKIND[x.kind]}{x.sourceRef?` · ${x.sourceRef}`:''}</small></div>},
    {title:'Date',dataIndex:'voucherDate',render:day,width:120},{title:'Narration',dataIndex:'narrative',ellipsis:true},{title:'Amount',dataIndex:'debitTotal',align:'right' as const,render:money},
    {title:'Status',render:(_:any,x:any)=><Space size={4}>{x.status==='posted'?<Tag color="green">Posted</Tag>:tag(x.status)}{x.periodLocked&&<Tooltip title="Period locked"><LockOutlined/></Tooltip>}</Space>},{title:'By',dataIndex:'createdBy'}]}/></Card>
 </Shell>;
}

export function JournalForm(){
 const {id}=useParams(),entity=useEntity(),nav=useNavigate(),[sp]=useSearchParams(),[form]=Form.useForm(),[key]=useState(newKey),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const r=useQuery({queryKey:['journal',id],queryFn:()=>api(`/journals/${id}`),enabled:!!id}),d=r.data;
 const ent=d?.entityId??entity;
 const ac=useQuery({queryKey:['gl-postable',ent],queryFn:()=>api(`/gl-accounts?${qsOf({entity:ent,postable:1})}`)}),ch=useQuery({queryKey:['gl-choices',ent],queryFn:()=>api(`/gl-accounts/choices?${qsOf({entity:ent})}`)});
 const lines=Form.useWatch('lines',form)??[];const kind=Form.useWatch('kind',form);
 useEffect(()=>{if(d)form.setFieldsValue({...d,voucherDate:dayjs(d.voucherDate),lines:d.lines.map((l:any)=>({...l,debit:Number(l.debit)||undefined,credit:Number(l.credit)||undefined}))});},[d,form]);
 if(id&&!d)return <Loading r={r} what="journal"/>;
 const accts=(ac.data?.items??[]).filter((a:any)=>kind!=='opening'||!['income','expense'].includes(a.nature));
 const byId:Record<string,any>=Object.fromEntries((ac.data?.items??[]).map((a:any)=>[a.id,a]));
 const dr=lines.reduce((s:number,l:any)=>s+Number(l?.debit||0),0),cr=lines.reduce((s:number,l:any)=>s+Number(l?.credit||0),0),diff=Math.round((dr-cr)*100)/100;
 const save=async(v:any)=>{setBusy(true);setError('');const body={...v,voucherDate:v.voucherDate.format('YYYY-MM-DD'),lines:(v.lines??[]).map((l:any)=>({...l,debit:String(l.debit||0),credit:String(l.credit||0),projectId:l.projectId||null}))};
  try{const x=await api(id?`/journals/${id}`:'/journals',{method:id?'PATCH':'POST',body:id?{...body,expectedVersion:d.version}:{...body,entityId:ch.data?.entityId},idempotencyKey:id?undefined:key});nav(`/accounts/journals/${x.id}`);}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 return <Shell title={id?`Edit ${d.documentNo}`:'New journal'} crumb="JV Entry" sub="Each line is either a debit or a credit; the voucher must balance. Control accounts (receivables, payables, inventory, salary payable) are posted only by their modules.">
  {error&&<Alert type="error" showIcon message={error}/>}
  <Form form={form} layout="vertical" onFinish={save} initialValues={{kind:sp.get('kind')??'manual',voucherDate:dayjs(),lines:[{},{}]}}>
   <Card className="card"><div className="wo-form-grid"><Form.Item name="kind" label="Type"><Select options={[{value:'manual',label:'Journal'},{value:'opening',label:'Opening balances (once per company)'}]}/></Form.Item>
    <Form.Item name="voucherDate" label="Voucher date" rules={[{required:true}]}><DatePicker format="DD MMM YYYY" style={{width:'100%'}}/></Form.Item>
    <Form.Item name="narrative" label="Narration" rules={[{required:true}]} style={{gridColumn:'1 / -1'}}><Input.TextArea rows={2} maxLength={500}/></Form.Item></div></Card>
   <Card className="card" title="Lines" extra={<Space><span>Dr <b>{money(dr)}</b></span><span>Cr <b>{money(cr)}</b></span>{diff===0&&dr>0?<Tag color="green" icon={<CheckCircleOutlined/>}>Balanced</Tag>:<Tag color="red">Difference {money(Math.abs(diff))}</Tag>}</Space>}>
    <Form.List name="lines">{(fields,{add,remove})=><>{fields.map(f=>{const a=byId[lines[f.name]?.accountId];return <div key={f.key} className="jv-line" style={{display:'grid',gridTemplateColumns:'minmax(220px,3fr) 1fr 1fr minmax(140px,1.4fr) minmax(140px,2fr) 32px',gap:8,alignItems:'start'}}>
     <Form.Item name={[f.name,'accountId']} rules={[{required:true,message:'Account'}]}><Select showSearch optionFilterProp="label" placeholder="Account" options={accts.map((x:any)=>({value:x.id,label:`${x.code} · ${x.name}`}))}/></Form.Item>
     <Form.Item name={[f.name,'debit']}><InputNumber min={0} precision={2} placeholder="Debit" style={{width:'100%'}} onChange={v=>{if(v)form.setFieldValue(['lines',f.name,'credit'],undefined);}}/></Form.Item>
     <Form.Item name={[f.name,'credit']}><InputNumber min={0} precision={2} placeholder="Credit" style={{width:'100%'}} onChange={v=>{if(v)form.setFieldValue(['lines',f.name,'debit'],undefined);}}/></Form.Item>
     <Form.Item name={[f.name,'projectId']} rules={a?.requiresProject?[{required:true,message:'Project required'}]:[]}><Select allowClear placeholder={a?.requiresProject?'Project *':'Project'} options={(ch.data?.projects??[]).map((p:any)=>({value:p.id,label:p.code}))}/></Form.Item>
     <Form.Item name={[f.name,'narration']}><Input placeholder="Line narration" maxLength={300}/></Form.Item>
     <Button type="text" icon={<MinusCircleOutlined/>} disabled={fields.length<=2} onClick={()=>remove(f.name)}/></div>;})}
     <Button icon={<PlusOutlined/>} onClick={()=>add({})}>Add line</Button></>}</Form.List></Card>
   <Space><Button type="primary" htmlType="submit" loading={busy} disabled={diff!==0||dr<=0}>Save draft</Button><Button onClick={()=>nav(-1)}>Cancel</Button></Space></Form>
 </Shell>;
}

export function JournalDetail(){
 const {id}=useParams(),nav=useNavigate(),qc=useQueryClient(),{message}=App.useApp(),[rev,setRev]=useState(false),[form]=Form.useForm(),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const r=useQuery({queryKey:['journal',id],queryFn:()=>api(`/journals/${id}`)}),d=r.data;
 if(!d)return <Loading r={r} what="voucher"/>;
 const reverse=async(v:any)=>{setBusy(true);setError('');try{const x=await api(`/journals/${id}/reverse`,{method:'POST',body:{expectedVersion:d.version,reason:v.reason,on:v.on?.format('YYYY-MM-DD')}});await qc.invalidateQueries();setRev(false);message.success(`Reversed by ${x.documentNo}`);nav(`/accounts/journals/${x.id}`);}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 const acts=(d.permittedTransitions??[]).filter((a:string)=>a!=='reverse');
 return <Shell title={d.documentNo} crumb="JV Entry" sub={`${VKIND[d.kind]} · ${day(d.voucherDate)} · ${d.narrative}`}
  actions={<Space wrap><Actions path={`/journals/${id}`} record={{...d,permittedTransitions:acts}} cfg={{approve:{label:'Approve & post',hint:'Re-checks balance, open period and open accounts; all lines post together or none.'}}}/>
   <PrintButton to={`/print/journal/${id}`} label="Voucher PDF"/>{d.canEdit&&<Button icon={<EditOutlined/>} onClick={()=>nav(`/accounts/journals/${id}/edit`)}>Edit</Button>}
   {d.permittedTransitions?.includes('reverse')&&<Button danger icon={<RollbackOutlined/>} onClick={()=>{setRev(true);setError('');form.resetFields();}}>Reverse</Button>}</Space>}>
  {d.kind==='system'&&<Alert type="info" showIcon message={<>Module posting from {d.sourceLink?<Link to={d.sourceLink}>{d.sourceRef}</Link>:d.sourceRef} — correct it in its source module (e.g. bill reversal, payroll reversal).</>}/>}
  {d.reversedBy&&<Alert type="warning" showIcon message={<>Reversed by <Link to={`/accounts/journals/${d.reversedBy.id}`}>{d.reversedBy.documentNo}</Link> on {day(d.reversedBy.on)}</>}/>}
  {d.reversalOf&&<Alert type="info" showIcon message={<>Reversal of <Link to={`/accounts/journals/${d.reversalOf.id}`}>{d.reversalOf.documentNo}</Link></>}/>}
  <Card className="card"><Descriptions column={{xs:1,md:4}} items={[{label:'Status',children:d.status==='posted'?<Tag color="green">Posted</Tag>:tag(d.status)},{label:'Date',children:day(d.voucherDate)},{label:'Period',children:<span>{d.period}{d.periodLocked&&<> <LockOutlined/></>}</span>},
   {label:'Total',children:<b>₹{money(d.debitTotal)}</b>},{label:'Prepared by',children:d.createdBy},{label:'Posted',children:d.postedAt?`${dt(d.postedAt)}${d.postedBy?` · ${d.postedBy}`:''}`:'—'},{label:'Approval',children:d.stage?`With ${d.stage.name}`:'—'}]}/></Card>
  <Card className="card" title="Lines"><Table rowKey="id" pagination={false} dataSource={d.lines} columns={[{title:'Account',render:(_:any,x:any)=><Link to={`/accounts/ledger/${x.accountId}`}><b>{x.account.code}</b> {x.account.name}</Link>},
   {title:'Project',dataIndex:'project',render:(v:string)=>v??'—'},{title:'Narration',render:(_:any,x:any)=>x.narration||(x.sourceKey?<code>{x.sourceKey}</code>:'—')},{title:'Debit',dataIndex:'debit',align:'right' as const,render:amt},{title:'Credit',dataIndex:'credit',align:'right' as const,render:amt}]}
   summary={()=><Table.Summary.Row><Table.Summary.Cell index={0} colSpan={3}><b>Total</b></Table.Summary.Cell><Table.Summary.Cell index={3} align="right"><b>{money(d.debitTotal)}</b></Table.Summary.Cell><Table.Summary.Cell index={4} align="right"><b>{money(d.creditTotal)}</b></Table.Summary.Cell></Table.Summary.Row>}/></Card>
  <RecordAttachments inline record={d.id} entity={d.entityId} ownerType="accounting.voucher" basePath={`/accounts/journals/${d.id}`} editable={!['cancelled','void','voided'].includes(d.status)} title="Supporting documents"/>
  <Card className="card" title="History"><History items={d.history}/></Card>
  <Modal open={rev} title={`Reverse ${d.documentNo}`} onCancel={()=>setRev(false)} footer={null} destroyOnHidden>{error&&<Alert type="error" showIcon message={error} style={{marginBottom:12}}/>}
   <Alert type="info" showIcon style={{marginBottom:12}} message="A new posted voucher with debits and credits swapped is created in an open period. The original stays, linked to it."/>
   <Form form={form} layout="vertical" onFinish={reverse}><Form.Item name="on" label="Reversal date" extra="Default today; must be in an open period"><DatePicker format="DD MMM YYYY" disabledDate={c=>c.isBefore(dayjs(d.voucherDate),'day')}/></Form.Item>
    <Form.Item name="reason" label="Reason" rules={[{required:true}]}><Input.TextArea rows={3} maxLength={400}/></Form.Item><Button type="primary" danger htmlType="submit" loading={busy}>Reverse</Button></Form></Modal>
 </Shell>;
}

// ---- AC-08 trial balance & ledger -------------------------------------------------------------------------------------
export function TrialBalance(){
 const entity=useEntity(),nav=useNavigate(),{message}=App.useApp(),[from,setFrom]=useState(fyStart()),[to,setTo]=useState(dayjs().format('YYYY-MM-DD')),[project,setProject]=useState<string>(),[zero,setZero]=useState(false),[view,setView]=useState('accounts');
 const qs=qsOf({entity,from,to,project,zero:zero?1:''}),r=useQuery({queryKey:['trial-balance',qs],queryFn:()=>api(`/ledger/trial-balance?${qs}`)}),d=r.data;
 const tree=(xs:any[]):any[]=>xs.map(n=>({...n,key:n.id,children:n.children?.length?tree(n.children):undefined}));
 const T=d?.totals??{};
 const cols=[{title:'Opening Dr',dataIndex:'openingDr',align:'right' as const,render:amt},{title:'Opening Cr',dataIndex:'openingCr',align:'right' as const,render:amt},{title:'Debit',dataIndex:'debit',align:'right' as const,render:amt},
  {title:'Credit',dataIndex:'credit',align:'right' as const,render:amt},{title:'Closing Dr',dataIndex:'closingDr',align:'right' as const,render:amt},{title:'Closing Cr',dataIndex:'closingCr',align:'right' as const,render:amt}];
 return <Shell title="Trial Balance" sub="Opening, period debits / credits and closing per account from posted vouchers only. P&L accounts open at the financial-year start; earlier results sit in retained earnings."
  actions={<Button icon={<DownloadOutlined/>} onClick={()=>downloadCsv(`/ledger/trial-balance?${qs}&export=csv`,`trial-balance-${from}-${to}.csv`).catch(e=>message.error(errorText(e)))}>Export CSV</Button>}>
  <NoBooks entity={entity}/>
  <Card className="card"><Space wrap><DatePicker.RangePicker value={[dayjs(from),dayjs(to)]} format="DD MMM YYYY" allowClear={false} onChange={v=>{if(v?.[0]&&v[1]){setFrom(v[0].format('YYYY-MM-DD'));setTo(v[1].format('YYYY-MM-DD'));}}}/>
   <Select allowClear placeholder="All projects" style={{width:200}} value={project} onChange={setProject} options={(d?.projects??[]).map((p:any)=>({value:p.id,label:`${p.code} · ${p.name}`}))}/><Space><span>Show zero accounts</span><Switch checked={zero} onChange={setZero}/></Space>
   {d&&<Tag color={d.balanced?'green':'red'} icon={d.balanced?<CheckCircleOutlined/>:<WarningOutlined/>}>{d.balanced?'Debits = credits':'Out of balance'}</Tag>}</Space></Card>
  {d&&(d.unpostedEvents>0||d.pendingJournals>0)&&<Alert type="warning" showIcon message={`Not in these figures: ${d.unpostedEvents} module posting(s) waiting and ${d.pendingJournals} journal(s) awaiting approval`} action={<Button size="small" onClick={()=>nav('/accounts/postings?status=exception')}>Review</Button>}/>}
  {r.error&&<Alert type="error" message={errorText(r.error)}/>}
  <Card className="card"><Tabs activeKey={view} onChange={setView} items={[{key:'accounts',label:'By account'},{key:'groups',label:'By group'}]}/>
   {view==='accounts'?<Table rowKey="accountId" size="small" loading={r.isLoading} pagination={false} scroll={{x:'max-content'}} dataSource={d?.rows??[]} onRow={(x:any)=>({onClick:()=>nav(`/accounts/ledger/${x.accountId}?${qsOf({from,to,project})}`),style:{cursor:'pointer'}})}
     columns={[{title:'Code',dataIndex:'code',width:80},{title:'Account',render:(_:any,x:any)=><div className="vd-name"><b>{x.name}</b><small>{x.group}</small></div>},...cols]}
     summary={()=><Table.Summary.Row><Table.Summary.Cell index={0} colSpan={2}><b>Total</b></Table.Summary.Cell>{['openingDr','openingCr','debit','credit','closingDr','closingCr'].map((k,i)=><Table.Summary.Cell key={k} index={i+2} align="right"><b>{money(T[k])}</b></Table.Summary.Cell>)}</Table.Summary.Row>}/>
   :<Table rowKey="id" size="small" pagination={false} dataSource={tree(d?.groups??[])} columns={[{title:'Group',render:(_:any,x:any)=><span><b>{x.name}</b> <small className="muted">{x.accounts} acct</small></span>},{title:'Debit',dataIndex:'debit',align:'right' as const,render:amt},{title:'Credit',dataIndex:'credit',align:'right' as const,render:amt},
     {title:'Closing Dr',dataIndex:'closingDr',align:'right' as const,render:amt},{title:'Closing Cr',dataIndex:'closingCr',align:'right' as const,render:amt}]}/>}</Card>
 </Shell>;
}

export function AccountLedger(){
 const {id}=useParams(),[sp]=useSearchParams(),{message}=App.useApp(),[from,setFrom]=useState(sp.get('from')??fyStart()),[to,setTo]=useState(sp.get('to')??dayjs().format('YYYY-MM-DD'));
 const qs=qsOf({from,to,project:sp.get('project')}),r=useQuery({queryKey:['ledger',id,qs],queryFn:()=>api(`/ledger/account/${id}?${qs}`)}),d=r.data;
 if(!d)return <Loading r={r} what="ledger"/>;
 return <Shell title={`${d.account.code} · ${d.account.name}`} crumb="Ledger" sub={`${d.account.group} · ${NATURE[d.account.nature]}`}
  actions={<Space><Link to={`/accounts/coa/${id}`}><Button>Account</Button></Link><Button icon={<DownloadOutlined/>} onClick={()=>downloadCsv(`/ledger/account/${id}?${qs}&export=csv`,`ledger-${d.account.code}.csv`).catch(e=>message.error(errorText(e)))}>Export CSV</Button></Space>}>
  <Card className="card"><Space wrap><DatePicker.RangePicker value={[dayjs(from),dayjs(to)]} format="DD MMM YYYY" allowClear={false} onChange={v=>{if(v?.[0]&&v[1]){setFrom(v[0].format('YYYY-MM-DD'));setTo(v[1].format('YYYY-MM-DD'));}}}/>
   <span>Opening <b>{money(d.opening)} {d.openingSide}</b></span><span>Debit <b>{money(d.debit)}</b></span><span>Credit <b>{money(d.credit)}</b></span><span>Closing <b>{money(d.closing)} {d.closingSide}</b></span></Space></Card>
  <Card className="card"><Table rowKey={(x:any,i?:number)=>`${x.voucherId}-${i}`} size="small" pagination={{pageSize:100}} dataSource={d.rows} scroll={{x:1000}} columns={[{title:'Date',dataIndex:'on',render:day,width:110},
   {title:'Voucher',render:(_:any,x:any)=><div className="vd-name"><Link to={`/accounts/journals/${x.voucherId}`}>{x.documentNo}</Link><small>{VKIND[x.kind]}</small></div>},{title:'Narration',dataIndex:'narrative',ellipsis:true},
   {title:'Source',render:(_:any,x:any)=>x.sourceLink?<Link to={x.sourceLink}>{x.sourceRef}</Link>:(x.sourceRef||'—')},{title:'Project',dataIndex:'project',render:(v:string)=>v??'—'},
   {title:'Debit',dataIndex:'debit',align:'right' as const,render:amt},{title:'Credit',dataIndex:'credit',align:'right' as const,render:amt},{title:'Balance',align:'right' as const,render:(_:any,x:any)=>`${money(x.balance)} ${x.side}`}]}/></Card>
 </Shell>;
}

// ---- periods & module postings ----------------------------------------------------------------------------------------
export function Periods(){
 const entity=useEntity(),qc=useQueryClient(),{message}=App.useApp(),[act,setAct]=useState<{p:any;a:'lock'|'unlock'}>(),[form]=Form.useForm(),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const r=useQuery({queryKey:['fiscal-periods',entity],queryFn:()=>api(`/fiscal-periods?${qsOf({entity})}`)}),d=r.data;
 if(!d)return <Loading r={r} what="periods"/>;
 const run=async(v:any)=>{setBusy(true);setError('');try{await api(`/fiscal-periods/${act!.p.id}/${act!.a}`,{method:'POST',body:{reason:v.reason??''}});await qc.invalidateQueries();message.success(act!.a==='lock'?'Period locked':'Period reopened');setAct(undefined);}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 return <Shell title="Periods & Lock" sub="A locked month accepts no voucher and freezes its statement mapping. Lock in order after month-end, once journals are approved and module postings are in the ledger; reopen from the latest with a reason.">
  <Card className="card"><Table rowKey="id" pagination={false} dataSource={d.items} columns={[{title:'Period',dataIndex:'label'},{title:'FY',dataIndex:'fiscalYear'},{title:'Status',render:(_:any,x:any)=>x.status==='locked'?<Tag color="default" icon={<LockOutlined/>}>Locked</Tag>:<Tag color="green">Open</Tag>},
   {title:'Posted vouchers',dataIndex:'posted'},{title:'Journals in review',dataIndex:'inReview',render:(v:number)=>v?<Tag color="gold">{v}</Tag>:0},{title:'Module postings waiting',dataIndex:'exceptions',render:(v:number)=>v?<Link to="/accounts/postings?status=exception"><Tag color="red">{v}</Tag></Link>:0},
   {title:'Locked',render:(_:any,x:any)=>x.lockedAt?`${dt(x.lockedAt)} · ${x.lockedBy}`:'—'},
   {title:'',render:(_:any,x:any)=>x.status==='open'?(d.canLock&&x.ended&&<Button size="small" icon={<LockOutlined/>} onClick={()=>{setAct({p:x,a:'lock'});setError('');form.resetFields();}}>Lock</Button>):(d.canUnlock&&<Button size="small" icon={<UnlockOutlined/>} onClick={()=>{setAct({p:x,a:'unlock'});setError('');form.resetFields();}}>Reopen</Button>)}]}/></Card>
  <Modal open={!!act} title={act?`${act.a==='lock'?'Lock':'Reopen'} ${act.p.label}`:''} onCancel={()=>setAct(undefined)} footer={null} destroyOnHidden>{error&&<Alert type="error" showIcon message={error} style={{marginBottom:12}}/>}
   <Form form={form} layout="vertical" onFinish={run}><Form.Item name="reason" label={act?.a==='lock'?'Note':'Reason'} rules={act?.a==='unlock'?[{required:true}]:[]}><Input.TextArea rows={3}/></Form.Item><Button type="primary" htmlType="submit" loading={busy}>Confirm</Button></Form></Modal>
 </Shell>;
}

export function ModulePostings(){
 const entity=useEntity(),qc=useQueryClient(),{message}=App.useApp(),[sp]=useSearchParams(),[status,setStatus]=useState<string|undefined>(sp.get('status')??undefined),[source,setSource]=useState<string|undefined>(sp.get('source')??undefined),[search,setSearch]=useState('');
 const [redate,setRedate]=useState<any>(),[form]=Form.useForm(),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const sm=useQuery({queryKey:['books',entity],queryFn:()=>api(`/ledger?${qsOf({entity})}`)});
 const qs=qsOf({entity,status,source,search}),r=useQuery({queryKey:['ledger-events',qs],queryFn:()=>api(`/ledger/events?${qs}`)}),rows=r.data?.items??[];
 const sync=async()=>{setBusy(true);try{const x=await api('/ledger/sync',{method:'POST',body:{entityId:sm.data?.entityId}});message.success(`${x.posted} posted · ${x.exceptions} exception(s)`);await qc.invalidateQueries();}catch(e){message.error(errorText(e));}finally{setBusy(false);}};
 const run=async(v:any)=>{setBusy(true);setError('');try{await api(`/ledger/events/${redate.id}/redate`,{method:'POST',body:{postOn:v.postOn.format('YYYY-MM-DD'),reason:v.reason}});await qc.invalidateQueries();setRedate(undefined);message.success('Re-dated — posting into the open period');}catch(e){setError(errorText(e));}finally{setBusy(false);}};
 return <Shell title="Module Postings" sub="Every balanced posting from procurement, contracts, sales and HR, with the voucher it became. Waiting rows show why nothing was posted — map the key, sign the policy or (finance) post a locked-period event into an open month."
  actions={sm.data?.canSync&&<Button icon={<SyncOutlined/>} loading={busy} onClick={sync}>Sync now</Button>}>
  <Card className="card register-card"><RegisterToolbar title="Postings" count={rows.length} text={search} onSearch={setSearch} onRefresh={()=>r.refetch()} loading={r.isFetching}>
   <div className="register-filters"><Space wrap><Select allowClear placeholder="Any state" style={{width:150}} value={status} onChange={setStatus} options={opt(['posted','exception','pending'])}/>
    <Select allowClear placeholder="Any source" style={{width:240}} value={source} onChange={setSource} options={(sm.data?.sources??[]).map((s:any)=>({value:s.type,label:s.label}))}/></Space></div></RegisterToolbar>
   <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" dataSource={rows} loading={r.isLoading} scroll={{x:1100}} expandable={{expandedRowRender:(x:any)=><Table rowKey="key" size="small" pagination={false} dataSource={x.entries} columns={[{title:'Module key',dataIndex:'key',render:(v:string)=><code>{v}</code>},{title:'Debit',dataIndex:'debit',align:'right' as const,render:amt},{title:'Credit',dataIndex:'credit',align:'right' as const,render:amt}]}/>}}
    columns={[{title:'Source document',render:(_:any,x:any)=><div className="vd-name">{x.link?<Link to={x.link}>{x.docRef}</Link>:x.docRef}<small>{x.source} · {label(x.kind)}</small></div>},{title:'Date',render:(_:any,x:any)=><span>{day(x.on)}{x.postOn&&<div className="muted">posted {day(x.postOn)}</div>}</span>,width:130},
     {title:'Amount',dataIndex:'total',align:'right' as const,render:money},{title:'Status',render:(_:any,x:any)=><Tag color={SRC[x.status]}>{x.status==='exception'?(ERR[x.errorCode]??x.errorCode):label(x.status)}</Tag>},
     {title:'Detail',render:(_:any,x:any)=>x.voucher?<Link to={`/accounts/journals/${x.voucher.id}`}>{x.voucher.documentNo}</Link>:<span className="muted">{x.error}</span>},
     {title:'',render:(_:any,x:any)=>x.errorCode==='PERIOD_LOCKED'&&sm.data?.canRedate&&<Button size="small" onClick={()=>{setRedate(x);setError('');form.resetFields();}}>Post in open month</Button>}]}/></Card>
  <Modal open={!!redate} title={`Post ${redate?.docRef} in an open month`} onCancel={()=>setRedate(undefined)} footer={null} destroyOnHidden>{error&&<Alert type="error" showIcon message={error} style={{marginBottom:12}}/>}
   <Form form={form} layout="vertical" onFinish={run}><Form.Item name="postOn" label="Posting date" rules={[{required:true}]} extra="The source date stays on record"><DatePicker format="DD MMM YYYY"/></Form.Item>
    <Form.Item name="reason" label="Reason" rules={[{required:true}]}><Input.TextArea rows={3}/></Form.Item><Button type="primary" htmlType="submit" loading={busy}>Confirm</Button></Form></Modal>
 </Shell>;
}

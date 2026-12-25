import { Alert, Card, Descriptions, Space, Tag } from 'antd';
import { Table } from '../../components/DataTable';
import {useQuery} from '@tanstack/react-query';
import {api,errorText} from '../../lib/api';

const inr=(v:any)=>`₹${Number(v||0).toLocaleString('en-IN',{maximumFractionDigits:0})}`;

/** ⭐ Full & final working for an exit: gratuity, leave encashment, notice recovery, loans, claims. */
export default function Settlement({exitId}:{exitId:string}){
 const r=useQuery({queryKey:['fnf',exitId],queryFn:()=>api(`/separations/${exitId}/settlement`),retry:false}),d=r.data;
 if(r.isError)return <Alert type="info" showIcon message="Full & final figures are visible to HR / payroll with salary access." description={errorText(r.error)}/>;
 if(!d)return <Card loading/>;
 const rows=[
  {k:'g',what:'Gratuity',detail:d.gratuity.rule,pay:d.gratuity.amount},
  ...d.leaveEncashment.rows.map((x:any)=>({k:'l'+x.code,what:`Leave encashment · ${x.name}`,detail:`${x.days} days × basic ÷ 26`,pay:x.amount})),
  ...d.claims.rows.map((x:any)=>({k:'c'+x.documentNo,what:`Approved claim ${x.documentNo}`,detail:'Not yet paid',pay:x.amount})),
  ...(Number(d.noticeRecovery.amount)?[{k:'n',what:'Notice-period shortfall',detail:`${d.noticeRecovery.days} days × gross ÷ 30`,rec:d.noticeRecovery.amount}]:[]),
  ...d.loans.rows.map((x:any)=>({k:'o'+x.documentNo,what:`Loan / advance ${x.documentNo}`,detail:'Outstanding balance',rec:x.outstanding}))];
 return <Space direction="vertical" className="full-width">
  {d.pendingClearance.length>0&&<Alert type="warning" showIcon message={`No-dues pending: ${d.pendingClearance.join(', ')}`}/>}
  <Card className="card" title="Full & final settlement" extra={<Tag color={Number(d.net)>=0?'green':'red'}>{Number(d.net)>=0?'Payable':'Recoverable'} {inr(Math.abs(Number(d.net)))}</Tag>}>
   <Descriptions size="small" column={{xs:1,md:4}} items={[{label:'Joined',children:d.employee.doj},{label:'Last working day',children:d.lastWorkingDay},{label:'Service',children:d.service.text},{label:'Last basic',children:inr(d.gratuity.basic)}]}/>
   <Table size="small" rowKey="k" pagination={false} style={{marginTop:12}} dataSource={rows} columns={[{title:'Item',dataIndex:'what'},{title:'Working',dataIndex:'detail'},
    {title:'Payable',align:'right' as const,render:(_:any,x:any)=>x.pay?inr(x.pay):''},{title:'Recovery',align:'right' as const,render:(_:any,x:any)=>x.rec?inr(x.rec):''}]}
    summary={()=><Table.Summary.Row><Table.Summary.Cell index={0} colSpan={2}><b>Net {Number(d.net)>=0?'payable to employee':'recoverable from employee'}</b></Table.Summary.Cell>
     <Table.Summary.Cell index={2} align="right"><b>{inr(d.totalPayable)}</b></Table.Summary.Cell><Table.Summary.Cell index={3} align="right"><b>{inr(d.totalRecovery)}</b></Table.Summary.Cell></Table.Summary.Row>}/>
   <p className="muted" style={{marginTop:10,fontSize:12}}>{d.note}</p>
  </Card></Space>;
}

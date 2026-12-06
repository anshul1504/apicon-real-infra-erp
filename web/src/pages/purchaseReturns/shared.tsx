import { Button, Card, Empty, Space, Tag, Timeline } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { api } from '../../lib/api';
import { statusColor } from '../../lib/theme';
export const BASE='/procurement/returns';
export const money=(v:string|number)=>`₹${Number(v).toLocaleString('en-IN',{minimumFractionDigits:2,maximumFractionDigits:2})}`;
/** KPI tiles: whole rupees up to ₹1 lakh, then L / Cr so labels never wrap. */
export const compactMoney=(v:string|number)=>{const n=Number(v)||0,a=Math.abs(n);return a>=1e7?`₹${(n/1e7).toFixed(2)} Cr`:a>=1e5?`₹${(n/1e5).toFixed(2)} L`:`₹${Math.round(n).toLocaleString('en-IN')}`;};
export const label=(s:string)=>s.replace(/_/g,' ').replace(/\b\w/g,c=>c.toUpperCase());
export function State({value}:{value:string}){return <Tag color={statusColor[value]??({dispatched:'blue',consumed:'green',reconciled:'green',awaiting_credit:'gold',active:'blue'} as Record<string,string>)[value]}>{label(value)}</Tag>;}
export function ApprovalHistory({items}:{items:any[]}){return <Card className="card" title="Approval history">{items.length?<Timeline items={items.flatMap(a=>[...(a.evidence?.length?[{color:'gray',children:<><b>Evidence at submission</b><div>{a.evidence.map((e:any)=>`${e.filename} (rev ${e.revision})`).join(' · ')}</div></>}]:[]),...a.tasks.map((t:any)=>({color:t.status==='approved'?'green':t.status==='rejected'?'red':'blue',children:<><b>{t.stage}</b><div>{label(t.status)} · {t.decidedBy||'Awaiting authorised reviewer'}{t.decidedAt&&` · ${new Date(t.decidedAt).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'})}`}</div>{t.note&&<p>{t.note}</p>}</>}))])}/>:<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No approval decisions yet"/>}</Card>;}
export function ReturnAudit({id}:{id:string}){
 const q=useQuery({queryKey:['purchase-return-history',id],queryFn:()=>api(`/purchase-returns/${id}/history`)});
 return <Card className="card" title="Document activity"><Timeline items={(q.data?.items??[]).map((e:any)=>({children:<><b>{label(e.action.split('.').pop()||e.action)}</b><div>{e.actor} · {new Date(e.at).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'})}</div>{e.reason&&<p>{e.reason}</p>}</>}))}/></Card>;
}
export function DecisionButtons({actions,busy,run}:{actions:string[];busy:boolean;run:(action:string)=>void}){
 const titles:Record<string,string>={submit:'Submit for approval',approve:'Approve',return:'Return for correction',reject:'Reject',cancel:'Cancel return'};
 return <Space wrap>{actions.filter(a=>a!=='create_pass').map(a=><Button key={a} loading={busy} type={['submit','approve'].includes(a)?'primary':'default'} danger={['cancel','reject'].includes(a)} onClick={()=>run(a)}>{titles[a]??label(a)}</Button>)}</Space>;
}

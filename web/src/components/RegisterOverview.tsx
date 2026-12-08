import type { ReactNode } from 'react';
import { Button, Input, Space } from 'antd';
import { ArrowRightOutlined, FileTextOutlined, CheckCircleOutlined, ClockCircleOutlined, WalletOutlined, SearchOutlined, ReloadOutlined } from '@ant-design/icons';
export type OverviewMetric={label:string;value:ReactNode;hint:string;tone?:'blue'|'green'|'amber'|'slate';onClick?:()=>void;icon?:ReactNode};
const ICONS=[<FileTextOutlined/>,<WalletOutlined/>,<ClockCircleOutlined/>,<CheckCircleOutlined/>];
export default function RegisterOverview({metrics,loading=false}:{metrics:OverviewMetric[];loading?:boolean}){
 return <div className="register-overview" aria-label="Register summary">{metrics.map((m,i)=>{
 // Any value wider than a short count (₹ amounts, dates) moves under the label so the label never wraps.
 const wide=(typeof m.value==='string'||typeof m.value==='number')&&(String(m.value).length>5||String(m.value).includes('₹'));
 const content=<><div className="overview-top"><span className={`overview-icon ${m.tone??'blue'}`}>{m.icon??ICONS[i%ICONS.length]}</span><span className="overview-label">{m.label}</span>{m.onClick&&<ArrowRightOutlined rotate={-45} className="overview-arrow"/>}</div><div className="overview-value">{loading?'—':m.value}</div><div className="overview-hint">{m.hint}</div></>;
 return m.onClick?<button type="button" key={m.label} className={`overview-card ${wide?'wide-value ':''}${m.tone??'blue'}`} onClick={m.onClick}>{content}</button>:<section key={m.label} className={`overview-card ${wide?'wide-value ':''}${m.tone??'blue'}`}>{content}</section>;
 })}</div>;
}
export function RegisterToolbar({title,count,text,onSearch,onRefresh,loading,children,actions}:{title:string;count:number;text:string;onSearch:(v:string)=>void;onRefresh:()=>void;loading?:boolean;children?:ReactNode;actions?:ReactNode}){
 return <div className="register-toolbar"><div className="register-toolbar-top"><div><h3>{title}<span className="register-count">{count}</span></h3></div><Space wrap><Input aria-label={`Search ${title.toLowerCase()}`} prefix={<SearchOutlined/>} allowClear placeholder="Search this register…" value={text} onChange={e=>onSearch(e.target.value)} className="register-search"/>{actions}<Button icon={<ReloadOutlined spin={loading}/>} aria-label={`Refresh ${title.toLowerCase()}`} onClick={onRefresh}/></Space></div>{children&&<div className="register-statuses">{children}</div>}</div>;
}
export const searchRows=(rows:any[],text:string)=>!text.trim()?rows:rows.filter(r=>JSON.stringify(r).toLowerCase().includes(text.trim().toLowerCase()));
export const titleStatus=(s:string)=>s.replace(/_/g,' ').replace(/\b\w/g,c=>c.toUpperCase());

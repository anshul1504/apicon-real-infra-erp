import type { ReactNode } from 'react';
import { Button, Input, Space } from 'antd';
import { ArrowRightOutlined, FileTextOutlined, CheckCircleOutlined, ClockCircleOutlined, WalletOutlined, SearchOutlined, ReloadOutlined,DownloadOutlined} from '@ant-design/icons';
export type OverviewMetric={label:string;value:ReactNode;hint?:string;tone?:'blue'|'green'|'amber'|'slate';onClick?:()=>void;icon?:ReactNode};
const ICONS=[<FileTextOutlined/>,<WalletOutlined/>,<ClockCircleOutlined/>,<CheckCircleOutlined/>];
export default function RegisterOverview({metrics,loading=false}:{metrics:OverviewMetric[];loading?:boolean}){
 return <div className="register-overview" aria-label="Register summary">{metrics.map((m,i)=>{
 // Any value wider than a short count (₹ amounts, dates) moves under the label so the label never wraps.
 const wide=(typeof m.value==='string'||typeof m.value==='number')&&String(m.value).length>5;
 const content=<><div className="overview-top"><span className={`overview-icon ${m.tone??'blue'}`}>{m.icon??ICONS[i%ICONS.length]}</span><span className="overview-label">{m.label}</span>{m.onClick&&<ArrowRightOutlined rotate={-45} className="overview-arrow"/>}</div><div className="overview-value">{loading?'—':m.value}</div>{m.hint&&<div className="overview-hint">{m.hint}</div>}</>;
 return m.onClick?<button type="button" key={m.label} className={`overview-card ${wide?'wide-value ':''}${m.tone??'blue'}`} onClick={m.onClick}>{content}</button>:<section key={m.label} className={`overview-card ${wide?'wide-value ':''}${m.tone??'blue'}`}>{content}</section>;
 })}</div>;
}
const SKIP=/^(id|version|permissions|permittedTransitions|transitions|allowed|actions|links?|url|.*Id|.*Ids|can[A-Z].*|is[A-Z].*Editable)$/;
const head=(k:string)=>k.replace(/([a-z0-9])([A-Z])/g,'$1 $2').replace(/^./,c=>c.toUpperCase());
const cell=(v:any):string=>{
 if(v==null)return '';
 if(typeof v==='boolean')return v?'Yes':'No';
 if(typeof v==='string'&&/^\d{4}-\d{2}-\d{2}T/.test(v)){const d=new Date(v);return isNaN(+d)?v:d.toLocaleString('en-IN',{day:'2-digit',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit'});}
 if(Array.isArray(v))return v.every(x=>typeof x!=='object')?v.join('; '):String(v.length);
 if(typeof v==='object')return String(v.documentNo??v.code??v.name??v.label??v.title??'');
 return String(v);
};
/** Excel-ready CSV of exactly what the register shows (after filters and search). Ids and internal flags are left out. */
export function exportRegister(title:string,rows:any[]){
 const keys:string[]=[];for(const r of rows)for(const k of Object.keys(r??{}))if(!SKIP.test(k)&&!keys.includes(k)&&!(Array.isArray(r[k])&&r[k].some((x:any)=>typeof x==='object')))keys.push(k);
 const q=(t:string)=>/[",\n]/.test(t)?`"${t.replace(/"/g,'""')}"`:t;
 const safe=(t:string)=>/^[=+\-@]/.test(t)?`'${t}`:t;
 const csv='\ufeff'+[keys.map(head).map(q).join(','),...rows.map(r=>keys.map(k=>q(safe(k==='status'&&typeof r[k]==='string'?titleStatus(r[k]):cell(r[k])))).join(','))].join('\n');
 const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));
 a.download=`${title.toLowerCase().replace(/[^a-z0-9]+/g,'-').replace(/^-|-$/g,'')}-${new Date().toISOString().slice(0,10)}.csv`;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),2000);
}
export function RegisterToolbar({title,count,text,onSearch,onRefresh,loading,children,actions,exportRows}:{title:string;count:number;text:string;onSearch:(v:string)=>void;onRefresh:()=>void;loading?:boolean;children?:ReactNode;actions?:ReactNode;exportRows?:any[]}){
 return <div className="register-toolbar"><div className="register-toolbar-top"><div><h3>{title}<span className="register-count">{count}</span></h3></div><Space wrap><Input aria-label={`Search ${title.toLowerCase()}`} prefix={<SearchOutlined/>} allowClear placeholder="Search this register…" value={text} onChange={e=>onSearch(e.target.value)} className="register-search"/>{actions}{exportRows&&<Button icon={<DownloadOutlined/>} disabled={!exportRows.length} onClick={()=>exportRegister(title,exportRows)}>Export</Button>}<Button icon={<ReloadOutlined spin={loading}/>} aria-label={`Refresh ${title.toLowerCase()}`} onClick={onRefresh}/></Space></div>{children&&<div className="register-statuses">{children}</div>}</div>;
}
export const searchRows=(rows:any[],text:string)=>!text.trim()?rows:rows.filter(r=>JSON.stringify(r).toLowerCase().includes(text.trim().toLowerCase()));
export const titleStatus=(s:string)=>s.replace(/_/g,' ').replace(/\b\w/g,c=>c.toUpperCase());

import type { ReactNode } from 'react';
import { Breadcrumb } from 'antd';
import { HomeOutlined, FileTextOutlined, ShopOutlined, SettingOutlined, AppstoreOutlined } from '@ant-design/icons';
import { Link,useLocation } from 'react-router-dom';
import { useDocumentTitle } from '../lib/title';
/** Plain text of a ReactNode title (strings/numbers only) so the browser tab can follow the page. */
const plain=(n:ReactNode):string=>typeof n==='string'||typeof n==='number'?String(n):Array.isArray(n)?n.map(plain).join(''):'';
/** `docTitle` overrides the browser-tab title when the heading is not a good tab name (greetings, generic roadmap pages). */
export default function PageHeader({title,sub,crumbs=[],actions,docTitle}:{title:ReactNode;sub?:ReactNode;crumbs?:{label:string;to?:string}[];actions?:ReactNode;docTitle?:string}){
 const {pathname}=useLocation();const section=pathname.split('/')[1];const icon=section==='vendors'?<ShopOutlined/>:section==='settings'?<SettingOutlined/>:section==='procurement'?<FileTextOutlined/>:<AppstoreOutlined/>;
 const last=crumbs[crumbs.length-1]?.label;const heading=plain(title).trim();
 useDocumentTitle(docTitle||(crumbs.length>1&&last&&!heading?last:heading||last));
 const eyebrow=crumbs[0]?.label??({procurement:'Procurement & stores',vendors:'Vendor management',settings:'Administration'} as Record<string,string>)[section];
 return <div className="page-head"><div className="page-head-main"><Breadcrumb items={[{title:<Link to="/"><HomeOutlined/></Link>},...crumbs.map(c=>({title:c.to?<Link to={c.to}>{c.label}</Link>:c.label}))]}/><div className="page-head-heading"><span className="page-head-icon" aria-hidden>{icon}</span><div className="page-head-copy">{eyebrow&&<div className="page-head-eyebrow">{eyebrow}</div>}<h2>{title}</h2>{sub&&<div className="sub">{sub}</div>}</div></div></div>{actions&&<div className="page-head-actions">{actions}</div>}</div>;
}

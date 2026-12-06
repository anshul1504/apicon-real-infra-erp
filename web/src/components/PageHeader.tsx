import type { ReactNode } from 'react';
import { Breadcrumb } from 'antd';
import { HomeOutlined, FileTextOutlined, ShopOutlined, SettingOutlined, AppstoreOutlined } from '@ant-design/icons';
import { Link,useLocation } from 'react-router-dom';
export default function PageHeader({title,sub,crumbs=[],actions}:{title:ReactNode;sub?:ReactNode;crumbs?:{label:string;to?:string}[];actions?:ReactNode}){
 const {pathname}=useLocation();const section=pathname.split('/')[1];const icon=section==='vendors'?<ShopOutlined/>:section==='settings'?<SettingOutlined/>:section==='procurement'?<FileTextOutlined/>:<AppstoreOutlined/>;
 const eyebrow=crumbs[0]?.label??({procurement:'Procurement & stores',vendors:'Vendor management',settings:'Administration'} as Record<string,string>)[section];
 return <div className="page-head"><div className="page-head-main"><Breadcrumb items={[{title:<Link to="/"><HomeOutlined/></Link>},...crumbs.map(c=>({title:c.to?<Link to={c.to}>{c.label}</Link>:c.label}))]}/><div className="page-head-heading"><span className="page-head-icon" aria-hidden>{icon}</span><div className="page-head-copy">{eyebrow&&<div className="page-head-eyebrow">{eyebrow}</div>}<h2>{title}</h2>{sub&&<div className="sub">{sub}</div>}</div></div></div>{actions&&<div className="page-head-actions">{actions}</div>}</div>;
}

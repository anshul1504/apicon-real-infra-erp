import {Button,Space,Tag,Tooltip} from 'antd';
export {money,label,State,ApprovalHistory} from '../purchaseReturns/shared';
export const BASE='/procurement/billing';
/** Plain-language meaning of every server match flag (PR-10 three-way match). */
export const FLAGS:Record<string,{text:string;hold?:boolean}>={
 ACCEPTED_QTY_EXCEEDED:{text:'Invoiced qty exceeds QC-accepted qty not yet billed (rejected / already-invoiced quantity)',hold:true},
 ORDERED_QTY_EXCEEDED:{text:'Invoiced qty exceeds the released PO quantity',hold:true},
 PO_NOT_RELEASED:{text:'Purchase order is not in a released / closed state',hold:true},
 RATE_TOLERANCE:{text:'Invoice rate differs from PO rate beyond policy tolerance',hold:true},
 FREIGHT_TOLERANCE:{text:'Freight differs from PO freight apportionment beyond tolerance',hold:true},
 CGST_TOLERANCE:{text:'CGST differs from PO tax beyond tolerance',hold:true},
 SGST_TOLERANCE:{text:'SGST differs from PO tax beyond tolerance',hold:true},
 IGST_TOLERANCE:{text:'IGST differs from PO tax beyond tolerance',hold:true},
 ADDITIONAL_CHARGE_TOLERANCE:{text:'Additional charges exceed the configured limit',hold:true},
 REVIEW_EXPLANATION_REQUIRED:{text:'Commercial variance / deduction needs an exception explanation',hold:true},
 DEDUCTIONS_EXCEED_INVOICE:{text:'Retention + TDS exceed the invoice gross',hold:true},
};
export const flagLabel=(c:string)=>c.replace(/_/g,' ').toLowerCase().replace(/^\w/,x=>x.toUpperCase());
export function Flags({codes}:{codes:string[]}){
 if(!codes.length)return <Tag color="green">Matched</Tag>;
 return <Space size={[4,4]} wrap>{[...new Set(codes)].map(c=><Tooltip key={c} title={FLAGS[c]?.text}><Tag color="red">{flagLabel(c)}</Tag></Tooltip>)}</Space>;
}
export function BillActions({actions,busy,run}:{actions:string[];busy:boolean;run:(a:string)=>void}){
 const t:Record<string,string>={match:'Run 3-way match',submit:'Submit to finance',approve:'Approve & post AP',return:'Return to AP',reject:'Reject',cancel:'Cancel invoice'};
 return <Space wrap>{actions.map(a=><Button key={a} loading={busy} type={['submit','approve'].includes(a)?'primary':'default'} danger={['cancel','reject'].includes(a)} onClick={()=>run(a)}>{t[a]??a}</Button>)}</Space>;
}
export const STEPS=[{key:'draft',label:'Invoice captured'},{key:'on_hold',label:'3-way match'},{key:'in_review',label:'Finance approval'},{key:'posted',label:'AP posted'}];

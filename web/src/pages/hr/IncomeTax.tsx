import {useEffect} from 'react';
import {Alert,App,Button,Card,Descriptions,Form,InputNumber,Radio,Space,Switch,Tag} from 'antd';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {api,errorText} from '../../lib/api';

const inr=(v:any)=>v===null||v===undefined?'—':`₹${Number(v).toLocaleString('en-IN',{maximumFractionDigits:0})}`;
const DED:Record<string,string>={standardDeduction:'Standard deduction',hraExemption:'HRA exemption',professionTax:'Profession tax',sec80c:'80C (PF, LIC, PPF, ELSS…)',sec80d:'80D medical insurance',sec80ccd1b:'80CCD(1B) NPS',home_loan_interest:'Home-loan interest 24(b)',otherDeductions:'Other deductions'};

/** ⭐ TDS on salary: regime + investment declaration, and the projection payroll uses every month. */
export default function IncomeTax({employeeId}:{employeeId:string}){
 const qc=useQueryClient(),{message}=App.useApp(),[form]=Form.useForm();
 const r=useQuery({queryKey:['income-tax',employeeId],queryFn:()=>api(`/employees/${employeeId}/income-tax`)}),d=r.data;
 useEffect(()=>{if(d)form.setFieldsValue({...d.declaration,...Object.fromEntries(Object.entries(d.declaration).filter(([k])=>!['regime','metro'].includes(k)).map(([k,v])=>[k,Number(v)]))});},[d,form]);
 const regime=Form.useWatch('regime',form);
 const save=async(v:any)=>{try{await api(`/employees/${employeeId}/income-tax`,{method:'PUT',body:v});qc.invalidateQueries({queryKey:['income-tax',employeeId]});message.success('Tax declaration saved — next payroll uses it');}catch(e){message.error(errorText(e));}};
 if(r.isError)return <Alert type="error" message={errorText(r.error)}/>;
 if(!d)return <Card loading/>;
 const p=d.projection,better=Number(d.compare.new)<=Number(d.compare.old)?'new':'old';
 return <Space direction="vertical" className="full-width">
  <Card className="card" title={`Tax projection · FY ${d.fy}`} extra={<Tag color="blue">{p.regime==='new'?'New regime':'Old regime'}</Tag>}>
   <Descriptions bordered size="small" column={{xs:1,md:3}} items={[
    {label:'Projected salary (year)',children:inr(p.projectedGross)},{label:'Taxable income',children:inr(p.taxable)},{label:'Annual tax (incl. cess)',children:<b>{inr(p.annualTax)}</b>},
    {label:'TDS already deducted',children:inr(p.tdsSoFar)},{label:'Months left',children:p.monthsLeft},{label:'TDS this month',children:<b style={{color:'#465AA3'}}>{inr(p.thisMonth)}</b>},
    ...Object.entries(p.deductions).map(([k,v])=>({label:DED[k]??k,children:inr(v)}))]}/>
   <Alert style={{marginTop:12}} type={better===p.regime?'success':'warning'} showIcon message={`New regime tax ${inr(d.compare.new)} · Old regime tax ${inr(d.compare.old)}`}
    description={better===p.regime?'The chosen regime is the lower one for these declarations.':`The ${better} regime would save ${inr(Math.abs(Number(d.compare.new)-Number(d.compare.old)))} — change it below if the employee agrees.`}/>
  </Card>
  <Card className="card" title="Regime & investment declaration">
   <Form form={form} layout="vertical" onFinish={save} disabled={!d.canEdit}>
    <Form.Item name="regime" label="Tax regime"><Radio.Group options={[{value:'new',label:'New regime (default)'},{value:'old',label:'Old regime (with deductions)'}]} optionType="button"/></Form.Item>
    {regime==='old'&&<div className="wo-form-grid">
     <Form.Item name="rentPaid" label="Rent paid (year)"><InputNumber min={0} prefix="₹" style={{width:'100%'}}/></Form.Item>
     <Form.Item name="metro" label="Metro city (Mumbai / Delhi / Kolkata / Chennai)" valuePropName="checked"><Switch/></Form.Item>
     <Form.Item name="sec80c" label="80C — PF, LIC, PPF, ELSS, tuition (max 1.5 L)"><InputNumber min={0} prefix="₹" style={{width:'100%'}}/></Form.Item>
     <Form.Item name="sec80d" label="80D — medical insurance"><InputNumber min={0} prefix="₹" style={{width:'100%'}}/></Form.Item>
     <Form.Item name="sec80ccd1b" label="80CCD(1B) — NPS (max 50,000)"><InputNumber min={0} prefix="₹" style={{width:'100%'}}/></Form.Item>
     <Form.Item name="homeLoanInterest" label="Home-loan interest (max 2 L)"><InputNumber min={0} prefix="₹" style={{width:'100%'}}/></Form.Item>
     <Form.Item name="otherDeductions" label="Other deductions (80E, 80G…)"><InputNumber min={0} prefix="₹" style={{width:'100%'}}/></Form.Item>
    </div>}
    <div className="wo-form-grid">
     <Form.Item name="prevEmployerIncome" label="Salary from previous employer this FY" extra="Joined mid-year? From Form 12B"><InputNumber min={0} prefix="₹" style={{width:'100%'}}/></Form.Item>
     <Form.Item name="prevEmployerTds" label="TDS by previous employer"><InputNumber min={0} prefix="₹" style={{width:'100%'}}/></Form.Item>
    </div>
    {d.canEdit&&<Button type="primary" htmlType="submit">Save declaration</Button>}
   </Form>
   <p className="muted" style={{marginTop:12,fontSize:12}}>Payroll deducts this month's TDS automatically (annual tax − TDS so far, spread over the months left). Keep proofs (rent receipts, 80C / 80D) as employee documents for the year-end check. A manual TDS adjustment on a run overrides the auto figure.</p>
  </Card>
 </Space>;
}

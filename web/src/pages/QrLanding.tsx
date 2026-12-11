import { useEffect, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { Alert, Button, Cascader, Form, Spin } from "antd";
import { CheckSquareOutlined, InboxOutlined, QrcodeOutlined, RightOutlined, SettingOutlined, ShoppingCartOutlined, UnorderedListOutlined, WarningOutlined } from "@ant-design/icons";
import AuthLayout, { AuthHeading } from "../components/AuthLayout";
import { api, auth, errorText, savedContext } from "../lib/api";

type Action = { key: string; label: string; labelHi: string; icon: string; webRoute: string };
const ICONS: Record<string, JSX.Element> = { cart: <ShoppingCartOutlined />, list: <UnorderedListOutlined />, check: <CheckSquareOutlined />, box: <InboxOutlined />, settings: <SettingOutlined /> };

export default function QrLanding() {
  const { code = "" } = useParams();
  const nav = useNavigate();
  const [params] = useSearchParams();
  useEffect(()=>{
    if(code || !params.get('token')) return;
    if(!auth.token){nav(`/login?next=${encodeURIComponent('/q/resume?token='+params.get('token'))}`,{replace:true});return;}
    api<{route:string}>('/qr/resume',{method:'POST',body:{token:params.get('token')}}).then(d=>nav(d.route,{replace:true})).catch(e=>{setErr(errorText(e));setLanding({valid:false,message:'This handoff has expired. Scan the QR code again.'});});
  },[code,params,nav]);
  const [landing, setLanding] = useState<any>();
  const [data, setData] = useState<any>();
  const [site, setSite] = useState<string[]>([]);
  const [err, setErr] = useState("");

  useEffect(() => {
    if(!code)return;
    api(`/qr/${code}`, { anon: true }).then(setLanding).catch(() => setLanding({ valid: false }));
    if (auth.token) api(`/qr/${code}/actions`).then((d) => {
      setData({...d,actions:[]});
      const last = savedContext();
      const e = d.contexts[0]; const p = e?.projects[0];
      const validLast=d.contexts.some((entity:any)=>entity.id===last.e&&entity.projects.some((project:any)=>project.id===last.p&&project.sites.some((s:any)=>s.id===last.s)));
      setSite(validLast?[last.e,last.p,last.s]:[e?.id,p?.id,d.suggestedSiteId??p?.sites[0]?.id].filter(Boolean));
    }).catch((e) => setErr(errorText(e)));
  }, [code]);

  useEffect(()=>{
    if(!code||site.length!==3||!auth.token)return;
    setData((d:any)=>d?{...d,actions:[]}:d);
    let active=true;
    api(`/qr/${code}/actions?site=${encodeURIComponent(site[2])}`).then(d=>{if(active){setData(d);setErr('');}}).catch(e=>{if(active)setErr(errorText(e));});
    return()=>{active=false;};
  },[code,site.join('/')]);
  const go = (a: Action) => {
    if(site.length!==3||err)return;
    localStorage.setItem("bs.context", JSON.stringify({ e: site[0], p: site[1], s: site[2] }));
    location.href = a.webRoute.replace('{qr}', encodeURIComponent(code ?? ''));
  };
  const options = (data?.contexts ?? []).map((e: any) => ({ value: e.id, label: e.code, children: e.projects.map((p: any) => ({
    value: p.id, label: `${p.code} · ${p.name}`, children: p.sites.map((s: any) => ({ value: s.id, label: s.code })) })) }));

  return (
    <AuthLayout>
      {!landing ? <Spin /> : !landing.valid ? (
        <>
          <AuthHeading icon={<WarningOutlined />} title="QR code not active" sub={landing.message} />
          <Button type="primary" block size="large" onClick={() => nav("/")}>Open BridgeLink</Button>
        </>
      ) : !auth.token ? (
        <>
          <AuthHeading icon={<QrcodeOutlined />} title={landing.orgName} sub="You scanned a BridgeLink site QR. Sign in to see the actions available for your role at this site." />
          <Button type="primary" block size="large" onClick={() => nav(`/login?next=${encodeURIComponent(`/q/resume?token=${landing.resumeToken}`)}`)}>Sign in to continue</Button>
          <div className="auth-links">{landing.support}</div>
        </>
      ) : (
        <>
          <AuthHeading icon={<QrcodeOutlined />} title="Choose your action" sub={<>Confirm your <b>entity, project and site</b>, then pick what you want to do.</>} />
          {err && <Alert type="error" showIcon message={err} style={{ marginBottom: 20 }} />}
          {!data && !err ? <Spin /> : data && (
            <Form layout="vertical">
              <Form.Item label="Entity / Project / Site">
                <Cascader options={options} value={site} onChange={(v) => setSite(v as string[])} allowClear={false} style={{ width: "100%" }} />
              </Form.Item>
              <div className="qr-actions">
                {(data.actions as Action[]).map((a) => (
                  <button key={a.key} className="qr-action" disabled={site.length!==3||!!err} onClick={() => go(a)}>
                    <span className="ic">{ICONS[a.icon]}</span>
                    <span className="t">{a.label}<small>{a.labelHi}</small></span>
                    <RightOutlined className="go" />
                  </button>
                ))}
                {data.actions.length === 0 && <Alert type="info" message="No site actions are assigned to your role." />}
              </div>
            </Form>
          )}
        </>
      )}
    </AuthLayout>
  );
}

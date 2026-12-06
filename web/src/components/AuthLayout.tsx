import type { ReactNode } from "react";
import Assistant from "./Assistant";
import { Credit } from "./Footer";

export default function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <div className="auth">
      <aside className="auth-brand">
        <div className="auth-brand-center">
          <div className="auth-logo-xl"><img src="/logo.png" alt="Apicon" /></div>
          <div className="auth-brand-name">BridgeLink</div>
          <p className="auth-brand-text">
            Bridge &amp; infrastructure construction — one workspace for every Apicon site, store and office.
          </p>
          <a className="auth-brand-link" href="https://apicon.in" target="_blank" rel="noreferrer">
            www.apicon.in <span aria-hidden>↗</span>
          </a>
        </div>
        <div className="auth-brand-foot">Apicon Real Infra</div>
      </aside>
      <main className="auth-main">
        <div className="auth-center">
          <div className="auth-card">
            <div className="auth-mobile-logo"><img src="/logo.png" alt="Apicon" /></div>
            {children}
          </div>
        </div>
        <div className="auth-foot">© {new Date().getFullYear()} Apicon Real Infra <span className="dotsep">·</span> <Credit /></div>
      </main>
      <Assistant authOnly />
    </div>
  );
}

export function AuthHeading({ icon, title, sub, tone }: { icon?: ReactNode; title: string; sub?: ReactNode; tone?: "success" }) {
  return (
    <>
      {icon && <div className={`auth-icon ${tone ?? ""}`}>{icon}</div>}
      <h1 className="auth-title">{title}</h1>
      {sub && <p className="auth-sub">{sub}</p>}
    </>
  );
}

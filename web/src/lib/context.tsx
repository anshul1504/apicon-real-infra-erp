import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, savedContext } from "./api";
import ForcePasswordChange from "../components/ForcePasswordChange";

export type SiteCtx = { id: string; code: string; name: string };
export type ProjectCtx = { id: string; code: string; name: string; sites: SiteCtx[] };
export type EntityCtx = { id: string; code: string; name: string; projects: ProjectCtx[] };
export type Me = { id: string; username: string; name: string; designation?: string; email?: string; has_avatar?: boolean; version?: number; roles: string[]; modules?: string[]; profiles?: string[]; mustChangePassword?: boolean };

type Ctx = {
  me?: Me; entities: EntityCtx[]; entity?: EntityCtx; project?: ProjectCtx; site?: SiteCtx;
  select: (entityId?: string, projectId?: string, siteId?: string) => void; loading: boolean;
};
const C = createContext<Ctx>({ entities: [], select: () => {}, loading: true });
const KEY = "bs.context";

export function ContextProvider({ children }: { children: ReactNode }) {
  const me = useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/me") });
  const ctx = useQuery({ queryKey: ["contexts"], queryFn: () => api<{ items: EntityCtx[] }>("/contexts"), enabled: !!me.data && !me.data.mustChangePassword });
  const [sel, setSel] = useState<{ e?: string; p?: string; s?: string }>(() => savedContext());
  const entities = ctx.data?.items ?? [];

  useEffect(() => { localStorage.setItem(KEY, JSON.stringify(sel)); }, [sel]);

  const value = useMemo<Ctx>(() => {
    const entity = entities.find((e) => e.id === sel.e) ?? entities[0];
    const project = entity?.projects.find((p) => p.id === sel.p) ?? entity?.projects[0];
    const site = project?.sites.find((s) => s.id === sel.s) ?? project?.sites[0];
    return { me: me.data, entities, entity, project, site, loading: me.isLoading || ctx.isLoading,
      select: (e, p, s) => setSel({ e, p, s }) };
  }, [entities, sel, me.data, me.isLoading, ctx.isLoading]);
  if (me.data?.mustChangePassword) return <ForcePasswordChange name={me.data.name} />;
  return <C.Provider value={value}>{children}</C.Provider>;
}

export const useCtx = () => useContext(C);

/** Align the header once when a record is opened, while preserving later manual context choices. */
export function useRecordContext(recordId?:string, projectId?:string, siteId?:string, entityId?:string){
 const ctx=useCtx();const [aligned,setAligned]=useState<string>();
 useEffect(()=>{
  if(!recordId||aligned===recordId||!ctx.entities.length||(!projectId&&!entityId))return;
  const entity=ctx.entities.find(e=>projectId?e.projects.some(p=>p.id===projectId):e.id===entityId);
  if(!entity)return;
  const project=entity.projects.find(p=>p.id===projectId)??entity.projects.find(p=>p.id===ctx.project?.id)??entity.projects[0];
  const site=project?.sites.find(s=>s.id===siteId)??project?.sites[0];
  if(ctx.entity?.id!==entity.id||ctx.project?.id!==project?.id||(siteId&&ctx.site?.id!==site?.id))ctx.select(entity.id,project?.id,site?.id);
  setAligned(recordId);
 },[recordId,projectId,siteId,entityId,aligned,ctx.entities,ctx.entity?.id,ctx.project?.id,ctx.site?.id,ctx.select]);
}

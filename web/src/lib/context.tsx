import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, savedContext } from "./api";

export type SiteCtx = { id: string; code: string; name: string };
export type ProjectCtx = { id: string; code: string; name: string; sites: SiteCtx[] };
export type EntityCtx = { id: string; code: string; name: string; projects: ProjectCtx[] };
export type Me = { id: string; username: string; name: string; email?: string; has_avatar?: boolean; version?: number; roles: string[]; modules?: string[] };

type Ctx = {
  me?: Me; entities: EntityCtx[]; entity?: EntityCtx; project?: ProjectCtx; site?: SiteCtx;
  select: (entityId?: string, projectId?: string, siteId?: string) => void; loading: boolean;
};
const C = createContext<Ctx>({ entities: [], select: () => {}, loading: true });
const KEY = "bs.context";

export function ContextProvider({ children }: { children: ReactNode }) {
  const me = useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/me") });
  const ctx = useQuery({ queryKey: ["contexts"], queryFn: () => api<{ items: EntityCtx[] }>("/contexts") });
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
  return <C.Provider value={value}>{children}</C.Provider>;
}

export const useCtx = () => useContext(C);

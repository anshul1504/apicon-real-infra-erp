import { useEffect, useState } from "react";
import { Alert, Button, Empty, Input, Segmented, Select, Skeleton, Tag } from "antd";
import { FileTextOutlined, GlobalOutlined, SearchOutlined } from "@ant-design/icons";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import dayjs from "dayjs";
import { api, errorText } from "../../lib/api";
import { useCtx } from "../../lib/context";
import { useDocumentTitle } from "../../lib/title";

type Hit = { title: string; url: string; site: string; snippet: string; published?: string; thumb?: string; image?: string; size?: string };
type Page = { items: Hit[]; infobox?: { title: string; text: string; image: string; links: { label: string; url: string }[] } | null;
  answers: string[]; suggestions: string[]; corrections: string[]; hasMore: boolean; page: number };

const TABS = [{ label: "All", value: "all" }, { label: "News", value: "news" }, { label: "Images", value: "images" }];
const TIMES = [{ label: "Any time", value: "" }, { label: "Past 24 hours", value: "day" }, { label: "Past week", value: "week" }, { label: "Past month", value: "month" }, { label: "Past year", value: "year" }];
const human = (s: string) => (s || "").replace(/_/g, " ").replace(/^\w/, c => c.toUpperCase());
const ext = { target: "_blank", rel: "noopener noreferrer" } as const;

/** Search the internet (and BridgeLink records) without leaving the ERP. */
export default function WebSearch() {
  const [params, setParams] = useSearchParams();
  const q = (params.get("q") || "").trim(), tab = params.get("tab") || "all", time = params.get("time") || "";
  const [text, setText] = useState(q);
  const { entity } = useCtx();
  useDocumentTitle(q ? `${q} – Search` : "Search");
  useEffect(() => setText(q), [q]);
  const set = (k: Record<string, string>) => { const p = new URLSearchParams(params); Object.entries(k).forEach(([a, b]) => b ? p.set(a, b) : p.delete(a)); setParams(p); };
  const submit = (v: string) => { const t = v.trim(); if (t.length >= 2) set({ q: t }); };

  const web = useInfiniteQuery({
    queryKey: ["web-search", q, tab, time], enabled: q.length >= 2, staleTime: 5 * 60_000, initialPageParam: 1,
    queryFn: ({ pageParam }) => api<Page>(`/web-search?${new URLSearchParams({ q, tab, page: String(pageParam), ...(time ? { time } : {}) })}`),
    getNextPageParam: (last) => last.hasMore ? last.page + 1 : undefined,
  });
  const erp = useQuery({ queryKey: ["search", q, entity?.id], enabled: tab === "all" && q.length >= 2 && q.length <= 80, staleTime: 30_000,
    queryFn: () => api<any>(`/search?${new URLSearchParams({ q, ...(entity ? { entity: entity.id } : {}) })}`) });

  const first = web.data?.pages[0];
  const hits = (web.data?.pages ?? []).flatMap(p => p.items);
  const records: any[] = erp.data?.items ?? [];

  return (
    <div className="ws">
      <div className={`ws-bar ${q ? "" : "ws-bar--home"}`}>
        {!q && <div className="ws-hero"><GlobalOutlined /><h1>Search the web</h1><p>Results from the internet and from BridgeLink records you can open</p></div>}
        <Input.Search size="large" allowClear autoFocus={!q} value={text} onChange={e => setText(e.target.value)} onSearch={submit}
          placeholder="Search anything — IRC codes, bridge design, NHAI tenders, steel rates…" enterButton={<><SearchOutlined /> Search</>} maxLength={200} />
        {q && <div className="ws-tools">
          <Segmented value={tab} onChange={v => set({ tab: v === "all" ? "" : String(v) })} options={TABS} />
          {tab !== "images" && <Select size="small" value={time} onChange={v => set({ time: v })} options={TIMES} style={{ width: 140 }} variant="borderless" />}
        </div>}
      </div>

      {q && <div className={`ws-body ${tab === "images" ? "ws-body--wide" : ""}`}>
        <div className="ws-main">
          {first?.corrections?.[0] && <p className="ws-did">Did you mean <a onClick={() => submit(first.corrections[0])}>{first.corrections[0]}</a>?</p>}

          {tab === "all" && records.length > 0 && <section className="ws-erp">
            <h3><FileTextOutlined /> In BridgeLink <small>{erp.data.total > records.length ? `first ${records.length} of ${erp.data.total}` : records.length}</small></h3>
            {records.slice(0, 5).map(r => <Link key={r.resource + r.id} to={r.link} className="ws-erp-row">
              <b>{r.documentNo}</b><span>{[r.register, r.title, r.sub].filter(Boolean).join(" · ")}</span>{r.status && <Tag>{human(r.status)}</Tag>}
            </Link>)}
          </section>}

          {first?.answers?.map((a, i) => <div key={i} className="ws-answer">{a}</div>)}
          {web.isError && <Alert type="warning" showIcon message={errorText(web.error)} action={<Button size="small" onClick={() => web.refetch()}>Retry</Button>} />}
          {web.isLoading && <div className="ws-results">{[0, 1, 2, 3, 4].map(i => <Skeleton key={i} active title={{ width: "60%" }} paragraph={{ rows: 2 }} />)}</div>}
          {web.isSuccess && hits.length === 0 && <Empty description={`No results for “${q}”`} style={{ padding: 40 }} />}

          {tab === "images" ? <div className="ws-images">
            {hits.map(h => <a key={h.url + h.image} href={h.url} {...ext} className="ws-img" title={h.title}>
              <img src={h.thumb || h.image} alt={h.title} loading="lazy" referrerPolicy="no-referrer" onError={e => ((e.currentTarget.parentElement as HTMLElement).style.display = "none")} />
              <span>{h.site}</span></a>)}
          </div> : <div className="ws-results">
            {hits.map(h => <article key={h.url} className="ws-hit">
              <div className="ws-site"><span className="ws-fav">{(h.site[0] || "?").toUpperCase()}</span><span>{h.site}</span>{h.published && <em>{dayjs(h.published).isValid() ? dayjs(h.published).format("DD MMM YYYY") : ""}</em>}</div>
              <a href={h.url} {...ext} className="ws-title">{h.title}</a>
              <div className="ws-row">{h.snippet && <p>{h.snippet}</p>}{h.thumb && <img src={h.thumb} alt="" loading="lazy" referrerPolicy="no-referrer" onError={e => (e.currentTarget.style.display = "none")} />}</div>
            </article>)}
          </div>}

          {web.hasNextPage && <div className="ws-more"><Button loading={web.isFetchingNextPage} onClick={() => web.fetchNextPage()}>More results</Button></div>}
          {first?.suggestions?.length ? <div className="ws-sugg"><span>Related searches</span>{first.suggestions.map(s => <Tag key={s} className="ws-chip" onClick={() => submit(s)}><SearchOutlined /> {s}</Tag>)}</div> : null}
        </div>

        {tab === "all" && first?.infobox && <aside className="ws-box">
          {first.infobox.image && <img src={first.infobox.image} alt="" referrerPolicy="no-referrer" onError={e => (e.currentTarget.style.display = "none")} />}
          <h3>{first.infobox.title}</h3><p>{first.infobox.text}</p>
          {first.infobox.links.map(l => <a key={l.url} href={l.url} {...ext}>{l.label}</a>)}
        </aside>}
      </div>}
      {q && <p className="ws-note">Web results open in a new tab. BridgeLink does not save what you search.</p>}
    </div>
  );
}

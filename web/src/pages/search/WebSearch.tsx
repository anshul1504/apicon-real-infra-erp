import { useEffect, useMemo, useState } from "react";
import { Alert, AutoComplete, Button, Empty, Input, Skeleton, Tag } from "antd";
import { CloseOutlined, ExportOutlined, FileTextOutlined, LeftOutlined, PictureOutlined, PlayCircleFilled, ReadOutlined,
  RightOutlined, SearchOutlined, SlidersOutlined, VideoCameraOutlined } from "@ant-design/icons";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import dayjs from "dayjs";
import { api, errorText } from "../../lib/api";
import { useCtx } from "../../lib/context";
import { useDocumentTitle } from "../../lib/title";

type Hit = { title: string; url: string; site: string; snippet: string; published?: string; thumb?: string; image?: string; size?: string; length?: string; author?: string };
type Box = { title: string; text: string; image: string; facts?: { label: string; value: string }[]; links: { label: string; url: string }[] };
type Page = { items: Hit[]; infobox?: Box | null; total?: number; answers: string[]; suggestions: string[]; corrections: string[]; hasMore: boolean; page: number };

const TABS = [
  { key: "all", label: "All", icon: <SearchOutlined /> },
  { key: "images", label: "Images", icon: <PictureOutlined /> },
  { key: "videos", label: "Videos", icon: <VideoCameraOutlined /> },
  { key: "news", label: "News", icon: <ReadOutlined /> },
];
const TIMES = [{ label: "Any time", value: "" }, { label: "Past 24 hours", value: "day" }, { label: "Past week", value: "week" }, { label: "Past month", value: "month" }, { label: "Past year", value: "year" }];
const QUICK = ["IRC 112 concrete bridges", "NHAI bridge tenders", "TMT steel rate today", "MoRTH specifications section 1700", "Elastomeric bearing IRC 83"];
const human = (s: string) => (s || "").replace(/_/g, " ").replace(/^\w/, c => c.toUpperCase());
const ext = { target: "_blank", rel: "noopener noreferrer" } as const;
const when = (d?: string) => { if (!d || !dayjs(d).isValid()) return ""; const n = dayjs().diff(dayjs(d), "day"); return n === 0 ? "Today" : n > 0 && n < 7 ? `${n} day${n > 1 ? "s" : ""} ago` : dayjs(d).format("DD MMM YYYY"); };
const crumbs = (url: string) => { try { const u = new URL(url); const p = u.pathname.split("/").filter(Boolean).slice(0, 3).map(decodeURIComponent); return [u.origin.replace(/^https?:\/\/(www\.)?/, ""), ...p].join(" › "); } catch { return url; } };
const fetchPage = (q: string, tab: string, page: number, time: string) => api<Page>(`/web-search?${new URLSearchParams({ q, tab, page: String(page), ...(time ? { time } : {}) })}`);

/** Site icon like Google: the site's own favicon, or its first letter if it has none. */
function Fav({ site }: { site: string }) {
  const [bad, setBad] = useState(false);
  return <span className="ws-fav">{bad || !site ? (site[0] || "?").toUpperCase() : <img src={`https://icons.duckduckgo.com/ip3/${site}.ico`} alt="" loading="lazy" referrerPolicy="no-referrer" onError={() => setBad(true)} />}</span>;
}

/** Search box with Google-style suggestions while typing. */
function SearchBox({ value, onChange, onSearch, big }: { value: string; onChange: (v: string) => void; onSearch: (v: string) => void; big?: boolean }) {
  const [typed, setTyped] = useState("");
  useEffect(() => { const t = setTimeout(() => setTyped(value.trim()), 150); return () => clearTimeout(t); }, [value]);
  const sugg = useQuery({ queryKey: ["web-suggest", typed.toLowerCase()], enabled: typed.length >= 2, staleTime: 10 * 60_000,
    queryFn: () => api<{ items: string[] }>(`/web-search/suggest?${new URLSearchParams({ q: typed })}`) });
  const options = (typed.length >= 2 ? sugg.data?.items ?? [] : []).filter(s => s.toLowerCase() !== value.trim().toLowerCase())
    .map(s => ({ value: s, label: <span className="ws-sopt"><SearchOutlined /><span>{s.toLowerCase().startsWith(value.trim().toLowerCase()) ? <>{s.slice(0, value.trim().length)}<b>{s.slice(value.trim().length)}</b></> : s}</span></span> }));
  return (
    <AutoComplete className={`ws-box-in ${big ? "ws-box-in--big" : ""}`} popupClassName="ws-spop" value={value} options={options} onChange={onChange}
      onSelect={(v: string) => onSearch(v)} backfill defaultActiveFirstOption={false} listHeight={340} style={{ width: "100%" }}>
      <Input size="large" autoFocus={big} maxLength={200} placeholder={big ? "Search the web or BridgeLink" : undefined} prefix={<SearchOutlined />}
        suffix={value ? <CloseOutlined className="ws-clear" onClick={() => onChange("")} /> : <span />}
        onPressEnter={e => onSearch((e.target as HTMLInputElement).value)} />
    </AutoComplete>
  );
}

function Wordmark({ small }: { small?: boolean }) {
  return <span className={`ws-mark ${small ? "ws-mark--sm" : ""}`}>Bridge<b>Link</b><i>Search</i></span>;
}

/** Search the internet (and BridgeLink records) without leaving the ERP, laid out like Google. */
export default function WebSearch() {
  const [params, setParams] = useSearchParams();
  const q = (params.get("q") || "").trim(), tab = params.get("tab") || "all", time = params.get("time") || "";
  const page = Math.max(1, Math.min(5, Number(params.get("page")) || 1));
  const [text, setText] = useState(q);
  const [tools, setTools] = useState(!!time);
  const [preview, setPreview] = useState<Hit | null>(null);
    const { entity } = useCtx();
  useDocumentTitle(q ? `${q} – BridgeLink Search` : "BridgeLink Search");
  useEffect(() => setText(q), [q]);
  useEffect(() => { setPreview(null); window.scrollTo({ top: 0 }); document.querySelector(".app-main")?.scrollTo?.({ top: 0 }); }, [q, tab, page, time]);
  const set = (k: Record<string, string>) => { const p = new URLSearchParams(params); Object.entries(k).forEach(([a, b]) => b ? p.set(a, b) : p.delete(a)); if (!("page" in k)) p.delete("page"); setParams(p); };
  const submit = (v: string) => { const t = v.trim(); if (t.length >= 2) set({ q: t }); };

  const started = useMemo(() => performance.now(), [q, tab, page, time]);
  const web = useQuery({ queryKey: ["web-search", q, tab, page, time], enabled: q.length >= 2, staleTime: 5 * 60_000, placeholderData: keepPreviousData,
    queryFn: async () => { const d = await fetchPage(q, tab, page, time); return { ...d, secs: (performance.now() - started) / 1000 }; } });
  const strips = tab === "all" && page === 1 && !time && q.length >= 2;
  const imgs = useQuery({ queryKey: ["web-search", q, "images", 1, ""], enabled: strips, staleTime: 5 * 60_000, retry: false, queryFn: () => fetchPage(q, "images", 1, "") });
  const vids = useQuery({ queryKey: ["web-search", q, "videos", 1, ""], enabled: strips, staleTime: 5 * 60_000, retry: false, queryFn: () => fetchPage(q, "videos", 1, "") });
  const erp = useQuery({ queryKey: ["search", q, entity?.id], enabled: tab === "all" && page === 1 && q.length >= 2 && q.length <= 80, staleTime: 30_000,
    queryFn: () => api<any>(`/search?${new URLSearchParams({ q, ...(entity ? { entity: entity.id } : {}) })}`) });

  const d = web.data;
  const hits = d?.items ?? [];
  const records: any[] = erp.data?.items ?? [];
  const lastPage = d?.hasMore ? Math.min(5, page + 1 + (page < 3 ? 2 : 0)) : page;

  if (!q) return (
    <div className="ws-home">
      <Wordmark />
      <div className="ws-home-box"><SearchBox big value={text} onChange={setText} onSearch={submit} /></div>
      <div className="ws-home-btns"><Button onClick={() => submit(text)}>BridgeLink Search</Button><Button onClick={() => { const t = text.trim(); if (t.length >= 2) set({ q: t, tab: "images" }); }}>Images</Button></div>
      <div className="ws-quick">{QUICK.map(s => <button key={s} onClick={() => submit(s)}><SearchOutlined /> {s}</button>)}</div>
    </div>
  );

  const imageStrip = strips && (imgs.data?.items.length ?? 0) >= 4 && <section className="ws-strip">
    <h3><PictureOutlined /> Images</h3>
    <div className="ws-strip-imgs">{imgs.data!.items.slice(0, 6).map(h => <a key={h.image} onClick={() => set({ tab: "images" })} title={h.title}>
      <img src={h.thumb || h.image} alt={h.title} loading="lazy" referrerPolicy="no-referrer" onError={e => ((e.currentTarget.parentElement as HTMLElement).style.display = "none")} /></a>)}</div>
    <Button block className="ws-strip-more" onClick={() => set({ tab: "images" })}>Show all images <RightOutlined /></Button>
  </section>;
  const videoStrip = strips && (vids.data?.items.length ?? 0) >= 2 && <section className="ws-strip">
    <h3><VideoCameraOutlined /> Videos</h3>
    <div className="ws-vlist">{vids.data!.items.slice(0, 3).map(h => <a key={h.url} href={h.url} {...ext} className="ws-vrow">
      <span className="ws-vthumb">{h.thumb && <img src={h.thumb} alt="" loading="lazy" referrerPolicy="no-referrer" />}<PlayCircleFilled />{h.length && <em>{h.length}</em>}</span>
      <span className="ws-vtext"><b>{h.title}</b><small>{[h.site, h.author, when(h.published)].filter(Boolean).join(" · ")}</small></span></a>)}</div>
    <Button block className="ws-strip-more" onClick={() => set({ tab: "videos" })}>Show all videos <RightOutlined /></Button>
  </section>;

  return (
    <div className="ws">
      <header className="ws-top">
        <a className="ws-top-mark" onClick={() => setParams(new URLSearchParams())}><Wordmark small /></a>
        <div className="ws-top-box"><SearchBox value={text} onChange={setText} onSearch={submit} /></div>
      </header>
      <nav className="ws-tabs">
        {TABS.map(t => <button key={t.key} className={tab === t.key ? "on" : ""} onClick={() => set({ tab: t.key === "all" ? "" : t.key })}>{t.icon}{t.label}</button>)}
        {tab !== "images" && <button className={`ws-tools-btn ${tools ? "on-tools" : ""}`} onClick={() => setTools(v => !v)}><SlidersOutlined />Tools</button>}
      </nav>
      {tools && tab !== "images" && <div className="ws-timebar">{TIMES.map(t => <button key={t.value} className={time === t.value ? "on" : ""} onClick={() => set({ time: t.value })}>{t.label}</button>)}</div>}
      {d && hits.length > 0 && <p className="ws-stats">{page > 1 ? `Page ${page} of about ` : "About "}{(d.total && d.total > hits.length ? d.total : hits.length * (d.hasMore ? 10 : 1)).toLocaleString("en-IN")} results ({(d as any).secs?.toFixed(2)} seconds)</p>}

      <div className={`ws-body ${tab === "images" ? "ws-body--wide" : ""}`}>
        <div className="ws-main">
          {d?.corrections?.[0] && <p className="ws-did">Did you mean: <a onClick={() => submit(d.corrections[0])}><b><i>{d.corrections[0]}</i></b></a></p>}
          {d?.answers?.map((a, i) => <div key={i} className="ws-answer">{a}</div>)}

          {tab === "all" && page === 1 && records.length > 0 && <section className="ws-erp">
            <h3><FileTextOutlined /> In BridgeLink <small>{erp.data.total > records.length ? `first ${records.length} of ${erp.data.total}` : records.length}</small></h3>
            {records.slice(0, 5).map(r => <Link key={r.resource + r.id} to={r.link} className="ws-erp-row">
              <b>{r.documentNo}</b><span>{[r.register, r.title, r.sub].filter(Boolean).join(" · ")}</span>{r.status && <Tag>{human(r.status)}</Tag>}
            </Link>)}
          </section>}

          {web.isError && <Alert type="warning" showIcon message={errorText(web.error)} action={<Button size="small" onClick={() => web.refetch()}>Retry</Button>} />}
          {web.isLoading && <div className="ws-results">{[0, 1, 2, 3, 4].map(i => <Skeleton key={i} active avatar={{ size: 26 }} title={{ width: "60%" }} paragraph={{ rows: 2 }} />)}</div>}
          {web.isSuccess && hits.length === 0 && <Empty description={<>Your search – <b>{q}</b> – did not match any {tab === "all" ? "documents" : tab}.</>} style={{ padding: 40 }} />}

          {tab === "images" ? <div className={`ws-images ${preview ? "ws-images--split" : ""}`}>
            <div className="ws-grid">{hits.map(h => <a key={h.url + h.image} className={`ws-img ${preview?.image === h.image ? "on" : ""}`} onClick={() => setPreview(h)} title={h.title}>
              <img src={h.thumb || h.image} alt={h.title} loading="lazy" referrerPolicy="no-referrer" onError={e => ((e.currentTarget.parentElement as HTMLElement).style.display = "none")} />
              <span className="ws-img-site"><Fav site={h.site} />{h.site}</span><span className="ws-img-title">{h.title}</span></a>)}</div>
            {preview && <aside className="ws-prev">
              <div className="ws-prev-head"><span><Fav site={preview.site} />{preview.site}</span><Button type="text" icon={<CloseOutlined />} onClick={() => setPreview(null)} /></div>
              <a href={preview.url} {...ext} className="ws-prev-img"><img src={preview.image} alt={preview.title} referrerPolicy="no-referrer" onError={e => { if (preview.thumb) e.currentTarget.src = preview.thumb; }} /></a>
              <h3>{preview.title}</h3>{preview.size && <small>{preview.size}</small>}
              <Button type="primary" href={preview.url} {...ext} icon={<ExportOutlined />}>Visit</Button>
            </aside>}
          </div> : tab === "videos" ? <div className="ws-vlist ws-vlist--page">
            {hits.map(h => <a key={h.url} href={h.url} {...ext} className="ws-vrow">
              <span className="ws-vthumb">{h.thumb && <img src={h.thumb} alt="" loading="lazy" referrerPolicy="no-referrer" />}<PlayCircleFilled />{h.length && <em>{h.length}</em>}</span>
              <span className="ws-vtext"><span className="ws-cite"><Fav site={h.site} /><span>{h.site}</span></span><b>{h.title}</b>
                {h.snippet && <p>{h.snippet}</p>}<small>{[h.author, when(h.published)].filter(Boolean).join(" · ")}</small></span></a>)}
          </div> : <div className="ws-results">
            {hits.map((h, i) => <div key={h.url} className="ws-slot">
              <article className="ws-hit">
                <a href={h.url} {...ext} className="ws-cite"><Fav site={h.site} /><span><b>{h.site}</b><small>{crumbs(h.url)}</small></span></a>
                <a href={h.url} {...ext} className="ws-title">{h.title}</a>
                <div className="ws-row">{h.snippet && <p>{when(h.published) && <em>{when(h.published)} — </em>}{h.snippet}</p>}
                  {h.thumb && <img src={h.thumb} alt="" loading="lazy" referrerPolicy="no-referrer" onError={e => (e.currentTarget.style.display = "none")} />}</div>
              </article>
              {i === 2 && imageStrip}{i === 5 && videoStrip}
            </div>)}
          </div>}

          {d?.suggestions?.length && tab !== "images" ? <section className="ws-related"><h3>People also search for</h3>
            <div>{d.suggestions.map(s => <button key={s} onClick={() => submit(s)}><SearchOutlined /><span>{s}</span></button>)}</div></section> : null}

          {hits.length > 0 && (page > 1 || d?.hasMore) && <nav className="ws-pages">
            {page > 1 && <button onClick={() => set({ page: String(page - 1) })}><LeftOutlined /> Previous</button>}
            {Array.from({ length: lastPage }, (_, i) => i + 1).map(n => <button key={n} className={n === page ? "on" : ""} onClick={() => set({ page: n === 1 ? "" : String(n) })}>{n}</button>)}
            {d?.hasMore && <button onClick={() => set({ page: String(page + 1) })}>Next <RightOutlined /></button>}
          </nav>}
        </div>

        {tab === "all" && d?.infobox && <aside className="ws-kp">
          {d.infobox.image && <img src={d.infobox.image} alt="" referrerPolicy="no-referrer" onError={e => (e.currentTarget.style.display = "none")} />}
          <h2>{d.infobox.title}</h2>
          {d.infobox.text && <p>{d.infobox.text}</p>}
          {!!d.infobox.facts?.length && <dl>{d.infobox.facts.map(f => <div key={f.label}><dt>{f.label}</dt><dd>{f.value}</dd></div>)}</dl>}
          {!!d.infobox.links.length && <div className="ws-kp-links">{d.infobox.links.map(l => <a key={l.url} href={l.url} {...ext}><Fav site={(() => { try { return new URL(l.url).hostname.replace(/^www\./, ""); } catch { return ""; } })()} />{l.label}</a>)}</div>}
        </aside>}
      </div>
    </div>
  );
}

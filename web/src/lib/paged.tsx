import { Button } from "antd";
import { useInfiniteQuery } from "@tanstack/react-query";
import { api } from "./api";

/** Registers whose API returns {items, nextCursor, total}: pages are appended, so nothing is ever silently cut off. */
export function usePagedList(key: unknown[], url: string, enabled = true) {
  const q = useInfiniteQuery({
    queryKey: key, enabled, initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam }) => api<any>(pageParam ? `${url}${url.includes("?") ? "&" : "?"}cursor=${encodeURIComponent(pageParam)}` : url),
    getNextPageParam: (last: any) => last?.nextCursor ?? undefined,
  });
  const first = q.data?.pages[0];
  const items: any[] = q.data?.pages.flatMap((p: any) => p?.items ?? []) ?? [];
  return { ...q, first, items, total: (first?.total as number | undefined) ?? items.length };
}

export function LoadMore({ q }: { q: ReturnType<typeof usePagedList> }) {
  if (!q.hasNextPage) return null;
  return <div className="load-more"><Button onClick={() => q.fetchNextPage()} loading={q.isFetchingNextPage}>Load more · {q.items.length} of {q.total}</Button></div>;
}

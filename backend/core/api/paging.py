"""Offset windows for registers that build rows by hand (not DRF list pagination).

`window(request, qs)` reads `?cursor=<offset>&limit=` and returns (rows, nextCursor). Registers must never
silently cut a list: the client gets `nextCursor` while more rows exist. Exports and summary totals must use the
full queryset, never a window.
"""

def window(request, qs, default=100, maximum=500):
    q = request.query_params
    try:
        limit = max(1, min(int(q.get('limit') or default), maximum))
    except (TypeError, ValueError):
        limit = default
    try:
        offset = max(0, int(q.get('cursor') or 0))
    except (TypeError, ValueError):
        offset = 0
    rows = list(qs[offset:offset + limit + 1])
    return rows[:limit], (str(offset + limit) if len(rows) > limit else None)

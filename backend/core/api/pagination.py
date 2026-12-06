from rest_framework.pagination import CursorPagination
from rest_framework.response import Response


class StableCursorPagination(CursorPagination):
    """API-01: {items, nextCursor}; stable sort with id tiebreak."""

    ordering = ("-created_at", "-id")
    page_size_query_param = "limit"
    max_page_size = 200

    def get_paginated_response(self, data):
        nxt = self.get_next_link()
        cursor = None
        if nxt:
            from urllib.parse import parse_qs, urlparse
            cursor = parse_qs(urlparse(nxt).query).get(self.cursor_query_param, [None])[0]
        return Response({"items": data, "nextCursor": cursor})

    def get_paginated_response_schema(self, schema):
        return {"type": "object", "properties": {"items": schema, "nextCursor": {"type": "string", "nullable": True}}}

from rest_framework.pagination import PageNumberPagination


class HistoryPagination(PageNumberPagination):
    """Page-number pagination for the (otherwise unbounded) order-history
    lists — student GET /api/orders/mine/ and restaurant
    GET /api/dashboard/orders/. Response shape is DRF's standard
    {count, next, previous, results}; both frontends drive it with `?page=N`
    ("Load more") and only look at `next` for "is there more".
    `page_size` is client-tunable up to max_page_size (the student app's
    "order my usual" shortcut asks for one bigger page)."""

    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100

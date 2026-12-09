"""Log line schema v1 of the sandbox bookshop (the P2 sandbox owns the fact list)."""

SCHEMA_VERSION = 1

# Copy of the sandbox's ``bookshop.logkit.FACTS`` (name -> kind). Keep in step with the sandbox tag in use.
FACT_KINDS: dict[str, str] = {
    # request context (bound once, on every later line of the request)
    "user_id": "str",
    "customer_segment": "str",
    "promo_code": "str",
    "campaign": "str",
    "cart_size_bucket": "str",
    # catalog
    "sku": "str",
    "page": "int",
    "page_size": "int",
    "n_items": "int",
    "price": "money",
    "stock_before": "int",
    "stock_after": "int",
    # cart
    "qty": "int",
    "cart_qty": "int",
    "line_total": "money",
    # pricing
    "subtotal": "money",
    "discount_rate": "money",
    "discount_amount": "money",
    "tax": "money",
    "shipping": "money",
    "total": "money",
    "paid_amount": "money",
    "refund_amount": "money",
    "refunded_total": "money",
    # auth and orders
    "auth_result": "str",
    "failed_attempts": "int",
    "order_id": "str",
    "owner_id": "str",
    "requester_id": "str",
    "access": "str",
    # request line
    "status_code": "int",
    "duration_ms": "float",
    "error": "str",
}

DUCKDB_TYPE = {"money": "DECIMAL(18,6)", "int": "BIGINT", "float": "DOUBLE", "str": "VARCHAR"}

FACT_COLUMNS: dict[str, str] = {name: DUCKDB_TYPE[kind] for name, kind in FACT_KINDS.items()}

# Top-level fields of a line as columns of the ``events`` relation (``schema`` is checked on parse, ``facts`` is
# flattened into FACT_COLUMNS).
BASE_COLUMNS: dict[str, str] = {
    "ts": "TIMESTAMPTZ",
    "release": "VARCHAR",
    "request_id": "VARCHAR",
    "parent": "VARCHAR",
    "route": "VARCHAR",
    "function": "VARCHAR",
    "code_loc": "VARCHAR",
    "event": "VARCHAR",
}

EVENTS = ("browse", "cart_add", "cart_remove", "checkout", "refund", "login", "order_read", "call")

SEGMENT_FACTS = ("promo_code", "campaign", "cart_size_bucket", "customer_segment")

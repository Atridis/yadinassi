"""Read one TOP page and its complete catalog-header witness in one statement."""
import sqlite3

from yadinassi.db.catalog.catalog_backend import BackendError, CatalogValuePage

from .sqlite_catalog import _boundary
from .sqlite_document_count import _fits, catalog_header_witness
from .sqlite_single_statement import fetch_all


@_boundary
def read(view, schema, request, fields):
    view._require()
    if view._backend._active is not view:
        raise BackendError('closed')
    proof = catalog_header_witness(view, schema)
    if proof is None:
        return None
    validity, _, bindings = proof
    view._validate_catalog_scan(schema, request, fields, (1<<63)-1)
    order = view._scan_sql(schema, request)
    if order is None:
        return None
    table, _, _, _ = view._source(schema)
    projection = view._projection_columns(schema, fields)
    # Use the existing physical order, including the canonical UUID tie.
    # Only the proof can rule out UUID aliases; on decline the residual keeps
    # its old decoding, validation and stability.
    outer_order = ','.join(key + (' DESC' if desc else ' ASC') for key, desc in order[3][:-1])
    binds = bindings | {'top': request.page_size}
    sql = (
        f'WITH proof AS (SELECT COUNT(*) AS n,COALESCE(SUM({validity}),0) AS valid FROM {table}) '
        f'SELECT proof.*,page.* FROM proof LEFT JOIN '
        f'(SELECT {projection} FROM {table} WHERE (SELECT n=valid FROM proof) '
        f'ORDER BY {order[2]} LIMIT :top) AS page ON 1 ORDER BY {outer_order}'
    )
    connection = view._connection
    limits = getattr(connection, 'getlimit', None)
    if not _fits(connection, sql, schema, len(binds)):
        return None
    if limits is not None:
        # SQLite's LENGTH limit also covers the packed result row. Include
        # proof integers and conservative physical column sizes/record header.
        text_bytes = 4 * (schema.code_length + schema.description_length
                          + sum(field.qualifiers[0] for field in schema.fields if field.kind == 'string'))
        if (limits(sqlite3.SQLITE_LIMIT_COLUMN) < len(fields)+3
                or limits(sqlite3.SQLITE_LIMIT_EXPR_DEPTH) < 32 + len(fields)
                or limits(sqlite3.SQLITE_LIMIT_LENGTH) < text_bytes + 128 + 64*len(schema.fields)):
            return None
    raw = fetch_all(connection, sql, binds)
    view._require()
    if view._backend._active is not view:
        raise BackendError('closed')
    if not raw or type(raw[0]) is not tuple or len(raw[0]) != len(fields)+3:
        raise BackendError('integrity')
    n, valid = counts = raw[0][:2]
    if any(type(value) is not int or value < 0 for value in counts) or valid > n:
        raise BackendError('integrity')
    if n != valid:
        return None
    definitions = view._projection_definitions(schema, fields)
    records = tuple(view._projection_row(schema.identity, definitions, row[2:])
                    for row in raw if row[2] is not None)
    if len(records) != min(n, request.page_size):
        raise BackendError('integrity')
    return CatalogValuePage(records, None)

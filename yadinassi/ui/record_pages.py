"""Ограниченные снимки списков: короткое чтение, без живых SQL-курсоров в UI.

Поиск и сортировка являются host UI semantics, не заявлением native parity.
В navigation нет идентификаторов базы/записей; capabilities строк выдаёт broker.
"""
from dataclasses import dataclass
from yadinassi.ui.protocol import MAX_COUNTER
from datetime import datetime, date
from hashlib import sha256
import secrets
import re
from uuid import UUID

from yadinassi.db.catalog.catalog_backend import (BackendError, CatalogKey, CatalogSchema, CatalogScanRequest,
    CatalogOrder, CatalogValuePage, CatalogValueRow)
from yadinassi.db.document.document_backend import (DocumentSchema, DocumentKey, DocumentScanRequest,
    DocumentValuePage, DocumentValueRow)

PAGE_SIZE = 50


DEFAULT_FILTERS = ('all', 'all', '', '', False)
FILTER_NAMES = ('deletion', 'posting', 'dateFrom', 'dateTo', 'descending')


def record_filters(value, *, document):
    """Closed host-list predicates, never an executable query or native grant."""
    if type(document) is not bool:
        raise BackendError('invalid_input')
    if value is None:
        return DEFAULT_FILTERS
    if type(value) is not dict or set(value) != set(FILTER_NAMES):
        raise BackendError('invalid_input')
    deletion, posting, start, end, descending = (value[k] for k in FILTER_NAMES)
    if (type(deletion) is not str or deletion not in ('all', 'marked', 'unmarked')
            or type(posting) is not str or posting not in ('all', 'posted', 'unposted')
            or type(descending) is not bool):
        raise BackendError('invalid_input')
    for text in (start, end):
        if type(text) is not str or (text and re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', text) is None):
            raise BackendError('invalid_input')
        if text:
            try: date.fromisoformat(text)
            except ValueError: raise BackendError('invalid_input') from None
    if (start and end and start > end) or (not document and (posting != 'all' or start or end)):
        raise BackendError('invalid_input')
    return deletion, posting, start, end, descending


@dataclass(frozen=True, slots=True)
class RecordRow:
    key: CatalogKey | DocumentKey
    values: tuple


@dataclass(frozen=True, slots=True)
class RecordSnapshot:
    database_id: UUID
    generation: int
    source_digest: str
    schema_id: UUID
    document: bool
    rows: tuple[RecordRow, ...]


@dataclass(frozen=True, slots=True)
class RecordPage:
    entry: int
    snapshot: str
    page: int
    pages: int
    total: int
    query: str
    order: str
    previous: str | None
    next: str | None
    rows: tuple[RecordRow, ...]
    filters: tuple = DEFAULT_FILTERS

    @property
    def navigation(self):
        result = {name:getattr(self,name) for name in
                ('snapshot','page','pages','total','query','order','previous','next')}
        if self.filters != DEFAULT_FILTERS:
            result['filters'] = dict(zip(FILTER_NAMES, self.filters))
        return result


def validate_navigation(navigation, *, document, row_count):
    names = {'snapshot','page','pages','total','query','order','previous','next'}
    if type(navigation) is not dict or set(navigation) not in (names, names | {'filters'}) or type(document) is not bool:
        raise BackendError('invalid_input')
    n = navigation
    filters = record_filters(n.get('filters'), document=document)
    if 'filters' in n and filters == DEFAULT_FILTERS: raise BackendError('invalid_input')
    if (any(type(n[k]) is not int for k in ('page','pages','total')) or type(row_count) is not int
            or not 0 <= n['total'] < 2**53
            or n['pages'] != max(1,(n['total']+PAGE_SIZE-1)//PAGE_SIZE)
            or not 1 <= n['page'] <= n['pages']
            or row_count != min(PAGE_SIZE,max(0,n['total']-(n['page']-1)*PAGE_SIZE))
            or type(n['snapshot']) is not str
            or re.fullmatch(r'records-[0-9a-f]{32}-[1-9][0-9]{0,15}',n['snapshot']) is None
            or int(n['snapshot'].rsplit('-',1)[1]) > MAX_COUNTER):
        raise BackendError('invalid_input')
    _text(n['query'],128)
    if type(n['order']) is not str or n['order'] not in (('date','number') if document else ('code','description')):
        raise BackendError('invalid_input')
    for name, absent in (('previous',n['page']==1),('next',n['page']==n['pages'])):
        token=n[name]
        if absent:
            if token is not None: raise BackendError('invalid_input')
        elif type(token) is not str or re.fullmatch(r'records-page-[0-9a-f]{32}',token) is None:
            raise BackendError('invalid_input')
    if n['previous'] is not None and n['previous']==n['next']:
        raise BackendError('invalid_input')


def _text(value, limit):
    if type(value) is not str or len(value) > limit or '\x00' in value:
        raise BackendError('invalid_input')
    try: return len(value.encode('utf-8'))
    except UnicodeError: raise BackendError('invalid_input') from None


def _source(files):
    if type(files) is not dict or not 1 <= len(files) <= 2048:
        raise BackendError('invalid_input')
    size = 0
    for path, raw in files.items():
        size += _text(path, 256)
        if type(raw) is not bytes or len(raw) > 1048576:
            raise BackendError('invalid_input')
        size += len(raw)
    if size > 8 * 1024 * 1024: raise BackendError('unsupported')
    return sha256(b''.join(p.encode()+b'\0'+sha256(raw).digest()
                          for p, raw in sorted(files.items()))).hexdigest()


def _row(row, document, database, schema_id):
    if type(row) is not RecordRow or type(row.values) is not tuple:
        raise BackendError('integrity')
    key = row.key
    cls = DocumentKey if document else CatalogKey
    if (type(key) is not cls or type(key.database_id) is not UUID
            or type(key.record_id) is not UUID or not key.record_id.int
            or key.database_id != database):
        raise BackendError('integrity')
    target = key.document_id if document else key.catalog_id
    if type(target) is not UUID or target != schema_id: raise BackendError('integrity')
    values = row.values
    if len(values) != (4 if document else 3): raise BackendError('integrity')
    _text(values[0], 1024)
    if document:
        if (type(values[1]) is not datetime or values[1].tzinfo is not None
                or values[1].microsecond or values[1].fold or type(values[3]) is not bool):
            raise BackendError('integrity')
    else: _text(values[1], 1152)
    if type(values[2]) is not bool: raise BackendError('integrity')


def load_record_snapshot(backend, schema, *, document=False, source_files):
    from yadinassi.db.sqlite.sqlite_catalog import SQLiteCatalogBackend
    from yadinassi.db.database_transactions import require_admission, current
    require_admission()
    if (type(backend) is not SQLiteCatalogBackend or type(document) is not bool
            or type(schema) is not (DocumentSchema if document else CatalogSchema)
            or current(backend) is not None):
        raise BackendError('unsupported')
    digest = _source(source_files)
    if backend.export_configuration() != source_files: raise BackendError('schema_changed')
    identity = (backend.database_id, backend.configuration_generation)
    view = backend.begin_document_read() if document else backend.begin_read()
    rows, seen, tokens = [], set(), set()
    try:
        if (view.database_id, view.configuration_generation) != identity:
            raise BackendError('schema_changed')
        actual = view.document_schema(schema.identity) if document else view.catalog_schema(schema.identity)
        if actual != schema: raise BackendError('schema_changed')
        token = None
        while True:
            if document:
                page = view.scan_document_values(schema.identity, DocumentScanRequest(256, token),
                    ('number', 'date', 'deletion_mark', 'posted'))
                page_type, row_type = DocumentValuePage, DocumentValueRow
            else:
                page = view.scan_catalog_values(schema.identity,
                    CatalogScanRequest(order=(CatalogOrder('code'),), page_size=256, continuation=token),
                    ('code', 'description', 'deletion_mark'))
                page_type, row_type = CatalogValuePage, CatalogValueRow
            if type(page) is not page_type or type(page.rows) is not tuple or len(page.rows) > 256:
                raise BackendError('integrity')
            for value in page.rows:
                if type(value) is not row_type: raise BackendError('integrity')
                row = RecordRow(value.key, value.values)
                _row(row, document, identity[0], schema.identity)
                if row.key in seen: raise BackendError('integrity')
                seen.add(row.key); rows.append(row)
            token = page.continuation
            if token is None: break
            if (type(token) is not str or len(token) != 32 or token in tokens or not page.rows
                    or any(c not in '0123456789abcdef' for c in token)):
                raise BackendError('integrity')
            tokens.add(token)
    finally:
        view.close()
    if ((backend.database_id, backend.configuration_generation) != identity
            or backend.export_configuration() != source_files):
        raise BackendError('schema_changed')
    return RecordSnapshot(*identity, digest, schema.identity, document, tuple(rows))


class RecordPages:
    """Один detached snapshot и не более двух актуальных токенов навигации."""
    def __init__(self, source_files):
        _source(source_files)
        self._source_files = dict(source_files)
        self._backend = None
        self._generation = 0
        self.clear()

    def clear(self):
        self._snapshot = None
        self._tokens = {}
        self._token = None
        self._rows = ()
        self._page = 1
        self._entry = None
        self._query = ''
        self._order = None
        self._filters = DEFAULT_FILTERS

    def capture(self, context, entry, catalog_schema=None, document_schema=None,
                query='', order=None, page=0, filters=None):
        from yadinassi.db.database_context import SQLiteDBContext
        if (type(context) is not SQLiteDBContext or (catalog_schema is None) == (document_schema is None)
                or type(page) is not int or page < 0):
            raise BackendError('invalid_input')
        self.clear()
        self._backend = context.backend
        try:
            snapshot = load_record_snapshot(context.backend,
                document_schema if document_schema is not None else catalog_schema,
                document=document_schema is not None, source_files=self._source_files)
            self._validate_header(snapshot, entry, False)
            return self._select(snapshot, entry=entry, query=query, order=order,
                                page=page, filters=filters)
        except BaseException:
            self.clear()
            raise

    def _verify_context(self, context):
        from yadinassi.db.database_context import SQLiteDBContext
        if (type(context) is not SQLiteDBContext or context.backend is not self._backend
                or self._snapshot is None):
            raise BackendError('schema_changed')
        backend = context.backend
        if ((backend.database_id,backend.configuration_generation) !=
                (self._snapshot.database_id,self._snapshot.generation)
                or backend.export_configuration() != self._source_files):
            self.clear()
            raise BackendError('schema_changed')

    @staticmethod
    def _validate_header(snapshot, entry, preserve_page):
        if (type(snapshot) is not RecordSnapshot or type(entry) is not int or entry < 1
                or type(preserve_page) is not bool or type(snapshot.document) is not bool
                or type(snapshot.rows) is not tuple
                or type(snapshot.database_id) is not UUID or not snapshot.database_id.int
                or type(snapshot.schema_id) is not UUID or not snapshot.schema_id.int
                or type(snapshot.generation) is not int or snapshot.generation < 1
                or type(snapshot.source_digest) is not str or len(snapshot.source_digest) != 64
                or any(c not in '0123456789abcdef' for c in snapshot.source_digest)):
            raise BackendError('invalid_input')

    def replace(self, snapshot, *, entry, query='', order=None, preserve_page=False, filters=None):
        self._validate_header(snapshot, entry, preserve_page)
        seen = set()
        for row in snapshot.rows:
            _row(row,snapshot.document,snapshot.database_id,snapshot.schema_id)
            if row.key in seen: raise BackendError('unsupported')
            seen.add(row.key)
        return self._select(snapshot, entry=entry, query=query, order=order,
                            preserve_page=preserve_page, filters=filters)

    def _select(self, snapshot, *, entry, query, order, filters, page=1, preserve_page=False):
        # capture and replace admit exact immutable rows; filtering the retained
        # snapshot only changes presentation and never receives new row data.
        _text(query, 128)
        order = order or ('date' if snapshot.document else 'code')
        if type(order) is not str or order not in (('date','number') if snapshot.document else ('code','description')):
            raise BackendError('invalid_input')
        filters = record_filters(filters, document=snapshot.document)
        same = (preserve_page and self._snapshot is not None and self._entry == entry and self._query == query
            and self._order == order and self._filters == filters and
            (self._snapshot.database_id,self._snapshot.generation,self._snapshot.source_digest,self._snapshot.schema_id) ==
            (snapshot.database_id,snapshot.generation,snapshot.source_digest,snapshot.schema_id))
        old_page = self._page if same else max(1, page)
        folded = query.casefold()
        deletion, posting, start, end, descending = filters
        start_date = date.fromisoformat(start) if start else None
        end_date = date.fromisoformat(end) if end else None
        rows = snapshot.rows
        if folded or deletion != 'all' or posting != 'all' or start_date or end_date:
            def included(row):
                if folded and not any(folded in v.casefold() for v in (row.values[:1] if snapshot.document else row.values[:2])):
                    return False
                if deletion != 'all' and row.values[2] != (deletion == 'marked'): return False
                if snapshot.document:
                    if posting != 'all' and row.values[3] != (posting == 'posted'): return False
                    if start_date or end_date:
                        day = row.values[1].date()
                        if start_date and day < start_date or end_date and day > end_date: return False
                return True
            rows = (row for row in rows if included(row))
        def sort(row):
            a,b = row.values[:2]
            if snapshot.document: return (b,a,row.key.record_id.int) if order=='date' else (a.casefold(),b,row.key.record_id.int)
            return (a.casefold(),b.casefold(),row.key.record_id.int) if order=='code' else (b.casefold(),a.casefold(),row.key.record_id.int)
        rows = tuple(sorted(rows,key=sort,reverse=descending))
        if self._generation >= MAX_COUNTER: raise BackendError('unsupported')
        self._generation += 1
        self._snapshot,self._entry,self._query,self._order = snapshot,entry,query,order
        self._rows = rows
        self._filters = filters
        self._token = 'records-'+secrets.token_hex(16)+'-'+str(self._generation)
        self._page = min(old_page,max(1,(len(rows)+PAGE_SIZE-1)//PAGE_SIZE))
        return self._project()

    def filter(self, context, *, query, order=None, filters=None):
        self._verify_context(context)
        return self._select(self._snapshot, entry=self._entry, query=query,
                            order=order or self._order, filters=filters)

    def navigate(self, context, snapshot_token, cursor):
        self._verify_context(context)
        if (type(snapshot_token) is not str or snapshot_token != self._token
                or type(cursor) is not str or cursor not in self._tokens):
            raise BackendError('invalid_input')
        self._page = self._tokens[cursor]
        return self._project()

    def _project(self):
        pages = max(1,(len(self._rows)+PAGE_SIZE-1)//PAGE_SIZE)
        self._tokens = {}
        def token(page):
            if not 1 <= page <= pages: return None
            value = 'records-page-'+secrets.token_hex(16)
            self._tokens[value] = page
            return value
        previous,next_page = token(self._page-1),token(self._page+1)
        return RecordPage(self._entry,self._token,self._page,pages,len(self._rows),self._query,
            self._order,previous,next_page,self._rows[(self._page-1)*PAGE_SIZE:self._page*PAGE_SIZE], self._filters)

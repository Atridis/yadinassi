"""Host-owned ordered multi-port staging with one durable commit boundary."""
from contextlib import contextmanager
from yadinassi.db.catalog.catalog_backend import BackendError, Revision
from yadinassi.db.document.document_backend import DocumentRevision, DocumentWriteOutcome
from yadinassi.db.transaction_backend import TransactionRequest, StagedTicket, TransactionOutcome
from .sqlite_documents import DocumentView
from .sqlite_registers import RegisterView

KINDS = ('catalog_create','catalog_update','document_create','document_update',
         'register_write','register_delete','register_set','recorder_replace','accumulation_replace','document_set_posted')


def _storage():
    from . import sqlite_catalog
    return sqlite_catalog


def _require_movement_scan(connection, query_view):
    if query_view is not None and type(query_view) is _storage()._View:
        query_view._require()
        if (query_view._query_language and query_view._operation_id is None
                and query_view._backend._active is query_view
                and query_view._connection is connection
                and query_view._read_handle is query_view._backend._read_handle
                and query_view._read_handle is not None
                and query_view._read_handle.connection is connection):
            return
    if not connection.in_transaction:
        raise BackendError('closed')


def _recorder_port(view):
    # Absent until a future explicit canonical profile admits recorder schemas.
    # No table discovery or implicit activation on legacy v11/v12 databases.
    schemas=getattr(view._backend,'_recorder_schemas',None)
    if type(schemas) is not tuple or not schemas:raise BackendError('unsupported')
    from .sqlite_recorder_movements import RecorderMovementPort
    return RecorderMovementPort(view._connection,view.database_id,view.configuration_generation,schemas)


def _accumulation_port(view):
    # Separate canonical source profile, never inferred from table existence.
    schemas=getattr(view._backend,'_accumulation_schemas',None)
    if type(schemas) is not tuple or not schemas:raise BackendError('unsupported')
    from .sqlite_accumulation_movements import AccumulationMovementPort
    return AccumulationMovementPort(view._connection,view.database_id,view.configuration_generation,schemas,
                                    active_only=True, reference_catalogs=(view._backend._schemas
                                        if view._backend.format_version in (15,16) else ()),
                                    enum_domain=view._backend._enum_domain)


def _posting_port(view):
    return _accumulation_port(view) if view._backend.format_version in (14,15,16) else _recorder_port(view)


def _posting_schemas(view):
    """Capture the source witness only on the newly admitted SQLite writer."""
    backend = view._backend
    storage = _storage()
    if (type(view) is storage._View and type(backend) is storage.SQLiteCatalogBackend
            and backend._active is view and view._operation_id is not None
            and view._catalog_data is None and type(view._connection) is storage.sqlite3.Connection
            and view._connection.in_transaction and backend.format_version in (13,14,15,16)):
        configuration = backend.posting_configuration if backend.format_version == 13 else backend.accumulation_configuration
        schemas = backend._recorder_schemas if backend.format_version == 13 else backend._accumulation_schemas
        if type(schemas) is not tuple or not schemas or configuration is None or configuration.registers is not schemas:
            raise BackendError('schema_changed')
        return configuration, schemas


def _mutation_identity(view, request, posting_source):
    kind,draft,expected = request.kind,request.draft,request.expected
    if kind=='document_set_posted':
        if expected is not None:raise BackendError('invalid_input')
        if posting_source is None:
            schemas = _posting_port(view).schemas.values()
        else:
            current = _posting_schemas(view)
            if current is None or current[0] is not posting_source[0] or current[1] is not posting_source[1]:
                raise BackendError('schema_changed')
            schemas = posting_source[1]
        from .sqlite_document_posting_state import describe_posted
        described=describe_posted(view.database_id,view.configuration_generation,draft)
        if not any(draft.recorder.document_id in schema.recorder_documents for schema in schemas):
            raise BackendError('unsupported')
        return described[1]
    if kind in ('recorder_replace','accumulation_replace'):
        if expected is not None:raise BackendError('invalid_input')
        port=_recorder_port(view) if kind=='recorder_replace' else _accumulation_port(view)
        return port.replacement_identity(draft)
    if kind.startswith('catalog_'):
        draft, _, schema = view._draft(draft)
        view._draft_sections(draft,schema)
        if expected is not None and (type(expected) is not Revision or (expected.database_id,expected.configuration_generation,expected.catalog_id,expected.record_id)!=(view.database_id,view.configuration_generation,draft.key.catalog_id,draft.key.record_id)): raise BackendError('conflict')
        return ('catalog',draft.key.catalog_id,draft.key.record_id)
    port = RegisterView(view)
    if kind == 'register_set':
        if expected is not None: raise BackendError('invalid_input')
        schema, _, _ = port._set_intent(draft)
    else:
        schema, _, _, _ = port._intent(draft,expected,kind == 'register_delete')
    # One mutation per register prevents overlapping set/single-key intents.
    return ('register',schema.identity)


def _require_staged_document(intent,view,requests,results):
    # A posting state transition requires this same unit's actual document CAS.
    for request,outcome in zip(requests,results):
        if request.kind not in ('document_create','document_update') or request.draft.key!=intent.recorder:
            continue
        result = outcome.result
        if type(result) is not DocumentWriteOutcome or type(result.revision) is not DocumentRevision:
            raise BackendError('integrity')
        revision = result.revision
        key = intent.recorder
        if (revision.database_id,revision.configuration_generation,revision.document_id,revision.record_id,
                revision.token)==(key.database_id,view.configuration_generation,key.document_id,key.record_id,
                                   str(intent.document_revision)):
            return
    raise BackendError('conflict')


class UnitOfWork:
    """Explicit commit only. A ticket proves staging, not persistent success."""
    def __init__(self, view):
        self._view = view; self.operation_id = view._operation_id
        self._requests = (); self._results = (); self._identities = frozenset()
        self.state = 'open'; self._savepoint_depth=0
        # This tuple belongs to the current locked writer only; it carries
        # recorder membership, never movements, query state or an open port.
        self._posting_source = _posting_schemas(view)

    @property
    def requests(self): return self._requests

    def _open(self):
        if self.state != 'open': raise BackendError('closed')
        self._view._require(True)

    def stage(self, request):
        self._open()
        if type(request) is not TransactionRequest or request.kind not in KINDS:
            raise BackendError('invalid_input')
        index = len(self._requests)
        kind,draft,expected = request.kind,request.draft,request.expected
        if kind.endswith('_create') and expected is not None: raise BackendError('invalid_input')
        if kind.endswith('_update') and expected is None: raise BackendError('invalid_input')
        view = self._view
        document_port = None
        if kind in ('document_create','document_update'):
            document_port = DocumentView(view)
            document_intent = document_port._intent(draft,expected)
            identity = ('document',draft.key.document_id,draft.key.record_id)
        else:
            identity = _mutation_identity(view,request,self._posting_source)
        if identity in self._identities and kind not in ('recorder_replace','accumulation_replace'):
            raise BackendError('unsupported')
        if kind=='document_set_posted':_require_staged_document(draft,view,self._requests,self._results)
        # Commit row changes and stage bookkeeping together under the savepoint.
        with view._atomic_record():
            if kind.startswith('catalog_'):
                if expected is None: view.create(draft)
                else: view.update(draft,expected)
                result = view._outcomes[-1]
            elif kind=='document_set_posted':
                from .sqlite_document_posting_state import stage_posted
                result = stage_posted(view._connection,view.database_id,draft)
            elif document_port is not None:
                # No callback, mutation or lease switch between preparing
                # the intent and writing it on this locked writer.
                document_port._write_admitted(draft,expected,document_intent,protected=True)
                result = document_port._outcome
            elif kind=='recorder_replace':
                result = _recorder_port(view).replace(draft)
            elif kind=='accumulation_replace':
                result = _accumulation_port(view).replace(draft)
            else:
                port = RegisterView(view)
                if kind == 'register_set': port.write_set(draft)
                elif kind == 'register_delete': port.delete(draft,expected)
                else: port.write(draft,expected)
                result = port._outcome
            ticket = StagedTicket(self.operation_id,index,kind)
            requests = (*self._requests,request)
            results = (*self._results,TransactionOutcome(ticket,result))
            identities = self._identities | {identity}
        self._requests,self._results,self._identities = requests,results,identities
        return ticket

    @contextmanager
    def savepoint(self):
        """Rollback one host operation and journal; keep earlier root stages."""
        self._open()
        if self._savepoint_depth>=32:raise BackendError('unsupported')
        before=(self._requests,self._results,self._identities)
        self._savepoint_depth+=1
        try:
            with self._view._atomic_record():yield self
        except BaseException:
            self._requests,self._results,self._identities=before
            raise
        finally:self._savepoint_depth-=1

    def read_document_posted(self,key):
        self._open();_posting_port(self._view)
        from .sqlite_document_posting_state import read_posted
        return read_posted(self._view._connection,self._view.database_id,key)

    def read_recorder(self,register_id,key):
        self._open();return _recorder_port(self._view).read(register_id,key)

    def read_accumulation(self,register_id,key):
        self._open();return _accumulation_port(self._view).read(register_id,key)

    def read_catalog(self, key):
        self._open(); return self._view.read_catalog(key)

    def read_document(self, key):
        self._open(); return DocumentView(self._view).read_document(key)

    def read_register(self, key):
        self._open(); return RegisterView(self._view).read_record(key)

    def commit(self):
        self._open()
        if self._savepoint_depth:raise BackendError('unsupported')
        if not self._requests: raise BackendError('invalid_input')
        self.state = 'committing'
        try:
            self._view._connection.execute('COMMIT')
            self.state = 'committed'
            self._view.close()
        except BaseException as error:
            # A returned COMMIT is certain even if closing the connection fails.
            # A lost COMMIT response is terminal; do not infer rollback or replay.
            if self.state != 'committed':
                self.state = 'uncertain'
            try: self._view.close()
            except BaseException as cleanup:
                if _storage()._interruption(cleanup) and not _storage()._interruption(error): raise
            if self.state == 'committed' or _storage()._interruption(error): raise
            raise BackendError('uncertain_commit') from None
        return self._results

    def rollback(self):
        try: self._view.close()
        finally:
            if self.state not in ('committed','uncertain'): self.state = 'aborted'

    def close(self): self.rollback()
    def __enter__(self): self._open(); return self
    def __exit__(self, *_): self.close()


for _method in ('stage','read_catalog','read_document','read_register','read_document_posted','read_recorder','read_accumulation','commit'):
    setattr(UnitOfWork,_method,_storage()._boundary(getattr(UnitOfWork,_method)))

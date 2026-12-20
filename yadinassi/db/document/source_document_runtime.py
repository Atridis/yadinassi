"""Explicit nonposting document objects with bounded modules and real stored data."""
from yadinassi.execution.runtime_dependencies import runtime_module as _runtime_module
from uuid import UUID, uuid4
from contextvars import ContextVar
from yadinassi.configuration.configuration_source_runtime import _SourceInterpreter

_constructing=ContextVar("source_document_construction",default=())
_active_write=ContextVar("source_document_write",default=False)
from yadinassi.types.values import BSLObject, HostFunction
from yadinassi.db.metadata.source_references import SourceReferenceManager
from yadinassi.db.metadata.source_constant_store import source_assigned_value

_ALIASES={'номер':'number','дата':'date','пометкаудаления':'deletionmark','проведен':'posted','ссылка':'ref'}
_OBJECT_METHODS={'read':'read','прочитать':'read','write':'write','записать':'write','isnew':'new','этоновый':'new','metadata':'metadata','метаданные':'metadata'}
_MANAGER_METHODS={'createdocument':'create','создатьдокумент':'create','select':'select','выбрать':'select',
                  'findbynumber':'findnumber','найтипономеру':'findnumber'}


def store_for(manager,caller):
    from yadinassi.execution.safe_mode import require_external_access
    from .source_document_store import SourceDocumentStore
    from .source_document_section_store import SourceDocumentSectionStore
    from yadinassi.db.catalog.source_catalog_runtime import _constructing as catalog_construction, _active_write as catalog_write
    from yadinassi.db.metadata.source_constant_managers import _active_write as constant_write, _constructing as constant_construction
    app=manager.authorize(caller)
    if caller._scheduler.pending:raise ValueError('source document operations require no pending asynchronous tasks')
    require_external_access('source document database')
    if manager.family!='Document' or type(app.constant_store) not in (SourceDocumentStore,SourceDocumentSectionStore):
        raise ValueError('source Document records require explicit v5 scratch capability')
    app.constant_store.document(manager.name)
    if (_constructing.get() or _active_write.get() or catalog_construction.get() or catalog_write.get() or constant_write.get() or constant_construction.get()) and not app.constant_store.transaction_active:
        raise ValueError('source lifecycle transaction aborted; document access refused')
    return app,app.constant_store


class SourceDocumentObject(BSLObject):
    def __init__(self,manager,definition,identity=None,revision=0,values=None):
        self.manager,self.definition=manager,definition
        self.identity=identity or uuid4();self.revision=revision
        self.values=dict(values) if values is not None else {'number':'','deletionmark':False,'posted':False}
        self.fields={f.name.casefold():f for f in definition.fields}
        self.interpreter=None;self._ready=True;self._closed=False
        self.sections={}
        self.replace_sections({s.name.casefold():() for s in definition.sections})

    def replace_sections(self,values):
        from .source_document_sections import SourceDocumentSection
        new={s.name.casefold():SourceDocumentSection(self,s,values[s.name.casefold()]) for s in self.definition.sections}
        for section in self.sections.values():section.invalidate()
        self.sections=new


    def authorize(self,caller):
        app,store=store_for(self.manager,caller)
        if self._closed or (not self._ready and caller is not self.interpreter):raise ValueError('document initialization incomplete or failed')
        if self.interpreter is not None:self.interpreter._require_family()
        return app,store

    def exported_routine(self,caller,name):
        self.authorize(caller)
        if self.interpreter is None:raise ValueError('document exported routine unavailable')
        return self.interpreter._self_module.routine(name)

    def event(self,caller):
        vm=self.interpreter
        if vm is None:return
        matches=[vm.server_routines[n] for n in ('onwrite','призаписи') if n in vm.server_routines]
        if not matches:return
        routine=matches[0];vm.variables['__document_cancel']=False
        try:
            from yadinassi.execution.direct.source.python_direct_source_document import invoke_event
            cancel=invoke_event(vm,routine)
            if type(cancel) is not bool:raise TypeError('document Cancel requires Boolean')
            if cancel:raise ValueError('document write cancelled by handler')
        finally:vm.variables.pop('__document_cancel',None)


    def property_read(self,caller,name):
        app,_=self.authorize(caller);key=_ALIASES.get(name.casefold(),name.casefold())
        if key in _OBJECT_METHODS:return self.get_member(name)
        if key=='ref':return app.references.ref('Document',self.manager.name,self.identity if self.revision else UUID(int=0))
        if key in self.sections:return self.sections[key]
        if key not in self.fields:
            if self.interpreter is not None:return self.interpreter._self_module.get_member(name)
            raise ValueError('unknown source document field: '+name)
        if key not in self.values:raise ValueError('source document field requires explicit assignment: '+name)
        return self.values[key]

    def property_write(self,caller,name,value):
        self.authorize(caller);key=_ALIASES.get(name.casefold(),name.casefold())
        if key not in self.fields or key=='posted':
            if self.interpreter is not None and key not in self.fields and key not in self.sections and key not in _OBJECT_METHODS and key not in ('ref','thisobject','этотобъект'):
                return self.interpreter._self_module.set_member(name,value)
            raise ValueError('source document field readonly or unknown: '+name)
        self.values[key]=source_assigned_value(value,self.fields[key])

    def get_member(self,name):
        operation=_OBJECT_METHODS.get(name.casefold())
        if operation is None:raise ValueError('source document fields require interpreter access')
        return HostFunction(name,SourceDocumentCall(self,operation),returns_value=operation not in ('read','write'))

    def _bsl_proc_write(self):
        from yadinassi.execution.direct.source.python_direct_source_storage import record_caller
        write_object(record_caller(self), self)

    def _bsl_proc_read(self):
        from yadinassi.execution.direct.source.python_direct_source_storage import record_caller
        read_object(record_caller(self), self)

    def _bsl_value_isnew(self):
        from yadinassi.execution.direct.source.python_direct_source_storage import record_caller
        self.authorize(record_caller(self))
        return self.revision == 0

    _bsl_proc_isnew = _bsl_value_isnew

    def _metadata(self, caller):
        app, _ = self.authorize(caller)
        return app.references.definition('Document', self.manager.name)[2]

    def _bsl_value_metadata(self):
        from yadinassi.execution.direct.source.python_direct_source_storage import record_caller
        return self._metadata(record_caller(self))

    _bsl_proc_metadata = _bsl_value_metadata


class SourceDocumentSelection(BSLObject):
    def __init__(self,manager,rows):
        self.manager,self.rows,self.index=manager,rows,-1

    def property_read(self,caller,name):
        app,_=store_for(self.manager,caller);key=_ALIASES.get(name.casefold(),name.casefold())
        if key in ('next','следующий','getobject','получитьобъект'):return self.get_member(name)
        if not 0<=self.index<len(self.rows):raise ValueError('source selection is not positioned')
        identity,_,values=self.rows[self.index]
        if key=='ref':return app.references.ref('Document',self.manager.name,identity)
        if key not in values:raise ValueError('unknown source selection field: '+name)
        return values[key]

    def property_write(self,caller,name,value):
        store_for(self.manager,caller)
        raise ValueError("source document selection is readonly")

    def get_member(self,name):
        operation={'next':'next','следующий':'next','getobject':'object','получитьобъект':'object'}.get(name.casefold())
        if operation is None:raise ValueError('source selection fields require interpreter access')
        return HostFunction(name,SourceDocumentCall(self,operation))

    def _bsl_value_next(self):
        from yadinassi.execution.direct.source.python_direct_source_storage import record_caller
        store_for(self.manager, record_caller(self))
        return self._next_row()

    _bsl_proc_next = _bsl_value_next

    def _next_row(self):
        self.index += 1
        return self.index < len(self.rows)

    def _bsl_value_getobject(self):
        from yadinassi.execution.direct.source.python_direct_source_storage import record_caller
        caller = record_caller(self)
        _, store = store_for(self.manager, caller)
        return self._current_object(caller, store.document(self.manager.name), store)

    _bsl_proc_getobject = _bsl_value_getobject

    def _current_object(self, caller, definition, store):
        if 'onread' in definition.write_blockers:
            raise ValueError('document OnRead lifecycle unsupported')
        if not 0 <= self.index < len(self.rows):
            raise ValueError('source selection is not positioned')
        identity, revision, fields = self.rows[self.index]
        if definition.sections:
            return load_object(caller, self.manager, definition, store, identity)
        return create_object(caller, self.manager, definition, identity, revision, fields)


def find_by_number(caller, manager, number):
    app, store = store_for(manager, caller)
    return app.references.ref('Document', manager.name, store.find_document_number(manager.name, number))


def select_documents(manager, store, start=None, end=None):
    from yadinassi.temporal.dates import BSLDate

    def ticks(value):
        if value is None:
            return None
        if type(value) is not BSLDate:
            raise TypeError('source document Select requires Date or Undefined')
        value.require_known()
        return value.ticks

    first, last = ticks(start), ticks(end)
    if first is not None and last is not None and first > last:
        raise ValueError('source document Select: reversed date window')
    rows = store.read_documents(manager.name)
    if first is not None or last is not None:
        rows = [row for row in rows if (first is None or first <= row[2]['date'].ticks)
                and (last is None or row[2]['date'].ticks <= last)]
    return SourceDocumentSelection(manager, rows)


class SourceDocumentCall:
    def __init__(self,receiver,operation,identity=None):
        self.receiver,self.operation,self.identity=receiver,operation,identity
    def __call__(self,*args):raise ValueError('source document methods require interpreter invocation')
    def invoke(self,caller,values):
        receiver=self.receiver
        manager=receiver if type(receiver) is SourceReferenceManager else receiver.manager
        app,store=store_for(manager,caller);definition=store.document(manager.name)
        if self.operation == 'findnumber':
            return find_by_number(caller, manager, *values)
        if self.operation == 'select':
            return select_documents(manager, store, *values)
        if values:raise TypeError('source document methods accept no arguments; posting unsupported')
        if self.operation=='create':return (create_object(caller,manager,definition))
        if self.operation=='getobject':
            return (load_object(caller,manager,definition,store,self.identity))
        if self.operation=='next':
            return receiver._next_row()
        if self.operation=='object':
            return receiver._current_object(caller, definition, store)
        if self.operation=='metadata':return receiver._metadata(caller)
        receiver.authorize(caller)
        if self.operation=='new':return receiver.revision==0
        if self.operation=='read':
            return read_object(caller,receiver)
        if self.operation=='write':
            write_object(caller,receiver)
            return None
        raise ValueError('unsupported source document operation')


def load_object(caller,manager,definition,store,identity):
    if 'onread' in definition.write_blockers:raise ValueError('document OnRead lifecycle unsupported')
    if definition.sections:
        rid,revision,fields,sections=store.read_document_bundle(manager.name,identity)
        return (create_object(caller,manager,definition,rid,revision,fields,sections))
    rid,revision,fields=store.read_documents(manager.name,identity)[0]
    return (create_object(caller,manager,definition,rid,revision,fields))


_NEUTRAL_REF_MEMBERS={'ref','ссылка','isempty','пустая','uuid','уникальныйидентификатор','metadata','метаданные'}


def is_source_reference(value):
    BSLDocumentReference = _runtime_module('document_types').BSLDocumentReference
    SourceMetadataObject = _runtime_module('configuration_source_metadata').SourceMetadataObject
    _SourceReferenceSnapshot = _runtime_module('source_references')._SourceReferenceSnapshot
    return (type(value) is BSLDocumentReference and
            (type(value.value_type.snapshot) is _SourceReferenceSnapshot or type(value.metadata) is SourceMetadataObject))


def _reference_manager(caller,receiver):
    app=getattr(caller,'application',None)
    if app is None:
        raise ValueError('source reference requires owning application context')
    app.require_open()
    entry,canonical,metadata=app.references.definition('Document',receiver.value_type.name)
    if (receiver.value_type is not canonical or receiver.metadata is not metadata
            or receiver.value_type.snapshot is not app.references.snapshot
            or type(receiver.reference_uuid) is not UUID
            or receiver.read_member is not None or receiver.get_object is not None):
        raise TypeError('source reference requires canonical owned identity without callbacks')
    manager=SourceReferenceManager(app,'Document',entry.name)
    manager.authorize(caller)
    return manager


def reference_member(caller,receiver,name):
    if name.casefold() in _NEUTRAL_REF_MEMBERS:
        return receiver.get_member(name)
    if name.casefold() in ('getobject','получитьобъект'):
        return reference_call(caller,receiver,name)
    manager=_reference_manager(caller,receiver)
    _,store=store_for(manager,caller)
    definition=store.document(manager.name)
    key=_ALIASES.get(name.casefold(),name.casefold())
    if key not in {f.name.casefold() for f in definition.fields}:
        raise ValueError('unknown source reference field: '+name)
    return store.read_documents(manager.name,receiver.reference_uuid)[0][2][key]


def readonly_reference(caller,receiver,name,value):
    _reference_manager(caller,receiver)
    raise ValueError('source reference fields are readonly; use GetObject().Write()')


def reference_call(caller,receiver,name):
    if not is_source_reference(receiver):return None
    if name.casefold() in _NEUTRAL_REF_MEMBERS:
        return receiver.get_method(name)
    manager=_reference_manager(caller,receiver)
    if name.casefold() not in ('getobject','получитьобъект'):
        raise ValueError('unsupported source reference method: '+name)
    return HostFunction(name,SourceDocumentCall(manager,'getobject',receiver.reference_uuid))


def direct_source_reference_owner(receiver):
    """Admit a canonical document reference through the current source frame."""
    from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
    from yadinassi.execution.direct.python_direct_source import _SOURCE_FRAME

    frame = _SOURCE_FRAME.get()
    if frame is None or not is_source_reference(receiver):
        raise BoundaryViolation('unregistered or foreign database receiver')
    frame._check()
    caller = frame.vm
    return caller, _reference_manager(caller, receiver)


def direct_source_reference_object(receiver):
    caller, manager = direct_source_reference_owner(receiver)
    _, store = store_for(manager, caller)
    return load_object(caller, manager, store.document(manager.name), store, receiver.reference_uuid)


class _ObjectInterpreter(_SourceInterpreter):
    def __init__(self,obj,app):
        super().__init__(app,family_owner=app.interpreter,compilation_profile=app.compilation_profile)
        self.object=obj
        self._logical_side='server'

    def field(self,name):
        key=_ALIASES.get(name.casefold(),name.casefold())
        return key in self.object.fields or key in self.object.sections or key=='ref'

    def set_variable(self,name,value):
        if name.casefold() in ('thisobject','этотобъект'):
            raise ValueError('ThisObject is read-only')
        if self.field(name):return self.object.property_write(self,name,value)
        return super().set_variable(name,value)


# Definition-time canonical owner hooks; AST evaluator entry points excluded.
_DIRECT_DOCUMENT_ABI=tuple((name,getattr(_ObjectInterpreter,name)) for name in (
    'set_variable','execute','execute_program','_activation_interpreter','field',
    '_new_query','_new_type_description','_new_temp_tables_manager'))


def create_object(caller,manager,definition=None,identity=None,revision=0,values=None,sections=None):
    app,store=store_for(manager,caller)
    if definition is None:
        definition = store.document(manager.name)
    obj=SourceDocumentObject(manager,definition,identity)
    path=definition.object_module
    if path is not None:
        from .source_document_definitions import document_module_program
        program,blockers=document_module_program(app.files[path],path,definition.fields,definition.sections)
        if blockers!=definition.write_blockers:raise ValueError('document event binding mismatch')
        stack=_constructing.get();key=(id(app),definition.identity)
        if key in stack or len(stack)>=32:raise ValueError('recursive or excessive document initialization')
        vm=_ObjectInterpreter(obj,app);obj.interpreter=vm;obj._ready=False
        token=None;owned=not store.transaction_active
        from yadinassi.db.database_transactions import admission
        from yadinassi.execution.safe_mode import routine_frame
        try:
            if owned:store.begin_transaction()
            token=_constructing.set((*stack,key));vm._self_module.ready=True
            with admission(False),routine_frame(caller,vm):
                from yadinassi.execution.direct.source.python_direct_source_document import prepare_and_execute
                prepare_and_execute(vm,program)
            if not store.transaction_active:raise ValueError('document initialization transaction aborted')
            store_for(manager,caller)
            if owned:store.commit_transaction()
            obj._ready=True
        except BaseException:
            obj._closed=True
            for section in obj.sections.values():section.invalidate()
            if store.transaction_active:store.rollback_transaction()
            vm.close();raise
        finally:
            if token is not None:_constructing.reset(token)
    if values is not None:obj.values=dict(values)
    if sections is not None:obj.replace_sections(sections)
    obj.revision=revision
    return obj


def read_object(caller, obj):
    _, store = obj.authorize(caller)
    if 'onread' in obj.definition.write_blockers:
        raise ValueError('document OnRead lifecycle unsupported')
    if obj.definition.sections:
        _, revision, fields, sections = store.read_document_bundle(obj.manager.name, obj.identity)
        obj.replace_sections(sections)
    else:
        _, revision, fields = store.read_documents(obj.manager.name, obj.identity)[0]
    obj.values, obj.revision = fields, revision


def write_object(caller,obj):
    _,store=obj.authorize(caller)
    if obj.definition.write_blockers:
        raise ValueError('source document Write unsupported events: '+','.join(obj.definition.write_blockers))
    from yadinassi.db.catalog.source_catalog_runtime import _active_write as catalog_write
    if not obj._ready or _active_write.get() or catalog_write.get():raise ValueError('recursive or initializing document write unsupported')
    owned=not store.transaction_active;previous_revision=obj.revision;token=None
    from yadinassi.db.database_transactions import admission
    from .source_document_store import _HANDLED_DOCUMENT_WRITE
    try:
        if owned:store.begin_transaction()
        token=_active_write.set(True)
        with admission(False):
            obj.authorize(caller)
            if obj.definition.sections:
                sections={name:tuple(dict(row.values) for row in section.rows) for name,section in obj.sections.items()}
                obj.revision=store.write_document_bundle(obj.manager.name,obj.identity,obj.revision,obj.values,sections,_handled=_HANDLED_DOCUMENT_WRITE)
            else:obj.revision=store.write_document(obj.manager.name,obj.identity,obj.revision,obj.values,_handled=_HANDLED_DOCUMENT_WRITE)
            obj.event(caller)
            if not store.transaction_active:raise ValueError('document write transaction aborted by handler')
            obj.authorize(caller)
        if owned:store.commit_transaction()
    except BaseException:
        if store.transaction_active:store.rollback_transaction()
        obj.revision=previous_revision;raise
    finally:
        if token is not None:_active_write.reset(token)

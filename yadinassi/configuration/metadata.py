"""Lazy logical configuration metadata, scoped to a backend generation.

The admitted graph describes the current logical schema, not arbitrary platform
metadata or Python objects. It is immutable and scoped to one runtime snapshot.
Unsupported families, presentation and transport remain closed.
"""
from decimal import Decimal

from yadinassi.db.database_context import SQLiteDBContext, require_database_context
from yadinassi.db.catalog.catalog_backend import CatalogSchema, BackendError
from uuid import UUID
from yadinassi.types.values import BSLObject, HostFunction, to_string


# Private constructor/publication provenance for the live direct metadata port.
# Records contain weak object links, never a strong child -> root retention path.
from weakref import WeakKeyDictionary as _WeakKeyDictionary, ref as _weakref
_LIVE_METADATA_ORIGINS=_WeakKeyDictionary()

def _live_freeze(value):
    if type(value) is UUID:return ('uuid',(value,value.int))
    if any(type(value) is cls for cls in _LIVE_SCHEMA_CLASSES):
        return ('schema',(value,tuple((name,_live_freeze(getattr(value,name))) for name in type(value).__slots__)))
    if type(value) is dict:return ('dict',tuple((k,_live_freeze(v)) for k,v in value.items()))
    if type(value) is tuple:return ('tuple',tuple(_live_freeze(v) for v in value))
    try:return ('weak',_weakref(value))
    except TypeError:return ('value',value)

def _live_fields(value):
    if type(value) is BSLMetadata:
        names=('_catalogs','_documents','_information_registers','_identity','_orders','_configuration_name')
        if value._catalogs._context is not None:
            names+=('_catalog_managers','_document_managers')
        return tuple((name,_live_freeze(vars(value)[name])) for name in names)
    return tuple((name,_live_freeze(item)) for name,item in vars(value).items())

def _live_issue(value,parent,relation):
    _LIVE_METADATA_ORIGINS[value]=(_weakref(parent) if parent is not None else None,relation,_live_fields(value))
    if type(value) is _DeclaredMetadataCollection:
        for key,item in value._items.items():_live_issue(item,value,('item',key))
    elif type(value) is StandardAttributeDescriptions:
        for index,item in enumerate(value._items):_live_issue(item,value,('standard',index))
    elif type(value) is BSLTabularSectionMetadata:
        _live_issue(value._attributes,value,('field','_attributes'))

def _live_refresh(value,names):
    origin=_LIVE_METADATA_ORIGINS.get(value)
    if origin is not None:
        prior=dict(origin[2]);current=dict(_live_fields(value))
        for name in names:prior[name]=current[name]
        _LIVE_METADATA_ORIGINS[value]=(origin[0],origin[1],tuple(prior.items()))

class _MetadataObject(BSLObject):
    def __str__(self) -> str:
        raise ValueError('metadata presentation is unsupported')

    def _require_standalone(self, method=None):
        from yadinassi.execution.direct.python_direct_live_metadata import require_standalone
        return require_standalone(self, method)

    def __getitem__(self, name):
        self._require_standalone()
        return self.get_member(name)

    def __setitem__(self, name, value):
        self._require_standalone()
        raise ValueError('metadata is read-only')


class _NamedMetadataObject(_MetadataObject):
    """Only named metadata items expose the FullName operation."""

    @property
    def _bsl_value_fullname(self):
        self._require_standalone()
        return self.full_name

    _bsl_proc_fullname = _bsl_value_fullname


class MetadataObjectCollection(_MetadataObject):
    """Immutable named metadata objects, ordered only by admitted source order."""
    _order_known = True

    def _snapshot(self):
        return self._items

    def _ordered(self):
        items = self._snapshot()
        if not self._order_known and len(items) > 1:
            raise ValueError('multi-object numeric metadata ordering is unsupported')
        return tuple(items.values())

    def count(self):
        return Decimal(len(self._snapshot()))

    def find(self, name):
        if type(name) is int:
            name = Decimal(name)
        if type(name) is not str and type(name) is not Decimal:
            raise TypeError('metadata name requires String or Number')
        return self._snapshot().get(to_string(name).casefold())

    def get(self, index):
        items = self._ordered()
        if type(index) is not int and (type(index) is not Decimal or not index.is_finite() or index != index.to_integral_value()):
            raise TypeError('metadata index requires integer Number')
        if index < 0 or index >= len(items):
            raise IndexError('metadata index out of bounds')
        return items[int(index)]

    def index_of(self, item):
        return Decimal(next((i for i, candidate in enumerate(self._ordered()) if candidate is item), -1))

    def contains(self, item):
        return any(candidate is item for candidate in self._snapshot().values())

    def _bsl_value_count(self):
        bound = self._require_standalone('count')
        return self.count() if bound is None else bound()

    @property
    def _bsl_value_find(self):
        bound = self._require_standalone('find')
        return self.find if bound is None else bound

    @property
    def _bsl_value_get(self):
        bound = self._require_standalone('get')
        return self.get if bound is None else bound

    @property
    def _bsl_value_indexof(self):
        bound = self._require_standalone('indexof')
        return self.index_of if bound is None else bound

    @property
    def _bsl_value_contains(self):
        bound = self._require_standalone('contains')
        return self.contains if bound is None else bound

    _bsl_proc_count = _bsl_value_count
    _bsl_proc_find = _bsl_value_find
    _bsl_proc_get = _bsl_value_get
    _bsl_proc_indexof = _bsl_value_indexof
    _bsl_proc_contains = _bsl_value_contains

    def get_method(self, name):
        method = {'count':self.count, 'количество':self.count,
                  'find':self.find, 'найти':self.find, 'get':self.get, 'получить':self.get,
                  'indexof':self.index_of, 'индекс':self.index_of,
                  'contains':self.contains, 'содержит':self.contains}.get(name.casefold())
        return HostFunction(name, method) if method is not None else super().get_method(name)

    def get_member(self, name):
        if name.casefold() in ('count','количество','find','найти','get','получить',
                                'indexof','индекс','contains','содержит'):
            raise ValueError('metadata method-name property access is unsupported')
        item = self._snapshot().get(name.casefold())
        return super().get_member(name) if item is None else item

    def get_index(self, index):
        if type(index) is not str:
            return self.get(index)
        item = self._snapshot().get(index.casefold())
        if item is None: raise ValueError('metadata name not found')
        return item

    def set_index(self, index, value):
        raise ValueError('metadata is read-only')

    def __iter__(self):
        return iter(self._ordered())


class _DeclaredMetadataCollection(MetadataObjectCollection):
    def __init__(self, items):
        self._items = {item._name.casefold():item for item in items}
        if len(self._items) != len(items): raise ValueError('ambiguous metadata name')

    def _detached_slot(self, operation):
        from .configuration_source_metadata import _SOURCE_METADATA_COLLECTIONS
        if self not in _SOURCE_METADATA_COLLECTIONS:
            return None
        from yadinassi.execution.direct.python_direct_detached_metadata import bind_snapshot_method
        return bind_snapshot_method(self, operation)

    def _bsl_value_count(self):
        read = self._detached_slot('count')
        return super()._bsl_value_count() if read is None else read()

    @property
    def _bsl_value_get(self):
        read = self._detached_slot('get')
        return super()._bsl_value_get if read is None else read

    @property
    def _bsl_value_find(self):
        read = self._detached_slot('find')
        return super()._bsl_value_find if read is None else read

    _bsl_proc_count = _bsl_value_count
    _bsl_proc_get = _bsl_value_get
    _bsl_proc_find = _bsl_value_find


class BSLAttributeMetadata(_NamedMetadataObject):
    def __init__(self, owner, field, family='Реквизит'):
        self._owner, self._field, self._family = owner, field, family
        self._name = field.name
        self._description = None

    def full_name(self):
        return self._owner.full_name() + '.' + self._family + '.' + self._name

    def get_member(self, name):
        key = name.casefold()
        if key in ('name','имя'): return self._name
        if key in ('synonym','синоним','comment','комментарий'): return ''
        if key in ('fullname','полноеимя'): return HostFunction(name, self.full_name)
        if key in ('type','тип'):
            if self._field.kind == 'enum_ref':
                from .demos.inventory_enum_runtime import binding
                binding(self._owner._root).value_type(self._field.target_enum_id)
            if self._description is None:
                self._description = _field_description(self._field, self._owner._root)
                _live_refresh(self,('_description',))
            return self._description
        return super().get_member(name)


class BSLTabularSectionMetadata(_NamedMetadataObject):
    def __init__(self, owner, schema):
        self._owner, self._schema, self._root = owner, schema, owner._root
        self._name = schema.name
        self._attributes = _DeclaredMetadataCollection(tuple(BSLAttributeMetadata(self, f) for f in schema.fields))
        self._standard = None

    def full_name(self):
        return self._owner.full_name() + '.ТабличнаяЧасть.' + self._name

    def get_member(self, name):
        key = name.casefold()
        if key in ('name','имя'): return self._name
        if key in ('synonym','синоним','comment','комментарий'): return ''
        if key in ('fullname','полноеимя'): return HostFunction(name, self.full_name)
        if key in ('attributes','реквизиты'): return self._attributes
        if key in ('standardattributes','стандартныереквизиты'):
            if self._standard is None:
                self._standard = StandardAttributeDescriptions((('LineNumber','НомерСтроки', _scalar_description('number',(9,0,'Nonnegative'))),))
                if self in _LIVE_METADATA_ORIGINS:
                    _live_issue(self._standard,self,('field','_standard'));_live_refresh(self,('_standard',))
            return self._standard
        return super().get_member(name)


class StandardAttributeDescription(_MetadataObject):
    def __init__(self, name, description):
        self._name, self._description = name, description

    def get_member(self, name):
        key = name.casefold()
        if key in ('name','имя'): return self._name
        if key in ('type','тип'): return self._description
        if key in ('synonym','синоним','comment','комментарий'): return ''
        # FullName and mutation are not part of StandardAttributeDescription.
        return super().get_member(name)


class StandardAttributeDescriptions(_MetadataObject):
    """Separate contract, NOT MetadataObjectCollection's Find/Get methods."""
    def __init__(self, fields):
        self._items = tuple(StandardAttributeDescription(ru, description) for en,ru,description in fields)
        self._names = {alias.casefold():item for (en,ru,_),item in zip(fields,self._items) for alias in (en,ru)}

    def get_method(self, name):
        if name.casefold() in ('count','количество'):
            return HostFunction(name, lambda:Decimal(len(self._items)))
        return super().get_method(name)

    def _bsl_value_count(self):
        bound = self._require_standalone('count')
        return Decimal(len(self._items)) if bound is None else bound()

    _bsl_proc_count = _bsl_value_count

    def get_index(self, index):
        if type(index) is str:
            item = self._names.get(index.casefold())
            if item is None: raise ValueError('standard attribute not supported')
            return item
        if type(index) is not int and (type(index) is not Decimal or not index.is_finite() or index != index.to_integral_value()):
            raise TypeError('standard attribute index requires String or integer Number')
        if index < 0 or index >= len(self._items): raise IndexError('standard attribute index out of bounds')
        return self._items[int(index)]

    def set_index(self, index, value): raise ValueError('metadata is read-only')
    def __iter__(self): return iter(self._items)


def _scalar_description(kind, qualifiers=()):
    from yadinassi.types.type_descriptions import BSLTypeDescription
    from yadinassi.types.type_qualifiers import BSLNumberQualifiers, BSLStringQualifiers, BSLDateQualifiers, BSLAllowedSign, BSLAllowedLength, BSLDateFractions
    if kind == 'string':
        length = qualifiers[0] if qualifiers else 0
        allowed = qualifiers[1] if len(qualifiers) > 1 else 'Variable'
        return BSLTypeDescription('String', None, BSLStringQualifiers(Decimal(length), BSLAllowedLength.FIXED if allowed == 'Fixed' else BSLAllowedLength.VARIABLE))
    if kind == 'number':
        digits, fraction, sign = qualifiers or (0,0,'Any')
        return BSLTypeDescription('Number', BSLNumberQualifiers(Decimal(digits),Decimal(fraction),BSLAllowedSign.NONNEGATIVE if sign == 'Nonnegative' else BSLAllowedSign.ANY))
    if kind == 'datetime':
        part = (qualifiers or ('DateTime',))[0]
        return BSLTypeDescription('Date',None,None,BSLDateQualifiers({'Date':BSLDateFractions.DATE,'Time':BSLDateFractions.TIME,'DateTime':BSLDateFractions.DATE_TIME}[part]))
    if kind == 'boolean': return BSLTypeDescription('Boolean')
    raise ValueError('unsupported metadata field type')


def _field_description(field, root):
    if field.kind == 'enum_ref':
        from .demos.inventory_enum_runtime import binding
        from yadinassi.types.type_descriptions import _reference_description
        return _reference_description(binding(root).value_type(field.target_enum_id))
    if field.kind == 'catalog_ref':
        from yadinassi.types.type_descriptions import _reference_description
        if root is None or root._catalog_managers is None: raise ValueError('metadata type requires runtime binding')
        return _reference_description(root._catalog_managers._manager_by_metadata_uuid(field.target_catalog_id)._value_type)
    return _scalar_description(field.kind, field.qualifiers)


class BSLCatalogMetadata(_NamedMetadataObject):
    def __init__(self, name: str, metadata_uuid=None):
        self._name = name
        self._metadata_uuid = metadata_uuid
        self._root = None
        self._children = {}

    def get_member(self, name: str) -> object:
        key = name.casefold()
        if key in ('hierarchical','иерархический') and type(getattr(self,'_schema',None)) is CatalogSchema:
            return getattr(self._schema,'hierarchy','none')!='none'
        if key in ('имя', 'name'):
            return self._name
        if key in ('synonym','синоним','comment','комментарий'): return ''
        child = _child_collection(self, key)
        if child is not None: return child
        if key in ('полноеимя', 'fullname'):
            return HostFunction(name, self.full_name)
        return super().get_member(name)

    def full_name(self) -> str:
        # The measured English alias also returns the Russian metadata prefix.
        return 'Справочник.' + self._name


class BSLCatalogMetadataCollection(MetadataObjectCollection):
    _family = 'Catalog'
    _item_type = BSLCatalogMetadata
    _reader = 'begin_read'
    _entries = 'catalogs'

    def __init__(self, context, root=None):
        self._context, self._root = context, root
        self._items = None
        self._order_known = False

    def _snapshot(self, *, query_language=False):
        if self._items is None:
            if self._context is None: require_database_context()
            if self._root is not None and self._family != 'Catalog':
                self._root._catalogs._snapshot(query_language=query_language)
            view = None
            try:
                from yadinassi.db.sqlite.sqlite_catalog import SQLiteCatalogBackend
                if query_language and type(self._context) is SQLiteDBContext:
                    backend = self._context.backend
                else:
                    backend = None
                if type(backend) is SQLiteCatalogBackend:
                    if backend._closed: raise BackendError('closed')
                    entries = {'Catalog': backend._schemas, 'Document': backend._document_schemas,
                               'InformationRegister': backend._register_schemas}[self._family]
                    database, generation = backend.database_id, backend.configuration_generation
                else:
                    reader = self._reader
                    if self._family != 'Catalog' and type(self._context) is SQLiteDBContext:
                        capabilities = self._context.backend.capabilities()
                        supported = (capabilities.document_read if self._family == 'Document'
                                     else capabilities.register_read)
                        # Older catalog-only layouts reflect an empty family.
                        if not supported:
                            reader = 'begin_query_read'
                    view = getattr(self._context.backend, reader)()
                    entries = getattr(view,self._entries)()
                    database, generation = view.database_id, view.configuration_generation
                items = {}
                for entry in entries:
                    key = entry.name.casefold()
                    if key in items: raise ValueError('ambiguous metadata name')
                    item = self._item_type(entry.name,str(entry.identity))
                    item._schema, item._root = entry,self._root
                    items[key] = item
                if self._root is not None:
                    self._root._accept_snapshot(database,generation)
            finally:
                if view is not None: view.close()
            self._database_id,self._generation = database,generation
            self._items = items
            if self in _LIVE_METADATA_ORIGINS:
                for key,item in items.items():_live_issue(item,self,('item',key))
                _live_refresh(self,('_items','_database_id','_generation'))
        return self._items

    def _ordered(self):
        items = self._snapshot()
        if len(items) <= 1: return tuple(items.values())
        if self._root is None or type(self._context) is not SQLiteDBContext:
            return super()._ordered()
        # Logical schema-only hosts remain valid for Count/Find/row operations.
        # Only an operation requiring source order loads the source-tree port.
        self._root._ensure_source_info()
        order = self._root._orders.get(self._family)
        keys = tuple(name.casefold() for name in order) if order is not None else ()
        if len(keys) != len(items) or set(keys) != set(items): raise BackendError('schema_changed')
        return tuple(items[key] for key in keys)


class BSLDocumentMetadata(BSLCatalogMetadata):
    def full_name(self):
        return 'Документ.' + self._name


class BSLDocumentMetadataCollection(BSLCatalogMetadataCollection):
    _family, _item_type = 'Document', BSLDocumentMetadata
    _reader, _entries = 'begin_document_read', 'documents'

    def __init__(self, context, catalogs, root=None):
        super().__init__(context,root)
        self._catalogs = catalogs
        self._config_snapshot = None


class BSLInformationRegisterMetadata(BSLCatalogMetadata):
    def get_member(self, name):
        if name.casefold() in ('periodicity','периодичность'): return self._schema.periodicity
        return super().get_member(name)
    def full_name(self):
        return 'РегистрСведений.' + self._name


class BSLInformationRegisterMetadataCollection(BSLDocumentMetadataCollection):
    _family, _item_type = 'InformationRegister', BSLInformationRegisterMetadata
    _reader, _entries = 'begin_register_read', 'registers'


class BSLMetadata(_MetadataObject):
    def __init__(self, context: SQLiteDBContext | None):
        self._catalogs = BSLCatalogMetadataCollection(context,self)
        self._documents = BSLDocumentMetadataCollection(context, self._catalogs,self)
        self._information_registers = BSLInformationRegisterMetadataCollection(context, self._catalogs,self)
        self._common_modules = None
        self._enumerations = None
        self._session_parameters = None
        self._common_templates = None
        self._enum_storage = None
        self._enum_storage_scope = None
        self._catalog_managers = self._document_managers = None
        self._configuration_name = None
        self._identity = None
        self._orders = {}
        _live_issue(self,None,('root',))
        for name in ('_catalogs','_documents','_information_registers'):
            _live_issue(getattr(self,name),self,('field',name))

    def _bind_managers(self, catalogs, documents):
        self._catalog_managers, self._document_managers = catalogs, documents
        if self._catalogs._context is not None:
            _live_refresh(self, ('_catalog_managers', '_document_managers'))

    def _accept_snapshot(self, database, generation, info=None):
        if self._identity is not None and self._identity != (database,generation):
            raise BackendError('schema_changed')
        if info is not None:
            name, orders = info
            self._configuration_name = name
            self._orders = dict(orders)
        self._identity = database,generation
        _live_refresh(self,('_identity','_orders','_configuration_name'))

    def _ensure_source_info(self):
        if self._orders: return
        context = self._catalogs._context
        if context is None: require_database_context()
        if type(context) is not SQLiteDBContext: raise ValueError('configuration source metadata unavailable')
        view = context.backend.begin_read()
        try:
            info = view.metadata_configuration()
            self._accept_snapshot(view.database_id,view.configuration_generation,info)
        finally: view.close()

    def find_by_type(self, kind):
        from yadinassi.db.metadata.enum_types import BSLEnumType
        if type(kind) is BSLEnumType:
            if self._enumerations is None or kind.snapshot is not self._enumerations.metadata:
                raise ValueError("metadata type belongs to another runtime snapshot")
            return next((m for m in self._enumerations.metadata if m._definition.identity == kind.metadata_uuid),None)
        from yadinassi.db.catalog.catalog_types import BSLCatalogType
        from yadinassi.db.document.document_types import BSLDocumentType
        from yadinassi.db.registers.information_registers import BSLInformationRegisterType
        from yadinassi.types.values import BSLType
        if type(kind) is BSLType: return None
        collection = (self._catalogs if type(kind) is BSLCatalogType else
                      self._documents if type(kind) is BSLDocumentType else
                      self._information_registers if type(kind) is BSLInformationRegisterType else None)
        if collection is None: raise TypeError('FindByType requires a supported Type value')
        if kind.snapshot is not collection: raise ValueError('metadata type belongs to another runtime snapshot')
        return next((item for item in collection._snapshot().values() if UUID(item._metadata_uuid) == kind.metadata_uuid), None)

    def find_by_full_name(self, name):
        if type(name) is not str: raise TypeError('FindByFullName requires String')
        if len(name) > 2048: raise ValueError('metadata path resource limit')
        parts = name.split('.')
        if len(parts) < 2 or len(parts) > 6 or len(parts) % 2: return None
        enum_metadata = None if self._enumerations is None else self._enumerations.metadata
        collection = {'enum':enum_metadata,'перечисление':enum_metadata,
                      'catalog':self._catalogs,'справочник':self._catalogs,
                      'document':self._documents,'документ':self._documents,
                      'informationregister':self._information_registers,'регистрсведений':self._information_registers,
                      'commonmodule':self._common_modules,'общиймодуль':self._common_modules,
                      'commontemplate':self._common_templates,'общиймакет':self._common_templates,
                      'sessionparameter':self._session_parameters,'параметрсеанса':self._session_parameters}.get(parts[0].casefold())
        if collection is None: return None
        item = collection.find(parts[1])
        aliases = {'attribute':'attributes','реквизит':'attributes','dimension':'dimensions','измерение':'dimensions',
                   'resource':'resources','ресурс':'resources','tabularsection':'tabularsections','табличнаячасть':'tabularsections'}
        for i in range(2,len(parts),2):
            if item is None: return None
            child = aliases.get(parts[i].casefold())
            if child is None: return None
            collection = _child_collection(item,child)
            if collection is None: return None
            item = collection.find(parts[i+1])
        return item

    def get_method(self, name):
        key = name.casefold()
        if key in ('findbytype','найтипотипу'): return HostFunction(name,self.find_by_type)
        if key in ('findbyfullname','найтипополномуимени'): return HostFunction(name,self.find_by_full_name)
        return super().get_method(name)

    @property
    def _bsl_value_findbytype(self):
        bound = self._require_standalone('findbytype')
        return self.find_by_type if bound is None else bound

    @property
    def _bsl_value_findbyfullname(self):
        bound = self._require_standalone('findbyfullname')
        return self.find_by_full_name if bound is None else bound

    _bsl_proc_findbytype = _bsl_value_findbytype
    _bsl_proc_findbyfullname = _bsl_value_findbyfullname


    def get_member(self, name: str) -> object:
        if name.casefold() in ('name','имя','synonym','синоним','comment','комментарий'):
            if self._configuration_name is None: self._ensure_source_info()
            if self._configuration_name is None: raise ValueError('configuration metadata unavailable')
            return self._configuration_name if name.casefold() in ('name','имя') else ''
        if name.casefold() in ('commontemplates','общиемакеты') and self._common_templates is not None:
            return self._common_templates
        if name.casefold() in ('sessionparameters','параметрысеанса') and self._session_parameters is not None:
            return self._session_parameters
        if name.casefold() in ('commonmodules', 'общиемодули') and self._common_modules is not None:
            return self._common_modules
        if name.casefold() in ('enums', 'перечисления') and self._enumerations is not None:
            return self._enumerations.metadata
        if name.casefold() in ('catalogs', 'справочники'):
            return self._catalogs
        if name.casefold() in ('documents', 'документы'):
            return self._documents
        if name.casefold() in ('informationregisters', 'регистрысведений'):
            return self._information_registers
        return super().get_member(name)


class BSLCommonModuleMetadata(_NamedMetadataObject):
    def __init__(self, definition):
        self._definition = definition
        self._name = definition.name

    def get_member(self, name):
        key = name.casefold()
        d = self._definition
        if key in ('name', 'имя'): return d.name
        if key in ('synonym','синоним','comment','комментарий'): return ''
        if key in ('fullname','полноеимя'): return HostFunction(name,self.full_name)
        if key in ('global', 'глобальный'): return d.global_module
        if key in ('clientmanagedapplication', 'клиентуправляемоеприложение'): return d.client
        if key in ('server', 'сервер'): return d.server
        if key in ('servercall', 'вызовсервера'): return d.server_call
        if key in ('privileged', 'привилегированный'): return False
        return super().get_member(name)


    def full_name(self): return 'ОбщийМодуль.' + self._name


class BSLCommonModuleMetadataCollection(MetadataObjectCollection):
    """The explicit application's immutable registry, not arbitrary reflection."""
    def __init__(self, definitions):
        self._items = {d.name.casefold(): BSLCommonModuleMetadata(d) for d in definitions}


def _child_collection(owner, key):
    if type(owner) is BSLTabularSectionMetadata:
        if key in ('attributes','реквизиты'): return owner._attributes
        return None
    if not any(type(owner) is cls for cls in (BSLCatalogMetadata,BSLDocumentMetadata,BSLInformationRegisterMetadata)):
        return None
    schema = getattr(owner,'_schema',None)
    if schema is None: return None
    family = {'attributes':'attributes','реквизиты':'attributes','tabularsections':'sections','табличныечасти':'sections',
              'dimensions':'dimensions','измерения':'dimensions','resources':'resources','ресурсы':'resources',
              'standardattributes':'standard','стандартныереквизиты':'standard'}.get(key)
    if family is None: return None
    register = type(owner) is BSLInformationRegisterMetadata
    if (family in ('dimensions','resources') and not register) or (family == 'sections' and register): return None
    if family not in owner._children:
        if family == 'sections':
            result = _DeclaredMetadataCollection(tuple(BSLTabularSectionMetadata(owner,s) for s in schema.tabular_sections))
        elif family == 'standard': result = _standard_attributes(owner)
        else:
            fields = getattr(schema,family) if register else schema.fields
            label = {'attributes':'Реквизит','dimensions':'Измерение','resources':'Ресурс'}[family]
            result = _DeclaredMetadataCollection(tuple(BSLAttributeMetadata(owner,f,label) for f in fields))
        owner._children[family] = result
        if owner in _LIVE_METADATA_ORIGINS:
            _live_issue(result,owner,('child',family));_live_refresh(owner,('_children',))
    return owner._children[family]


def _standard_attributes(owner):
    # This is the explicitly admitted record-field subset, not all native
    # standard metadata (recorder/posting/version/owner remain unsupported).
    schema, root = owner._schema, owner._root
    if type(owner) is BSLInformationRegisterMetadata:
        fields = (('Period','Период',_field_description(schema.period_field,root)),) if schema.periodic else ()
        return StandardAttributeDescriptions(fields)
    from yadinassi.types.type_descriptions import _reference_description
    if root is None or root._catalog_managers is None: raise ValueError('metadata type requires runtime binding')
    managers = root._catalog_managers if type(owner) is BSLCatalogMetadata else root._document_managers
    reference = _reference_description(managers.get_index(owner._name)._value_type)
    fields = [('Ref','Ссылка',reference),('DeletionMark','ПометкаУдаления',_scalar_description('boolean'))]
    if type(owner) is BSLCatalogMetadata:
        fields += [('Code','Код',_scalar_description('string',(schema.code_length,'Variable'))),
                   ('Description','Наименование',_scalar_description('string',(schema.description_length,'Variable')))]
        if schema.hierarchy != 'none':
            fields += [('Parent','Родитель',reference),('IsFolder','ЭтоГруппа',_scalar_description('boolean'))]
    else:
        fields += [('Number','Номер',_scalar_description('string',(schema.number_length,'Variable'))),
                   ('Date','Дата',_scalar_description('datetime'))]
    return StandardAttributeDescriptions(tuple(fields))


def is_metadata_collection(value):
    return any(type(value) is cls for cls in (BSLCatalogMetadataCollection,BSLDocumentMetadataCollection,
        BSLInformationRegisterMetadataCollection,BSLCommonModuleMetadataCollection,_DeclaredMetadataCollection,StandardAttributeDescriptions))


def is_metadata_object(value):
    from yadinassi.db.metadata.enumerations import EnumMetadata, EnumValueMetadata
    if type(value) is EnumMetadata or type(value) is EnumValueMetadata: return True
    from .common_templates import CommonTemplateMetadata
    if type(value) is CommonTemplateMetadata:return True
    from yadinassi.application.session_parameters import BSLSessionParameterMetadata
    if type(value) is BSLSessionParameterMetadata: return True
    return is_metadata_collection(value) or any(type(value) is cls for cls in (
        BSLMetadata,BSLCatalogMetadata,BSLDocumentMetadata,BSLInformationRegisterMetadata,
        BSLCommonModuleMetadata,BSLAttributeMetadata,BSLTabularSectionMetadata,StandardAttributeDescription))


def _prepare_query_family(root, view, family):
    """Validate/prime one requested metadata family on an exact owned view."""
    from .demos.inventory_enum_runtime import _EnumScope
    from yadinassi.db.sqlite.sqlite_documents import DocumentView
    if type(root) is not BSLMetadata or type(view) is not DocumentView:
        raise BackendError('unsupported')
    scope = root._enum_storage_scope
    if type(scope) is not _EnumScope:
        raise BackendError('unsupported')
    scope._require_owner()
    scope._require_snapshot(view._view)
    if (view.database_id != view._view.database_id or view.configuration_generation != view._view.configuration_generation):
        raise BackendError('schema_changed')
    identity = view.database_id, view.configuration_generation
    if root._identity is not None and root._identity != identity:
        raise BackendError('schema_changed')
    if family == 'catalog':
        collection, expected, item_type, entries = (
            root._catalogs, BSLCatalogMetadataCollection, BSLCatalogMetadata, view._view.catalogs)
    elif family == 'document':
        collection, expected, item_type, entries = (
            root._documents, BSLDocumentMetadataCollection, BSLDocumentMetadata, view.documents)
    else:
        raise BackendError('unsupported')
    if type(collection) is not expected or collection._context is not scope.context or collection._root is not root:
        raise BackendError('invalid_input')
    entries = entries()
    existing = collection._items
    if existing is not None and ((collection._database_id, collection._generation) != identity
                                  or type(existing) is not dict or len(existing) != len(entries)):
        raise BackendError('schema_changed')
    items, seen = {}, set()
    for entry in entries:
        key = entry.name.casefold()
        if key in seen:
            raise BackendError('integrity')
        seen.add(key)
        if existing is None:
            item = item_type(entry.name, str(entry.identity))
            item._schema, item._root = entry, root
            items[key] = item
        else:
            item = existing.get(key)
            if (type(item) is not item_type or type(item._schema) is not type(entry)
                    or item._schema != entry or item._root is not root
                    or type(item._name) is not str or item._name != entry.name
                    or type(item._metadata_uuid) is not str or item._metadata_uuid != str(entry.identity)):
                raise BackendError('schema_changed')
    # Publish only after completing this family's validation.
    if root._identity is None:
        root._accept_snapshot(*identity)
    if existing is None:
        collection._database_id, collection._generation = identity
        collection._items = items
        if collection in _LIVE_METADATA_ORIGINS:
            for key, item in items.items(): _live_issue(item, collection, ('item', key))
            _live_refresh(collection, ('_items', '_database_id', '_generation'))

# Definition-time ABI for the direct live movement ownership traversal.
_DIRECT_MOVEMENT_PARENT_CLASSES=tuple((cls,cls.__mro__,tuple(vars(cls).items()))
    for cls in dict.fromkeys(base for receiver in (BSLMetadata,BSLDocumentMetadataCollection,BSLDocumentMetadata,) for base in receiver.__mro__))

from yadinassi.db.catalog.catalog_backend import FieldSchema,TabularSectionSchema
from yadinassi.db.document.document_backend import DocumentSchema
from yadinassi.db.registers.register_backend import InformationRegisterSchema
_LIVE_SCHEMA_CLASSES=(FieldSchema,TabularSectionSchema,CatalogSchema,DocumentSchema,InformationRegisterSchema)
from types import FunctionType as _LiveFunctionType
_DIRECT_LIVE_METADATA_CLASSES=tuple((cls,cls.__mro__,tuple(vars(cls).items()))
    for cls in dict.fromkeys(base for value in tuple(globals().values())
        if type(value) is type and value.__module__==__name__ for base in value.__mro__))
_DIRECT_LIVE_METADATA_BINDINGS=tuple((name,value) for name,value in tuple(globals().items())
    if type(value) is type or type(value) is _LiveFunctionType)

_DIRECT_LIVE_METADATA_UUID_ABI=tuple((cls,cls.__mro__,tuple(vars(cls).items())) for cls in UUID.__mro__)

"""Read-only application enum namespace. No SQL, network or source evaluator."""
from decimal import Decimal
from uuid import UUID
from yadinassi.types.values import BSLObject, HostFunction
from .enum_types import BSLEnumType, BSLEnumReference
from yadinassi.configuration.metadata import _MetadataObject, _DeclaredMetadataCollection


_MANAGER_METHODS = frozenset((
    'count', 'количество', 'get', 'получить', 'indexof', 'индекс',
    'emptyref', 'пустаяссылка', 'metadata', 'метаданные',
))


class EnumValueMetadata(_MetadataObject):
    def __init__(self, definition, owner):
        self._definition=definition;self._owner=owner;self._name=definition.name

    def get_member(self,name):
        key=name.casefold()
        if key in ('name','имя'): return self._name
        if key in ('comment','комментарий'): return self._definition.comment
        return super().get_member(name)


class EnumMetadata(_MetadataObject):
    def __init__(self,definition):
        self._definition=definition;self._name=definition.name
        self._values=_DeclaredMetadataCollection(tuple(EnumValueMetadata(v,self) for v in definition.values))

    def get_member(self,name):
        key=name.casefold()
        if key in ('name','имя'): return self._name
        if key in ('comment','комментарий'): return self._definition.comment
        if key in ('enumvalues','значенияперечисления'): return self._values
        if key in ('fullname','полноеимя'): return HostFunction(name,lambda:'Перечисление.'+self._name)
        return super().get_member(name)


class BSLEnumManager(BSLObject):
    def __init__(self,metadata,snapshot):
        self._metadata=metadata;definition=metadata._definition
        self._value_type=BSLEnumType(definition.identity,definition.name,snapshot)
        self._manager_type=BSLEnumType(definition.identity,definition.name,snapshot,'manager')
        self._values=tuple(BSLEnumReference(self._value_type,v.identity,metadata,
            None if any(lang.casefold()=='ru' for lang,_ in v.synonyms) else v.name) for v in definition.values)
        self._named={v.name.casefold():r for v,r in zip(definition.values,self._values)}
        self._empty=BSLEnumReference(self._value_type,UUID(int=0),metadata)

    def __str__(self): return 'ПеречислениеМенеджер.'+self._metadata._name

    def count(self): return Decimal(len(self._values))

    def get(self,index):
        if type(index) is int:index=Decimal(index)
        if type(index) is not Decimal or not index.is_finite() or index!=index.to_integral_value():
            raise TypeError('enumeration index requires integer Number')
        if index<0 or index>=len(self._values): raise IndexError('enumeration index out of bounds')
        return self._values[int(index)]

    def index_of(self,value):
        if type(value) is not BSLEnumReference or value.value_type!=self._value_type:
            raise TypeError('enumeration reference belongs to another type or application')
        return Decimal(next((i for i,v in enumerate(self._values) if v==value),-1))

    def get_member(self,name):
        key=name.casefold()
        if key in self._named: return self._named[key]
        return super().get_member(name)

    def __getitem__(self, name):
        key = name.casefold()
        if key in self._named:
            return self._named[key]
        if key in _MANAGER_METHODS:
            from yadinassi.execution.codegen.direct_boundaries import SOURCE_FRAME
            frame = SOURCE_FRAME.get()
            if frame is not None:
                from yadinassi.execution.direct.source import python_direct_source_enums as enums
                return enums.get(frame, self, name)
        return super().get_member(name)

    def _bsl_value_count(self):
        from yadinassi.execution.direct.python_direct_transactions import require_enum_manager
        require_enum_manager(self)
        return self.count()

    _bsl_proc_count = _bsl_value_count

    def _bsl_value_get(self, index):
        from yadinassi.execution.direct.python_direct_transactions import require_enum_manager
        require_enum_manager(self)
        return self.get(index)

    _bsl_proc_get = _bsl_value_get

    def _bsl_value_indexof(self, value):
        from yadinassi.execution.direct.python_direct_transactions import require_enum_manager
        require_enum_manager(self)
        return self.index_of(value)

    _bsl_proc_indexof = _bsl_value_indexof


    def _bsl_value_emptyref(self):
        from yadinassi.execution.direct.python_direct_transactions import require_enum_manager
        require_enum_manager(self)
        return self._empty

    _bsl_proc_emptyref = _bsl_value_emptyref

    def _bsl_value_metadata(self):
        from yadinassi.execution.direct.python_direct_transactions import require_enum_manager
        require_enum_manager(self)
        return self._metadata

    _bsl_proc_metadata = _bsl_value_metadata

    def get_method(self,name):
        fn={'count':self.count,'количество':self.count,'get':self.get,'получить':self.get,
            'indexof':self.index_of,'индекс':self.index_of,'emptyref':lambda:self._empty,
            'пустаяссылка':lambda:self._empty,'metadata':lambda:self._metadata,
            'метаданные':lambda:self._metadata}.get(name.casefold())
        return HostFunction(name,fn) if fn is not None else super().get_method(name)

    def get_index(self,index):
        if type(index) is str:
            if index.casefold() not in self._named: raise ValueError('enumeration value not found')
            return self._named[index.casefold()]
        return self.get(index)

    def set_index(self,index,value): raise ValueError('enumeration values are read-only')

    def __iter__(self): return iter(self._values)


class BSLEnumerations(BSLObject):
    def __init__(self,definitions, *, unsupported=None):
        self._unsupported = dict(unsupported or {})
        self.metadata=_DeclaredMetadataCollection(tuple(EnumMetadata(d) for d in definitions))
        self._managers={m._name.casefold():BSLEnumManager(m,self.metadata) for m in self.metadata}

    def get_member(self,name):
        if name.casefold() in self._unsupported:
            raise ValueError('unsupported source enumeration ' + name + ': ' + self._unsupported[name.casefold()])
        value=self._managers.get(name.casefold())
        return super().get_member(name) if value is None else value

    def get_index(self,name):
        if type(name) is not str: raise TypeError('enumeration name requires String')
        return self.get_member(name)

    __getitem__ = get_index

    def set_index(self,name,value): raise ValueError('enumerations are read-only')

    def _owns_manager(self, value):
        return (type(value) is BSLEnumManager
                and value._value_type.snapshot is self.metadata
                and self._managers.get(value._value_type.name.casefold()) is value)

    def resolve_type(self,name):
        if type(name) is not str: return None
        prefix,sep,item=name.partition('.')
        family={'enumref':'ref','перечислениессылка':'ref','enummanager':'manager',
                'перечислениеменеджер':'manager'}.get(prefix.casefold())
        if not sep or family is None: return None
        manager=self.get_index(item)
        return manager._value_type if family=='ref' else manager._manager_type


# Definition-time method identities for the optional exact source enum bridge.
_DIRECT_ENUM_ABI=tuple((cls,tuple((name,getattr(cls,name)) for name in (
    'get_member','get_method','get_index','set_member','set_index','__iter__',
    'count','get','index_of','find','contains','is_empty','_snapshot','_ordered','__eq__')
    if hasattr(cls,name))) for cls in (
    BSLEnumerations,BSLEnumManager,BSLEnumReference,BSLEnumType,EnumMetadata,EnumValueMetadata,
    _DeclaredMetadataCollection))

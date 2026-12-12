"""Direct Structure storage for the isolated translator, not a VM wrapper.

Only spelling/value and composition version are retained. Static dot access can
use already-folded keys; dynamic key operations validate only their own key.
"""
from decimal import Decimal

from .direct_boundaries import BoundaryViolation
from yadinassi.types.values import Reference
from yadinassi.types.direct_method_names import DirectMethodNames
from yadinassi.text.strings import _WHITESPACE
from yadinassi.collections.structures import BSLKeyAndValue, _DIRECT_FIXED_STRUCTURE_SNAPSHOT

_FIXED_STRUCTURE, _FIXED_STORAGE = _DIRECT_FIXED_STRUCTURE_SNAPSHOT
_MISSING_ENTRY = object()

class _DirectStructure(dict, DirectMethodNames):
    __slots__ = ('_version',)
    def __init__(self, keys='', *values):
        dict.__init__(self)
        self._version = 0
        if type(keys) is _FIXED_STRUCTURE:
            if values:raise TypeError('Копирование структуры ожидает один аргумент')
            # Read only exact canonical storage without invoking receiver hooks.
            # Validate names/container shape, never the shared payload values.
            state=_FIXED_STORAGE.__get__(keys, _FIXED_STRUCTURE)
            items=dict.get(state, '_items')
            if type(items) is not dict:raise TypeError('Некорректная фиксированная структура')
            for key,entry in dict.items(items):
                if (type(key) is not str or type(entry) is not tuple or len(entry)!=2
                        or type(entry[0]) is not str or structure_key(entry[0])!=key):
                    raise TypeError('Некорректная фиксированная структура')
            dict.update(self,items)
            return
        if type(keys) is not str:
            raise TypeError('Список свойств структуры должен быть строкой')
        if not keys:
            return
        names = (part.strip(_WHITESPACE) for part in keys.split(','))
        count = len(values)
        for index, name in enumerate(filter(None, names)):
            dict.__setitem__(self, structure_key(name), (name, values[index] if index < count else None))
        # The result is still private: only its final key set contributes to the
        # initial composition version. Duplicate names replace the spelling/value.
        self._version = len(self)

    def __getitem__(self, name):
        entry = dict.get(self, structure_key(name), _MISSING_ENTRY)
        if entry is _MISSING_ENTRY:
            raise ValueError('Свойство структуры не найдено: ' + name)
        return entry[1]

    def __setitem__(self, name, value):
        key = structure_key(name)
        entry = dict.get(self, key, _MISSING_ENTRY)
        if entry is _MISSING_ENTRY:
            raise ValueError('Свойство структуры не найдено: ' + name)
        dict.__setitem__(self, key, (entry[0], value))
    def __delitem__(self,name):return structure_delete(self,name)
    def __contains__(self,name):return dict.__contains__(self,structure_key(name))
    def get(self,name,default=None):
        entry = dict.get(self, structure_key(name), _MISSING_ENTRY)
        return default if entry is _MISSING_ENTRY else entry[1]
    def items(self):return structure_items(self)
    def __iter__(self):return (BSLKeyAndValue(*pair) for pair in structure_items(self))
    def __eq__(self,other):return self is other
    def __ne__(self,other):return self is not other
    def insert(self,name,value=None):return structure_insert(self,name,value)
    def clear(self):return structure_clear(self)
    def property(self,name,output=None):return structure_property(self,name,output)
    _bsl_proc_insert = insert
    _bsl_proc_delete = __delitem__
    _bsl_proc_clear = clear
    _bsl_proc_count = _bsl_value_count = dict.__len__
    _bsl_proc_property = _bsl_value_property = property



def structure_key(name):
    if type(name) is not str:
        raise TypeError('Имя свойства структуры должно быть строкой')
    letters_and_digits = name.replace('_', '')
    if (not name or not (name[0].isalpha() or name[0] == '_')
            or (letters_and_digits and not letters_and_digits.isalnum())):
        raise ValueError('Недопустимое имя свойства структуры: '+name)
    return name.casefold()


new_structure = _DirectStructure


def structure_get_known(value, key, spelling):
    entry = dict.get(value, key, _MISSING_ENTRY)
    if entry is _MISSING_ENTRY:raise ValueError('Свойство структуры не найдено: '+spelling)
    return entry[1]


structure_get = _DirectStructure.__getitem__
structure_set = _DirectStructure.__setitem__


def structure_set_known(value,key,spelling,new_value):
    entry = dict.get(value, key, _MISSING_ENTRY)
    if entry is _MISSING_ENTRY:raise ValueError('Свойство структуры не найдено: '+spelling)
    dict.__setitem__(value,key,(entry[0],new_value))


def structure_insert(value,name,new_value=None):
    key=structure_key(name)
    if not dict.__contains__(value,key):value._version+=1
    dict.__setitem__(value,key,(name,new_value))


def structure_delete(value,name):
    key=structure_key(name)
    if dict.__contains__(value,key):
        dict.__delitem__(value,key);value._version+=1


def structure_clear(value):
    if value:dict.clear(value);value._version+=1


def structure_property(value,name,output=None):
    key=structure_key(name.strip(' ') if type(name) is str else name)
    entry = dict.get(value, key, _MISSING_ENTRY)
    found = entry is not _MISSING_ENTRY
    if output is not None:output.set(entry[1] if found else None)
    return found


def structure_items(value):
    """Yield original spelling/live values; reject composition changes only."""
    version=value._version;keys=iter(dict.keys(value))
    while True:
        if value._version!=version:
            raise ValueError('Изменение состава структуры во время обхода пока не поддерживается')
        try:key=next(keys)
        except StopIteration:return
        yield dict.__getitem__(value,key)

"""Native storage for mutable Arrays, with their BSL bracket protocol.

Explicit Get/Set retain their own 1C coercion rules; syntax brackets use the
collection's bracket protocol. Python-facing slices are not BSL syntax.
"""
from decimal import Decimal
from yadinassi.types.direct_method_names import DirectMethodNames
from yadinassi.types.array_index import array_delete_offset, array_offset


class PlainArray(list, DirectMethodNames):
    __slots__=()

    def __init__(self, iterable=(), *, _dimensions=None, _max_slots=None, _max_dimensions=None):
        if _dimensions is None:
            list.__init__(self, iterable)
        else:
            from yadinassi.execution.codegen.direct_resources import array_contents
            list.__init__(self, array_contents(_dimensions, max_slots=_max_slots,
                                               max_dimensions=_max_dimensions))

    @property
    def items(self):
        """The live storage view used by Python callers of BSLArray."""
        return self

    def __getitem__(self, index):
        if type(index) is slice:
            return list.__getitem__(self, index)
        if type(index) is not int or index < 0:
            index = array_offset(self, index)
        try:
            return list.__getitem__(self, index)
        except IndexError:
            raise IndexError(f'Индекс массива вне границ: {index}') from None

    def __setitem__(self, index, value):
        if type(index) is slice:
            list.__setitem__(self, index, value)
            return
        if type(index) is not int or index < 0:
            index = array_offset(self, index)
        try:
            list.__setitem__(self, index, value)
        except IndexError:
            raise IndexError(f'Индекс массива вне границ: {index}') from None

    def get(self,index):
        if type(index) is not int or index < 0:
            index = array_offset(self,index,method=True)
        try:
            return list.__getitem__(self,index)
        except IndexError:
            raise IndexError(f'Индекс массива вне границ: {index}') from None

    def set(self,index,value):
        if type(index) is not int or index < 0:
            index = array_offset(self,index,method=True)
        try:
            list.__setitem__(self,index,value)
        except IndexError:
            raise IndexError(f'Индекс массива вне границ: {index}') from None
    def __eq__(self,other):return self is other
    def __ne__(self,other):return self is not other
    add=list.append

    def _bsl_proc_add(self,value=None):
        list.append(self,value)

    _bsl_proc_add_args = _bsl_proc_add

    def _bsl_proc_ubound(self):
        return len(self) - 1

    def _bsl_proc_insert(self,index,value=None):
        from yadinassi.execution.codegen.direct_resources import bounded_insert
        return bounded_insert(self,index,value)

    def _bsl_proc_delete(self,index):
        del self[array_delete_offset(self, index)]

    def _bsl_proc_find(self,value):
        if type(value) in (int,Decimal):
            for index,item in enumerate(list.__iter__(self)):
                if type(item) in (int,Decimal) and item==value:
                    return index
            return None
        from yadinassi.execution.codegen.direct_scalar_semantics import typed_find
        return typed_find(self,value)

    _bsl_proc_count = _bsl_value_count = list.__len__
    _bsl_proc_clear = list.clear
    _bsl_proc_get = _bsl_value_get = get
    _bsl_proc_set = set
    _bsl_value_ubound = _bsl_proc_ubound
    _bsl_value_find = _bsl_proc_find


_DIRECT_PLAIN_ARRAY_TYPE = PlainArray


# Capture only explicit array method values; ordinary calls remain direct.
_GET, _SET, _FIND = PlainArray.get, PlainArray.set, PlainArray._bsl_value_find
_METHODS = {
    'get': _GET, 'получить': _GET,
    'set': _SET, 'установить': _SET,
    'find': _FIND, 'найти': _FIND,
}


def capture_array_method(_context, value, spelling):
    from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation

    from types import MethodType
    from yadinassi.types.values import HostFunction
    from .python_direct_captured_values import register

    key = spelling.casefold()
    if key in ('count', 'количество'):
        def count():
            return list.__len__(value)
        return register(HostFunction(spelling, count))
    method = _METHODS.get(key)
    if method is None:
        raise BoundaryViolation('direct property receiver is not integrated')
    return register(HostFunction(spelling, MethodType(method, value), returns_value=method is not _SET))


def bind_array_method(context, value, *, require_value, omitted):
    from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
    from yadinassi.execution.codegen.direct_collections import _host_omission_error
    from .python_direct_captured_values import resolve

    if omitted:
        _host_omission_error()
    method = value.function.__func__
    bound = resolve(context, value, require_value=require_value) if (
        method is _GET or method is _SET or method is _FIND) else None
    if bound is None:
        raise BoundaryViolation('array method was not captured by the interpreter')
    return bound

# Native operations used when an exported Array crosses a module boundary.
_EXPORTED_ARRAY_METHODS = {
    'count': (PlainArray._bsl_value_count, 0, 0, True),
    'ubound': (PlainArray._bsl_value_ubound, 0, 0, True),
    'get': (PlainArray._bsl_value_get, 1, 1, True),
    'find': (PlainArray._bsl_value_find, 1, 1, True),
    'add': (PlainArray._bsl_proc_add, 0, 1, False),
    'clear': (PlainArray._bsl_proc_clear, 0, 0, False),
    'insert': (PlainArray._bsl_proc_insert, 1, 2, False),
    'delete': (PlainArray._bsl_proc_delete, 1, 1, False),
    'set': (PlainArray._bsl_proc_set, 2, 2, False),
}


def bind_exported_array(value, spelling, *, require_value, argument_count):
    from yadinassi.execution.codegen.rules.direct_object_lowering import _ALIASES

    operation = spelling.casefold()
    entry = _EXPORTED_ARRAY_METHODS.get(_ALIASES.get(operation, operation))
    if entry is None:
        raise ValueError('Метод объекта не обнаружен: ' + spelling)
    method, minimum, maximum, returns_value = entry
    if require_value and not returns_value:
        raise TypeError('Процедура не возвращает значение: ' + spelling)
    if argument_count is not None and not minimum <= argument_count <= maximum:
        raise TypeError('Неверное количество аргументов: ' + spelling)
    return method.__get__(value, PlainArray), returns_value


def bind_source_array(boundary, value, spelling, *, require_value, allow_references, argument_count):
    from yadinassi.types.values import HostFunction

    method, returns_value = bind_exported_array(value, spelling, require_value=require_value,
                                                argument_count=argument_count)
    return boundary.resolve_callable(
        HostFunction(spelling, method, returns_value=returns_value),
        require_value=require_value, allow_references=allow_references)

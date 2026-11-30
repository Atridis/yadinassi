"""Native storage for mutable Arrays; the emitter supplies BSL brackets.

Inherited Python list subscripting is intentionally different from BSL
brackets. The public BSL Get/Set operations normalize the index themselves.
"""
from decimal import Decimal
from yadinassi.types.direct_method_names import DirectMethodNames
from yadinassi.types.array_index import array_delete_offset, array_offset


class PlainArray(list, DirectMethodNames):
    __slots__=()

    @property
    def items(self):
        """The live storage view used by Python callers of BSLArray."""
        return self

    def get(self,index):
        return list.__getitem__(self,array_offset(self,index,method=True))
    def set(self,index,value):
        list.__setitem__(self,array_offset(self,index,method=True),value)
    def __eq__(self,other):return self is other
    def __ne__(self,other):return self is not other
    add=list.append

    def _bsl_proc_add(self,value=None):
        self.append(value)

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

    method = _METHODS.get(spelling.casefold())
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

"""Canonical fixed snapshots of direct arrays/structures/maps; no VM dispatch."""
from yadinassi.collections.maps import BSLMap, BSLFixedMap, _key as map_key
from yadinassi.types.values import BSLFixedArray, HostFunction
from yadinassi.collections.structures import BSLStructure, BSLFixedStructure, BSLKeyAndValue
from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation

from .python_direct_plain_map import PlainMap, PlainFixedMap
from .python_direct_numbers import public_number

FACTORIES=(BSLFixedArray,BSLFixedStructure,BSLFixedMap)

def freeze_map(source):
    if type(source) is PlainMap:
        return PlainFixedMap(source)
    from yadinassi.execution.codegen.direct_collections import _TypedMap
    if type(source) is _TypedMap:
        view = BSLMap()
        for key, value in dict.values(source):
            token = map_key(key)
            if token in view._items:
                raise ValueError("FixedMap: distinct direct keys collide under canonical key semantics")
            view._items[token] = key, value
        return BSLFixedMap(view)
    if type(source) is not BSLMap:
        raise TypeError("ФиксированноеСоответствие ожидает соответствие")
    return BSLFixedMap(source)


freeze_structure = BSLFixedStructure

def freeze_array(source):
    return BSLFixedArray(source, _direct=True)


SINGLE_ARGUMENT_CONSTRUCTORS = {
    BSLFixedArray: freeze_array,
    BSLFixedStructure: freeze_structure,
    BSLFixedMap: freeze_map,
}


def construct(factory, arguments):
    if len(arguments) == 1 and factory in SINGLE_ARGUMENT_CONSTRUCTORS:
        return SINGLE_ARGUMENT_CONSTRUCTORS[factory](arguments[0])
    return factory(*arguments)


def construct_source(factory, arguments):
    if factory is BSLFixedMap and len(arguments) == 1 and type(arguments[0]) is PlainMap:
        # Source session/reuse already accepts the canonical fixed snapshot.
        # Text/Undefined keys have the same identity in both map families.
        # Keep native lookup on maps with numeric/boolean aliasing or
        # other plain-only key types instead of silently retagging them.
        view = BSLMap()
        for key, value in dict.items(arguments[0]):
            kind = type(key)
            if kind is not str and key is not None:
                return construct(factory, arguments)
            view._items[(kind, key)] = key, public_number(value)
        return BSLFixedMap(view)
    return construct(factory, arguments)

def owns(value):return type(value) in (BSLFixedArray,BSLFixedStructure,BSLFixedMap,BSLKeyAndValue,PlainFixedMap)

def get(boundary,value,name):
    if boundary._verify_context:boundary._check()
    try:return value.get_member(name)
    finally:
        if boundary._verify_context:boundary._check()

def resolve(boundary,value,name,*,require_value=False,allow_references=False):
    if boundary._verify_context:boundary._check()
    if name=='__getitem__':
        function=value.get if type(value) in (BSLFixedStructure,BSLFixedArray) else value.get_index
    elif name=='__setitem__':
        def function(*args):
            if type(value) is PlainFixedMap:
                raise ValueError('Элементы фиксированного соответствия недоступны для записи')
            raise ValueError('Фиксированная коллекция недоступна для записи')
    elif name=='__iter__':
        if type(value) not in (BSLFixedArray,BSLFixedStructure,BSLFixedMap,PlainFixedMap):raise BoundaryViolation('fixed entry is not iterable')
        function=lambda:iter(value)
    else:
        method=value.get_method(name)
        return boundary.resolve_callable(method,require_value=require_value,allow_references=allow_references)
    return boundary.resolve_callable(HostFunction(name,function),require_value=require_value,allow_references=allow_references)

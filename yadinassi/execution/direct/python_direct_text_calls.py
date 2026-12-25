"""Present compiler-native BSL values using BSL rather than Python names."""
from yadinassi.application.direct_callbacks import CallbackDescription
from yadinassi.execution.codegen.direct_collections import _DIRECT_MAP_ENTRY_TYPE, _TypedMap
from yadinassi.execution.codegen.direct_structure import _DirectStructure
from yadinassi.collections.maps import BSLMap, BSLFixedMap
from yadinassi.collections.structures import BSLStructure, BSLFixedStructure
from yadinassi.types.values import BSLArray, BSLFixedArray, _DIRECT_TO_STRING_ABI
from .python_direct_fixed import PlainFixedMap
from .python_direct_plain_array import PlainArray
from .python_direct_plain_map import PlainMap


# Native checkpoint internal.*.present establishes the labels for ordinary
# and fixed collections. Both compiler-native and decoded containers represent
# the same BSL type; their contents are not part of the presentation.
_COLLECTION_PRESENTATIONS = {
    id(kind): label
    for label, kinds in (
        ('Массив', (list, PlainArray, BSLArray)),
        ('Структура', (_DirectStructure, BSLStructure)),
        ('Соответствие', (PlainMap, _TypedMap, BSLMap)),
        ('ФиксированныйМассив', (BSLFixedArray,)),
        ('ФиксированнаяСтруктура', (BSLFixedStructure,)),
        ('ФиксированноеСоответствие', (PlainFixedMap, BSLFixedMap)),
    )
    for kind in kinds
}


def native_presentation(value):
    kind = type(value)
    collection = _COLLECTION_PRESENTATIONS.get(id(kind))
    if collection is not None:
        return collection
    if kind is _DIRECT_MAP_ENTRY_TYPE:
        return 'КлючИЗначение'
    if kind is CallbackDescription:
        return 'ОписаниеОповещения'
    return None


def string(value):
    native = native_presentation(value)
    return _DIRECT_TO_STRING_ABI(value) if native is None else native


def implementation(function):
    return string if function is _DIRECT_TO_STRING_ABI else function

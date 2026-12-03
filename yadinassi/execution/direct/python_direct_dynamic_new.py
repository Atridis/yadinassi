"""Finite dynamic construction, after both operand expressions run."""
from yadinassi.types.values import (BSLType, _DIRECT_COLLECTION_CLASS_ABI,
                     _DIRECT_DYNAMIC_TYPE_NAMES)
from yadinassi.collections.structures import _DIRECT_COLLECTION_CLASS_ABI as _STRUCTURE_ABI
from yadinassi.collections.maps import _DIRECT_COLLECTION_CLASS_ABI as _MAP_ABI
from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
from .python_direct_plain_array import PlainArray

BSLArray=_DIRECT_COLLECTION_CLASS_ABI[2][0]
HostFunction=_DIRECT_COLLECTION_CLASS_ABI[3][0]
BSLStructure=_STRUCTURE_ABI[1][0]
BSLMap=_MAP_ABI[1][0]

_MAX_ARGUMENTS=1024
_NATIVE={'array':BSLArray,'массив':BSLArray,
         'structure':BSLStructure,'структура':BSLStructure,
         'map':BSLMap,'соответствие':BSLMap}


def _arguments(parameters):
    # No arbitrary iterable expansion, deep copying, or BSLFixedArray expansion.
    if type(parameters) is BSLArray:
        for cls,mro,fields in _DIRECT_COLLECTION_CLASS_ABI:
            current=vars(cls)
            slots=current.get('__slotnames__')
            if type(slots) is not list or slots:
                raise BoundaryViolation('dynamic constructor argument array slot cache changed')
            if cls.__mro__ is not mro or len(current)!=len(fields) or any(current.get(k) is not v for k,v in fields):
                raise BoundaryViolation('dynamic constructor argument array hooks changed')
        parameters=object.__getattribute__(parameters,'items')
        if type(parameters) is not list:raise BoundaryViolation('dynamic constructor argument array storage changed')
    if type(parameters) is list or type(parameters) is PlainArray:
        if list.__len__(parameters)>_MAX_ARGUMENTS:raise ValueError('Новый: превышен предел аргументов Yadinassi (1024)')
        return tuple(list.__iter__(parameters))
    return ()


def construct(context,target,parameters=None):
    # The compiler evaluates target and parameters left-to-right before entry.
    if context._verify_context:context._check()
    from yadinassi.runtime import Interpreter
    vm=context.vm
    if type(vm) is not Interpreter or vm._configuration_runtime is not None:
        # The only source dynamic type currently admitted is the same closed
        # descriptor constructor used by static New TypeDescription.
        from .python_direct_source import SourceBoundary
        if (type(context) is SourceBoundary and not vm.allow_extensions
                and (target is BSLType.TYPE_DESCRIPTION or type(target) is str
                     and target.casefold() in ('typedescription','описаниетипов'))):
            kind=type(parameters)
            if parameters is not None and kind is not list and kind is not PlainArray and kind is not BSLArray:
                raise TypeError('Новый: ожидается массив аргументов')
            arguments=_arguments(parameters)
            bound=context.resolve_service('new:typedescription',argument_count=len(arguments))
            return bound(*arguments)
        raise BoundaryViolation('dynamic construction requires a standalone direct boundary')
    if type(target) is str:name=target
    else:
        name=next((name for member,name in _DIRECT_DYNAMIC_TYPE_NAMES if target is member),None)
        if name is None:raise TypeError('Новый: ожидается имя типа или значение Тип')
    key=name.casefold()
    from .python_direct_services import ORDINARY_CONSTRUCTORS
    from .python_direct_value_tree import CONSTRUCTOR_NAMES as TREE_NAMES
    from yadinassi.db.query.queries import QUERY_CONSTRUCTOR_NAMES
    if (key not in _NATIVE and key not in ORDINARY_CONSTRUCTORS and key not in TREE_NAMES
            and key not in QUERY_CONSTRUCTOR_NAMES and key not in ('uuid','уникальныйидентификатор')):
        # Opted-in factories use the same resolver as static New. Merely
        # placing a callable in the host namespace is not a registration.
        factory = vm.types.get(key) if vm.allow_extensions and type(target) is str else None
        if type(factory) is not HostFunction or getattr(factory, '_python_extension_factory', False) is not True:
            raise ValueError('Тип не определен или не имеет direct конструктора: '+name)
    arguments=_arguments(parameters)
    expected=_NATIVE.get(key)
    if expected is not None:
        factory=vm.types.get(key)
        if type(factory) is not HostFunction or factory.function is not expected:
            raise BoundaryViolation('dynamic native constructor requires canonical registration: '+key)
        try:
            if expected is BSLArray:
                from yadinassi.execution.codegen.direct_resources import bounded_array
                return bounded_array(*arguments)
            if expected is BSLStructure:
                from yadinassi.execution.codegen.direct_structure import new_structure
                return new_structure(*arguments)
            from .python_direct_plain_map import plain_map
            # The exact FixedMap copy path never expands arbitrary iterables.
            return plain_map(*arguments)
        finally:
            if context._verify_context:context._check()
    # Preserve finite canonical factories and their current boundary/resource checks.
    bound=context.resolve_service('new:'+key)
    try:return bound(*arguments)
    finally:
        if context._verify_context:context._check()

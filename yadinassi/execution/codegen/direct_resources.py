"""Narrow allocation limits for direct native lists, not VM execution wrappers.

At protected boundaries the units match values.BSLArray: slots plus non-root
nested arrays for construction, and the existing Insert growth budget. A bare
script can allocate ordinary arrays beyond that budget. Compare Decimal sizes
before int conversion so unrepresentable sizes cannot materialize enormous ints.
"""
from decimal import Decimal
from sys import maxsize
from yadinassi.types import values
from yadinassi.execution.direct.python_direct_plain_array import PlainArray
from .native_targets import current_resource_boundary


def array_widths(dimensions=(), *, max_slots=None, max_dimensions=None):
    sizes=tuple(dimensions) or (Decimal(0),)
    limit=values._MAX_ARRAY_CONSTRUCTION if max_slots is None else max_slots
    dimension_limit=values._MAX_ARRAY_DIMENSIONS if max_dimensions is None else max_dimensions
    if len(sizes)>dimension_limit and (max_dimensions is not None or not _trusted_local_allocation()):
        raise ValueError('Массив: превышен предел измерений Yadinassi (64)')
    # Validate all dimensions before any allocation or integer materialization.
    for size in sizes:
        kind=type(size)
        if kind is Decimal:
            if not size.is_finite() or size!=size.to_integral_value():raise ValueError('Ожидается целое число')
        elif kind is not int:raise TypeError('Ожидается число')
        if size<0:raise ValueError('Размер массива не может быть отрицательным')
        if len(sizes)>1 and size==0:raise ValueError('Размеры многомерного массива должны быть положительными')
    widths=[];parents=1;cost=0
    for depth,size in enumerate(sizes):
        if depth:cost+=parents
        remaining=limit-cost
        if remaining<0 or size>remaining//parents:
            # Exceeding a host quota is the only point at which allocation
            # needs to distinguish a bare script from a protected boundary.
            if max_slots is not None or (limit != maxsize and not _trusted_local_allocation()):
                raise ValueError('Массив: превышен предел ресурсов Yadinassi (1000000 элементов и вложенных массивов)')
            limit=maxsize
            if size>(limit-cost)//parents:
                raise ValueError('Размер массива вне диапазона Python')
        width=int(size) if parents else 0
        widths.append(width);parents*=width;cost+=parents
    return tuple(widths)


def _trusted_local_allocation():
    boundary = current_resource_boundary()
    if boundary is None or getattr(boundary, '_verify_dynamic_context', True):
        return False
    # Dynamic text is an explicit boundary even in the bare interpreter.
    return not ((getattr(boundary, '_execute_depth', None) or (0,))[0]
                or (getattr(boundary, '_eval_depth', None) or (0,))[0])


def bounded_array(*dimensions, max_slots=None, max_dimensions=None):
    return PlainArray(_dimensions=dimensions, _max_slots=max_slots, _max_dimensions=max_dimensions)


def array_contents(dimensions, *, max_slots=None, max_dimensions=None):
    if not dimensions:
        slots=values._MAX_ARRAY_CONSTRUCTION if max_slots is None else max_slots
        dims=values._MAX_ARRAY_DIMENSIONS if max_dimensions is None else max_dimensions
        if slots<0 or dims<1:raise ValueError('Массив: превышен предел ресурсов Yadinassi')
        return ()
    if len(dimensions)==1 and type(dimensions[0]) is values.BSLFixedArray:
        return _copy_fixed_array(dimensions[0],max_slots,max_dimensions)
    widths=array_widths(dimensions,max_slots=max_slots,max_dimensions=max_dimensions)

    root = [None] * widths[0]
    if len(widths) == 1:
        return root
    pending = [(root, enumerate(root), 1)]
    while pending:
        parent, slots, depth = pending[-1]
        slot = next(slots, None)
        if slot is None:
            pending.pop()
            continue
        index, _ = slot
        child = PlainArray([None] * widths[depth])
        list.__setitem__(parent, index, child)
        if depth + 1 < len(widths):
            pending.append((child, enumerate(list.__iter__(child)), depth + 1))
    return root


def bounded_insert(array,index,value=None,*,max_growth=None):
    if type(array) is not list and type(array) is not PlainArray:raise TypeError('Ожидается массив')
    if type(index) is Decimal:
        if not index.is_finite() or index!=index.to_integral_value():raise ValueError('Ожидается целое число')
    elif type(index) is not int:raise TypeError('Ожидается число')
    if index<0:raise IndexError('Индекс массива вне границ')
    length=list.__len__(array)
    if index<length:
        list.insert(array,int(index),value)
        return
    limit=values._MAX_INSERT_GROWTH if max_growth is None else max_growth
    if index>=length+limit and (max_growth is not None or not _trusted_local_allocation()):
        raise ValueError('Вставить: превышен предел роста массива Yadinassi (1000000 элементов)')
    if index >= maxsize:
        raise ValueError('Индекс вставки вне диапазона Python')
    # Prepare the full tail before publishing any mutation, as the VM does.
    tail=[None]*(int(index)-length);tail.append(value);list.extend(array,tail)


def _copy_fixed_array(source,max_slots,max_dimensions):
    """Preflight exact fixed snapshots before allocating native mutable arrays."""
    limit=values._MAX_ARRAY_CONSTRUCTION if max_slots is None else max_slots
    depth_limit=values._MAX_ARRAY_DIMENSIONS if max_dimensions is None else max_dimensions
    active=set()
    cost=0

    def children(array, depth):
        nonlocal cost, limit
        if depth>depth_limit and (max_dimensions is not None or not _trusted_local_allocation()):
            raise ValueError('Массив: превышен предел измерений Yadinassi')
        items=object.__getattribute__(array,'items')
        if type(items) is not tuple:raise TypeError('Некорректный фиксированный массив')
        identity=id(array)
        if identity in active:raise ValueError('Циклический фиксированный массив не поддерживается')
        cost+=len(items)+(depth>1)
        if cost>limit:
            if max_slots is not None or not _trusted_local_allocation():
                raise ValueError('Массив: превышен предел ресурсов Yadinassi')
            if cost>maxsize:
                raise ValueError('Размер массива вне диапазона Python')
            limit=maxsize
        active.add(identity)
        return identity,iter(items),depth

    stack=[children(source,1)]
    while stack:
        identity,items,depth=stack[-1]
        try:
            item=next(items)
        except StopIteration:
            active.remove(identity);stack.pop();continue
        if type(item) is values.BSLFixedArray:
            stack.append(children(item,depth+1))
        elif any(base is values.BSLFixedArray for base in type.__getattribute__(type(item),'__mro__')):
            raise TypeError('Подкласс фиксированного массива не поддерживается')
    del children

    root=[]
    stack=[(root,iter(object.__getattribute__(source,'items')))]
    while stack:
        target,items=stack[-1]
        try:
            item=next(items)
        except StopIteration:
            stack.pop();continue
        if type(item) is values.BSLFixedArray:
            child=PlainArray()
            list.append(target,child)
            stack.append((child,iter(object.__getattribute__(item,'items'))))
        else:
            list.append(target,item)
    return root

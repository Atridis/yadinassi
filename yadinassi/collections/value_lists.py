"""Bounded default-state ValueList operations from the owner core checkpoint.

Value, Presentation, Check and the native empty Picture are exposed on items.
Typed constraints, nonempty pictures and synchronous UI methods remain outside this implementation. Sorting
uses the separate, bounded owner-confirmed ValueList sort checkpoint.
Resource budgets below are Yadinassi limits, not asserted native limits.
"""

from decimal import Decimal
from dataclasses import dataclass
import re
import weakref

from yadinassi.execution.direct.python_direct_plain_array import PlainArray
from yadinassi.execution.codegen.direct_structure import _DirectStructure
from yadinassi.temporal.dates import BSLDate
from yadinassi.types.direct_method_names import DirectMethodNames
from yadinassi.types.values import BSLPicture, EMPTY_PICTURE
from yadinassi.types.type_descriptions import BSLTypeDescription
from yadinassi.types.values import BSLArray, BSLObject, HostFunction, NULL, equal, to_string


_MAX_TEXT = 1_000_000
_MAX_NUMBER_DIGITS = 4096
_MAX_INTEGER = 2 ** 32
_MAX_ID = 2 ** 32


@dataclass(frozen=True, slots=True)
class _ChooseItemMarker:
    """Interpreter-only origin-preserving call, not a callable UI capability."""
    source: object

    def __call__(self, *arguments):
        raise ValueError('ShowChooseItem requires an application-owned client dispatch')


def _unsupported(message):
    raise ValueError(f"СписокЗначений: {message} пока не поддерживается в Yadinassi")


def _budget(message="превышен предел ресурсов"):
    raise ValueError(f"СписокЗначений: {message} Yadinassi")


def _integer(value, *, allow_boolean=False):
    """Observed method conversions; no generic host Number/String hooks."""
    kind = type(value)
    if kind is int:
        if not -_MAX_INTEGER <= value <= _MAX_INTEGER:
            _budget()
        return value
    if kind is bool and allow_boolean:
        return int(value)
    if kind is str:
        if len(value) > _MAX_NUMBER_DIGITS:
            _budget()
        # Only integer text was observed; fractional/localized formats remain
        # distinct from the observed positive fractional Decimal conversion.
        if re.fullmatch(r"[+-]?[0-9]+", value) is None:
            _unsupported("этот формат числового аргумента")
        value = Decimal(value)
    elif kind is not Decimal:
        raise TypeError("СписокЗначений: ожидается число")
    if not value.is_finite():
        raise ValueError("СписокЗначений: ожидается конечное число")
    if (len(value.as_tuple().digits) > _MAX_NUMBER_DIGITS
            or value.copy_abs() > _MAX_INTEGER):
        _budget()
    if value < 0 and value != value.to_integral_value():
        _unsupported("отрицательный дробный числовой аргумент")
    return int(value)


def _position(value, count, *, inserting=False):
    position = _integer(value, allow_boolean=inserting)
    if not 0 <= position < count + int(inserting):
        raise IndexError("Индекс списка значений вне границ")
    return position


def _presentation(value):
    if value is None:
        return ""
    if type(value) is int:
        value = Decimal(value)
    if type(value) is Decimal:
        value = to_string(value)
    if type(value) is not str:
        _unsupported("это преобразование представления")
    if len(value) > _MAX_TEXT:
        _budget()
    return value


def _check(value):
    if type(value) is bool:
        return value
    if type(value) is int and value in (0, 1):
        return value == 1
    if type(value) is Decimal and value.is_finite() and value in (Decimal(0), Decimal(1)):
        return value == 1
    _unsupported("это преобразование пометки")


def _value(value):
    # Stored objects are references, never recursively traversed or copied.
    # Exact built-in types avoid invoking arbitrary extension equality hooks.
    kind = type(value)
    if kind is list or kind is PlainArray or kind is _DirectStructure:
        return value  # Direct collection storage keeps its identity.
    from yadinassi.types.type_values import (_STATIC_VALUE_TYPES, _VALUE_TYPES,
                              _DIRECT_REGION_VALUE_TYPES)
    if kind is int:
        # The existing codec and typed value registry expose canonical BSL numbers.
        value = Decimal(value)
    kind = type(value)
    # Canonical registry membership is invariant across stored values. Reuse
    # its retained identity index instead of rebuilding a linear search on each
    # mutation. Private registry replacement keeps its existing live semantics.
    if _VALUE_TYPES is _DIRECT_REGION_VALUE_TYPES:
        entry = _STATIC_VALUE_TYPES.get(id(kind))
        supported = entry is not None and entry[0] is kind
    else:
        supported = any(kind is known for known, _, _ in _VALUE_TYPES)
    if not supported:
        # A direct Map is stored by reference, just like the boxed Map.
        # Sorting retains its own unsupported-value boundary.
        from yadinassi.execution.direct.python_direct_plain_map import PlainMap
        if kind is not PlainMap:
            _unsupported("этот тип значения")
    if type(value) is Decimal:
        if not value.is_finite():
            raise ValueError("СписокЗначений: ожидается конечное число")
        if len(value.as_tuple().digits) > _MAX_NUMBER_DIGITS:
            _budget()
    if type(value) is str and len(value) > _MAX_TEXT:
        _budget()
    return value


class BSLValueListItem(BSLObject, DirectMethodNames):
    """A live or detached item; an item does not keep its owner alive."""

    def __init__(self, owner, identifier, value=None, presentation="", check=False):
        self._owner_ref = weakref.ref(owner)
        self._id = identifier
        self._detached = False
        self._decoded_standalone = False
        self.value = value
        self.presentation = presentation
        self.check = check
        self.picture = EMPTY_PICTURE

    @classmethod
    def _from_stream(cls, identifier, value, presentation, check):
        """Internal factory for canonical fields validated by the codec reader.

        A standalone stream preserves its identifier field without reconstructing
        an owner. That wire field does not establish post-read GetID behavior.
        """
        item = object.__new__(cls)
        item._owner_ref = lambda: None
        item._id = identifier
        item._detached = False
        item._decoded_standalone = True
        item.value = value
        item.presentation = presentation
        item.check = check
        item.picture = EMPTY_PICTURE
        return item

    def __str__(self):
        presentation = self.presentation
        if type(presentation) is not str:
            _unsupported("этот тип представления элемента")
        if presentation:
            # A nonempty label, including whitespace, never renders Value.
            text = presentation
        else:
            value = self.value
            kind = type(value)
            if value is None or value is NULL:
                text = "<Пустое значение>"
            elif kind is str:
                text = value
            elif kind is Decimal:
                # Validate stored precision before the scalar formatter guards
                # expanded fixed-point text. Do not broaden its numeric limits.
                text = to_string(_value(value))
            elif kind is bool or kind is BSLDate:
                text = to_string(value)
            else:
                # Native scalar observations do not establish object fallbacks.
                # Exact types also keep arbitrary host conversion hooks out.
                _unsupported("строковое представление этого типа значения элемента")
        if len(text) > _MAX_TEXT:
            _budget()
        return text

    def get_id(self):
        if self._decoded_standalone:
            _unsupported("идентификатор отдельно восстановленного элемента")
        if self._detached:
            return Decimal(-1)
        owner = self._owner_ref()
        if owner is None:
            # The old observer's returned-item stream has -1 after release,
            # but this is not a direct GetID observation on a released owner.
            _unsupported("идентификатор элемента после освобождения списка")
        return Decimal(self._id if owner._by_id.get(self._id) is self else -1)

    def get_member(self, name):
        key = name.casefold()
        if key in {"value", "значение"}:
            return self.value
        if key in {"presentation", "представление"}:
            return self.presentation
        if key in {"check", "пометка"}:
            return self.check
        if key in {"picture", "картинка"}:
            return self.picture
        return super().get_member(name)

    def set_member(self, name, value):
        key = name.casefold()
        if key in {"value", "значение"}:
            self.value = _value(value)
        elif key in {"presentation", "представление"}:
            self.presentation = _presentation(value)
        elif key in {"check", "пометка"}:
            self.check = _check(value)
        else:
            super().set_member(name, value)

    _bsl_value_getid = _bsl_proc_getid = get_id
    __getitem__ = get_member
    __setitem__ = set_member

    def _check_reference_member(self, name):
        # Only these six names were measured as routine-reference storage.
        # Keep the weak owner: references must not silently extend its lifetime.
        if name.casefold() not in {"value", "значение", "presentation", "представление",
                                   "check", "пометка"}:
            _unsupported("передача этого свойства элемента по ссылке")
        if self._decoded_standalone or self._owner_ref() is None:
            _unsupported("передача свойства элемента без живого списка по ссылке")

    def reference_get_member(self, name):
        self._check_reference_member(name)
        return self.get_member(name)

    def reference_set_member(self, name, value):
        self._check_reference_member(name)
        self.set_member(name, value)

    def get_method(self, name):
        if name.casefold() in {"getid", "получитьидентификатор"}:
            return HostFunction(name, self.get_id)
        return super().get_method(name)


class BSLValueList(BSLObject, DirectMethodNames):
    def __init__(self):
        self.items = []
        self._by_id = {}
        self._next_id = 0
        self._revision = 0
        self._iteration_epoch = 0
        self.value_type = BSLTypeDescription()
        self._text_cache = None

    def __str__(self):
        if type(self.items) is not list:
            _unsupported("этот контейнер элементов")
        cached = self._text_cache
        if cached is not None and cached[0] == self._revision:
            text = cached[1]
            if len(text) > _MAX_TEXT:
                _budget()
            return text
        # Structural operations and sorts advance _revision; _sort carries a
        # valid singleton cache forward. Fields, FillChecks, zero Move and failed
        # mutations preserve it. Never publish a partial/failed render.
        parts, size = [], 0
        for item in self.items:
            if type(item) is not BSLValueListItem:
                _unsupported("этот тип элемента")
            text = str(item)
            size += len(text) + (2 if parts else 0)
            if size > _MAX_TEXT:
                _budget()
            parts.append(text)
        text = "; ".join(parts)
        self._text_cache = (self._revision, text)
        return text

    def __iter__(self):
        expected = self._iteration_epoch

        def iterate():
            position = 0
            while True:
                if expected != self._iteration_epoch:
                    _unsupported("изменение коллекции во время активного обхода")
                if position >= len(self.items):
                    return
                yield self.items[position]
                position += 1

        return iterate()

    def _bsl_value_count(self):
        return len(self.items)

    def count(self):
        return Decimal(self._bsl_value_count())

    def get(self, index):
        return self.items[_position(index, len(self.items))]

    def get_index(self, index):
        # Native Light observation: 0.9 selects row 0, but -0.1 is rejected.
        if type(index) is not int and type(index) is not Decimal:
            _unsupported("это преобразование индекса в квадратных скобках")
        return self.get(index)

    def set_index(self, index, value):
        raise ValueError("Элементы списка значений недоступны для замены")

    __getitem__ = get_index
    __setitem__ = set_index

    def _allocation(self, count):
        if self._next_id + count > _MAX_ID:
            _budget("превышен предел идентификаторов")

    def _insert(self, position, value, presentation, check):
        self._allocation(1)
        value, presentation, check = _value(value), _presentation(presentation), _check(check)
        # An explicitly replaced Python weakref hook can run host code during
        # item construction. The normal built-in weakref cannot.
        boundary = None
        if weakref.ref is not _DIRECT_REGION_WEAKREF:
            from yadinassi.execution.codegen.native_targets import current_resource_boundary
            boundary = current_resource_boundary()
        item = BSLValueListItem(self, self._next_id, value, presentation, check)
        if position is None:
            # Native For Each sees items appended by Add during traversal.
            self.items.append(item)
        else:
            self.items.insert(position, item)
            self._iteration_epoch += 1
        self._by_id[self._next_id] = item
        self._next_id += 1
        self._revision += 1
        if boundary is not None:
            boundary._check_effect()
        return item

    def add(self, value=None, presentation="", check=False, picture=None):
        if picture is not None and type(picture) is not BSLPicture:
            raise TypeError("СписокЗначений: ожидается Картинка")
        return self._insert(None, value, presentation, check)

    def insert(self, index, value=None, presentation="", check=False, picture=None):
        if picture is not None and type(picture) is not BSLPicture:
            raise TypeError("СписокЗначений: ожидается Картинка")
        return self._insert(_position(index, len(self.items), inserting=True),
                            value, presentation, check)

    def _index_of(self, item):
        if type(item) is not BSLValueListItem:
            raise TypeError("Ожидается элемент списка значений")
        if item._owner_ref() is not self or self._by_id.get(item._id) is not item:
            return -1
        return self.items.index(item)

    def index_of(self, item):
        return Decimal(self._index_of(item))

    def _selected_position(self, selector):
        if type(selector) is BSLValueListItem:
            position = self._index_of(selector)
            if position < 0:
                raise ValueError("Элемент не принадлежит списку значений")
            return position
        return _position(selector, len(self.items))

    def delete(self, selector):
        position = self._selected_position(selector)
        item = self.items.pop(position)
        del self._by_id[item._id]
        item._detached = True
        self._revision += 1
        self._iteration_epoch += 1

    def clear(self):
        for item in self.items:
            item._detached = True
        self.items.clear()
        self._by_id.clear()
        self._revision += 1
        self._iteration_epoch += 1

    def move(self, selector, offset):
        if type(selector) is BSLValueListItem and selector._owner_ref() is not self:
            # Owner records move.item and extra.foreign-move establish this
            # narrow case independently of the foreign item's ID, position,
            # value or deletion. Do not generalize the fallback to other
            # offsets/target sizes or to an item whose owner was released.
            if (selector._owner_ref() is None or len(self.items) not in (2, 3)
                    or type(offset) not in (int, Decimal)
                    or (type(offset) is Decimal and not offset.is_finite()) or offset != 1):
                _unsupported("этот сдвиг чужого элемента")
            position, destination = 0, 1
        else:
            position = self._selected_position(selector)
            destination = position + _integer(offset)
        if not 0 <= destination < len(self.items):
            raise IndexError("Сдвиг элемента списка значений вне границ")
        if destination != position:
            item = self.items.pop(position)
            self.items.insert(destination, item)
            self._revision += 1
            self._iteration_epoch += 1

    def find_by_value(self, value):
        value = _value(value)
        if type(value) is list or type(value) is PlainArray or type(value) is _DirectStructure:
            return next((item for item in self.items if item.value is value), None)
        return next((item for item in self.items if equal(item.value, value)), None)

    def find_by_id(self, identifier):
        return self._by_id.get(_integer(identifier))

    def fill_checks(self, check):
        check = _check(check)
        for item in self.items:
            item.check = check

    def copy(self):
        # Native Copy preserves current order and shared values, but allocates
        # independent items with fresh IDs, regardless of the source history.
        result = BSLValueList()
        for item in self.items:
            result.add(item.value, item.presentation, item.check)
        return result

    def load_values(self, values):
        if type(values) is BSLArray:
            values = values.items
        if type(values) is not list and type(values) is not PlainArray:
            raise TypeError("ЗагрузитьЗначения ожидает Массив")
        self._allocation(list.__len__(values))
        # Validate and allocate the replacement before detaching any live item.
        items = [BSLValueListItem(self, self._next_id + index, _value(value))
                 for index, value in enumerate(list.__iter__(values))]
        by_id = {item._id: item for item in items}
        for item in self.items:
            item._detached = True
        self.items = items
        self._by_id = by_id
        self._next_id += len(items)
        self._revision += 1
        self._iteration_epoch += 1

    def unload_values(self):
        result = BSLArray()
        result.items = [item.value for item in self.items]
        return result

    def sort_by_value(self, direction=None):
        self._sort(direction, by_presentation=False)

    def sort_by_presentation(self, direction=None):
        self._sort(direction, by_presentation=True)

    def _sort(self, direction, *, by_presentation):
        from .value_list_sort import sort_list
        cached = self._text_cache
        singleton_cache = (len(self.items) == 1 and cached is not None
                           and cached[0] == self._revision)
        sort_list(self, direction, by_presentation=by_presentation)
        self._iteration_epoch += 1
        if singleton_cache:
            # The Linux 8.3.27.1508 discriminator preserves singleton text for
            # both sorts. Keep the existing local revision/iteration policy;
            # only carry a valid cache across the successfully completed sort.
            self._text_cache = (self._revision, cached[1])

    _bsl_value_add = _bsl_proc_add = _bsl_value_add_args = _bsl_proc_add_args = add
    _bsl_value_insert = _bsl_proc_insert = insert
    _bsl_value_add_omitted = _bsl_proc_add_omitted = add
    _bsl_proc_count = _bsl_value_count
    _bsl_value_get = _bsl_proc_get = get
    _bsl_value_indexof = _bsl_proc_indexof = _index_of
    _bsl_value_findbyid = _bsl_proc_findbyid = find_by_id
    _bsl_value_findbyvalue = _bsl_proc_findbyvalue = find_by_value
    _bsl_value_copy = _bsl_proc_copy = copy
    _bsl_value_unloadvalues = _bsl_proc_unloadvalues = unload_values
    _bsl_proc_clear = clear
    _bsl_proc_delete = delete
    _bsl_proc_move = move
    _bsl_proc_loadvalues = load_values
    _bsl_proc_fillchecks = fill_checks
    _bsl_proc_sortbyvalue = sort_by_value
    _bsl_proc_sortbypresentation = sort_by_presentation

    def get_member(self, name):
        key = name.casefold()
        if key in {"valuetype", "типзначения"}:
            return self.value_type
        if key in {"availablevalues", "доступныезначения"}:
            return None
        return super().get_member(name)

    def set_member(self, name, value):
        if name.casefold() in {"valuetype", "типзначения", "availablevalues", "доступныезначения"}:
            _unsupported("изменение ограничений значений списка")
        super().set_member(name, value)

    def get_method(self, name):
        key = name.casefold()
        if key in ('showchooseitem', 'показатьвыборэлемента'):
            if type(self) is not BSLValueList:
                raise TypeError('exact ValueList required')
            return HostFunction(name, _ChooseItemMarker(self), returns_value=False)
        functions = {
            "count": self.count, "количество": self.count,
            "get": self.get, "получить": self.get,
            "add": self.add, "добавить": self.add,
            "insert": self.insert, "вставить": self.insert,
            "indexof": self._index_of, "индекс": self._index_of,
            "findbyvalue": self.find_by_value, "найтипозначению": self.find_by_value,
            "findbyid": self.find_by_id, "найтипоидентификатору": self.find_by_id,
            "copy": self.copy, "скопировать": self.copy,
            "unloadvalues": self.unload_values, "выгрузитьзначения": self.unload_values,
        }
        procedures = {
            "delete": self.delete, "удалить": self.delete,
            "clear": self.clear, "очистить": self.clear,
            "move": self.move, "сдвинуть": self.move,
            "loadvalues": self.load_values, "загрузитьзначения": self.load_values,
            "fillchecks": self.fill_checks, "заполнитьпометки": self.fill_checks,
            "sortbyvalue": self.sort_by_value,
            "сортироватьпозначению": self.sort_by_value,
            "sortbypresentation": self.sort_by_presentation,
            "сортироватьпопредставлению": self.sort_by_presentation,
        }
        if key in functions:
            return HostFunction(name, functions[key])
        if key in procedures:
            return HostFunction(name, procedures[key], returns_value=False)
        return super().get_method(name)

_DIRECT_REGION_ABI = tuple((cls, cls.__mro__, tuple(vars(cls).items())) for cls in
    (BSLValueList, BSLValueListItem, BSLTypeDescription, BSLObject))
_DIRECT_REGION_LIMITS = tuple((name,value) for name,value in tuple(globals().items()) if name.startswith('_MAX_'))
_DIRECT_REGION_WEAKREF = weakref.ref
_DIRECT_REGION_WEAKREF_TYPE = weakref.ReferenceType
_DIRECT_REGION_GETWEAKREFS = weakref.getweakrefs
_DIRECT_REGION_TYPES = (BSLValueList,BSLValueListItem)
_DIRECT_REGION_FUNCTIONS = tuple(
    (fn,fn.__code__,fn.__defaults__,tuple((fn.__kwdefaults__ or {}).items()))
    for fn in [*globals().values(), *(getattr(value,'__func__',value)
                for cls,mro,entries in _DIRECT_REGION_ABI for name,value in entries)]
    if type(fn) is type(lambda:None))
_DIRECT_REGION_GLOBALS = tuple((name,value) for name,value in tuple(globals().items()) if not name.startswith('__'))
_DIRECT_REGION_KEYS = frozenset(globals()) | {'_DIRECT_REGION_GLOBALS','_DIRECT_REGION_KEYS'}

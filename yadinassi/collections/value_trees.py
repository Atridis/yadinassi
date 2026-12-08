"""Bounded standalone ValueTree core; native edge semantics remain unverified.

No recursive host traversal, UI, codecs, transport, or database integration.
Limits apply to the whole tree, not independently to each child collection.
"""
from operator import is_
from weakref import WeakKeyDictionary, ref

from decimal import Context, Decimal, DecimalException, InvalidOperation, MAX_EMAX, MIN_EMIN, Overflow, ROUND_DOWN, Rounded, localcontext

from yadinassi.types.values import BSLArray, BSLObject, BSLType, HostFunction, NULL, equal, number
from yadinassi.execution.direct.python_direct_plain_array import PlainArray
from yadinassi.types.unique_identifiers import BSLUUID, _ZERO as _ZERO_UUID
from .structures import BSLStructure, _key
from yadinassi.types.type_descriptions import BSLTypeDescription, _boolean_value, _number_value, _MAX_NUMBER_DIGITS
from .value_tables import (BSLValueTableColumn, BSLValueTableColumnCollection,
                           _default, _adjust, _method, _text, _MAX_TOTAL_PRECISION)

_UUID_TEXT = vars(BSLUUID)['text']
_UUID_DICT = vars(BSLObject)['__dict__']
_TREE_SCHEMA_ORDER = ('types', 'number_qualifiers', 'string_qualifiers',
                      'date_qualifiers', 'binary_data_qualifiers')
_TREE_SCHEMA_FIELDS = frozenset(_TREE_SCHEMA_ORDER)
_TREE_SCHEMA_ADJUST = BSLTypeDescription.adjust_value
_TREE_SCHEMA_ADJUST_BSL = BSLTypeDescription._adjust_bsl_value


def _cell_description_fields(description):
    # A column is an immutable five-field descriptor. Read its own fields
    # without dispatching an injected attribute hook or hashing foreign keys.
    if type(description) is BSLTypeDescription:
        fields = _UUID_DICT.__get__(description, BSLTypeDescription)
        if type(fields) is dict and len(fields) == len(_TREE_SCHEMA_ORDER):
            if (all(map(is_, fields, _TREE_SCHEMA_ORDER))
                    or all(type(key) is str and key in _TREE_SCHEMA_FIELDS for key in fields)):
                return fields
    from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
    raise BoundaryViolation('foreign or changed ValueTree default descriptor')


def _adjust_cell(column, value):
    description = column.value_type
    if _cell_description_fields(description)['types']:
        if (BSLTypeDescription.adjust_value is not _TREE_SCHEMA_ADJUST
                or BSLTypeDescription._adjust_bsl_value is not _TREE_SCHEMA_ADJUST_BSL):
            from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
            raise BoundaryViolation('ValueTree cell conversion changed')
    return _adjust(description, value)


# Definition-owned provenance, not a database or interpreter grant. Weak links
# allow ordinary detached trees to be collected and reject coherent reparenting.
_DIRECT_TREE_ORIGINS=WeakKeyDictionary()
def _direct_tree_record(value,*owners):
    _DIRECT_TREE_ORIGINS[value]=tuple(None if owner is None else ref(owner) for owner in owners)

# Private identity storage. Neither registry objects nor row keys expose the
# backing dictionary. Weak values avoid sidecar -> row -> tree -> registry leaks.
_ROW_REGISTRY_STATE = {}


def _registry_hooks():
    for cls,mro,fields in _ROW_REGISTRY_ABI:
        current=vars(cls)
        if cls.__mro__ is not mro or len(current)!=len(fields) or any(current.get(k) is not v for k,v in fields):
            raise ValueError('ValueTree registry hooks changed')
        slots=current.get('__slotnames__')
        if type(slots) is not list or slots:raise ValueError('ValueTree registry copy metadata changed')
    for name,value in _ROW_REGISTRY_BINDINGS:
        if globals().get(name) is not value:raise ValueError('ValueTree registry helper changed')


def _registry_state(registry):
    _registry_hooks()
    if type(registry) is not _RowRegistry:raise ValueError('Invalid ValueTree registry')
    state=_ROW_REGISTRY_STATE.get(id(registry))
    if state is None or state[0]() is not registry or state[1]() is None or state[3]:
        raise ValueError('Expired or corrupt ValueTree registry')
    return state


def _registry_key(state,row):
    if type(row) is not BSLValueTreeRow:raise ValueError('Foreign ValueTree registry key')
    # Birth links are weak and never invoke equality of arbitrary row keys.
    saved=_DIRECT_TREE_ORIGINS.get(row)
    if saved is None or saved[0]() is not state[1]():raise ValueError('Foreign ValueTree row owner')
    return id(row)


def _registry_store(state, row):
    key = _registry_key(state, row)
    entries = state[2]
    previous = entries.get(key)
    if previous is not None:
        if previous() is not row:
            raise ValueError('ValueTree row identity reused')
        return
    if len(entries) >= _MAX_ROWS:
        raise ValueError('ValueTree registry row limit')
    def expired(dead):
        state[3] = True
    entries[key] = ref(row, expired)


class _RowRegistry:
    __slots__=('__weakref__',)
    __slotnames__=[]
    def __init__(self,owner):
        _registry_hooks()
        if type(self) is not _RowRegistry or not isinstance(owner,BSLValueTree):
            raise ValueError('Invalid ValueTree registry owner')
        identity=id(self)
        if identity in _ROW_REGISTRY_STATE:raise ValueError('ValueTree registry already initialized')
        def release(dead):
            state=_ROW_REGISTRY_STATE.get(identity)
            if state is not None and state[0] is dead:_ROW_REGISTRY_STATE.pop(identity,None)
        _ROW_REGISTRY_STATE[identity]=[ref(self,release),ref(owner),{},False]
    def __len__(self):return len(_registry_state(self)[2])
    def __iter__(self):
        state=_registry_state(self)
        for reference in state[2].values():
            _registry_state(self)
            row=reference()
            if row is None:raise ValueError('Dead ValueTree registry row')
            yield row
    def keys(self):return iter(self)
    def items(self):
        for row in self:yield row,None
    def __getitem__(self,row):
        state=_registry_state(self);key=_registry_key(state,row)
        saved=state[2].get(key)
        if saved is None or saved() is not row:raise KeyError('Missing ValueTree row')
        return None
    def __setitem__(self,row,value):
        if value is not None:
            raise ValueError('Invalid ValueTree registry value')
        _registry_store(_registry_state(self), row)
    def __delitem__(self,row):
        state=_registry_state(self);key=_registry_key(state,row)
        saved=state[2].get(key)
        if saved is None or saved() is not row:raise KeyError('Missing ValueTree row')
        del state[2][key]
    def __contains__(self,row):
        state=_registry_state(self);key=_registry_key(state,row)
        saved=state[2].get(key)
        return saved is not None and saved() is row
    def pop(self,row,*default):
        if len(default)>1:raise TypeError('Too many registry pop arguments')
        try:self.__delitem__(row)
        except KeyError:
            if default:return default[0]
            raise
        return None
    def clear(self):_registry_state(self)[2].clear()
    def __eq__(self,other):
        if type(other) is _RowRegistry:
            return len(self)==len(other) and all(row in other for row in self)
        if type(other) is not dict:return False
        # Validate every foreign mapping key before any lookup/hash/equality.
        state=_registry_state(self)
        if len(state[2])!=len(other):return False
        for row,value in other.items():
            if type(row) is not BSLValueTreeRow or value is not None:return False
            saved=state[2].get(id(row))
            if saved is None or saved() is not row:return False
        return True


def _registry_owned(registry,owner):
    return type(registry) is _RowRegistry and _registry_state(registry)[1]() is owner


def _registry_owned_entries(registry, owner):
    if type(registry) is not _RowRegistry:
        return None
    state = _registry_state(registry)
    entries = state[2]
    return entries if state[1]() is owner and type(entries) is dict else None


def _registered_row(registry, owner, row, _states=_ROW_REGISTRY_STATE, _ref=ref):
    # One private identity lookup, without dispatching to registry or row hooks.
    state = _states.get(id(registry))
    if state is None or state[3] or state[0]() is not registry or state[1]() is not owner:
        return False
    saved = state[2].get(id(row))
    return type(saved) is _ref and saved() is row


def _registry_matches_graph(registry, owner, seen):
    # The synchronous caller holds every traversed row alive. Admit the registry
    # again after the graph walk, then consume only private exact id/weakref
    # entries. No borrowed Python iterator is suspended between checks.
    entries = _registry_owned_entries(registry, owner)
    if entries is None or len(entries) != len(seen):
        return False
    for identity, reference in entries.items():
        if type(identity) is not int or identity not in seen or type(reference) is not ref:
            return False
        row = reference()
        if type(row) is not BSLValueTreeRow or id(row) != identity:
            return False
    return True

_MAX_ROWS = 100_000
_MAX_COLUMNS = 4096
_MAX_CELLS = 1_000_000
_MAX_DEPTH = 256
_MAX_DEFAULT_TEXT = 1_000_000
_MAX_SEARCH_WORK = 8_000_000
_MAX_SEARCH_TEXT = 1_000_000
_MAX_COPY_TEXT = 1_000_000


def _clear_fields(value, names):
    # Call only after an exact runtime-class gate. Bound keys before traversing
    # or hashing them; injected instance callbacks must never be delegated to.
    fields = value.__dict__
    return (type(fields) is dict and len(fields) == len(names)
            and all(type(key) is str for key in fields) and set(fields) == names)


class _SearchBudget:
    """Local logical-work limit, not a native platform limit."""
    def __init__(self):
        self.remaining = _MAX_SEARCH_WORK

    def charge(self, units):
        if units > self.remaining:
            raise ValueError("ДеревоЗначений: превышен предел работы поиска Yadinassi")
        self.remaining -= units


def _search_scalar(value, budget):
    # Identity-only type gates: even type membership/equality can call an
    # extension metaclass. Unknown objects never supply conversion/equality.
    kind = type(value)
    if value is None or value is NULL or kind is bool:
        units = 1
    elif kind is str:
        units = max(1, len(value))
        if units > _MAX_SEARCH_TEXT:
            raise ValueError("ДеревоЗначений: превышен предел текста поиска Yadinassi")
    elif kind is Decimal:
        # Reserve before coefficient inspection/conversion. A bounded Decimal
        # context first rejects oversized coefficients without materializing an
        # arbitrarily large Python digits tuple (including trailing zeroes).
        reserve = 3 * _MAX_NUMBER_DIGITS
        budget.charge(reserve)
        if not value.is_finite():
            raise ValueError("ДеревоЗначений: ожидается конечное число поиска")
        try:
            context = Context(prec=_MAX_NUMBER_DIGITS, Emax=MAX_EMAX, Emin=MIN_EMIN,
                              traps=[Rounded, InvalidOperation, Overflow])
            # Scale only the temporary validation value, so extreme exponents
            # neither expand text nor underflow an otherwise bounded coefficient.
            context.scaleb(value, -value.adjusted())
        except DecimalException:
            raise ValueError("ДеревоЗначений: число вне ресурсных границ поиска") from None
        _number_value(value)  # Existing validated converter, now size-bounded.
        units = len(value.as_tuple().digits)
        budget.remaining += reserve - 3 * units
        return units
    else:
        raise TypeError("ДеревоЗначений: этот тип значения поиска пока не поддерживается")
    budget.charge(units)
    return units


def _bsl_tree_number(value):
    """Adapt generated integers at tree operations that consume BSL numbers."""
    if type(value) is not int:
        return value
    # Bound conversion even if a large integer came from BSL arithmetic.
    # Existing operation validation enforces the exact decimal digit limit.
    if value.bit_length() > 4 * _MAX_NUMBER_DIGITS:
        raise ValueError("ДеревоЗначений: число вне ресурсных границ")
    return Decimal(value)


def _search_name(name, budget):
    if type(name) is not str:
        raise TypeError("ДеревоЗначений: ожидается имя колонки")
    _search_scalar(name, budget)  # Charge before casefold, not after its work.
    key = name.casefold()
    _search_scalar(key, budget)  # Charge before hashing/comparing normalized text.
    return key


def _search_recursive(value, budget):
    # Undefined differs from omission here, unlike TypeDescription's converter.
    kind = type(value)
    if value is None or value is NULL or not (kind is bool or kind is Decimal or kind is str):
        raise TypeError("ДеревоЗначений: неподдерживаемый флаг поиска")
    units = _search_scalar(value, budget)
    if kind is str and value != "True":
        raise ValueError("ДеревоЗначений: неподдерживаемый строковый флаг поиска")
    # Number 1 and String True were measured for FindRows. Other bounded finite
    # Decimal flags use the separately evidenced converter as a local extension,
    # not a claim that all native FindRows flag coercions have been established.
    budget.charge(units)  # Converter repeats number validation/string comparison.
    return _boolean_value(value)


def _position(value, count, inserting=False):
    if type(value) is int:
        if not 0 <= value < count + int(inserting):
            raise IndexError("Индекс дерева вне границ")
        return value
    # Reject unmeasured fractional/out-of-range coercions rather than borrowing
    # ValueTable's native-specific truncation and append-on-invalid-index rules.
    if type(value) is not Decimal or not value.is_finite() or value != value.to_integral_value():
        raise TypeError("ДеревоЗначений: ожидается целый индекс")
    if not 0 <= value < count + int(inserting):
        raise IndexError("Индекс дерева вне границ")
    return int(value)


def _move_number(value):
    """Method-local bounded Number conversion, not TypeDescription defaulting."""
    kind = type(value)
    if kind is not Decimal and kind is not bool and kind is not str:
        raise TypeError("ДеревоЗначений: ожидается число сдвига")
    if kind is str and len(value) > _MAX_NUMBER_DIGITS:
        raise ValueError("ДеревоЗначений: превышен предел текста сдвига Yadinassi")
    if kind is Decimal:
        _search_scalar(value, _SearchBudget())  # Guard coefficient before conversion.
        return value
    try:
        with localcontext():
            result = number(value)
    except (DecimalException, ValueError):
        raise ValueError("ДеревоЗначений: неверное число сдвига") from None
    _search_scalar(result, _SearchBudget())
    return result


def _column_width(value):
    if type(value) is int:
        if 0 <= value <= 2 ** 32 - 1:
            return Decimal(value)
    elif type(value) is Decimal and value.is_finite() and 0 <= value <= 2 ** 32 - 1:
        if value == value.to_integral_value():
            return value
    raise ValueError("ДеревоЗначений: ширина вне поддерживаемых границ")


class BSLValueTreeColumn(BSLObject):
    __slotnames__ = []
    def __init__(self,table,name,value_type,title,width):
        # Tree descriptors retain their own raw layout. Table schema ownership
        # is not a representation grant for the independent tree boundary.
        self.table=table;self.name=name;self.value_type=value_type
        self.title=title;self.width=width;self._deleted=False
        _direct_tree_record(self,table)
    def get_member(self, name):
        if name.casefold() not in {"name", "имя", "title", "заголовок", "width", "ширина", "valuetype", "типзначения"}:
            return super().get_member(name)
        if self._deleted:
            if (getattr(self, "_columns_clear_reset", False) is True
                    and name.casefold() in {"name", "имя", "title", "заголовок", "width", "ширина"}):
                return Decimal(0) if name.casefold() in {"width", "ширина"} else ""
            raise ValueError("Колонка дерева удалена")
        key=name.casefold()
        if key in ('name','имя'):return self.name
        if key in ('title','заголовок'):return self.title
        if key in ('width','ширина'):return self.width
        return self.value_type

    def set_member(self, name, value):
        if self._deleted:
            raise ValueError("Колонка дерева удалена")
        key = name.casefold()
        if key in ("name", "имя"):
            self.table.columns._validate_name(value, self)
            if value.casefold() in {"rows", "строки", "parent", "родитель"}:
                raise ValueError("Имя колонки совпадает со свойством строки дерева")
            self.name = value
        elif key in ("title", "заголовок"):
            self.title = _text(value)
        elif key in ("width", "ширина"):
            self.width = _column_width(value)
        else:
            super().set_member(name, value)

    def __str__(self):
        return "КолонкаДереваЗначений"


class BSLValueTreeColumnCollection(BSLObject):
    __slotnames__ = []
    def __init__(self,table):
        self.table=table;self.items=[]
        _direct_tree_record(self,table)

    def __iter__(self):return iter(self.items)

    def _validate_name(self,name,current=None):
        _text(name)
        if name:
            _key(name)
            if any(c is not current and c.name.casefold()==name.casefold() for c in self.items):
                raise ValueError(f"Колонка уже существует: {name}")

    def find(self,name):
        key=_text(name).casefold()
        return next((column for column in self.items if column.name.casefold()==key),None)
    def _bsl_value_find(self, name):
        from yadinassi.execution.direct.python_direct_value_tree import find_column
        return find_column(self, _text(name))

    _bsl_proc_find = _bsl_value_find

    def get_member(self, name):
        return self.get_index(name)

    def get_index(self, index):
        if type(index) is not str:
            return self.get(index)
        column = self.find(index)
        if column is None:
            raise ValueError(f"Колонка дерева не найдена: {index}")
        return column

    def set_index(self, index, value):
        raise ValueError("Колонки дерева недоступны для замены")

    def __str__(self):
        return "КоллекцияКолонокДереваЗначений"

    def get(self, index):
        return self.items[_position(index, len(self.items))]

    def _bsl_value_get(self, index):
        column = BSLValueTreeColumnCollection.get(self, index)
        if type(column) is not BSLValueTreeColumn or column.table is not self.table:
            from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
            raise BoundaryViolation('foreign ValueTree column')
        return column

    _bsl_proc_get = _bsl_value_get

    def _bsl_value_count(self):
        return len(self.items)

    _bsl_proc_count = _bsl_value_count

    def count(self):
        return Decimal(self._bsl_value_count())

    def resolve(self, column):
        if type(column) is BSLValueTreeColumn:
            if column.table is not self.table or column._deleted or column not in self.items:
                raise ValueError("Колонка не принадлежит дереву")
            return column
        return self.get_index(column)

    def index_of(self, column):
        if type(column) is not BSLValueTreeColumn:
            raise TypeError("Ожидается колонка дерева")
        return Decimal(next((i for i, c in enumerate(self.items) if c is column), -1))

    def _bsl_value_indexof(self, column):
        from yadinassi.execution.direct.python_direct_value_tree import column_index
        return column_index(self, column)

    _bsl_proc_indexof = _bsl_value_indexof

    def add(self, name="", value_type=None, title="", width=Decimal(0)):
        return self.insert(len(self.items), name, value_type, title, width)

    _bsl_value_add = _bsl_proc_add = _bsl_value_add_args = _bsl_proc_add_args = add
    _bsl_value_add_column_defaults = _bsl_proc_add_column_defaults = add
    _bsl_value_add_table_column_defaults = _bsl_proc_add_table_column_defaults = add

    def insert(self, index, name="", value_type=None, title="", width=Decimal(0)):
        position = _position(index, len(self.items), True)
        self._validate_name(name)
        if name.casefold() in {"rows", "строки", "parent", "родитель"}:
            raise ValueError("Имя колонки совпадает со свойством строки дерева: пока не поддерживается")
        if value_type is None:
            value_type = BSLTypeDescription()
        if type(value_type) is not BSLTypeDescription:
            raise TypeError("Ожидается ОписаниеТипов")
        title = _text(title)
        width = _column_width(width)
        self.table._budget(len(self.table._all_rows), len(self.items) + 1)
        default = _default(value_type)
        if (sum(len(c.default) for c in self.items if type(c.default) is str)
                + (len(default) if type(default) is str else 0) > _MAX_DEFAULT_TEXT):
            raise ValueError("ДеревоЗначений: превышен предел текста значений по умолчанию Yadinassi")
        column = BSLValueTreeColumn(self.table, name, value_type, title, width)
        column.default = default
        self.items.insert(position, column)
        for row in self.table._all_rows:
            row.cells[column] = default
        return column

    _bsl_value_insert = _bsl_proc_insert = insert
    _bsl_value_insert_table_column_defaults = _bsl_proc_insert_table_column_defaults = insert

    def delete(self, column):
        from yadinassi.execution.codegen.native_targets import LINUX_8_3_27_1508, current_native_target
        if current_native_target() == LINUX_8_3_27_1508:
            return BSLValueTreeColumnCollection._delete_linux(self, column)
        column = self.resolve(column)
        if len(self.items) == 1 and self.table._all_rows:
            raise ValueError("Удаление последней колонки непустого дерева пока не подтверждено")
        self.items.remove(column)
        for row in self.table._all_rows:
            del row.cells[column]
        column._deleted = True

    def _delete_linux(self, *arguments):
        """Measured Linux Delete lifetime; validate before any mutation."""
        if len(arguments) > 1:
            raise TypeError("Слишком много фактических параметров (Удалить)")
        if not arguments:
            raise TypeError("Неподдерживаемое число аргументов (Удалить)")
        column = arguments[0]
        if (type(self) is not BSLValueTreeColumnCollection
                or not _clear_fields(self, {"table", "items"})
                or type(self.table) is not BSLValueTree or self.table.columns is not self):
            raise ValueError("Неверная коллекция удаления колонок дерева")
        rows = BSLValueTree._clear_graph(self.table)
        budget = _SearchBudget()
        schema = {}
        for item in self.items:
            if (not _clear_fields(item, {"table", "name", "value_type", "title", "width", "_deleted", "default"})
                    or type(item.name) is not str or type(item.title) is not str
                    or type(item.width) is not Decimal):
                raise ValueError("Неверная колонка удаления дерева")
            key = _search_name(item.name, budget)
            _search_scalar(item.title, budget)
            _search_scalar(item.width, budget)
            if (key and key in schema) or not 0 <= item.width <= 2 ** 32 - 1 or item.width != item.width.to_integral_value():
                raise ValueError("Неверная схема удаления дерева")
            schema[key] = item
        BSLValueTreeRowCollection._clear_defaults(self.table.rows)
        named = type(column) is str
        if named:
            selected = schema.get(_search_name(column, budget))
            if selected is None:
                raise ValueError("Колонка дерева не найдена")
        elif type(column) is BSLValueTreeColumn:
            selected = next((item for item in self.items if item is column), None)
            if selected is None:
                raise ValueError("Колонка не принадлежит дереву")
        elif type(column) is Decimal:
            _search_scalar(column, budget)
            selected = self.items[_position(column, len(self.items))]
        else:
            raise TypeError("Ожидается колонка, имя или числовой индекс дерева")
        # DS6 establishes named non-last statements, not named-last lifetime.
        if named and len(self.items) == 1:
            if rows:
                raise ValueError("Удаление последней колонки по имени пока не подтверждено")
            # Preserve schema-only named-last legacy behavior until measured.
            self.items.remove(selected)
            selected._deleted = True
            return
        if len(self.items) == 1:
            for row in rows:
                row.cells.clear()
                row.rows.items.clear()
                row.rows._columns_clear_forward = "delete"
                row._deleted = True
            self.table.rows.items.clear()
            self.table._all_rows.clear()
        else:
            for row in rows:
                del row.cells[selected]
        self.items.remove(selected)
        selected._deleted = True
        selected._columns_clear_reset = True
        selected.name = selected.title = ""
        selected.width = Decimal(0)

    def move(self, *arguments):
        """Measured Linux column permutation; row/cell storage is untouched.

        A deleted owned column has source index -1. Destinations include Count,
        which is a no-op, as is every admitted deleted-column destination.
        Structural/resource guards are local policy, not native error claims.
        """
        if len(arguments) != 2:
            raise TypeError("Неверное количество параметров (Сдвинуть)")
        from yadinassi.execution.codegen.native_targets import LINUX_8_3_27_1508, current_native_target
        if current_native_target() != LINUX_8_3_27_1508:
            raise ValueError("Сдвиг колонок дерева для этой платформы пока не подтвержден")
        if (type(self) is not BSLValueTreeColumnCollection
                or type(self.table) is not BSLValueTree or self.table.columns is not self
                or type(self.items) is not list or len(self.items) > _MAX_COLUMNS):
            raise ValueError("Неверная коллекция колонок сдвига дерева")
        budget = _SearchBudget()
        schema, identities = {}, set()
        for item in self.items:
            budget.charge(1)
            if (type(item) is not BSLValueTreeColumn or item.table is not self.table
                    or item._deleted is not False or id(item) in identities):
                raise ValueError("Неверная колонка сдвига дерева")
            identities.add(id(item))
            name = _search_name(item.name, budget)
            if name in schema:
                raise ValueError("Повторное имя колонки сдвига дерева")
            schema[name] = item
        column, offset = arguments
        count = len(self.items)
        if type(column) is str:
            column = schema.get(_search_name(column, budget))
            if column is None:
                raise ValueError("Колонка сдвига дерева не найдена")
        if type(column) is BSLValueTreeColumn:
            if column.table is not self.table:
                raise ValueError("Колонка не принадлежит дереву")
            if column._deleted is True:
                position = -1
            elif column._deleted is False and id(column) in identities:
                position = next(i for i, item in enumerate(self.items) if item is column)
            else:
                raise ValueError("Колонка отсутствует в коллекции дерева")
        elif type(column) is Decimal:
            index = _move_number(column)
            # Reject huge exponents before int; truncate before the actual range
            # check, including the measured numeric selector -0.5 -> 0.
            if index.copy_abs() >= count + 1:
                raise IndexError("Индекс колонки дерева вне границ")
            position = int(index.to_integral_value(rounding=ROUND_DOWN))
            if not 0 <= position < count:
                raise IndexError("Индекс колонки дерева вне границ")
        else:
            raise TypeError("Ожидается колонка, имя или числовой индекс дерева")
        distance = _move_number(offset)
        # Source -1 permits distance Count+1. Fractions truncate first, without
        # permitting a huge Python integer allocation for an extreme exponent.
        if distance.copy_abs() >= count + 2:
            raise IndexError("Сдвиг колонки дерева вне границ")
        destination = position + int(distance.to_integral_value(rounding=ROUND_DOWN))
        if not 0 <= destination <= count:
            raise IndexError("Сдвиг колонки дерева вне границ")
        if position >= 0 and destination < count and destination != position:
            self.items.insert(destination, self.items.pop(position))

    def _bsl_proc_move(self, *arguments):
        # The Python-facing model continues to require its measured Number
        # representations; only generated BSL supplies ordinary int values.
        return self.move(*map(_bsl_tree_number, arguments))

    @property
    def _bsl_value_move(self):
        raise TypeError("Процедура не возвращает значение: Сдвинуть")

    def clear(self, *arguments):
        """Measured Linux Clear lifetime; validate before invalidating any object."""
        if arguments:
            raise TypeError("Неверное количество параметров (Очистить)")
        from yadinassi.execution.codegen.native_targets import LINUX_8_3_27_1508, current_native_target
        if current_native_target() != LINUX_8_3_27_1508:
            # Preserve the pre-existing target-independent empty/schema-only
            # behavior; new retained-object lifetime semantics are Linux-only.
            if self.table._all_rows and self.items:
                raise ValueError("Очистка колонок непустого дерева пока не подтверждена")
            for column in self.items:
                column._deleted = True
            self.items.clear()
            return
        if type(self) is not BSLValueTreeColumnCollection or type(self.table) is not BSLValueTree or self.table.columns is not self:
            raise ValueError("Неверная коллекция очистки дерева")
        rows = BSLValueTree._clear_graph(self.table)
        for row in rows:
            row.cells.clear()
            row.rows.items.clear()
            row.rows._columns_clear_forward = True
            row._deleted = True
        self.table.rows.items.clear()
        self.table._all_rows.clear()
        for column in self.items:
            column._deleted = True
            column._columns_clear_reset = True
            column.name = column.title = ""
            column.width = Decimal(0)
        self.items.clear()

    _bsl_proc_clear = clear

    @property
    def _bsl_value_clear(self):
        from yadinassi.execution.codegen.native_targets import LINUX_8_3_27_1508, current_native_target
        if current_native_target() == LINUX_8_3_27_1508:
            raise TypeError("Процедура не возвращает значение: Очистить")
        return self.clear

    def _bsl_proc_delete(self, *arguments):
        if len(arguments) > 1:
            raise TypeError("Слишком много фактических параметров (Удалить)")
        if not arguments:
            raise TypeError("Неподдерживаемое число аргументов (Удалить)")
        from yadinassi.execution.codegen.native_targets import LINUX_8_3_27_1508, current_native_target
        # Linux deletion already validates the touched graph. Other targets
        # use the ordinary schema mutation with the same domain admission.
        if current_native_target() != LINUX_8_3_27_1508:
            self.table._clear_graph()
        self.delete(_bsl_tree_number(arguments[0]))

    @property
    def _bsl_value_delete(self):
        from yadinassi.execution.codegen.native_targets import LINUX_8_3_27_1508, current_native_target
        if current_native_target() == LINUX_8_3_27_1508:
            raise TypeError("Процедура не возвращает значение: Удалить")
        return self._bsl_proc_delete

    def get_method(self, name):
        if name.casefold() in ("clear", "очистить", "delete", "удалить"):
            from yadinassi.execution.codegen.native_targets import LINUX_8_3_27_1508, current_native_target
            linux = current_native_target() == LINUX_8_3_27_1508
            function = self.clear if name.casefold() in ("clear", "очистить") else ((lambda *args: BSLValueTreeColumnCollection._delete_linux(self, *args)) if linux else self.delete)
            return HostFunction(name, function, returns_value=not linux)
        if name.casefold() in ("move", "сдвинуть"):
            return HostFunction(name, self.move, returns_value=False)
        return _method(name, {"count": self.count, "количество": self.count,
            "get": self.get, "получить": self.get, "find": self.find, "найти": self.find,
            "indexof": self.index_of, "индекс": self.index_of, "add": self.add, "добавить": self.add,
            "insert": self.insert, "вставить": self.insert, "delete": self.delete, "удалить": self.delete,
            "clear": self.clear, "очистить": self.clear})


class BSLValueTreeRow(BSLObject):
    __slotnames__ = []
    def __init__(self, collection):
        self.collection = collection
        self.tree = collection.tree
        self.parent = collection.parent
        if self.parent is None:
            self.depth = 0
        else:
            depth = self.parent.depth
            if type(depth) is not int:
                from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
                raise BoundaryViolation('invalid ValueTree parent depth')
            self.depth = depth + 1
            if self.depth > _MAX_DEPTH:
                raise ValueError("ДеревоЗначений: превышена глубина Yadinassi")
        # Immutable string defaults are shared; never allocate padded strings
        # once per row (which would bypass the bounded column-default budget).
        cells = {}
        for column in self.tree.columns.items:
            value = column.default
            description = column.value_type
            descriptor_fields = _cell_description_fields(description)
            kinds = descriptor_fields['types']
            if type(kinds) is not tuple or kinds:
                _check_default_enums(descriptor_fields, kinds)
            if type(value) is not str:
                if BSLTypeDescription.adjust_value is not _TREE_SCHEMA_ADJUST:
                    from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
                    raise BoundaryViolation('ValueTree cell default conversion changed')
                if (len(kinds) == 1 and kinds[0] is BSLType.DATE
                        and (_direct_descriptions.BSLDate is not _DIRECT_TREE_DATE_CLASS
                             or _DIRECT_TREE_DATE_CLASS.__init__ is not _DIRECT_TREE_DATE_INIT)):
                    from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
                    raise BoundaryViolation('ValueTree date default constructor changed')
                value = _default(description)
            cells[column] = value
        self.cells = cells
        self.rows = BSLValueTreeRowCollection(self.tree, self)
        self._deleted = False
        _direct_tree_record(self,self.tree,self.collection,self.parent,self.rows)

    def __str__(self):
        return "СтрокаДереваЗначений"

    def _live(self):
        if self._deleted:
            raise ValueError("Строка дерева удалена; доступ к отсоединенным строкам не поддерживается")

    def __iter__(self):
        self._live()
        return iter([self.cells[c] for c in self.tree.columns.items])

    def owner(self):
        self._live()
        return self.tree

    def level(self):
        return Decimal(self._level())

    def _level(self):
        self._live()
        return self.depth

    _bsl_value_owner = _bsl_proc_owner = owner
    _bsl_value_level = _bsl_proc_level = _bsl_value_уровень = _bsl_proc_уровень = _level

    def get(self, index):
        self._live()
        return self.cells[self.tree.columns.get(index)]

    def _bsl_value_get(self, index):
        # Python can inject a colliding key; indexing the dict would run its
        # equality hook. Inspect only this row before looking up the cell.
        self._check_direct_cell_keys()
        return self.get(index)

    def _check_direct_cell_keys(self, width=None):
        cells = self.cells
        if (type(cells) is not dict or (width is not None and len(cells) != width)
                or any(type(key) is not BSLValueTreeColumn or key.table is not self.tree for key in cells)):
            from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
            raise BoundaryViolation("foreign ValueTree cell key")

    _bsl_proc_get = _bsl_value_get

    def set(self, index, value):
        self._live()
        column = self.tree.columns.get(index)
        self.cells[column] = _adjust_cell(column, value)

    def _bsl_proc_set(self, index, value):
        self._check_direct_cell_keys()
        self.set(index, value)

    def get_index(self, index):
        self._live()
        return self.cells[self.tree.columns.get_index(index)]

    def set_index(self, index, value):
        self._live()
        column = self.tree.columns.get_index(index)
        self.cells[column] = _adjust_cell(column, value)

    def get_member(self, name):
        self._live()
        if name.casefold() in ("rows", "строки"):
            return self.rows
        if name.casefold() in ("parent", "родитель"):
            return self.parent
        return self.get_index(name)

    def set_member(self, name, value):
        if name.casefold() in ("rows", "строки", "parent", "родитель"):
            raise ValueError("Свойство строки дерева недоступно для записи")
        self.set_index(name, value)

    def get_method(self, name):
        return _method(name, {"get": self.get, "получить": self.get,
            "set": self.set, "установить": self.set, "owner": self.owner, "владелец": self.owner,
            "level": self._level, "уровень": self._level})


from yadinassi.execution.codegen.native_targets import current_embedded_resource_boundary


class _RowMethod:
    """Only this object exposes the boundary for embedded row operations."""

    __slots__ = ('operation', 'method', 'require_value')

    def __init__(self, operation, method, require_value):
        self.operation = operation
        self.method = method
        self.require_value = require_value

    def __get__(self, receiver, cls=None):
        if receiver is None:
            return self.method
        boundary = current_embedded_resource_boundary()
        if boundary is not None:
            from yadinassi.execution.direct.python_direct_value_tree import bind_embedded_rows_operation
            bound = bind_embedded_rows_operation(boundary, receiver, self.operation, self.require_value)
            if bound is not None:
                return bound
        return self.method.__get__(receiver, cls)


class BSLValueTreeRowCollection(BSLObject):
    __slotnames__ = []
    def __init__(self, tree, parent=None):
        self.tree = tree
        self.parent = parent
        self.items = []
        self._columns_clear_forward = False
        _direct_tree_record(self,tree,parent)

    def _clear_target(self, operation=None):
        """Only measured column-removal wrappers redirect their observed operations.

        The wrapper retains its Parent label; rows created through it belong to
        the active root collection. Ordinary Rows.Clear/Delete do not set this.
        """
        if type(self) is not BSLValueTreeRowCollection:
            raise ValueError("Неверная отсоединенная коллекция дерева")
        if self._columns_clear_forward is False:
            return None
        from yadinassi.execution.codegen.native_targets import LINUX_8_3_27_1508, current_native_target
        if current_native_target() != LINUX_8_3_27_1508:
            raise ValueError("Отсоединенные коллекции дерева для этой платформы пока не подтверждены")
        cause = self._columns_clear_forward
        delete_cause = type(cause) is str and cause == "delete"
        if delete_cause and operation not in ("count", "add", "parent"):
            raise ValueError("Эта операция отсоединенной коллекции после удаления пока не подтверждена")
        if ((cause is not True and not delete_cause)
                or not _clear_fields(self, {"tree", "parent", "items", "_columns_clear_forward"})
                or type(self.tree) is not BSLValueTree or type(self.parent) is not BSLValueTreeRow
                or self.parent.tree is not self.tree or self.parent.rows is not self
                or self.parent._deleted is not True):
            raise ValueError("Неверная отсоединенная коллекция дерева")
        root = self.tree.rows
        if (type(root) is not BSLValueTreeRowCollection or root is self
                or not _clear_fields(root, {"tree", "parent", "items", "_columns_clear_forward"})
                or root.tree is not self.tree or root.parent is not None
                or root._columns_clear_forward is not False or type(root.items) is not list
                or not _registry_owned(self.tree._all_rows,self.tree)
                or type(self.tree.columns) is not BSLValueTreeColumnCollection
                or self.tree.columns.table is not self.tree or type(self.tree.columns.items) is not list):
            raise ValueError("Неверная корневая коллекция дерева")
        BSLValueTree._budget(len(self.tree._all_rows), len(self.tree.columns.items))
        if len(root.items) > _MAX_ROWS:
            raise ValueError("ДеревоЗначений: превышен предел строк Yadinassi")
        BSLValueTree._clear_graph(self.tree)
        return root

    def _clear_defaults(self):
        """Validate rebuilt schema before existing root insertion reads defaults.

        Descriptors/qualifiers are normally immutable; these checks also reject
        corrupted host-created instances without evaluating their callbacks.
        Existing cell values are never inspected.
        """
        from yadinassi.types.type_qualifiers import (BSLNumberQualifiers, BSLStringQualifiers,
            BSLDateQualifiers, BSLBinaryDataQualifiers, BSLAllowedSign,
            BSLAllowedLength, BSLDateFractions)
        from yadinassi.temporal.dates import BSLDate
        budget = _SearchBudget()
        text_size = 0
        fields = {"types", "number_qualifiers", "string_qualifiers", "date_qualifiers", "binary_data_qualifiers"}
        def count(value, maximum):
            if type(value) is not Decimal:
                raise ValueError("Неверный квалификатор вставки дерева")
            _search_scalar(value, budget)
            if not 0 <= value <= maximum or value != value.to_integral_value():
                raise ValueError("Неверный квалификатор вставки дерева")
        for column in self.tree.columns.items:
            description = column.value_type
            if (type(description) is not BSLTypeDescription or not _clear_fields(description, fields)
                    or type(description.types) is not tuple or len(description.types) > 6
                    or any(type(kind) is not BSLType for kind in description.types)
                    or any(kind not in (BSLType.BOOLEAN, BSLType.STRING, BSLType.DATE,
                                        BSLType.NUMBER, BSLType.NULL, BSLType.UUID) for kind in description.types)
                    or len(set(description.types)) != len(description.types)):
                raise ValueError("Неверное описание типов вставки дерева")
            n, q, d, b = (description.number_qualifiers, description.string_qualifiers,
                           description.date_qualifiers, description.binary_data_qualifiers)
            if (type(n) is not BSLNumberQualifiers or type(q) is not BSLStringQualifiers
                    or type(d) is not BSLDateQualifiers or type(b) is not BSLBinaryDataQualifiers
                    or type(n.allowed_sign) is not BSLAllowedSign
                    or type(q.allowed_length) is not BSLAllowedLength
                    or type(b.allowed_length) is not BSLAllowedLength
                    or type(d.date_fractions) is not BSLDateFractions):
                raise ValueError("Неверные квалификаторы вставки дерева")
            count(n.digits, _MAX_NUMBER_DIGITS); count(n.fraction_digits, n.digits)
            count(q.length, _MAX_DEFAULT_TEXT); count(b.length, _MAX_DEFAULT_TEXT)
            default = column.default
            if type(default) is str:
                text_size += len(default)
                if text_size > _MAX_DEFAULT_TEXT:
                    raise ValueError("ДеревоЗначений: превышен предел значений по умолчанию")
            elif type(default) is BSLUUID:
                # Only the canonical zero UUID default of a UUID column.
                # Read the original slots, not a host attribute hook.
                try:
                    text = _UUID_TEXT.__get__(default, BSLUUID)
                except AttributeError:
                    text = None
                state = _UUID_DICT.__get__(default, BSLUUID)
                if (description.types != (BSLType.UUID,) or type(text) is not str
                        or text != _ZERO_UUID or type(state) is not dict or state):
                    raise ValueError("Неверное значение по умолчанию вставки дерева")
            elif (description.types == (BSLType.STRING,)
                    or not (default is None or default is NULL or type(default) is bool
                            or type(default) is Decimal or type(default) is BSLDate)):
                raise ValueError("Неверное значение по умолчанию вставки дерева")

    def __str__(self):
        return "КоллекцияСтрокДереваЗначений"

    def _live(self):
        if self.parent is not None:
            self.parent._live()

    def __iter__(self):
        self._live()
        return iter(self.items)

    def _bsl_value_count(self):
        target = BSLValueTreeRowCollection._clear_target(self, "count")
        if target is not None:
            return BSLValueTreeRowCollection._bsl_value_count(target)
        self._live()
        return len(self.items)

    def count(self):
        return Decimal(self._bsl_value_count())

    def get(self, index):
        target = BSLValueTreeRowCollection._clear_target(self)
        if target is not None:
            return BSLValueTreeRowCollection.get(target, index)
        self._live()
        row = self.items[_position(index, len(self.items))]
        if (type(row) is not BSLValueTreeRow or row.tree is not self.tree
                or row.collection is not self or row._deleted is not False
                or not _registered_row(self.tree._all_rows, self.tree, row)):
            from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
            raise BoundaryViolation('foreign or detached ValueTree row')
        return row

    _bsl_proc_count = _bsl_value_count
    get_index = get
    _bsl_value_get = _RowMethod('get', get, True)
    _bsl_proc_get = _RowMethod('get', get, False)

    def set_index(self, index, value):
        raise ValueError("Строки дерева недоступны для замены")

    def add(self):
        target = BSLValueTreeRowCollection._clear_target(self, "add")
        if target is not None:
            BSLValueTreeRowCollection._clear_defaults(self)
            return BSLValueTreeRowCollection.add(target)
        return self.insert(len(self.items))

    _bsl_value_add = _bsl_proc_add = _bsl_value_add_args = _bsl_proc_add_args = add

    def insert(self, index):
        target = BSLValueTreeRowCollection._clear_target(self)
        if target is not None:
            BSLValueTreeRowCollection._clear_defaults(self)
            return BSLValueTreeRowCollection.insert(target, index)
        self._live()
        position = _position(index, len(self.items), True)
        # Count and publish through the same owned registry entry. In
        # particular do not invoke registry.__len__ before its ABI check.
        state = _registry_state(self.tree._all_rows)
        if state[1]() is not self.tree:
            raise ValueError('Foreign ValueTree registry owner')
        self.tree._budget(len(state[2]) + 1, len(self.tree.columns.items))
        row = BSLValueTreeRow(self)
        _registry_store(state, row)
        self.items.insert(position, row)
        return row

    _bsl_value_insert = _RowMethod('insert', insert, True)
    _bsl_proc_insert = _RowMethod('insert', insert, False)

    def move(self, row, offset):
        """Reorder this receiver only; validate everything before the single move."""
        self._live()
        if type(self.items) is not list or len(self.items) > _MAX_ROWS:
            raise ValueError("ДеревоЗначений: неверная коллекция сдвига")
        count = len(self.items)
        if type(row) is BSLValueTreeRow:
            row._live()
            if row.collection is not self:
                raise ValueError("Строка не принадлежит коллекции дерева")
            position = next((i for i, candidate in enumerate(self.items) if candidate is row), None)
            if position is None:
                raise ValueError("Строка отсутствует в коллекции дерева")
        else:
            index = _move_number(row)
            # Native -0.5 rejects, unlike the independently measured offset -0.5.
            if not 0 <= index < count:
                raise IndexError("Индекс строки дерева вне границ")
            position = int(index.to_integral_value(rounding=ROUND_DOWN))
            row = self.items[position]
        if (type(row) is not BSLValueTreeRow or row.collection is not self
                or row.tree is not self.tree or row.parent is not self.parent or row._deleted):
            raise ValueError("Строка не принадлежит коллекции дерева")
        distance = _move_number(offset)
        # No valid destination can require this magnitude. Bound before int so
        # huge finite exponents cannot allocate huge Python integers.
        if distance.copy_abs() >= count:
            raise IndexError("Сдвиг строки дерева вне границ")
        destination = position + int(distance.to_integral_value(rounding=ROUND_DOWN))
        if not 0 <= destination < count:
            raise IndexError("Сдвиг строки дерева вне границ")
        if destination != position:
            self.items.insert(destination, self.items.pop(position))

    def _bsl_proc_move(self, row, offset):
        self.move(_bsl_tree_number(row), _bsl_tree_number(offset))

    def sort(self, *arguments):
        if not 1 <= len(arguments) <= 3:
            raise TypeError("Неверное количество параметров (Сортировать)")
        from .value_tree_sort import sort_rows
        sort_rows(self, arguments[0], arguments[1] if len(arguments) > 1 else False,
                  arguments[2] if len(arguments) > 2 else None)

    _bsl_proc_sort = sort

    @property
    def _bsl_value_sort(self):
        raise TypeError("Процедура не возвращает значение: Сортировать")

    def index_of(self, row):
        return self._index_of(row)

    def _bsl_value_indexof(self, row):
        return self._index_of(row, direct=True)

    _bsl_proc_indexof = _bsl_value_indexof

    def _index_of(self, row, *, admit=None, direct=False):
        self._live()
        if type(row) is not BSLValueTreeRow:
            raise TypeError("Ожидается строка дерева")
        for i, item in enumerate(self.items):
            if item is row:
                if admit is not None:
                    admit(row)
                elif direct:
                    from yadinassi.execution.direct.python_direct_value_tree import require_indexed_row
                    require_indexed_row(self, row)
                return Decimal(i)
        return Decimal(-1)

    def find(self, value, columns="", recursive=False):
        """First scalar match in row-major, optionally depth-first hierarchy order."""
        return self._find(value, columns, recursive)

    def _direct_find(self, value, columns="", recursive=False):
        return self._find(value, columns, recursive, direct=True)

    _bsl_value_find = _RowMethod('find', _direct_find, True)
    _bsl_proc_find = _RowMethod('find', _direct_find, False)

    def _find(self, value, columns="", recursive=False, *, admit=None, direct=False):
        self._live()
        budget = _SearchBudget()
        if direct or admit is not None:
            value = _bsl_tree_number(value)
            recursive = _bsl_tree_number(recursive)
        query_units = _search_scalar(value, budget)
        # Only the two measured scalar forms extend the Boolean domain here.
        # Keep FindRows' separately documented converter policy unchanged.
        if type(recursive) is not bool:
            kind = type(recursive)
            if kind is not Decimal and kind is not str:
                raise TypeError("ДеревоЗначений: неподдерживаемый флаг поиска")
            _search_scalar(recursive, budget)  # Before equality, including sNaN.
            if not ((kind is Decimal and recursive == Decimal(1))
                    or (kind is str and recursive == "True")):
                raise ValueError("ДеревоЗначений: неизмеренный флаг поиска")
            recursive = True
        if columns is None:
            columns = ""
        if type(columns) is not str:
            raise TypeError("ДеревоЗначений: ожидается список имен колонок")
        _search_scalar(columns, budget)  # Bound before splitting or stripping.
        if type(self.tree.columns.items) is not list or type(self.items) is not list:
            raise ValueError("Неверная коллекция поиска дерева")
        if len(self.tree.columns.items) > _MAX_COLUMNS or columns.count(',') >= _MAX_COLUMNS:
            raise ValueError("ДеревоЗначений: превышен предел колонок поиска Yadinassi")
        schema = {}
        for column in self.tree.columns.items:
            if type(column) is not BSLValueTreeColumn or column.table is not self.tree or column._deleted:
                raise ValueError("Колонка не принадлежит дереву поиска")
            schema[_search_name(column.name, budget)] = column
        if columns == "":
            selected = list(self.tree.columns.items)
        else:
            names = []
            for part in columns.split(','):
                name = part.strip()
                if name:
                    names.append(name)
            if not names:
                raise ValueError("ДеревоЗначений: пустой список имен пока не поддерживается")
            selected = []
            seen = set()
            for name in names:
                column = schema.get(_search_name(name, budget))
                if column is None:
                    raise ValueError("Колонка поиска дерева не найдена")
                # Duplicate names do not repeat work or alter row selection.
                if id(column) not in seen:
                    seen.add(id(column))
                    selected.append(column)
        if not selected:
            return None
        pending = [(self, iter(self.items))]
        visited = cells = 0
        while pending:
            collection, iterator = pending[-1]
            try:
                row = next(iterator)
            except StopIteration:
                pending.pop()
                continue
            visited += 1
            cells += len(selected)
            if visited > _MAX_ROWS or cells > _MAX_CELLS:
                raise ValueError("ДеревоЗначений: превышен предел ресурсов поиска Yadinassi")
            budget.charge(1)
            if admit is not None:
                admit(collection, len(pending) - 1, row)
            if type(row) is not BSLValueTreeRow or row.tree is not self.tree or row.collection is not collection:
                if direct:
                    from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
                    raise BoundaryViolation('foreign ValueTree search row')
                raise ValueError("Строка не принадлежит коллекции поиска дерева")
            row._live()
            if direct:
                row._check_direct_cell_keys(len(self.tree.columns.items))
            if type(row.cells) is not dict:
                raise ValueError("Неверные ячейки строки поиска дерева")
            if type(row.depth) is not int or not 0 <= row.depth <= _MAX_DEPTH:
                raise ValueError("ДеревоЗначений: превышена глубина поиска Yadinassi")
            values = []
            for column in selected:
                cell = row.cells[column]
                if (direct or admit is not None) and type(cell) is int:
                    cell = _bsl_tree_number(cell)
                _search_scalar(cell, budget)
                budget.charge(query_units)
                values.append(cell)
            if any(equal(cell, value) for cell in values):
                return row
            if recursive:
                children = row.rows
                if admit is not None:
                    admit(children, len(pending))
                if (type(children) is not BSLValueTreeRowCollection
                        or children.tree is not self.tree or children.parent is not row
                        or type(children.items) is not list):
                    raise ValueError("Неверная дочерняя коллекция поиска дерева")
                if children.items:
                    if len(pending) >= _MAX_DEPTH + 1:
                        raise ValueError("ДеревоЗначений: превышена глубина поиска Yadinassi")
                    pending.append((children, iter(children.items)))
        return None

    def find_rows(self, filters, recursive=False):
        """Native-backed scalar search; membership snapshot, shared live rows."""
        return self._find_rows(filters, recursive)

    def _bsl_value_findrows(self, filters, recursive=False):
        return self._find_rows(filters, recursive, direct=True)

    _bsl_proc_findrows = _bsl_value_findrows

    def _find_rows(self, filters, recursive=False, *, admit=None, direct=False):
        self._live()
        if type(filters) is BSLStructure:
            fields = filters._items
        elif direct:
            from yadinassi.execution.codegen.direct_structure import _DirectStructure
            if type(filters) is not _DirectStructure:
                raise TypeError("Ожидается Структура отбора")
            fields = filters
        else:
            raise TypeError("Ожидается Структура отбора")
        if len(fields) > _MAX_COLUMNS or len(self.tree.columns.items) > _MAX_COLUMNS:
            raise ValueError("ДеревоЗначений: превышен предел колонок поиска Yadinassi")
        budget = _SearchBudget()
        if direct or admit is not None:
            recursive = _bsl_tree_number(recursive)
        recursive = _search_recursive(recursive, budget)
        if direct and (BSLArray is not _DIRECT_TREE_ARRAY_CLASS
                       or _DIRECT_TREE_ARRAY_CLASS.__init__ is not _DIRECT_TREE_ARRAY_INIT):
            from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
            raise BoundaryViolation('ValueTree result array constructor changed')
        result = BSLArray()
        if not fields:
            return result

        # Resolve every field before any empty-receiver shortcut or cell scan.
        # This temporary schema map is not a row index; hierarchy determines order.
        columns = {_search_name(column.name, budget): column
                   for column in self.tree.columns.items}
        selected = []
        for name, value in dict.values(fields):
            key = _search_name(name, budget)
            column = columns.get(key)
            if column is None:
                raise ValueError("Колонка поиска дерева не найдена")
            if (direct or admit is not None) and type(value) is int:
                value = _bsl_tree_number(value)
            selected.append((column, value))
        prepared = [(column, value, _search_scalar(value, budget))
                    for column, value in selected]

        # Iterator frames, not recursion or the insertion-order _all_rows registry.
        pending = [(self, iter(self.items))]
        visited = cells = 0
        while pending:
            collection, iterator = pending[-1]
            try:
                row = next(iterator)
            except StopIteration:
                pending.pop()
                continue
            visited += 1
            cells += len(prepared)
            if visited > _MAX_ROWS or cells > _MAX_CELLS:
                raise ValueError("ДеревоЗначений: превышен предел ресурсов поиска Yadinassi")
            budget.charge(1)
            if admit is not None:
                admit(collection, len(pending) - 1, row)
            if type(row) is not BSLValueTreeRow or row.tree is not self.tree or row.collection is not collection:
                raise ValueError("Строка не принадлежит коллекции поиска дерева")
            row._live()
            if direct:
                row._check_direct_cell_keys(len(columns))
            if row.depth > _MAX_DEPTH:
                raise ValueError("ДеревоЗначений: превышена глубина поиска Yadinassi")
            values = []
            # Validate ALL selected cells before conjunction short-circuiting.
            # Charge both operands before equality, including repeated query text.
            for column, query, units in prepared:
                value = row.cells[column]
                if (direct or admit is not None) and type(value) is int:
                    value = _bsl_tree_number(value)
                _search_scalar(value, budget)
                budget.charge(units)
                values.append(value)
            if all(equal(value, query) for value, (_, query, _) in zip(values, prepared)):
                result.items.append(row)
            if recursive:
                children = row.rows
                if admit is not None:
                    admit(children, len(pending))
                if children.items:
                    if len(pending) >= _MAX_DEPTH + 1:
                        raise ValueError("ДеревоЗначений: превышена глубина поиска Yadinassi")
                    pending.append((children, iter(children.items)))
        return result

    def load_column(self, source, column):
        """Load the local prefix only; resource limits are local Yadinassi policy."""
        if type(source) is not BSLArray:
            raise TypeError("ДеревоЗначений: источник загрузки должен быть Массивом")
        self._load_column(source.items, column)

    def _bsl_proc_loadcolumn(self, source, column):
        if type(source) is BSLArray:
            source = source.items
        elif type(source) is not PlainArray:
            raise TypeError("ДеревоЗначений: источник загрузки должен быть Массивом")
        self._load_column(source, _bsl_tree_number(column), direct=True)

    def _load_column(self, items, column, *, direct=False):
        self._live()
        if type(items) not in (list, PlainArray) or len(items) > _MAX_ROWS:
            raise ValueError("ДеревоЗначений: источник вне границ загрузки Yadinassi")
        columns = self.tree.columns.items
        if type(columns) is not list or type(self.items) is not list:
            raise ValueError("Неверная коллекция загрузки дерева")
        if len(columns) > _MAX_COLUMNS or len(self.items) > _MAX_ROWS:
            raise ValueError("ДеревоЗначений: превышен предел загрузки Yadinassi")
        budget = _SearchBudget()
        kind = type(column)
        if kind is str:
            key = _search_name(column, budget)
        elif kind is Decimal:
            _search_scalar(column, budget)  # Bound before numeric comparison/conversion.
            # Native 0.5/1.5/1.9/-0.5 witnesses select 0/1/1/0. This
            # method-local conversion does not change other tree index rules.
            integral = column.to_integral_value(rounding=ROUND_DOWN)
            if not 0 <= integral < len(columns):
                raise IndexError("Индекс колонки дерева вне границ")
            index = int(integral)  # Convert only after the bounded schema check.
        elif kind is not BSLValueTreeColumn:
            raise TypeError("ДеревоЗначений: неподдерживаемый селектор колонки")
        selected = None
        for position, candidate in enumerate(columns):
            if (type(candidate) is not BSLValueTreeColumn
                    or candidate.table is not self.tree or candidate._deleted):
                raise ValueError("Колонка не принадлежит дереву загрузки")
            if kind is str:
                matches = _search_name(candidate.name, budget) == key
            elif kind is Decimal:
                matches = position == index
            else:
                matches = candidate is column
            if matches:
                selected = candidate
        # Resolve before empty-receiver shortcuts: unknown columns still fail.
        if selected is None:
            raise ValueError("Колонка загрузки дерева не найдена")
        width = len(columns)
        for position in range(min(len(items), len(self.items))):
            row = self.items[position]
            if (type(row) is not BSLValueTreeRow or row.tree is not self.tree
                    or row.collection is not self):
                raise ValueError("Строка не принадлежит коллекции загрузки дерева")
            row._live()
            if direct:
                row._check_direct_cell_keys(width)
            if type(row.cells) is not dict or selected not in row.cells:
                raise ValueError("Неверные ячейки строки загрузки дерева")
            # Existing cell conversion; untyped cells retain object references.
            # Sequential writes on converter failure are local policy, not a
            # native partial-error guarantee from the 45 measured cases.
            # Do not inspect excess source entries or descend into child rows.
            row.cells[selected] = _adjust_cell(selected, items[position])

    def total(self, column, recursive=False):
        """Native32-backed totals; limits and corrupt-graph rejection are local policy."""
        return self._total(column, recursive)

    def _bsl_value_total(self, column, recursive=False):
        return self._total(_bsl_tree_number(column), _bsl_tree_number(recursive),
                           direct=True)

    _bsl_proc_total = _bsl_value_total

    def _total(self, column, recursive=False, *, admit=None, direct=False):
        if (type(self.tree) is not BSLValueTree
                or (self.parent is not None and type(self.parent) is not BSLValueTreeRow)):
            raise ValueError("ДеревоЗначений: неверный получатель итога")
        self._live()
        if self.parent is None:
            if self.tree.rows is not self:
                raise ValueError("ДеревоЗначений: посторонний корневой получатель итога")
        elif (self.parent.tree is not self.tree or self.parent.rows is not self
              or type(self.parent.depth) is not int or not 0 <= self.parent.depth <= _MAX_DEPTH):
            raise ValueError("ДеревоЗначений: посторонний дочерний получатель итога")
        budget = _SearchBudget()
        if admit is not None:
            column = _bsl_tree_number(column)
            recursive = _bsl_tree_number(recursive)
        if type(recursive) is not bool:
            kind = type(recursive)
            if kind is not Decimal and kind is not str:
                raise TypeError("ДеревоЗначений: неподдерживаемый флаг итога")
            _search_scalar(recursive, budget)
            if not ((kind is Decimal and recursive == Decimal(1))
                    or (kind is str and recursive == "True")):
                raise ValueError("ДеревоЗначений: неизмеренный флаг итога")
            recursive = True
        columns = self.tree.columns.items
        if (type(columns) is not list or type(self.items) is not list
                or len(columns) > _MAX_COLUMNS or len(self.items) > _MAX_ROWS):
            raise ValueError("ДеревоЗначений: неверная коллекция итога")
        kind = type(column)
        if kind is str:
            key = _search_name(column, budget)
        elif kind is Decimal:
            _search_scalar(column, budget)
            # Total witnesses0,.5,-.5 select0. Unlike Move, range-check after
            # truncation toward zero; other methods keep their own contracts.
            integral = column.to_integral_value(rounding=ROUND_DOWN)
            if not 0 <= integral < len(columns):
                raise IndexError("Индекс колонки итога вне границ")
            index = int(integral)
        elif kind is not BSLValueTreeColumn:
            raise TypeError("ДеревоЗначений: неподдерживаемый селектор итога")
        selected = None
        for position, candidate in enumerate(columns):
            if (type(candidate) is not BSLValueTreeColumn
                    or candidate.table is not self.tree or candidate._deleted):
                raise ValueError("ДеревоЗначений: чужая колонка итога")
            matches = (_search_name(candidate.name, budget) == key if kind is str
                       else position == index if kind is Decimal else candidate is column)
            if matches:
                if selected is not None:
                    raise ValueError("ДеревоЗначений: неоднозначная колонка итога")
                selected = candidate
        if selected is None:
            raise ValueError("Колонка итога не найдена")
        description = selected.value_type
        if type(description) is not BSLTypeDescription:
            raise TypeError("ДеревоЗначений: неверное описание типа итога")
        types = description.types
        if type(types) is not tuple or len(types) > 2 or any(type(t) is not BSLType for t in types):
            raise TypeError("ДеревоЗначений: неподдерживаемое описание типа итога")
        kinds = frozenset(types)
        if kinds not in (frozenset(), frozenset((BSLType.NUMBER,)),
                         frozenset((BSLType.STRING,)), frozenset((BSLType.BOOLEAN,)),
                         frozenset((BSLType.NUMBER, BSLType.STRING)),
                         frozenset((BSLType.STRING, BSLType.BOOLEAN))):
            raise ValueError("ДеревоЗначений: итог этого описания типов пока не измерен")
        undefined = kinds == frozenset((BSLType.STRING, BSLType.BOOLEAN))
        numbers = []
        pending = [(self, iter(self.items))]
        seen = set()
        while pending:
            collection, iterator = pending[-1]
            try:
                row = next(iterator)
            except StopIteration:
                pending.pop()
                continue
            budget.charge(1)
            if len(seen) >= min(_MAX_ROWS, _MAX_CELLS) or id(row) in seen:
                raise ValueError("ДеревоЗначений: цикл или предел строк итога")
            if admit is not None:
                admit(collection, len(pending) - 1, row)
            if (type(row) is not BSLValueTreeRow or row.tree is not self.tree
                    or row.collection is not collection or row.parent is not collection.parent):
                raise ValueError("ДеревоЗначений: чужая строка итога")
            row._live()
            if direct:
                row._check_direct_cell_keys(len(columns))
            parent = collection.parent
            if parent is not None and (type(parent.depth) is not int or not 0 <= parent.depth < _MAX_DEPTH):
                raise ValueError("ДеревоЗначений: неверная глубина родителя итога")
            expected_depth = 0 if parent is None else parent.depth + 1
            if (type(row.depth) is not int or row.depth != expected_depth or row.depth > _MAX_DEPTH
                    or type(row.cells) is not dict or selected not in row.cells):
                raise ValueError("ДеревоЗначений: неверная строка итога")
            seen.add(id(row))
            cell = row.cells[selected]
            if not undefined:
                if kinds == frozenset((BSLType.STRING,)):
                    if type(cell) is not str:
                        raise TypeError("ДеревоЗначений: нестроковая ячейка итога")
                    _search_scalar(cell, budget)
                    value = _number_value(cell)
                elif kinds == frozenset((BSLType.BOOLEAN,)):
                    if type(cell) is not bool:
                        raise TypeError("ДеревоЗначений: небулева ячейка итога")
                    value = Decimal(int(cell))
                elif type(cell) is Decimal:
                    value = cell
                elif (direct or admit is not None) and type(cell) is int:
                    value = _bsl_tree_number(cell)
                elif kinds == frozenset((BSLType.NUMBER,)):
                    raise TypeError("ДеревоЗначений: нечисловая ячейка итога")
                else:
                    value = None  # Numeric-only untyped/composite policy; no object hooks.
                if value is not None:
                    _search_scalar(value, budget)  # Bound coefficient before as_tuple().
                    if abs(value.adjusted()) > 4096:
                        raise ValueError("ДеревоЗначений: предел числа итога Yadinassi")
                    numbers.append(value)
            if recursive:
                children = row.rows
                if admit is not None:
                    admit(children, len(pending))
                if (type(children) is not BSLValueTreeRowCollection or children.tree is not self.tree
                        or children.parent is not row or type(children.items) is not list
                        or len(children.items) > _MAX_ROWS):
                    raise ValueError("ДеревоЗначений: неверная дочерняя коллекция итога")
                if children.items:
                    if len(pending) >= _MAX_DEPTH + 1:
                        raise ValueError("ДеревоЗначений: предел глубины итога Yadinassi")
                    pending.append((children, iter(children.items)))
        if undefined:
            return None
        if not numbers:
            return Decimal(0)
        precision = (max(v.adjusted() for v in numbers) - min(v.as_tuple().exponent for v in numbers)
                     + 1 + len(str(len(numbers))))
        if precision > _MAX_TOTAL_PRECISION:
            raise ValueError("ДеревоЗначений: предел точности итога Yadinassi")
        budget.charge(len(numbers) * max(1, precision))
        # Reuse only existing exact arithmetic, never Table/GroupBy type policy.
        # A fresh Context isolates every ambient flag/trap/rounding/exponent limit.
        from .value_table_group import _sum
        with localcontext(Context(prec=max(1, precision), Emax=999999, Emin=-999999)):
            return _sum(numbers)

    def unload_column(self, column):
        """Local-row value snapshot; cells are shared, array membership is not."""
        return self._unload_column(column)

    def _bsl_value_unloadcolumn(self, column):
        return self._unload_column(_bsl_tree_number(column), direct=True)

    _bsl_proc_unloadcolumn = _bsl_value_unloadcolumn

    def _unload_column(self, column, *, admit=None, direct=False):
        self._live()
        columns = self.tree.columns.items
        if type(columns) is not list or type(self.items) is not list:
            raise ValueError("Неверная коллекция выгрузки дерева")
        if len(columns) > _MAX_COLUMNS or len(self.items) > _MAX_ROWS:
            raise ValueError("ДеревоЗначений: превышен предел выгрузки Yadinassi")
        budget = _SearchBudget()
        if admit is not None:
            column = _bsl_tree_number(column)
        kind = type(column)
        if kind is str:
            key = _search_name(column, budget)
        elif kind is Decimal:
            _search_scalar(column, budget)  # Bound before numeric comparison/conversion.
            # Native 0.5/1.5/1.9/-0.5 witnesses select 0/1/1/0. This
            # method-local conversion does not change other tree index rules.
            integral = column.to_integral_value(rounding=ROUND_DOWN)
            if not 0 <= integral < len(columns):
                raise IndexError("Индекс колонки дерева вне границ")
            index = int(integral)  # Convert only after the bounded schema check.
        elif kind is not BSLValueTreeColumn:
            raise TypeError("ДеревоЗначений: неподдерживаемый селектор колонки")
        selected = None
        for position, candidate in enumerate(columns):
            if (type(candidate) is not BSLValueTreeColumn
                    or candidate.table is not self.tree or candidate._deleted):
                raise ValueError("Колонка не принадлежит дереву выгрузки")
            if kind is str:
                matches = _search_name(candidate.name, budget) == key
            elif kind is Decimal:
                matches = position == index
            else:
                matches = candidate is column
            if matches:
                selected = candidate
        # Resolve before empty-receiver shortcuts: unknown columns still fail.
        if selected is None:
            raise ValueError("Колонка выгрузки дерева не найдена")
        result = BSLArray()
        for row in self.items:
            if admit is not None:
                admit(self, 0, row)
            if (type(row) is not BSLValueTreeRow or row.tree is not self.tree
                    or row.collection is not self):
                raise ValueError("Строка не принадлежит коллекции выгрузки дерева")
            row._live()
            if direct:
                row._check_direct_cell_keys(len(columns))
            if type(row.cells) is not dict:
                raise ValueError("Неверные ячейки строки выгрузки дерева")
            # Opaque references: no equality, copying, conversion or descendant walk.
            result.items.append(row.cells[selected])
        return result

    def _remove_subtrees(self, roots):
        pending = list(roots)
        while pending:
            row = pending.pop()
            pending.extend(row.rows.items)
            row.rows.items.clear()
            row.cells.clear()
            row._deleted = True
            del self.tree._all_rows[row]

    def delete(self, row):
        self._live()
        if type(row) is not BSLValueTreeRow:
            row = self.get(row)
        if row.collection is not self or row._deleted:
            raise ValueError("Строка не принадлежит коллекции")
        self.items.remove(row)
        self._remove_subtrees([row])

    _bsl_proc_delete = delete

    def clear(self):
        target = BSLValueTreeRowCollection._clear_target(self)
        if target is not None:
            return BSLValueTreeRowCollection.clear(target)
        self._live()
        self._remove_subtrees(self.items)
        self.items.clear()

    def _bsl_proc_clear(self):
        target = self._clear_target()
        if target is not None:
            return target._bsl_proc_clear()
        tree = self.tree
        if (type(tree) is not BSLValueTree
                or (self.parent is None and tree.rows is not self)
                or (self.parent is not None and (type(self.parent) is not BSLValueTreeRow
                    or self.parent.rows is not self or self.parent.tree is not tree))
                or (entries := _registry_owned_entries(tree._all_rows, tree)) is None):
            raise ValueError("Неверная коллекция очистки строк")

        self._live()

        # Validate only this collection and its descendants before detaching
        # them; no walk through siblings, columns or opaque cell values.
        removed = []
        seen = set()
        pending = [self]
        while pending:
            collection = pending.pop()
            if type(collection.items) is not list or len(collection.items) > _MAX_ROWS:
                raise ValueError("Неверная коллекция очистки строк")
            for row in collection.items:
                identity = id(row)
                saved = entries.get(identity)
                if (type(row) is not BSLValueTreeRow or identity in seen
                        or len(seen) >= _MAX_ROWS or row.collection is not collection
                        or row.parent is not collection.parent or row.tree is not tree
                        or row._deleted is not False or type(saved) is not ref or saved() is not row
                        or type(row.cells) is not dict or type(row.rows) is not BSLValueTreeRowCollection
                        or row.rows.tree is not tree or row.rows.parent is not row
                        or row.rows._columns_clear_forward is not False):
                    raise ValueError("Неверная строка очистки дерева")
                seen.add(identity)
                removed.append(row)
                pending.append(row.rows)

        for row in removed:
            row.rows.items.clear()
            row.cells.clear()
            row._deleted = True
            del tree._all_rows[row]
        self.items.clear()

    def get_member(self, name):
        if name.casefold() in ("parent", "родитель") and BSLValueTreeRowCollection._clear_target(self, "parent") is not None:
            return self.parent
        self._live()
        if name.casefold() in ("parent", "родитель"):
            return self.parent
        return super().get_member(name)

    def get_method(self, name):
        if name.casefold() in ("sort", "сортировать"):
            return HostFunction(name, self.sort, returns_value=False)
        if name.casefold() in ("move", "сдвинуть"):
            return HostFunction(name, self.move, returns_value=False)
        if name.casefold() in ("loadcolumn", "загрузитьколонку"):
            return HostFunction(name, self.load_column, returns_value=False)
        return _method(name, {"count": self.count, "количество": self.count,
            "get": self.get, "получить": self.get, "indexof": self.index_of, "индекс": self.index_of,
            "find": self.find, "найти": self.find,
            "findrows": self.find_rows, "найтистроки": self.find_rows,
            "unloadcolumn": self.unload_column, "выгрузитьколонку": self.unload_column,
            "total": self.total, "итог": self.total,
            "add": self.add, "добавить": self.add, "insert": self.insert, "вставить": self.insert,
            "delete": self.delete, "удалить": self.delete, "clear": self.clear, "очистить": self.clear})


class BSLValueTree(BSLObject):
    __slotnames__ = []
    def __init__(self):
        self._all_rows = _RowRegistry(self)
        self.columns = BSLValueTreeColumnCollection(self)
        self.rows = BSLValueTreeRowCollection(self)
        _direct_tree_record(self,self.columns,self.rows,self._all_rows)

    def __str__(self):
        return "ДеревоЗначений"

    @staticmethod
    def _budget(rows, columns):
        if rows > _MAX_ROWS or columns > _MAX_COLUMNS or rows * columns > _MAX_CELLS:
            raise ValueError("ДеревоЗначений: превышен предел ресурсов Yadinassi")

    def get_member(self, name):
        if name.casefold() in ("columns", "колонки"):
            return self.columns
        if name.casefold() in ("rows", "строки"):
            return self.rows
        return super().get_member(name)


    def _clear_graph(self):
        """Bounded structural preflight, never inspecting or converting cell values."""
        if (type(self) is not BSLValueTree or not _clear_fields(self, {"_all_rows", "columns", "rows"})
                or type(self.columns) is not BSLValueTreeColumnCollection
                or self.columns.table is not self or type(self.columns.items) is not list
                or type(self.rows) is not BSLValueTreeRowCollection or self.rows.tree is not self
                or self.rows.parent is not None or self.rows._columns_clear_forward is not False
                or type(self.rows.items) is not list
                or (entries := _registry_owned_entries(self._all_rows,self)) is None):
            raise ValueError("Неверная структура очистки дерева")
        columns = self.columns.items
        BSLValueTree._budget(len(entries), len(columns))
        budget = _SearchBudget()
        column_ids = set()
        for column in columns:
            budget.charge(1)
            if (type(column) is not BSLValueTreeColumn or column.table is not self
                    or column._deleted is not False or id(column) in column_ids):
                raise ValueError("Неверная колонка очистки дерева")
            column_ids.add(id(column))
        ordered, seen = [], set()
        pending = [(self.rows, 0)]
        while pending:
            collection, depth = pending.pop()
            if (type(collection.items) is not list or len(collection.items) > _MAX_ROWS
                    or collection._columns_clear_forward is not False or (collection.items and depth > _MAX_DEPTH)):
                raise ValueError("Неверная коллекция очистки дерева")
            budget.charge(len(collection.items))
            for row in collection.items:
                if (type(row) is not BSLValueTreeRow or id(row) in seen
                        or row.tree is not self or row.collection is not collection
                        or row.parent is not collection.parent or row._deleted is not False
                        or type(row.depth) is not int or row.depth != depth
                        or type(row.cells) is not dict or len(row.cells) != len(columns)
                        or type(row.rows) is not BSLValueTreeRowCollection
                        or row.rows.tree is not self or row.rows.parent is not row):
                    raise ValueError("Неверная строка очистки дерева")
                budget.charge(len(row.cells))
                if any(type(key) is not BSLValueTreeColumn or id(key) not in column_ids for key in row.cells):
                    raise ValueError("Неверные ячейки очистки дерева")
                seen.add(id(row)); ordered.append(row)
                BSLValueTree._budget(len(ordered), len(columns))
                pending.append((row.rows, depth + 1))
        if not _registry_matches_graph(self._all_rows, self, seen):
            raise ValueError("Неверный реестр очистки дерева")
        return ordered

    def copy(self, *args):
        """Native-backed structural copy; cell values stay shared references.

        Resource limits and corrupt-host-graph rejection are local policy.
        Preflight is iterative and never invokes a cell's equality/conversion/
        cloning hooks. No source object is modified, including on failure.
        """
        return self._copy(*args)

    _bsl_value_copy = _bsl_proc_copy = copy

    def _copy(self, *args, admit=None):
        if args:
            raise TypeError("Слишком много параметров (Скопировать)")
        if (type(self) is not BSLValueTree
                or type(self.columns) is not BSLValueTreeColumnCollection
                or self.columns.table is not self or type(self.columns.items) is not list
                or (entries := _registry_owned_entries(self._all_rows,self)) is None
                or type(self.rows) is not BSLValueTreeRowCollection
                or self.rows.tree is not self or self.rows.parent is not None
                or self.rows._columns_clear_forward is not False
                or type(self.rows.items) is not list):
            raise ValueError("ДеревоЗначений: неверный источник копирования")
        columns = self.columns.items
        BSLValueTree._budget(len(entries), len(columns))
        column_ids, names = set(), set()
        text_size = default_size = 0
        width_budget = _SearchBudget()
        for column in columns:
            if (type(column) is not BSLValueTreeColumn or column.table is not self
                    or column._deleted is not False or id(column) in column_ids
                    or type(column.name) is not str or type(column.title) is not str
                    or type(column.value_type) is not BSLTypeDescription
                    or type(column.width) is not Decimal):
                raise ValueError("ДеревоЗначений: неверная колонка копирования")
            # Bound coefficient work before comparisons/integral conversion,
            # including an in-range value with excessive trailing zero digits.
            _search_scalar(column.width, width_budget)
            if not 0 <= column.width <= 2 ** 32 - 1 or column.width != column.width.to_integral_value():
                raise ValueError("ДеревоЗначений: неверная ширина колонки копирования")
            text_size += len(column.name) + len(column.title)
            default_size += len(column.default) if type(column.default) is str else 0
            if text_size > _MAX_COPY_TEXT or default_size > _MAX_DEFAULT_TEXT:
                raise ValueError("ДеревоЗначений: превышен предел текста копирования Yadinassi")
            key = column.name.casefold()
            text_size += len(key)
            if text_size > _MAX_COPY_TEXT or (key and key in names):
                raise ValueError("ДеревоЗначений: неверные имена колонок копирования")
            names.add(key); column_ids.add(id(column))
        if len(self.rows.items) > _MAX_ROWS:
            raise ValueError("ДеревоЗначений: превышен предел строк копирования Yadinassi")
        ordered, seen = [], set()
        pending = [(self.rows, iter(self.rows.items), 0)]
        while pending:
            collection, iterator, depth = pending[-1]
            try:
                row = next(iterator)
            except StopIteration:
                pending.pop()
                continue
            if admit is not None:
                admit(row)
            if (type(row) is not BSLValueTreeRow or id(row) in seen
                    or row.tree is not self or row.collection is not collection
                    or row.parent is not collection.parent or row._deleted is not False
                    or type(row.depth) is not int or row.depth != depth or depth > _MAX_DEPTH
                    or type(row.cells) is not dict or len(row.cells) != len(columns)
                    or type(row.rows) is not BSLValueTreeRowCollection
                    or row.rows.tree is not self or row.rows.parent is not row
                    or row.rows._columns_clear_forward is not False
                    or type(row.rows.items) is not list or len(row.rows.items) > _MAX_ROWS):
                raise ValueError("ДеревоЗначений: неверная структура копирования")
            # Inspect key types/identity before any cell dictionary lookup: a
            # hostile foreign key must never get an equality callback.
            if any(type(key) is not BSLValueTreeColumn or id(key) not in column_ids for key in row.cells):
                raise ValueError("ДеревоЗначений: неверные ячейки копирования")
            BSLValueTree._budget(len(ordered) + 1, len(columns))
            seen.add(id(row)); ordered.append(row)
            if row.rows.items:
                if depth >= _MAX_DEPTH:
                    raise ValueError("ДеревоЗначений: превышена глубина копирования Yadinassi")
                pending.append((row.rows, iter(row.rows.items), depth + 1))
        if not _registry_matches_graph(self._all_rows, self, seen):
            raise ValueError("ДеревоЗначений: неверный реестр строк копирования")
        result = BSLValueTree()
        new_columns = []
        for column in columns:
            cloned = BSLValueTreeColumn(result, column.name, column.value_type, column.title, column.width)
            cloned.default = column.default
            new_columns.append(cloned)
        result.columns.items = new_columns
        rows = {}
        for row in ordered:
            parent = None if row.parent is None else rows[row.parent]
            collection = result.rows if parent is None else parent.rows
            # Copy already validated cell slots directly; running ordinary Add
            # would manufacture defaults/coerce values before replacing them.
            cloned = object.__new__(BSLValueTreeRow)
            cloned.collection, cloned.tree, cloned.parent = collection, result, parent
            cloned.depth, cloned._deleted = row.depth, False
            cloned.cells = {new: row.cells[old] for old, new in zip(columns, new_columns)}
            cloned.rows = BSLValueTreeRowCollection(result, cloned)
            _direct_tree_record(cloned,result,collection,parent,cloned.rows)
            collection.items.append(cloned)
            result._all_rows[cloned] = None
            rows[row] = cloned
        return result

    def get_method(self, name):
        return _method(name, {"copy": self.copy, "скопировать": self.copy})

# Capture at definition time, before a direct bridge can be imported lazily.
_DIRECT_TREE_CLASSES=(BSLValueTree,BSLValueTreeRowCollection,BSLValueTreeRow,
                      BSLValueTreeColumnCollection,BSLValueTreeColumn)
_DIRECT_TREE_CLASS_ABI=tuple((cls,cls.__mro__,tuple(vars(cls).items())) for cls in _DIRECT_TREE_CLASSES)
_DIRECT_TREE_BASE_ABI=tuple((cls,cls.__mro__,tuple((name,value) for name,value in vars(cls).items() if name!='__slotnames__'))
                           for cls in (BSLObject,BSLValueTableColumn,BSLValueTableColumnCollection))
_DIRECT_TREE_BINDINGS=tuple((name,value) for name,value in tuple(globals().items())
                           if callable(value) and not name.startswith('__'))+(('_DIRECT_TREE_ORIGINS',_DIRECT_TREE_ORIGINS),)
_DIRECT_TREE_LIMITS=tuple((name,value) for name,value in tuple(globals().items()) if name.startswith('_MAX_') and type(value) is int)

# Definition-time schema hooks: the lazy direct bridge must not bless patches.
from yadinassi.types import type_qualifiers as _direct_qualifiers
_DIRECT_TREE_SCHEMA_CLASSES = (BSLTypeDescription,
    _direct_qualifiers.BSLNumberQualifiers, _direct_qualifiers.BSLStringQualifiers,
    _direct_qualifiers.BSLBinaryDataQualifiers, _direct_qualifiers.BSLDateQualifiers,
    _direct_qualifiers._LengthQualifiers)
_DIRECT_TREE_SCHEMA_ABI = tuple((cls, cls.__mro__, tuple(
    (key, value) for key, value in vars(cls).items() if key != '__slotnames__'))
    for cls in _DIRECT_TREE_SCHEMA_CLASSES)
_DIRECT_TREE_SCHEMA_BINDINGS = tuple((vars(_direct_qualifiers), name, value)
    for name, value in vars(_direct_qualifiers).items()
    if isinstance(value, type) and name.startswith('BSL'))

# Registry operations also gate canonical row hashing used by weak origins.
_ROW_REGISTRY_ABI = tuple((cls,cls.__mro__,tuple(vars(cls).items()))
    for cls in (_RowRegistry,BSLValueTreeRow,BSLObject))
_ROW_REGISTRY_BINDINGS = tuple((name,globals()[name]) for name in
    ('_registry_hooks','_registry_state','_registry_key','_registry_store','_registry_owned',
     '_registry_owned_entries','_registry_matches_graph','_RowRegistry',
     '_ROW_REGISTRY_STATE','_DIRECT_TREE_ORIGINS','ref'))
from enum import Enum as _DirectEnum
_DIRECT_TREE_ENUM_ABI = tuple((cls,cls.__mro__,tuple(vars(cls).items())) for cls in
    (BSLType,_direct_qualifiers.BSLAllowedSign,_direct_qualifiers.BSLAllowedLength,
     _direct_qualifiers.BSLDateFractions,_DirectEnum))
from yadinassi.types.values import _DIRECT_COLLECTION_CLASS_ABI as _DIRECT_TREE_ARRAY_ABI

from yadinassi.types import type_descriptions as _direct_descriptions
from yadinassi.temporal import dates as _direct_dates
from yadinassi.types import unique_identifiers as _direct_identifiers
from . import value_tables as _direct_tables
# Pin only these constructor edges at the model's definition time.
_DIRECT_TREE_DATE_CLASS = _direct_dates.BSLDate
_DIRECT_TREE_DATE_INIT = _DIRECT_TREE_DATE_CLASS.__init__
_DIRECT_TREE_ARRAY_CLASS = BSLArray
_DIRECT_TREE_ARRAY_INIT = BSLArray.__init__
_DIRECT_TREE_DEPENDENCY_BINDINGS = tuple((vars(module),name,value)
    for module in (_direct_descriptions,_direct_qualifiers,_direct_dates,_direct_identifiers,_direct_tables)
    for name,value in tuple(vars(module).items()) if callable(value))
_DIRECT_TREE_SCALAR_ABI = tuple((cls,cls.__mro__,tuple(
    (name,value) for name,value in vars(cls).items() if name!='__slotnames__'),
    tuple(name for base in cls.__mro__ for name in vars(base).get('__slots__',()) if name not in ('__dict__','__weakref__')))
    for cls in (_direct_dates.BSLDate,_direct_identifiers.BSLUUID,_direct_descriptions.UUID))

# Enum.__hash__ reads mutable member._name_, not just the Enum class. Retain
# definition-time exact member dictionaries before the direct bridge loads.
_DIRECT_TREE_ENUM_MEMBERS = tuple((member,tuple(vars(member).items()))
    for cls in (BSLType,_direct_qualifiers.BSLAllowedSign,
                _direct_qualifiers.BSLAllowedLength,_direct_qualifiers.BSLDateFractions)
    for member in cls)

# Row allocation consumes its column's typed default. Inspect only that
# description's enums, including the length sentinel used for string defaults.
_DEFAULT_ENUM_DICT = vars(_DirectEnum)["__dict__"]
_DEFAULT_ENUM_METHODS = {
    id(cls): (cls.__eq__, cls.__hash__) for cls, _, _ in _DIRECT_TREE_ENUM_ABI
}
_DEFAULT_ENUM_STATES = {
    id(member): (member, tuple(name for name, _ in fields),
                 tuple(value for _, value in fields))
    for member, fields in _DIRECT_TREE_ENUM_MEMBERS
}
_DEFAULT_QUALIFIER_FIELDS = (
    ('number_qualifiers', _direct_qualifiers.BSLNumberQualifiers, 'allowed_sign'),
    ('string_qualifiers', _direct_qualifiers.BSLStringQualifiers, 'allowed_length'),
    ('date_qualifiers', _direct_qualifiers.BSLDateQualifiers, 'date_fractions'),
    ('binary_data_qualifiers', _direct_qualifiers.BSLBinaryDataQualifiers, 'allowed_length'),
)


def _default_enum_state(member):
    saved = _DEFAULT_ENUM_STATES.get(id(member))
    cls = type(member)
    methods = _DEFAULT_ENUM_METHODS.get(id(cls))
    if (saved is not None and saved[0] is member and methods is not None
            and cls.__eq__ is methods[0] and cls.__hash__ is methods[1]):
        data = _DEFAULT_ENUM_DICT.__get__(member, cls)
        _, keys, values = saved
        if type(data) is dict and len(data) == len(keys):
            if all(map(is_, data, keys)):
                return all(map(is_, data.values(), values))
            if all(type(key) is str for key in data):
                return all(map(is_, map(data.get, keys), values))
    return False


def _check_default_enums(fields, types):
    valid = type(types) is tuple and all(map(_default_enum_state, types))
    if valid:
        for key, cls, field in _DEFAULT_QUALIFIER_FIELDS:
            qualifier = fields[key]
            if type(qualifier) is not cls:
                valid = False
                break
            values = _UUID_DICT.__get__(qualifier, cls)
            if (type(values) is not dict or not all(type(name) is str for name in values)
                    or not _default_enum_state(values.get(field))):
                valid = False
                break
    if valid and types == (BSLType.STRING,):
        valid = _default_enum_state(_direct_qualifiers.BSLAllowedLength.FIXED)
    if not valid:
        from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
        raise BoundaryViolation('ValueTree default enum state changed')


# Touched method code is pinned with the model, not at the first direct read.
_DIRECT_TREE_READ_METHODS = {
    cls: {name: (fn, fn.__code__) for name, fn in fields if type(fn) is type(_position)}
    for cls, _, fields in _DIRECT_TREE_CLASS_ABI
}
_DIRECT_TREE_READ_POSITION = (_position, _position.__code__, _position.__defaults__)
_DIRECT_TREE_NAME_LIMIT = (_direct_tables, _direct_tables._MAX_TEXT)

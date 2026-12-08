"""A bounded scalar TypeDescription, grounded in native checkpoint probes.

Supported types are Boolean, String, Date, Number, standalone Null and the
separately bounded UUID singleton. Snapshot-bound catalog/document reference
singletons support introspection and exact-reference passthrough only. Binary
runtime values, arbitrary object types, mixed Null ordering and ambiguous union
fallbacks are intentionally excluded. Qualifiers and their internal value-stream
codec are separate concerns; this module does not manufacture codec evidence.

Explicit resource limits are Yadinassi budgets, not inferred native maxima.
"""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, localcontext
from uuid import UUID

from .unique_identifiers import BSLUUID
from yadinassi.db.catalog.catalog_types import BSLCatalogReference, BSLCatalogType
from yadinassi.db.metadata.enum_types import BSLEnumReference, BSLEnumType
from yadinassi.db.document.document_types import BSLDocumentReference, BSLDocumentType
from yadinassi.db.registers.information_registers import BSLInformationRegisterType
from yadinassi.db.document.document_lines import BSLDocumentLinesType, BSLDocumentLines, BSLDocumentLine, BSLDocumentSectionType
from yadinassi.execution.direct.python_direct_plain_array import PlainArray
from yadinassi.temporal.dates import BSLDate, TICKS_PER_SECOND, date
from yadinassi.numeric.numbers import round_number
from .type_qualifiers import (
    BSLAllowedLength, BSLAllowedSign, BSLBinaryDataQualifiers,
    BSLDateFractions, BSLDateQualifiers, BSLNumberQualifiers,
    BSLStringQualifiers,
)
from .values import BSLArray, BSLObject, BSLType, HostFunction, NULL, number, to_string


_ORDER = (BSLType.BOOLEAN, BSLType.STRING, BSLType.DATE, BSLType.NUMBER,
          BSLType.NULL)
_NAMES = {name.casefold(): value_type
          for value_type, alias in ((BSLType.UUID, "UUID"), (BSLType.BOOLEAN, "Boolean"),
                                    (BSLType.STRING, "String"),
                                    (BSLType.DATE, "Date"),
                                    (BSLType.NUMBER, "Number"),
                                    (BSLType.NULL, "Null"),
                                    (BSLType.UNDEFINED, "Undefined"))
          for name in (value_type.value, alias)}
_QUALIFIERS = (("number_qualifiers", BSLNumberQualifiers),
               ("string_qualifiers", BSLStringQualifiers),
               ("date_qualifiers", BSLDateQualifiers),
               ("binary_data_qualifiers", BSLBinaryDataQualifiers))
_OMITTED = object()
_MAX_TYPE_ARGUMENT = 4096
_MAX_NUMBER_DIGITS = 4096
_MAX_STRING_UNITS = 1_000_000


def _unsupported(message):
    raise ValueError(f"ОписаниеТипов: {message} пока не поддерживается в Yadinassi")


def _is_reference_type(kind):
    return type(kind) is BSLCatalogType or type(kind) is BSLDocumentType or type(kind) is BSLEnumType


def _checked_reference_type(kind, *, reference_only=True):
    """Inspect exact built-ins before any hashing, comparison or presentation.

    The snapshot is an opaque identity, never a callback or equality operand.
    Metadata adapters must supply their existing manager's bound value type;
    a metadata UUID alone cannot reconstruct a type or transport a reference.
    """
    if not _is_reference_type(kind):
        raise TypeError('ОписаниеТипов: ожидается тип ссылки справочника или документа')
    try:
        identity, name, family = (object.__getattribute__(kind, attr)
                                  for attr in ('metadata_uuid', 'name', 'family'))
        object.__getattribute__(kind, 'snapshot')
    except AttributeError:
        raise ValueError('ОписаниеТипов: неполное состояние типа ссылки') from None
    if (type(identity) is not UUID or type(name) is not str or not 1 <= len(name) <= 256
            or type(family) is not str or family not in ('ref', 'manager', 'selection', 'object')):
        raise ValueError('ОписаниеТипов: недопустимое состояние типа ссылки')
    if reference_only and family != 'ref':
        _unsupported('тип менеджера, выборки или объекта')
    return kind


def _reference_description_kind(description):
    """Validate the narrow immutable reference-descriptor state, when present."""
    if description._query_reference is not None:
        from yadinassi.db.query.query_reference_tables import description_binding
        return description_binding(description).value_type
    kinds = description.types
    if type(kinds) is not tuple or len(kinds) > _MAX_TYPE_ARGUMENT:
        raise ValueError('ОписаниеТипов: недопустимый состав типов')
    references = [kind for kind in kinds if _is_reference_type(kind)]
    if not references:
        return None
    if len(kinds) != 1 or description._query_scalar is not None:
        _unsupported('составное или nullable описание ссылки')
    kind = _checked_reference_type(references[0])
    # References have no admitted qualifier semantics. Do not normalize a
    # malformed host-mutated descriptor while copying it or using its methods.
    for attr, expected in _QUALIFIERS:
        qualifier = object.__getattribute__(description, attr)
        if type(qualifier) is not expected:
            raise TypeError('ОписаниеТипов: недопустимый квалификатор ссылки')
        fields = (('digits', 'fraction_digits') if expected is BSLNumberQualifiers
                  else ('length',) if expected is BSLStringQualifiers or expected is BSLBinaryDataQualifiers
                  else ())
        for field in fields:
            value = object.__getattribute__(qualifier, field)
            if type(value) is not Decimal or not value.is_finite() or value != 0:
                _unsupported('квалификаторы ссылки')
    if (description.number_qualifiers.allowed_sign is not BSLAllowedSign.ANY
            or description.string_qualifiers.allowed_length is not BSLAllowedLength.VARIABLE
            or description.date_qualifiers.date_fractions is not BSLDateFractions.DATE_TIME
            or description.binary_data_qualifiers.allowed_length is not BSLAllowedLength.VARIABLE):
        _unsupported('квалификаторы ссылки')
    return kind


def _same_reference_type(left, right):
    # Both operands have passed exact-type/state validation.
    return (type(left) is type(right) and left.snapshot is right.snapshot
            and left.metadata_uuid == right.metadata_uuid and left.family == right.family)


def _type_set(value):
    if value is None or (type(value) is str and not value):
        return set()
    if type(value) is str:
        if len(value) > _MAX_TYPE_ARGUMENT:
            raise ValueError("ОписаниеТипов: превышен предел ресурсов Yadinassi (4096 символов)")
        kinds = []
        for token in value.split(","):
            kind = _NAMES.get(token.strip().casefold())
            if kind is None:
                raise ValueError(f"ОписаниеТипов: тип не поддерживается: {token.strip()}")
            kinds.append(kind)
    else:
        if type(value) is BSLArray:
            kinds = value.items
            if type(kinds) is not list:
                raise TypeError('ОписаниеТипов: недопустимый состав Массива типов')
        elif type(value) is list or type(value) is PlainArray:
            kinds = value
        else:
            raise TypeError("ОписаниеТипов: ожидается строка или Массив значений Тип")
        if list.__len__(kinds) > _MAX_TYPE_ARGUMENT:
            raise ValueError("ОписаниеТипов: превышен предел ресурсов Yadinassi (4096 типов)")
    # Native arrays are list storage. Do not invoke subclass length/iteration
    # protocols or copy/box the array before validating its type descriptors.
    references = [kind for kind in list.__iter__(kinds) if _is_reference_type(kind)]
    if references:
        # !todo Measure composite reference descriptions, duplicate/Undefined
        # inputs and union fallbacks before expanding this singleton boundary.
        if list.__len__(kinds) != 1:
            _unsupported('составное описание ссылки')
        return {_checked_reference_type(references[0])}
    result = set()
    for kind in list.__iter__(kinds):
        # Validate before hashing: host objects must never supply equality/hash.
        if (type(kind) is BSLDocumentLinesType or type(kind) is BSLDocumentSectionType
                or type(kind) is BSLInformationRegisterType):
            _unsupported("тип ссылки справочника")
        if type(kind) is not BSLType:
            raise TypeError("ОписаниеТипов: элементы массива должны иметь тип Тип")
        if kind is BSLType.UNDEFINED:
            continue  # Native Undefined and Undefined,Number have no U entry.
        if kind not in _ORDER and kind is not BSLType.UUID:
            _unsupported(f"тип {kind}")
        result.add(kind)
    return result


def _canonical(kinds):
    references = [kind for kind in kinds if _is_reference_type(kind)]
    if references:
        if len(kinds) != 1:
            _unsupported('составное описание ссылки')
        return (_checked_reference_type(references[0]),)
    if BSLType.UUID in kinds:
        if len(kinds) != 1:
            _unsupported("составное описание УникальныйИдентификатор")
        return (BSLType.UUID,)
    if BSLType.NULL in kinds and len(kinds) > 1:
        _unsupported("сочетание Null с другими типами")
    return tuple(kind for kind in _ORDER if kind in kinds)


def _number_value(value):
    if type(value) is Decimal:
        if not value.is_finite():
            raise ValueError("ПривестиЗначение: ожидается конечное число")
        if len(value.as_tuple().digits) > _MAX_NUMBER_DIGITS:
            raise ValueError("ПривестиЗначение: превышен предел ресурсов Yadinassi (4096 разрядов)")
        return value
    if value is None:
        return Decimal(0)
    if type(value) is bool:
        return Decimal(int(value))
    if type(value) is str:
        if len(value) > _MAX_NUMBER_DIGITS:
            raise ValueError("ПривестиЗначение: превышен предел ресурсов Yadinassi (4096 символов числа)")
        # Invalid text is zero in the native checkpoint. Keep malformed text's
        # Decimal InvalidOperation flag out of the caller's ambient context.
        with localcontext():
            try:
                return number(value)
            except (InvalidOperation, ValueError):
                return Decimal(0)
    _unsupported("это преобразование в Число")


def _qualified_number(value, qualifiers):
    if qualifiers.allowed_sign is BSLAllowedSign.NONNEGATIVE and value < 0:
        return Decimal(0)
    digits = int(qualifiers.digits)
    if not digits:
        return value  # Unqualified Number preserves every stored digit.
    fraction = int(qualifiers.fraction_digits)
    maximum = Decimal((0, (9,) * digits, -fraction))
    # Comparisons and tuple construction are exact under arbitrary host contexts.
    if value.copy_abs() > maximum:
        return maximum.copy_negate() if value.is_signed() else maximum
    rounded = round_number(value, Decimal(fraction))
    if rounded.copy_abs() > maximum:
        return maximum.copy_negate() if rounded.is_signed() else maximum
    return rounded


def _qualified_string(value, qualifiers):
    if not any(type(value) is kind for kind in (str, bool, Decimal, BSLDate)) and value is not None:
        _unsupported("это преобразование в Строку")
    if type(value) is str and len(value) > _MAX_STRING_UNITS:
        raise ValueError("ПривестиЗначение: превышен предел ресурсов Yadinassi (1000000 символов)")
    text = to_string(value)
    length = int(qualifiers.length)
    if not length:
        return text
    # Native counts UTF-16 units. surrogatepass preserves a split high surrogate
    # instead of silently replacing it or counting an emoji as one unit.
    encoded = text.encode("utf-16-le", errors="surrogatepass")
    units = len(encoded) // 2
    text = encoded[:length * 2].decode("utf-16-le", errors="surrogatepass")
    if qualifiers.allowed_length is BSLAllowedLength.FIXED and units < length:
        text += " " * (length - units)
    return text


def _qualified_date(value, qualifiers):
    if type(value) is BSLDate:
        value.require_known()
    elif type(value) is str:
        # Only the existing documented compact-date grammar is supported. A
        # failed parse is not evidence for an unmeasured default fallback.
        value = date(value)
    elif type(value) is Decimal:
        _number_value(value)
        value = BSLDate(0)
    else:
        _unsupported("это преобразование в Дату")
    fraction = qualifiers.date_fractions
    if fraction is BSLDateFractions.DATE_TIME:
        return value
    day_ticks = 86400 * TICKS_PER_SECOND
    if fraction is BSLDateFractions.DATE:
        return BSLDate(value.ticks // day_ticks * day_ticks)
    return BSLDate(value.ticks % day_ticks // TICKS_PER_SECOND * TICKS_PER_SECOND)


def _boolean_value(value):
    if type(value) is bool:
        return value
    if type(value) is Decimal:
        return not _number_value(value).is_zero()
    if value is None:
        return False
    if type(value) is str and value == "True":
        return True
    _unsupported("это преобразование в Булево")


def _scalar_type(value):
    if value is None:
        return BSLType.UNDEFINED
    if value is NULL:
        return BSLType.NULL
    for python_type, kind in ((bool, BSLType.BOOLEAN), (str, BSLType.STRING),
                              (BSLDate, BSLType.DATE), (Decimal, BSLType.NUMBER)):
        if type(value) is python_type:
            return kind
    _unsupported("приведение нескалярного значения")


def _qualifier_key(description):
    n, s, d, b = (getattr(description, attr) for attr, _ in _QUALIFIERS)
    return (n.digits, n.fraction_digits, n.allowed_sign,
            s.length, s.allowed_length, d.date_fractions,
            b.length, b.allowed_length)


def source_type_arguments(owner, values):
    """Resolve a single enum name against the current application."""
    if values and type(values[0]) is str and len(values[0]) <= _MAX_TYPE_ARGUMENT:
        token = values[0].strip()
        prefix, separator, _ = token.partition('.')
        if (separator and ',' not in token and prefix.casefold() in
                ('enumref', 'перечислениессылка', 'enummanager', 'перечислениеменеджер')):
            owner._require_family()
            if owner._metadata._enumerations is None:
                raise ValueError('enumeration types require an active configuration application')
            source = BSLArray()
            source.items.append(owner._metadata._enumerations.resolve_type(token))
            return (source, *values[1:])
    return values


@dataclass(frozen=True, eq=False, init=False)
class BSLTypeDescription(BSLObject):
    """Immutable scalar or snapshot-bound reference singleton description."""

    types: tuple[BSLType | BSLCatalogType | BSLDocumentType, ...]
    number_qualifiers: BSLNumberQualifiers
    string_qualifiers: BSLStringQualifiers
    date_qualifiers: BSLDateQualifiers
    binary_data_qualifiers: BSLBinaryDataQualifiers

    # Preserve ordinary descriptors' exact five-field host shape. Only the
    # internal query factory installs an instance marker for nullable metadata.
    _query_scalar = None
    _query_reference = None

    def __init__(self, source=None, *args):
        if type(source) is BSLTypeDescription and (source._query_scalar is not None or source._query_reference is not None):
            _unsupported("копирование nullable описания результата запроса")
        if type(source) is BSLTypeDescription:
            reference = _reference_description_kind(source)
            if reference is not None and args:
                _unsupported('изменение состава или квалификаторов описания ссылки')
            if len(args) > 6:
                raise TypeError("ОписаниеТипов: ожидается не более 7 аргументов")
            added = _type_set(args[0]) if args else set()
            removed = _type_set(args[1]) if len(args) > 1 else set()
            if any(_is_reference_type(kind) for kind in (*added, *removed)):
                _unsupported('добавление или удаление типа ссылки')
            if added & removed:
                _unsupported("одновременное добавление и удаление одного типа")
            types = _canonical((set(source.types) | added) - removed)
            qualifier_args = args[2:]
        else:
            if len(args) > 4:
                raise TypeError("ОписаниеТипов: ожидается не более 5 аргументов")
            types = _canonical(_type_set(source))
            qualifier_args = args
        if any(_is_reference_type(kind) for kind in types) and args:
            _unsupported('квалификаторы описания ссылки')
        if BSLType.UUID in types and args:
            _unsupported("перегрузка конструктора УникальныйИдентификатор")
        object.__setattr__(self, "types", types)
        for index, (attribute, qualifier_type) in enumerate(_QUALIFIERS):
            supplied = qualifier_args[index] if index < len(qualifier_args) else None
            if supplied is None:
                supplied = (getattr(source, attribute) if type(source) is BSLTypeDescription
                            else qualifier_type())
            elif type(supplied) is not qualifier_type:
                raise TypeError(f"ОписаниеТипов: недопустимый квалификатор {attribute}")
            # The native supplement supplies BinaryDataQualifiers(8, Fixed)
            # on scalar types and exposes (0, Variable). BinaryData itself is
            # out of scope, so no supported descriptor retains this setting.
            if qualifier_type is BSLBinaryDataQualifiers:
                supplied = BSLBinaryDataQualifiers()
            elif qualifier_type is BSLNumberQualifiers:
                if BSLType.NUMBER not in types and (supplied.digits or supplied.fraction_digits
                                                    or supplied.allowed_sign is not BSLAllowedSign.ANY):
                    _unsupported("квалификаторы Числа при отсутствии этого типа")
            elif qualifier_type is BSLStringQualifiers:
                if BSLType.STRING not in types and (supplied.length
                                                    or supplied.allowed_length is not BSLAllowedLength.VARIABLE):
                    _unsupported("квалификаторы Строки при отсутствии этого типа")
            elif BSLType.DATE not in types and supplied.date_fractions is not BSLDateFractions.DATE_TIME:
                _unsupported("квалификаторы Даты при отсутствии этого типа")
            object.__setattr__(self, attribute, supplied)

    def __str__(self):
        _reference_description_kind(self)
        return ", ".join(str(kind) for kind in self.types)

    def __eq__(self, other):
        if type(other) is not BSLTypeDescription:
            return NotImplemented
        _reference_description_kind(self)
        _reference_description_kind(other)
        return self.types == other.types and _qualifier_key(self) == _qualifier_key(other)

    def __hash__(self):
        _reference_description_kind(self)
        return hash((self.types, _qualifier_key(self)))

    def get_types(self):
        _reference_description_kind(self)
        result = BSLArray()
        result.items = list(self.types)
        return result

    _bsl_value_types = _bsl_proc_types = get_types

    def contains_type(self, kind):
        reference = _reference_description_kind(self)
        if _is_reference_type(kind):
            _checked_reference_type(kind, reference_only=False)
            return reference is not None and _same_reference_type(reference, kind)
        if (type(kind) is BSLDocumentLinesType or type(kind) is BSLDocumentSectionType or type(kind) is BSLInformationRegisterType):
            _unsupported("тип ссылки справочника")
        if type(kind) is not BSLType:
            raise TypeError("СодержитТип: ожидается значение Тип")
        return kind in self.types

    _bsl_value_containstype = _bsl_proc_containstype = contains_type

    def _adjust_bsl_value(self, value=_OMITTED):
        # The emitter keeps whole numbers as ints; typed BSL values use Decimal.
        if type(value) is int:
            if value.bit_length() > _MAX_NUMBER_DIGITS * 4:
                raise ValueError("ПривестиЗначение: превышен предел ресурсов Yadinassi (4096 разрядов)")
            value = Decimal(value)
        return self.adjust_value(value)

    _bsl_value_adjustvalue = _bsl_proc_adjustvalue = _adjust_bsl_value

    def adjust_value(self, value=_OMITTED):
        if self._query_reference is not None:
            from yadinassi.db.query.query_reference_tables import description_binding
            return description_binding(self).value(value)
        reference = _reference_description_kind(self)
        if reference is not None:
            # Official AdjustValue returns an already matching value unchanged.
            # !todo Measure default/Undefined/foreign-family reference coercions;
            # never invent an unbound empty ref or UUID/string conversion here.
            expected = (BSLCatalogReference if type(reference) is BSLCatalogType else
                        BSLEnumReference if type(reference) is BSLEnumType else BSLDocumentReference)
            if type(value) is not expected:
                _unsupported('значение по умолчанию или преобразование в ссылку')
            kind = _checked_reference_type(value.value_type)
            if type(value.reference_uuid) is not UUID or not _same_reference_type(reference, kind):
                raise TypeError('ПривестиЗначение: ссылка требует тот же тип и snapshot')
            return value
        if self._query_scalar is not None:
            # Native Query24 measures the descriptor's nullable metadata and
            # exact scalar assignment only, not mixed-Null coercion/defaults.
            if value is _OMITTED or value is None or value is NULL:
                _unsupported("значение по умолчанию или Null для колонки запроса")
            if _scalar_type(value) is not self._query_scalar.types[0]:
                _unsupported("преобразование типа nullable колонки запроса")
            return self._query_scalar.adjust_value(value)
        if ((type(value) is BSLEnumReference or type(value) is BSLEnumType or type(value) is BSLCatalogReference or type(value) is BSLCatalogType or type(value) is BSLDocumentReference or type(value) is BSLDocumentType or type(value) is BSLInformationRegisterType or (type(value) is BSLDocumentLinesType or type(value) is BSLDocumentSectionType) or type(value) is BSLDocumentLines or type(value) is BSLDocumentLine)):
            _unsupported("приведение ссылки или типа справочника")
        if self.types == (BSLType.UUID,):
            # Native PR112 observations418..422: omitted/Undefined/canonical
            # String default to zero; UUID stays UUID. No string conversion.
            if value is _OMITTED or value is None:
                return BSLUUID("00000000-0000-0000-0000-000000000000")
            if type(value) is BSLUUID:
                return value
            if type(value) is str:
                # Only canonical input strings are within this measured slice.
                BSLUUID(value)
                return BSLUUID("00000000-0000-0000-0000-000000000000")
            _unsupported("приведение к УникальныйИдентификатор")
        if value is _OMITTED:
            if len(self.types) != 1:
                return None
            target = self.types[0]
            if target is BSLType.STRING:
                # Native PR82 measured omitted fixed-length String separately
                # from explicit Undefined/empty: all use the qualified default.
                return _qualified_string("", self.string_qualifiers)
            if target is BSLType.NUMBER:
                return Decimal(0)
            if target is BSLType.DATE:
                return BSLDate(0)
            if target is BSLType.BOOLEAN:
                return False
            return NULL
        kind = _scalar_type(value)
        if not self.types:
            # Native empty description accepts the scalar input unchanged.
            if kind is BSLType.DATE:
                value.require_known()
            if kind is BSLType.NUMBER:
                _number_value(value)
            return value
        if kind in self.types:
            target = kind
        elif len(self.types) == 1:
            target = self.types[0]
        elif self.types == (BSLType.STRING, BSLType.NUMBER) and kind is BSLType.BOOLEAN:
            target = BSLType.STRING
        elif self.types == (BSLType.DATE, BSLType.NUMBER) and kind is BSLType.STRING:
            target = BSLType.DATE
        else:
            _unsupported("выбор типа для несовпадающего значения составного описания")
        if target is BSLType.NUMBER:
            return _qualified_number(_number_value(value), self.number_qualifiers)
        if target is BSLType.STRING:
            return _qualified_string(value, self.string_qualifiers)
        if target is BSLType.DATE:
            return _qualified_date(value, self.date_qualifiers)
        if target is BSLType.BOOLEAN:
            return _boolean_value(value)
        return NULL

    def get_member(self, name):
        members = {"numberqualifiers": self.number_qualifiers,
                   "квалификаторычисла": self.number_qualifiers,
                   "stringqualifiers": self.string_qualifiers,
                   "квалификаторыстроки": self.string_qualifiers,
                   "datequalifiers": self.date_qualifiers,
                   "квалификаторыдаты": self.date_qualifiers,
                   "binarydataqualifiers": self.binary_data_qualifiers,
                   "квалификаторыдвоичныхданных": self.binary_data_qualifiers}
        key = name.casefold()
        if key in members:
            return members[key]
        methods = {"types": self.get_types, "типы": self.get_types,
                   "containstype": self.contains_type, "содержиттип": self.contains_type,
                   "adjustvalue": self._adjust_bsl_value, "привестизначение": self._adjust_bsl_value}
        method = methods.get(key)
        return super().get_member(name) if method is None else HostFunction(name, method)

    __getitem__ = get_member
    __iter__ = None
    __setitem__ = BSLObject.set_member


def _reference_description(kind):
    """Metadata-only convenience: caller supplies its existing bound ref type."""
    array = BSLArray()
    array.items = [_checked_reference_type(kind)]
    return BSLTypeDescription(array)


def _query_nullable_description(scalar):
    """Internal metadata factory for native Query24 scalar projection columns.

    This is not public mixed-Null construction. Pair order and qualifiers match
    run41511900693 cases21/22; mutation is limited to exact scalar values.
    """
    if (type(scalar) is not BSLTypeDescription or scalar._query_scalar is not None
            or len(scalar.types) != 1):
        raise TypeError('query column requires one scalar description')
    orders = {BSLType.STRING:(BSLType.STRING, BSLType.NULL),
              BSLType.NUMBER:(BSLType.NULL, BSLType.NUMBER),
              BSLType.BOOLEAN:(BSLType.BOOLEAN, BSLType.NULL),
              BSLType.DATE:(BSLType.DATE, BSLType.NULL)}
    order = orders.get(scalar.types[0])
    if order is None:
        _unsupported("nullable тип колонки запроса")
    result = BSLTypeDescription(scalar)
    object.__setattr__(result, "types", order)
    object.__setattr__(result, "_query_scalar", scalar)
    return result


__all__ = ["BSLTypeDescription"]

# Definition-time dependencies of lazy live metadata descriptions.
from types import FunctionType as _LiveMetadataFunctionType
_DIRECT_LIVE_METADATA_BINDINGS=tuple((name,value) for name,value in tuple(globals().items())
    if isinstance(value,type) or type(value) is _LiveMetadataFunctionType)
_DIRECT_LIVE_METADATA_CLASSES=tuple((cls,cls.__mro__,tuple(vars(cls).items()))
    for cls in dict.fromkeys(base for name,value in _DIRECT_LIVE_METADATA_BINDINGS
        if isinstance(value,type) and value.__module__==__name__ for base in value.__mro__))

# Empty descriptor defaults are part of fresh table row allocation semantics.
_DIRECT_REGION_FUNCTIONS = tuple(
    (fn,fn.__code__,fn.__defaults__,tuple((fn.__kwdefaults__ or {}).items()))
    for fn in [*globals().values(), *(getattr(value,'__func__',value)
                for cls,mro,entries in _DIRECT_LIVE_METADATA_CLASSES for name,value in entries)]
    if type(fn) is type(lambda:None))
_DIRECT_REGION_GLOBALS = tuple((name,value) for name,value in tuple(globals().items()) if not name.startswith('__'))
_DIRECT_REGION_KEYS = frozenset(globals()) | {'_DIRECT_REGION_GLOBALS','_DIRECT_REGION_KEYS'}

"""Bounded JSON streaming and object conversion; BSL owns handler execution."""
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from types import MappingProxyType
import json
import os
import stat

from yadinassi.execution.codegen.direct_structure import _DirectStructure
from yadinassi.execution.direct.python_direct_plain_array import PlainArray
from yadinassi.execution.direct.python_direct_plain_map import (
    PlainMap, PlainFixedMap, _DIRECT_FIXED_MAP_STORAGE,
)
from yadinassi.execution.safe_mode import require_external_access
from yadinassi.execution.direct.python_direct_xml_ownership import detached_event, detached_event_slot, source_string_slot
from yadinassi.types.direct_method_names import DirectMethodNames
from yadinassi.types.values import BSLObject, HostFunction, BSLArray, BSLFixedArray
from yadinassi.collections.structures import BSLStructure, BSLFixedStructure
from yadinassi.collections.maps import BSLMap, BSLFixedMap
from yadinassi.temporal.dates import BSLDate
from .json_dates import (BSLJSONSerializerSettings, BSLJSONDateFormat,
                         read_json_date, write_json_date)

MAX_TEXT = 1_000_000
MAX_DEPTH = 128


def _text(value):
    if type(value) is not str:
        raise TypeError("JSON: ожидается Строка")
    if len(value) > MAX_TEXT:
        raise ValueError("JSON: превышен предел ресурсов Yadinassi")
    return value


def _open_regular(filename, encoding, *, writing=False):
    require_external_access('open JSON file')
    # Open nonblocking before inspecting the descriptor: reject devices/FIFOs
    # without hanging, and inspect the actual open file rather than a racy path.
    flags = (os.O_WRONLY | os.O_CREAT) if writing else os.O_RDONLY
    flags |= getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(filename, flags, 0o666)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("JSON: требуется обычный файл")
        if writing:
            # Validate the encoding before truncating an existing file.
            "".encode(encoding)
            os.ftruncate(fd, 0)
        stream = os.fdopen(fd, "w" if writing else "r", encoding=encoding, newline="")
        fd = None
        return stream
    finally:
        if fd is not None:
            os.close(fd)


class BSLJSONValueType(Enum):
    NONE = ("Ничего", "None")
    START_OBJECT = ("НачалоОбъекта", "ObjectStart")
    END_OBJECT = ("КонецОбъекта", "ObjectEnd")
    START_ARRAY = ("НачалоМассива", "ArrayStart")
    END_ARRAY = ("КонецМассива", "ArrayEnd")
    PROPERTY_NAME = ("ИмяСвойства", "PropertyName")
    STRING = ("Строка", "String")
    NUMBER = ("Число", "Number")
    BOOLEAN = ("Булево", "Boolean")
    NULL = ("Null", "Null")
    COMMENT = ("Комментарий", "Comment")

    def __str__(self):
        return "Нет" if self is BSLJSONValueType.NONE else self.value[0]


_JSON_VALUE_TYPE_NAMES = MappingProxyType({alias.casefold(): member for member in BSLJSONValueType for alias in member.value})


class BSLJSONValueTypes(BSLObject):
    def get_member(self, name):
        value = _JSON_VALUE_TYPE_NAMES.get(name.casefold())
        return super().get_member(name) if value is None else value

    __getitem__ = get_member
    __setitem__ = BSLObject.set_member


JSON_VALUE_TYPES = BSLJSONValueTypes()
T = BSLJSONValueType


class _Pairs(list):
    pass


def _without_array_trailing_commas(text):
    # Native case18 accepts a trailing array comma. Scan string/escape state so
    # punctuation inside strings is never rewritten; malformed empty/double
    # commas remain errors. Object trailing commas remain outside this slice.
    result, quoted, escaped, previous = [], False, False, ""
    for index, char in enumerate(text):
        if quoted:
            if escaped: escaped = False
            elif char == "\\": escaped = True
            elif char == '"': quoted = False
        elif char == '"': quoted = True
        elif char == "," and previous not in ("", "[", "{", ":", ","):
            following = index + 1
            while following < len(text) and text[following] in " \t\r\n":
                following += 1
            if following < len(text) and text[following] == "]":
                continue
        result.append(char)
        if char not in " \t\r\n": previous = char
    return "".join(result)


def _load(text):
    # !todo Comment/non-standard JSON extensions and exact malformed-input
    # cursor locations require later native calibration; the measured trailing
    # array comma is the one currently supported non-standard extension.
    def bad_constant(value):
        raise ValueError("JSON: недопустимое число")
    def parse_number(value):
        if len(value) > 4096:
            raise ValueError("JSON: превышен предел числа Yadinassi")
        number = Decimal(value)
        if not number.is_finite() or abs(number.adjusted()) > 4096:
            raise ValueError("JSON: превышен предел числа Yadinassi")
        return number
    options = dict(parse_int=parse_number, parse_float=parse_number,
                   parse_constant=bad_constant, object_pairs_hook=_Pairs)
    try:
        try:
            return json.loads(text, **options)
        except json.JSONDecodeError:
            # Standard JSON needs no Python scan or second copy. Only malformed
            # syntax may need the native-compatible trailing array comma rule.
            repaired = _without_array_trailing_commas(text)
            if repaired == text:
                raise
            return json.loads(repaired, **options)
    except (json.JSONDecodeError, RecursionError) as error:
        raise ValueError("JSON: некорректный документ") from error


def _tokens(value, depth=0):
    if depth > MAX_DEPTH:
        raise ValueError("JSON: превышена глубина Yadinassi")
    if type(value) is _Pairs:
        yield T.START_OBJECT, None
        for name, item in value:
            yield T.PROPERTY_NAME, name
            yield from _tokens(item, depth + 1)
        yield T.END_OBJECT, None
    elif type(value) is list:
        yield T.START_ARRAY, None
        for item in value:
            yield from _tokens(item, depth + 1)
        yield T.END_ARRAY, None
    else:
        kind = {str: T.STRING, Decimal: T.NUMBER, bool: T.BOOLEAN, type(None): T.NULL}[type(value)]
        yield kind, value


class BSLJSONReader(BSLObject, DirectMethodNames):
    # Ordinary XDTO copies its reader. Seed copyreg's cache before the source
    # codec seals this class so that a copy cannot change the class inventory.
    __slotnames__ = []

    def __init__(self, *, _source_context=None):
        self.close()
        if _source_context is not None:
            from yadinassi.execution.direct.source.python_direct_source_xdto_json import enroll_source_codec
            enroll_source_codec(_source_context, self)

    def __str__(self):
        return "ЧтениеJSON"

    def set_string(self, value):
        value = _text(value)
        # Native JSON31 case21 retains already buffered unread tokens when a
        # string is replaced mid-document. Close explicitly starts a fresh reader.
        # !todo Calibrate switching beyond that retained document (and large
        # native input-buffer boundaries); this bounded reader caches one document.
        if self._tokens is not None and self._position < len(self._tokens) - 1:
            self._source = value
            return
        self._source = value
        self._tokens = None
        self._position = -1
        self._current = (T.NONE, None)

    def open_file(self, filename, encoding="utf-8-sig"):
        filename = _text(filename)
        encoding = "UTF-8" if encoding is None else _text(encoding)
        code = encoding.casefold().replace("-", "")
        detect_utf16 = code == "utf16"
        if code in ("", "utf8", "utf8sig"):
            encoding = "utf-8-sig"
        elif code in ("utf16", "utf16le"):
            encoding = "utf-16-le"
        elif code == "utf16be":
            encoding = "utf-16-be"
        elif code in ("windows1251", "cp1251"):
            encoding = "cp1251"
        with _open_regular(filename, encoding) as stream:
            if detect_utf16 and stream.buffer.peek(2).startswith(b"\xfe\xff"):
                stream.reconfigure(encoding="utf-16-be")
            text = stream.read(MAX_TEXT + 1)
        if code in ("utf16", "utf16le", "utf16be") and text.startswith("\ufeff"):
            text = text[1:]
        self.set_string(text)

    def open_stream(self, stream, encoding=None):
        from yadinassi.streams import file_io
        from yadinassi.streams.text_streams import read_snapshot
        encoding = "UTF-8" if encoding is None or encoding == "" else encoding
        # Stream attachment starts a new document. Read-ahead is deliberately a
        # bounded snapshot, not a promise about the native parser's byte cursor.
        text = read_snapshot(stream, lambda data: _text(file_io._decode(data, encoding, 'utf-8')))
        self.close()
        self.set_string(text)

    def close(self):
        self._source = None
        self._tokens = None
        self._position = -1
        self._current = (T.NONE, None)

    def read(self):
        if self._source is None:
            raise ValueError("JSON: источник не открыт")
        if self._tokens is None:
            tokens = []
            for token in _tokens(_load(self._source)):
                if len(tokens) >= 100_000:
                    raise ValueError("JSON: превышен предел токенов Yadinassi")
                tokens.append(token)
            self._tokens = tokens
        self._position += 1
        if self._position >= len(self._tokens):
            self._current = (T.NONE, None)
            return False
        self._current = self._tokens[self._position]
        return True

    def skip(self):
        if self._current[0] in (T.START_OBJECT, T.START_ARRAY):
            depth = 1
            while depth and self.read():
                if self._current[0] in (T.START_OBJECT, T.START_ARRAY): depth += 1
                elif self._current[0] in (T.END_OBJECT, T.END_ARRAY): depth -= 1
        return self.read()

    _bsl_proc_openfile_io = _bsl_proc_openfile_defaults = detached_event_slot(open_file)

    @property
    def _bsl_proc_openfile_writer_defaults(self):
        raise TypeError('Неверное количество аргументов JSON OpenFile')

    @property
    def _bsl_proc_openfile_bom_settings(self):
        raise TypeError('Неверное количество аргументов JSON OpenFile')

    _bsl_proc_setstring = source_string_slot(set_string, 'setstring', format='json')
    @property
    def _bsl_proc_openstream_io(self):
        detached_event(self)
        return self.open_stream

    _bsl_proc_openstream_defaults = _bsl_proc_openstream_io
    _bsl_proc_close = source_string_slot(close, 'close', format='json')
    _bsl_value_read = _bsl_proc_read = detached_event_slot(read)
    _bsl_value_skip = _bsl_proc_skip = detached_event_slot(skip)

    def __getitem__(self, name):
        if name.casefold() not in ('типтекущегозначения', 'currentvaluetype',
                                   'текущеезначение', 'currentvalue'):
            return BSLObject.get_member(self, name)
        return self.get_member(name)

    __setitem__ = BSLObject.set_member

    def get_member(self, name):
        # !todo CurrentLine/CurrentPosition need source-offset tracking; neither
        # ordinary nor malformed-input positions are currently exposed.
        key = name.casefold()
        if key in ("типтекущегозначения", "currentvaluetype"):
            return self._current[0]
        if key in ("текущеезначение", "currentvalue"):
            if self._current[0] in (T.NONE, T.START_OBJECT, T.END_OBJECT, T.START_ARRAY, T.END_ARRAY):
                raise ValueError("JSON: текущее значение недоступно")
            return self._current[1]
        methods = {"пропустить": (self.skip, True), "skip": (self.skip, True),
                   "установитьстроку": (self.set_string, False), "setstring": (self.set_string, False),
                   "открытьфайл": (self.open_file, False), "openfile": (self.open_file, False),
                   "открытьпоток": (self.open_stream, False), "openstream": (self.open_stream, False),
                   "закрыть": (self.close, False), "close": (self.close, False),
                   "прочитать": (self.read, True), "read": (self.read, True)}
        if key in methods:
            fn, returns = methods[key]
            return HostFunction(name, fn, returns_value=returns)
        return super().get_member(name)


@dataclass(frozen=True)
class JSONCallbackRequest:
    property: object
    value: object


def _names(value, *, allow_string=False):
    if value is None:
        return None
    if allow_string and type(value) is str:
        return frozenset((_text(value),))
    if type(value) in (list, PlainArray):
        length, items = list.__len__(value), list.__iter__(value)
    elif type(value) in (BSLArray, BSLFixedArray):
        items = value.items
        length = len(items)
    else:
        raise TypeError("JSON: ожидается массив имен свойств")
    if length > 100_000:
        raise ValueError("JSON: превышен предел имен свойств Yadinassi")
    return frozenset(_text(name) for name in items)


def _nesting(value):
    if value is None:
        value = 500
    if (type(value) is not int and (type(value) is not Decimal or not value.is_finite()
                                    or value != value.to_integral_value())) or not 1 <= value <= 500:
        raise ValueError("JSON: максимальная вложенность должна быть целым числом от 1 до 500")
    # The documented default is 500. The existing bounded parser has its own
    # smaller resource ceiling, which this option cannot relax.
    return min(int(value), MAX_DEPTH)


def read_json_events(reader, read_to_map=False, date_properties=None, date_format=None,
                     *, has_reviver=False, reviver_properties=None, maximum_nesting=None):
    read_to_map = False if read_to_map is None else read_to_map
    if type(reader) is not BSLJSONReader or type(read_to_map) is not bool:
        raise TypeError("ПрочитатьJSON: ожидаются ЧтениеJSON и Булево")
    date_names = _names(date_properties, allow_string=True)
    revive_names = _names(reviver_properties) if has_reviver else None
    date_format = BSLJSONDateFormat.ISO if date_format is None else date_format
    if type(date_format) is not BSLJSONDateFormat:
        raise TypeError("JSON: ожидается ФорматДатыJSON")
    maximum = _nesting(maximum_nesting)
    # Preserve the measured cursor rule: always advance before consuming.
    if not reader.read() or reader._current[0] in (T.END_ARRAY, T.END_OBJECT):
        return None
    remaining = 100_000

    def consume(depth, name=None):
        nonlocal remaining
        remaining -= 1
        if depth > MAX_DEPTH or remaining < 0:
            raise ValueError("JSON: превышен предел глубины или числа значений Yadinassi")
        kind, value = reader._current
        if kind in (T.START_OBJECT, T.START_ARRAY) and depth + 1 > maximum:
            raise ValueError("JSON: превышена максимальная вложенность контейнеров")
        if kind is T.START_OBJECT:
            value = BSLMap() if read_to_map else BSLStructure()
            while reader.read() and reader._current[0] is not T.END_OBJECT:
                if reader._current[0] is not T.PROPERTY_NAME:
                    raise ValueError("JSON: ожидалось имя свойства")
                key = reader._current[1]
                reader.read()
                value.insert(key, (yield from consume(depth + 1, key)))
        elif kind is T.START_ARRAY:
            value = BSLArray()
            while reader.read() and reader._current[0] is not T.END_ARRAY:
                value.add((yield from consume(depth + 1)))
        elif kind not in (T.STRING, T.NUMBER, T.BOOLEAN, T.NULL):
            raise ValueError("JSON: ожидалось значение")
        # Official guide specifies children-before-parent and root-last. A
        # selected reviver takes precedence over automatic date restoration.
        if has_reviver and (revive_names is None or name in revive_names):
            value = yield JSONCallbackRequest(name, value)
        elif date_names is not None and name in date_names:
            value = read_json_date(value, date_format)
        return value
    return (yield from consume(0))


def _without_callbacks(operation):
    try:
        next(operation)
    except StopIteration as done:
        return done.value
    finally:
        operation.close()
    raise TypeError("JSON: обработчик требует контекст интерпретатора")


def read_json(reader, read_to_map=False, date_properties=None, date_format=None,
              handler=None, module=None, additional=None, reviver_properties=None, maximum_nesting=None):
    if handler is not None or module is not None:
        raise TypeError("JSON: обработчик требует контекст интерпретатора")
    return _without_callbacks(read_json_events(reader, read_to_map, date_properties, date_format,
                                              maximum_nesting=maximum_nesting))


def _quote(value):
    return json.dumps(_text(value), ensure_ascii=False).replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


_SKIP_JSON_PROPERTY = object()
_JSON_COLLECTIONS = (BSLArray, BSLFixedArray, BSLStructure, BSLFixedStructure, BSLMap, BSLFixedMap, _DirectStructure, PlainFixedMap)
_JSON_PRIMITIVES = (type(None), bool, str, int, Decimal)
_JSON_SCALARS = (*_JSON_PRIMITIVES, BSLDate)
_JSON_TYPES = frozenset(map(id, (*_JSON_SCALARS, *_JSON_COLLECTIONS, PlainArray, PlainMap, list)))


def _encode_primitive(value, kind):
    if value is None:
        return "null"
    if kind is bool:
        return "true" if value else "false"
    if kind is str:
        return _quote(value)
    if kind is int:
        if value.bit_length() > 4 * 4096:
            raise ValueError("JSON: превышен предел числа Yadinassi")
        value = Decimal(value)
    if not value.is_finite():
        raise ValueError("JSON: ожидается конечное число")
    if abs(value.adjusted()) > 4096 or len(value.as_tuple().digits) > 4096:
        raise ValueError("JSON: превышен предел числа Yadinassi")
    return format(value, "f")


def encode_json_events(value, settings=None, *, has_converter=False):
    if settings is None:
        settings = BSLJSONSerializerSettings()
    if type(settings) is not BSLJSONSerializerSettings:
        raise TypeError("JSON: ожидаются НастройкиСериализацииJSON")
    if settings.serialize_arrays_as_objects:
        # Official guide and syntax help disagree on zero/one-based keys.
        # Do not silently choose a wire contract without a native observation.
        raise ValueError("JSON: запись массивов как объектов пока не поддерживается")
    # Capture scalar options once, independently of handler mutations.
    date_format, date_variant = settings.date_serialization_format, settings.date_writing_variant
    seen, remaining, size = set(), 100_000, 0

    def account(text):
        nonlocal size
        size += len(text)
        if size > MAX_TEXT:
            raise ValueError("JSON: превышен предел ресурсов Yadinassi")
        return text

    def encode(item, depth, name=None, *, may_convert=True, can_cancel=False):
        nonlocal remaining
        remaining -= 1
        if depth > MAX_DEPTH or remaining < 0:
            raise ValueError("JSON: превышен предел глубины или числа значений Yadinassi")
        kind = type(item)
        if id(kind) not in _JSON_TYPES:
            if not has_converter or not may_convert:
                raise TypeError("ЗаписатьJSON: тип значения пока не поддерживается")
            item, cancel = yield JSONCallbackRequest(name, item)
            if type(cancel) is not bool:
                raise TypeError("JSON: Отказ обработчика должен иметь тип Булево")
            if cancel:
                if not can_cancel:
                    raise ValueError("JSON: отказ записи корня или элемента массива пока не поддерживается")
                return _SKIP_JSON_PROPERTY
            # One replacement only; never recursively call a handler on its own
            # unsupported result. Nested unsupported children still get handlers.
            return (yield from encode(item, depth, name, may_convert=False, can_cancel=can_cancel))
        if kind in _JSON_PRIMITIVES:
            return account(_encode_primitive(item, kind))
        if kind is BSLDate: return account(_quote(write_json_date(item, date_format, date_variant)))
        if id(item) in seen:
            raise ValueError("JSON: циклическая коллекция")
        seen.add(id(item))
        try:
            array = kind in (BSLArray, BSLFixedArray, PlainArray, list)
            entries = []
            # Snapshot this container, not the graph: callbacks cannot invalidate
            # a live Python iterator or make it grow indefinitely.
            direct_structure = kind is _DirectStructure
            direct_map = kind is PlainMap
            if kind is PlainFixedMap:
                try:
                    storage = _DIRECT_FIXED_MAP_STORAGE.__get__(item, PlainFixedMap)
                except AttributeError:
                    storage = None
                if type(storage) is not dict:
                    raise TypeError("JSON: недопустимый снимок фиксированного соответствия")
                direct_map = True
            else:
                storage = (item if direct_structure or direct_map or kind is PlainArray or kind is list
                           else item.items if array else item._items)
            if len(storage) > remaining:
                raise ValueError("JSON: превышен предел числа значений Yadinassi")
            children = (list(dict.values(item)) if direct_structure else
                        list(dict.items(storage)) if direct_map else list(item))
            for child in children:
                if array:
                    key, source = None, child
                elif direct_structure or direct_map:
                    key, source = child
                    key = _text(key)
                else:
                    key, source = _text(child.key), child.value
                encoded = yield from encode(source, depth + 1, key, can_cancel=not array)
                if encoded is _SKIP_JSON_PROPERTY:
                    continue
                if not array:
                    encoded = account(_quote(key) + ":") + encoded
                entries.append(encoded)
            account(("[" if array else "{") + ("," * max(0, len(entries) - 1)) + ("]" if array else "}"))
            return ("[" if array else "{") + ",".join(entries) + ("]" if array else "}")
        finally:
            seen.remove(id(item))
    return (yield from encode(value, 0))


def _encode(value, settings=None):
    return _without_callbacks(encode_json_events(value, settings))


class BSLJSONLineBreak(Enum):
    AUTO = ("Авто", "Auto")
    NONE = ("Нет", "None")
    UNIX = ("Unix", "Unix")
    WINDOWS = ("Windows", "Windows")

    def __str__(self):
        return self.value[0]


_JSON_LINE_BREAK_NAMES = MappingProxyType({alias.casefold(): member for member in BSLJSONLineBreak for alias in member.value})


class BSLJSONLineBreaks(BSLObject):
    def get_member(self, name):
        value = _JSON_LINE_BREAK_NAMES.get(name.casefold())
        return super().get_member(name) if value is None else value

    __getitem__ = get_member
    __setitem__ = BSLObject.set_member


JSON_LINE_BREAKS = BSLJSONLineBreaks()


class BSLJSONWriterSettings(BSLObject):
    def __init__(self, new_lines=BSLJSONLineBreak.AUTO, padding_symbols=""):
        new_lines = BSLJSONLineBreak.AUTO if new_lines is None else new_lines
        padding_symbols = "" if padding_symbols is None else padding_symbols
        # !todo Add the advanced escape/quote constructor options after the
        # ordinary UTF-8/collection workflows have their native acceptance.
        if type(new_lines) is not BSLJSONLineBreak:
            raise TypeError("ПараметрыЗаписиJSON: ожидается ПереносСтрокJSON")
        self.new_lines = new_lines
        self.padding_symbols = _text(padding_symbols)

    def __str__(self):
        return "ПараметрыЗаписиJSON"

    def get_member(self, name):
        key = name.casefold()
        if key in ("переносстрок", "newlines"): return self.new_lines
        if key in ("символыотступа", "paddingsymbols"): return self.padding_symbols
        if key in ("использоватьдвойныекавычки", "usedoublequotes",
                   "экранироватьразделителистрок", "escapelineterminators"): return True
        if key in ("экранироватьугловыескобки", "escapeanglebrackets", "экранироватьамперсанд", "escapeampersand",
                   "экранироватьодинарныекавычки", "escapesinglequotes", "экранироватьслеш", "escapeslash"): return False
        return super().get_member(name)

    __getitem__ = get_member


def _layout(text, settings):
    if settings.new_lines is BSLJSONLineBreak.NONE:
        return text
    newline = "\r\n" if settings.new_lines is BSLJSONLineBreak.WINDOWS else (
        os.linesep if settings.new_lines is BSLJSONLineBreak.AUTO else "\n")
    def indent(depth):
        if len(settings.padding_symbols) * depth > MAX_TEXT:
            raise ValueError("JSON: превышен предел ресурсов Yadinassi")
        return settings.padding_symbols * depth
    result, size, depth, quoted, escaped = [], 0, 0, False, False
    for index, char in enumerate(text):
        part = char
        if quoted:
            if escaped: escaped = False
            elif char == "\\": escaped = True
            elif char == '"': quoted = False
        elif char == '"': quoted = True
        elif char in "{[":
            depth += 1
            if index + 1 < len(text) and text[index + 1] not in "}]":
                part += newline + indent(depth)
        elif char in "}]":
            depth -= 1
            if index and text[index - 1] not in "{[":
                part = newline + indent(depth) + char
        elif char == ",": part += newline + indent(depth)
        elif char == ":": part += " "
        size += len(part)
        if size > MAX_TEXT:
            raise ValueError("JSON: превышен предел ресурсов Yadinassi")
        result.append(part)
    return "".join(result)


class BSLJSONWriter(BSLObject, DirectMethodNames):
    def __init__(self, *, _source_context=None):
        self._active = False
        self._file = None
        self._filename = None
        self._encoding = "utf-8"
        self._stream_encoding = None
        self._stream_add_bom = False
        self._settings = BSLJSONWriterSettings()
        self._parts = []
        self._stack = []
        self._root = False
        self._size = 0
        if _source_context is not None:
            from yadinassi.execution.direct.source.python_direct_source_xdto_json import enroll_source_codec
            enroll_source_codec(_source_context, self)

    def __str__(self):
        return "ЗаписьJSON"

    def set_string(self, settings=None):
        if settings is not None and type(settings) is not BSLJSONWriterSettings:
            raise TypeError("JSON: ожидаются ПараметрыЗаписиJSON")
        self._release_file()
        self.__init__()
        self._settings = settings if settings is not None else BSLJSONWriterSettings()
        self._active = True

    def open_file(self, filename, encoding="UTF-8", add_bom=False, settings=None):
        filename = _text(filename)
        encoding = "UTF-8" if encoding is None else _text(encoding)
        add_bom = False if add_bom is None else add_bom
        if type(add_bom) is not bool:
            raise TypeError("JSON: AddBOM должен иметь тип Булево")
        codec = encoding.casefold().replace("-", "")
        if codec in ("", "utf8"):
            encoding = "utf-8-sig" if add_bom else "utf-8"
        elif codec in ("utf16", "utf16le"):
            encoding = "utf-16" if add_bom else "utf-16-le"
        elif codec in ("windows1251", "cp1251"):
            encoding = "cp1251"
        else:
            raise ValueError("JSON: кодировка пока не поддерживается")
        if settings is not None and type(settings) is not BSLJSONWriterSettings:
            raise TypeError("JSON: ожидаются ПараметрыЗаписиJSON")
        stream = _open_regular(filename, encoding, writing=True)
        try:
            self.set_string(settings)
        except BaseException:
            stream.close()
            raise
        self._file = stream
        self._filename, self._encoding = filename, encoding

    def open_stream(self, stream, encoding=None, add_bom=None, settings=None):
        from yadinassi.streams import file_io
        from yadinassi.streams.text_streams import BinaryStreamSink
        encoding = 'UTF-8' if encoding is None else _text(encoding)
        codec = file_io._encoding(encoding or 'UTF-8')
        add_bom = file_io._bool(add_bom)
        if settings is not None and type(settings) is not BSLJSONWriterSettings:
            raise TypeError("JSON: ожидаются ПараметрыЗаписиJSON")
        target = BinaryStreamSink(stream)
        self.set_string(settings)
        self._file = target
        self._stream_encoding, self._stream_add_bom = codec, add_bom

    def _release_file(self):
        stream = self._file
        self._file = None
        if stream is not None:
            stream.close()

    def __del__(self):
        stream = getattr(self, "_file", None)
        if stream is not None:
            try:
                stream.close()
            except (OSError, ValueError):
                pass

    def _append(self, value):
        if self._size + len(value) > MAX_TEXT:
            raise ValueError("JSON: превышен предел ресурсов Yadinassi")
        self._parts.append(value)
        self._size += len(value)

    def _prefix(self):
        if not self._active:
            raise ValueError("JSON: приемник не открыт")
        if not self._stack:
            if self._root:
                raise ValueError("JSON: корневое значение уже записано")
            self._root = True
            return
        frame = self._stack[-1]
        if frame[0] == "object":
            if not frame[2]:
                raise ValueError("JSON: ожидалось имя свойства")
            frame[2] = False
        elif frame[1]:
            self._append(",")
        frame[1] += 1

    def write_property_name(self, name):
        name = _quote(name)
        if not self._active or not self._stack or self._stack[-1][0] != "object" or self._stack[-1][2]:
            raise ValueError("JSON: недопустимое состояние записи свойства")
        frame = self._stack[-1]
        self._append(("," if frame[1] else "") + name + ":")
        frame[2] = True

    def _start(self, kind):
        if len(self._stack) >= MAX_DEPTH:
            raise ValueError("JSON: превышена глубина Yadinassi")
        self._prefix()
        self._append("{" if kind == "object" else "[")
        self._stack.append([kind, 0, False])

    def _end(self, kind):
        if not self._active or not self._stack or self._stack[-1][0] != kind or self._stack[-1][2]:
            raise ValueError("JSON: недопустимое состояние конца контейнера")
        self._append("}" if kind == "object" else "]")
        self._stack.pop()

    def write_start_object(self): self._start("object")
    def write_end_object(self): self._end("object")
    def write_start_array(self): self._start("array")
    def write_end_array(self): self._end("array")

    def write_value(self, value, use_format_with_exponent=False):
        kind = type(value)
        if kind not in _JSON_PRIMITIVES:
            raise TypeError("ЗаписатьЗначение: ожидается примитивное значение JSON")
        if type(use_format_with_exponent) is not bool:
            raise TypeError("ЗаписатьЗначение: ожидается Булево")
        encoded = _encode_primitive(value, kind)
        if use_format_with_exponent and kind in (int, Decimal):
            if len(encoded) > MAX_TEXT:
                raise ValueError("JSON: превышен предел ресурсов Yadinassi")
            encoded = format(Decimal(value), "E").replace("E+", "E")
        self._write_encoded(encoded)

    def _write_encoded(self, value):
        if self._size + len(value) + 1 > MAX_TEXT:
            raise ValueError("JSON: превышен предел ресурсов Yadinassi")
        self._prefix()
        self._append(value)

    def close(self):
        if not self._active:
            raise ValueError("JSON: приемник не открыт")
        if self._stack:
            raise ValueError("JSON: незавершенный контейнер")
        text = _layout("".join(self._parts), self._settings)
        if self._file is not None:
            if self._stream_encoding is None:
                require_external_access("write JSON file")
            try:
                if self._stream_encoding is None:
                    self._file.write(text)
                else:
                    from yadinassi.streams.file_io import _encode as encode_text
                    self._file.write(encode_text(text, self._stream_encoding, self._stream_add_bom))
            finally:
                try:
                    self._release_file()
                finally:
                    self._active = False
            result = ""
        else:
            result = text
        self._active = False
        self._parts = []
        return result

    def _set_direct_string(self, settings=None):
        if self._file is not None:
            # The caller may have attached a sink while evaluating settings.
            self._require_direct_sink()
        return self.set_string(settings)

    def _require_direct_sink(self):
        if self._file is not None:
            from yadinassi.streams.text_streams import is_direct_sink
            if not is_direct_sink(self, self._file):
                raise ValueError("JSON: файловый приёмник требует явного доступа")

    def _open_direct_file(self, filename, encoding='UTF-8', add_bom=False, settings=None):
        from yadinassi.streams.text_streams import mark_direct_sink
        self.open_file(filename, encoding, add_bom, settings)
        mark_direct_sink(self, self._file)

    @property
    def _bsl_proc_openfile_io(self):
        detached_event(self)
        self._require_direct_sink()
        return self._open_direct_file

    _bsl_proc_openfile_defaults = _bsl_proc_openfile_io
    _bsl_proc_openfile_writer_defaults = _bsl_proc_openfile_bom_settings = _bsl_proc_openfile_io

    def _open_direct_stream(self, stream, encoding=None, add_bom=None, settings=None):
        from yadinassi.streams.text_streams import mark_direct_sink
        self.open_stream(stream, encoding, add_bom, settings)
        mark_direct_sink(self, self._file)

    @property
    def _bsl_proc_openstream_io(self):
        detached_event(self)
        self._require_direct_sink()
        return self._open_direct_stream

    _bsl_proc_openstream_defaults = _bsl_proc_openstream_bom = _bsl_proc_openstream_io
    _bsl_proc_openstream_bom_settings = _bsl_proc_openstream_io

    def _close_direct(self):
        if self._file is not None:
            self._require_direct_sink()
        return self.close()

    _bsl_proc_setstring = source_string_slot(_set_direct_string, 'setstring', format='json')
    _bsl_value_close = source_string_slot(_close_direct, 'close', format='json', value=True)
    _bsl_proc_close = source_string_slot(_close_direct, 'close', format='json')
    _bsl_proc_writestartarray = detached_event_slot(write_start_array)
    _bsl_proc_writeendarray = detached_event_slot(write_end_array)
    _bsl_proc_writestartobject = detached_event_slot(write_start_object)
    _bsl_proc_writeendobject = detached_event_slot(write_end_object)
    _bsl_proc_writepropertyname = detached_event_slot(write_property_name)
    _bsl_proc_writevalue = detached_event_slot(write_value)

    def __getitem__(self, name):
        if name.casefold() in ("параметры", "settings"):
            return self._settings
        return BSLObject.get_member(self, name)

    __setitem__ = BSLObject.set_member

    def get_member(self, name):
        if name.casefold() in ("параметры", "settings"):
            return self._settings
        methods = {
            "установитьстроку": self.set_string, "setstring": self.set_string,
            "открытьфайл": self.open_file, "openfile": self.open_file,
            "открытьпоток": self.open_stream, "openstream": self.open_stream,
            "закрыть": self.close, "close": self.close,
            "записатьимясвойства": self.write_property_name, "writepropertyname": self.write_property_name,
            "записатьначалообъекта": self.write_start_object, "writestartobject": self.write_start_object,
            "записатьконецобъекта": self.write_end_object, "writeendobject": self.write_end_object,
            "записатьначаломассива": self.write_start_array, "writestartarray": self.write_start_array,
            "записатьконецмассива": self.write_end_array, "writeendarray": self.write_end_array,
            "записатьзначение": self.write_value, "writevalue": self.write_value,
        }
        key = name.casefold()
        if key in methods:
            return HostFunction(name, methods[key], returns_value=key in ("закрыть", "close"))
        return super().get_member(name)


def write_json(writer, value, settings=None, handler=None, module=None, additional=None):
    if handler is not None or module is not None:
        raise TypeError("JSON: обработчик требует контекст интерпретатора")
    if type(writer) is not BSLJSONWriter:
        raise TypeError("ЗаписатьJSON: ожидается ЗаписьJSON")
    writer._write_encoded(_encode(value, settings))

# Definition-time closed dependencies for source-owned XDTO string codecs.
from types import FunctionType as _SourceJSONFunction
from yadinassi.collections import maps as _source_json_maps, structures as _source_json_structures
from yadinassi.types import values as _source_json_values
from . import json_dates as _source_json_dates
import sys as _source_json_sys
_SOURCE_JSON_MODULES=(_source_json_sys.modules[__name__],_source_json_maps,_source_json_values,_source_json_structures,_source_json_dates)
_DIRECT_SOURCE_JSON_BINDINGS=tuple((module,name,value) for module in _SOURCE_JSON_MODULES
    for name,value in tuple(vars(module).items()) if type(value) is _SourceJSONFunction or isinstance(value,type))
_DIRECT_SOURCE_JSON_CLASSES=tuple((cls,cls.__mro__,tuple(vars(cls).items()))
    for cls in dict.fromkeys(base for receiver in
        (BSLJSONReader,BSLJSONWriter,BSLJSONWriterSettings,BSLJSONValueType,BSLJSONLineBreak,
         BSLJSONSerializerSettings,BSLJSONDateFormat,_source_json_dates.BSLJSONDateWritingVariant,
         _Pairs,BSLMap,BSLArray,_source_json_structures.BSLKeyAndValue)
        for base in receiver.__mro__))
_DIRECT_SOURCE_JSON_LIMITS=(MAX_TEXT,MAX_DEPTH)
_DIRECT_SOURCE_JSON_CONSTANTS=(T,_JSON_SCALARS,_JSON_COLLECTIONS,_JSON_TYPES,
                               _SKIP_JSON_PROPERTY,json,os,os.linesep,_DIRECT_FIXED_MAP_STORAGE)
_DIRECT_SOURCE_JSON_STDLIB=tuple((module,name,value) for module,names in
    ((json,('loads','dumps','JSONDecoder','JSONEncoder','JSONDecodeError','decoder','encoder','scanner')),
     (json.decoder,('JSONDecoder','JSONDecodeError','JSONObject','JSONArray','scanstring','scanner','WHITESPACE','WHITESPACE_STR','BACKSLASH','STRINGCHUNK')),
     (json.encoder,('JSONEncoder','encode_basestring','encode_basestring_ascii')),
     (json.scanner,('make_scanner','c_make_scanner','py_make_scanner','NUMBER_RE')))
    for name in names for value in (getattr(module,name),))
_DIRECT_SOURCE_JSON_STDLIB_CLASSES=tuple((cls,cls.__mro__,tuple(vars(cls).items()))
    for cls in dict.fromkeys(base for receiver in (json.JSONDecoder,json.JSONEncoder,json.JSONDecodeError)
        for base in receiver.__mro__))
_DIRECT_SOURCE_JSON_DICT=next(vars(cls)['__dict__'] for cls in BSLJSONWriter.__mro__ if '__dict__' in vars(cls))

# Standalone Read() dispatch depends only on these receiver hooks and fields,
# not the whole JSON or object-class API. Pin them where the class is defined.
_DIRECT_JSON_READ_FIELDS = frozenset(('_source','_tokens','_position','_current'))
_DIRECT_JSON_READ_HOOKS = ('get_member','get_method','read','__getattribute__','__getattr__','__setattr__',
                           *sorted(_DIRECT_JSON_READ_FIELDS))
_DIRECT_JSON_READ = (BSLJSONReader, BSLJSONReader.read, BSLJSONReader.read.__code__,
    BSLJSONReader.__mro__, _DIRECT_JSON_READ_FIELDS,
    tuple((vars(cls),len(vars(cls)),tuple((key,vars(cls).get(key)) for key in _DIRECT_JSON_READ_HOOKS))
          for cls in (BSLJSONReader,BSLObject)))

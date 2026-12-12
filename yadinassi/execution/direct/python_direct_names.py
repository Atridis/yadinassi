"""Finite immutable system namespaces for the direct backend."""
from types import MappingProxyType
from yadinassi.formats.xml.dom_nodes import DOM_NODE_TYPES
from yadinassi.forms.form_dialogs import QUESTION_DIALOG_MODES, DIALOG_RETURN_CODES, QuestionDialogMode, DialogReturnCode
from yadinassi.formats.xml.xml_processing import XML_STRING_PROCESSING
from yadinassi.formats.xml.xml_io import XML_NODE_TYPES, XML_SPACES, XML_VALIDATION_TYPES

from yadinassi.http.http_client import BYTE_ORDER_MARK_USE
from yadinassi.streams.binary_streams import POSITIONS_IN_STREAM, BYTE_ORDERS, FILE_OPEN_MODES, FILE_ACCESSES
from yadinassi.streams.file_io import TEXT_ENCODINGS
from yadinassi.streams.zip_archives import NAMESPACES as ZIP_NAMESPACES

_ZIP_NAMESPACES = tuple(((ru.casefold(), en.casefold()), ns) for ru, en, ns in ZIP_NAMESPACES)
_ZIP_ENUM_VALUES = tuple(item for _, ns in _ZIP_NAMESPACES for item in ns._enum)
from yadinassi.streams.data_hashing import HASH_FUNCTIONS
from yadinassi.text.chars import CHARS
from yadinassi.collections.search_directions import BSLSearchDirection, SEARCH_DIRECTIONS
from yadinassi.collections.sort_directions import BSLSortDirection, SORT_DIRECTIONS
from yadinassi.numeric.round_modes import BSLRoundMode, ROUND_MODES
from yadinassi.types.type_qualifiers import (ALLOWED_SIGNS, ALLOWED_LENGTHS, DATE_FRACTIONS,
    BSLAllowedSign, BSLAllowedLength, BSLDateFractions)
from yadinassi.types.values import BSLType
from yadinassi.types.values import BSLPictureKind, PICTURE_KINDS
from yadinassi.types.error_info import ERROR_CATEGORIES
from yadinassi.formats.xml.xdto_io import XML_FORMS
from yadinassi.formats.json.json_dates import JSON_DATE_FORMATS, JSON_DATE_WRITING_VARIANTS
from yadinassi.formats.json.json_processing import JSON_LINE_BREAKS, JSON_VALUE_TYPES

STREAM_ENUM_NAMESPACE_IDS = frozenset(map(id, (
    BYTE_ORDERS, FILE_OPEN_MODES, FILE_ACCESSES, POSITIONS_IN_STREAM,
    HASH_FUNCTIONS, BYTE_ORDER_MARK_USE, *(ns for _, ns in _ZIP_NAMESPACES),
)))

VALUE_LIST_CONSTRUCTOR_ALIASES = ("valuelist", "списокзначений")
VALUE_LIST_CHOICE_ALIASES = ("showchooseitem", "показатьвыборэлемента")
CHARS_ALIASES = ("chars", "символы")
XML_CLEANUP_ALIASES = ("xmlstringprocessing", "обработкастрокиxml")

DIALOG_ENUM_ALIASES = frozenset(("questiondialogmode", "режимдиалогавопрос",
                                "dialogreturncode", "кодвозвратадиалога"))

NAMES = MappingProxyType({
    alias: value
    for aliases, value in (
        (("domnodetype", "типузлаdom"), DOM_NODE_TYPES),
        (("questiondialogmode", "режимдиалогавопрос"), QUESTION_DIALOG_MODES),
        (("dialogreturncode", "кодвозвратадиалога"), DIALOG_RETURN_CODES),
        (("xmlnodetype", "типузлаxml"), XML_NODE_TYPES),
        (("xmlspace", "пробельныесимволыxml"), XML_SPACES),
        (("xmlform", "формаxml"), XML_FORMS),
        (XML_CLEANUP_ALIASES, XML_STRING_PROCESSING),
        (("xmlvalidationtype", "типпроверкиxml"), XML_VALIDATION_TYPES),
        (CHARS_ALIASES, CHARS),
        (("byteordermarkuse", "использованиеbyteordermark"), BYTE_ORDER_MARK_USE),
        (("positioninstream", "позициявпотоке"), POSITIONS_IN_STREAM),
        (("textencoding", "кодировкатекста"), TEXT_ENCODINGS),
        (("byteorder", "порядокбайтов"), BYTE_ORDERS),
        (("fileopenmode", "режимоткрытияфайла"), FILE_OPEN_MODES),
        (("fileaccess", "доступкфайлу"), FILE_ACCESSES),
        (("hashfunction", "хешфункция"), HASH_FUNCTIONS),
        (("searchdirection", "направлениепоиска"), SEARCH_DIRECTIONS),
        (("sortdirection", "направлениесортировки"), SORT_DIRECTIONS),
        (("picturetype", "видкартинки"), PICTURE_KINDS),
        (("roundmode", "режимокругления"), ROUND_MODES),
        (("allowedsign", "допустимыйзнак"), ALLOWED_SIGNS),
        (("allowedlength", "допустимаядлина"), ALLOWED_LENGTHS),
        (("datefractions", "частидаты"), DATE_FRACTIONS),
        (("errorcategory", "категорияошибки"), ERROR_CATEGORIES),
        (("jsonlinebreak", "переносстрокjson"), JSON_LINE_BREAKS),
        (("jsonvaluetype", "типзначенияjson"), JSON_VALUE_TYPES),
        (("jsondateformat", "форматдатыjson"), JSON_DATE_FORMATS),
        (("jsondatewritingvariant", "вариантзаписидатыjson"), JSON_DATE_WRITING_VARIANTS),
        *_ZIP_NAMESPACES,
    )
    for alias in aliases
})
# In standalone BSL these namespaces implement their public property
# subscription directly. Character names retain their own binding rule;
# XML forms/processing and unported XML namespaces have different contracts.
_NON_SUBSCRIPT_FIELDS = frozenset(map(id, (
    CHARS, XML_FORMS, XML_STRING_PROCESSING, XML_SPACES, XML_VALIDATION_TYPES,
)))
DIRECT_FIELD_NAMES = frozenset(key for key, value in NAMES.items()
                               if id(value) not in _NON_SUBSCRIPT_FIELDS)
VALUES = tuple(NAMES.values())
# VALUES retains these immutable singletons, so their identities cannot be reused.
VALUE_IDS = frozenset(map(id, VALUES))
ITERABLES = (SEARCH_DIRECTIONS, SORT_DIRECTIONS, ROUND_MODES)

# Immutable namespace receivers and their actual scalar members. Keep the
# instances alive: types, equal payloads and freshly forged instances confer no
# authority (including authority to dispatch a Python protocol).
ITERABLE_IDS = frozenset(map(id, ITERABLES))
OPAQUE_ENUM_VALUES = (*BSLPictureKind, *BSLSearchDirection, *BSLSortDirection, *BSLRoundMode, *BSLType,
                      *BSLAllowedSign, *BSLAllowedLength, *BSLDateFractions, *_ZIP_ENUM_VALUES, *QuestionDialogMode, *DialogReturnCode)
OPAQUE_ENUM_IDS = frozenset(map(id, OPAQUE_ENUM_VALUES))
FIELD_ONLY_NAMESPACE_IDS = frozenset(map(id, (ALLOWED_SIGNS, ALLOWED_LENGTHS, DATE_FRACTIONS, QUESTION_DIALOG_MODES, DIALOG_RETURN_CODES, PICTURE_KINDS,
    *(ns for _, ns in _ZIP_NAMESPACES))))
METHODLESS_NAMESPACE_IDS = ITERABLE_IDS | FIELD_ONLY_NAMESPACE_IDS | frozenset((id(CHARS),))

"""Native-backed XML character cleanup through its explicit read-only manager.

This filters literal characters only: it does not parse markup, expand entities,
escape text, normalize line endings, or read referenced documents.
"""

from dataclasses import dataclass
import re

from yadinassi.types.values import BSLObject, HostFunction
from yadinassi.text.strings import normalize_utf16_pairs


_INVALID_XML10 = dict.fromkeys([*range(9), 11, 12, *range(14, 32), 0xfffe, 0xffff])
# XML 1.1 additionally excludes these restricted literal C1 controls; NEL
# (#x85) is retained by both versions.
_INVALID_XML11 = _INVALID_XML10 | dict.fromkeys([*range(0x7f, 0x85), *range(0x86, 0xa0)])
_RAW_SURROGATES = re.compile(r"[\ud800-\udfff]")
# Lookarounds inspect original neighbors before deleting any separators.
_LONE_SURROGATES = re.compile(r"[\ud800-\udbff](?![\udc00-\udfff])|(?<![\ud800-\udbff])[\udc00-\udfff]")


def delete_disallowed_xml_characters(text: object, version: object = "1.0") -> str:
    # Exact types prevent implicit String() conversions and arbitrary host hooks.
    if type(text) is not str:
        raise TypeError("УдалитьНедопустимыеСимволыXML: первый аргумент должен иметь тип Строка")
    if type(version) is not str:
        raise TypeError("УдалитьНедопустимыеСимволыXML: версия должна иметь тип Строка")
    if version not in ("1.0", "1.1"):
        raise ValueError("УдалитьНедопустимыеСимволыXML: ожидается версия 1.0 или 1.1")
    if not text.isascii() and _RAW_SURROGATES.search(text):
        # Remove lone halves before combining valid original pairs; deleting
        # forbidden separators must never create a pair of formerly lone halves.
        text = normalize_utf16_pairs(_LONE_SURROGATES.sub("", text))
    return text.translate(_INVALID_XML11 if version == "1.1" else _INVALID_XML10)


@dataclass(frozen=True, eq=False)
class BSLXMLStringProcessingManager(BSLObject):
    """Expose only the observed bilingual cleanup method, without reflection."""

    def __str__(self) -> str:
        return "МенеджерОбработкиСтрокиXML"

    def _bsl_value_deletedisallowedxmlcharacters(self, text, version="1.0"):
        if self is not XML_STRING_PROCESSING:
            from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
            raise BoundaryViolation("unregistered or foreign database receiver")
        return delete_disallowed_xml_characters(text, version)

    _bsl_proc_deletedisallowedxmlcharacters = _bsl_value_deletedisallowedxmlcharacters
    # Alias belongs to this manager, not to arbitrary module exports.
    _bsl_value_удалитьнедопустимыесимволыxml = _bsl_value_deletedisallowedxmlcharacters
    _bsl_proc_удалитьнедопустимыесимволыxml = _bsl_value_deletedisallowedxmlcharacters

    def get_member(self, name: str) -> object:
        if name.casefold() in ("удалитьнедопустимыесимволыxml", "deletedisallowedxmlcharacters"):
            return HostFunction(name, delete_disallowed_xml_characters)
        return super().get_member(name)


XML_STRING_PROCESSING = BSLXMLStringProcessingManager()

__all__ = ["BSLXMLStringProcessingManager", "XML_STRING_PROCESSING",
           "delete_disallowed_xml_characters"]

"""Validate and render the fixed managed-client diagnostic; no package access."""
from hashlib import sha256
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
BODY = '\nСообщить("light-remaining-v1");\n'
STATIC_SHA256 = 'ba1a4136d0991b38ce3b3f5f7065b6529a48dfe748e95f2d32c843bd4e95fb59'
MAX_OUTPUT = 4096
NUMBER = r'\{"U"\}|\{"N",[+-]?[0-9]{1,40}(?:\.[0-9]{1,39})?(?:[eE][+-]?[0-9]{1,3})?\}'
PICTURE = r'(?:picture|undefined|other|unavailable|add-rejected|insert-rejected);(?:empty|nonempty|unavailable)'
RULES = {
    'date.assignment-direct': r'(?:rejected|returned);[RKV]{0,3}',
    'counter.one.1': NUMBER,
    'counter.one.status': r'(?:ended|guard-at-two|rejected);[0-2]',
    'counter.one.final': NUMBER,
    **{name: pattern for prefix, pattern_status in (
        ('counter.natural', r'(?:ended|guard-at-four|rejected);[0-4]'),
        ('counter.capped-form', r'(?:ended|explicit-break|guard-at-four|rejected);[0-4]'),
    ) for name, pattern in (
        *((f'{prefix}.{position}', NUMBER) for position in (1, 2, 3)),
        (f'{prefix}.status', pattern_status), (f'{prefix}.final', NUMBER),
    )},
    **{name: PICTURE for name in ('picture.default', 'picture.undefined',
                                 'picture.add-nonempty', 'picture.insert-nonempty')},
    'picture.string': r'(?:rejected|returned);[1-5]',
}


def validate(raw):
    if type(raw) is not bytes or len(raw) > MAX_OUTPUT:
        raise ValueError('oversized or invalid observation')
    raw = raw.removeprefix(b'\xef\xbb\xbf').replace(b'\r\n', b'\n')
    if not raw.endswith(b'\n'):
        raise ValueError('truncated observation')
    lines = raw.decode('ascii').split('\n')[:-1]
    if (len(lines) != len(RULES) + 2 or lines[0] != 'light-remaining-v1'
            or lines[-1] != 'light-remaining-done'):
        raise ValueError('incomplete observation')
    result = {}
    for (name, rule), line in zip(RULES.items(), lines[1:-1]):
        prefix = name + ': '
        if not line.startswith(prefix) or not re.fullmatch(rule, line[len(prefix):]):
            raise ValueError('unrecognized observation: ' + name)
        result[name] = line[len(prefix):]
    return result


def render(raw):
    if sha256(raw).hexdigest() != STATIC_SHA256:
        raise ValueError('unknown BSL source')
    header, marker, body = raw.decode('utf-8').partition(BODY)
    if not marker:
        raise ValueError('missing main')
    header = re.sub(r'(?m)^(Функция |Процедура |Перем )', r'&НаКлиенте\n\1', header)
    header = header.replace('Сообщить(', 'CaptureLine(')
    body = (marker + body).replace('Сообщить(', 'CaptureLine(')
    return ('&НаКлиенте\nПерем Lines;\n' + header + '''
&НаКлиенте
Процедура CaptureLine(Знач Value)
    Если Lines.Количество() >= 21 Или СтрДлина(Value) > 112 Тогда
        ВызватьИсключение "bounded-observation";
    КонецЕсли;
    Lines.Добавить(Value);
КонецПроцедуры

&НаКлиенте
Функция RunLightObservation() Экспорт
    Lines = Новый Массив;
''' + body + '\n    Возврат Lines;\nКонецФункции\n').encode('utf-8-sig')

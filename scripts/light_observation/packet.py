"""Validate and render the fixed managed-client diagnostic; no package access."""
from hashlib import sha256
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
BODY = '\nСообщить("light-native-v2");\n'
STATIC_SHA256 = 'fc1532d9f114b2e6796ae456cf0be8b0cd3f016316b4fb010478ae3a018cc17e'
MAX_OUTPUT = 4096
RULES = {
    'for.control': 'ended;LLE;3',
    'for.max38': r'(ended|bounded|rejected);[LEG]{0,4};[0-5]',
    'for.above38': r'(ended|bounded|rejected);[LEG]{0,4};[0-5]',
    'date.read': r'(returned|rejected);[RL]{0,3}',
    'date.write': r'(returned|rejected);[RL]{0,3}',
    'array.control': 'RL;ok',
    'json.control': 'returned;0;second',
    **{name: r'(returned|rejected);[01];(first|second|eof|other|next-error)'
       for name in ('json.plain', 'json.omit-leading', 'json.omit-trailing')},
    **{name: r'first|second|other|rejected'
       for name in ('list.get-positive', 'list.get-negative-fraction', 'list.get-negative',
                    'list.bracket-negative-fraction', 'list.bracket-positive-fraction')},
    **{name: r'(added|rejected);(not-read|value|undefined|rejected);[01]'
       for name in ('list.picture-default', 'list.picture-undefined', 'list.picture-string')},
    'list.live': r'(ended|rejected);[123]{0,3};[23]',
}


def validate(raw):
    if type(raw) is not bytes or len(raw) > MAX_OUTPUT:
        raise ValueError('oversized or invalid observation')
    raw = raw.removeprefix(b'\xef\xbb\xbf').replace(b'\r\n', b'\n')
    if not raw.endswith(b'\n'):
        raise ValueError('truncated observation')
    lines = raw.decode('ascii').split('\n')[:-1]
    if (len(lines) != len(RULES) + 2 or lines[0] != 'light-native-v2'
            or lines[-1] != 'light-native-done'):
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
    Если Lines.Количество() >= 21 Или СтрДлина(Value) > 72 Тогда
        ВызватьИсключение "bounded-observation";
    КонецЕсли;
    Lines.Добавить(Value);
КонецПроцедуры

&НаКлиенте
Функция RunLightObservation() Экспорт
    Lines = Новый Массив;
''' + body + '\n    Возврат Lines;\nКонецФункции\n').encode('utf-8-sig')

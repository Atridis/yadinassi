"""Build an isolated native Light-observation mount; never run or pull an image."""
from pathlib import Path
import hashlib
import re

import packet

HERE = Path(__file__).resolve().parent
LANE = "light-observation"
TEMPLATE = '''
&НаКлиенте
Процедура ПриОткрытии(Отказ)
#Если Клиент Тогда
    Попытка
        Если ПараметрЗапуска = "{nonce}" Тогда
            Rows = RunLightObservation();
            W = Новый ЗаписьJSON;
            W.ОткрытьФайл("/tmp/onec-smoke/light-case/observation.json");
            ЗаписатьJSON(W, Новый Структура("nonce,lines", "{nonce}", Rows));
            W.Закрыть();
        КонецЕсли;
    Исключение
        // The verifier rejects missing or partial evidence.
    КонецПопытки;
#КонецЕсли
    ЗавершитьРаботуСистемы(Ложь);
КонецПроцедуры
'''


def render_module(nonce):
    if type(nonce) is not str or not re.fullmatch(r"[0-9a-f]{32}", nonce):
        raise ValueError("invalid run nonce")
    return (
        packet.render((HERE / "light_behavior.bsl").read_bytes()).decode("utf-8-sig")
        + TEMPLATE.format(nonce=nonce)
    ).encode("utf-8-sig")


def prepare(smoke, destination, nonce):
    module = render_module(nonce)
    digests = smoke.stage_inputs(destination, full_suite=True)
    name = "onec-light-observation-" + nonce
    command = smoke.container_command(destination, name, full_suite=True, nonce=nonce)
    expected = ["/smoke/probe.sh", "--full-suite", "--invocation-nonce", nonce]
    if command[-len(expected):] != expected:
        raise ValueError("unexpected baseline entry")
    lane = destination / LANE
    lane.mkdir(mode=0o755)
    for asset in ("packet.py", "observe_client.sh", "observe_runtime.py"):
        target = lane / asset
        target.write_bytes((HERE / asset).read_bytes())
        target.chmod(0o644)
    target = lane / "Module.bsl"
    target.write_bytes(module)
    target.chmod(0o644)
    for source, relative in smoke.staged_files(full_suite=True, client_probe=False).items():
        if hashlib.sha256((destination / relative).read_bytes()).hexdigest() != digests[source]:
            raise ValueError("baseline input changed")
    return command[:-len(expected)] + ["/smoke/" + LANE + "/observe_client.sh", nonce]

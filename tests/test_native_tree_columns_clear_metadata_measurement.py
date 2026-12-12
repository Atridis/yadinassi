"""Actual CD3 BSL with distinguishable reset/retention/error models, no oracle."""
from pathlib import Path
import unittest
from yadinassi import Interpreter
from yadinassi.execution.codegen.native_targets import LINUX_8_3_27_1508
from scripts import native_1c_tree_columns_clear_metadata_contract as wire

ROOT=Path(__file__).resolve().parents[1]
SOURCE=(ROOT/'integrational_tests/measurements/tree_columns_clear_metadata.bsl').read_text(encoding='utf-8')


def emit(target=None, *, source=SOURCE):
    output=[];kwargs={} if target is None else {'native_target':target}
    Interpreter(output.append,**kwargs).execute(source)
    return ('\n'.join(output)+'\n').encode('ascii')


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f'expected one metadata observation site: {old}')
    return source.replace(old, new, 1)


def with_action(action):
    return replace_once(
        SOURCE, 'Если Case = 2 Тогда T.Columns.Очистить(); Иначе T.Columns.Clear(); КонецЕсли;',
        action,
    )


def with_after_metadata(title, width="9"):
    # Model only the returned scalars of the retained reference, after action.
    # The real Clear and all other reads still run, including setup/calibration.
    source = replace_once(SOURCE, 'CCQuery(Знач Ref, Знач Query, Знач Kind, Знач Registry)',
                          'CCQuery(Знач Ref, Знач Query, Знач Kind, Знач Registry, Знач Model = Ложь)')
    source = replace_once(source, '    Если Kind = "W" Тогда Возврат "W" + CCWord(V); КонецЕсли;',
                          f'    Если Model Тогда Если Query = "title" Тогда V = {title}; Иначе V = {width}; КонецЕсли; КонецЕсли;\n'
                          '    Если Kind = "W" Тогда Возврат "W" + CCWord(V); КонецЕсли;')
    source = replace_once(source, 'CCSnapshot(Знач T, Знач Refs, Знач Registry)',
                          'CCSnapshot(Знач T, Знач Refs, Знач Registry, Знач Model = Ложь)')
    source = replace_once(source, 'CCQuery(C,"title","W",Registry) + CCQuery(C,"width","N",Registry)',
                          'CCQuery(C,"title","W",Registry,Model) + CCQuery(C,"width","N",Registry,Model)')
    return replace_once(source, 'After = CCSnapshot(T,Refs,Registry);',
                        'After = CCSnapshot(T,Refs,Registry,Case = 3);')


class MetadataMeasurementTests(unittest.TestCase):
    def test_active_and_retained_before_values_prove_setup(self):
        records=wire.require_available(emit(LINUX_8_3_27_1508));before=records[2]['snapshots'][0]
        self.assertEqual(before['schema'][0][1][1:3],'d9')
        self.assertEqual(before['queries'][16:18],(('W','d'),('N',9)))

    def test_reset_retention_error_and_partial_mutation_are_distinct(self):
        action = 'Если Case = 2 Тогда T.Columns.Очистить(); Иначе T.Columns.Clear(); КонецЕсли;'
        sources = {
            'reset': SOURCE,
            'retain': with_after_metadata('"P"'),
            'error': with_action('Если Case = 3 Тогда ВызватьИсключение "private metadata error"; Иначе '+action+' КонецЕсли;'),
            'partial': with_action(action+' Если Case = 3 Тогда ВызватьИсключение "Метод не найден private-original-action"; КонецЕсли;'),
        }
        records = {mode: wire.require_available(emit(LINUX_8_3_27_1508, source=source))[2]
                   for mode, source in sources.items()}
        self.assertEqual(records['reset']['snapshots'][1]['queries'][16:18],(('W','n'),('N',0)))
        self.assertEqual(records['retain']['snapshots'][1]['queries'][16:18],(('W','d'),('N',9)))
        self.assertEqual(records['error']['status'],'O');self.assertTrue(records['error']['snapshots'][1]['schema'])
        self.assertEqual(records['partial']['status'],'M');self.assertFalse(records['partial']['snapshots'][1]['schema'])

    def test_missing_and_default_target_guard_cannot_be_available(self):
        with self.assertRaises(wire.AvailabilityError):wire.require_available(emit())
        raw=emit(LINUX_8_3_27_1508, source=with_action('ВызватьИсключение "Метод не найден";'))
        self.assertEqual([r['status'] for r in wire.validate_output(raw)],['M']*3)
        with self.assertRaises(wire.AvailabilityError):wire.require_available(raw)

    def test_repeated_capture_and_unsupported_value_fail_closed(self):
        self.assertEqual(emit(LINUX_8_3_27_1508),emit(LINUX_8_3_27_1508))
        raw=emit(LINUX_8_3_27_1508, source=with_after_metadata('Новый Массив'))
        self.assertTrue(raw.endswith(b'CD-3: [XO]\n'))
        with self.assertRaises(wire.ObservationError):wire.validate_output(raw)


if __name__=='__main__':unittest.main()

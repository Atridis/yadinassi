"""Actual DL14 BSL under distinct synthetic lifetimes; none is a native oracle."""
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from yadinassi import Interpreter
from yadinassi.execution.codegen.native_targets import LINUX_8_3_27_1508
from yadinassi.collections.value_trees import BSLValueTreeColumnCollection as Columns, BSLValueTreeColumn as Column
from yadinassi.types.values import HostFunction
from scripts import native_1c_tree_columns_delete_contract as wire

ROOT=Path(__file__).resolve().parents[1]
SOURCE=(ROOT/'integrational_tests/measurements/tree_columns_delete.bsl').read_text(encoding='utf-8')


def emit(source=SOURCE):
    output=[];Interpreter(output.append,native_target=LINUX_8_3_27_1508).execute(source)
    return ('\n'.join(output)+'\n').encode('ascii')


DELETE_ACTION = """            Если Case = 2 Тогда T.Columns.Удалить(C);
            ИначеЕсли Case = 1 Или Case = 3 Или Case = 6 Тогда T.Columns.Delete(0);
            ИначеЕсли Case = 7 Тогда T.Columns.Delete(ForeignColumn);
            ИначеЕсли Case = 8 Тогда T.Columns.Delete();
            ИначеЕсли Case = 9 Тогда T.Columns.Delete(C, 1);
            ИначеЕсли Case = 10 Тогда Result = T.Columns.Delete(C);
            Иначе T.Columns.Delete(C);
            КонецЕсли;"""


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f'expected one Delete observation site: {old}')
    return source.replace(old, new, 1)


@contextmanager
def model(mode):
    method=Columns.get_method;member=Column.get_member
    def selected(receiver,name):
        if name.casefold() not in ('delete','удалить'):return method(receiver,name)
        if mode=='missing':raise ValueError('Метод не найден')
        def action(*args):
            if len(args)!=1:raise TypeError('Неверное количество параметров')
            column=receiver.resolve(args[0])
            if mode=='noop':return
            last=len(receiver.items)==1
            if last and mode=='clear':
                receiver.clear();return
            receiver.items.remove(column)
            for row in receiver.table._all_rows:del row.cells[column]
            column._deleted=True
            if mode=='renamed':column.name='X';column.title='Q';column.width=Decimal(8)
            if last and mode=='partial':raise ValueError('Метод не найден original-action-private')
        return HostFunction(name,action,returns_value=mode=='expression')
    def value(receiver,name):
        if mode in ('retained','renamed') and receiver._deleted:
            if name.casefold() in ('name','имя'):return receiver.name
            if name.casefold() in ('title','заголовок'):return receiver.title
            if name.casefold() in ('width','ширина'):return receiver.width
        return member(receiver,name)
    with patch.object(Columns,'get_method',selected),patch.object(Column,'get_member',value):yield


class DeleteMeasurementTests(unittest.TestCase):
    def test_current_linux_last_column_result_is_observed(self):
        records=wire.require_available(emit());self.assertEqual(len(records),14)
        for i in (2,3):
            self.assertEqual(records[i]['status'],'S')
            self.assertEqual(records[i]['snapshots'][1]['nodes'],())
            self.assertEqual(records[i]['snapshots'][1]['schema'],())
        self.assertEqual(emit(),emit())

    def test_both_aliases_and_exact_fixed_arguments(self):
        calls=[]
        procedure=Columns._bsl_proc_delete.__code__
        expression=Columns._bsl_value_delete.fget.__code__
        def watch(frame,event,arg):
            if event=='call' and frame.f_code in (procedure,expression):
                calls.append((frame.f_code, tuple(
                    type(value) if isinstance(value,Column) else value
                    for value in frame.f_locals.get('arguments',()))))
        self.assertIn(DELETE_ACTION, SOURCE)
        previous=sys.getprofile()
        sys.setprofile(watch)
        try:
            records=wire.require_available(emit())
        finally:
            sys.setprofile(previous)
        self.assertEqual(calls, [
            (procedure,(0,)), (procedure,(Column,)), (procedure,(0,)),
            (procedure,(Column,)), (procedure,(Column,)), (procedure,(0,)),
            (procedure,(Column,)), (procedure,()), (procedure,(Column,1)),
            (expression,()), *((procedure,(Column,)),)*4,
        ])
        self.assertEqual([r['status'] for r in records[:2]],['S','S'])
        self.assertEqual([r['status'] for r in records[6:10]],['O','O','A','O'])

    def test_lifetimes_and_retained_metadata_are_independent_observations(self):
        outputs={}
        for mode in ('preserve','clear','retained','renamed'):
            with model(mode):outputs[mode]=wire.require_available(emit())
        preserved=outputs['preserve'][2]['snapshots'][1];cleared=outputs['clear'][2]['snapshots'][1]
        self.assertEqual(len(preserved['nodes']),3);self.assertEqual(len(cleared['nodes']),0)
        self.assertEqual(outputs['retained'][2]['snapshots'][1]['queries'][15:18],(('W','a'),('W','d'),('N',9)))
        self.assertEqual(outputs['renamed'][2]['snapshots'][1]['queries'][15:18],(('W','f'),('W','e'),('N',8)))
        self.assertEqual(len(outputs['preserve'][13]['snapshots'][1]['nodes']),5)
        self.assertEqual(preserved['queries'][15:18],(('E',None),)*3)
        self.assertEqual(cleared['queries'][15:18],(('W','n'),('W','n'),('N',0)))
        # Held child Add distinguishes preserved child storage from root forwarding.
        self.assertNotEqual(outputs['preserve'][11]['snapshots'][1],outputs['clear'][11]['snapshots'][1])

    def test_expression_partial_action_and_followup_failures_do_not_imply_rollback(self):
        expression=replace_once(SOURCE, 'Result = T.Columns.Delete(C);',
                                'T.Columns.Delete(C); Result = Неопределено;')
        records=wire.require_available(emit(expression))
        self.assertEqual(records[9]['status'],'S');self.assertEqual(records[9]['expression'],'U_')
        partial=replace_once(SOURCE, DELETE_ACTION, DELETE_ACTION+
                            ' Если Case = 3 Тогда ВызватьИсключение "Метод не найден original-action-private"; КонецЕсли;')
        records=wire.require_available(emit(partial))
        self.assertEqual(records[2]['status'],'M');self.assertNotEqual(*records[2]['snapshots'])
        # Observe the real failures and rebuild after a successful operation.
        records=wire.require_available(emit())
        self.assertEqual(records[10]['status'],'S');self.assertEqual(records[10]['follow_status'],'O')
        self.assertEqual(records[13]['phase'],5);self.assertEqual(records[13]['follow_status'],'S')

    def test_missing_noop_and_bad_setup_do_not_pass_positive_gate(self):
        for action in ('ВызватьИсключение "Метод не найден";', 'Result = Неопределено;'):
            with self.subTest(action=action):
                raw=emit(replace_once(SOURCE,DELETE_ACTION,action))
                records=wire.validate_output(raw)
                self.assertEqual(*records[0]['snapshots'])
                with self.assertRaises(wire.AvailabilityError):wire.require_available(raw)
        raw=emit();bad=raw.replace(b'WdN9',b'WdN8')
        self.assertNotEqual(raw,bad)
        with self.assertRaises(wire.AvailabilityError):wire.require_available(bad)

    def test_unsupported_retained_scalar_fails_observer_without_raw_diagnostics(self):
        source=replace_once(SOURCE, 'ИначеЕсли Query = "title" Тогда V = Ref.Title;',
                            'ИначеЕсли Query = "title" Тогда V = Ref.Title; Если Ref.Name = "" Тогда V = Новый Массив; КонецЕсли;')
        raw=emit(source)
        self.assertIn(b'DL-3: [XO]',raw)
        with self.assertRaises(wire.ObservationError):wire.validate_output(raw)
        self.assertNotIn(b'object at',raw)


if __name__=='__main__':unittest.main()

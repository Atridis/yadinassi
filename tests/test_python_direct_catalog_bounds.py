"""Catalog preparation retains scoped authority without text/work quotas."""
from types import CodeType
import unittest
from unittest.mock import patch
from yadinassi import BSLError
from yadinassi.db.catalog.catalog_object_preparation import _ObjectInterpreter,prepare_catalog_object
from yadinassi.execution.direct.python_direct_catalog_preparation import CatalogPreparationBoundary,prepared_validator
from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
from yadinassi.execution.codegen.direct_emitter import compile_owned
from yadinassi.syntax.parser import parse
import test_catalog_object_preparation as catalog_fixture


def handler(body):return 'Процедура ПередЗаписью(Отказ) '+body+' КонецПроцедуры'


def invoked_names(code):
    # Owned hot plans deliberately do not retain the pretty-printed source.
    # Guard references still exist in the actual generated nested functions.
    yield from code.co_names
    for child in code.co_consts:
        if type(child) is CodeType:
            yield from invoked_names(child)

class DirectCatalogBoundsTests(unittest.TestCase):
    def setUp(self):
        catalog_fixture.CatalogObjectPreparationTests.setUp(self)

    def test_large_source_and_intermediate_text_without_database_writes(self):
        source=handler('x="'+'x'*1024+'";'+'x=x+x;'*8+'Если СтрДлина(x)=262144 Тогда Наименование="success"; КонецЕсли;') + ' '*17000
        with patch.object(self.context.backend,'begin_write',side_effect=AssertionError('write')):
            self.assertEqual(prepare_catalog_object(source,self.card),(False,()))
        self.assertEqual(self.card.get_member('Description'),'success');self.assertTrue(self.card.is_new())
        self.assertIsNone(self.card._pending_write)

    def test_large_cumulative_intermediate_text(self):
        source=handler('x="'+'я'*2048+'";'+'x=x+x;'*4+'x;'*20)
        self.assertEqual(prepare_catalog_object(source,self.card),(False,()))

    def test_numeric_intermediate_and_literal_bounds(self):
        for body in ('x=100000000000000000000000000000000;x=x*x;x=x*x;',
                     'x='+('9'*600)+';',
                     'Если '+('9'*600)+' Тогда x=1;КонецЕсли;',
                     'x="prefix"+'+('9'*600)+';'):
            with self.subTest(body=body[:30]),self.assertRaisesRegex(BSLError,'numeric budget'):
                prepare_catalog_object(handler(body),self.card)

    def test_long_handler_and_nested_routine(self):
        source=handler('Helper();') + ' Процедура Helper() I=0; Пока I<17000 Цикл I=I+1; Продолжить; КонецЦикла; Если I=17000 Тогда Наименование="success"; КонецЕсли; КонецПроцедуры'
        self.assertEqual(prepare_catalog_object(source,self.card),(False,()))
        self.assertEqual(self.card.get_member('Description'),'success')

    def test_cached_validator_rejects_stale_plan(self):
        source=handler('x="abc";')
        first=prepared_validator(self.card._manager,source)
        self.assertEqual(prepare_catalog_object(source,self.card),(False,()))
        self.assertIs(first,prepared_validator(self.card._manager,source))
        from dataclasses import replace
        stale=replace(first,_key=first._key[:-1])
        self.card._manager._direct_validator_plan=stale
        refreshed=prepared_validator(self.card._manager,source)
        self.assertIsNot(refreshed,stale)
        with self.assertRaises(ValueError):prepared_validator(self.card._manager,source,prepared=stale)

    def test_short_circuit_and_early_return_skip_unreached_large_values(self):
        huge='9'*600
        for body in ('Если Ложь И '+huge+' Тогда x=1;КонецЕсли;',
                     'Если Истина Или '+huge+' Тогда x=1;КонецЕсли;',
                     'Возврат;x='+huge+';'):
            with self.subTest(body=body[:30]):self.assertEqual(prepare_catalog_object(handler(body),self.card),(False,()))

    def test_exact_scalar_guard_never_calls_foreign_hooks_or_traverses(self):
        vm=_ObjectInterpreter(self.card,lambda record:None);self.addCleanup(vm.close)
        boundary=CatalogPreparationBoundary(vm);boundary.enter();self.addCleanup(boundary.leave)
        seen=[]
        class Evil(str):
            def __len__(self):seen.append('len');raise AssertionError
            def __str__(self):seen.append('str');raise AssertionError
            def encode(self,*args):seen.append('encode');raise AssertionError
        value=Evil('x');container=[value];container.append(container)
        self.assertIs(boundary.preparation_value(value),value)
        self.assertIs(boundary.preparation_value(container),container)
        boundary.revoke()
        with self.assertRaises(BoundaryViolation):boundary.preparation_value('x')
        self.assertEqual(seen,[])

    def test_dead_branch_no_cost_and_regular_compiler_profile_unchanged(self):
        source=handler('Если Ложь Тогда x=1;x=x+x;КонецЕсли;')
        self.assertEqual(prepare_catalog_object(source,self.card),(False,()))
        code='X=1;X=X+1;'
        base=compile_owned(parse(code),source_text=code,source_name='bounds.bsl')
        explicit=compile_owned(parse(code),source_text=code,source_name='bounds.bsl',catalog_budget=False)
        self.assertEqual(base.generated_source,explicit.generated_source)
        self.assertNotIn('preparation_',base.generated_source)
        budgeted=compile_owned(parse(code),source_text=code,source_name='bounds.bsl',catalog_budget=True,meter_loops=True)
        self.assertIn('preparation_',budgeted.generated_source)

import test_python_direct_catalog_preparation as main_fixture
import test_python_direct_transaction_preparation as transaction_fixture
from yadinassi.db import database_transactions as tx

class DirectCatalogBoundsWriteTests(unittest.TestCase):
    def setUp(self):
        main_fixture.DirectCatalogPreparationTests.setUp(self, allow_extensions=True)

    def test_selected_standalone_write_failure_never_persists(self):
        with patch.object(CatalogPreparationBoundary,'preparation_step',side_effect=ValueError('fixture preparation failure')),self.assertRaisesRegex(BSLError,'fixture preparation failure'):
            self.card.write()
        self.assertTrue(self.card.is_new());self.assertIsNone(self.card._pending_write)
        self.assertIsNone(self.db.backend._active)
        self.assertIs(self.card._manager.select().next(),False)
        self.card.write()
        self.assertFalse(self.card.is_new())
        selection=self.card._manager.select()
        self.assertIs(selection.next(),True)
        self.assertEqual(selection.get_member('Ref').reference_uuid,self.card.get_member('Ref').reference_uuid)
        self.assertIs(selection.next(),False)

    def test_uncaught_preparation_failure_rolls_back_owned_transaction_prior_stage(self):
        ref=self.warehouse.get_member('Ссылка');original=ref.get_object(ref).get_member('Наименование')
        owners=[]
        def probe():
            with transaction_fixture.DirectTransactionPreparationTests.activation(self):
                tx.begin(self.db.backend)
                self.warehouse.set_member('Наименование','must rollback');self.warehouse.write()
                owners.append(tx.current(self.db.backend))
                with patch.object(CatalogPreparationBoundary,'preparation_step',side_effect=ValueError('fixture preparation failure')):self.card.write()
        self.vm.register_function('Probe',probe)
        with self.assertRaisesRegex(BSLError,'fixture preparation failure'):self.vm.execute('Probe();')
        transaction_fixture.DirectTransactionPreparationTests.clean(self)
        self.assertEqual(ref.get_object(ref).get_member('Наименование'),original)
        self.assertIs(self.card._manager.select().next(),False)
        self.assertIsNone(self.card._pending_write);self.assertIsNone(self.warehouse._pending_write)
        self.assertEqual(owners[0].leases,0)

    def test_owned_transaction_preserves_prior_stage_without_failed_participant(self):
        def probe():
            with transaction_fixture.DirectTransactionPreparationTests.activation(self):
                tx.begin(self.db.backend)
                self.warehouse.set_member('Наименование','prior stage');self.warehouse.write()
                owner=tx.current(self.db.backend);requests=owner.unit.requests;participants=owner.participants
                with patch.object(CatalogPreparationBoundary,'preparation_step',side_effect=ValueError('fixture preparation failure')),self.assertRaisesRegex(BSLError,'fixture preparation failure'):
                    self.card.write()
                self.assertIs(owner.unit.requests,requests);self.assertIs(owner.participants,participants)
                self.assertEqual(len(requests),1);self.assertEqual(owner.leases,0)
                self.assertTrue(self.card.is_new());self.assertIsNone(self.card._pending_write)
                tx.commit(self.db.backend)
        self.vm.register_function('Probe',probe);self.vm.execute('Probe();')
        transaction_fixture.DirectTransactionPreparationTests.clean(self)
        self.assertIs(self.card._manager.select().next(),False)
        ref=self.warehouse.get_member('Ссылка');self.assertEqual(ref.get_object(ref).get_member('Наименование'),'prior stage')
        # New admitted root/preparation can reuse its plan after the caught failure.
        self.vm.register_function('WriteCard',self.card.write);self.vm.execute('WriteCard();')
        self.assertFalse(self.card.is_new());transaction_fixture.DirectTransactionPreparationTests.clean(self)

if __name__=='__main__':unittest.main()

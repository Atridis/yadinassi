"""Live behavior migrated from retired compiled-engine tests.

No legacy oracle or fallback. Unsupported live behavior must fail normally.
Engine flags, registry layouts, tier counters and old node-visitor ABI are retired.
"""
from decimal import Decimal
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from yadinassi import BSLError, Interpreter
from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
from yadinassi.syntax.parser import parse
from yadinassi.types.errors import BSLRuntimeError
from yadinassi.types.values import Reference

class CompiledForSlotTests(unittest.TestCase):
    def test_bounds_once_and_live_counter_mutation(self):
        trace = []
        vm = Interpreter(execution_backend='python-direct', allow_extensions=True)
        vm.register_function('StartBound', lambda: trace.append('start') or Decimal(1))
        vm.register_function('EndBound', lambda: trace.append('end') or Decimal(6))
        vm.execute('total=0;For i=StartBound() To EndBound() Do i=i+1;total=total+i;EndDo;')
        self.assertEqual(trace, ['start', 'end'])
        self.assertEqual(vm.variables['total'], 12)
        self.assertEqual(vm.variables['i'], 7)

    def test_reference_counter_keeps_get_and_set_authority(self):
        for mode in ('python-direct',):
            value = [Decimal(0)]; writes = []; reads = []
            def get():
                reads.append(value[0]); return value[0]
            def set_value(new):
                writes.append(new); value[0] = new
            vm = Interpreter(execution_backend=mode, allow_extensions=True)
            self.addCleanup(vm.close)
            # Exercise the live host reference via a separately compiled BSL
            # by-reference routine, not the retired visitor's vm.locals.
            vm.variables['actual'] = Reference(get, set_value)
            vm.execute('Procedure CountThrough(i) For i=1 To 3 Do EndDo; EndProcedure')
            vm.execute('CountThrough(actual);')
            self.assertEqual(writes, list(map(Decimal, (1, 2, 3, 4))))
            self.assertEqual(len(reads), 7)
            self.assertEqual(value[0], 4)

    def test_host_installed_reference_invalidates_plain_local_slot(self):
        vm = Interpreter(execution_backend='python-direct', allow_extensions=True)
        self.addCleanup(vm.close)
        current = [Decimal(1)]; writes = []
        reference = Reference(lambda: current[0], lambda value: (writes.append(value), current.__setitem__(0, value)))
        # A direct routine owns its locals; a host cannot swap that storage
        # behind the compiled slot while a callback is running.
        vm.register_function('Install', lambda: setattr(vm, 'locals', {'i': reference}))
        try:
            with self.assertRaisesRegex(BoundaryViolation, 'restricted context changed'):
                vm.execute('For i=1 To 2 Do Install(); After=True; EndDo;')
            self.assertEqual(vm.variables['i'], 1)
            self.assertNotIn('after', vm.variables)
            self.assertEqual(writes, [])
            self.assertEqual(current, [Decimal(1)])
            self.assertIs(vm.locals['i'], reference)
        finally:
            vm.locals = None

    def test_host_installed_import_invalidates_counter_write(self):
        vm = Interpreter(execution_backend='python-direct', allow_extensions=True)
        vm.register_function('Install', lambda: vm.imports.__setitem__('i', object()))
        with self.assertRaisesRegex(BoundaryViolation, 'foreign import binding'):
            vm.execute('For i=1 To 2 Do Install();EndDo;')
        self.assertEqual(vm.variables['i'], 1)

    def test_host_installed_configuration_check_assignment_is_authoritative(self):
        vm = Interpreter(execution_backend='python-direct', allow_extensions=True)
        self.addCleanup(vm.close)
        calls = []
        class Configuration:
            def check_assignment(self, name, owner):
                calls.append(name)
                raise ValueError('assignment revoked by configuration')
        configuration = Configuration()
        vm.register_function('Install', lambda: setattr(vm, '_configuration_runtime', configuration))
        try:
            with self.assertRaisesRegex(BoundaryViolation, 'restricted context changed'):
                vm.execute('For i=1 To 2 Do Install(); After=True; EndDo;')
            self.assertEqual(calls, [])
            self.assertEqual(vm.variables['i'], 1)
            self.assertNotIn('after', vm.variables)
            self.assertIs(vm._configuration_runtime, configuration)
        finally:
            vm._configuration_runtime = None

    def test_host_removed_readonly_name_does_not_recreate_plain_slot(self):
        vm = Interpreter(execution_backend='python-direct', allow_extensions=True)
        vm.variables['thisobject'] = Decimal(0)
        vm.register_function('Install', lambda: vm.variables.pop('thisobject'))
        with self.assertRaises(BSLRuntimeError):
            vm.execute('For ThisObject=1 To 2 Do Install();EndDo;')
        self.assertNotIn('thisobject', vm.variables)

    def test_lexical_var_shadows_module_counter_slot(self):
        # Both ordinary prefixes were observed on Linux 1C 8.3.27.1508:
        # a routine-local counter leaves the outer value intact; without the
        # declaration, the same loop mutates that outer value.
        for var, outer in (('Var i;', 42), ('', 11)):
            source = ('Var i;Procedure F() ' + var +
                      'For i=1 To 2 Do i=10;EndDo;EndProcedure i=42;F();')
            for entry in ('execute', 'prepare'):
                with self.subTest(var=var, entry=entry):
                    vm = Interpreter()
                    self.addCleanup(vm.close)
                    if entry == 'prepare':
                        vm.execute_prepared(vm.prepare(source))
                    else:
                        vm.execute(source)
                    self.assertEqual(vm.variables['i'], Decimal(outer))

    def test_supplied_ast_rejects_declaration_moved_into_routine_loop(self):
        for entry in ('execute_program', 'prepare_program'):
            with self.subTest(entry=entry):
                source = 'Procedure F()\nVar i;For i=1 To 2 Do i=10;EndDo;EndProcedure F();'
                program = parse(source, 'moved-declaration.bsl')
                body = program[0].body
                declaration = body.pop(0)
                body[0].body.insert(0, declaration)
                vm = Interpreter()
                self.addCleanup(vm.close)
                with self.assertRaisesRegex(BSLError, 'внутри цикла подпрограммы') as caught:
                    getattr(vm, entry)(program)
                error = caught.exception
                self.assertEqual((error.source, error.line, error.column),
                                 ('moved-declaration.bsl', 2, 1))
                self.assertFalse(vm.variables)

    def test_loop_var_rule_applies_to_nested_blocks_but_not_module_loops(self):
        for beginning in ('For i=1 To 2 Do', 'For Each i In A Do', 'While True Do'):
            source = ('R=1;Procedure F()\nVar local;\n' + beginning +
                      ' If True Then Try Except EndTry; EndIf; EndDo; EndProcedure')
            for entry in ('execute_program', 'prepare_program'):
                with self.subTest(loop=beginning, entry=entry):
                    program = parse(source, 'nested-var.bsl')
                    routine = program[1]
                    declaration = routine.body.pop(0)
                    routine.body[0].body[0].branches[0][1][0].handler.append(declaration)
                    vm = Interpreter()
                    self.addCleanup(vm.close)
                    with self.assertRaises(BSLError) as caught:
                        getattr(vm, entry)(program)
                    self.assertEqual((caught.exception.source, caught.exception.line,
                                      caught.exception.column), ('nested-var.bsl', 2, 1))
                    self.assertFalse(vm.variables)
        vm = Interpreter()
        self.addCleanup(vm.close)
        program = parse('For i=1 To 1 Do Var value; value=7; EndDo;')
        vm.execute_prepared(vm.prepare_program(program))
        self.assertEqual(vm.variables['value'], Decimal(7))

import unittest

from yadinassi import Interpreter


class StaticConstructorLoweringTests(unittest.TestCase):
    def test_standalone_static_classes_call_python_directly(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        plan = vm.prepare('''
            W = New JSONWriter;
            W2 = Новый ЗаписьJSON;
            R = New JSONReader;
            X = New XMLWriter;
            T = Новый ТаблицаЗначений;
            L = New ValueList;
            N = New NumberQualifiers(6, 2);
            D = New TypeDescription("String");
            U = New UUID("00000000-0000-0000-0000-000000000000");
        ''')
        generated = plan._plan.generated_source
        self.assertNotIn('resolve_service', generated)
        self.assertIn('w = _New_BSLJSONWriter()', generated)
        self.assertIn('w2 = _New_BSLJSONWriter()', generated)
        vm.execute_prepared(plan)
        self.assertIs(type(vm.variables['w']), type(vm.variables['w2']))
        for name in ('t', 'l'):
            self.assertEqual(vm.variables[name].get_method('Count')(), 0)

    def test_real_boundaries_keep_their_own_paths(self):
        vm = Interpreter()
        self.addCleanup(vm.close)
        plan = vm.prepare('''
            D = New ("JSONWriter");
            S = New MemoryStream;
            F = New File("example");
            T = New TypeDescription("String",,);
        ''')
        generated = plan._plan.generated_source
        self.assertIn('_Construct(', generated)
        for name in ('memorystream', 'file'):
            self.assertIn("resolve_service('new:" + name + "'", generated)
        self.assertIn("resolve_optional_service('new:typedescription'", generated)

        vm = Interpreter(allow_extensions=True)
        self.addCleanup(vm.close)
        plan = vm.prepare('W = New JSONWriter;')
        self.assertIn("resolve_service('new:jsonwriter'", plan._plan.generated_source)

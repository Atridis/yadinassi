"""Static built-ins already admitted by source-session execution."""
from collections import Counter
from contextlib import closing
import sys
import unittest

from test_configuration_source_runtime import source
from yadinassi.configuration.configuration_source_runtime import SourceApplication
from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
from yadinassi.execution.codegen.direct_emitter import compile_owned
from yadinassi.formats.json.json_dates import BSLJSONSerializerSettings
from yadinassi.http.http_client import BSLHTTPRequest
from yadinassi.streams.data_hashing import BSLDataHashing
from yadinassi.streams.file_io import BSLFile
from yadinassi.syntax.parser import parse
from yadinassi.types.unique_identifiers import BSLUUID
from yadinassi.types.values import HostFunction


class SourceDetachedConstructorsTests(unittest.TestCase):
    def test_static_builtin_families_call_real_classes_in_source_execution(self):
        code = (
            'F=New File("readme.txt"); Q=Новый HTTPЗапрос("/item"); '
            'D=New DataHashing(HashFunction.SHA256); P=Новый НастройкиСериализацииJSON; '
            'U=New UUID("00000000-0000-0000-0000-000000000001"); '
            'V=New FixedStructure("Value",7); N=V.Value;'
        )
        classes = {'f': BSLFile, 'q': BSLHTTPRequest, 'd': BSLDataHashing,
                   'p': BSLJSONSerializerSettings, 'u': BSLUUID}
        plan = compile_owned(parse(code), source_text=code, source_name='constructors.bsl',
                             source_scopes=True, source_dispatch=True, meter_loops=True)
        frames = Counter()
        constructors = {cls.__init__.__code__: cls.__name__ for cls in classes.values()}

        def profile(frame, event, value):
            if event != 'call':
                return
            if frame.f_code in constructors:
                frames[constructors[frame.f_code]] += 1
            if frame.f_code.co_name == 'resolve_service':
                name = frame.f_locals.get('name')
                if type(name) is str and name.startswith('new:'):
                    frames['factory:' + name] += 1

        with closing(SourceApplication(source(), output=lambda _: None)) as app:
            app.start()
            previous = sys.getprofile()
            try:
                sys.setprofile(profile)
                app.interpreter.execute(code)
            finally:
                sys.setprofile(previous)
            for key, cls in classes.items():
                with self.subTest(key=key):
                    self.assertIs(type(app.interpreter.variables[key]), cls)
                    self.assertIn(f'{key} = _New_{cls.__name__}(', plan.generated_source)
            self.assertEqual(app.interpreter.variables['n'], 7)
        self.assertEqual(frames, Counter({cls.__name__: 1 for cls in classes.values()}))

    def test_constructor_does_not_call_replaced_source_registry_entry(self):
        events = []
        def replacement(*args):
            events.append('replacement')
            return BSLFile('wrong.txt')
        with closing(SourceApplication(source(), output=lambda _: None)) as app:
            app.start()
            vm = app.interpreter
            vm.types['file'] = HostFunction('File', replacement)
            with self.assertRaises(BoundaryViolation):
                vm.execute('F=New File("expected.txt");')
            self.assertNotIn('f', vm.variables)
        self.assertEqual(events, [])

    def test_revocation_while_evaluating_constructor_argument_does_not_publish(self):
        events = []
        def output(value):
            events.append(value)
            if value == 'argument':
                vm.types.pop('file')
        with closing(SourceApplication(source(), output=output)) as app:
            app.start()
            vm = app.interpreter
            with self.assertRaises(BoundaryViolation):
                vm.execute('Function Argument() Message("argument"); Return "valid"; EndFunction; '
                           'F=New File(Argument());')
            self.assertNotIn('f', vm.variables)
        self.assertEqual(events, ['argument'])

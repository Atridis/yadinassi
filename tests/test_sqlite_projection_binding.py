"""Physical SQL projection metadata is bound once per selected page."""
import cProfile
from contextlib import closing
from inspect import unwrap
from pathlib import Path
from tempfile import TemporaryDirectory
from types import CodeType
import unittest
from uuid import UUID, uuid4

from test_document_queries import report_files
from yadinassi import Interpreter
from yadinassi.configuration.configuration_xml import import_configuration
from yadinassi.db.database_context import SQLiteDBContext
from yadinassi.db.sqlite.sqlite_catalog import _View
from yadinassi.db.sqlite.sqlite_documents import DocumentView


def fixture(width):
    files = report_files()

    def attributes():
        return ''.join(f'<Attribute uuid="{uuid4()}"><Properties><Name>F{i}</Name>'
                       '<Type><v8:Type>xs:boolean</v8:Type></Type></Properties></Attribute>'
                       for i in range(width)).encode()

    path = 'Catalogs/Products.xml'
    files[path] = files[path].replace(b'</ChildObjects>', attributes() + b'</ChildObjects>')
    path = 'Documents/Orders.xml'
    source = files[path].replace(b'</ChildObjects></TabularSection>',
                                 attributes() + b'</ChildObjects></TabularSection>')
    before, after = source.rsplit(b'</ChildObjects>', 1)
    files[path] = before + attributes() + b'</ChildObjects>' + after
    return import_configuration(files)


def lexical_codes(code):
    yield code
    for value in code.co_consts:
        if isinstance(value, CodeType):
            yield from lexical_codes(value)


class SQLiteProjectionBindingTests(unittest.TestCase):
    def test_projection_does_not_hash_metadata_or_resolve_attributes_per_row(self):
        with TemporaryDirectory() as folder, SQLiteDBContext.create(
                Path(folder)/'projection.sqlite', fixture(32)) as db, closing(
                Interpreter(database_context=db)) as vm:
            vm.execute('''For I=1 To 64 Do
If I<=32 Then C=Catalogs.Products.CreateItem();C.Code=String(I);C.F0=True;C.F1=False;C.Write();EndIf;
D=Documents.Orders.CreateDocument();D.Number=String(I);D.Date=Date(2026,1,1);
D.F0=True;D.F1=False;If I<=32 Then For J=1 To 4 Do R=D.Lines.Add();R.F0=True;R.F1=False;EndDo;EndIf;D.Write();EndDo;''')
            cases = (
                ('TOP 32 ', 'Catalog.Products', 'Code', _View._projection_row),
                ('', 'Catalog.Products', 'Code', _View._projection_row),
                ('TOP 32 ', 'Document.Orders', 'Number', DocumentView._project_header),
                ('', 'Document.Orders', 'Number', DocumentView._project_header),
                ('TOP 32 ', 'Document.Orders.Lines', 'LineNumber', DocumentView.ordered_document_part),
                ('', 'Document.Orders.Lines', 'LineNumber', DocumentView.scan_document_values),
            )
            for top, source, order, decoder in cases:
                with self.subTest(top=top, source=source):
                    vm.variables['sql'] = (f'SELECT {top}F1 AS B,F0 AS A,F1 AS Again,{order},Ref AS Owner '
                                           f'FROM {source} ORDER BY {order}')
                    vm.execute('Q=New Query(Sql);')
                    prepared = vm.prepare('Q.Execute()')
                    vm.execute_prepared(prepared)
                    trace = []
                    connection = db.backend._read_handle.connection
                    connection.set_trace_callback(trace.append)
                    profile = cProfile.Profile()
                    try:
                        result = profile.runcall(vm.execute_prepared, prepared)
                    finally:
                        connection.set_trace_callback(None)
                    count = 32 if top or source == 'Catalog.Products' else (128 if order == 'LineNumber' else 64)
                    self.assertEqual(len(result._rows), count)
                    self.assertEqual([row[:3] for row in result._rows], [(False, True, False)]*count)
                    expected = ([n for n in range(1,count//32+1) for _ in range(32)]
                                if order == 'LineNumber' else sorted(map(str, range(1, 33 if source == 'Catalog.Products' else 65)))[:count])
                    self.assertEqual([row[3] for row in result._rows], expected)
                    self.assertEqual(len({row[4].reference_uuid for row in result._rows}), 32 if order == 'LineNumber' else count)
                    if top:
                        self.assertEqual(len(trace), 1, trace)
                        self.assertTrue(trace[0].endswith('LIMIT 32'), trace)
                    code = unwrap(decoder).__code__
                    codes = set(lexical_codes(code))
                    stats = profile.getstats()
                    entries = [stat for stat in stats if stat.code in codes]
                    self.assertTrue(any(entry.code is code for entry in entries), source)
                    calls = sum(call.callcount for entry in entries for call in entry.calls or ()
                                if call.code in (UUID.__hash__.__code__,
                                                 DocumentView._projected_attributes.__code__))
                    self.assertEqual(calls, 0, 'projection binding belongs to the page, not the row loop')
                    # Include the new binding helpers themselves: moving the same
                    # per-row hashes into another function is not an improvement.
                    for stat in stats:
                        if getattr(stat.code, 'co_name', '') in ('_projection_definitions', '_projection_positions'):
                            codes.update(lexical_codes(stat.code))
                    hashes = sum(call.callcount for entry in stats if entry.code in codes
                                 for call in entry.calls or () if call.code is UUID.__hash__.__code__)
                    if source == 'Document.Orders':
                        # The residual port can return one document per page.
                        # Binding costs at most its old projection hash count,
                        # while the repeated schema scans still disappear.
                        self.assertLessEqual(hashes, count*4)
                        resolutions = sum(stat.callcount for stat in stats
                                          if stat.code is DocumentView._projected_attributes.__code__)
                        self.assertLessEqual(resolutions, 1 if top else count)
                    else:
                        self.assertLess(hashes, count*32)
                        if order == 'LineNumber' and not top:
                            bindings = sum(stat.callcount for stat in stats
                                           if getattr(stat.code, 'co_name', '') == '_projection_positions')
                            self.assertLessEqual(bindings, 32)  # empty owner pages need no positions

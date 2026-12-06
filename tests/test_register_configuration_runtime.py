"""Integration of explicit module execution with owned v8 register schemas."""
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from io import StringIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from yadinassi import BSLRuntimeError
from yadinassi.cli import main
from yadinassi.configuration.configuration_modules import MODULE_RUNTIME
from yadinassi.configuration.configuration_runtime import ConfigurationApplication
from yadinassi.configuration.configuration_xml import import_configuration
from yadinassi.db.database_context import SQLiteDBContext
from configuration_runtime_fixture import CLIENT, module_files
from test_information_registers import register_files


def combined_files():
    files = register_files()
    modules = module_files([CLIENT])
    files['Configuration.xml'] = files['Configuration.xml'].replace(
        b'</ChildObjects>', b'<CommonModule>Tools</CommonModule></ChildObjects>')
    files.update({k: v for k, v in modules.items() if k.startswith('CommonModules/')})
    return files


def register_cli_fixture(*, periodic=False):
    files = combined_files()
    if periodic:
        name = 'InformationRegisters/Prices.xml'
        files[name] = files[name].replace(b'Nonperiodical', b'Day')
    period = 'R.Period=Date(2024,1,2,12,0,0);' if periodic else ''
    prepare = ('R=InformationRegisters.Prices.CreateRecordManager();' + period
               + 'R.Item="A";R.Region="North";R.Price=Tools.Double(5);R.Enabled=True;')
    table = 'InformationRegister.Prices.SliceLast(&At)' if periodic else 'InformationRegister.Prices'
    parameter = 'Q.SetParameter("At",Date(2024,1,2));' if periodic else ''
    read = (f'Q=New Query("SELECT Price FROM {table}");' + parameter
            + 'S=Q.Execute().Select();If S.Next() Then Message(S.Price); EndIf;')
    module = ('Procedure Put() Export ' + prepare + 'R.Write();' + read + ' EndProcedure\n'
              + 'Procedure ReadBack() Export ' + read + ' EndProcedure\n'
              + 'Procedure DeleteRecord() Export ' + prepare + 'R.Delete(); EndProcedure\n'
              + 'Function BorrowRecord() Export Return InformationRegisters.Prices.CreateRecordManager(); EndFunction')
    modules = module_files([('RegisterActions', module, {})])
    files['Configuration.xml'] = files['Configuration.xml'].replace(
        b'</ChildObjects>', b'<CommonModule>RegisterActions</CommonModule></ChildObjects>')
    files.update({k: v for k, v in modules.items() if k.startswith('CommonModules/')})
    return files


def check_register_cli(test, files, storage_version):
    config = import_configuration(files, numbering_policy='decimal_v1', module_runtime=MODULE_RUNTIME)
    test.assertEqual(len(config.information_registers), 1)
    test.assertEqual(len(config.common_modules), 2)

    def run(path, command):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = main(['--f', str(path), '--module-runtime', MODULE_RUNTIME, '-c', command])
        return status, out.getvalue(), err.getvalue()

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'application.sqlite'
        context = SQLiteDBContext.create(path, config)
        try:
            test.assertEqual(context.backend.storage_version, storage_version)
            if storage_version == 8:
                app = ConfigurationApplication.from_database(context)
                try:
                    test.assertTrue(app.start())
                    with test.assertRaisesRegex(BSLRuntimeError, 'InformationRegisters'):
                        app.execute('RegisterActions.Put();')
                finally:
                    app.close(force=True)
        finally:
            context.close()
        test.assertEqual(run(path, 'RegisterActions.Put();'), (0, '10\n', ''))
        if storage_version == 8:
            status, stdout, stderr = run(path, 'RegisterActions.BorrowRecord();')
            test.assertEqual((status, stdout), (1, ''))
            test.assertIn('scalar modules', stderr)
            status, stdout, stderr = run(path, 'RegisterActions.DeleteRecord();')
            test.assertEqual((status, stdout), (1, ''))
            test.assertIn('no standalone information register activation', stderr)
        test.assertEqual(run(path, 'RegisterActions.ReadBack();'), (0, '10\n', ''))
        context = SQLiteDBContext(path)
        try:
            test.assertEqual(context.backend.export_configuration(), files)
        finally:
            context.close()


class RegisterConfigurationRuntimeTests(unittest.TestCase):
    def test_explicit_runtime_keeps_v8_records_and_query(self):
        check_register_cli(self, register_cli_fixture(), 8)

    def test_runtime_rejects_register_schema_mismatch_and_closes_view(self):
        config = import_configuration(combined_files(), numbering_policy='decimal_v1', module_runtime=MODULE_RUNTIME)
        with tempfile.TemporaryDirectory() as folder:
            context = SQLiteDBContext.create(Path(folder) / 'application.sqlite', config)
            try:
                view = Mock()
                view.registers.return_value = (replace(config.information_registers[0], name='Other'),)
                with patch.object(context.backend, 'begin_register_read', return_value=view):
                    with self.assertRaisesRegex(ValueError, 'information-register schema'):
                        ConfigurationApplication(config, database_context=context)
                view.close.assert_called_once_with()
            finally:
                context.close()

    def test_module_opt_in_and_authority_rejections_survive_register_import(self):
        files = combined_files()
        self.assertTrue(import_configuration(files).activation_issues)
        for fragment, replacement in ((b'<Privileged>false', b'<Privileged>true'),
                (b'<ReturnValuesReuse>DontUse', b'<ReturnValuesReuse>Forever')):
            candidate = dict(files)
            candidate['CommonModules/Tools.xml'] = candidate['CommonModules/Tools.xml'].replace(fragment, replacement)
            with self.subTest(fragment=fragment), self.assertRaises(ValueError):
                import_configuration(candidate, module_runtime=MODULE_RUNTIME)
        # Private session declarations are now admitted explicitly and remain
        # inert during construction; they do not grant export/privilege rights.
        files['Ext/SessionModule.bsl'] = b'Procedure OnSessionStart() EndProcedure'
        app = ConfigurationApplication.from_files(files)
        self.assertEqual(app.state, 'prepared')
        app.close(force=True)
        files['Ext/SessionModule.bsl'] = b'Procedure OnSessionStart() Export EndProcedure'
        with self.assertRaises(ValueError): ConfigurationApplication.from_files(files)

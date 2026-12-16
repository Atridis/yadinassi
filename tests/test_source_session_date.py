import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from test_source_language_metadata import package
from yadinassi.configuration.configuration_source_runtime import SourceApplication
from yadinassi.temporal.timezones import TimezoneConfigurationError


class SourceSessionDateTests(unittest.TestCase):
    def test_two_source_sessions_and_logical_server_share_instant_not_timezone(self):
        code = b'''Procedure OnStart()
            Message(CurrentSessionDate() = Date(2026, 1, 1, 1, 30, 0));
            Message(CurrentDate() = Date(2026, 1, 1, 0, 30, 0));
        EndProcedure'''
        source = package(code=code)
        belgrade_log, new_york_log = [], []
        belgrade = SourceApplication(source, session_timezone='Europe/Belgrade', output=belgrade_log.append)
        self.addCleanup(belgrade.close)
        new_york = SourceApplication(source, session_timezone='America/New_York', output=new_york_log.append)
        self.addCleanup(new_york.close)
        instant = int(datetime(2026, 1, 1, 0, 30, tzinfo=timezone.utc).timestamp()) * 10**9
        with patch.dict('os.environ', {'YADINASSI_TIMEZONE': 'UTC'}), \
             patch('yadinassi.temporal.clocks._read_time_ns', return_value=instant):
            self.assertTrue(belgrade.start())
            self.assertTrue(new_york.start())
            self.assertEqual((belgrade_log, new_york_log), (['Да', 'Да'], ['Нет', 'Да']))
            child = new_york.interpreter._activation_interpreter()
            self.addCleanup(child.close)
            child.execute('Message(ТекущаяДатаСеанса() = Дата(2025, 12, 31, 19, 30, 0))')
            belgrade.interpreter.execute('Message(CurrentSessionDate() = Date(2026, 1, 1, 1, 30, 0))')
            self.assertEqual((new_york_log[-1], belgrade_log[-1]), ("Да", "Да"))

    def test_no_implicit_or_invalid_session_zone(self):
        source = package()
        app = SourceApplication(source)
        self.addCleanup(app.close)
        self.assertNotIn('currentsessiondate', app.interpreter.functions)
        with self.assertRaises(TimezoneConfigurationError):
            SourceApplication(source, session_timezone='Unknown/Timezone')



STARTUP = b'''Procedure OnStart()
    If CurrentSessionDate() = Date(2025, 12, 31, 19, 30, 0)
        And CurrentDate() = Date(2026, 1, 1, 0, 30, 0) Then
        Message("session-midnight-ok");
    EndIf;
EndProcedure'''


class SourceSessionTimezoneLauncherTests(unittest.TestCase):
    def fixed_clock(self):
        from contextlib import ExitStack
        instant = int(datetime(2026, 1, 1, 0, 30, tzinfo=timezone.utc).timestamp()) * 10**9
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict('os.environ', {'YADINASSI_TIMEZONE': 'UTC'}))
        stack.enter_context(patch('yadinassi.temporal.clocks._read_time_ns', return_value=instant))

    def test_public_headless_xml_startup_uses_session_date(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from yadinassi.launcher import main

        self.fixed_clock()
        with TemporaryDirectory() as directory:
            for entry in package(code=STARTUP).files:
                path = Path(directory, entry.path)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(entry.content)
            output = StringIO()
            with redirect_stdout(output):
                self.assertEqual(main(['--configuration-source', directory, '--run-startup',
                                       '--session-timezone', 'America/New_York']), 0)
            self.assertIn('session-midnight-ok', output.getvalue().splitlines())

    def test_public_ui_startup_uses_session_date_in_all_source_modes(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from test_source_forms import files
        from yadinassi.configuration.configuration_source import import_source
        from yadinassi.launcher import main

        self.fixed_clock()
        mapping = files()
        mapping['Ext/ManagedApplicationModule.bsl'] = STARTUP
        source = import_source(mapping)
        args = ['--ui', '--configuration-source', 'unused.zip', '--run-startup',
                '--session-timezone=America/New_York']
        for options in ([], ['--source-form', 'CommonForm.Main'], ['--source-workspace']):
            output = StringIO()
            with self.subTest(options=options), redirect_stdout(output), \
                 patch('yadinassi.ui.source_shell.load_source_archive', return_value=source), \
                 patch('yadinassi.ui.source_shell.LocalUIServer') as server:
                self.assertEqual(main(args + options), 0)
                shell = server.call_args.args[0]
                if not options:
                    self.assertEqual((shell.outcome, shell.messages), ('completed', ['session-midnight-ok']))
                else:
                    # Active UI hosts write startup messages through the application output.
                    self.assertIn('session-midnight-ok', output.getvalue().splitlines())

    def test_public_launchers_require_explicit_source_startup(self):
        from contextlib import redirect_stderr
        from io import StringIO
        from yadinassi.launcher import main

        for args in ([], ['--run-startup'], ['--configuration-source', 'unused.zip'],
                     ['--ui', '--configuration-source', 'unused.zip']):
            error = StringIO()
            with self.subTest(args=args), redirect_stderr(error), self.assertRaises(SystemExit) as stopped:
                main(args + ['--session-timezone', 'America/New_York'])
            self.assertEqual(stopped.exception.code, 2)
            self.assertIn('--session-timezone', error.getvalue())
            self.assertIn('--run-startup', error.getvalue().split('error:')[-1])

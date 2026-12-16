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

"""Packaging transport contracts, using unchanged owner checkpoint files.

These mocked-process tests verify smoke orchestration, not native execution or
new 1C observations. Runtime/native parity is tested separately.
"""
from pathlib import Path
import hashlib
import re
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import smoke_test


class ValueTableSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.program = (smoke_test.ROOT / 'integrational_tests/tests/collections.bsl').read_text(
            encoding='utf-8-sig')
        cls.owner_bytes = (smoke_test.ROOT / 'tests/fixtures/native_windows/collections.out').read_bytes()
        cls.replay = smoke_test.historical_collections_source(
            ('\ufeff' + cls.program).encode(), cls.owner_bytes).decode('utf-8-sig')
        cls.expected = cls.owner_bytes.decode('utf-8').replace('\r\n', '\n').replace('\r', '\n')
        cls.command, cls.command_expected = smoke_test.table_command_checkpoint(cls.program, cls.expected)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.directory = self.root / 'outside-source' / 'table-checkpoint'
        self.directory.parent.mkdir()
        tests = self.root / 'integrational_tests/tests'
        tests.mkdir(parents=True)
        output = self.root / 'tests/fixtures/native_windows'
        output.mkdir(parents=True)
        (tests / 'collections.bsl').write_text(self.program, encoding='utf-8-sig')
        self.output = output / 'collections.out'
        self.output.write_bytes(self.owner_bytes)
        self.executable = str(self.root / 'dist' / 'Yadinassi.exe')
        self.env = {'PATH': 'preserved', 'YADINASSI_TIMEZONE': 'UTC'}
        patcher = patch.object(smoke_test, 'ROOT', self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def invoke(self):
        with patch('builtins.print'):
            smoke_test.check_table_checkpoint(self.executable, directory=self.directory, env=self.env)

    def success_results(self):
        return [subprocess.CompletedProcess([], 0, expected, '')
                for expected in [self.expected] * 2 + [self.command_expected] * 4]

    def test_full_owner_output_and_bounded_sample_use_all_six_transports(self):
        self.assertEqual(len(self.expected.splitlines()), 4579)
        with patch.object(smoke_test.subprocess, 'run', side_effect=self.success_results()) as run:
            self.invoke()
        self.assertEqual(run.call_count, 6)
        source = self.directory / 'Таблицы с пробелами.bsl'
        self.assertTrue(source.read_bytes().startswith(b'\xef\xbb\xbf'))
        self.assertEqual(source.read_text(encoding='utf-8-sig'), self.replay)
        calls = run.call_args_list
        self.assertEqual(calls[0].args[0], [self.executable, str(source)])
        self.assertIsNone(calls[0].kwargs['input'])
        self.assertEqual(calls[1].args[0], [self.executable, '-'])
        self.assertEqual(calls[1].kwargs['input'], self.replay)
        self.assertEqual(calls[2].args[0], [self.executable])
        self.assertEqual(calls[2].kwargs['input'], self.command + '/exit\n')
        for call, flag in zip(calls[3:], ('-c', '-с', '--command')):
            argv = [self.executable, flag, self.command]
            self.assertEqual(call.args[0], argv)
            self.assertNotIn('input', call.kwargs)
            self.assertLess(len(subprocess.list2cmdline(argv).encode('utf-16-le')) // 2 + 1, 32767)
        for call in calls:
            self.assertEqual(call.kwargs['cwd'], self.directory.parent)
            self.assertEqual(call.kwargs['encoding'], 'utf-8')
            self.assertTrue(call.kwargs['capture_output'])
            self.assertEqual(call.kwargs['timeout'], smoke_test.FROZEN_PROCESS_TIMEOUT_SECONDS)
            self.assertEqual(call.kwargs['env'], dict(self.env, YADINASSI_TIMEZONE='Europe/Warsaw',
                                                     PYTHONTZPATH='', TZ='UTC0'))
        self.assertEqual(self.env, {'PATH': 'preserved', 'YADINASSI_TIMEZONE': 'UTC'})
        # Independently locate complete owner records, preserving embedded newlines.
        selected = re.findall(r'^(table\.[a-z0-9.-]+): \[', self.command_expected, re.MULTILINE)
        self.assertEqual(selected, ['table.' + label for label in smoke_test.TABLE_COMMAND_LABELS])
        self.assertEqual(len(selected), 8)
        for label in selected:
            pattern = r'^' + re.escape(label) + r': \[.*?(?=^table\.[a-z0-9.-]+: \[|\Z)'
            owner = re.search(pattern, self.expected, re.MULTILINE | re.DOTALL).group()
            bounded = re.search(pattern, self.command_expected, re.MULTILINE | re.DOTALL).group()
            self.assertEqual(bounded, owner)

    def test_full_replays_allow_only_bound_collections_differences(self):
        prefix = 'table.ops.sort.utf16-boundary-asc: [\n  Status={"S","ok"}\n  Order='
        native = prefix + '[{"N",3}; {"N",1}; {"N",4}; {"N",5}; {"N",2}]'
        allowed = prefix + '[{"N",2}; {"N",1}; {"N",4}; {"N",5}; {"N",3}]'
        self.assertEqual(self.expected.count(native), 1)
        different = self.expected.replace(native, allowed)
        results = self.success_results()
        for result in results[:2]:
            result.stdout = different
        with patch.object(smoke_test.subprocess, 'run', side_effect=results) as run:
            self.invoke()
        self.assertEqual(run.call_count, 6)

        # The independently invoked first-stage check must accept the same full
        # output, without approving an unrelated mutation to any of the six.
        fixture_root = Path(__file__).resolve().parents[1]
        expected_outputs = [(fixture_root / 'tests/fixtures/native_windows' / (name + '.out')).read_text(
            encoding='utf-8') for name in ('functions', 'strings', 'collections', 'numbers', 'dates', 'values')]
        expected_outputs[2] = different
        for fault in (None, 1, 2):
            with self.subTest(fault=fault):
                full = [subprocess.CompletedProcess([], 0, out, '') for out in expected_outputs]
                if fault is not None:
                    full[fault].stdout = 'unexpected output'
                path = self.directory.parent / f'native-full-{fault}'
                with patch.object(smoke_test, 'ROOT', fixture_root), patch('builtins.print'), patch.object(
                        smoke_test.subprocess, 'run', side_effect=full) as run:
                    if fault is None:
                        smoke_test.check_saved_native_outputs(self.executable, directory=path, env=self.env)
                        self.assertEqual(run.call_count, 6)
                    else:
                        with self.assertRaisesRegex(AssertionError, 'mismatch'):
                            smoke_test.check_saved_native_outputs(self.executable, directory=path, env=self.env)
                        self.assertEqual(run.call_count, fault + 1)

    def test_console_reuses_unchanged_native_command_sample_bytes(self):
        # Pin the pre-existing command sample, not newly invented native answers.
        self.assertEqual(hashlib.sha256(self.command.encode('utf-8')).hexdigest(),
                         'e55c278187877b34dbbf01558b9a58450b5d727241a018912c3d47b96869b0dd')
        self.assertEqual(hashlib.sha256(self.command_expected.encode('utf-8')).hexdigest(),
                         'a1d6d5b71a988ad85d89fbfa05e450bee89ef21812f13c879726bd0181e26935')

    def test_every_transport_propagates_timeout_without_retry(self):
        for index in range(6):
            with self.subTest(transport=index):
                self.directory = self.root / 'outside-source' / f'timeout-{index}'
                timeout = subprocess.TimeoutExpired(self.executable, smoke_test.FROZEN_PROCESS_TIMEOUT_SECONDS)
                results = self.success_results()[:index] + [timeout]
                with patch.object(smoke_test.subprocess, 'run', side_effect=results) as run:
                    with self.assertRaises(subprocess.TimeoutExpired) as caught:
                        self.invoke()
                    self.assertIs(caught.exception, timeout)
                    self.assertEqual(run.call_count, index + 1)

    def test_missing_completion_marker_rejected_before_process_launch(self):
        self.output.write_text(self.expected.removesuffix('table.checkpoint.complete: [ok]\n'),
                               encoding='utf-8')
        with patch.object(smoke_test.subprocess, 'run') as run:
            with self.assertRaisesRegex(AssertionError, 'completion marker'):
                self.invoke()
            run.assert_not_called()

    def test_native_error_artifact_rejected_even_when_empty(self):
        self.output.with_suffix('.err').write_bytes(b'')
        with patch.object(smoke_test.subprocess, 'run') as run:
            with self.assertRaisesRegex(AssertionError, 'Native error file'):
                self.invoke()
            run.assert_not_called()

    def test_every_transport_fails_on_exit_stdout_or_stderr_mismatch(self):
        for index in range(6):
            for field in ('returncode', 'stdout', 'stderr'):
                with self.subTest(transport=index, field=field):
                    # check_table_checkpoint intentionally requires a fresh directory.
                    self.directory = self.root / 'outside-source' / f'case-{index}-{field}'
                    results = self.success_results()
                    setattr(results[index], field, 1 if field == 'returncode' else 'unexpected')
                    with patch.object(smoke_test.subprocess, 'run', side_effect=results) as run:
                        with self.assertRaisesRegex(AssertionError, 'mismatch'):
                            self.invoke()
                        self.assertEqual(run.call_count, index + 1)

    def test_windows_utf16_overflow_rejected_before_command_launch(self):
        with patch.object(smoke_test.subprocess, 'run', side_effect=self.success_results()) as run:
            with patch.object(smoke_test.subprocess, 'list2cmdline', return_value='x' * 32766):
                with self.assertRaisesRegex(AssertionError, 'Windows UTF-16 argv limit'):
                    self.invoke()
            self.assertEqual(run.call_count, 3)

    def test_bounded_sample_requires_unique_helper_and_observation_boundaries(self):
        cases = [(self.program.replace('// Конец помощников checkpoint ТаблицыЗначений.', ''), self.expected),
                 (self.program, self.expected.replace('table.codec.table: [', 'table.codec.absent: [', 1)),
                 (self.program, self.expected + self.command_expected)]
        for program, expected in cases:
            with self.subTest(program_length=len(program), output_length=len(expected)):
                with self.assertRaises(AssertionError):
                    smoke_test.table_command_checkpoint(program, expected)


if __name__ == '__main__':
    unittest.main()

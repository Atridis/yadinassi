"""Configuration export pins resource checks to the bytes it exports."""
from contextlib import closing
from dataclasses import replace
import hashlib
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from test_sqlite_catalog_backend import configuration
from yadinassi.db.catalog.catalog_backend import BackendError
from yadinassi.configuration.configuration_xml import ConfigurationFile
from yadinassi.db.sqlite.sqlite_catalog import SQLiteCatalogBackend


class InterleavingConnection:
    def __init__(self, wrapped, before_rows):
        self.wrapped, self.before_rows = wrapped, before_rows
    def __getattr__(self, name): return getattr(self.wrapped, name)
    def execute(self, sql, *args):
        cursor = self.wrapped.execute(sql, *args)
        if sql.startswith('SELECT path,content,sha256 FROM configuration_file'):
            self.before_rows()
        return cursor


class ConfigurationExportSnapshotTests(unittest.TestCase):
    def make_database(self, directory, *, active=True):
        config = configuration()
        files = config.files + (ConfigurationFile('Ext/Тест.bsl', b'', 'module'),
                                ConfigurationFile('Extra.xml', b'\xef\xbb\xbf<x>\r\n</x>', 'xml'))
        config = replace(config, files=files,
                         activation_issues=() if active else ('unsupported fixture',))
        path = Path(directory)/'owned.sqlite'
        backend = SQLiteCatalogBackend.create(path, config, activate=active)
        return path, backend, {item.path:item.content for item in files}

    def test_export_pins_snapshot_before_concurrent_write(self):
        with tempfile.TemporaryDirectory() as directory:
            path, backend, expected = self.make_database(directory)
            name, payload = 'Concurrent.xml', b'additional'
            args = (name, 'xml', payload, hashlib.sha256(payload).hexdigest())
            outcomes = []
            original_connect = backend._connect

            def writer_attempt():
                with closing(sqlite3.connect(path, isolation_level=None, timeout=0)) as db:
                    db.execute('BEGIN IMMEDIATE')
                    db.execute('INSERT INTO configuration_file VALUES(?,?,?,?)', args)
                    try:
                        db.execute('COMMIT')
                        outcomes.append('committed')
                    except sqlite3.OperationalError:
                        outcomes.append('locked')
                        db.execute('ROLLBACK')

            def connect():
                return InterleavingConnection(original_connect(), writer_attempt)

            try:
                with patch.object(backend, '_connect', side_effect=connect):
                    self.assertEqual(backend.export_configuration(), expected)
                self.assertEqual(outcomes, ['locked'])
                writer_attempt()
                self.assertEqual(outcomes, ['locked', 'committed'])
                self.assertEqual(backend.export_configuration(), dict(expected, **{name: payload}))
            finally:
                backend.close()

    def test_large_source_survives_create_reopen_and_export(self):
        config = configuration()
        payload = b'// ' + b'x' * 1_048_576
        extras = tuple(ConfigurationFile(f'Ext/Large{i}.bsl', payload, 'module') for i in range(17))
        extras += tuple(ConfigurationFile(f'Ext/Part{i}.bsl', b'', 'module') for i in range(2049))
        config = replace(config, files=config.files + extras)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'large.sqlite'
            SQLiteCatalogBackend.create(path, config).close()
            backend = SQLiteCatalogBackend(path, read_only=True)
            try:
                self.assertEqual(backend.export_configuration(), {f.path:f.content for f in config.files})
            finally:
                backend.close()

    def test_exact_source_survives_active_inactive_and_readonly_exports(self):
        for active in (True, False):
            for readonly in (False, True):
                with self.subTest(active=active, readonly=readonly), tempfile.TemporaryDirectory() as directory:
                    path, backend, expected = self.make_database(directory, active=active)
                    backend.close()
                    before = path.read_bytes()
                    backend = SQLiteCatalogBackend(path, read_only=readonly)
                    try: self.assertEqual(backend.export_configuration(), expected)
                    finally: backend.close()
                    self.assertEqual(path.read_bytes(), before)

    def test_invalid_digest_closes_snapshot_and_releases_writer(self):
        with tempfile.TemporaryDirectory() as directory:
            path, backend, expected = self.make_database(directory)
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("UPDATE configuration_file SET sha256='invalid' WHERE path='Configuration.xml'")
            try:
                with self.assertRaisesRegex(BackendError, 'integrity'): backend.export_configuration()
                with closing(sqlite3.connect(path, isolation_level=None, timeout=0)) as db:
                    db.execute('BEGIN IMMEDIATE')
                    db.execute('UPDATE configuration_file SET sha256=? WHERE path=?',
                               (hashlib.sha256(expected['Configuration.xml']).hexdigest(), 'Configuration.xml'))
                    db.execute('COMMIT')
                self.assertEqual(backend.export_configuration(), expected)
            finally: backend.close()

    def test_export_works_with_existing_read_or_write_view(self):
        for write in (False, True):
            with self.subTest(write=write), tempfile.TemporaryDirectory() as directory:
                _, backend, expected = self.make_database(directory)
                view = backend.begin_write(uuid4()) if write else backend.begin_read()
                try:
                    self.assertEqual(backend.export_configuration(), expected)
                    self.assertEqual(len(view.catalogs()), len(backend._schemas))
                finally:
                    view.close()
                    backend.close()

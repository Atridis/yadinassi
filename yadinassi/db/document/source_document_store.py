"""Explicit v5 source document records; v4 catalog tables remain unchanged."""
import json
import sqlite3
from uuid import UUID
from yadinassi.db.catalog.source_catalog_store import SourceCatalogStore
from yadinassi.db.metadata.source_constant_store import _file_identity, _json, _encode_value, _decode_value

_HANDLED_DOCUMENT_WRITE = object()

_DOCUMENT_DDL = (
 'CREATE TABLE source_document_schema(identity TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, definition TEXT NOT NULL)',
 'CREATE TABLE source_document_record(document_identity TEXT NOT NULL REFERENCES source_document_schema(identity), record_identity TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision>0), payload TEXT NOT NULL, number TEXT NOT NULL, PRIMARY KEY(document_identity,record_identity), UNIQUE(document_identity,number))',
)

def _definitions(source,enums=None,refs=None):
    from .source_document_definitions import source_document_definitions, document_definition_record
    definitions,errors=source_document_definitions(source,enums,refs)
    rows=tuple(sorted((str(d.identity),d.name,_json(document_definition_record(d))) for d in definitions.values()))
    return definitions,errors,rows

def encode_record(definition, values):
    if type(values) is not dict or set(values) != {f.name.casefold() for f in definition.fields}:
        raise ValueError('all source document fields require explicit values')
    result = [[str(f.identity), _encode_value(values[f.name.casefold()], f)] for f in definition.fields]
    raw = _json(result)
    if not values['number']:
        raise ValueError('source document requires a nonempty explicit Number')
    if values['posted'] is not False:
        raise ValueError('source document posting unsupported')
    return raw


def decode_record(definition, raw):
    if type(raw) is not str:
        raise ValueError('source document payload integrity')
    try:
        rows = json.loads(raw)
        if type(rows) is not list or len(rows) != len(definition.fields):
            raise ValueError('source document field inventory')
        values = {}
        for field, row in zip(definition.fields, rows):
            if type(row) is not list or len(row) != 2 or row[0] != str(field.identity):
                raise ValueError('source document field identity')
            values[field.name.casefold()], row[1] = _decode_value(row[1], field)
        if not values['number']:
            raise ValueError('source document requires a nonempty explicit Number')
        if values['posted'] is not False:
            raise ValueError('source document posting unsupported')
        # Compare canonical wire cells as one complete payload.
        if _json(rows) != raw:
            raise ValueError('source document canonical payload')
        return values
    except (TypeError, KeyError, IndexError, RecursionError) as error:
        raise ValueError('source document payload integrity') from error


class SourceDocumentStore(SourceCatalogStore):
    PROFILE = 'source-document-records-v5'

    @classmethod
    def ddl(cls):
        return super().ddl() + _DOCUMENT_DDL

    @classmethod
    def initialize_extra(cls,connection,source,enum_namespace,reference_scope):
        super().initialize_extra(connection,source,enum_namespace,reference_scope)
        _,_,rows=_definitions(source,enum_namespace,reference_scope)
        connection.executemany('INSERT INTO source_document_schema VALUES(?,?,?)',rows)

    @classmethod
    def attach_extra(cls,result,source,enum_namespace,reference_scope):
        super().attach_extra(result,source,enum_namespace,reference_scope)
        result.document_definitions,result.document_errors,result._document_rows=_definitions(source,enum_namespace,reference_scope)

    def verify_extra(self):
        super().verify_extra()
        if self._connection.execute("SELECT count(*) FROM source_document_schema WHERE typeof(identity)!='text' OR length(CAST(identity AS BLOB))!=36 OR typeof(name)!='text' OR length(CAST(name AS BLOB))>1024 OR typeof(definition)!='text'").fetchone()[0]:
            raise ValueError('source document schema storage integrity')
        if self._connection.execute("SELECT count(*) FROM source_document_record WHERE typeof(document_identity)!='text' OR length(CAST(document_identity AS BLOB))!=36 OR typeof(record_identity)!='text' OR length(CAST(record_identity AS BLOB))!=36 OR typeof(number)!='text' OR length(CAST(number AS BLOB))>36 OR typeof(payload)!='text' OR typeof(revision)!='integer' OR revision<1 OR revision>9007199254740992").fetchone()[0]:
            raise ValueError('source document record storage bounds')
        rows = tuple(self._connection.execute('SELECT identity,name,definition FROM source_document_schema ORDER BY identity'))
        if rows != self._document_rows:
            raise ValueError('source document schema binding integrity')

    def validate_records(self):
        super().validate_records()
        known = {str(d.identity):d for d in self.document_definitions.values()}
        for cid, rid, rev, raw, number in self._connection.execute('SELECT document_identity,record_identity,revision,payload,number FROM source_document_record'):
            if cid not in known or type(rid) is not str or str(UUID(rid)) != rid or UUID(rid).int == 0 or type(rev) is not int or not 1 <= rev <= 2**53:
                raise ValueError('source document record identity/revision integrity')
            if decode_record(known[cid], raw)['number'] != number:
                raise ValueError('source document number integrity')

    def document(self, name):
        if type(name) is not str:
            raise TypeError('source document name requires String')
        if name.casefold() in self.document_errors:
            raise ValueError('source document unsupported: '+name+': '+self.document_errors[name.casefold()])
        try:
            return self.document_definitions[name.casefold()]
        except KeyError:
            raise ValueError('unknown source document: '+name) from None

    def _abort(self):
        if self._connection.in_transaction:
            self._connection.execute('ROLLBACK')
        self._explicit_transaction = False

    def read_documents(self, name, identity=None, *, missing_ok=False, identities=None):
        definition = self.document(name)
        owned = not self.transaction_active
        try:
            if owned:self._connection.execute('BEGIN')
            self._open()
            result=self._read_document_rows(definition,identity,missing_ok=missing_ok,identities=identities)
            if owned:self._connection.execute('ROLLBACK')
            return result
        except BaseException:
            self._abort();raise

    def _read_document_rows(self, definition, identity=None, *, missing_ok=False, identities=None):
        """Read headers within the caller's admitted SQLite snapshot."""
        sql = 'SELECT record_identity,revision,payload,number FROM source_document_record WHERE document_identity=?'
        args = [str(definition.identity)]
        if identity is not None:
            sql += ' AND record_identity=?'; args.append(str(identity))
        rows = (self._connection.execute(sql+' ORDER BY record_identity', args)
                if identities is None else self._read_identity_batches(sql,args,identities))
        result=[]
        for rid,rev,raw,number in rows:
            if type(rid) is not str or str(UUID(rid))!=rid or UUID(rid).int==0 or type(rev) is not int or not 1<=rev<=2**53:
                raise ValueError('source document record identity/revision integrity')
            values=decode_record(definition,raw)
            if values['number']!=number:raise ValueError('source document number integrity')
            result.append((UUID(rid),rev,values))
        if identity is not None and not result and not missing_ok:raise ValueError('source document record not found')
        return result

    def find_document_number(self, name, number):
        """Use the existing unique document/number index without loading objects."""
        definition = self.document(name)
        return self._find_unique_record(
            definition, 'number', number,
            'SELECT record_identity,revision,payload FROM source_document_record '
            'WHERE document_identity=? AND number=?', decode_record, 'document',
        )

    def write_document(self, name, identity, revision, values, *, _handled=None):
        definition=self.document(name)
        owned=not self.transaction_active
        try:
            if definition.write_blockers:raise ValueError('source document Write unsupported events: '+','.join(definition.write_blockers))
            if definition.object_module is not None and _handled is not _HANDLED_DOCUMENT_WRITE:
                raise ValueError('direct document ObjectModule write requires handler execution')
            raw=encode_record(definition,values)
            if type(identity) is not UUID or identity.int==0 or type(revision) is not int or not 0<=revision<2**53:
                raise ValueError('source document write identity/revision')
            if owned:self._connection.execute('BEGIN IMMEDIATE')
            self._open()
            if revision==0:
                self._connection.execute('INSERT INTO source_document_record VALUES(?,?,?,?,?)',(str(definition.identity),str(identity),1,raw,values['number']))
            else:
                count=self._connection.execute('UPDATE source_document_record SET revision=?,payload=?,number=? WHERE document_identity=? AND record_identity=? AND revision=?',(revision+1,raw,values['number'],str(definition.identity),str(identity),revision)).rowcount
                if count!=1:raise ValueError('source document stale revision; Read again')
            # The admitted write transaction and exact DDL exclude concurrent
            # SQL changes to schema/binding; the pathname can still be replaced.
            if _file_identity(self.path) != self._identity:
                raise ValueError('source constants file/schema integrity')
            if owned:self._connection.execute('COMMIT')
            return revision+1
        except BaseException as error:
            self._abort()
            if isinstance(error,sqlite3.Error):raise ValueError('source document write refused') from None
            raise

    def validate_source_update(self, source):
        super().validate_source_update(source)
        _, errors, rows = _definitions(source)
        if rows != self._document_rows or errors != self.document_errors:
            raise ValueError('source document schema migration unsupported; preserve original database')

    @classmethod
    def update_source(cls, path, source):
        previous=cls.load_source(path)
        old,errors,rows=_definitions(previous)
        new,new_errors,new_rows=_definitions(source)
        if rows!=new_rows or errors!=new_errors:
            raise ValueError('source document schema migration unsupported; preserve original database')
        # New object modules/subscriptions change the parser blockers and are refused above.
        return super().update_source(path,source)

    @classmethod
    def upgrade_copy(cls, original, destination):
        """Readonly v4 snapshot -> distinct v5 file; never open original writable."""
        import os
        from pathlib import Path
        from yadinassi.db.sqlite.sqlite_catalog import _private_parent
        from yadinassi.db.metadata.source_constant_store import _file_identity, _schema
        original = _private_parent(os.path.abspath(os.fspath(original)))
        identity = _file_identity(original)
        if any(os.path.lexists(original+s) for s in ('-journal','-wal','-shm')):
            raise ValueError('upgrade requires clean-close source')
        raw=os.fspath(destination)
        if type(raw) is not str or not raw or raw.startswith(('file:','//','\\\\')) or '\x00' in raw:
            raise ValueError('invalid document upgrade destination')
        target_path=_private_parent(os.path.abspath(raw))
        source=SourceCatalogStore.load_source(original)
        old=sqlite3.connect(Path(original).as_uri()+'?mode=ro',uri=True,isolation_level=None)
        target=None
        try:
            old.execute('PRAGMA trusted_schema=OFF');old.execute('BEGIN')
            if _schema(old)!=SourceCatalogStore.expected_schema():
                raise ValueError('upgrade requires exact v4 schema')
            fd=os.open(target_path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
            target_identity=_file_identity(target_path)
            target=sqlite3.connect(target_path,isolation_level=None)
            old.backup(target)
            if _file_identity(original)!=identity:raise ValueError('source identity changed')
            old.execute('ROLLBACK');target.close();target=None
            # Validate all v4 data on the private copy before conversion, not original.
            checked=SourceCatalogStore.reopen(target_path,source)
            try:
                checked._connection.execute('BEGIN IMMEDIATE');checked._open();checked.validate_records()
                for statement in _DOCUMENT_DDL:checked._connection.execute(statement)
                _,_,rows=_definitions(source)
                checked._connection.executemany('INSERT INTO source_document_schema VALUES(?,?,?)',rows)
                checked._connection.execute('UPDATE source_binding SET profile=?',(cls.PROFILE,))
                if _file_identity(target_path)!=target_identity:raise ValueError('target identity changed')
                checked._connection.execute('COMMIT')
            finally:checked.close()
            verified=cls.reopen(target_path,source);verified.close()
            return target_path
        finally:
            if target is not None:target.close()
            old.close()

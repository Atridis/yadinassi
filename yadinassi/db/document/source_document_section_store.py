"""Opt-in v6 document sections; aggregate writes share the owner's revision."""
from itertools import groupby
import json
import sqlite3
from uuid import UUID
from .source_document_store import SourceDocumentStore
from yadinassi.db.catalog.source_catalog_store import SourceCatalogStore
from yadinassi.db.metadata.source_constant_store import _file_identity, _json, _encode_value, _decode_value

_SECTION_DDL=(
 'CREATE TABLE source_document_section(document_identity TEXT NOT NULL, record_identity TEXT NOT NULL, section_identity TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(document_identity,record_identity,section_identity), FOREIGN KEY(document_identity,record_identity) REFERENCES source_document_record(document_identity,record_identity))',
)

def _definitions(source,enums=None,refs=None):
    from .source_document_definitions import source_document_definitions,document_definition_record
    definitions,errors=source_document_definitions(source,enums,refs,allow_sections=True)
    return definitions,errors,tuple(sorted((str(d.identity),d.name,_json(document_definition_record(d))) for d in definitions.values()))

def encode_section(section,rows):
    if type(rows) is not tuple:raise ValueError('invalid section rows')
    result=[]
    for row in rows:
        if type(row) is not dict or set(row)!={f.name.casefold() for f in section.fields}:
            raise ValueError('all section fields require explicit assignment')
        result.append([_encode_value(row[field.name.casefold()],field) for field in section.fields])
    return _json(result)

def decode_section(section,raw,*,materialize=True):
    if type(raw) is not str:raise ValueError('section payload integrity')
    try:
        rows=json.loads(raw)
        if type(rows) is not list:raise ValueError('invalid section rows')
        result=[] if materialize else None
        for row in rows:
            if type(row) is not list or len(row)!=len(section.fields):raise ValueError('section field inventory')
            if materialize:
                values={}
                for i,field in enumerate(section.fields):
                    values[field.name.casefold()],row[i]=_decode_value(row[i],field)
                result.append(values)
            else:
                for i,field in enumerate(section.fields):
                    _,row[i]=_decode_value(row[i],field)
        # Both callers validate every typed cell and the complete canonical wire.
        if _json(rows)!=raw:raise ValueError('section canonical integrity')
        return tuple(result) if materialize else None
    except (TypeError,KeyError,RecursionError) as error:raise ValueError('section payload integrity') from error


def _decode_sections(known,rows,*,materialize=True):
    if len(rows)!=len(known) or {r[0] for r in rows}!=known.keys():raise ValueError('section inventory integrity')
    if materialize:
        return {known[sid].name.casefold():decode_section(known[sid],raw) for sid,raw in rows}
    for sid,raw in rows:
        decode_section(known[sid],raw,materialize=False)


class SourceDocumentSectionStore(SourceDocumentStore):
    PROFILE='source-document-sections-v6'
    @classmethod
    def ddl(cls):return super().ddl()+_SECTION_DDL
    def attach_extra(self,source,enum_namespace,reference_scope):
        SourceCatalogStore.attach_extra(self,source,enum_namespace,reference_scope)
        self.document_definitions,self.document_errors,self._document_rows=_definitions(source,enum_namespace,reference_scope)
    def verify_extra(self):
        super().verify_extra()
        if self._connection.execute("SELECT 1 FROM source_document_section WHERE typeof(document_identity)!='text' OR length(CAST(document_identity AS BLOB))!=36 OR typeof(record_identity)!='text' OR length(CAST(record_identity AS BLOB))!=36 OR typeof(section_identity)!='text' OR length(CAST(section_identity AS BLOB))!=36 OR typeof(payload)!='text' LIMIT 1").fetchone():raise ValueError('section storage integrity')
    def _sections(self,definition,identity,*,materialize=True):
        rows=self._connection.execute('SELECT section_identity,payload FROM source_document_section WHERE document_identity=? AND record_identity=? ORDER BY section_identity',(str(definition.identity),str(identity))).fetchall()
        return _decode_sections({str(s.identity):s for s in definition.sections},rows,materialize=materialize)

    def _all_sections(self,definition,identities=None,*,materialize=True):
        # Ordered reads of this document type; LEFT JOIN keeps owners with
        # missing/empty section inventories visible to the existing validator.
        sql=('SELECT R.record_identity,S.section_identity,S.payload FROM source_document_record AS R '
             'LEFT JOIN source_document_section AS S ON S.document_identity=R.document_identity '
             'AND S.record_identity=R.record_identity WHERE R.document_identity=?')
        args=(str(definition.identity),)
        order='R.record_identity,S.section_identity'
        rows=(self._connection.execute(sql+' ORDER BY '+order,args) if identities is None else
              self._read_identity_batches(sql,args,identities,column='R.record_identity',order=order))
        known={str(s.identity):s for s in definition.sections}
        for rid,group in groupby(rows,key=lambda row:row[0]):
            sections=[(sid,raw) for _,sid,raw in group if sid is not None]
            yield UUID(rid),_decode_sections(known,sections,materialize=materialize)

    def validate_records(self):
        super().validate_records()
        known={str(d.identity):d for d in self.document_definitions.values()}
        for did, in self._connection.execute('SELECT DISTINCT document_identity FROM source_document_record'):
            for _ in self._all_sections(known[did]):
                pass
        if self._connection.execute('PRAGMA foreign_key_check').fetchone() is not None:raise ValueError('section foreign key integrity')
    def read_documents(self,name,identity=None,*,_section_bundles=None,missing_ok=False,identities=None):
        owned=not self.transaction_active
        try:
            if owned:self._connection.execute('BEGIN')
            self._open()
            definition=self.document(name)
            result=self._read_document_rows(definition,identity,_section_bundles=_section_bundles,
                                            missing_ok=missing_ok,identities=identities)
            if owned:self._connection.execute('ROLLBACK')
            return result
        except BaseException:
            self._abort();raise
    def _read_document_rows(self,definition,identity=None,*,_section_bundles=None,missing_ok=False,identities=None):
        result=super()._read_document_rows(definition,identity,missing_ok=missing_ok,identities=identities)
        if result:
            materialize=_section_bundles is not None
            if identities is not None:
                sections=self._all_sections(definition,tuple(rid for rid,_,_ in result),materialize=materialize)
            elif identity is None:
                sections=self._all_sections(definition,materialize=materialize)
            else:
                sections=((rid,self._sections(definition,rid,materialize=materialize)) for rid,_,_ in result)
            for rid,bundle in sections:
                if _section_bundles is not None:_section_bundles[rid]=bundle
        return result

    def read_document_bundle(self,name,identity):
        owned=not self.transaction_active
        try:
            if owned:self._connection.execute('BEGIN')
            self._open()
            definition=self.document(name)
            rid,revision,values=super()._read_document_rows(definition,identity)[0]
            sections=self._sections(definition,rid)
            if owned:self._connection.execute('ROLLBACK')
            return rid,revision,values,sections
        except BaseException:
            self._abort();raise
    def write_document(self,name,identity,revision,values,*,_handled=None):
        if self.document(name).sections:
            self._abort();raise ValueError('section-bearing document requires aggregate Write')
        return super().write_document(name,identity,revision,values,_handled=_handled)
    def write_document_bundle(self,name,identity,revision,values,sections,*,_handled=None):
        owned=not self.transaction_active
        try:
            definition=self.document(name)
            if type(sections) is not dict or set(sections)!={s.name.casefold() for s in definition.sections}:raise ValueError('document section inventory')
            encoded=[(str(s.identity),encode_section(s,sections[s.name.casefold()])) for s in definition.sections]
            if owned:self.begin_transaction()
            new_revision=super().write_document(name,identity,revision,values,_handled=_handled)
            owner=(str(definition.identity),str(identity))
            self._connection.executemany(
                'INSERT INTO source_document_section VALUES(?,?,?,?) '
                'ON CONFLICT(document_identity,record_identity,section_identity) '
                'DO UPDATE SET payload=excluded.payload '
                'WHERE source_document_section.payload<>excluded.payload',
                ((*owner,sid,raw) for sid,raw in encoded))
            if _file_identity(self.path) != self._identity:
                raise ValueError('source constants file/schema integrity')
            self._sections(definition,identity)
            if owned:self.commit_transaction()
            return new_revision
        except BaseException:
            self._abort();raise
    def validate_source_update(self,source):
        SourceCatalogStore.validate_source_update(self,source)
        _,errors,rows=_definitions(source)
        if rows!=self._document_rows or errors!=self.document_errors:raise ValueError('source section schema migration unsupported')
    @classmethod
    def update_source(cls,path,source):
        return super(SourceDocumentStore,cls).update_source(path,source)
    @classmethod
    def upgrade_copy(cls, original, destination):
        """Readonly v5 snapshot -> distinct v6 file; never open original writable."""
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
        source=SourceDocumentStore.load_source(original)
        old=sqlite3.connect(Path(original).as_uri()+'?mode=ro',uri=True,isolation_level=None)
        target=None
        try:
            old.execute('PRAGMA trusted_schema=OFF');old.execute('BEGIN')
            if _schema(old)!=SourceDocumentStore.expected_schema():
                raise ValueError('upgrade requires exact v5 schema')
            fd=os.open(target_path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
            target_identity=_file_identity(target_path)
            target=sqlite3.connect(target_path,isolation_level=None)
            old.backup(target)
            if _file_identity(original)!=identity:raise ValueError('source identity changed')
            old.execute('ROLLBACK');target.close();target=None
            # Validate all v5 data on the private copy before conversion, not original.
            checked=SourceDocumentStore.reopen(target_path,source)
            try:
                checked._connection.execute('BEGIN IMMEDIATE');checked._open();checked.validate_records()
                for statement in _SECTION_DDL:checked._connection.execute(statement)
                _,_,rows=_definitions(source)
                # v5 cannot contain section-bearing documents; preserve every existing
                # supported definition and row, then admit formerly blocked declarations.
                oldrows={r[0]:r for r in checked._document_rows}
                newrows={r[0]:r for r in rows}
                if any(newrows.get(k)!=v for k,v in oldrows.items()):
                    raise ValueError('upgrade would alter existing document schema')
                checked._connection.executemany('INSERT INTO source_document_schema VALUES(?,?,?)',[r for r in rows if r[0] not in oldrows])
                checked._connection.execute('UPDATE source_binding SET profile=?',(cls.PROFILE,))
                if _file_identity(target_path)!=target_identity:raise ValueError('target identity changed')
                checked._connection.execute('COMMIT')
            finally:checked.close()
            verified=cls.reopen(target_path,source);verified.close()
            return target_path
        finally:
            if target is not None:target.close()
            old.close()

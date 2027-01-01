"""Explicit trusted XML configuration forms, with retained independent replicas.

OpenForm is client BSL infrastructure, not a browser procedure-name endpoint.
The browser receives opaque entry/session IDs and the existing closed form UI
contract. A failed transport locks the entire application without replay.
"""
import argparse
from collections import deque
from contextlib import nullcontext
from decimal import Decimal
import os
from pathlib import Path
import sys
from secrets import token_hex
from threading import Lock
import webbrowser

from yadinassi.forms.form_model import MAX_WIRE_ROW_ID
from yadinassi.configuration.configuration_forms import load_configuration_forms
from yadinassi.configuration.configuration_import import read_configuration_directory
from yadinassi.db.database_context import SQLiteDBContext
from yadinassi.execution.invocation import InvocationPort, InvocationServer, _encode_scalar
from yadinassi.collections.structures import BSLStructure, BSLFixedStructure
from yadinassi.types.values import HostFunction
from yadinassi.forms.form_dialogs import (DIALOG_CAPABILITY,
    QuestionDialogMode, DialogReturnCode, OwnedDialog, dialog_text)
from yadinassi.forms.form_value_input import (INPUT_CAPABILITY, ScalarInputSpec,
    ValueListSelection, OwnedInput, scalar_descriptor)
from yadinassi.forms.form_replication import PROTOCOL as FULL_REPLICA_PROTOCOL
from .form_app import FormController, FormProcess, PROTOCOL as FORM_PROTOCOL
from .local_app import LocalTransportError, LocalUIServer, _Handler
from .protocol import decode_line, decode_value, encode_line, MAX_LINE_BYTES, MAX_COUNTER, UIError

PROTOCOL = 'yadinassi-configuration-app/3'


def _keys(value, fields):
    if type(value) is not dict or set(value) != set(fields.split()):
        raise ValueError('invalid application envelope')


def _parameters(values):
    """Snapshot the scalar map; never admit a form/object/reference handle."""
    if values is None:
        values = {}
    from yadinassi.forms.direct_form_parameters import structure_items
    pairs = structure_items(values)
    if pairs is not None:
        values = dict(pairs)
    if type(values) is not dict:
        raise ValueError('scalar form parameters required')
    seen = set(); result = {}; encoded = {}
    for key, value in values.items():
        if type(key) is not str or not key.isidentifier() or len(key) > 128:
            raise ValueError('invalid form parameter')
        folded = key.casefold()
        if folded in seen:
            raise ValueError('invalid form parameter')
        seen.add(folded)
        packet = _encode_scalar(value)
        # The host scalar already passed invocation admission. Decode our own
        # freshly encoded packet and use the same tags for aggregate wire size.
        result[key] = decode_value(packet)
        encoded[key] = packet
    encode_line(encoded)
    return result


def load_application(root, *, catalog_objects=False, application_host=False, document_objects=False, business_application=False, reference_application=False, posting_application=False, inventory_application=False, inventory_enum_application=False, main_demo_application=False):
    if sum(bool(flag) for flag in (catalog_objects, application_host, document_objects, business_application, reference_application, posting_application, inventory_application, inventory_enum_application, main_demo_application)) > 1:
        raise ValueError('configuration source profiles cannot be combined implicitly')
    files = read_configuration_directory(root)
    if main_demo_application:
        from yadinassi.configuration.configuration_main_demo import import_main_demo_configuration, PROFILE
        from .main_demo import document_forms
        return document_forms(import_main_demo_configuration(files, profile=PROFILE))
    if inventory_enum_application:
        from yadinassi.configuration.configuration_inventory_enum_application import import_inventory_application, PROFILE
        imported = import_inventory_application(files, inventory_runtime=PROFILE)
        return load_configuration_forms(files, catalog_schemas=imported.catalogs, document_schemas=imported.documents,
            reference_catalogs=imported.catalogs, posting_application=True, enum_definitions=imported.enumerations)
    if inventory_application:
        from yadinassi.configuration.configuration_inventory_application import import_inventory_application, PROFILE
        imported = import_inventory_application(files, inventory_runtime=PROFILE)
        return load_configuration_forms(files, catalog_schemas=imported.catalogs, document_schemas=imported.documents,
            reference_catalogs=imported.catalogs, posting_application=True)
    if posting_application:
        from yadinassi.configuration.configuration_posting_application import import_posting_application, PROFILE
        imported = import_posting_application(files, posting_runtime=PROFILE)
        return load_configuration_forms(files, document_schemas=imported.documents, posting_application=True)
    if reference_application:
        from yadinassi.configuration.configuration_reference_profile import import_reference_configuration
        imported = import_reference_configuration(files)
        return load_configuration_forms(files, catalog_schemas=imported.catalogs, document_schemas=imported.documents, reference_catalogs=imported.catalogs)
    if business_application:
        from yadinassi.configuration.configuration_business_profile import import_business_configuration
        imported = import_business_configuration(files)
        return load_configuration_forms(files, catalog_schemas=imported.catalogs, document_schemas=imported.documents)
    if application_host:
        if catalog_objects:
            raise ValueError('application host is a separate explicit profile')
        from yadinassi.configuration.configuration_application_profile import import_application_configuration
        imported = import_application_configuration(files)
        return load_configuration_forms(files, catalog_schemas=imported.catalogs)
    if document_objects:
        from yadinassi.configuration.configuration_document_profile import import_document_forms_configuration
        imported = import_document_forms_configuration(files)
        return load_configuration_forms(files, document_schemas=imported.documents)
    if catalog_objects:
        from yadinassi.configuration.configuration_xml import import_catalog_forms_configuration
        imported = import_catalog_forms_configuration(files)
        return load_configuration_forms(files, catalog_schemas=imported.catalogs)
    return load_configuration_forms(files)


def _definitions(configuration):
    return {index: definition for index, (_, definition) in
            enumerate(sorted(configuration.forms.items()), 1)}


def _runtime(configuration, side, *, business_application=False, reference_application=False, main_demo_application=False, **kwargs):
    if main_demo_application:
        from yadinassi.configuration.configuration_main_demo import import_main_demo_configuration, PROFILE
        from .main_demo import form_family
        admitted = import_main_demo_configuration(dict(configuration.source_files), profile=PROFILE)
        return form_family(admitted, side=side, **kwargs)
    from yadinassi.configuration.configuration_application_profile import import_application_configuration
    from yadinassi.configuration.configuration_runtime import ConfigurationApplication
    if reference_application:
        from yadinassi.configuration.configuration_reference_profile import import_reference_configuration
        imported = import_reference_configuration(dict(configuration.source_files))
    elif business_application:
        from yadinassi.configuration.configuration_business_profile import import_business_configuration
        imported = import_business_configuration(dict(configuration.source_files))
    else:
        imported = import_application_configuration(dict(configuration.source_files))
    return ConfigurationApplication(imported, side=side, **kwargs)


def _validate_report_projection(result, configuration, request):
    from .report_protocol import validate_projection
    validate_projection(result, configuration, request)


class ConfigurationBroker:
    """Server-process registry, bound to exactly one admitted configuration digest."""
    def __init__(self, configuration, database=None, *, bind_interpreter=None, application_host=False, business_application=False, reference_application=False, posting_application=False, inventory_application=False, inventory_enum_application=False, main_demo_application=False, launch_binding=None, launch_route=None):
        if sum(bool(flag) for flag in (inventory_application, inventory_enum_application, main_demo_application)) > 1:
            raise ValueError("choose one explicit inventory profile")
        if (inventory_application or inventory_enum_application or main_demo_application) and any((application_host, business_application, reference_application, posting_application)):
            raise ValueError('inventory is a separate explicit source profile')
        self.configuration = configuration
        self.main_demo_application = main_demo_application
        self.inventory_application = inventory_application or inventory_enum_application or main_demo_application
        self.reference_application = reference_application or inventory_application or inventory_enum_application or main_demo_application
        self.posting_application = posting_application or inventory_application or inventory_enum_application or main_demo_application
        self.posting_configuration = None
        if main_demo_application:
            from yadinassi.configuration.configuration_main_demo import import_main_demo_configuration, PROFILE
            from .main_demo import document_forms
            self.posting_configuration = import_main_demo_configuration(dict(configuration.source_files), profile=PROFILE)
            # Rebuild compiler-owned programs from the exact full-source grant;
            # never trust caller-provided catalog definitions or AST objects.
            configuration = document_forms(self.posting_configuration)
            self.configuration = configuration
        if inventory_enum_application:
            from yadinassi.configuration.configuration_inventory_enum_application import import_inventory_application, PROFILE
            self.posting_configuration = import_inventory_application(dict(configuration.source_files), inventory_runtime=PROFILE)
        if inventory_application:
            from yadinassi.configuration.configuration_inventory_application import import_inventory_application, PROFILE
            self.posting_configuration = import_inventory_application(dict(configuration.source_files), inventory_runtime=PROFILE)
        if posting_application:
            from yadinassi.configuration.configuration_posting_application import import_posting_application, PROFILE
            self.posting_configuration = import_posting_application(dict(configuration.source_files), posting_runtime=PROFILE)
        self.definitions = _definitions(configuration)
        self.database = database
        self.launch_binding = launch_binding
        self.launch_route = launch_route
        self.bind_interpreter = bind_interpreter
        self.sessions = {}
        self.allocated = 0
        from .report_pages import ReportPages
        self._report_pages = ReportPages()
        self._report_controls = None
        self._recorder_grants = {}
        self.ready = False
        self.objects = {}
        self.records = {}
        self.record_keys = {}
        self.record_sequence = 0
        from .record_pages import RecordPages
        self.record_pages = RecordPages(dict(configuration.source_files))
        self.projections = {}
        self.record_context = None
        self.application = None
        self.application_invocation = None
        if (main_demo_application or application_host or business_application or reference_application) and bind_interpreter is not None:
            raise ValueError('application owns its interpreter family')
        if launch_binding is not None:
            if database is None: raise ValueError('database UI binding requires database')
            self.record_context = self._open_context()
        if main_demo_application or application_host or business_application or reference_application:
            context = self.record_context if self.record_context is not None else (self._open_context() if main_demo_application else None if database is None else SQLiteDBContext(database))
            try:
                self.application = _runtime(configuration, 'server', business_application=business_application, reference_application=reference_application, main_demo_application=main_demo_application, database_context=None if main_demo_application else context, output=lambda value: None)
                self.record_context = context
                if self.application.server_endpoints:
                    self.application_invocation = InvocationServer.from_handlers(
                        self.application.server_endpoints, message_scope=self.application.event_messages)
            except BaseException:
                if context is not None: context.close()
                raise

    def _open_context(self):
        if self.database is None:
            if self.main_demo_application: raise ValueError('main demo database required')
            return None
        context = SQLiteDBContext(self.database)
        try:
            if self.main_demo_application:
                from .main_demo import require_backend
                if require_backend(context.backend) != self.posting_configuration:
                    raise ValueError('main demo source mismatch')
            if self.launch_binding is not None:
                from .database_launch import verify_binding
                verify_binding(context.backend, self.launch_binding,
                    dict(self.configuration.source_files), route=self.launch_route)
            return context
        except BaseException:
            context.close()
            raise

    def _catalog(self, entry):
        definition = self.definitions.get(entry) if type(entry) is int else None
        if definition is None or (definition.catalog_schema is None and definition.document_schema is None) or self.database is None:
            raise ValueError('declared object form and active database required')
        if self.record_context is None:
            self.record_context = self._open_context()
        context = self.record_context
        context.require_active(tabular_sections=True)
        if context.backend.export_configuration() != dict(self.configuration.source_files):
            raise ValueError('configuration/database source mismatch')
        document = definition.document_schema
        view = context.backend.begin_read() if document is None else context.backend.begin_document_read()
        try:
            if (definition.catalog_schema not in view.catalogs() if document is None
                    else document not in view.documents()):
                raise ValueError('configuration/database schema mismatch')
        finally:
            view.close()
        return definition, context

    def _projection_preflight(self, entry, listing):
        # This callback runs inside form-dispatch admission fences. Its value is
        # only the freshly read saved-row witness, never a complete list. The
        # complete page snapshot is acquired by the host after dispatch exits.
        cards = listing if self.definitions[entry].document_schema is not None else listing.cards
        if len(cards) != 1: raise ValueError('exact saved-row witness required')

    def _record_projection(self, page):
        from .protocol import CatalogRef
        definition = self.definitions[page.entry]
        document = definition.document_schema is not None
        rows = []; records = {}; keys = {}
        for row in page.rows:
            if self.record_sequence >= 999999999: raise ValueError('record capability lifetime exhausted')
            self.record_sequence += 1
            key = 'record-' + str(self.record_sequence)
            reference = row.key if document else CatalogRef(str(row.key.catalog_id), str(row.key.record_id))
            identity = (page.entry, reference)
            records[key] = identity; keys[identity] = key
            if document:
                number, date, deletion, posted = row.values
                rows.append({'key':key,'number':number,'date':date.isoformat(sep=' '),
                    'deletionMark':deletion, **({'posted':posted} if self.posting_application else {})})
            else:
                code, description, deletion = row.values
                rows.append({'key':key,'code':code,'description':description,'deletionMark':deletion})
        previous = self.projections.get(page.entry)
        version = 1 if previous is None else previous['version'] + 1
        if version > MAX_COUNTER: raise ValueError('record version lifetime exhausted')
        navigation = page.navigation
        result = {'entry':page.entry,'version':version,'rows':rows,'navigation':navigation}
        encode_line(result)
        self.records, self.record_keys = records, keys
        self.projections[page.entry] = result
        return result

    def _records(self, entry):
        self.records.clear(); self.record_keys.clear(); self.record_pages.clear()
        definition, context = self._catalog(entry)
        previous = self.projections.get(entry, {}).get('navigation', {})
        page = self.record_pages.capture(context, entry, catalog_schema=definition.catalog_schema,
            document_schema=definition.document_schema, query=previous.get('query',''),
            order=previous.get('order'), page=previous.get('page',0), filters=previous.get('filters'))
        return self._record_projection(page)

    def _report_service(self):
        from yadinassi.configuration.demos.inventory_application_reports import InventoryReports
        if not self.inventory_application or self.database is None:
            raise ValueError('explicit inventory report grant required')
        if self.record_context is None: self.record_context = self._open_context()
        if not hasattr(self, '_inventory_reports'):
            self._inventory_reports = InventoryReports(self.record_context, self.posting_configuration)
        return self._inventory_reports

    def _report_controls_service(self):
        from .inventory_report_controls import InventoryReportControls
        if self._report_controls is None:
            self._report_controls = InventoryReportControls(self._report_service(), self.posting_configuration)
        return self._report_controls

    def _report_busy(self):
        return (any(o.pending_commit or o.pending_refresh for o in self.objects.values())
                or any(getattr(s, '_reference_choice', None) is not None and
                    (s._reference_choice.active or s._reference_choice.uncertain)
                    for s, _, _ in self.sessions.values()))

    def _clear_report(self):
        self._recorder_grants.clear()
        self._report_pages.clear()
        if self._report_controls is not None: self._report_controls.clear()

    def _report_setup(self, payload):
        self._recorder_grants.clear()
        self._report_pages.clear()
        if self._report_busy(): return {'error': 'report_busy'}
        try:
            result = self._report_controls_service().action(payload)
            from .report_protocol import validate_setup
            validate_setup(result, self.posting_configuration, payload['report'])
            if len(encode_line(result)) > MAX_LINE_BYTES // 2:
                raise ValueError('bounded report setup required')
            return result
        except Exception:
            self._clear_report()
            return {'error': 'report_unavailable'}

    def _report_page(self, payload):
        self._recorder_grants.clear()
        _keys(payload, 'snapshot cursor')
        if self._report_busy():
            self._report_pages.clear()
            return {'error': 'report_busy'}
        try:
            return self._report_pages.read(payload['snapshot'], payload['cursor'])
        except ValueError:
            self._report_pages.clear()
            return {'error': 'report_unavailable'}

    def _report(self, payload):
        from datetime import datetime
        from yadinassi.configuration.demos.inventory_application_reports import InventoryReports
        from yadinassi.db.registers.accumulation_movements import AccumulationDirection
        from yadinassi.db.catalog.catalog_backend import CatalogKey
        from yadinassi.db.document.document_backend import DocumentKey
        from yadinassi.temporal.dates import _date_from_datetime
        grant = next((r for r in self.posting_configuration.reports if r.name == payload.get('report')), None) if self.inventory_application else None
        statement = grant is not None and grant.view == 'BalanceAndTurnovers'
        _keys(payload, 'report at start end' + (' periodicity setup' if statement else ''))
        self._recorder_grants.clear()
        self._report_pages.clear()
        if not statement and self._report_controls is not None: self._report_controls.clear()
        if not self.inventory_application or self.database is None:
            raise ValueError('explicit inventory report grant required')
        if self._report_busy():
            return {'error':'report_busy'}
        try:
            def boundary(value):
                if value is None: return None
                if type(value) is not str or len(value) != 19:
                    raise ValueError('exact whole-second report boundary required')
                parsed = datetime.fromisoformat(value)
                if parsed.tzinfo is not None or parsed.microsecond or parsed.isoformat(timespec='seconds') != value:
                    raise ValueError('canonical report boundary required')
                return parsed
            service = self._report_service()
            controls = self._report_controls_service() if statement else None
            filters = controls.resolve(payload['report'], payload['setup']) if statement else ()
            result = service.read(payload['report'], at=boundary(payload['at']),
                start=boundary(payload['start']), end=boundary(payload['end']),
                periodicity=payload.get('periodicity'), filters=filters)
            labels = dict(result.labels)
            recorder_forms = {}
            if self.main_demo_application and result.view == 'Movements' and result.rows:
                for entry, definition in self.definitions.items():
                    if definition.document_schema is not None:
                        recorder_forms.setdefault(definition.document_schema.identity, []).append(entry)
            kinds = {'string':'String', 'number':'Number', 'boolean':'Boolean', 'datetime':'Date',
                'catalog_ref':'Catalog', 'document_ref':'Document', 'accumulation_direction':'String'}
            def cell(value):
                if type(value) in (CatalogKey, DocumentKey):
                    projected = {'type':'Catalog' if type(value) is CatalogKey else 'Document', 'text':labels[value]}
                    if self.main_demo_application and result.view == 'Movements' and type(value) is DocumentKey:
                        matches = recorder_forms.get(value.document_id, ())
                        if len(matches) != 1: raise ValueError('exact recorder form required')
                        token = 'recorder-' + token_hex(16)
                        self._recorder_grants[token] = (matches[0], value)
                        projected['recorder'] = token
                    return projected
                if type(value) is AccumulationDirection:
                    value = 'Receipt' if value is AccumulationDirection.RECEIPT else 'Expense'
                if type(value) is datetime: value = _date_from_datetime(value)
                return _encode_scalar(value)
            projection = {**payload, 'view':result.view,
                'columns':[{'name':c.name, 'type':kinds[c.kind]} for c in result.columns],
                'rows':[[cell(v) for v in row] for row in result.rows],
                **({'filters': controls.display(result)} if statement else {})}
            if statement:
                from .report_protocol import validate_projection
                validate_projection(projection, self.posting_configuration, payload, paged=False)
                return self._report_pages.install(projection)
            # Reserve the rest of the envelope for immutable entries/sessions.
            # A bounded refusal is not a partial/truncated successful report.
            if len(encode_line(projection)) > MAX_LINE_BYTES // 2:
                self._recorder_grants.clear()
                return {'error':'report_unavailable'}
            _validate_report_projection(projection, self.posting_configuration, payload)
            return projection
        except Exception:
            self._recorder_grants.clear()
            return {'error':'report_unavailable'}

    def _recorder(self, payload):
        """Consume a current report capability; labels never identify writable objects."""
        _keys(payload, 'recorder')
        token = payload['recorder']
        if (not self.main_demo_application or type(token) is not str
                or token not in self._recorder_grants or self._report_busy()):
            return {'error':'invalid_record'}
        entry, reference = self._recorder_grants[token]
        self._clear_report()
        self._catalog(entry)  # Recheck exact source/schema before issuing a form grant.
        if self.record_sequence >= 999999999: return {'error':'capacity'}
        self.record_sequence += 1
        record = 'record-' + str(self.record_sequence)
        self.records, self.record_keys = {record:(entry,reference)}, {(entry,reference):record}
        return {'entry':entry, 'record':record}

    def exchange(self, request):
        _keys(request, 'operation session payload')
        operation, sid, payload = request['operation'], request['session'], request['payload']
        if type(sid) is not str:
            raise ValueError('invalid session')
        if operation == 'hello':
            _keys(payload, 'source')
            if sid or payload['source'] != self.configuration.source_sha256:
                raise ValueError('configuration source mismatch')
            if not self.ready and self.application is not None:
                self.application.start()
            self.ready = True
            return {'source': self.configuration.source_sha256}
        if not self.ready:
            raise ValueError('configuration handshake required')
        if operation not in ('report', 'reportSetup', 'reportPage', 'recorder'):
            self._clear_report()
        if operation == 'recorder':
            if sid: raise ValueError('recorder has no form session')
            return self._recorder(payload)
        if operation == 'reportReset':
            if sid or payload != {}: raise ValueError('invalid report reset')
            return {}
        if operation == 'reportSetup':
            if sid: raise ValueError('report has no form session')
            return self._report_setup(payload)
        if operation == 'reportPage':
            if sid: raise ValueError('report has no form session')
            return self._report_page(payload)
        if operation == 'applicationInvoke':
            if sid or self.application_invocation is None:
                raise ValueError('application invocation is unavailable')
            return decode_line(self.application_invocation.exchange(encode_line(payload)))
        if operation == 'applicationStop':
            if sid or payload != {} or self.sessions or self.application is None:
                raise ValueError('application cannot stop with open forms')
            return {'closed': self.application.close()}
        if operation == 'report':
            if sid: raise ValueError('report has no form session')
            return self._report(payload)
        if operation in ('catalogPage','catalogFilter'):
            _keys(payload, 'entry snapshot cursor' if operation=='catalogPage' else
                  'entry snapshot query order' + (' filters' if type(payload) is dict and 'filters' in payload else ''))
            if 'filters' in payload and type(payload['filters']) is not dict:
                raise ValueError('invalid record filters')
            if sid: raise ValueError('record navigation has no form session')
            try:
                definition,context=self._catalog(payload['entry'])
                current=self.projections.get(payload['entry'])
                if (current is None or current['navigation']['snapshot']!=payload['snapshot']
                        or self.record_pages._entry!=payload['entry'] or self.record_pages._token!=payload['snapshot']):
                    raise ValueError('retired record snapshot')
                page=(self.record_pages.navigate(context,payload['snapshot'],payload['cursor']) if operation=='catalogPage'
                    else self.record_pages.filter(context,query=payload['query'],order=payload['order'],filters=payload.get('filters')))
                return self._record_projection(page)
            except Exception:
                return {'error':'catalog_unavailable'}
        if operation == 'catalog':
            _keys(payload, 'entry')
            if sid:
                raise ValueError('catalog operation has no form session')
            try:
                return self._records(payload['entry'])
            except Exception:
                return {'error': 'catalog_unavailable'}
        if operation == 'create':
            _keys(payload, 'entry parameters record')
            entry = payload['entry']
            if sid or type(entry) is not int or entry not in self.definitions:
                raise ValueError('unknown form entry')
            if type(payload['parameters']) is not dict:
                raise ValueError('invalid form parameters')
            # _parameters admits every decoded scalar, then checks the whole
            # canonical packet. Do not repeat that admission inside the decoder.
            values = _parameters({key: decode_value(value) for key, value in payload['parameters'].items()})
            record = payload['record']
            definition = self.definitions[entry]
            reference = None
            if record is not None:
                if type(record) is not str or record not in self.records or self.records[record][0] != entry:
                    return {'error': 'invalid_record'}
                reference = self.records[record][1]
            if definition.catalog_schema is None and definition.document_schema is None and record is not None:
                return {'error': 'invalid_record'}
            if definition.catalog_schema is not None or definition.document_schema is not None:
                self._catalog(entry)
            context = self._open_context()
            server = nocontext = opened = None
            try:
                definition = self.definitions[entry]
                if definition.document_schema is not None and reference is not None:
                    from yadinassi.configuration.configuration_document import _read_form_document
                    # The record-list context may predate a file replacement.
                    # Verify the fresh context’s exact source/profile before
                    # taking the document image for the new editor.
                    context.require_active(tabular_sections=True)
                    backend = context.backend
                    if backend.export_configuration() != dict(self.configuration.source_files):
                        raise ValueError('configuration/database source mismatch')
                    if self.inventory_application:
                        from yadinassi.configuration.demos.inventory_host_operations import _source_configuration
                        if _source_configuration(backend) != self.posting_configuration:
                            raise ValueError('inventory form source mismatch')
                    elif self.posting_application:
                        from yadinassi.configuration.configuration_posting_application import PostingApplicationConfiguration
                        if (type(backend.posting_configuration) is not PostingApplicationConfiguration
                                or backend.posting_configuration != self.posting_configuration):
                            raise ValueError('posting form source mismatch')
                    elif (getattr(backend, 'posting_configuration', None) is not None
                            or getattr(backend, 'accumulation_configuration', None) is not None):
                        raise ValueError('ordinary form cannot activate posting source')
                    opened = _read_form_document(context, definition, reference)
                sid = 'form-' + str(self.allocated + 1)
                owned = None
                if definition.catalog_schema is not None:
                    from yadinassi.configuration.configuration_catalog import CatalogObjectSession
                    if self.inventory_application:
                        from yadinassi.configuration.demos.inventory_application_sessions import InventoryCatalogSession
                        owned = InventoryCatalogSession(context, definition.catalog_schema,
                            self.posting_configuration, reference=reference)
                    else:
                        owned = CatalogObjectSession(context, definition.catalog_schema,
                            dict(self.configuration.source_files), reference=reference, reference_fields=self.reference_application)
                elif definition.document_schema is not None:
                    from yadinassi.configuration.configuration_document import DocumentObjectSession
                    if self.inventory_application:
                        from yadinassi.configuration.demos.inventory_application_sessions import InventoryDocumentSession
                        owned = InventoryDocumentSession(context, definition.document_schema,
                            self.posting_configuration, definition.name, key=reference, _opened=opened)
                    elif self.posting_application:
                        from yadinassi.configuration.configuration_posting_document import PostingDocumentSession
                        owned = PostingDocumentSession(context, definition.document_schema,
                            self.posting_configuration, definition.name, key=reference, _opened=opened)
                    else:
                        owned = DocumentObjectSession(context, definition.document_schema,
                            dict(self.configuration.source_files), key=reference, reference_fields=self.reference_application,
                            _opened=opened)
                if owned is not None:
                    owned._paged_listing = True
                    owned.projection_preflight = lambda listing, entry=entry: self._projection_preflight(entry, listing)
                if self.main_demo_application and definition.catalog_schema is None and definition.document_schema is None:
                    # A verified database is a launch fence, not CommonForm data authority.
                    context.close()
                    context = None
                server = definition.create_server(parameters=values, database_context=context, object_session=owned,
                    interpreter_factory=None if self.application is None else self.application.form_interpreter_factory)
                server._allow_host_sync = self.application is not None
                program = definition.program
                if program.nocontext_bindings:
                    nocontext = InvocationServer(program.nocontext, program.nocontext_endpoints,
                        database_context=context,
                        interpreter_factory=None if self.application is None else self.application.interpreter_factory)
                if self.bind_interpreter is not None:
                    self.bind_interpreter(server.session.interpreter)
                    if nocontext is not None:
                        self.bind_interpreter(nocontext._interpreter)
                self.allocated += 1
                self.sessions[sid] = (server, nocontext, context)
                if owned is not None:
                    self.objects[sid] = owned
                return {'session': sid, 'entry': entry}
            except BaseException as error:
                for vm in (None if server is None else server.session.interpreter,
                           None if nocontext is None else nocontext._interpreter):
                    if vm is not None:
                        vm.close()
                if context is not None:
                    context.close()
                from yadinassi.db.catalog.catalog_backend import BackendError
                # A listed record may disappear before a new form is allocated.
                # Only exact missing-record failure before any form interpreter
                # exists is a safe refusal; failed cleanup still propagates.
                from yadinassi.forms.form_tables import FormTableCapacityError
                if opened is not None and server is None and type(error) is FormTableCapacityError:
                    return {'error': 'form_capacity'}
                if reference is not None and server is None and nocontext is None and type(error) is BackendError and error.code=='not_found':
                    return {'error':'invalid_record'}
                raise
        if sid not in self.sessions:
            raise ValueError('retired session')
        server, nocontext, context = self.sessions[sid]
        owned = self.objects.get(sid)
        posting_locked = (self.posting_application and owned is not None and hasattr(owned, 'operations')
                          and (owned.pending_commit or owned.pending_refresh))
        if posting_locked and operation in ('form', 'invoke', 'reference'):
            raise ValueError('posting draft is locked')
        if operation == 'posting':
            _keys(payload, 'action command form')
            if not self.posting_application or owned is None or not hasattr(owned, 'operations'):
                raise ValueError('explicit posting form required')
            definition = self.configuration.forms[owned.form.casefold()]
            binding = next((b for b in server.bindings if b.name == 'YadinassiPostingSync'), None)
            frame = payload['form']; action = payload['action']
            if (binding is None or type(frame) is not dict or frame.get('protocol') != FULL_REPLICA_PROTOCOL
                    or frame.get('operation') != 'call' or frame.get('endpoint') != binding.endpoint
                    or action not in ('execute', 'refresh', 'sync')):
                raise ValueError('unknown posting synchronization capability')
            if action == 'execute' and not any(g.form == definition.name and g.command == payload['command']
                    for g in self.posting_configuration.commands):
                raise ValueError('ungranted posting command')
            if action != 'execute' and payload['command'] is not None:
                raise ValueError('unexpected posting command')
            if action == 'refresh':
                from yadinassi.configuration.configuration_posting_document import refresh_posting_frame
                return refresh_posting_frame(definition, server, owned, frame)
            if owned.pending_commit or owned.pending_refresh:
                raise ValueError('posting draft is locked')
            # Synchronize typed buffers through the ordinary replica protocol.
            # The root effect cannot run until this dispatch returns successfully.
            response = decode_line(server.exchange(encode_line(frame)))
            if response.get('status') != 'ok' or response.get('accepted') is not True:
                return {'form': response, 'posting': None}
            from yadinassi.configuration.configuration_posting_document import dispatch_posting
            from yadinassi.forms.form_replication import _pack_state
            state = dispatch_posting(definition, server, owned, action, payload['command'])
            response['state'] = _pack_state(server.session, server.session._replica_handler_names)
            encode_line(response)
            return {'form': response, 'posting': state}
        if operation == 'guardClose':
            if payload != {}:
                raise ValueError('invalid close guard')
            owned = self.objects.get(sid)
            from yadinassi.configuration.configuration_catalog import CatalogObjectSession
            if isinstance(owned, CatalogObjectSession) and owned.pending_commit:
                if self.application is None or not self.application.interpreter.pending_promises:
                    return {'allowed': True, 'discard_unknown_catalog': True}
                return {'allowed': False}
            dirty = (self.posting_application and owned is not None and hasattr(owned, 'operations') and
                self.configuration.forms[owned.form.casefold()]._document_image(server.session) != owned.baseline)
            return {'allowed': not dirty and (owned is None or not (owned.pending_commit or owned.pending_refresh))
                    and (self.application is None or not self.application.interpreter.pending_promises)}
        if operation == 'reference':
            _keys(payload, 'action form')
            chooser = getattr(server, '_reference_choice', None)
            binding = next((b for b in server.bindings if b.name == 'YadinassiReferenceAction'), None)
            frame = payload['form']
            if (chooser is None or binding is None or type(payload['action']) is not dict
                    or type(frame) is not dict or frame.get('operation') != 'call'
                    or frame.get('endpoint') != binding.endpoint):
                raise ValueError('unknown reference capability')
            owned = self.objects.get(sid)
            owned.verify_source()
            chooser.pending = payload['action']
            try:
                response = decode_line(server.exchange(encode_line(frame)))
            finally:
                chooser.pending = None
            return {'form': response, 'choice': chooser.projection(),
                    'changed': chooser.changed_control, 'uncertain': chooser.uncertain}
        if operation == 'form':
            chooser = getattr(server, '_reference_choice', None)
            if chooser is not None and (chooser.active or chooser.uncertain):
                raise ValueError('finish owned reference selection before another form dispatch')
            if (payload.get('operation') in ('close', 'dispose') and self.application is not None
                    and self.application.interpreter.pending_promises):
                raise ValueError('application tasks must finish before releasing a form')
            owned = self.objects.get(sid)
            if owned is not None:
                from yadinassi.configuration.configuration_catalog import CatalogObjectSession
                discard = (payload.get('operation') == 'dispose'
                           and isinstance(owned, CatalogObjectSession) and owned.pending_commit)
                if not discard:
                    owned.verify_source()
                    if payload.get('operation') in ('close', 'dispose'):
                        owned.require_discardable()
            scope = (nullcontext() if self.application is None else
                     self.application.event_messages(server.session._record_message))
            with scope:
                response = decode_line(server.exchange(encode_line(payload)))
            if (self.posting_application and owned is not None and hasattr(owned, 'operations') and payload.get('operation') == 'open'
                    and response.get('status') == 'ok' and server.session.state == 'open'
                    and owned.object._revision is None):
                definition = self.configuration.forms[owned.form.casefold()]
                owned.baseline = definition._document_image(server.session)
            return response
        if operation == 'invoke':
            if nocontext is None:
                raise ValueError('NoContext channel unavailable')
            scope = (nullcontext() if self.application is None else
                     self.application.event_messages(nocontext._message))
            with scope:
                return decode_line(nocontext.exchange(encode_line(payload)))
        if operation in ('retire', 'discardPosting'):
            if payload != {}:
                raise ValueError('invalid retirement')
            if self.application is not None and self.application.interpreter.pending_promises:
                raise ValueError('application tasks must finish before releasing a form')
            owned = self.objects.get(sid)
            if operation == 'discardPosting':
                if not posting_locked or server.session._busy:
                    raise ValueError('unknown posting draft required')
                owned.discard_unknown()
            elif owned is not None and ((self.posting_application and hasattr(owned, 'operations')) or self.inventory_application):
                from yadinassi.configuration.configuration_catalog import CatalogObjectSession
                if isinstance(owned, CatalogObjectSession) and owned.pending_commit and server.session.closed:
                    owned.close(discard_unknown=True)
                else:
                    owned.close()
            del self.sessions[sid]
            self.objects.pop(sid, None)
            try:
                server.session.interpreter.close()
            finally:
                try:
                    if nocontext is not None:
                        nocontext._interpreter.close()
                finally:
                    if context is not None:
                        context.close()
            return {}
        raise ValueError('unknown application operation')

    def close(self):
        self._recorder_grants.clear()
        failure = None
        self.record_pages.clear()
        self.records.clear();self.record_keys.clear()
        if self.application is not None:
            self.application.close(force=True)
        for sid in list(self.sessions):
            try:
                self.exchange({'operation': 'retire', 'session': sid, 'payload': {}})
            except Exception as error:
                failure = error
        if self.record_context is not None:
            self.record_context.close()
            self.record_context = None
        if self.application is not None:
            self.application.close(force=True)
        if failure is not None:
            raise failure


class ConfigurationProcess(FormProcess):
    def __init__(self, root, database=None, *, catalog_objects=False, application_host=False, document_objects=False, business_application=False, reference_application=False, posting_application=False, inventory_application=False, inventory_enum_application=False, main_demo_application=False, launch_binding=None):
        environment = dict(os.environ, PYTHONIOENCODING='utf-8')
        environment['PYTHONPATH'] = str(Path(__file__).resolve().parents[2])
        command = ([sys.executable, '--configuration-ui-runtime', str(Path(root).resolve())]
                   if getattr(sys, 'frozen', False) else
                   [sys.executable, '-m', 'yadinassi.ui.configuration_app', str(Path(root).resolve()), '--runtime'])
        if database is not None:
            command += ['--f', str(Path(database).resolve())]
        if catalog_objects:
            command += ['--catalog-objects']
        if application_host:
            command += ['--application-host']
        if business_application:
            command += ['--business-application']
        if reference_application:
            command += ['--reference-application']
        if posting_application:
            command += ['--posting-application']
        if main_demo_application:
            command += ['--main-demo-application']
        if inventory_enum_application:
            command += ['--inventory-enum-application']
        if inventory_application:
            command += ['--inventory-application']
        if document_objects:
            command += ['--document-objects']
        if launch_binding is not None:
            command += ['--launch-binding', launch_binding]
        self._start(command, environment)


def serve_runtime(root, database=None, *, input_stream=None, output_stream=None, catalog_objects=False,
                  application_host=False, document_objects=False, business_application=False, reference_application=False, posting_application=False, inventory_application=False, inventory_enum_application=False, main_demo_application=False, launch_binding=None):
    broker = None
    try:
        route = None
        if launch_binding is not None:
            from .database_launch import configuration_route
            route = configuration_route(catalog_objects=catalog_objects, application_host=application_host,
                document_objects=document_objects, business_application=business_application,
                reference_application=reference_application, posting_application=posting_application, inventory_application=inventory_application, inventory_enum_application=inventory_enum_application, main_demo_application=main_demo_application)
        broker = ConfigurationBroker(load_application(root, catalog_objects=catalog_objects,
            application_host=application_host, document_objects=document_objects, business_application=business_application, reference_application=reference_application, posting_application=posting_application, inventory_application=inventory_application, inventory_enum_application=inventory_enum_application, main_demo_application=main_demo_application), database, application_host=application_host, business_application=business_application, reference_application=reference_application, posting_application=posting_application, inventory_application=inventory_application, inventory_enum_application=inventory_enum_application, main_demo_application=main_demo_application, launch_binding=launch_binding, launch_route=route)
        source = sys.stdin.buffer if input_stream is None else input_stream
        target = sys.stdout.buffer if output_stream is None else output_stream
        last_id = 0
        while True:
            raw = source.readline(MAX_LINE_BYTES + 1)
            if not raw:
                return 0
            request = decode_line(raw)
            _keys(request, 'id operation session payload')
            if type(request['id']) is not int or not last_id < request['id'] <= MAX_COUNTER:
                return 1
            last_id = request['id']
            try:
                result = broker.exchange({key: request[key] for key in ('operation', 'session', 'payload')})
                error = None
            except Exception:
                result, error = None, 'operation_failed'
            target.write(encode_line({'id': request['id'], 'session': request['session'],
                                      'result': result, 'error': error})); target.flush()
    except Exception:
        return 1
    finally:
        if broker is not None:
            broker.close()


class ConfigurationController:
    """Several forms, one serialized application queue; no nested event dispatch."""
    def __init__(self, configuration, exchange, *, initial_form=None, bind_interpreter=None,
                 application_host=False, business_application=False, reference_application=False, posting_application=False, inventory_application=False, inventory_enum_application=False, main_demo_application=False):
        if sum(bool(flag) for flag in (inventory_application, inventory_enum_application, main_demo_application)) > 1:
            raise ValueError("choose one explicit inventory profile")
        if (inventory_application or inventory_enum_application or main_demo_application) and any((application_host, business_application, reference_application, posting_application)):
            raise ValueError('inventory is a separate explicit source profile')
        self.configuration = configuration
        self.main_demo_application = main_demo_application
        self.inventory_application = inventory_application or inventory_enum_application or main_demo_application
        self.reference_application = reference_application or inventory_application or inventory_enum_application or main_demo_application
        self.posting_application = posting_application or inventory_application or inventory_enum_application or main_demo_application
        self.posting_configuration = None
        if main_demo_application:
            from yadinassi.configuration.configuration_main_demo import import_main_demo_configuration, PROFILE
            from .main_demo import document_forms
            self.posting_configuration = import_main_demo_configuration(dict(configuration.source_files), profile=PROFILE)
            # Rebuild compiler-owned programs from the exact full-source grant;
            # never trust caller-provided catalog definitions or AST objects.
            configuration = document_forms(self.posting_configuration)
            self.configuration = configuration
        if inventory_enum_application:
            from yadinassi.configuration.configuration_inventory_enum_application import import_inventory_application, PROFILE
            self.posting_configuration = import_inventory_application(dict(configuration.source_files), inventory_runtime=PROFILE)
        if inventory_application:
            from yadinassi.configuration.configuration_inventory_application import import_inventory_application, PROFILE
            self.posting_configuration = import_inventory_application(dict(configuration.source_files), inventory_runtime=PROFILE)
        if posting_application:
            from yadinassi.configuration.configuration_posting_application import import_posting_application, PROFILE
            self.posting_configuration = import_posting_application(dict(configuration.source_files), posting_runtime=PROFILE)
        self.definitions = _definitions(configuration)
        self.names = {definition.name.casefold(): entry for entry, definition in self.definitions.items()}
        self.initial_entry = None if initial_form is None else self._entry(initial_form)
        self.transport = exchange
        self.bind_interpreter = bind_interpreter
        self.sessions = {}
        self.issued = set()
        self.operations = {}
        self.pending = deque()
        self.owned_results = {}
        self.owner_children = {}
        self.dialogs = {}
        self.owner_dialogs = {}
        self._dialog_capability = False
        self.inputs = {}
        self.owner_inputs = {}
        self._input_capability = False
        self._close_requests = {}
        self._current_form_sid = None
        self._completion_owner = None
        self.counter = 0
        self.opened = self.closed = self.uncertain = False
        self.active = None
        self.catalog = None
        self.report = None
        self.report_setup = None
        self.choice = None
        self._reference_action = None
        self._reference_changed = None
        self._posting_action = None
        self.posting_states = {}
        self.catalog_versions = {}
        self.gate = Lock()
        self.application = None
        self.application_messages = []
        self._dispatch_active = False
        if main_demo_application or application_host or business_application or reference_application:
            if bind_interpreter is not None:
                raise ValueError('application owns its interpreter family')
            service = HostFunction('OpenForm', self._application_open_form, returns_value=False)
            query = HostFunction('ShowQueryBox', self._application_show_question, returns_value=False)
            warning = HostFunction('ShowMessageBox', self._application_show_warning, returns_value=False)
            value_input = HostFunction('ShowInputValue', self._application_show_input, returns_value=False)
            self.application = _runtime(configuration, 'client', business_application=business_application, reference_application=reference_application, main_demo_application=main_demo_application, output=self._application_message,
                host_services={'OpenForm': service, 'ОткрытьФорму': service,
                    'ShowQueryBox': query, 'ПоказатьВопрос': query,
                    'ShowMessageBox': warning, 'ПоказатьПредупреждение': warning,
                    'ShowInputValue': value_input, 'ПоказатьВводЗначения': value_input},
                value_selection_service=self._application_choose_item,
                server_exchange=lambda raw: encode_line(self._call('applicationInvoke', payload=decode_line(raw))))

    def _application_message(self, value):
        if type(value) is not str or len(value) > 4096 or len(self.application_messages) >= 64:
            raise ValueError('application message limit')
        self.application_messages.append(value)

    def _application_show_question(self, *arguments):
        if len(arguments) not in (3, 6):
            raise TypeError('ShowQueryBox requires three or six arguments')
        callback, text, mode = arguments[:3]
        title = ''
        if len(arguments) == 6:
            timeout, default, title = arguments[3:]
            if timeout is not None or default is not None:
                raise ValueError('question timeout/default button is unsupported')
        if type(mode) is not QuestionDialogMode:
            raise TypeError('exact QuestionDialogMode required')
        self._queue_dialog(callback, 'question', text, title, mode.value)

    def _application_show_warning(self, *arguments):
        if len(arguments) not in (2, 4):
            raise TypeError('ShowMessageBox requires two or four arguments')
        callback, text = arguments[:2]
        title = ''
        if len(arguments) == 4:
            timeout, title = arguments[2:]
            if timeout is not None:
                raise ValueError('warning timeout is unsupported')
        self._queue_dialog(callback, 'warning', text, title, ('dismiss',))

    def _input_owner(self, callback, caller=None):
        sid = self._current_form_sid
        controller = self.sessions.get(sid, (None, None))[0]
        session = None if controller is None else controller.session
        if (not self._input_capability or not self._dispatch_active or self.uncertain
                or self.application is None or self.application.state != 'running'
                or self.posting_application or self._completion_owner is not None or session is None
                or session.interpreter.execution_context != 'client'
                or not session._busy or session.state != 'open' or session._event_phase is not None
                or session._completion_active or session._owned_form_enrollment is None
                or self._owner_blocked(sid) or sid in self._close_requests or self.choice is not None):
            raise ValueError('input requires a negotiated live owner client event')
        if self.application.input_origin(caller) is not session.interpreter:
            raise ValueError('input origin is not the current owning form')
        if caller is not None and caller is not session.interpreter:
            # Same-context source CommonModules may delegate. Independent child,
            # server and retired VMs do not inherit the active form's authority.
            if not any(side == 'client' and module.interpreter is caller
                       for (_, side), module in self.application._modules.items()):
                raise ValueError('input caller is not the current form or its common module')
        _, target = session.interpreter.callback_target(callback)
        if target is not session.interpreter or callback.module is not session.form or callback._form_target is None:
            raise ValueError('input callback must target the current self-form')
        return sid, session

    def _queue_input(self, sid, session, callback, kind, public, **values):
        ticket = token_hex(16)
        if (ticket in self.inputs or ticket in self.dialogs
                or any(ticket == record.ticket for record in (*self.owner_inputs.values(), *self.owner_dialogs.values()))):
            raise ValueError('input ticket collision')
        image = encode_line(public)
        if len(image) + sum(len(record.image) for record in self.owner_inputs.values()) > MAX_LINE_BYTES // 2:
            raise ValueError('pending input image budget exhausted')
        self.owner_inputs[sid] = OwnedInput(ticket, sid, callback, session._owned_form_enrollment,
            session.interpreter._family_owner._family_generation, kind, image, **values)

    def _application_show_input(self, *arguments):
        if not 2 <= len(arguments) <= 4:
            raise TypeError('ShowInputValue requires two to four arguments')
        callback, initial = arguments[:2]
        sid, session = self._input_owner(callback)
        # The direct emitter represents whole BSL numbers as Python ints.
        # The scalar input protocol uses the canonical Decimal representation.
        if type(initial) is int:
            initial = Decimal(initial)
        prompt = arguments[2] if len(arguments) > 2 else None
        descriptor = arguments[3] if len(arguments) > 3 else None
        prompt = dialog_text('' if prompt is None else prompt)
        spec = ScalarInputSpec.capture(scalar_descriptor(initial, descriptor), initial)
        self._queue_input(sid, session, callback, 'input',
            dict(spec.public(), kind='input', title='', text=prompt), spec=spec)

    def _application_choose_item(self, caller, source, *arguments):
        if not 1 <= len(arguments) <= 3:
            raise TypeError('ShowChooseItem requires one to three arguments')
        callback = arguments[0]
        sid, session = self._input_owner(callback, caller)
        title = arguments[1] if len(arguments) > 1 else None
        initial = arguments[2] if len(arguments) > 2 else None
        title = dialog_text('' if title is None else title)
        selection = ValueListSelection.capture(source)
        try:
            public = dict(selection.public(), kind='choice', title=title, initial=selection.initial_choice(initial))
            self._queue_input(sid, session, callback, 'choice', public, selection=selection, source_lease=source)
        except BaseException:
            if selection.state == 'pending': selection.cancel()
            raise

    def _settle_input_event(self, sid, previous, success):
        record = self.owner_inputs.get(sid)
        if record is None or record is previous:
            return
        if not success:
            self.owner_inputs.pop(sid, None)
            record.finish('cancelled')
            return
        try:
            self.inputs[record.ticket] = record
            record.state = 'open'
        except BaseException:
            record.state = 'uncertain'
            self._lock()
            raise

    def _main_demo_memory_owner(self, sid):
        if not self.main_demo_application or sid not in self.sessions:
            return False
        definition = self.definitions[self.sessions[sid][1]]
        return (definition.name.casefold() in ('commonform.operationdraft', 'commonform.draftdetails')
                and definition.catalog_schema is None and definition.document_schema is None)

    def _owned_only_entry(self, entry):
        return (self.main_demo_application and entry in self.definitions
                and self.definitions[entry].name.casefold() == 'commonform.draftdetails')

    def _owner_blocked(self, sid):
        return sid in self.owner_children or sid in self.owner_dialogs or sid in self.owner_inputs

    def _owner_block_error(self, sid):
        return 'input_pending' if sid in self.owner_inputs else 'dialog_pending' if sid in self.owner_dialogs else 'owned_child_open'

    def _queue_dialog(self, callback, kind, text, title, choices):
        # No invisible requests in a legacy renderer and no application-start,
        # idle, server, closing or reentrant completion activation.
        sid = self._current_form_sid
        controller = self.sessions.get(sid, (None, None))[0]
        session = None if controller is None else controller.session
        if (not self._dialog_capability or not self._dispatch_active or self.uncertain
                or self.main_demo_application and not self._main_demo_memory_owner(sid)
                or self.application is None or self.application.state != 'running'
                or self._completion_owner is not None or session is None
                or session.interpreter.execution_context != 'client'
                or not session._busy or session.state != 'open' or session._event_phase is not None
                or session._completion_active or session._owned_form_enrollment is None
                or self._owner_blocked(sid)
                or sid in self._close_requests or self.choice is not None):
            raise ValueError('dialog requires a negotiated live owner client event')
        _, target = session.interpreter.callback_target(callback, form_arity=2 if kind == 'question' else 1)
        if target is not session.interpreter or callback.module is not session.form or callback._form_target is None:
            raise ValueError('dialog callback must target the current self-form')
        text = dialog_text(text)
        title = dialog_text(title)
        ticket = token_hex(16)
        if ticket in self.dialogs or any(d.ticket == ticket for d in self.owner_dialogs.values()):
            raise ValueError('dialog ticket collision')
        self.owner_dialogs[sid] = OwnedDialog(ticket, sid, callback, session._owned_form_enrollment,
            session.interpreter._family_owner._family_generation, kind, title, text, choices)

    def _settle_dialog_event(self, sid, previous, success):
        record = self.owner_dialogs.get(sid)
        if record is None or record is previous:
            return
        if not success:
            self.owner_dialogs.pop(sid, None)
            record.finish('cancelled')
            return
        try:
            self.dialogs[record.ticket] = record
            record.state = 'open'
        except BaseException:
            record.state = 'uncertain'
            self._lock()
            raise

    def _application_open_form(self, *arguments):
        if len(arguments) not in (1, 2, 3, 7):
            raise TypeError('OpenForm requires one/two unowned or three/seven owned arguments')
        name, parameters, owner, uniqueness, window, navigation, completion = (
            *arguments, *([None] * (7 - len(arguments))))
        if (not self._dispatch_active or self.uncertain or self.application is None
                or self.application.state not in ('starting', 'running') or self._completion_owner is not None
                or self._current_form_sid in self.owner_dialogs or self._current_form_sid in self.owner_inputs):
            raise ValueError('OpenForm requires an active application client event')
        if any(value is not None for value in (uniqueness, window, navigation)):
            raise ValueError('OpenForm window/uniqueness/navigation options are unsupported')
        entry, values = self._entry(name), _parameters(parameters)
        owned = None
        if len(arguments) in (3, 7):
            from yadinassi.forms.form_results import OwnedFormResult, freeze_result
            sid = self._current_form_sid
            controller = self.sessions.get(sid, (None, None))[0]
            session = None if controller is None else controller.session
            definition = self.definitions[entry]
            if (self.posting_application and not self._main_demo_memory_owner(sid) or session is None or owner is not session.form
                    or not session._busy or session.state != 'open' or session._event_phase is not None
                    or session._completion_active or sid in self.owner_children
                    or self.choice is not None
                    or not definition.name.startswith('CommonForm.')
                    or definition.catalog_schema is not None or definition.document_schema is not None):
                raise ValueError('owned CommonForm requires a live idle-owner client event')
            if len(arguments) == 3:
                owned = OwnedFormResult(sid, None, session._owned_form_enrollment, None,
                                        choice_source=definition.name)
            else:
                _, target = session.interpreter.callback_target(completion)
                if target is not session.interpreter or completion.module is not owner or completion._form_target is None:
                    raise ValueError('completion must target the owning self-form')
                owned = OwnedFormResult(sid, completion, session._owned_form_enrollment, freeze_result(None))
            self.owner_children[sid] = owned
        try:
            self.pending.append((entry, values, owned))
        except BaseException:
            if owned is not None: self.owner_children.pop(owned.owner, None)
            raise

    def _drop_pending_after(self, count):
        while len(self.pending) > count:
            _, _, owned = self.pending.pop()
            if owned is not None:
                owned.finish('opening_failed')
                if self.owner_children.get(owned.owner) is owned:
                    del self.owner_children[owned.owner]

    def _form_exchange(self, sid, request):
        controller, _ = self.sessions[sid]
        queued_before = len(self.pending)
        scope = (nullcontext() if self.application is None else
                 self.application.event_messages(controller.session._record_message))
        previous = self._current_form_sid
        previous_dialog = self.owner_dialogs.get(sid)
        previous_input = self.owner_inputs.get(sid)
        self._current_form_sid = sid
        # FormSession's trusted event entry executes its declared body directly;
        # nested BSL routines then extend this same task-local chain. No VM
        # fields, callback data or authority are copied into another activation.
        origin = (nullcontext() if self.application is None else
                  self.application.input_call(controller.session.interpreter,
                      controller.session.interpreter, True))
        try:
            with scope, origin:
                response = controller.exchange(request)
        except BaseException as exc:
            self._settle_dialog_event(sid, previous_dialog, False)
            self._settle_input_event(sid, previous_input, False)
            self._drop_pending_after(queued_before)
            self._close_requests.pop(sid, None)
            if not isinstance(exc, Exception):
                self._lock()
            raise
        finally:
            self._current_form_sid = previous
        if response['result']['error'] is not None:
            self._drop_pending_after(queued_before)
            self._close_requests.pop(sid, None)
        self._settle_dialog_event(sid, previous_dialog, response['result']['error'] is None)
        self._settle_input_event(sid, previous_input, response['result']['error'] is None)
        return response

    def idle_close(self):
        # Never discard an open form or retry an unknown request because its
        # renderer disappeared. Ordinary BeforeExit can still refuse a clean app.
        if not self.opened or self.sessions or self.uncertain or self.pending:
            return False
        return self.exchange({'jsonrpc':'2.0','id':1,'method':'application.close','params':{}})['result']['state']['kind'] == 'closed'

    def close(self):
        if self.application is not None:
            self.application.close(force=True)

    @staticmethod
    def _validate_choice(choice):
        if choice is None: return
        if type(choice) is not dict: raise ValueError('reference choice dictionary required')
        import re
        _keys(choice, 'ticket control row column title code rows error'+(' navigation' if 'navigation' in choice else ''))
        if (type(choice['ticket']) is not str or not re.fullmatch('[0-9a-f]{32}', choice['ticket'])
                or type(choice['control']) is not str or len(choice['control']) > 128
                or choice['row'] is not None and (type(choice['row']) is not int or not 1 <= choice['row'] <= MAX_WIRE_ROW_ID)
                or choice['column'] is not None and (type(choice['column']) is not str or len(choice['column']) > 128)
                or type(choice['title']) is not str or len(choice['title']) > 1024
                or type(choice['code']) is not str or len(choice['code']) > 64
                or choice['error'] not in (None, 'too_many_matches', 'snapshot_limit')
                or type(choice['rows']) is not list or len(choice['rows']) > 32):
            raise ValueError('invalid bounded reference choice')
        if choice['error'] is not None and choice['rows']:
            raise ValueError('incomplete choice must not expose rows')
        if 'navigation' not in choice:
            if choice['error']=='snapshot_limit': raise ValueError('missing catalog navigation')
        elif choice['navigation'] is None:
            if choice['error']!='snapshot_limit': raise ValueError('missing bounded snapshot')
        else:
            n=choice['navigation'];_keys(n,'page pages total previous next query')
            if (choice['error'] is not None or any(type(n[k]) is not int for k in ('page','pages','total'))
                    or n['total']<0 or n['pages']!=max(1,(n['total']+31)//32)
                    or not 1<=n['page']<=n['pages'] or type(n['query']) is not str or len(n['query'])>128
                    or len(choice['rows'])!=min(32,max(0,n['total']-(n['page']-1)*32))):
                raise ValueError('invalid choice navigation')
            for key,absent in (('previous',n['page']==1),('next',n['page']==n['pages'])):
                if (n[key] is not None if absent else type(n[key]) is not str or re.fullmatch(r'reference-page-[0-9a-f]{32}',n[key]) is None):
                    raise ValueError('invalid choice cursor')
            if n['previous'] is not None and n['previous']==n['next']:raise ValueError('duplicate choice cursor')
        tokens = set()
        for row in choice['rows']:
            _keys(row, 'choice code description')
            if (type(row['choice']) is not str or not re.fullmatch('[0-9a-f]{32}', row['choice'])
                    or row['choice'] in tokens or type(row['code']) is not str or len(row['code']) > 64
                    or type(row['description']) is not str or len(row['description']) > 1024):
                raise ValueError('invalid reference choice row')
            tokens.add(row['choice'])

    def _reference_request(self, params):
        _keys(params, 'session revision action')
        sid = params['session']
        if not self.reference_application or type(sid) is not str or sid not in self.sessions:
            raise ValueError('reference application session required')
        controller, entry = self.sessions[sid]
        if self.choice is not None and self.choice['session'] != sid:
            raise ValueError('finish another form reference selection')
        binding = next((b for b in self.definitions[entry].program.server_bindings
                        if b.name == 'YadinassiReferenceAction'), None)
        if binding is None or type(params['action']) is not dict:
            raise ValueError('reference form action required')
        if not controller._gate.acquire(blocking=False): raise ValueError('form busy')
        session = controller.session
        begun = False; error = None; queued_before = len(self.pending)
        try:
            session._begin(params['revision']); begun = True
            self._reference_changed = None
            self._reference_action = (sid, params['action'])
            scope = (nullcontext() if self.application is None else
                     self.application.event_messages(session._record_message))
            with scope:
                session._request('call', binding)
                changed = self._reference_changed
                if changed is not None:
                    item = session.form.items._values[changed['control'].casefold()]
                    if changed['row'] is not None:
                        # Match ordinary cell dispatch: CurrentData identifies
                        # the changed row, not the previously selected sibling.
                        item._table()._lookup_id(changed['row'])
                        item.current_row = changed['row']
                    if item.action: session._invoke(item.action, 'client', [item])
        except Exception:
            if session.uncertain or self.uncertain:
                self._lock(); error = 'outcome_unknown'
            else:
                error = 'reference_refused'
        finally:
            self._reference_action = None
            if begun:
                session.revision += 1; session._busy = False; session._gate.release()
            controller._gate.release()
        if error is not None:
            # Preserve the known applied value, but discard only opens queued
            # by the failed event, just like the ordinary form dispatch path.
            self._drop_pending_after(queued_before)
        return sid, {'jsonrpc':'2.0','id':1,'result':{
            'protocol':FORM_PROTOCOL, 'state':controller._snapshot(), 'error':error}}, error

    def _posting_command(self, entry, request, controller):
        if type(request) is not dict or request.get('method') != 'form.event': return None
        params = request.get('params', {})
        if params.get('event') != 'command': return None
        definition = self.definitions[entry]
        command = next((item[3] for item in definition.items if item[0] == params.get('control') and item[1] == 'Button'), None)
        if not any(g.form == definition.name and g.command == command for g in self.posting_configuration.commands):
            return None
        item = controller.session.form.items._values.get(params.get('control', '').casefold())
        declared = next(c for c in definition.commands if c[0] == command)
        live = controller.session.form.commands._values.get(command.casefold())
        if item is None or item.command_name != command or live is None or live.action != declared[2]:
            raise ValueError('posting source command binding changed')
        return command

    def _posting_sync(self, sid, action, command=None):
        controller, entry = self.sessions[sid]
        binding = next((b for b in self.definitions[entry].program.server_bindings
            if b.name == 'YadinassiPostingSync'), None)
        if binding is None or controller.session._busy:
            raise ValueError('posting barrier requires completed dispatch')
        self._posting_action = (sid, action, command)
        try:
            controller.session._request('call', binding)
            controller.session.revision += 1
        finally:
            self._posting_action = None

    def _entry(self, name):
        if type(name) is not str or len(name) > 256 or name.casefold() not in self.names:
            raise ValueError('unknown declared form')
        return self.names[name.casefold()]

    def _lock(self):
        self.report = self.report_setup = None
        self.uncertain = True
        self._drop_pending_after(0)
        for sid, record in tuple(self.owner_dialogs.items()):
            if record.state == 'queued':
                self.owner_dialogs.pop(sid, None)
                record.finish('cancelled')
            else:
                record.state = 'uncertain'
        for sid, record in tuple(self.owner_inputs.items()):
            if record.state == 'queued':
                self.owner_inputs.pop(sid, None)
                record.finish('cancelled')
            else:
                record.state = 'uncertain'
        for controller, _ in self.sessions.values():
            controller.session.uncertain = True

    def _call(self, operation, sid='', payload=None):
        if self.uncertain or self.counter >= MAX_COUNTER:
            raise LocalTransportError('unavailable')
        self.counter += 1
        try:
            response = decode_line(self.transport(encode_line({'id': self.counter, 'operation': operation,
                'session': sid, 'payload': {} if payload is None else payload})))
            _keys(response, 'id session result error')
            if (type(response['id']) is not int or response['id'] != self.counter or response['session'] != sid
                    or response['error'] not in (None, 'operation_failed')):
                raise ValueError('mismatched application response')
            if response['error'] is not None:
                # Creation may already have allocated resources. Never retry an
                # uncertain management operation or invent successful cleanup.
                raise ValueError('application operation failed')
            result = response['result']
            if type(result) is not dict:
                raise ValueError('invalid application result')
            if operation == 'hello':
                _keys(result, 'source')
                if result['source'] != self.configuration.source_sha256:
                    raise ValueError('configuration source mismatch')
            elif operation == 'create':
                if 'error' in result:
                    _keys(result, 'error')
                    if result['error'] not in ('capacity', 'form_capacity', 'invalid_record'):
                        raise ValueError('invalid capacity refusal')
                else:
                    _keys(result, 'session entry')
                    new = result['session']
                    if (type(new) is not str or not new.startswith('form-') or not new[5:].isdigit()
                            or len(new) > 12 or new in self.issued or type(result['entry']) is not int
                            or result['entry'] != payload['entry']):
                        raise ValueError('invalid new form identity')
            elif operation in ('catalog','catalogPage','catalogFilter'):
                if 'error' in result:
                    _keys(result, 'error')
                    if result['error'] not in ('catalog_limit', 'catalog_unavailable'):
                        raise ValueError('invalid catalog refusal')
                else:
                    _keys(result, 'entry version rows navigation' if 'navigation' in result else 'entry version rows')
                    if 'navigation' in result:
                        from .record_pages import validate_navigation
                        validate_navigation(result['navigation'],document=self.definitions[result['entry']].document_schema is not None,row_count=len(result['rows']))
                    if (result['entry'] != payload['entry'] or type(result['entry']) is not int
                            or type(result['version']) is not int or result['version'] < 1
                            or result['version'] < self.catalog_versions.get(result['entry'], 0)
                            or type(result['rows']) is not list or len(result['rows']) > 256):
                        raise ValueError('invalid catalog projection')
                    seen = set()
                    document = self.definitions[result['entry']].document_schema
                    for row in result['rows']:
                        _keys(row, ('key number date deletionMark posted' if self.posting_application else 'key number date deletionMark') if document else 'key code description deletionMark')
                        if document is not None and self.posting_application and type(row['posted']) is not bool: raise ValueError('invalid posted state')
                        key = row['key']
                        if (type(key) is not str or not key.startswith('record-') or not key[7:].isascii()
                                or not key[7:].isdigit() or len(key) > 16 or key in seen
                                or type(row['deletionMark']) is not bool):
                            raise ValueError('invalid object record')
                        if document:
                            from datetime import datetime
                            if (type(row['number']) is not str or len(row['number']) > document.number_length
                                    or type(row['date']) is not str or len(row['date']) != 19
                                    or datetime.fromisoformat(row['date']).isoformat(sep=' ') != row['date']):
                                raise ValueError('invalid document record')
                        elif (type(row['code']) is not str or len(row['code']) > 64
                                or type(row['description']) is not str or len(row['description']) > 1024):
                            raise ValueError('invalid catalog record')
                        seen.add(key)
                    self.catalog_versions[result['entry']] = result['version']
            elif operation in ('report', 'reportSetup', 'reportPage'):
                if 'error' in result:
                    _keys(result, 'error')
                    if result['error'] not in ('report_busy','report_unavailable'):
                        raise ValueError('invalid report refusal')
                else:
                    if operation == 'reportSetup':
                        from .report_protocol import validate_setup
                        validate_setup(result, self.posting_configuration, payload['report'])
                    elif operation == 'reportPage':
                        from .report_protocol import validate_next_page
                        validate_next_page(result, self.report, payload, self.posting_configuration)
                    else:
                        _validate_report_projection(result, self.posting_configuration, payload)
            elif operation == 'recorder':
                if 'error' in result:
                    _keys(result, 'error')
                    if result['error'] not in ('invalid_record','capacity'): raise ValueError('invalid recorder refusal')
                else:
                    _keys(result, 'entry record')
                    definition = self.definitions.get(result['entry']) if type(result['entry']) is int else None
                    if (definition is None or definition.document_schema is None or type(result['record']) is not str
                            or not result['record'].startswith('record-') or not result['record'][7:].isdigit()
                            or len(result['record']) > 16): raise ValueError('invalid recorder grant')
            elif operation == 'reportReset':
                if result != {}: raise ValueError('invalid report reset result')
            elif operation == 'posting':
                _keys(result, 'form posting')
                state = result['posting']
                if state is not None:
                    _keys(state, 'state error posted')
                    if (state['state'] not in ('new', 'unchanged', 'saved', 'committed', 'uncertain', 'rejected')
                            or state['error'] not in (None, 'refresh_required', 'outcome_unknown', 'operation_refused')
                            or (state['posted'] is not None if state['state'] in ('uncertain', 'committed')
                                else type(state['posted']) is not bool)):
                        raise ValueError('invalid posting result')
                    self.posting_states[sid] = dict(state, session=sid)
            elif operation == 'reference':
                _keys(result, 'form choice changed uncertain')
                if type(result['uncertain']) is not bool:
                    raise ValueError('invalid reference outcome')
                self._validate_choice(result['choice'])
                changed = result['changed']
                if changed is not None:
                    _keys(changed, 'control row column')
                    if type(changed['control']) is not str or len(changed['control']) > 128 or (changed['row'] is not None and (type(changed['row']) is not int or not 1 <= changed['row'] <= MAX_WIRE_ROW_ID)) or changed['column'] is not None and (type(changed['column']) is not str or len(changed['column']) > 128):
                        raise ValueError('invalid changed reference control')
                self.choice = None if result['choice'] is None else dict(result['choice'], session=sid)
                self._reference_changed = changed
                if result['uncertain']: self._lock()
            elif operation == 'guardClose':
                _keys(result, 'allowed' + (' discard_unknown_catalog' if 'discard_unknown_catalog' in result else ''))
                if (type(result['allowed']) is not bool or 'discard_unknown_catalog' in result
                        and (result['allowed'] is not True or result['discard_unknown_catalog'] is not True)):
                    raise ValueError('invalid close guard response')
            elif operation in ('retire', 'discardPosting') and result != {}:
                raise ValueError('invalid retirement')
            return result
        except BaseException:
            self._lock()
            raise LocalTransportError('unavailable') from None

    def _bind(self, sid, interpreter):
        if self.application is not None:
            self.application.bind_interpreter(interpreter)
            session = interpreter._form_session
            session._owned_form_enrollment = object()
            session._allow_host_sync = True
            session._owned_close = lambda result: self._request_owned_close(sid, result)
            for key in ('showinputvalue', 'показатьвводзначения'):
                if key in interpreter.routines or key in interpreter.server_routines or key in interpreter.variables:
                    raise ValueError('reserved input service alias')
                session.reserved_names.add(key)
            def notify_choice(value):
                self._request_owned_close(sid, value, choice=True)

            for alias, action in (('Close', session.request_close), ('Закрыть', session.request_close),
                                  ('NotifyChoice', notify_choice), ('ОповеститьОВыборе', notify_choice)):
                key = alias.casefold()
                if (key in interpreter.routines or key in interpreter.server_routines
                        or key in interpreter.functions or key in self.application.reserved_form_names):
                    raise ValueError('reserved owned-form service alias')
                interpreter.functions[key] = HostFunction(alias, action, returns_value=False)
                session.reserved_names.add(key)
            return
        def open_form(name, parameters=None):
            controller = self.sessions.get(sid, (None, None))[0]
            # The interpreter is bound before it opens, but the entry is retained
            # before OnOpen. No server or idle host call can enqueue client work.
            if (controller is None or not controller.session._busy or self.uncertain
                    or not interpreter._context_stack or interpreter._context_stack[-1] != 'client'):
                raise ValueError('OpenForm requires an active client form event')
            entry, values = self._entry(name), _parameters(parameters)
            self.pending.append((entry, values, None))
        for alias in ('OpenForm', 'ОткрытьФорму'):
            key = alias.casefold()
            if key in interpreter.routines or key in interpreter.server_routines or key in interpreter.functions:
                raise ValueError('reserved OpenForm alias')
            interpreter.functions[key] = HostFunction(alias, open_form, returns_value=False)
        if self.bind_interpreter is not None:
            self.bind_interpreter(interpreter)

    def _request_owned_close(self, sid, value, *, choice=False):
        from yadinassi.forms.form_results import freeze_result
        owned = self.owned_results.get(sid)
        controller = self.sessions.get(sid, (None, None))[0]
        if (owned is None or owned.state != 'open' or controller is None
                or sid != self._current_form_sid or self._owner_blocked(sid)
                or self.uncertain or self._completion_owner is not None):
            raise ValueError('owned child Close unavailable')
        session = controller.session
        notifying_on_close = choice and session._event_phase == 'onclose'
        if choice and (owned.choice_source is None or not session._busy
                       or (session._event_phase is not None and not notifying_on_close)
                       or session.interpreter.execution_context != 'client'):
            raise ValueError('NotifyChoice requires an active owned CommonForm command or OnClose')
        if notifying_on_close:
            # The close is already underway. Keep an earlier selection and
            # stage the first notification without requesting another close.
            if self._close_requests.get(sid) is None:
                self._close_requests[sid] = freeze_result(value)
            return
        if sid in self._close_requests:
            raise ValueError('owned child Close unavailable')
        self._close_requests[sid] = None if owned.choice_source is not None and not choice else freeze_result(value)

    def _open(self, entry, parameters, record=None, *, owned=None):
        if owned is None and self._owned_only_entry(entry):
            return None, None, 'open_failed'
        result = self._call('create', payload={'entry': entry,
            'parameters': {key: _encode_scalar(value) for key, value in parameters.items()}, 'record': record})
        if result.get('error'):
            return None, None, result['error']
        sid = result['session']; self.issued.add(sid)
        definition = self.definitions[entry]
        controller = None
        queued_before = len(self.pending)
        try:
            def exchange(raw):
                if self._posting_action is not None:
                    owner, action, command = self._posting_action
                    if owner != sid: raise ValueError('posting action owner mismatch')
                    self._posting_action = None
                    result = self._call('posting', sid, {'action': action, 'command': command,
                        'form': decode_line(raw)})
                    return encode_line(result['form'])
                if self._reference_action is not None:
                    owner, action = self._reference_action
                    if owner != sid: raise ValueError('reference action owner mismatch')
                    self._reference_action = None
                    result = self._call('reference', sid, {'action': action, 'form': decode_line(raw)})
                    return encode_line(result['form'])
                return encode_line(self._call('form', sid, decode_line(raw)))
            reference_scope = None
            if definition.reference_targets or definition.enum_targets:
                from yadinassi.forms.form_references import FormReferenceScope, FormEnumTarget
                reference_scope = FormReferenceScope(targets={**{i: n for i, _, n in definition.reference_targets},
                    **{i:FormEnumTarget(n) for i,_,n in definition.enum_targets}})
            controller = FormController(definition.client_package(), exchange, parameters=parameters, reference_scope=reference_scope,
                bind_interpreter=lambda vm: self._bind(sid, vm),
                interpreter_factory=None if self.application is None else self.application.form_interpreter_factory,
                reuse_tables=bool(definition.tables) and not definition.posting_application and reference_scope is None)
            if definition.posting_application:
                controller.session.form._host_readonly = frozenset((dict(definition.object_fields)["Posted"].casefold(),))
            self.sessions[sid] = (controller, entry)
            if owned is not None:
                owned.child = sid
                self.owned_results[sid] = owned
            if definition.program.nocontext_bindings:
                port = InvocationPort(lambda raw: encode_line(self._call('invoke', sid, decode_line(raw))))
                for binding in definition.program.nocontext_bindings:
                    controller.session.bind_nocontext(port, binding)
            form = self._form_exchange(sid, {'jsonrpc': '2.0', 'id': 1, 'method': 'form.hello',
                                        'params': {'protocol': FORM_PROTOCOL}})
            if controller.session.uncertain:
                self._lock()
            if form['result']['error'] or controller.session.closed:
                raise ValueError('form opening refused')
            if owned is not None: owned.state = 'open'
            self.active = sid
            return sid, form, None
        except Exception:
            self._drop_pending_after(queued_before)
            if controller is not None and controller.session.uncertain:
                self._lock()
            if not self.uncertain:
                self._call('retire', sid)
                self.sessions.pop(sid, None)
                if controller is not None:
                    controller.session.interpreter.close()
                if owned is not None:
                    owned.finish('opening_failed')
                    self.owner_children.pop(owned.owner, None)
            elif owned is not None:
                owned.state = 'uncertain'
            return None, None, 'open_failed'

    def _drain(self):
        error = None
        # Capacity bounds even OnOpen -> OpenForm recursion. Each admission has
        # a fresh identity and completed lifecycle before another form opens.
        while self.pending and not self.uncertain:
            entry, values, owned = self.pending.popleft()
            if owned is not None:
                parent = self.sessions.get(owned.owner, (None, None))[0]
                if (parent is None or parent.session.closed
                        or parent.session._owned_form_enrollment is not owned.enrollment):
                    owned.finish('owner_retired')
                    self.owner_children.pop(owned.owner, None)
                    error = 'retired_session'
                    continue
            try:
                _, _, failed = self._open(entry, values, owned=owned)
            except BaseException:
                if owned is not None:
                    owned.state = 'uncertain'
                    if owned.child is None:
                        self.owner_children.pop(owned.owner, None)
                raise
            if failed:
                if owned is not None and not self.uncertain:
                    owned.finish('opening_failed')
                    self.owner_children.pop(owned.owner, None)
                error = failed
        return error

    def _retire_completed_form(self, sid, *, discard_posting=False):
        """Retirement acknowledgement precedes every completion. Never retry."""
        controller, _ = self.sessions[sid]
        owned = self.owned_results.get(sid)
        self._call('discardPosting' if discard_posting else 'retire', sid)
        del self.sessions[sid]
        self.posting_states.pop(sid, None)
        if self.active == sid:
            self.active = owned.owner if owned is not None and owned.owner in self.sessions else next(reversed(self.sessions), None)
        if owned is not None and owned.state == 'open':
            owned.state = 'retired'
        try:
            controller.session.interpreter.close()
        except BaseException:
            if owned is not None: owned.state = 'uncertain'
            if owned is not None: self.owner_children.pop(owned.owner, None)
            self._lock()
            raise
        return owned

    def _deliver_completed_form(self, owned, updates, *, dialog=False, typed=False):
        if owned is None or owned.state != 'retired' or self.uncertain:
            return None
        parent = self.sessions.get(owned.owner, (None, None))[0]
        owners = self.owner_inputs if typed else self.owner_dialogs if dialog else self.owner_children
        if (parent is None or parent.session.closed
                or parent.session._owned_form_enrollment is not owned.enrollment
                or (dialog or typed) and parent.session.interpreter._family_owner._family_generation != owned.generation):
            owned.finish('owner_retired')
            owners.pop(owned.owner, None)
            return 'retired_session'
        from yadinassi.forms.form_results import result_value
        session = parent.session
        choice_source = None if dialog or typed else owned.choice_source
        if choice_source is not None and (owned.result is None or 'choiceprocessing' not in session.form.actions):
            self.owner_children.pop(owned.owner, None)
            owned.finish('delivered')
            return None
        # Reserve delivery before any fallible work. Even a partial callback or
        # allocation failure is terminal, never an invitation to replay.
        owned.state = 'delivering'
        self._completion_owner = owned.owner
        previous = self._current_form_sid
        self._current_form_sid = owned.owner
        failed = False
        try:
            value = owned.result if dialog or typed else result_value(owned.result)
            with self.application.event_messages(session._record_message):
                session.synchronize_owned()
                try:
                    if choice_source is not None:
                        session.dispatch_choice(value, choice_source)
                    else:
                        session.dispatch_completion(owned.callback, value, revision=session.revision,
                            result_argument=not dialog or owned.kind == 'question')
                except Exception:
                    failed = True
                if not session.uncertain:
                    # Pure replica admission, no BSL handler or implicit Write.
                    # Preserve local partial effects even when completion failed.
                    session.synchronize_owned()
            owned.state = 'uncertain' if session.uncertain or self.uncertain else 'failed' if failed else 'delivered'
        except BaseException as exc:
            if session.uncertain or not isinstance(exc, Exception):
                self._lock()
            owned.state = 'uncertain' if self.uncertain else 'failed'
            failed = True
            raise
        finally:
            self._completion_owner = None
            self._current_form_sid = previous
            if not (dialog or typed) or owned.state != 'uncertain':
                owners.pop(owned.owner, None)
            if owned.state in ('failed', 'delivered'):
                owned.finish(owned.state)
        if session.uncertain:
            self._lock()
        reply = self._form_exchange(owned.owner, {'jsonrpc':'2.0','id':1,'method':'form.snapshot','params':{}})
        if self.uncertain:
            reply['result']['error'] = 'outcome_unknown'
        elif failed:
            reply['result']['error'] = 'event_failed'
        updates.append({'session': owned.owner, 'form': reply})
        return 'outcome_unknown' if self.uncertain else 'completion_failed' if failed else None

    def _answer_dialog(self, params, updates):
        _keys(params, 'session ticket answer')
        sid, ticket, answer = params['session'], params['ticket'], params['answer']
        if (not self._dialog_capability or type(sid) is not str or type(ticket) is not str
                or len(ticket) != 32 or type(answer) is not str or len(answer) > 16):
            raise ValueError('invalid negotiated dialog answer')
        record = self.dialogs.get(ticket)
        error = None
        if record is None or record.owner != sid:
            error = 'dialog_refused'
        elif record.state != 'open':
            error = 'dialog_retired'
        elif answer not in record.choices:
            error = 'dialog_refused'
        elif (sid not in self.sessions or self.owner_dialogs.get(sid) is not record
                or self.sessions[sid][0].session._owned_form_enrollment is not record.enrollment
                or self.application.interpreter._family_generation != record.generation):
            record.finish('owner_retired')
            if self.owner_dialogs.get(sid) is record: self.owner_dialogs.pop(sid, None)
            error = 'retired_session'
        else:
            # Reserve this exact ticket before dispatch. The enum is a local
            # immutable value, never a browser-selected callback or BSL object.
            record.result = DialogReturnCode(answer) if record.kind == 'question' else None
            record.state = 'retired'
            try:
                error = self._deliver_completed_form(record, updates, dialog=True)
            except Exception:
                error = 'outcome_unknown' if self.uncertain else 'completion_failed'
            if not self.uncertain and self.catalog is not None:
                projection = self._call('catalog', payload={'entry': self.catalog['entry']})
                projection_error = projection.get('error')
                self.catalog = None if projection_error else projection
                error = error or projection_error
        form = None
        if sid in self.sessions:
            form = self._form_exchange(sid, {
                'jsonrpc':'2.0','id':1,'method':'form.snapshot','params':{}})
            if error == 'completion_failed': form['result']['error'] = 'event_failed'
            elif self.uncertain: form['result']['error'] = 'outcome_unknown'
        return sid, form, error

    def _answer_input(self, params, updates):
        action = params.get('action')
        if type(action) is not str or action not in ('accept', 'choose', 'cancel'):
            raise ValueError('invalid input action')
        _keys(params, 'session ticket action' + (' value' if action == 'accept' else ' choice' if action == 'choose' else ''))
        sid, ticket = params['session'], params['ticket']
        if (not self._input_capability or type(sid) is not str or type(ticket) is not str
                or len(ticket) != 32):
            raise ValueError('invalid negotiated input answer')
        record = self.inputs.get(ticket)
        error = None
        if record is None or record.owner != sid:
            error = 'input_refused'
        elif record.state != 'open':
            error = 'input_retired'
        elif (sid not in self.sessions or self.owner_inputs.get(sid) is not record
                or self.sessions[sid][0].session._owned_form_enrollment is not record.enrollment
                or self.application.interpreter._family_generation != record.generation):
            record.finish('owner_retired')
            if self.owner_inputs.get(sid) is record: self.owner_inputs.pop(sid, None)
            error = 'retired_session'
        elif action != 'cancel' and (action == 'accept') != (record.kind == 'input'):
            error = 'input_refused'
        else:
            try:
                if action == 'cancel':
                    value = None
                    if record.selection is not None: record.selection.cancel()
                elif action == 'accept':
                    value = record.spec.decode(params['value'])
                else:
                    value = record.selection.take(params['choice'])
                record.result = value
                record.state = 'retired'
            except (TypeError, ValueError):
                if record.selection is not None and record.selection.state == 'stale':
                    record.finish('stale')
                    self.owner_inputs.pop(sid, None)
                    error = 'input_stale'
                else:
                    error = 'input_refused'
            except BaseException:
                record.state = 'uncertain'
                self._lock()
                raise
            if error is None:
                try:
                    error = self._deliver_completed_form(record, updates, typed=True)
                except Exception:
                    error = 'outcome_unknown' if self.uncertain else 'completion_failed'
                if not self.uncertain and self.catalog is not None:
                    projection = self._call('catalog', payload={'entry': self.catalog['entry']})
                    projection_error = projection.get('error')
                    self.catalog = None if projection_error else projection
                    error = error or projection_error
        form = None
        if sid in self.sessions:
            form = self._form_exchange(sid, {
                'jsonrpc':'2.0','id':1,'method':'form.snapshot','params':{}})
            if error == 'completion_failed': form['result']['error'] = 'event_failed'
            elif self.uncertain: form['result']['error'] = 'outcome_unknown'
        return sid, form, error

    def _finish_owned_close(self, sid, form):
        controller = self.sessions[sid][0]
        if sid not in self._close_requests:
            return form, None
        try:
            if form['result']['error'] is not None or controller.session.uncertain:
                return form, None
            if not controller.session.closed:
                if self._owner_blocked(sid):
                    return form, self._owner_block_error(sid)
                if not self._call('guardClose', sid)['allowed']:
                    return form, 'save_recovery_required'
                form = self._form_exchange(sid, {'jsonrpc':'2.0','id':form['id'],
                    'method':'form.event','params':{'event':'close','revision':controller.session.revision}})
            if form['result']['error'] is None and controller.session.closed and not controller.session.uncertain:
                self.owned_results[sid].result = self._close_requests.get(sid)
            return form, None
        finally:
            self._close_requests.pop(sid, None)

    def _state(self):
        from .report_protocol import declarations, has_statements
        return {'kind': 'closed' if self.closed else 'application', 'title': self.configuration.title,
                'entries': [{'id': entry, 'title': definition.title,
                             'kind': ('owned-form' if self._owned_only_entry(entry) else 'posting-document' if definition.posting_application else 'document-object' if definition.document_schema is not None else
                                      'form' if definition.catalog_schema is None else 'catalog-object')} for entry, definition in self.definitions.items()],
                'sessions': [{'id': sid, 'entry': entry, 'title': controller.session.form.title or self.definitions[entry].title,
                              **({'owner': self.owned_results[sid].owner if sid in self.owned_results else None,
                                  'blocked': self._owner_blocked(sid)}
                                 if self.application is not None else {})}
                             for sid, (controller, entry) in self.sessions.items()],
                'active': self.active, 'uncertain': self.uncertain, 'catalog': self.catalog,
                **({'choice': self.choice} if self.reference_application else {}),
                **({'posting': list(self.posting_states.values())} if self.posting_application else {}),
                **({'reports':declarations(self.posting_configuration), 'report':self.report,
                    **({'reportSetup':self.report_setup} if has_statements(self.posting_configuration) else {})}
                   if self.inventory_application else {}),
                'lifecycle': 'forms' if self.application is None else self.application.state,
                'messages': list(self.application_messages),
                'exitWarning': '' if self.application is None else self.application.last_exit_warning}

    def exchange(self, request):
        if not self.gate.acquire(blocking=False):
            raise LocalTransportError('busy')
        self._dispatch_active = True
        try:
            _keys(request, 'jsonrpc id method params')
            if (request['jsonrpc'] != '2.0' or type(request['id']) is not int
                    or not 1 <= request['id'] <= MAX_COUNTER or type(request['params']) is not dict):
                raise ValueError('invalid renderer request')
            method, params = request['method'], request['params']
            if self.inventory_application and method not in ('application.hello','application.snapshot','application.report','application.reportSetup','application.reportPage','application.openRecorder'):
                if method != 'application.catalog' or self.report is not None and 'page' in self.report:
                    self.report = None
                self.report_setup = None
            error = None; sid = None; form = None; discard_catalog = False
            updates = []; retained_before = set(self.sessions)
            if self.closed:
                error = 'closed'
            elif self.uncertain:
                error = 'outcome_unknown'
            elif method == 'application.hello':
                requested_dialogs = params.get('dialogCapability') == DIALOG_CAPABILITY
                requested_input = params.get('inputCapability') == INPUT_CAPABILITY
                expected = {'protocol': PROTOCOL, **({'dialogCapability': DIALOG_CAPABILITY} if requested_dialogs else {}),
                            **({'inputCapability': INPUT_CAPABILITY} if requested_input else {})}
                if params != expected:
                    raise ValueError('invalid application handshake')
                if self.opened and requested_dialogs != self._dialog_capability:
                    raise ValueError('dialog negotiation is immutable')
                if self.opened and requested_input != self._input_capability:
                    raise ValueError('input negotiation is immutable')
                if not self.opened:
                    self._dialog_capability = requested_dialogs
                    self._input_capability = requested_input
                    self.opened = True
                    self._call('hello', payload={'source': self.configuration.source_sha256})
                    if self.application is not None:
                        self.application_messages.clear()
                        try:
                            with self.application.event_messages(self._application_message):
                                started = self.application.start()
                            if not started:
                                self._drop_pending_after(0)
                                self._call('applicationStop')
                                self.closed = True
                                error = 'startup_cancelled'
                        except Exception:
                            self._drop_pending_after(0); self._lock(); error = 'startup_failed'
                    if self.initial_entry is not None and not self.closed and not self.uncertain:
                        sid, form, error = self._open(self.initial_entry, {})
            elif not self.opened:
                raise ValueError('application handshake required')
            elif method in ('application.report', 'application.reportSetup', 'application.reportPage'):
                if not self.inventory_application:
                    raise ValueError('inventory report grant required')
                if (self.choice is not None or any(p['state'] in ('uncertain','committed') for p in self.posting_states.values())
                        or any(r.state in ('open','uncertain') for r in (*self.owner_dialogs.values(), *self.owner_inputs.values()))):
                    error = 'report_busy'; self.report = None
                elif (method == 'application.reportPage' and
                      (self.report is None or 'page' not in self.report or
                       params.get('snapshot') != self.report['page']['snapshot'] or
                       params.get('cursor') not in (self.report['page']['cursor'], self.report['page']['previous'], self.report['page']['next']) or
                       params.get('cursor') is None)):
                    error = 'report_unavailable'
                elif (method == 'application.reportSetup' and params.get('action') != 'open' and
                      (self.report_setup is None or params.get('ticket') != self.report_setup['ticket'] or
                       params.get('report') != self.report_setup['report'])):
                    error = 'report_unavailable'
                elif (method == 'application.report' and 'setup' in params and
                      (self.report_setup is None or params['setup'] != self.report_setup['ticket'] or
                       params.get('report') != self.report_setup['report'])):
                    error = 'report_unavailable'; self.report = None
                else:
                    operation = method.removeprefix('application.')
                    projected = self._call(operation, payload=params)
                    error = projected.get('error')
                    if operation == 'reportSetup':
                        self.report_setup = None if error else projected
                        self.report = None
                    else:
                        self.report = None if error else projected
                        if operation == 'report' and (error or 'page' not in projected): self.report_setup = None
            elif method in ('application.catalogPage','application.catalogFilter'):
                _keys(params,'entry snapshot cursor' if method.endswith('catalogPage') else
                      'entry snapshot query order' + (' filters' if type(params) is dict and 'filters' in params else ''))
                if 'filters' in params and type(params['filters']) is not dict:
                    raise ValueError('invalid record filters')
                if self.catalog is None or params['entry']!=self.catalog['entry'] or params['snapshot']!=self.catalog['navigation']['snapshot']:
                    error='catalog_unavailable'
                else:
                    projected=self._call(method.removeprefix('application.'),payload=params)
                    error=projected.get('error')
                    if not error:self.catalog=projected
            elif method == 'application.catalog':
                _keys(params, 'entry')
                entry = params['entry']
                if type(entry) is not int or entry not in self.definitions or (self.definitions[entry].catalog_schema is None and self.definitions[entry].document_schema is None):
                    raise ValueError('unknown record entry')
                projected = self._call('catalog', payload={'entry': entry})
                error = projected.get('error')
                self.catalog = None if error else projected
            elif method == 'application.openRecorder':
                _keys(params, 'recorder request')
                link, token = params['recorder'], params['request']
                if (not self.main_demo_application or type(link) is not str or type(token) is not str
                        or not 1 <= len(token) <= 64 or not token.isascii()):
                    raise ValueError('invalid recorder intent')
                intent = ('recorder', link)
                if token in self.operations:
                    previous, sid, error = self.operations[token]
                    if previous != intent: raise ValueError('open intent reused')
                    if sid is not None and sid not in self.sessions: sid, error = None, 'retired_session'
                elif (self.choice is not None or any(p['state'] in ('uncertain','committed') for p in self.posting_states.values())
                      or any(r.state in ('open','uncertain') for r in (*self.owner_dialogs.values(), *self.owner_inputs.values()))):
                    error = 'report_busy'
                elif (self.report is None or self.report.get('view') != 'Movements'
                      or not any(cell.get('recorder') == link for row in self.report['rows'] for cell in row)):
                    error = 'invalid_record'
                else:
                    grant = self._call('recorder', payload={'recorder':link})
                    error = grant.get('error')
                    if error is None:
                        self.catalog = None  # Broker replaces the previous list's record grants.
                        sid, form, error = self._open(grant['entry'], {}, grant['record'])
                    self.operations[token] = (intent, sid, error)
                    self.report = None; self.report_setup = None
            elif method in ('application.open', 'application.openRecord'):
                _keys(params, 'entry request record' if method.endswith('openRecord') else 'entry request')
                entry, token = params['entry'], params['request']
                if (type(entry) is not int or entry not in self.definitions or type(token) is not str
                        or not 1 <= len(token) <= 64 or not token.isascii()):
                    raise ValueError('invalid form open intent')
                record = params.get('record')
                if method.endswith('openRecord') and (
                        type(record) is not str or self.catalog is None or self.catalog['entry'] != entry
                        or not any(row['key'] == record for row in self.catalog['rows'])):
                    raise ValueError('record is not in the selected catalog projection')
                intent = (entry, record)
                if token in self.operations:
                    previous, sid, error = self.operations[token]
                    if previous != intent:
                        raise ValueError('open intent reused')
                    if sid is not None and sid not in self.sessions:
                        sid, error = None, 'retired_session'
                else:
                    sid, form, error = self._open(entry, {}, record)
                    self.operations[token] = (intent, sid, error)
            elif method == 'application.reference':
                if self._owner_blocked(params.get('session')):
                    _keys(params, 'session revision action')
                    sid = params['session']
                    error = self._owner_block_error(sid)
                    form = self._form_exchange(sid, {
                        'jsonrpc':'2.0','id':1,'method':'form.snapshot','params':{}})
                    form['result']['error'] = 'busy'
                else:
                    sid, form, error = self._reference_request(params)
                # OnChange may synchronously persist an object even if a later
                # callback statement fails. Reconcile, never replay that write.
                if not self.uncertain and self.catalog is not None:
                    projection = self._call('catalog', payload={'entry': self.catalog['entry']})
                    projection_error = projection.get('error')
                    self.catalog = None if projection_error else projection
                    error = error or projection_error
            elif method == 'application.form':
                _keys(params, 'session request')
                sid = params['session']
                if type(sid) is not str or sid not in self.sessions:
                    error = 'retired_session'
                else:
                    controller, entry = self.sessions[sid]
                    nested_request = params['request']
                    # A validated snapshot only projects retained form memory. Do
                    # not recapture a saved-list page (and rotate its grants) for
                    # this read. Hello, close/completion and every event remain
                    # conservative: handlers may Write before a later failure.
                    snapshot_revision = controller.session.revision
                    readonly_snapshot = (type(nested_request) is dict
                        and nested_request.get('method') == 'form.snapshot'
                        and type(nested_request.get('params')) is dict
                        and nested_request['params'] == {} and controller._opened
                        and not controller.session.closed and not controller.session.uncertain
                        and not self.pending and sid not in self._close_requests)
                    owner_blocked = self._owner_blocked(sid) and (
                        type(nested_request) is not dict or nested_request.get('method') not in ('form.hello', 'form.snapshot'))
                    if (self.choice is not None and self.choice['session'] == sid
                            and (type(nested_request) is not dict or nested_request.get('method') not in ('form.hello', 'form.snapshot'))):
                        raise ValueError('finish reference selection first')
                    closing = (type(nested_request) is dict and nested_request.get('method') == 'form.event'
                               and type(nested_request.get('params')) is dict and nested_request['params'].get('event') == 'close')
                    posting = self.posting_states.get(sid)
                    posting_blocked = (posting is not None and posting['state'] in ('uncertain', 'committed')
                                       and not readonly_snapshot)
                    if (not posting_blocked and closing and self.definitions[entry].posting_application
                            and nested_request['params'].get('revision') == controller.session.revision):
                        self._posting_sync(sid, 'sync')
                        nested_request = dict(nested_request, params=dict(nested_request['params'], revision=controller.session.revision))
                    guard = None
                    pending_tasks = closing and self.application is not None and self.application.interpreter.pending_promises
                    if (closing and not posting_blocked and not owner_blocked and not pending_tasks
                            and (self.definitions[entry].catalog_schema is not None
                                 or self.definitions[entry].document_schema is not None or self.application is not None)):
                        guard = self._call('guardClose', sid)
                    discard_catalog = (guard is not None and guard.get('discard_unknown_catalog') is True
                            and self.owned_results.get(sid) is None
                            and set(nested_request) == {'jsonrpc', 'id', 'method', 'params'}
                            and nested_request['jsonrpc'] == '2.0'
                            and type(nested_request['id']) is int and 1 <= nested_request['id'] <= MAX_COUNTER
                            and set(nested_request['params']) == {'event', 'revision'}
                            and type(nested_request['params']['revision']) is int
                            and nested_request['params']['revision'] == controller.session.revision)
                    blocked = (posting_blocked or owner_blocked or pending_tasks
                               or guard is not None and (not guard['allowed']
                                   or guard.get('discard_unknown_catalog') and not discard_catalog))
                    if blocked:
                        error = self._owner_block_error(sid) if owner_blocked else 'save_recovery_required'
                        form = self._form_exchange(sid, {'jsonrpc': '2.0', 'id': nested_request['id'],
                            'method': 'form.snapshot', 'params': {}})
                        form['result']['error'] = 'busy'
                    elif discard_catalog:
                        # An explicit Close retires only this uncertain draft;
                        # the replica dispose packet carries no delta or handler.
                        controller.session.dispose()
                        form = controller.exchange({'jsonrpc': '2.0', 'id': nested_request['id'],
                                                    'method': 'form.snapshot', 'params': {}})
                        error = 'outcome_unknown'
                    else:
                        form = self._form_exchange(sid, nested_request)
                        form, close_error = self._finish_owned_close(sid, form)
                        error = error or close_error
                        if self.definitions[entry].posting_application and form['result']['error'] is None:
                            command = self._posting_command(entry, nested_request, controller)
                            if command is not None:
                                self._posting_sync(sid, 'execute', command)
                                form = self._form_exchange(sid, {'jsonrpc': '2.0', 'id': nested_request['id'],
                                    'method': 'form.snapshot', 'params': {}})
                    readonly_snapshot = (readonly_snapshot and not blocked and error is None
                        and form['result']['error'] is None and not controller.session.closed
                        and controller.session.revision == snapshot_revision
                        and not self.pending and sid not in self._close_requests)
                    if controller.session.uncertain:
                        self._lock()
                    elif self.catalog is not None and not readonly_snapshot:
                        projection = self._call('catalog', payload={'entry': self.catalog['entry']})
                        projection_error = projection.get('error')
                        self.catalog = None if projection_error else projection
                        error = error or projection_error
                    if not controller.session.uncertain and controller.session.closed:
                        owned = self._retire_completed_form(sid)
                        try:
                            completion_error = self._deliver_completed_form(owned, updates)
                            error = error or completion_error
                        except Exception:
                            error = 'outcome_unknown' if self.uncertain else 'completion_failed'
                            if owned is not None and owned.owner in self.sessions:
                                parent = self.sessions[owned.owner][0]
                                reply = self._form_exchange(owned.owner, {'jsonrpc':'2.0','id':1,'method':'form.snapshot','params':{}})
                                reply['result']['error'] = 'outcome_unknown' if parent.session.uncertain else 'event_failed'
                                updates.append({'session': owned.owner, 'form': reply})
                        if owned is not None and not self.uncertain and self.catalog is not None:
                            # A completion may explicitly Write before a later
                            # failure. Refresh lists, never repeat that handler.
                            projection = self._call('catalog', payload={'entry': self.catalog['entry']})
                            projection_error = projection.get('error')
                            self.catalog = None if projection_error else projection
                            error = error or projection_error
            elif method == 'application.answerDialog':
                sid, form, error = self._answer_dialog(params, updates)
            elif method == 'application.answerInput':
                sid, form, error = self._answer_input(params, updates)
            elif method in ('application.refreshPosting', 'application.discardPosting'):
                _keys(params, 'session')
                sid = params['session']
                if (not self.posting_application or type(sid) is not str or sid not in self.sessions
                        or self._owner_blocked(sid) or self.choice is not None):
                    raise ValueError('posting session required')
                state = self.posting_states.get(sid)
                if method == 'application.refreshPosting':
                    if state is None or state['state'] != 'committed':
                        raise ValueError('known commit awaiting refresh required')
                    self._posting_sync(sid, 'refresh')
                    form = self._form_exchange(sid, {'jsonrpc': '2.0', 'id': 1, 'method': 'form.snapshot', 'params': {}})
                else:
                    if state is None or state['state'] != 'uncertain' or self.owned_results.get(sid) is not None:
                        raise ValueError('unknown posting draft required')
                    self._retire_completed_form(sid, discard_posting=True)
                if self.catalog is not None:
                    projection = self._call('catalog', payload={'entry': self.catalog['entry']})
                    error = projection.get('error'); self.catalog = None if error else projection
            elif method == 'application.snapshot':
                if params:
                    raise ValueError('invalid snapshot request')
            elif method == 'application.close':
                if params:
                    raise ValueError('invalid shutdown request')
                if self.sessions:
                    error = 'forms_open'
                else:
                    if self.application is not None:
                        self.application_messages.clear()
                        with self.application.event_messages(self._application_message):
                            accepted = self.application.close()
                        if accepted:
                            if self._call('applicationStop') != {'closed': True}:
                                raise ValueError('server application did not stop')
                            self.closed = True
                        else:
                            error = 'exit_cancelled'
                    else:
                        self.closed = True
            else:
                raise ValueError('unknown application method')
            queued_error = (None if discard_catalog or method in ('application.refreshPosting', 'application.discardPosting')
                            else self._drain())
            final_updates = []
            for update in updates:
                owner = update['session']
                if owner in self.sessions and owner in retained_before:
                    if owner == sid:
                        form = update['form']
                    else:
                        final_updates.append(update)
            result = {'protocol': PROTOCOL, 'state': self._state(), 'error': error or queued_error,
                      'session': sid, 'form': form,
                      **({'updates': final_updates} if self.application is not None else {}),
                      **({'dialogCapability': DIALOG_CAPABILITY,
                          'dialogs': [record.public() for record in self.owner_dialogs.values()
                                      if record.state in ('open', 'uncertain')]}
                         if self._dialog_capability else {}),
                      **({'inputCapability': INPUT_CAPABILITY,
                          'inputs': [record.public() for record in self.owner_inputs.values()
                                     if record.state in ('open', 'uncertain')]}
                         if self._input_capability else {})}
            response = {'jsonrpc': '2.0', 'id': request['id'], 'result': result}
            try:
                encode_line(response)
            except Exception as failure:
                # A readonly report can fit in isolation but overflow beside a
                # retained large catalog. Refuse that whole projection, never
                # truncate it or lock otherwise sound editing sessions.
                if (self.inventory_application and (self.report is not None or self.report_setup is not None)
                        and type(failure) is UIError and failure.code == 'message_limit'):
                    self.report = None
                    result['state']['report'] = None
                    if self.report_setup is not None:
                        self.report_setup = None
                        result['state']['reportSetup'] = None
                        self._call('reportReset')
                    result['error'] = result['error'] or 'report_unavailable'
                    try:
                        encode_line(response)
                    except Exception:
                        self._lock()
                        raise LocalTransportError('unavailable') from None
                else:
                    self._lock()
                    raise LocalTransportError('unavailable') from None
            return response
        finally:
            self._dispatch_active = False
            self.gate.release()


class ConfigurationHandler(_Handler):
    asset_directory = 'configuration'
    methods = ('application.hello', 'application.snapshot', 'application.open',
               'application.form', 'application.close', 'application.catalog', 'application.openRecord', 'application.openRecorder', 'application.reference',
               'application.refreshPosting', 'application.discardPosting', 'application.answerDialog', 'application.answerInput', 'application.report',
               'application.reportSetup', 'application.reportPage', 'application.catalogPage', 'application.catalogFilter')


from yadinassi.execution.execution_policy import backend_entrypoint, UI_BACKENDS


@backend_entrypoint
def main(argv=None):
    parser = argparse.ArgumentParser(description='Run trusted configuration-declared managed forms.')
    parser.add_argument('configuration', metavar='CONFIGURATION_DIRECTORY')
    parser.add_argument('--form', help='Declared form name to open initially')
    parser.add_argument('--f', help='Existing SQLite database, server process only')
    parser.add_argument('--open-browser', action='store_true')
    parser.add_argument('--catalog-objects', action='store_true', help='Explicit scalar catalog object forms profile')
    parser.add_argument('--document-objects', action='store_true', help='Explicit non-posting document Object forms with bounded sections')
    parser.add_argument('--main-demo-application', action='store_true', help='Explicit main demo document and report surface')
    parser.add_argument('--inventory-enum-application', action='store_true', help='Explicit inventory enum forms profile')
    parser.add_argument('--inventory-application', action='store_true', help='Explicit inventory catalog/document forms and stock reports profile')
    parser.add_argument('--posting-application', action='store_true', help='Explicit host posting command extension')
    parser.add_argument('--reference-application', action='store_true', help='Explicit typed catalog-reference application profile')
    parser.add_argument('--business-application', action='store_true', help='Explicit mixed catalog/document application profile')
    parser.add_argument('--application-host', action='store_true', help='Explicit application/CommonModules and declared forms profile')
    parser.add_argument('--browser-session', action='store_true', help='Single writer attachment, reconnect and safe idle lifetime')
    parser.add_argument('--runtime', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--launch-binding', help=argparse.SUPPRESS)
    parser.add_argument('--execution-backend', choices=UI_BACKENDS, help='Explicit runtime backend; strict mode never falls back')
    args = parser.parse_args(argv)
    if sum((args.catalog_objects, args.application_host, args.document_objects, args.business_application, args.reference_application, args.posting_application, args.inventory_application, args.inventory_enum_application, args.main_demo_application)) > 1:
        parser.error('choose one explicit configuration source profile')
    if (args.document_objects or args.business_application or args.reference_application or args.posting_application or args.inventory_application or args.inventory_enum_application or args.main_demo_application) and args.f is None:
        parser.error('document applications require --f with an existing explicitly created database')
    if args.runtime:
        return serve_runtime(args.configuration, args.f, catalog_objects=args.catalog_objects, application_host=args.application_host, document_objects=args.document_objects, business_application=args.business_application, reference_application=args.reference_application, posting_application=args.posting_application, inventory_application=args.inventory_application, inventory_enum_application=args.inventory_enum_application, main_demo_application=args.main_demo_application, launch_binding=args.launch_binding)
    process = server = controller = None
    try:
        configuration = load_application(args.configuration, catalog_objects=args.catalog_objects, application_host=args.application_host, document_objects=args.document_objects, business_application=args.business_application, reference_application=args.reference_application, posting_application=args.posting_application, inventory_application=args.inventory_application, inventory_enum_application=args.inventory_enum_application, main_demo_application=args.main_demo_application)
        if args.launch_binding is not None:
            from .database_launch import verify_binding, configuration_route
            from yadinassi.db.sqlite.sqlite_catalog import SQLiteCatalogBackend
            backend = SQLiteCatalogBackend(args.f, read_only=True)
            try:
                route = configuration_route(catalog_objects=args.catalog_objects, application_host=args.application_host,
                    document_objects=args.document_objects, business_application=args.business_application,
                    reference_application=args.reference_application, posting_application=args.posting_application, inventory_application=args.inventory_application, inventory_enum_application=args.inventory_enum_application, main_demo_application=args.main_demo_application)
                verify_binding(backend, args.launch_binding, dict(configuration.source_files), route=route)
            finally: backend.close()
        process = ConfigurationProcess(args.configuration, args.f, launch_binding=args.launch_binding, catalog_objects=args.catalog_objects, application_host=args.application_host, document_objects=args.document_objects, business_application=args.business_application, reference_application=args.reference_application, posting_application=args.posting_application, inventory_application=args.inventory_application, inventory_enum_application=args.inventory_enum_application, main_demo_application=args.main_demo_application)
        controller = ConfigurationController(configuration, process.exchange, initial_form=args.form, application_host=args.application_host, business_application=args.business_application, reference_application=args.reference_application, posting_application=args.posting_application, inventory_application=args.inventory_application, inventory_enum_application=args.inventory_enum_application, main_demo_application=args.main_demo_application)
        server = LocalUIServer(controller, handler=ConfigurationHandler,
            browser_session=args.browser_session or args.application_host or args.document_objects or args.business_application or args.reference_application or args.posting_application or args.inventory_application or args.inventory_enum_application or args.main_demo_application, idle_close=controller.idle_close)
        print('Trusted configuration forms. Open this private per-launch URL:')
        print(server.launch_url, flush=True)
        if args.open_browser:
            webbrowser.open(server.launch_url)
        server.serve_forever(poll_interval=0.1)
        return 0
    except KeyboardInterrupt:
        return 0
    except Exception:
        print('Configuration forms unavailable.', file=sys.stderr)
        return 1
    finally:
        try:
            if server is not None:
                server.server_close()
        finally:
            if process is not None:
                process.close()
            if controller is not None:
                controller.close()


if __name__ == '__main__':
    raise SystemExit(main())

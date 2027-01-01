"""Explicit memory-only source workspace. Inventory is not a CRUD grant."""
from json.encoder import encode_basestring
from threading import Lock

from yadinassi.types.errors import BSLError
from yadinassi.forms.source_forms import SourceFormController
from .local_app import _Handler

PROTOCOL = 'yadinassi-source-workspace/1'


class SourceWorkspace:
    def __init__(self, application):
        application.require_open()
        if application.constant_store is not None:
            raise ValueError('source workspace requires memory-only startup')
        self.gate = Lock()
        self.application = application
        self.closed = False
        self.form = None
        self.generation = 0
        self.next_generation = 0
        self.open_forms = {}
        self.pending_navigation = []
        self.navigation_event = None
        self.owners = {}
        self.completions = {}
        self.pending_close = None
        self.pending_choice = None
        self.selected = None
        self.error = None
        self.query = ''
        self.object_query = ''
        self.object_family = ''
        self.object_selected = None
        inventory = application.metadata._inventory
        def full_name(entry):
            parent_path = entry.path.rsplit('/', 2)[0] + '.xml'
            parent = inventory.get(parent_path)
            own = entry.family + '.' + entry.name
            return full_name(parent) + '.' + own if parent is not None else own
        self.objects = {}
        object_names = set()
        for entry in inventory.values():
            name = full_name(entry)
            if name.casefold() in object_names:
                raise ValueError('ambiguous metadata full name: '+name[:256])
            object_names.add(name.casefold())
            self.objects[name] = entry
        self.object_families, self.omitted_families = self._bounded_names(sorted({entry.family for entry in inventory.values()}), 8192)
        self.forms = tuple(sorted(full_name(entry) for entry in inventory.values()
                                  if entry.family in ('Form', 'CommonForm')))

    @classmethod
    def start(cls, application):
        """Queue startup UI intent; create forms only after successful startup.

        This opt-in host belongs only to the memory-only workspace. Headless and
        explicitly selected single-form startup remain unchanged.
        """
        if application.state != 'prepared' or application.constant_store is not None:
            raise ValueError('fresh memory-only source application required')
        pending = []
        accepting = True
        def open_form(name, parameters=None):
            if (not accepting or application.state != 'starting'
                    or application.interpreter.execution_context != 'client'):
                raise ValueError('OpenForm requires active client workspace startup')
            if type(name) is not str or not name or len(name) > 1024:
                raise ValueError('declared source form name required')
            from .configuration_app import _parameters
            pending.append((name, _parameters(parameters)))
        application.interpreter._register_platform_function('OpenForm', open_form, 'ОткрытьФорму', returns_value=False)
        try:
            if not application.start():
                return None
            accepting = False
            workspace = cls(application)
            for name, parameters in pending:
                try:
                    if name not in workspace.forms:
                        raise ValueError('declared source form required')
                    workspace._new_form(name, parameters)
                except (BSLError, ValueError, TypeError, RecursionError) as error:
                    workspace.error = 'Startup OpenForm '+name+': '+str(error)[:2048]
                    break
            return workspace
        finally:
            accepting = False
            pending.clear()

    @staticmethod
    def _live(form):
        return not form.client.session.closed or form.client.session.uncertain

    def _active(self):
        return self.form is not None and self._live(self.form)

    def _any_active(self):
        return any(self._live(form) for _, form in self.open_forms.values())

    def _select(self, generation):
        self.generation = generation
        self.selected, self.form = self.open_forms[generation]

    def _request_navigation(self, generation, name, parameters=None, owned=False, callback=None):
        if (self.closed or generation != self.navigation_event or generation != self.generation or generation not in self.open_forms
                or not self._live(self.open_forms[generation][1])):
            raise ValueError('inactive source form navigation')
        if type(name) is not str or name not in self.forms:
            raise ValueError('declared source form required for OpenForm')
        from .configuration_app import _parameters
        values = _parameters(parameters)
        if owned and not name.startswith('CommonForm.'):
            raise ValueError('owned source OpenForm requires a CommonForm')
        self.pending_navigation.append((name, values, generation if owned else None, callback))

    def _new_form(self, name, parameters=None, owner=None, callback=None):
        generation = self.next_generation + 1
        form = SourceFormController(self.application, name, progressive=True, parameters=parameters,
                                    navigation=lambda target, values, owned, completion=None: self._request_navigation(
                                        generation, target, values, owned, completion),
                                    notify_choice=lambda value: self._request_choice(generation, value))
        self.open_forms = {key: value for key, value in self.open_forms.items() if self._live(value[1])}
        # The child still needs to retire even if its opener has closed.
        self.owners = {child: owner for child, owner in self.owners.items() if child in self.open_forms}
        self.completions = {child: value for child, value in self.completions.items() if child in self.owners}
        session = form.client.session
        session._owned_form_enrollment = object()
        if owner is not None:
            self.owners[generation] = owner
        if callback is not None:
            self.completions[generation] = callback
            session._owned_close = lambda result: self._request_close_result(generation, result)
            session.interpreter._register_platform_function('Close', session.request_close, 'Закрыть', returns_value=False)
        self.next_generation = generation
        self.open_forms[generation] = (name, form)
        self._select(generation)

    def _complete_navigation(self, result):
        requests, self.pending_navigation = self.pending_navigation, []
        if result.get('result', {}).get('error') is not None:
            return  # No deferred opens survive a failed handler; never replay them later.
        for name, parameters, owner, callback in requests:
            try:
                self._new_form(name, parameters, owner, callback)
            except (BSLError, ValueError, TypeError, RecursionError) as error:
                self.error = 'OpenForm '+name+': '+str(error)[:2048]
                break

    def _request_choice(self, child, value):
        from yadinassi.forms.form_results import freeze_result

        owner = self.owners.get(child)
        if (child in self.completions or child != self.generation or child not in self.open_forms
                or owner not in self.open_forms or not self._live(self.open_forms[owner][1])):
            raise ValueError('NotifyChoice requires an active owned source form')
        closing = self.form.client.session._event_phase == 'onclose'
        if closing:
            if self.pending_choice is None:
                self.pending_choice = freeze_result(value)
        elif child == self.navigation_event and self.pending_choice is None:
            self.pending_choice = freeze_result(value)
        else:
            raise ValueError('NotifyChoice requires a command or OnClose of an owned source form')

    def _request_close_result(self, child, value):
        from yadinassi.forms.form_results import freeze_result

        if child != self.navigation_event or self.pending_close is not None:
            raise ValueError('Close(result) requires an active child command')
        self.pending_close = freeze_result(value)

    def _retire_owned_form(self, generation, choice, close_result):
        from yadinassi.forms.form_results import result_value

        name, _ = self.open_forms.pop(generation)
        owner = self.owners.pop(generation)
        callback = self.completions.pop(generation, None)
        if owner not in self.open_forms or not self._live(self.open_forms[owner][1]):
            self.generation, self.selected, self.form = 0, None, None
            for candidate in reversed(self.open_forms):
                if self._live(self.open_forms[candidate][1]):
                    self._select(candidate)
                    break
            return
        self._select(owner)
        session = self.form.client.session
        if callback is not None:
            with self.application.safe_mode.execution():
                session.dispatch_completion(callback, None if close_result is None else result_value(close_result),
                                            revision=session.revision)
        elif choice is not None and 'choiceprocessing' in session.form.actions:
            with self.application.safe_mode.execution():
                session.dispatch_choice(result_value(choice), name)

    def visible_forms(self):
        query = self.query.casefold() if self.query else ''
        matches = [name for name in self.forms if query in name.casefold()] if query else self.forms
        return self._bounded_names(matches, 32768, limit=512)

    @staticmethod
    def _bounded_names(names, budget=16384, *, limit=256):
        visible, size = [], 0
        for name in names:
            # A name is already a string. Use the same string escaping as the
            # NDJSON encoder without constructing a JSONEncoder just for its size.
            cost = len(encode_basestring(name).encode('utf-8')) + 1
            if len(visible) >= limit or size + cost > budget:
                break
            visible.append(name); size += cost
        return visible, len(names)-len(visible)

    def object_inventory(self):
        query = self.object_query.casefold() if self.object_query else ''
        names = sorted(name for name, entry in self.objects.items()
                       if (not self.object_family or entry.family == self.object_family)
                       and (not query or query in name.casefold()))
        visible, omitted = self._bounded_names(names)
        return visible, omitted

    def object_detail(self):
        if self.object_selected is None:
            return None
        name = self.object_selected
        entry = self.objects[name]
        related = sorted(form for form in self.forms if form == name or form.startswith(name+'.Form.'))
        forms, omitted = self._bounded_names(related, 8192)
        return {'name': name, 'family': entry.family, 'source_path': entry.path,
                'forms': forms, 'omitted_forms': omitted,
                'execution': 'explicit_form_selection' if related else 'metadata_only',
                'storage_granted': False}

    def snapshot(self, *, inventory=None):
        visible, omitted = self.visible_forms()
        objects, object_omitted = self.object_inventory() if inventory is None else inventory
        return {'protocol': PROTOCOL, 'state': {'kind': 'closed' if self.closed else 'workspace',
                'name': self.application.source.name, 'forms': visible,
                'omitted_forms': omitted, 'query': self.query, 'selected': self.selected,
                'generation': self.generation, 'active': self._active(), 'error': self.error,
                'form_diagnostics': list(self.form.diagnostics) if self.form else [],
                'open_forms': [{'generation': generation, 'name': name, 'active': self._live(form)}
                               for generation, (name, form) in self.open_forms.items()],
                'any_active': self._any_active(),
                'objects': objects, 'omitted_objects': object_omitted,
                'object_query': self.object_query, 'object_family': self.object_family,
                'object_families': self.object_families, 'omitted_families': self.omitted_families, 'object_detail': self.object_detail(),
                'memory_only': True, 'native_parity': False}}

    def exchange(self, request):
        if not self.gate.acquire(blocking=False):
            raise ValueError('source workspace busy')
        try:
            return self._exchange(request)
        finally:
            self.gate.release()

    def _exchange(self, request):
        if (type(request) is not dict or set(request) != {'jsonrpc','id','method','params'}
                or request['jsonrpc'] != '2.0' or type(request['id']) is not int
                or type(request['params']) is not dict):
            raise ValueError('invalid workspace request')
        method, params = request['method'], request['params']
        inventory = None
        if self.closed and method != 'workspace.snapshot':
            raise ValueError('source workspace closed')
        if method != 'workspace.snapshot':
            self.error = None
        if method == 'workspace.open':
            if set(params) != {'name'} or type(params['name']) is not str or params['name'] not in self.visible_forms()[0] and params['name'] not in (self.object_detail() or {}).get('forms', []):
                raise ValueError('declared workspace form required')
            existing = next((generation for generation, (name, form) in self.open_forms.items()
                             if name == params['name'] and generation not in self.owners and self._live(form)), None)
            if existing is not None:
                self._select(existing)
            else:
                try:
                    self._new_form(params['name'])
                except (BSLError, ValueError, TypeError, RecursionError) as error:
                    self.error = str(error)[:4096]
        elif method == 'workspace.select':
            if (set(params) != {'generation'} or type(params['generation']) is not int
                    or params['generation'] not in self.open_forms):
                raise ValueError('unknown workspace form')
            self._select(params['generation'])
        elif method == 'workspace.objects':
            if (set(params) != {'query', 'family'} or type(params['query']) is not str
                    or len(params['query']) > 128 or type(params['family']) is not str
                    or params['family'] not in ('', *self.object_families)):
                raise ValueError('invalid object search')
            self.object_query, self.object_family = params['query'], params['family']
        elif method == 'workspace.inspect':
            if set(params) != {'name'} or type(params['name']) is not str:
                raise ValueError('declared visible object required')
            inventory = self.object_inventory()
            if params['name'] not in inventory[0]:
                raise ValueError('declared visible object required')
            self.object_selected = params['name']
        elif method == 'workspace.search':
            if set(params) != {'query'} or type(params['query']) is not str or len(params['query']) > 128:
                raise ValueError('invalid form search')
            self.query = params['query']
        elif method == 'workspace.form':
            if (set(params) != {'generation','request'} or type(params['generation']) is not int
                    or params['generation'] != self.generation or self.form is None):
                raise ValueError('stale workspace form')
            self.pending_navigation = []
            self.pending_choice = None
            generation = self.generation
            nested = params['request']
            self.navigation_event = (self.generation if type(nested) is dict and nested.get('method') == 'form.event'
                                     and type(nested.get('params')) is dict and nested['params'].get('event') == 'command' else None)
            try:
                try:
                    result = self.form.exchange(nested)
                finally:
                    self.navigation_event = None
                if (generation in self.owners and result['result']['error'] is None
                        and (self.pending_choice is not None or self.pending_close is not None)
                        and self._live(self.form)):
                    self.pending_navigation = []
                    result = self.form.exchange({
                        'jsonrpc': '2.0', 'id': nested['id'], 'method': 'form.event',
                        'params': {'event': 'close', 'revision': self.form.client.session.revision}})
                choice, close_result = self.pending_choice, self.pending_close
            except BaseException:
                self.pending_navigation = []
                raise
            finally:
                self.pending_choice = self.pending_close = None
            if generation in self.owners:
                if result['result']['error'] is None and not self._live(self.form):
                    event_name = 'Close completion' if generation in self.completions else 'ChoiceProcessing'
                    try:
                        self._retire_owned_form(generation, choice, close_result)
                    except (BSLError, ValueError, TypeError, OSError, RecursionError) as error:
                        self.error = event_name + ': ' + str(error)[:2048]
            self._complete_navigation(result)
            return {'jsonrpc':'2.0','id':request['id'],'result':result}
        elif method in ('workspace.close','workspace.snapshot'):
            if params: raise ValueError('invalid workspace parameters')
            if method == 'workspace.close':
                if self._any_active():
                    self.error = 'Сначала закройте все открытые формы.'
                else:
                    self._close()
        else:
            raise ValueError('invalid workspace method')
        return {'jsonrpc':'2.0','id':request['id'],'result':self.snapshot(inventory=inventory)}

    def close(self):
        with self.gate:
            self._close()

    def _close(self):
        self.closed = True
        self.application.close()


class SourceWorkspaceHandler(_Handler):
    asset_directory = 'source-workspace'
    methods = ('workspace.snapshot','workspace.open','workspace.search','workspace.objects','workspace.inspect','workspace.select','workspace.form','workspace.close')

"""Owned synchronous source startup, without admitting arbitrary VM subclasses.

SourceApplication still owns compilation selection, module access, safe mode,
transactions and closure. Unsupported crossings/receivers fail before effects.
"""
from contextlib import contextmanager
from decimal import Decimal, localcontext
from yadinassi.execution.codegen.direct_boundaries import BoundaryContext, BoundaryViolation, _MISSING
from yadinassi.execution.codegen.direct_collections import _Cell
from yadinassi.execution.codegen.direct_live_state import _ForwardReference
from yadinassi.execution.codegen.direct_errors import convert_error
from .python_direct import _snapshot, _nodes
from .python_direct_services import ServicesBoundary
from . import python_direct_fixed as fixed
from .python_direct_plain_array import PlainArray, bind_source_array
from yadinassi.syntax import ast
from yadinassi.configuration.source_instances import instance_keys
from yadinassi.types.values import HostFunction, Reference
from yadinassi.execution import safe_mode
from yadinassi.db import source_transactions, database_transactions
from .source import python_direct_source_storage as storage
from .source import python_direct_source_query as query
from .source import python_direct_source_sessions as sessions
from .source import python_direct_source_enums as enums
from .source import python_direct_source_extensions as extensions
from .source import python_direct_source_host_info as host_info
from .source import python_direct_source_temporary as temporary
from .source import python_direct_source_templates as templates
from .source import python_direct_source_resources as resources
from .source import python_direct_source_value_storage as stored_values
from .source import python_direct_source_xdto as xdto
from .source import python_direct_source_xdto_objects as xdto_objects
from .source import python_direct_source_xdto_xml as xdto_xml
from .source import python_direct_source_xdto_json as xdto_json
from .source import python_direct_source_xdto_local as local_xdto
from .source.python_direct_source_scalar_services import resolve as resolve_scalar


from yadinassi.execution.codegen.direct_boundaries import SOURCE_FRAME as _SOURCE_FRAME
_SOURCE_NAMES = frozenset((
    'metadata','метаданные','xdtofactory','фабрикаxdto','constants','константы',
    'sessionparameters','параметрысеанса','enums','перечисления',
    'configurationextensions','расширенияконфигурации',
    'configurationextensionssource','источникрасширенийконфигурации',
)) | xdto.FORM_NAMES


def check_owner(owner):
    from yadinassi.configuration.configuration_source_runtime import SourceApplication, _SourceInterpreter, _DIRECT_SOURCE_ABI
    if type(owner) is not _SourceInterpreter:
        raise BoundaryViolation('direct source object/form interpreter is not integrated')
    app=owner.application
    if type(app) is not SourceApplication:
        raise BoundaryViolation('direct source application is not integrated')
    if any(name in vars(owner) or getattr(_SourceInterpreter,name) is not expected for name,expected in _DIRECT_SOURCE_ABI):
        raise BoundaryViolation("custom source-host hooks are not integrated")
    root=app.interpreter
    if (app.state not in ('starting','running') or owner._family_owner is not root
            or owner._scheduler is not root._scheduler or root._family_closed
            or owner._family_released or owner._family_generation!=root._family_generation
            or owner._scheduler.pending or owner._scheduler._active_task is not None):
        raise BoundaryViolation('direct source owner is no longer active')
    if (source_transactions._current.get() is not app or safe_mode._CURRENT.get() is not app.safe_mode
            or database_transactions._execution.get() is not None or owner.database_context is not None
            or owner._configuration_runtime is not None or not owner._has_module_context
            or owner.locals is not None
            or owner.compilation_profile!=app.compilation_profile):
        raise BoundaryViolation('direct source execution scope changed')
    if type(owner.variables) is not dict or type(owner.functions) is not dict or type(owner.types) is not dict:
        raise BoundaryViolation('direct source requires canonical namespace mappings')
    return app


def _manager_key(key):
    # Common modules may themselves be named "Manager". Their third key
    # element is Boolean; a metadata manager key carries its String name.
    return (type(key) is tuple and len(key)==3 and key[0]=='manager'
            and type(key[1]) is str and type(key[2]) is str)


def _external_names(owner,declared=()):
    from .python_direct_names import NAMES
    app=owner.application
    from yadinassi.configuration.source_manager_modules import MANAGER_NAMES
    names=set(NAMES)|set(app.modules)|set(MANAGER_NAMES)|_SOURCE_NAMES
    names.update(app.interpreter.exported_variables)
    return tuple(names-set(declared)-set(owner.module_names))


def _source_text(program):
    nodes=tuple(_nodes(program))
    lines={n.token.line:n.token.source_line for n in nodes if n.token is not None}
    return '\n'.join(lines.get(i,'') for i in range(1,max(lines,default=0)+1))


def _signature(node):
    if type(node) is not ast.Routine or type(node.parameters) is not list:
        raise BoundaryViolation('source routine signature is not canonical')
    if (type(node.name) is not str or type(node.execution_context) is not str
            or any(type(v) is not bool for v in (node.is_function,node.is_async,node.is_dual,node.module_context,node.exported))
            or any(type(p) is not ast.Parameter or type(p.name) is not str or type(p.by_value) is not bool for p in node.parameters)):
        raise BoundaryViolation('source routine parameters are not canonical')
    return (node.name,node.execution_context,node.is_function,node.is_async,node.is_dual,
        node.module_context,node.exported,tuple((p.name,p.by_value,p.default is None) for p in node.parameters))


def _signature_matches(node, saved):
    """Revalidate every mutable declaration field without allocating a signature."""
    if type(node) is not ast.Routine or type(node.parameters) is not list:
        raise BoundaryViolation('source routine signature is not canonical')
    if (type(node.name) is not str or type(node.execution_context) is not str
            or type(node.is_function) is not bool or type(node.is_async) is not bool
            or type(node.is_dual) is not bool or type(node.module_context) is not bool
            or type(node.exported) is not bool):
        raise BoundaryViolation('source routine parameters are not canonical')
    parameters=saved[7]
    matches=(node.name==saved[0] and node.execution_context==saved[1]
        and node.is_function is saved[2] and node.is_async is saved[3]
        and node.is_dual is saved[4] and node.module_context is saved[5]
        and node.exported is saved[6] and len(node.parameters)==len(parameters))
    for index,p in enumerate(node.parameters):
        if type(p) is not ast.Parameter or type(p.name) is not str or type(p.by_value) is not bool:
            raise BoundaryViolation('source routine parameters are not canonical')
        if matches:
            old=parameters[index]
            matches=(p.name==old[0] and p.by_value is old[1] and (p.default is None) is old[2])
    return matches


def _check_plan(owner,plan):
    shadows=plan._source_implicit_shadows
    if shadows:
        exports=owner.application.interpreter.exported_variables
        if type(exports) is not set or any(type(name) is not str for name in exports):
            raise BoundaryViolation('source application export names changed')
        if not shadows.isdisjoint(exports):
            raise BoundaryViolation('source implicit shadow conflicts with current application exports')
    if getattr(owner,'_direct_source_scalar_reuse',False) is not plan._source_scalar_reuse:
        raise BoundaryViolation('source scalar routine contract changed')
    if frozenset(owner.module_names)!=plan._source_layout:
        raise BoundaryViolation("source module layout changed; redeclare")
    for node,signature in plan._source_routines:
        registry=owner.server_routines if signature[1]=='server' else owner.routines
        if registry.get(signature[0].casefold()) is not node or not _signature_matches(node,signature):
            raise BoundaryViolation('source declaration binding changed')


def _saved_signed_default(node):
    # The grammar's only non-Literal default is a signed numeric literal.
    # Client reuse can key that constant without executing an expression.
    # The ServerCall adapter continues to admit exact Literal nodes only.
    if (type(node) is ast.Unary and type(node.operator) is str and node.operator in ('+','-')
            and type(operand:=node.operand) is ast.Literal and type(value:=operand.value) is Decimal):
        return (node.operator,operand,value,value.copy_negate() if node.operator=='-' else value)
    return _MISSING


def _compile(owner,program,*,exports=False,layout=(),_extra_externals=(),_callable_externals=(),_meter_loops=True):
    names={n.name.casefold() for n in program if type(n) is ast.Routine}
    names.update(name.casefold() for n in program if type(n) is ast.Var for name in n.names)
    from yadinassi.configuration.configuration_source_runtime import _SourceInterpreter
    from yadinassi.configuration.source_manager_modules import MANAGER_NAMES
    shadowable=tuple(sorted((set(MANAGER_NAMES)|set(local_xdto.CONSTRUCTOR_NAMES))-set(owner.application.interpreter.exported_variables))) if type(owner) is _SourceInterpreter else ()
    from yadinassi.execution.codegen.direct_emitter import compile_owned
    routines=owner.server_routines if owner.execution_context=='server' else owner.routines
    reference_names=tuple(key for key,routine in routines.items() if type(routine) is ast.Routine
                         and any(not param.by_value for param in routine.parameters))
    reference_names+=tuple(key for key,value in owner.functions.items()
                           if type(value) is HostFunction and value.reference_parameters)
    plan=compile_owned(_snapshot(program),retain_generated=False,source_text=_source_text(program),
        reference_names=reference_names,value_services=tuple(owner.functions),
        source_name=program[0].token.source if program else '<source>',
        module_names=tuple(layout),external_names=tuple(dict.fromkeys((*_external_names(owner,names|set(layout)),*_extra_externals))),
        exports=exports,source_scopes=True,source_dispatch=True,meter_loops=_meter_loops,shadowable_externals=shadowable,
        scalar_routines=getattr(owner,'_direct_source_scalar_reuse',False),
        record_module_exports=owner.application.record_module_exports())
    native={'array','массив','structure','структура','map','соответствие','uuid','уникальныйидентификатор'}
    plan._source_scalar_reuse=getattr(owner,'_direct_source_scalar_reuse',False)
    plan._source_layout=frozenset(layout)
    plan._source_routines=tuple((n,_signature(n)) for n in program if type(n) is ast.Routine)
    plan._source_signatures={id(node):signature for node,signature in plan._source_routines}
    # Share the compilation-time declaration snapshot with both the crossing
    # adapter and the client cache. Each admits its own argument envelope.
    plan._source_crossing_defaults={n.name.casefold(): tuple(
        (p,p.default,p.default.value if type(p.default) is ast.Literal
         else _MISSING if p.default is None else _saved_signed_default(p.default))
        for p in n.parameters) for n in program if type(n) is ast.Routine}
    plan._source_constructors=frozenset(n.name.casefold() for n in _nodes(program)
        if type(n) is ast.New and n.name.casefold() in native)
    from .python_direct import _admit_bindings
    _admit_bindings(owner,frozenset(),plan._source_constructors,frozenset())
    return plan


class SourceBoundary(ServicesBoundary,BoundaryContext):
    _source_fixed_constructor = staticmethod(fixed.construct_source)
    _source_storage_field = storage.storage_field

    def source_storage_call_receiver(self, value, operation, argument_count):
        kind = type(value)
        if operation == 'get' and stored_values.owns(value):
            return stored_values.SourceGetReceiver(self, value, argument_count)
        if kind is storage.SourceDocumentSection:
            if operation in ('clear', 'count'):
                value.authorize(storage.section_caller(value, self))
                raise TypeError('section method takes no arguments')
            if operation in ('get', 'delete'):
                value.authorize(storage.section_caller(value, self))
                raise TypeError('section method requires one argument')
        if operation in ('write', 'read', 'isnew') and kind in (
                storage.SourceDocumentObject, storage.SourceCatalogObject):
            storage.record_caller(value, self)
            if kind is storage.SourceDocumentObject:
                raise TypeError('source document methods accept no arguments; posting unsupported')
            raise TypeError('source catalog method supports no arguments in this profile')
        if operation in ('next', 'getobject') and kind in (
                storage.SourceCatalogSelection, storage.SourceDocumentSelection):
            storage.record_caller(value, self)
            raise TypeError('source selection method takes no arguments')
        if operation == 'getobject' and kind in (storage.BSLCatalogReference, storage.BSLDocumentReference):
            if kind is storage.BSLCatalogReference:
                from yadinassi.db.catalog.source_catalog_runtime import is_source_reference
            else:
                from yadinassi.db.document.source_document_runtime import is_source_reference
            if is_source_reference(value):
                storage.check(self, value)
                raise TypeError('GetObject takes no arguments')
        if operation in ('execute', 'executebatch') and kind is storage.SourceConstantQuery:
            query.owns(self, value)
            raise TypeError('Query.Execute takes no arguments')
        return value

    def __init__(self,owner,plan):
        # The boundary dispatches through the existing live registry. Do not
        # copy and normalize it just to discard that copy on the next line.
        if owner.allow_extensions:
            super().__init__(services=owner.functions)
        else:
            if any(type(name) is not str for name in owner.functions):
                raise BoundaryViolation('source service names must be strings')
            super().__init__()
        self.vm=owner;self.app=owner.application;self._services=owner.functions
        self.plan=plan
        self._parent_frame = None
        self.side=owner.execution_context;self.generation=owner._family_generation
        self.logical_side=owner._logical_side;self.layout=frozenset(owner.module_names)
        self.storage=owner.variables;self.types=owner.types
        self._active=True
        self._instance_keys=instance_keys(self.app,owner)
        self._local_activation = None
        if self.side == self.logical_side == 'server':
            from .source.python_direct_source_server import _ACTIVE
            active = _ACTIVE.get()
            if active and type(active[-1][0]) is type(owner) and active[-1][0].application is self.app:
                self._local_activation = (_ACTIVE, active)
        self._loop_root = (self.app.interpreter if type(self) is SourceBoundary
                           and (self.side == self.logical_side == 'client'
                                or self._local_activation is not None)
                           and not owner.allow_extensions else None)
    def _check(self):
        self._audit_frame()
        # Ordinary local calls do not audit the caller again. An actual
        # effect can reenter the Python host and affect suspended BSL frames.
        parent = getattr(self, '_parent_frame', None)
        while parent is not None:
            parent._audit_frame()
            parent = parent._parent_frame

    def _audit_frame(self):
        super()._check();check_owner(self.vm);_check_plan(self.vm,self.plan)
        from .source.python_direct_source_server import check_activation
        check_activation(self.vm)
        from .python_direct import _admit_bindings
        _admit_bindings(self.vm,frozenset(),self.plan._source_constructors,frozenset())
        if (not self._active or self.vm.execution_context!=self.side or self.vm._family_generation!=self.generation
                or self.vm._logical_side!=self.logical_side or frozenset(self.vm.module_names)!=self.layout
                or self.vm.variables is not self.storage or self.vm.functions is not self._services
                or self.vm.types is not self.types):
            raise BoundaryViolation('direct source activation changed or ended')
        if any(self.app._instances.get(k) is not self.vm for k in self._instance_keys):
            raise BoundaryViolation('direct source module instance changed')
    def _local_scalars(self):
        return (type(self) is SourceBoundary and self._loop_root is not None
                and not self.vm.allow_extensions
                and self.loop_budget is None and self.policy is None
                and not hasattr(self, '_execute_depth') and not hasattr(self, '_eval_depth'))

    def _check_loop(self):
        if not self._local_scalars():return self._check()
        self._check_local_lifetime()

    def _check_local_lifetime(self):
        # Entry/exit, true crossings, and external effects still validate the
        # full source plan and server activation. Pure local work needs only
        # this particular live lease and the original contextual activation.
        root = self._loop_root
        BoundaryContext._check_lease(self)
        vm = self.vm
        activation = self._local_activation
        if (not self._active or vm._family_owner is not root or root._family_closed
                or vm._family_released or vm._family_generation != self.generation
                or vm.execution_context != self.side or vm._logical_side != self.logical_side
                or (activation is not None and activation[0].get() is not activation[1])
                or source_transactions._current.get() is not self.app
                or safe_mode._CURRENT.get() is not self.app.safe_mode):
            raise BoundaryViolation('direct source loop authority changed or ended')

    def _check_local_dispatch(self):
        if not self._local_scalars():
            return self._check()
        self._check_local_lifetime()
        vm, app, root = self.vm, self.app, self._loop_root
        if (app.interpreter is not root or app.state not in ('starting','running')
                or vm.application is not app or vm._family_generation != root._family_generation
                or vm._scheduler is not root._scheduler
                or vm._scheduler.pending or vm._scheduler._active_task is not None
                or vm.database_context is not None or vm._configuration_runtime is not None
                or not vm._has_module_context or vm.locals is not None
                or database_transactions._execution.get() is not None
                or vm.compilation_profile != app.compilation_profile
                or vm.variables is not self.storage or vm.functions is not self._services
                or vm.types is not self.types):
            raise BoundaryViolation('direct source activation changed or ended')

    def _guard_references(self,bound):
        def invoke(*values):
            guarded=[]
            for value in values:
                if type(value) is _ForwardReference:value=value.reference
                if type(value) is Reference:
                    def get(ref=value):
                        self._check()
                        try:return ref.get()
                        finally:self._check()
                    def put(new_value,ref=value):
                        self._check()
                        try:ref.set(new_value)
                        finally:self._check()
                    wrapped=Reference(get,put)
                    wrapped._direct_name_sink=getattr(value,'_direct_name_sink',None)
                    guarded.append(wrapped)
                else:guarded.append(value)
            return bound(*guarded)
        if hasattr(bound,'requires_reference'):invoke.requires_reference=bound.requires_reference
        if hasattr(bound,'prepare_omissions'):invoke.prepare_omissions=bound.prepare_omissions
        if hasattr(bound,'prepare_named_value'):invoke.prepare_named_value=bound.prepare_named_value
        if hasattr(bound,'prepare_argument_shapes'):invoke.prepare_argument_shapes=bound.prepare_argument_shapes
        if hasattr(bound,'bind_eval'):invoke.bind_eval=bound.bind_eval
        return invoke
    def resolve_callable(self,value,*,require_value=False,allow_references=False,_extension_value=False):
        xdto_json.reject_global_callable(value)
        bound=xdto.captured(self,value,require_value=require_value,allow_references=allow_references)
        if bound is not None:return bound
        bound=stored_values.captured(self,value,require_value=require_value,allow_references=allow_references)
        if bound is not None:return bound
        bound=resources.captured(self,value,require_value=require_value,allow_references=allow_references)
        if bound is not None:return bound
        bound=templates.captured(self,value,require_value=require_value,allow_references=allow_references)
        if bound is not None:return bound
        bound=temporary.captured(self,value,require_value=require_value,allow_references=allow_references)
        if bound is not None:return bound
        bound=host_info.captured(self,value,require_value=require_value,allow_references=allow_references)
        if bound is not None:return bound
        bound=extensions.captured(self,value,require_value=require_value,allow_references=allow_references)
        if bound is not None:return bound
        captured=storage.captured(self,value,require_value=require_value,allow_references=allow_references)
        if captured is not None:return captured
        bound=super().resolve_callable(value,require_value=require_value,allow_references=allow_references,_extension_value=_extension_value)
        bound=xdto_json.guard_global_callable(self,value,bound)
        return self._guard_references(bound) if allow_references else bound
    def leave(self):
        self._active=False
        from .source.python_direct_source_fragments import release
        release(self)
    @contextmanager
    def routine_scope(self):
        check = self._check_loop if type(self) is SourceBoundary else self._check
        check()
        with self.app.safe_mode.routine(self.vm,self.vm):
            try:yield
            finally:check()
    def scalar_values(self,values):
        self._check()
        from yadinassi.execution.invocation import _encode_scalar
        for value in values:_encode_scalar(Decimal(value) if type(value) is int else value)
        self._check()
    def scalar_result(self,value):
        self.scalar_values((value,))
        return value
    def external_get(self,name):
        from .python_direct_names import NAMES
        from yadinassi.configuration.source_manager_modules import MANAGER_NAMES
        if (self._local_scalars() and name not in NAMES and name not in _SOURCE_NAMES
                and name not in MANAGER_NAMES and name in self.app.modules
                and self.app._instances.get((name,self.side,False)) is not None):
            self._check_local_dispatch()
            return self.app.module(name,self.vm)
        self._check()
        if name in NAMES:return NAMES[name]
        extension=extensions.namespace(self,name)
        if extension is not None:return extension
        enumeration=enums.namespace(self,name)
        if enumeration is not None:return enumeration
        session=sessions.namespace(self,name)
        if session is not None:return session
        namespace=storage.namespace(self,name)
        if namespace is not None:return namespace
        if name in ('xdtofactory','фабрикаxdto'):return xdto.namespace(self,name)
        if name in xdto.FORM_NAMES:return xdto.FORM_NAMESPACE
        if name in ('metadata','метаданные'):return self.app.metadata
        if name in self.app.modules:return self.app.module(name,self.vm)
        from yadinassi.execution.source_application_exports import variable
        ref=variable(self.vm,name)
        if ref is not None:return ref.get()
        raise ValueError('Переменная или функция не определена: '+name)
    def external_set(self,name,value):
        self._check()
        from yadinassi.execution.source_application_exports import variable
        ref=variable(self.vm,name)
        if ref is None:raise ValueError('source namespace is read-only: '+name)
        try:ref.set(value)
        finally:self._check()
    def external_reference(self,name):
        self._check()
        from yadinassi.execution.source_application_exports import variable
        ref=variable(self.vm,name)
        if ref is None:raise ValueError('source namespace is not an output slot: '+name)
        def get():
            self._check()
            try:return ref.get()
            finally:self._check()
        def put(value):
            self._check()
            try:ref.set(value)
            finally:self._check()
        canonical=Reference(get,put);canonical._direct_name_sink=True
        return _ForwardReference(canonical)
    def resolve_service(self,name,*args,**kwargs):
        key=name.casefold()
        bound=resolve_scalar(self,key,**kwargs)
        if bound is not None:return bound
        if self._local_scalars():
            routine=(self.vm.server_routines if self.side=='server' else self.vm.routines).get(key)
            if routine is not None:
                self._check_local_dispatch()
                return self._routine(self.vm,routine,**kwargs)
        self._check()
        if key in ('new:xmlreadersettings','new:параметрычтенияxml',
                'new:xmlwritersettings','new:параметрызаписиxml','new:dombuilder',
                'new:построительdom','new:domwriter','new:записьdom','new:domdocument',
                'new:документdom','new:domnamespaceresolver','new:разыменователь пространств имен dom xpath'):
            raise BoundaryViolation('standalone XML/DOM constructor is not admitted in source scope')
        if key.startswith('new:') and key[4:] in xdto_json.CONSTRUCTOR_NAMES:
            return xdto_json.resolve_constructor(self,key,**kwargs)
        if key.startswith('new:') and key[4:] in xdto_xml.CONSTRUCTOR_NAMES:
            return xdto_xml.resolve_constructor(self,key,**kwargs)
        if key.startswith('new:') and key[4:] in local_xdto.CONSTRUCTOR_NAMES:
            return local_xdto.resolve_constructor(self,key,**kwargs)
        if key.startswith('new:') and key[4:] in stored_values.CONSTRUCTOR_NAMES:
            return stored_values.resolve_constructor(self,key,**kwargs)
        if key.startswith('new:') and key[4:] in resources.CONSTRUCTOR_NAMES:
            return resources.resolve_constructor(self,key,**kwargs)
        if key.startswith('new:') and key[4:] in host_info.CONSTRUCTORS:
            return host_info.resolve_constructor(self,key,**kwargs)
        if key.startswith('new:') and key[4:] in query.CONSTRUCTOR_NAMES:
            return query.resolve_constructor(self,key,**kwargs)
        if key.startswith('new:') and key[4:] in ('uuid','уникальныйидентификатор'):
            from yadinassi.types.unique_identifiers import BSLUUID
            function=self.vm.types.get(key[4:])
            if type(function) is not HostFunction or function.function is not BSLUUID:
                raise BoundaryViolation('source UUID constructor binding changed')
            return self.resolve_callable(function)
        routine=(self.vm.server_routines if self.side=='server' else self.vm.routines).get(key)
        if routine is not None:return self._routine(self.vm,routine,**kwargs)
        if key not in self._services and not key.startswith('new:'):
            if args and args[0] is not _MISSING:
                return self.resolve_callable(args[0],require_value=kwargs.get('require_value',False),
                    allow_references=kwargs.get('allow_references',False))
            if self.side=='client' and self.vm is self.app._session_owner:
                registry=self.vm.server_routines
                if type(registry) is not dict or any(type(name) is not str for name in registry):
                    raise BoundaryViolation('source session crossing requires canonical registry names')
                server=registry.get(key)
                if server is not None:
                    from .source.python_direct_source_server import resolve_session
                    return resolve_session(self,server,**kwargs)
            selected=self.app.resolve_global(key,self.vm)
            if selected is None:raise ValueError('Переменная или функция не определена: '+name)
            routine,owner=selected
            return self._routine(owner,routine,**kwargs)
        function=self._services.get(key)
        guard_target=self.vm.types.get(key[4:]) if key.startswith("new:") else function
        xdto_json.reject_global_callable(guard_target)
        template_call=templates.captured(self,function,require_value=kwargs.get('require_value',False),
            allow_references=kwargs.get('allow_references',False),argument_count=kwargs.get('argument_count'))
        if template_call is not None:return template_call
        temporary_call=temporary.captured(self,function,require_value=kwargs.get('require_value',False),
            allow_references=kwargs.get('allow_references',False),argument_count=kwargs.get('argument_count'))
        if temporary_call is not None:return temporary_call
        host_call=host_info.captured(self,function,require_value=kwargs.get('require_value',False),
            allow_references=kwargs.get('allow_references',False),argument_count=kwargs.get('argument_count'))
        if host_call is not None:return host_call
        captured=storage.captured(self,function,require_value=kwargs.get('require_value',False),
            allow_references=kwargs.get('allow_references',False),argument_count=kwargs.get('argument_count'))
        if captured is not None:return captured
        if type(function) is HostFunction:
            from yadinassi.db.source_transactions import SourceTransactionCall
            impl=function.function
            if type(impl) is SourceTransactionCall:
                self._validate_host_function(function,kwargs.get('require_value',False),kwargs.get('allow_references',False))
                def invoke(*values):
                    self._check()
                    if function.function is not impl:raise BoundaryViolation('source service binding changed')
                    try:return impl.invoke(self.vm,list(values))
                    finally:self._check()
                if kwargs.get('allow_references'):invoke.requires_reference=lambda index:False
                return invoke
        bound=super().resolve_service(name,*args,**kwargs)
        bound=xdto_json.guard_global_callable(self,guard_target,bound)
        return self._guard_references(bound) if kwargs.get("allow_references") else bound
    def _routine(self,owner,routine,*,require_value=False,allow_references=False,argument_count=None,qualified=False,**unused):
        check_owner(owner)
        if type(self.app._reuse_routines) is not dict or type(self.app._direct_source_reuse_entries) is not dict:
            raise BoundaryViolation('source reusable registry changed')
        entry=self.app._reuse_routines.get(id(routine))
        if (self.app._direct_source_reuse_entries.get(id(routine)) is not entry
                or entry is not None and (type(entry) is not tuple or len(entry)!=5 or entry[0] is not routine)):
            raise BoundaryViolation('source reusable entry changed')
        scalar_reuse=entry is not None and entry[4] is True
        direct = self._local_scalars() and not owner.allow_extensions and entry is None
        if direct:
            # The selected declaration controls arity, return shape and
            # by-reference argument lowering. Admit it before arguments. The
            # rest of the plan is only needed before the actual invocation,
            # after arguments have had a chance to enter a host boundary.
            _selected_routine(owner,routine)
        else:
            _preflight(owner,routine)
        if (routine.execution_context!=self.side or owner._logical_side!=self.side
                or routine.is_async or routine.is_dual or not routine.module_context):
            raise ValueError('direct source crossing/async/NoContext routine is not integrated')
        keys=instance_keys(self.app,owner)
        def provenance():
            from .source.python_direct_source_server import check_activation
            if owner is self.vm:
                if self._local_scalars() and self._local_activation is not None:
                    self._check_local_lifetime();return
                if check_activation(owner):return
            if owner is self.app.interpreter:return
            if not keys or any(self.app._instances.get(k) is not owner for k in keys):
                raise BoundaryViolation('source routine owner replaced')
            for key in keys:
                if type(key) is tuple and len(key)==3:
                    selected=(self.app.manager_module(key[1],key[2],self.vm) if _manager_key(key)
                              else self.app.module(key[0],self.vm,global_call=key[2]))
                    if selected is not owner._self_module:
                        raise BoundaryViolation('source module admission changed')
        provenance()
        from .source.python_direct_source_reuse import prepare as prepare_reuse
        reuse=prepare_reuse(self,owner,routine,provenance,server=scalar_reuse) if qualified else None
        minimum=max((i+1 for i,p in enumerate(routine.parameters) if p.default is None),default=0)
        if argument_count is not None and not minimum<=argument_count<=len(routine.parameters):
            raise TypeError('Неверное количество аргументов: '+routine.name)
        refs=frozenset(i for i,p in enumerate(routine.parameters) if not p.by_value)
        bound_name = routine.name.casefold()
        def call(*values):
            # Argument evaluation may install a policy or leave this scope.
            # This is an owned BSL call, never a host extension invocation.
            if direct and self.policy is not None:
                self._before('call_value', bound_name)
            check=self._check_local_dispatch if direct else self._check
            check();check_owner(owner);provenance();plan=_preflight(owner,routine)
            values=tuple(_ForwardReference(v) if i in refs and type(v) is Reference else v for i,v in enumerate(values))
            try:
                if scalar_reuse:
                    from yadinassi.execution.invocation import _encode_scalar
                    for value in values:_encode_scalar(Decimal(value) if type(value) is int else value)
                if reuse is None:
                    result=_invoke_plan(owner,routine,values,plan,
                        same_side_admitted=(direct and self._local_scalars() and not owner.allow_extensions))
                else:
                    # Reuse can perform work before a cache miss invokes the
                    # target. Readmit at that point, not just before lookup.
                    result=reuse(values,lambda:invoke(owner,routine,values))
                if scalar_reuse:_encode_scalar(Decimal(result) if type(result) is int else result)
                return result
            finally:check()
        if direct:
            if refs and not allow_references:
                from yadinassi.execution.codegen.direct_boundaries import UnsupportedHostSignature
                raise UnsupportedHostSignature('dynamic HostFunction reference parameters require explicit argument lowering')
            if require_value and not routine.is_function:
                raise TypeError('Процедура не возвращает значение: '+routine.name)
            bound=call
            if allow_references:
                bound.requires_reference=refs.__contains__
                bound=self._guard_references(bound)
        else:
            bound=self.resolve_callable(HostFunction(routine.name,call,returns_value=routine.is_function,reference_parameters=refs),
                                        require_value=require_value,allow_references=allow_references)
        def omissions(current,positions,count):
            (self._check_local_dispatch if direct else self._check)();provenance()
            if count>len(routine.parameters) or any(i>=len(routine.parameters) or routine.parameters[i].default is None for i in positions):
                raise TypeError('Неверное количество аргументов: '+routine.name)
            from yadinassi.execution.codegen.direct_collections import _OMITTED_REF
            return current,{i:_OMITTED_REF for i in positions}
        bound.prepare_omissions=omissions
        return bound
    def _module(self,value,*,_caller_checked=False):
        from yadinassi.runtime import _Module
        if type(value) is not _Module:return None
        if not _caller_checked:
            self._check()
        owner=value.interpreter
        if (_caller_checked and (not self._local_scalars()
                or type(owner) is not type(self.vm) or owner._logical_side!=self.side)):
            self._check()
        keys=instance_keys(self.app,owner)
        if not keys or any(type(key) is not tuple or len(key)!=3 or (not _manager_key(key) and key[2]) for key in keys):
            raise BoundaryViolation('foreign or non-qualified source module')
        for key in keys:
            selected=(self.app.manager_module(key[1],key[2],self.vm) if _manager_key(key)
                      else self.app.module(key[0],self.vm))
            if selected is not value:raise BoundaryViolation('source module binding changed')
        check_owner(owner)
        if value is not owner._self_module or not value.ready:raise BoundaryViolation('inactive source module')
        return owner
    def _metadata(self,value):
        from yadinassi.configuration.configuration_source_metadata import source_metadata_member
        from yadinassi.configuration.source_metadata_properties import SourceObjectProperties,_SCRIPT_VARIANT,_COMPATIBILITY
        if type(value) is SourceObjectProperties or value is _SCRIPT_VARIANT or value is _COMPATIBILITY:return True
        return source_metadata_member(self.app.metadata, value)
    def _manager_export(self,value,name):
        from yadinassi.db.metadata.source_references import SourceReferenceManager,_METHODS
        if type(value) is not SourceReferenceManager:return None
        storage.check(self,value)
        from yadinassi.db.catalog.source_catalog_runtime import _MANAGER_METHODS as catalog_methods
        from yadinassi.db.document.source_document_runtime import _MANAGER_METHODS as document_methods
        if (name.casefold() in _METHODS
                or value.family=='Catalog' and name.casefold() in catalog_methods
                or value.family=='Document' and name.casefold() in document_methods):return None
        return self._module(value.module(self.vm))
    def get_member(self,value,name):
        self._check()
        if xdto_json.owns(value):return xdto_json.get(self,value,name)
        if xdto_xml.owns(value):return xdto_xml.get(self,value,name)
        if xdto.owns(value):return xdto.get(self,value,name)
        if stored_values.owns(value):return stored_values.get(self,value,name)
        if resources.owns(value):return resources.get(self,value,name)
        if fixed.owns(value):return fixed.get(self,value,name)
        if name.startswith('_'):raise BoundaryViolation('private source member')
        if host_info.owns(value):return host_info.get(self,value,name)
        if extensions.owns(value):return extensions.get(self,value,name)
        if enums.supports(self,value):return enums.get(self,value,name)
        if sessions.owns(value):return sessions.get(self,value,name)
        if query.supports(value):return query.get_member(self,value,name)
        if storage.owns(value):return storage.get(self,value,name)
        if self._metadata(value) or self._module(value) is not None:
            try:
                if name.casefold() in ('type','тип'):
                    description=sessions.metadata_type(self,value)
                    if description is not None:return description
                return value.get_member(name)
            finally:self._check()
        raise ValueError('direct source receiver is not integrated')
    def resolve_indexed_manager_export(self, value, family, name, **contract):
        from yadinassi.db.metadata.source_references import SourceReferenceManager
        self._check()
        if type(value) is SourceReferenceManager:
            if value.family != family:
                raise BoundaryViolation('wrong indexed source manager family')
            owner = self._manager_export(value, name)
        else:
            owner = self._module(value, _caller_checked=True)
        if owner is None or not any(_manager_key(key) and key[1] == family
                                    for key in instance_keys(self.app, owner)):
            raise BoundaryViolation('foreign indexed source manager module')
        return self._routine(owner, owner._self_module.routine(name), **contract)

    def bind_declared_record_export(self, value, name, require_value, argument_count):
        return storage.bind_declared_record_export(self, value, name, require_value, argument_count)

    def resolve_source_member(self,value,name,*,require_value=False,argument_count=None,allow_references=False):
        from yadinassi.runtime import _Module
        if (type(value) is _Module and self._local_scalars()
                and type(value.interpreter) is type(self.vm)
                and value.interpreter._logical_side == self.side):
            self._check_local_dispatch()
        else:
            self._check()
        owner=self._module(value,_caller_checked=True)
        if owner is not None:
            routine=value.routine(name)
            if self.side=='client' and routine.execution_context=='server':
                from .source.python_direct_source_server import resolve
                return resolve(self,owner,routine,require_value=require_value,
                    argument_count=argument_count,allow_references=allow_references)
            return self._routine(owner,routine,qualified=True,require_value=require_value,
                argument_count=argument_count,allow_references=allow_references)
        # An application export is a live variable, not necessarily a module.
        # Its Arrays retain the same concrete operations as a local Array.
        if type(value) is PlainArray:
            return bind_source_array(self, value, name, require_value=require_value,
                allow_references=allow_references, argument_count=argument_count)
        if xdto_json.owns(value):return xdto_json.resolve(self,value,name,require_value=require_value,argument_count=argument_count,allow_references=allow_references)
        if xdto_xml.owns(value):return xdto_xml.resolve(self,value,name,require_value=require_value,argument_count=argument_count,allow_references=allow_references)
        if xdto.owns(value):return xdto.resolve(self,value,name,require_value=require_value,argument_count=argument_count,allow_references=allow_references)
        if stored_values.owns(value):return stored_values.resolve(self,value,name,require_value=require_value,argument_count=argument_count,allow_references=allow_references)
        if resources.owns(value):return resources.resolve(self,value,name,require_value=require_value,argument_count=argument_count,allow_references=allow_references)
        if fixed.owns(value):return fixed.resolve(self,value,name,require_value=require_value,allow_references=allow_references)
        if host_info.owns(value):return host_info.resolve(self,value,name,require_value=require_value,
            argument_count=argument_count,allow_references=allow_references)
        if extensions.owns(value):return extensions.resolve(self,value,name,require_value=require_value,
            argument_count=argument_count,allow_references=allow_references)
        if value is self.app.metadata and name.casefold() in enums.FIND_BY_TYPE:
            return enums.resolve_metadata_by_type(self,value,name,require_value=require_value,
                argument_count=argument_count,allow_references=allow_references)
        if enums.supports(self,value):return enums.resolve(self,value,name,require_value=require_value,
            argument_count=argument_count,allow_references=allow_references)
        if sessions.owns(value):return sessions.resolve(self,value,name,require_value=require_value,
            argument_count=argument_count,allow_references=allow_references)
        if query.supports(value):return query.resolve_member(self,value,name,require_value=require_value,
            argument_count=argument_count,allow_references=allow_references)
        manager=self._manager_export(value,name)
        if manager is not None:
            return self._routine(manager,manager._self_module.routine(name),require_value=require_value,
                argument_count=argument_count,allow_references=allow_references)
        if storage.owns(value):return storage.resolve(self,value,name,require_value=require_value,
            argument_count=argument_count,allow_references=allow_references)
        function=self.resolve_member(value,name)
        return self.resolve_callable(HostFunction(name,function),require_value=require_value,
                                     allow_references=allow_references)
    def set_member(self,value,name,new_value):
        return self.resolve_set_member(value,name)(new_value)
    def reference_member(self,value,name):
        if storage.owns(value) or query.supports(value) or sessions.owns(value):
            self.get_member(value,name)
            from yadinassi.execution.codegen.direct_boundaries import _HostMemberReference
            return _HostMemberReference(self,value,name)
        return super().reference_member(value,name)
    def resolve_set_member(self,value,name):
        self._check()
        if xdto_objects.owns(value):return xdto_objects.set_member(self,value,name)
        if fixed.owns(value):return fixed.resolve(self,value,'__setitem__')
        if host_info.owns(value):return host_info.set_member(self,value,name)
        if extensions.owns(value):return extensions.set_member(self,value,name)
        if enums.supports(self,value):return enums.set_member(self,value,name)
        if sessions.owns(value):return sessions.set_member(self,value,name)
        if query.supports(value):return query.resolve_set_member(self,value,name)
        if storage.owns(value):return storage.set_member(self,value,name)
        if self._metadata(value):raise ValueError('source metadata is read-only')
        return super().resolve_set_member(value,name)
    def resolve_member(self,value,name):
        self._check()
        if xdto_objects.owns(value):return xdto_objects.resolve(self,value,name)
        if stored_values.owns(value):return stored_values.resolve(self,value,name)
        if resources.owns(value):return resources.resolve(self,value,name)
        if fixed.owns(value):return fixed.resolve(self,value,name)
        if host_info.owns(value):return host_info.resolve(self,value,name)
        if extensions.owns(value):return extensions.resolve(self,value,name)
        if enums.supports(self,value):return enums.resolve(self,value,name)
        if sessions.owns(value):return sessions.resolve(self,value,name)
        if query.supports(value):return query.resolve_member(self,value,name)
        manager=self._manager_export(value,name)
        if manager is not None:return self._routine(manager,manager._self_module.routine(name))
        if storage.owns(value):return storage.resolve(self,value,name)
        if name in ('__getitem__','__setitem__','__iter__') and self._metadata(value):
            def operation(*args):
                self._check()
                if not self._metadata(value):raise BoundaryViolation('source metadata binding changed')
                try:
                    if name=='__getitem__':return value.get_index(*args)
                    if name=='__setitem__':raise ValueError('source metadata is read-only')
                    return self.iterate(value)
                finally:self._check()
            return operation
        if name.startswith('_'):raise BoundaryViolation('private source member')
        owner=self._module(value)
        if owner is not None:
            routine=value.routine(name)
            # Dynamic member lowering has no byref address contract yet.
            if any(not p.by_value for p in routine.parameters):
                raise ValueError('direct source qualified byref is not integrated')
            return self._routine(owner,routine,qualified=True)
        if self._metadata(value):
            function=value.get_method(name)
            def invoke_member(*values):
                self._check()
                if not self._metadata(value):raise BoundaryViolation('source metadata binding changed')
                try:return function(*values)
                finally:self._check()
            return invoke_member
        raise ValueError('direct source receiver is not integrated')
    def call_member(self,value,name,*args):
        self._check()
        if name=='__getitem__' and self._metadata(value):
            try:return value.get_index(*args)
            finally:self._check()
        return self.resolve_member(value,name)(*args)
    def iterate(self,value):
        self._check()
        if xdto_objects.owns(value):
            yield from xdto_objects.iterate(self,value);return
        if enums.supports(self,value):
            yield from enums.iterate(self,value);return
        if query.supports(value):
            yield from query.iterate(self,value);return
        if storage.owns(value):
            yield from storage.iterate(self,value);return
        if not self._metadata(value):raise ValueError('direct source iteration is not integrated')
        for item in value:
            self._check();yield item
        self._check()


def _run(owner,plan,callback=None,*,same_side_admitted=False):
    from yadinassi.execution.codegen.native_targets import target_context
    if not same_side_admitted:
        check_owner(owner)
    context=SourceBoundary(owner,plan)
    parent = _SOURCE_FRAME.get()
    if (parent is not None and parent._active
            and parent.app is context.app and parent.side == context.side):
        context._parent_frame = parent
    token = _SOURCE_FRAME.set(context)
    previous=getattr(owner,'_direct_source_active',0)
    owner._direct_source_active=previous+1
    try:
        from .source.python_direct_source_requests import request_scope
        with request_scope(owner),target_context(owner.native_target),localcontext() as decimal:
            decimal.prec=38
            local=context._local_scalars() and (same_side_admitted or not getattr(owner,'_direct_source_server_activation',False))
            if local:
                # Same-side calls already admitted the target after argument
                # evaluation. A root launch admits the compiled plan here.
                if not same_side_admitted:
                    _check_plan(owner,plan)
                context._start_lease()
                context._check_local_lifetime()
            else:
                context.enter()
            try:
                try:
                    result=plan.function(owner.variables,plan.constants,context)
                    return result if callback is None else callback(result)
                finally:
                    if local:
                        context._check_local_dispatch()
                    else:
                        context._check()
            except Exception as error:
                converted=convert_error(error,plan.source_name,plan.source_text)
                if converted is error:raise
                raise converted from None
    finally:
        _SOURCE_FRAME.reset(token)
        try:
            context.leave()
        finally:
            context._parent_frame = None
            owner._direct_source_active=previous


def execute(owner,program):
    check_owner(owner)
    if getattr(owner,"_direct_source_active",0):
        raise BoundaryViolation("reentrant direct source execution is not integrated")
    if type(program) is not list:raise TypeError('source execution requires parsed AST')
    declarations=[n for n in program if type(n) in (ast.Routine,ast.Var)]
    if any(type(n) is ast.Import for n in _nodes(program)):
        raise ValueError('direct source imports are not integrated')
    for n in declarations:
        if type(n) is ast.Routine:
            if n.is_async:
                from yadinassi.types.errors import BSLError
                token = n.token
                raise BSLError('asynchronous routines are not supported in source commands',
                               token.source, token.line, token.column)
            if n.is_dual or not n.module_context:
                raise ValueError('direct source dual/NoContext routine is not integrated')
        if n.execution_context!=owner._logical_side:
            raise ValueError('direct source mixed-side declarations are not integrated')
    declared={name.casefold() for n in declarations if type(n) is ast.Var for name in n.names}
    layout=set(owner.module_names)|declared
    declaration_plan=_compile(owner,declarations,exports=True,layout=layout,
                              _meter_loops=owner.allow_extensions) if declarations else None
    statements=[n for n in program if type(n) not in (ast.Routine,ast.Var)]
    statement_plan=_compile(owner,statements,layout=layout,_meter_loops=owner.allow_extensions)
    # Complete admission and compilation before publishing declarations/effects.
    owner.module_names.update(declared)
    for n in declarations:
        if type(n) is ast.Routine:
            registry=owner.server_routines if n.execution_context=='server' else owner.routines
            registry[n.name.casefold()]=n
            if not hasattr(owner,'_direct_source_plans'):owner._direct_source_plans={}
            owner._direct_source_plans[n.name.casefold()]=(n,declaration_plan)
        else:
            for name in n.names:
                owner.variables.setdefault(name.casefold(),None)
            owner.exported_variables.update(name.casefold() for name in n.exported_names)
    result=_run(owner,statement_plan)
    owner._self_module.ready=True
    return result


def _routine_plan(owner,routine):
    if type(routine) is not ast.Routine or type(routine.name) is not str:
        raise BoundaryViolation('source routine signature is not canonical')
    binding=getattr(owner,'_direct_source_plans',{}).get(routine.name.casefold())
    if binding is None or binding[0] is not routine:raise BoundaryViolation('unprepared source routine')
    return binding[1]


def _selected_routine(owner,routine):
    plan=_routine_plan(owner,routine)
    signature=plan._source_signatures.get(id(routine))
    if signature is None or not _signature_matches(routine,signature):
        raise BoundaryViolation('source declaration binding changed')
    registry=owner.server_routines if signature[1]=='server' else owner.routines
    if registry.get(signature[0].casefold()) is not routine:
        raise BoundaryViolation('source declaration binding changed')


def _preflight(owner,routine):
    plan=_routine_plan(owner,routine)
    _check_plan(owner,plan)
    from .python_direct import _admit_bindings
    _admit_bindings(owner,frozenset(),plan._source_constructors,frozenset())
    return plan


def _invoke_plan(owner,routine,values,plan,*,same_side_admitted=False):
    return _run(owner,plan,lambda exports:exports[routine.name.casefold()](*values),
                same_side_admitted=same_side_admitted)


def invoke(owner,routine,values):
    check_owner(owner)
    return _invoke_plan(owner,routine,values,_preflight(owner,routine))


def event(owner,routine,arguments):
    # These are host-built event slots, not arbitrary source AST evaluation.
    values=[];outputs=[]
    for index,argument in enumerate(arguments):
        by_value=routine.parameters[index].by_value
        if type(argument) is ast.Literal:
            values.append(argument.value if by_value else _Cell(argument.value))
        elif type(argument) is ast.Attribute and type(argument.object) is ast.Literal:
            obj=argument.object.value
            from yadinassi.collections.structures import BSLStructure
            if type(obj) is not BSLStructure:raise BoundaryViolation('unsupported source event output owner')
            value=obj.get_member(argument.name)
            if by_value:
                values.append(value)
            else:
                slot=_Cell(value);values.append(slot);outputs.append((obj,argument.name,slot))
        else:raise BoundaryViolation('unsupported source event argument')
    with source_transactions.execution(owner.application),owner.application.safe_mode.execution():
        try:return invoke(owner,routine,values)
        finally:
            for obj,name,slot in outputs:obj.set_member(name,slot.value)

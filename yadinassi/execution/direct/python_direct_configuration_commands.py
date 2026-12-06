"""Finite synchronous client command → qualified by-value scalar routine lane.

No general Interpreter admission change; no cache, session, global-module,
transport or legacy execution is provided here. Explicit database transaction
controls use the existing coordinator at the command boundary.
"""
from contextlib import ExitStack
from decimal import Decimal, localcontext
from types import MethodType
from threading import get_ident
from yadinassi.db import database_transactions as db
from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
from yadinassi.execution.codegen.direct_emitter import compile_owned
from .python_direct import _snapshot, PythonDirectUnsupported
from .python_direct_configuration import (ConfigurationBoundary, _COMMAND_SCOPE, _TRANSACTION_NAMES,
                                           check_owner, parameter_snapshot, parameter_entries)
from yadinassi.execution.codegen.native_targets import target_context
from yadinassi.runtime import Interpreter, _Module, _DIRECT_CONFIGURATION_MESSAGE_ABI, _DIRECT_EXECUTION_SCOPE_ABI, _DIRECT_TRANSACTION_ABI
from yadinassi.syntax import ast
from yadinassi.syntax.parser import parse
from yadinassi.types.values import HostFunction
from . import python_direct_configuration_metadata as metadata
from . import python_direct_configuration_enums as enums
from . import python_direct_callback as callbacks
from yadinassi.types.errors import BSLRuntimeError

_MESSAGE = _DIRECT_CONFIGURATION_MESSAGE_ABI


def _deny():
    raise BoundaryViolation('direct configuration command requires synchronous client by-value scalar modules')


def _unsupported():
    raise PythonDirectUnsupported('direct configuration commands support only client scalar modules with Val parameters and scalar literal defaults')


_TRANSACTION_OPERATIONS = (db.begin, db.commit, db.rollback, db.active)


class _CommandTransactions:
    def __init__(self, scope):
        self.scope = scope
        self.stack = None
        self.token = self.backend = None

    def owns(self, app, owner):
        scope = self.scope
        return (self.token is not None and scope.app is app and scope.active
                and scope.owner_records.get(id(owner), (None,))[0] is owner
                and owner.database_context is scope.transaction_database
                and scope.root.database_context is scope.transaction_database
                and db._execution.get() is self.token and db._execution_backend.get() is self.backend)

    def close(self, *error):
        if self.stack is not None:
            stack, self.stack = self.stack, None
            try:
                stack.__exit__(*error)
            finally:
                self.token = self.backend = None

    def bind(self, boundary, key, function, *, require_value, argument_count):
        scope, owner = self.scope, boundary.owner
        op = _TRANSACTION_NAMES[key]
        if (argument_count not in (None, 0) or (require_value and op != 3)):
            raise TypeError('invalid transaction control call')
        method = function.function

        def invoke(*args):
            boundary._check()
            if args:
                raise TypeError('transaction control takes no arguments')
            from yadinassi.db.database_context import SQLiteDBContext
            from yadinassi.db.sqlite.sqlite_catalog import SQLiteCatalogBackend

            root = scope.root
            database = root.database_context
            if (type(function) is not HostFunction or owner.functions.get(key) is not function
                    or function.function is not method or type(method) is not MethodType
                    or method.__self__ is not owner or method.__func__ is not _DIRECT_TRANSACTION_ABI[op]
                    or function.reference_parameters or function.returns_value is not (op == 3)
                    or scope.expected_state != 'running' or scope.app._server_exchange is not None
                    or type(database) is not SQLiteDBContext or database is not scope.transaction_database
                    or owner.database_context is not database
                    or root._direct_active is not True or root.allow_extensions or owner.allow_extensions):
                raise BoundaryViolation('invalid configuration transaction activation')
            db.require_admission()
            backend = database.backend
            if type(backend) is not SQLiteCatalogBackend:
                raise BoundaryViolation('invalid configuration transaction backend')
            if self.stack is None:
                self.stack = ExitStack()
                self.stack.enter_context(db.execution(backend))
                self.token, self.backend = db._execution.get(), backend
            elif not self.owns(scope.app, owner) or backend is not self.backend:
                raise BoundaryViolation('configuration transaction execution changed')
            try:
                return _TRANSACTION_OPERATIONS[op](backend)
            finally:
                if db._registered(backend) is None:
                    self.close(None, None, None)

        return invoke


class _Scope:
    def __init__(self,app,*,starting=False,allow_async=False):
        from yadinassi.configuration.configuration_runtime import ConfigurationApplication
        if type(app) is not ConfigurationApplication:_deny()
        from yadinassi.configuration.configuration_xml import ConfigurationImport
        if type(app.configuration) is not ConfigurationImport:_deny()
        self.configuration=app.configuration
        if type(self.configuration.common_modules) is not tuple:_deny()
        self.definition_list=self.configuration.common_modules
        root=app.interpreter
        if type(root) is not Interpreter:_deny()
        self.app,self.root=app,root
        self.expected_state='starting' if starting else 'running'
        self.allow_async=allow_async and not starting and root.database_context is None and app._server_exchange is None
        self.async_task=root._scheduler._active_task if self.allow_async else None
        self.async_started=self.async_task is not None
        self.thread=get_ident()
        self.active=False
        self.token=None
        if type(app._modules) is not dict or type(app._definitions) is not dict:_deny()
        self.modules=()
        self.definitions=()
        self.owners=()
        self.plans=()
        self.functions=()
        self.parameters=()
        self.owner_records={}
        self.used_routines={}
        self._metadata=None
        self._enums=None
        self._reuse_request=None
        self.module_bindings={}
        self.transactions=None
        self.transaction_database = root.database_context if not starting else None
        self._admit_owner(root)
        self._check_state(app,root)

    def owns_async_context(self,app,owner):
        return (self.async_started and self.allow_async and app is self.app and get_ident()==self.thread
                and app.state=='running' and owner.database_context is None
                and self.root.database_context is None and app._server_exchange is None
                and self.root._scheduler._active_task is self.async_task)

    @property
    def metadata(self):
        if self._metadata is None:self._metadata=metadata.Readers(self)
        return self._metadata

    @property
    def enums(self):
        if self._enums is None:self._enums=enums.Enums(self)
        return self._enums

    def _admit_owner(self,owner):
        if any(owner is current for current in self.owners):return
        if type(owner) is not Interpreter or type(owner.routines) is not dict:_deny()
        plan=owner._direct_configuration_plan
        self.owners+=(owner,)
        self.plans+=(plan,)
        self.functions+=(plan.function,)
        self.parameters+=(parameter_snapshot(plan),)
        self.owner_records[id(owner)]=(owner,plan,plan.function,parameter_snapshot(plan))
        self.used_routines[id(owner)]={}

    def admit_module(self,name,module,*,global_definition=None):
        self.check(self.app,self.root)
        key=name.casefold()
        definition=self.app._definitions.get(key)
        prior=self.module_bindings.get(id(module))
        if definition is None:_deny()
        global_export=global_definition is not None
        if global_export:
            if definition is not global_definition:_deny()
        elif prior is None and not any(definition is entry for entry in self.definition_list):_deny()
        if not global_export and (self.remote_module(key,definition,module)
                                  or self.file_server_module(key,definition,module)):
            self.module_bindings[id(module)]=((key,'server'),module)
            return
        if prior is not None and (prior[0]!=(key,'client') or prior[1] is not module):_deny()
        if metadata.validate_definition(definition)[0].casefold()!=key:_deny()
        if (not definition.client or definition.server_call
                or definition.global_module is not global_export
                or definition.return_values_reuse not in ('DontUse','DuringRequest','DuringSession')):_unsupported()
        if (type(module) is not _Module or self.app._modules.get((key,'client')) is not module
                or type(module.interpreter) is not Interpreter or module.interpreter._self_module is not module):_deny()
        if not any(saved is module for _,saved in self.modules):
            self.modules+=(((key,'client'),module),)
            self.definitions+=((key,definition,global_export),)
            self._admit_owner(module.interpreter)
        if not global_export:self.module_bindings[id(module)]=((key,'client'),module)
        self._check_state(self.app,module.interpreter)

    def file_server_module(self, key, definition, module):
        app = self.app
        if (app._cli_database is None or app.side is not None
                or app._server_exchange is not None or self.expected_state != 'running'):
            return False
        name, global_export, client, server, server_call, reuse = metadata.validate_definition(definition)
        if not (server and server_call and not client and not global_export and reuse == 'DontUse'):
            return False
        if (name.casefold() != key or not any(definition is saved for saved in self.definition_list)
                or type(module) is not _Module or module.ready is not True
                or app._modules.get((key, 'server')) is not module
                or type(module.interpreter) is not Interpreter
                or module.interpreter._self_module is not module):
            _deny()
        return True

    def remote_module(self,key,definition,module):
        if self.app.side!='client' or self.app._server_exchange is None:return False
        name,global_export,client,server,server_call,reuse=metadata.validate_definition(definition)
        if not (server and server_call and not client and not global_export and reuse=='DontUse'):
            return False
        if (name.casefold()!=key
                or not any(definition is entry for entry in self.definition_list)
                or type(module) is not _Module or module.ready is not True
                or self.app._modules.get((key,'server')) is not module
                or type(module.interpreter) is not Interpreter or module.interpreter._self_module is not module):
            _deny()
        return True

    @staticmethod
    def literal(value):
        return (type(value) is type(None) or type(value) is bool
                or type(value) is str or type(value) is Decimal)

    @classmethod
    def literals(cls,values):
        for value in values:
            if not cls.literal(value):_deny()

    def values(self,values,owner=None,*,module_storage=False,return_to=None):
        for value in values:
            if self.literal(value) or type(value) is int:continue
            if enums.transfer_value(value):
                self.enums.check_transfer(self.root if owner is None else owner, value)
            elif return_to is not None:
                from yadinassi.db.catalog.catalog_types import BSLCatalogReference
                from .python_direct_configuration_sqlite import SQLiteReadRoutine

                # A reference can return to another read routine in the same
                # database. It cannot escape through the scalar command API.
                if type(return_to) is not SQLiteReadRoutine or type(value) is not BSLCatalogReference:
                    _deny()
                return_to._catalog_owner(value)
            elif not (module_storage and callbacks.is_configured_description(value)):_deny()

    def enter(self):
        if get_ident()!=self.thread or self.active or _COMMAND_SCOPE.get() is not None:_deny()
        self._check_state(self.app,self.root)
        self.token=_COMMAND_SCOPE.set(self)
        self.active=True

    def request_reuse(self):
        self.check(self.app,self.root)
        if self._reuse_request is None:
            from .source.python_direct_source_requests import request_scope
            request=request_scope(self.root)
            request.__enter__()
            self._reuse_request=request

    def leave(self):
        if get_ident()!=self.thread or not self.active:_deny()
        _COMMAND_SCOPE.reset(self.token)
        self.active=False
        self.token=None
        if self._reuse_request is not None:
            request=self._reuse_request;self._reuse_request=None
            request.__exit__(None,None,None)

    def check_origin(self):
        if get_ident()!=self.thread or not self.active or _COMMAND_SCOPE.get() is not self:_deny()
        # A copied Context retains ContextVar values, but cannot reset the
        # origin Context's token. Rotate the token synchronously to validate
        # exact Context identity without executing foreign code or yielding.
        try:_COMMAND_SCOPE.reset(self.token)
        except (ValueError,RuntimeError):_deny()
        self.token=_COMMAND_SCOPE.set(self)

    def check(self,app,owner):
        self.check_origin()
        self._check_state(app,owner)

    def _check_state(self,app,owner):
        if app is not self.app or not any(owner is item for item in self.owners):_deny()
        root=self.root
        if app.configuration is not self.configuration or self.configuration.common_modules is not self.definition_list:_deny()
        if (app.interpreter is not root or app.state!=self.expected_state or app.side not in (None,'client')
                or root.execution_context!='client' or root.locals is not None
):_deny()
        if type(app._modules) is not dict or type(app._definitions) is not dict:_deny()
        for key,module in self.modules:
            if app._modules.get(key) is not module or module.interpreter._self_module is not module:_deny()
        for name,definition,global_export in self.definitions:
            if metadata.validate_definition(definition)[0].casefold()!=name:_deny()
            if (app._definitions.get(name) is not definition or not definition.client
                    or definition.server_call or definition.global_module is not global_export
                    or definition.return_values_reuse not in ('DontUse','DuringRequest','DuringSession')):_deny()
        record=self.owner_records.get(id(owner))
        if record is None or record[0] is not owner:_deny()
        current,plan,code,parameters=record
        check_owner(app,current,allow_database=True,async_scope=self)
        if (type(current.variables) is not dict or type(current.functions) is not dict
                or any(type(key) is not str for key in current.variables)):_deny()
        # Direct generated variable loads currently bypass a per-name boundary.
        # Retain scalar admission for this active owner until that compiler
        # interface can validate only actually read/written values.
        self.values(current.variables.values(), current, module_storage=True)
        if (current.execution_context!='client'
                or current._direct_configuration_plan is not plan or plan.function is not code
                or type(current.routines) is not dict
                or parameter_snapshot(plan) is not parameters):_deny()
        for routine in tuple(self.used_routines[id(owner)].values()):
            self.parameter_values(owner,routine)

    def parameter_values(self,owner,routine):
        if (type(routine) is not ast.Routine or type(routine.name) is not str
                or type(routine.parameters) is not list
                or any(type(p) is not ast.Parameter or type(p.name) is not str or type(p.by_value) is not bool for p in routine.parameters)):_deny()
        if type(owner._invocation_bindings) is not dict:_deny()
        if owner._invocation_bindings.get(routine.name.casefold()) is not None:_deny()
        if (routine.is_async and not self.allow_async or routine.is_dual or routine.execution_context!='client'
                or any(not p.by_value for p in routine.parameters)):_unsupported()
        record=self.owner_records.get(id(owner))
        if record is None or record[0] is not owner:_deny()
        if owner.routines.get(routine.name.casefold()) is not routine:_deny()
        entries=parameter_entries(record[1],routine)
        if len(entries)!=len(routine.parameters):_deny()
        self.used_routines[id(owner)][id(routine)]=routine
        for current,(saved,name,by_value,node,value) in zip(routine.parameters,entries):
            if (current is not saved or current.name is not name or current.by_value is not by_value
                    or current.default is not node):_deny()
            if node is not None:
                if type(node) is not ast.Literal:_unsupported()
                if node.value is not value:_deny()
                self.literals((value,))
        return entries

    def omissions(self,owner,routine,omitted):
        entries=self.parameter_values(owner,routine)
        if type(omitted) is not tuple or any(type(i) is not int for i in omitted):_deny()
        if any(i<0 or i>=len(entries) for i in omitted):
            raise TypeError('common-module omission outside parameter list')

    def arguments(self,owner,routine,args,omitted):
        entries=self.parameter_values(owner,routine);self.omissions(owner,routine,omitted)
        if len(args)>len(entries):raise TypeError('common-module argument count mismatch')
        values=list(args)
        for index in omitted:
            if index>=len(values):raise TypeError('common-module omission outside argument list')
            values[index]=entries[index][4]
        for _,_,_,node,value in entries[len(values):]:
            if node is None:raise TypeError('required common-module argument missing')
            values.append(value)
        self.values(values)
        return tuple(values)

    def service(self,function,owner):
        if (type(function) is not HostFunction or type(function.name) is not str
                or type(function.reference_parameters) is not frozenset or function.reference_parameters):
            _deny()
        method=function.function
        if type(method) is MethodType and method.__func__ is _MESSAGE and method.__self__ is owner:
            return
        # Only ports explicitly registered on this application may cross
        # to Python. An interpreter-local binding is not a registration.
        name=function.name.casefold()
        if (self.app._host_services.get(name) is not function
                or self.root.functions.get(name) is not function
                or owner.functions.get(name) is not function):
            _deny()


def _validate_command(program,app,*,transaction_controls=False,allow_async=False):
    referenced=set()
    routines={}
    dual_server=False
    for node in program:
        if type(node) is not ast.Routine:
            continue
        if node.is_dual and node.execution_context=='server':
            dual_server=True
            continue
        key=node.name.casefold()
        if (node.execution_context!='client' or node.is_async and not allow_async or node.exported
                or key in routines or any(not p.by_value or p.default is not None for p in node.parameters)):
            _unsupported()
        routines[key]=node
    enum_names=enums.NAMES if app.configuration.enumerations else ()
    session_names=metadata.SESSION_NAMES if app.configuration.session_parameters else ()
    def readonly(token,message='metadata is read-only'):
        raise BSLRuntimeError(message,token.source,token.line,token.column,source_line=token.source_line)
    def reader_kind(node):
        kind=type(node)
        if kind is ast.Name and node.name.casefold() in metadata.ROOT_NAMES:return 'root'
        if kind is ast.Name and node.name.casefold() in enum_names:return 'enum'
        if kind is ast.Group:return reader_kind(node.expression)
        if kind is ast.Attribute:
            parent=reader_kind(node.object);key=node.name.casefold()
            if parent=='root' and key in metadata.COLLECTION_NAMES:return 'collection'
            if parent=='root' and key in session_names:return 'sessions'
            if parent=='root' and key in enum_names:return 'enum'
            if parent=='enum' and not key.startswith('_'):return 'enum'
            if parent=='collection':return 'item'
            if parent=='sessions':return 'session_item'
            if parent=='session_item' and key in metadata.NAME:return 'scalar'
            if parent=='item' and key in metadata.SCALAR_FIELDS:return 'scalar'
            if parent is not None:_unsupported()
        if kind is ast.Index:
            parent=reader_kind(node.object)
            if parent in ('collection','enum','sessions'):
                expression(node.index);return {'collection':'item','enum':'enum','sessions':'session_item'}[parent]
        if kind is ast.Call:
            callee=node.callee
            while type(callee) is ast.Group:callee=callee.expression
            if type(callee) is ast.Attribute:
                parent=reader_kind(callee.object);key=callee.name.casefold()
                if parent=='collection' and key in metadata.COUNT:result,count='scalar',0
                elif parent=='collection' and key in metadata.FIND+metadata.GET:result,count='item',1
                elif parent=='item' and key in metadata.FULLNAME:result,count='scalar',0
                elif parent=='sessions' and key in metadata.COUNT:result,count='scalar',0
                elif parent=='sessions' and key in metadata.GET:result,count='session_item',1
                elif parent=='session_item' and key in metadata.FULLNAME:result,count='scalar',0
                elif (session_names and parent=='root' and key in metadata.FIND_FULL
                        and len(node.arguments)==1 and type(node.arguments[0]) is ast.Literal
                        and metadata.session_full_name(node.arguments[0].value)):
                    result,count='session_item',1
                elif enum_names and parent=='root' and key in enums.FIND_TYPE+enums.FIND_NAME:result,count='enum',1
                elif parent=='enum' and key in enums.bridge._ZERO:result,count='enum',0
                elif parent=='enum' and key in enums.bridge._ONE:result,count='enum',1
                elif parent is not None:_unsupported()
                else:return None
                if len(node.arguments)!=count:_unsupported()
                for argument in node.arguments:expression(argument)
                return result
        return None
    def expression(node):
        reader=reader_kind(node)
        if reader in ('scalar','enum'):return
        if reader is not None:_unsupported()
        kind=type(node)
        if kind is ast.Literal:
            if not _Scope.literal(node.value):_deny()
            return
        if kind is ast.Name:
            if node.name.casefold() in app._definitions:_unsupported()
            return
        if kind is ast.Group:expression(node.expression);return
        if kind is ast.Await and allow_async:expression(node.operand);return
        if kind is ast.Unary:expression(node.operand);return
        if kind is ast.Binary:
            if (node.operator in ('=','<>') and session_names
                    and reader_kind(node.left)==reader_kind(node.right)=='session_item'):return
            expression(node.left);expression(node.right);return
        if kind is ast.New and node.name.casefold() in callbacks.CONSTRUCTORS:
            for index, argument in enumerate(node.arguments):
                target=argument
                while type(target) is ast.Group:target=target.expression
                if index==1 and type(target) is ast.Name and target.name.casefold() in app._definitions:
                    referenced.add(target.name.casefold())
                else:expression(argument)
            return
        if kind is ast.Call:
            callee=node.callee
            while type(callee) is ast.Group:callee=callee.expression
            if type(callee) is ast.Attribute and type(callee.object) is ast.Name:
                if callee.object.name.casefold() not in app._definitions:_unsupported()
                referenced.add(callee.object.name.casefold())
            elif type(callee) is ast.Name:
                key=callee.name.casefold()
                if (key not in ('message','сообщить') and key not in app._global_names
                        and key not in routines and key not in app._host_services and key not in callbacks.NAMES
                        and not (transaction_controls and key in _TRANSACTION_NAMES)
                        and not (enum_names and key in enums.SERVICES and len(node.arguments)==1)):_unsupported()
            else:_unsupported()
            for argument in node.arguments:
                if type(argument) is ast.OmittedArgument and type(callee) is ast.Attribute:continue
                expression(argument)
            return
        _unsupported()
    def statements(nodes, *, in_routine=False):
        for node in nodes:
            if type(node) is ast.Routine and not in_routine:
                statements(node.body, in_routine=True)
            elif type(node) is ast.Return and in_routine:
                if node.value is not None:expression(node.value)
            elif type(node) is ast.Assign and type(node.target) is ast.Name:
                if node.target.name.casefold() in metadata.ROOT_NAMES+enum_names:readonly(node.token)
                try:app.check_assignment(node.target.name.casefold(),app.interpreter)
                except ValueError as error:readonly(node.token,str(error))
                expression(node.value)
            elif type(node) is ast.Assign and reader_kind(node.target) is not None:readonly(node.token)
            elif type(node) is ast.ExpressionStatement:expression(node.expression)
            elif type(node) is ast.If:
                # Validate every condition/body before lowering, even branches
                # which will not run. Execution retains direct truth semantics.
                for condition,body in node.branches:
                    expression(condition);statements(body,in_routine=in_routine)
                statements(node.otherwise,in_routine=in_routine)
            elif type(node) is ast.Try:
                # Validate both branches before any effect, even unreachable
                # handlers. Execution uses the existing typed error lowering,
                # which never catches fail-closed BoundaryViolation.
                statements(node.body,in_routine=in_routine);statements(node.handler,in_routine=in_routine)
            elif type(node) is ast.Raise:
                if node.optional_arguments:_unsupported()
                if node.value is not None:expression(node.value)
            else:_unsupported()
    if dual_server:
        # A dual routine is parsed on both sides. This command executes
        # only the client variant.
        program=[node for node in program
                 if type(node) is not ast.Routine or not (node.is_dual and node.execution_context=='server')]
    statements(program)
    return program,tuple(referenced)+enum_names


def execute_command(app,text,source):
    # An explicit server process has exported endpoint plans, not a root
    # client command plan. Refuse before parsing or reading the absent plan.
    if app.side == 'server':
        raise PythonDirectUnsupported('direct configuration commands require a client application')
    program=parse(text,source,compilation_profile=app.interpreter.compilation_profile)
    return _execute_program(app,program,text,source)


def run_startup_initializer(app,program,text):
    return _execute_program(app,program,text,'<configuration:Ext/ManagedApplicationModule.bsl>',starting=True)


def _execute_program(app,program,text,source,*,starting=False):
    if _COMMAND_SCOPE.get() is not None or getattr(app.interpreter,'_direct_active',False):_deny()
    from yadinassi.application.async_runtime import Scheduler
    scheduler=app.interpreter._scheduler
    allow_async=type(scheduler) is Scheduler and scheduler._active_task is None and not scheduler.pending
    scope=_Scope(app,starting=starting,allow_async=allow_async)
    app.check_program(program)
    program,referenced=_validate_command(program,app,
        transaction_controls=scope.transaction_database is not None,allow_async=scope.allow_async)
    plan=compile_owned(_snapshot(program),retain_generated=False,source_text=text,source_name=source,
        external_names=referenced+metadata.ROOT_NAMES,configuration_dispatch=True,
        configuration_modules=referenced,meter_loops=app._cli_database is None)
    owner=app.interpreter
    previous=getattr(owner,"_transaction_activation_allowed",True)
    with _DIRECT_EXECUTION_SCOPE_ABI(owner):
        scope.enter()
        owner._transaction_activation_allowed=False
        owner._direct_active=True
        try:
            context=ConfigurationBoundary(app,owner)
            with target_context(owner.native_target),localcontext():
                result=plan.run(owner.variables,context=context)
                if scope.async_started:
                    scheduler.run_until_idle()
                    failure=scheduler.take_procedure_error()
                    if failure is not None:raise failure
                scope.check(app,owner)
                returns_expression = program and type(program[-1]) is ast.ExpressionStatement
                if returns_expression:scope.values((result,))
        except BaseException as error:
            if scope.transactions is not None:
                scope.transactions.close(type(error),error,error.__traceback__)
            raise
        else:
            if scope.transactions is not None:scope.transactions.close(None,None,None)
            return result if returns_expression else None
        finally:
            owner._direct_active=False
            owner._transaction_activation_allowed=previous
            scope.leave()

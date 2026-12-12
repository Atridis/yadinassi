"""Synchronous direct callback bindings at standalone and configured module boundaries."""

from dataclasses import dataclass
from weakref import ReferenceType, ref

from yadinassi.application.callbacks import callback_description_marker, run_callback_marker
from yadinassi.application.direct_callbacks import CallbackDescription, construct
from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
from yadinassi.types.values import HostFunction, Reference


NAMES = ('runcallback', 'выполнитьобработкуоповещения')


@dataclass(frozen=True, slots=True, eq=False)
class CapturedRunCallback:
    owner: object
    key: str
    service: HostFunction


def capture(context, key):
    vm = _owner(context)
    context._check_effect()
    service = vm.functions.get(key)
    if key not in NAMES or type(service) is not HostFunction or service.function is not run_callback_marker:
        raise ValueError('Переменная или функция не определена: '+key)
    _registration(context, vm, key, service)()
    return CapturedRunCallback(ref(vm), key, service)


def captured_argument(context, key, arguments):
    if arguments:
        value = arguments[0]
    elif context.vm.allow_extensions and type(context.vm.variables) is dict:
        value = context.vm.variables.get(key)
    else:
        return None
    return value if type(value) is CapturedRunCallback else None


def resolve_captured(context, value, *, argument_count=None):
    if (type(value.owner) is not ReferenceType or value.owner() is not context.vm
            or type(value.key) is not str or value.key not in NAMES
            or type(value.service) is not HostFunction):
        raise BoundaryViolation('captured RunCallback belongs to a different interpreter')
    return bind(context, value.key, value.service, argument_count=argument_count)


def _owner(context):
    from yadinassi.runtime import Interpreter

    vm = getattr(context, 'vm', None)
    if type(vm) is not Interpreter or vm._configuration_runtime is not None or vm.database_context is not None:
        raise ValueError('ВыполнитьОбработкуОповещения требует текущий модуль')
    if not vm._has_module_context:
        raise ValueError('ВыполнитьОбработкуОповещения недоступно в подпрограмме без контекста')
    if vm.execution_context != 'client' or getattr(context, '_server_side', False):
        raise ValueError('ВыполнитьОбработкуОповещения поддерживается только на клиенте')
    return vm


def _registration(context, vm, key, service):
    from .python_direct_services import builtin_binding

    snapshot = getattr(vm, '_builtin_functions', None)
    entry = None if snapshot is None else snapshot.get(key)

    def canonical():
        if (context.vm is not vm or context._services is not vm.functions or vm.functions.get(key) is not service
                or (snapshot is not None and not builtin_binding(service, entry))
                or service.function is not run_callback_marker or service.returns_value is not True
                or type(service.reference_parameters) is not frozenset or service.reference_parameters):
            raise BoundaryViolation('canonical RunCallback service changed')
    return canonical


def _arity():
    raise TypeError('ВыполнитьОбработкуОповещения ожидает от 1 до 2 аргументов')


def callback_actuals(bound, *values):
    """Callback values use fresh temporary slots for declared ByRef parameters."""
    from yadinassi.execution.codegen.direct_collections import _Cell
    actuals = []
    for index, value in enumerate(values):
        if type(value) is not Reference and bound.requires_reference(index):
            cell = _Cell(value)
            value = Reference(cell.get, cell.set)
        actuals.append(value)
    return actuals


def bind(context, key, service, *, argument_count):
    vm = _owner(context)
    if argument_count is not None and not 1 <= argument_count <= 2:
        _arity()
    canonical = _registration(context, vm, key, service)
    canonical()

    def invoke(description, result=None):
        context._before('call', key)
        context._check_effect()
        _owner(context)
        canonical()
        if type(description) is not CallbackDescription:
            raise TypeError('ВыполнитьОбработкуОповещения: ожидается ОписаниеОповещения')
        name, target, extra = (description.procedure_name, description.module,
                               description.additional_parameters)
        if type(name) is not str or not name or target is None:
            raise ValueError('ОписаниеОповещения: не заданы имя процедуры и модуль')
        # Callbacks transfer values, never caller storage locations. Mutable
        # data keeps its identity, but a host Reference is not a BSL value.
        if type(result) is Reference or type(extra) is Reference:
            raise TypeError('ВыполнитьОбработкуОповещения: ожидается значение, не ссылка на переменную')
        # This is the same ready/owned/exported routine gateway as ThisObject.F.
        # A procedure is allowed: RunCallback itself returns Undefined.
        call = context.resolve_callback_target(target, name, require_value=False, argument_count=2, _return_to_caller=True)
        return call(*callback_actuals(call, result, extra))

    def omissions(bound, positions, count):
        if count != 2 or positions != (1,):
            from yadinassi.execution.codegen.direct_collections import _host_omission_error
            _host_omission_error()
        return bound, {1: None}

    invoke.requires_reference = lambda index: False
    invoke.prepare_omissions = omissions
    return invoke


class StaticCallbackAdmission:
    """Client and registration boundary for a passive callback description."""
    __slots__ = ('admission',)

    def __init__(self, boundary, alias, *, too_many_omissions=False):
        from .python_direct_services import StaticClassAdmission

        vm = boundary.vm
        if not vm.allow_extensions and not boundary._verify_context:
            boundary._check_builtin_registry_entry(vm.types, vm._builtin_types, alias)
        self.admission = StaticClassAdmission(boundary, alias, callback_description_marker)
        if getattr(boundary, '_server_side', False):
            raise ValueError('ОписаниеОповещения поддерживается только на клиенте')
        if too_many_omissions:
            raise TypeError('ОписаниеОповещения ожидает от 0 до 5 аргументов')

    def arguments(self, *actuals):
        admission = self.admission
        if admission.boundary._verify_context:
            admission.boundary._check()
        return admission.arguments(*actuals)


# Configured commands keep the existing named export binding as their only call route.
CONSTRUCTORS = ('callbackdescription', 'описаниеоповещения')


@dataclass(frozen=True, slots=True, eq=False, init=False)
class _ConfiguredCallback:
    owner: object
    name: str | None
    module_name: str | None
    receiver: object
    extra: object


    def __init__(self, admission, *args):
        admission.check()
        description = construct(*args)
        scope = admission.boundary._command_scope
        extra = description.additional_parameters
        scope.values((extra,))
        receiver = description.module
        if type(receiver) is str:
            module_name, receiver = receiver.casefold(), None
        elif receiver is None:
            module_name = None
        else:
            record = scope.module_bindings.get(id(receiver))
            if record is None or record[1] is not receiver or record[0][1] != 'client':
                raise BoundaryViolation('callback requires a named client common module')
            module_name = record[0][0]
        object.__setattr__(self, 'owner', ref(scope.app))
        object.__setattr__(self, 'name', description.procedure_name)
        object.__setattr__(self, 'module_name', module_name)
        object.__setattr__(self, 'receiver', receiver)
        object.__setattr__(self, 'extra', extra)


def is_configured_description(value):
    return type(value) is _ConfiguredCallback


def _configured_binding(boundary, key, marker, *, constructor=False):
    from .python_direct_services import builtin_binding

    owner = boundary.owner
    registry, snapshot = ((owner.types, owner._builtin_types) if constructor
                          else (owner.functions, owner._builtin_functions))
    service = registry.get(key)
    entry = snapshot.get(key)

    def check():
        boundary._check()
        current = owner.types if constructor else owner.functions
        if (current is not registry or registry.get(key) is not service
                or not builtin_binding(service, entry) or service.function is not marker
                or owner.execution_context != 'client' or not owner._has_module_context):
            raise BoundaryViolation('configuration callback requires its canonical client service')
    check()
    return check


class ConfiguredCallbackAdmission:
    __slots__ = ('boundary', 'check')

    def __init__(self, boundary, key, count):
        self.boundary = boundary
        self.check = _configured_binding(boundary, key, callback_description_marker,
                                         constructor=True)
        if count is not None and not 0 <= count <= 5:
            raise TypeError('ОписаниеОповещения ожидает от 0 до 5 аргументов')


def configured_constructor(boundary, key, count):
    admission = ConfiguredCallbackAdmission(boundary, key, count)
    return lambda *args: _ConfiguredCallback(admission, *args)


def configured_runner(boundary, key, count):
    check = _configured_binding(boundary, key, run_callback_marker)
    if count is not None and count not in (1, 2):
        raise TypeError('ВыполнитьОбработкуОповещения ожидает от 1 до 2 аргументов')
    scope = boundary._command_scope

    def invoke(description, result=None):
        check()
        if not is_configured_description(description):
            raise TypeError('ВыполнитьОбработкуОповещения: ожидается ОписаниеОповещения')
        if type(description.owner) is not ReferenceType or description.owner() is not scope.app:
            raise BoundaryViolation('callback belongs to another configuration')
        name, module_name, extra = description.name, description.module_name, description.extra
        if type(name) is not str or not name or type(module_name) is not str or not module_name:
            raise ValueError('ОписаниеОповещения: не заданы имя процедуры и модуль')
        scope.values((result, extra))
        module = boundary.external_get(module_name)
        if description.receiver is not None and module is not description.receiver:
            raise BoundaryViolation('callback module binding changed')
        binding = scope.module_bindings.get(id(module))
        if binding is None or binding[0] != (module_name, 'client') or binding[1] is not module:
            raise BoundaryViolation('callback requires a named client common module')
        if module.routine(name).is_async:
            raise ValueError('ОписаниеОповещения требует синхронную подпрограмму')
        operation = boundary.resolve_configuration_member_call(
            module, name, require_value=False, argument_count=2)
        return operation(result, extra)

    return invoke

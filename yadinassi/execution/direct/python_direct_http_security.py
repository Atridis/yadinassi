"""Standalone owned HTTP settings. No certificate store, file or network operations."""

from decimal import Decimal
from weakref import ref

from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
from yadinassi.http.http_security import (
    BSLInternetProxy as _PROXY,
    BSLOSCertificationAuthorityCertificates as _OS_CA,
    BSLOpenSSLSecureConnection as _TLS,
)
from yadinassi.types.values import HostFunction


CONSTRUCTORS = {
    'internetproxy': _PROXY, 'интернетпрокси': _PROXY,
    'oscertificationauthoritycertificates': _OS_CA,
    'сертификатыудостоверяющихцентровос': _OS_CA,
    'opensslsecureconnection': _TLS, 'защищенноесоединениеopenssl': _TLS,
}
TYPE_IDS = frozenset(map(id, CONSTRUCTORS.values()))
_OWNERS = {}
_TLS_READ = _TLS.get_member
_TLS_FIELDS = frozenset((
    'clientcertificate', 'сертификатклиента',
    'certificationauthoritycertificates', 'сертификатыудостоверяющихцентров',
))
_PROXY_SET = _PROXY.set
_PROXY_METHODS = {
    alias: method for aliases, method in (
        (('set', 'установить'), _PROXY_SET),
        (('server', 'сервер'), _PROXY.server),
        (('port', 'порт'), _PROXY.port),
        (('user', 'пользователь'), _PROXY.user),
        (('password', 'пароль'), _PROXY.password),
        (('useosauthentication', 'использоватьаутентификациюос'), _PROXY.use_os_authentication),
    ) for alias in aliases
}
_PROXY_HOLES = frozenset((2, 3, 4, 5))


def _standalone(boundary):
    from yadinassi.runtime import Interpreter

    vm = boundary.vm
    if (type(vm) is not Interpreter or vm.execution_context != 'client' or getattr(vm, 'application', None) is not None
            or vm.database_context is not None or vm._configuration_runtime is not None):
        raise BoundaryViolation('HTTP settings require a standalone interpreter')
    return vm._family_owner


def _owned(value, family):
    entry = _OWNERS.get(id(value))
    if entry is None or entry[0]() is not value or entry[1]() is not family:
        raise BoundaryViolation('foreign HTTP settings')


def _remember(value, family):
    identity = id(value)

    def forget(dead):
        entry = _OWNERS.get(identity)
        if entry is not None and entry[0] is dead:
            del _OWNERS[identity]

    _OWNERS[identity] = ref(value, forget), ref(family)
    return value


def _admit(boundary, name, factory, kind, *, require_value, allow_references=False):
    _standalone(boundary)
    boundary._check_effect()
    if type(factory) is not HostFunction or factory.function is not kind:
        raise BoundaryViolation('HTTP settings constructor requires canonical registration')
    boundary._validate_host_function(factory, require_value, allow_references)
    return boundary, name, factory, kind


def prepare_settings_context(boundary, name, kind):
    vm = boundary.vm
    if not vm.allow_extensions:
        boundary._check_builtin_registry_entry(vm.types, vm._builtin_types, name)
    return _admit(boundary, name, vm.types.get(name), kind, require_value=True)


_NO_AUTHORITY = object()


def check_settings_context(context, authority=_NO_AUTHORITY):
    boundary, name, factory, kind = context
    boundary._before('call_value', name)
    if not boundary._verify_context:
        boundary._check_effect()
    family = _standalone(boundary)
    if boundary.vm.types.get(name) is not factory or factory.function is not kind:
        raise BoundaryViolation('HTTP settings constructor binding changed')
    if authority is not _NO_AUTHORITY:
        if type(authority) is not _OS_CA:
            raise ValueError('TLS: явно укажите сертификаты УЦ ОС')
        _owned(authority, family)
    return family


def publish_settings(settings, owner):
    _remember(settings, owner)


def constructor(boundary, name, factory, *, require_value=False, allow_references=False, **unused):
    kind = CONSTRUCTORS[name]
    context = _admit(boundary, name, factory, kind,
                     require_value=require_value, allow_references=allow_references)

    def create(*args):
        family = check_settings_context(context, args[1] if kind is _TLS and len(args) == 2 else _NO_AUTHORITY)
        return _remember(kind(*args), family)

    if kind is _TLS:
        def prepare_omissions(bound, positions, count):
            if count != 2 or positions != (0,):
                raise TypeError('TLS: пропущен обязательный аргумент')
            return bound, {0: None}
        create.prepare_omissions = prepare_omissions
    if allow_references:
        create.requires_reference = lambda index: False
    return create


def get(boundary, value, name):
    family = _standalone(boundary)
    boundary._check_effect()
    _owned(value, family)
    if type(value) is not _TLS or name.casefold() not in _TLS_FIELDS:
        raise ValueError('Поле объекта не обнаружено: ' + name)
    result = _TLS_READ(value, name)
    if result is not None:
        if type(result) is not _OS_CA:
            raise BoundaryViolation('HTTP settings authority changed')
        _owned(result, family)
    return result


def direct_proxy_method(value, name, returns_value):
    from yadinassi.execution.codegen.native_targets import current_resource_boundary
    boundary = current_resource_boundary()
    if boundary is None:
        raise BoundaryViolation('HTTP settings require active standalone execution')
    return resolve(boundary, value, name, require_value=returns_value)


class ConnectionOptions:
    """An authority witness for an HTTP connection, not its constructor."""
    __slots__ = ('boundary', 'registry', 'alias', 'entry', 'cls')

    def __init__(self, boundary, alias, cls):
        registry = boundary.vm.types
        entry = registry.get(alias)
        if not boundary.vm.allow_extensions:
            boundary._check_builtin_registry_entry(registry, boundary.vm._builtin_types, alias)
        if type(entry) is not HostFunction or entry.function is not cls:
            raise BoundaryViolation('HTTP connection requires canonical registration')
        boundary._validate_host_function(entry, require_value=True)
        self.boundary, self.registry, self.alias, self.entry, self.cls = boundary, registry, alias, entry, cls

    def check(self, proxy, tls):
        boundary = self.boundary
        if boundary.vm.allow_extensions:
            boundary._check_effect()
        boundary._before('call_value', self.entry.name.casefold())
        if (boundary.vm.types is not self.registry or self.registry.get(self.alias) is not self.entry
                or self.entry.function is not self.cls):
            raise BoundaryViolation('HTTP connection constructor changed during argument evaluation')
        check_connection_settings(boundary, proxy, tls)


def check_connection_settings(boundary, proxy, tls):
    if type(proxy) is _PROXY:
        _owned(proxy, _standalone(boundary))
    if type(tls) is _TLS:
        _owned(tls, _standalone(boundary))


def resolve(boundary, value, name, *, require_value=False, omitted=()):
    family = _standalone(boundary)
    boundary._check_effect()
    _owned(value, family)
    key = name.casefold()
    method = _PROXY_METHODS.get(key) if type(value) is _PROXY else None
    if method is None:
        raise ValueError('Метод объекта не обнаружен: ' + name)
    if require_value and method is _PROXY_SET:
        raise TypeError('Процедура не возвращает значение: ' + name)
    if omitted and (method is not _PROXY_SET or any(index not in _PROXY_HOLES for index in omitted)):
        raise TypeError('Пропущен обязательный аргумент настройки прокси')

    def invoke(*args):
        boundary._before('call_value', key)
        if not boundary._verify_context:
            boundary._check_effect()
        _owned(value, _standalone(boundary))
        if method is _PROXY_SET and len(args) >= 3 and args[2] is not None:
            # Keep the shared stream number parser's type comparisons inert.
            kind = type(args[2])
            if kind is not int and kind is not Decimal:
                raise ValueError('Двоичные данные: недопустимое целое число')
        return method(value, *args)

    return invoke

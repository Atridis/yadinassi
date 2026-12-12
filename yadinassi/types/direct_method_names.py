"""Namespace used for methods exposed to generated BSL calls."""


class DirectMethodNames:
    __slots__ = ()

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        # Read the class dictionary without calling the host metaclass.
        lookup = type.__dict__['__dict__'].__get__(cls, type).get('__getattribute__')
        if lookup is None:
            return

        def host_lookup(receiver, name):
            # A Python override is not a BSL method binding. Block the
            # reserved names before invoking the host's attribute hook.
            if name.startswith(('_bsl_value_', '_bsl_proc_')):
                from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
                raise BoundaryViolation('BSL method requires a canonical native receiver')
            return lookup(receiver, name)

        type.__setattr__(cls, '__getattribute__', host_lookup)

    def __getattr__(self, name):
        if name.startswith('_bsl_value_'):
            procedure = '_bsl_proc_' + name.removeprefix('_bsl_value_')
            if procedure in vars(type(self)):
                raise TypeError('Процедура не возвращает значение')
        if name.startswith('_bsl_'):
            raise ValueError('Метод или свойство не найдено: ' + name.split('_', 3)[-1])
        raise AttributeError(name)



class _UnavailableNativeMethod:
    __slots__ = ()

    def __get__(self, receiver, owner=None):
        if receiver is None:
            return self
        from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
        raise BoundaryViolation('BSL method requires a canonical native receiver')


_NONCANONICAL = _UnavailableNativeMethod()


def exclude_inherited_native_methods(subclass, native):
    """Keep exact-class BSL methods out of Python subclass method tables.

    Do this when the host defines the subclass, not on every BSL call.
    Plain Python methods stay inherited. This is not a sandbox for host code.
    """
    for name in vars(native):
        if name.startswith(('_bsl_value_', '_bsl_proc_')):
            setattr(subclass, name, _NONCANONICAL)

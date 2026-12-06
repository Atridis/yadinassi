"""An explicit notification invocation, not a generic builtin fallback."""
from yadinassi.execution.direct.python_direct_callback import NAMES, bind, capture
from ..direct_python_ast import call, literal, name


def _bind(context, key, count):
    return bind(context, key, context._services.get(key), argument_count=count)


def lower(emit, key, arguments):
    # test_json_handlers_interoperate_with_normal_callbacks and callback
    # runtime tests need the actual registered notification owner.
    if key not in NAMES:
        return None
    target = call('_BindNotification', name('_C'), literal(key), literal(len(arguments)))
    return emit.bound_call(target, arguments, emit.omissions(arguments))


def lower_reference(emit, key):
    if (emit.owned or key not in NAMES or key in emit.routines
            or key in emit.persistent_services or key in emit.server_services):
        return None
    import ast as p
    # A supplied module value remains a variable, not a captured builtin.
    bound = p.Compare(left=literal(key), ops=[p.In()], comparators=[name('_S')])
    return p.IfExp(test=bound, body=emit.var(key),
                   orelse=call('_CaptureNotification', name('_C'), literal(key)))


def _bind_choice(context, value, count, want_value):
    from yadinassi.collections.value_lists import BSLValueList
    from yadinassi.execution.direct.python_direct_configuration import ConfigurationBoundary

    if type(value) is not BSLValueList or not isinstance(context, ConfigurationBoundary):
        raise ValueError('ShowChooseItem requires an application-owned client dispatch')
    if not 1 <= count <= 3:
        raise TypeError('ShowChooseItem expects 1 to 3 arguments')
    return ConfigurationBoundary._bind_value_selection(context, value, 'ShowChooseItem', want_value, ())


HELPERS = {'_BindNotification': _bind, '_CaptureNotification': capture,
           '_BindValueListChoice': _bind_choice}

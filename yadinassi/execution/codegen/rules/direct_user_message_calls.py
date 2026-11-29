"""Only concrete UserMessage effects and their retained method values."""
from ..direct_python_ast import call, literal, name
from yadinassi.execution.direct.python_direct_user_messages import bind_message_operation, bind_captured_message

HELPERS = {'_MessageOperation': bind_message_operation, '_CapturedUserMessage': bind_captured_message}


def _effect(emit, helper, receiver, operation, arguments, want_value, omitted):
    bound = call(helper, name('_C'), receiver, literal(operation),
                 require_value=literal(want_value), omitted=literal(tuple(omitted)))
    # Both concrete operations refuse holes before evaluating other actuals.
    return call(bound, *(emit.expr(arg) for arg in arguments)) if not omitted else call(bound)


def member(emit, receiver, operation, arguments, want_value, omitted):
    if emit.catalog_budget or operation not in ('message', 'setdata'):
        return None
    return _effect(emit, '_MessageOperation', emit.expr(receiver), operation,
                   arguments, want_value, omitted)


def stored(emit, key, display, arguments, want_value):
    if key in emit.plain_builtin_names:
        return None
    # A stored message method is a narrow exception to unregistered calls:
    # arbitrary Python callables still do not get an execution capability.
    return _effect(emit, '_CapturedUserMessage', emit.var(key), display, arguments,
                   want_value, emit.omissions(arguments))

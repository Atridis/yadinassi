"""Concrete UserMessage effects and the supported retained operations."""
from ..direct_python_ast import call, literal, name
from yadinassi.execution.direct.python_direct_user_messages import bind_message_operation, captured as captured_message
from yadinassi.execution.direct.python_direct_callback import CapturedRunCallback, resolve_captured
from yadinassi.execution.direct.python_direct_fill import bind_retained_fill
from yadinassi.types.values import BSLFixedArray, HostFunction
from types import MethodType

def _bind_saved_operation(context, value, name, *, require_value=False, omitted=(), argument_count):
    if type(value) is CapturedRunCallback:
        bound = resolve_captured(context, value, argument_count=argument_count)
        if omitted:
            from ..direct_collections import _host_omission_error
            _host_omission_error()
        return bound
    if type(value) is HostFunction and type(value.function) is MethodType:
        from yadinassi.streams.text_documents import BSLTextDocument
        if type(value.function.__self__) is BSLTextDocument:
            from ..direct_collections import _host_omission_error
            from yadinassi.execution.direct.source.python_direct_source_resources import captured
            if omitted:
                _host_omission_error()
            return captured(context, value, require_value=require_value,
                            argument_count=argument_count)
        from yadinassi.execution.direct.python_direct_plain_array import PlainArray
        if type(value.function.__self__) is PlainArray:
            from yadinassi.execution.direct.python_direct_plain_array import bind_array_method
            return bind_array_method(context, value, require_value=require_value, omitted=omitted)
        if type(value.function.__self__) is BSLFixedArray:
            from ..direct_collections import _host_omission_error
            from yadinassi.execution.direct.python_direct_fixed_find import captured
            if omitted:
                _host_omission_error()
            bound = captured(context, value, require_value=require_value)
            if bound is not None:
                return bound
    bound = captured_message(context, value, require_value=require_value, omitted=omitted)
    if bound is not None:
        return bound
    if type(value) is HostFunction and getattr(context, '_restrict_python_extensions', False):
        bound = bind_retained_fill(context, value, require_value=require_value,
                                   omitted=omitted, argument_count=argument_count)
        if bound is not None:
            return bound
        if omitted:
            from ..direct_collections import _host_omission_error
            _host_omission_error()
        # A call through a stored method must carry its runtime provenance.
        # Unrelated Python wrappers still cannot be invoked without opt-in.
        return context.resolve_extension_value(value, require_value=require_value)
    raise TypeError('Значение не является функцией: ' + name)


HELPERS = {'_MessageOperation': bind_message_operation, '_BindSavedOperation': _bind_saved_operation}


def _effect(emit, helper, receiver, operation, arguments, want_value, omitted, **contract):
    bound = call(helper, name('_C'), receiver, literal(operation),
                 require_value=literal(want_value), omitted=literal(tuple(omitted)), **contract)
    # UserMessage operations refuse holes before evaluating any actuals.
    return call(bound, *(emit.expr(arg) for arg in arguments)) if not omitted else call(bound)


def member(emit, receiver, operation, arguments, want_value, omitted, *, receiver_ast=None):
    if emit.catalog_budget or operation not in ('message', 'setdata'):
        return None
    return _effect(emit, '_MessageOperation', emit.expr(receiver) if receiver_ast is None else receiver_ast, operation,
                   arguments, want_value, omitted)


def stored(emit, key, display, arguments, want_value):
    if key in emit.plain_builtin_names:
        return None
    # Only explicit retained operations are callable by value. The binder
    # rejects holes except in the supported optional positions of Fill.
    omitted = emit.omissions(arguments)
    bound = call('_BindSavedOperation', name('_C'), emit.var(key), literal(display),
                 require_value=literal(want_value), omitted=literal(omitted),
                 argument_count=literal(len(arguments)))
    return call(bound, *(literal(None) if i in omitted else emit.expr(arg)
                         for i, arg in enumerate(arguments)))

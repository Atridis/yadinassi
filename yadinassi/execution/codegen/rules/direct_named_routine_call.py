"""Names owned by a compiled BSL routine module, not the builtin resolver."""
import ast as p

from yadinassi.execution.direct.python_direct_routines import bind_omissions, resolve
from yadinassi.syntax import ast as b
from ..direct_python_ast import attr, call, literal, name
from .direct_call_lowering import ungroup


def _bind(context, key, want_value, count, omissions, non_names, references):
    module = context.vm._direct_routine_modules.get(key)
    if module is None:
        raise NameError('Переменная или функция не определена: ' + key, name=key)
    on_server = key in module.server_names
    if context._verify_context or (on_server and key not in module.dual_names):
        context._check()
    local_omissions = bool(omissions and not on_server and key not in module.dual_names)
    bound = resolve(context, key, require_value=want_value, argument_count=count,
                    allow_references=references, local_omissions=local_omissions,
                    crossing_omissions=bool(omissions and on_server),
                    non_name_actuals=non_names)
    return bind_omissions(bound) if local_omissions else bound


def _bind_invocation(context, key, want_value, count):
    # The transport owns UI protocol types. A plain CLI must not import them
    # without an actual invocation (test_plain_cli_does_not_import_ui_families).
    from yadinassi.execution.invocation import resolve_direct_invocation

    # test_invocation_port: call arity is rejected before effects, and the
    # transport must own the late reads and reply checks.
    entry = context.vm._direct_invocation_ports.get(key)
    return resolve_direct_invocation(context, key, entry, require_value=want_value, argument_count=count)


def lower(emit, key, actuals, want_value):
    if key in emit.invocation_services:
        target = call('_BindInvocationPort', name('_C'), literal(key), literal(want_value), literal(len(actuals)))
        return emit.bound_call(target, actuals, emit.omissions(actuals), crossing=True)

    # Existing procedures installed into the interpreter, and a known actual
    # server declaration, are evidenced call shapes. No builtin retry.
    if key not in emit.persistent_services and key not in emit.server_services:
        return None
    omitted = emit.omissions(actuals)
    crossing = key in emit.server_services
    references = key in emit.reference_services
    non_names = tuple(i for i, actual in enumerate(actuals)
                      if type(ungroup(actual)) not in (b.Name, b.OmittedArgument))
    target = call('_BindNamedRoutine', name('_C'), literal(key), literal(want_value),
                  literal(len(actuals)), literal(omitted), literal(non_names), literal(references))
    return emit.bound_call(target, actuals, omitted, references=references, crossing=crossing)


HELPERS = {'_BindNamedRoutine': _bind, '_BindInvocationPort': _bind_invocation}


def lower_indexed_manager_export(emit, receiver, member, arguments, omitted, want_value):
    if not (emit.source_dispatch or emit.source_scopes) or type(receiver) is not b.Index:
        return None
    root = receiver.object
    while type(root) is b.Group:
        root = root.expression
    if type(root) is not b.Name or not emit.external(key := root.name.casefold()):
        return None
    from yadinassi.configuration.source_manager_modules import MANAGER_NAMES
    family = MANAGER_NAMES.get(key)
    if family is None:
        return None
    if family in ('Catalog', 'Document'):
        from yadinassi.db.metadata.source_references import _METHODS
        if family == 'Catalog':
            from yadinassi.db.catalog.source_catalog_runtime import _MANAGER_METHODS
        else:
            from yadinassi.db.document.source_document_runtime import _MANAGER_METHODS
        spelling = member.casefold()
        if spelling in _METHODS or spelling in _MANAGER_METHODS:
            return None  # Built-in operations stay concrete methods.

    bound = call(attr(name('_C'), 'resolve_indexed_manager_export'),
                 emit.expr(receiver), literal(family), literal(member),
                 require_value=literal(want_value), argument_count=literal(len(arguments)),
                 allow_references=literal(True))
    return emit.bound_call(bound, arguments, omitted, references=True)

def lower_shadowed_manager_export(emit, receiver, member, arguments, omitted, want_value, local):
    if not emit.source_dispatch or not emit.shadows or type(receiver) not in (b.Attribute, b.Index):
        return None
    owner = ungroup(receiver.object)
    if type(owner) is not b.Name or (key := owner.name.casefold()) not in emit.shadows:
        return None
    from yadinassi.configuration.source_manager_modules import MANAGER_NAMES
    if key not in MANAGER_NAMES:
        return None
    # Before a first assignment (including one skipped by a false branch)
    # this is the declared source namespace. After assignment the ordinary
    # receiver owns the operation. No adapter is installed on that receiver.
    bound = call(attr(name('_C'), 'resolve_source_member'), emit.expr(receiver), literal(member),
                 require_value=literal(want_value), argument_count=literal(len(arguments)),
                 allow_references=literal(True))
    return p.IfExp(
        test=p.Compare(left=emit.var(key), ops=[p.Is()], comparators=[name('_Unset')]),
        body=emit.bound_call(bound, arguments, omitted, references=True, crossing=True, shapes=True),
        orelse=local())

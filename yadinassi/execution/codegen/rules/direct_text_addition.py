"""String-left addition within a straight-line sequence."""
import ast as p

from yadinassi.syntax import ast as b

from yadinassi.text.strings import _WHITESPACE
from ..direct_python_ast import call
from .direct_scalar_lowering import _SURROGATE, scalar_literal_addend


_TEXT = object()
_BUILTIN_TEXT = object()
_UTF16_TEXT = object()
_POSSIBLE_TEXT = object()


def _intrinsic(node, name):
    return type(node) is p.Call and type(node.func) is p.Name and node.func.id == name


def _field_is_text(node, facts):
    if type(node) is not p.Subscript or not _intrinsic(node.value, '_PropertyReceiver'):
        return False
    receiver = node.value.args[1]
    if type(receiver) is not p.Name:
        return False
    fields = facts.get(receiver.id)
    return type(fields) is frozenset and node.slice.value.casefold() in fields


def forwarded_value_parameter(body, params):
    # A local call that returns a Val parameter can carry a string across
    # an otherwise direct call. Do not change the call or its return value.
    if body and type(body[-1]) is b.Return:
        value = body[-1].value
        while type(value) is b.Group:
            value = value.expression
        if type(value) is b.Name:
            key = value.name.casefold()
            return next((i for i, p in enumerate(params)
                         if p.by_value and p.name.casefold() == key), None)
    return None


def is_string_literal(expression):
    return type(expression) is b.Literal and type(expression.value) is str


def returns_literal_text(body):
    # A literal return, or a literal assigned immediately before its return.
    # Do not infer across control flow or rewrite the routine's body.
    if not body or type(body[-1]) is not b.Return:
        return False
    result = body[-1].value
    if len(body) == 1:
        return is_string_literal(result)
    if len(body) != 2 or type(body[0]) is not b.Assign or type(result) is not b.Name:
        return False
    assignment = body[0]
    return (type(assignment.target) is b.Name
            and assignment.target.name.casefold() == result.name.casefold()
            and is_string_literal(assignment.value))


def _field_path(node):
    while type(node) is b.Group:
        node = node.expression
    if type(node) is b.Attribute and type(node.object) is b.Name:
        return node.object.name.casefold(), node.name.casefold()
    return None


def loop_string_fields(body):
    fields = set()
    pending = [body]
    while pending:
        for statement in pending.pop():
            kind = type(statement)
            if kind is b.Assign and type(statement.target) is b.Attribute:
                if is_string_literal(statement.value):
                    field = _field_path(statement.target)
                    if field is not None:
                        fields.add(field)
            elif kind is b.If:
                pending.append(statement.otherwise)
                pending.extend(branch for _, branch in statement.branches)
            elif kind is b.Try:
                pending.extend((statement.body, statement.handler))
            elif kind in (b.For, b.ForEach, b.While):
                pending.append(statement.body)
    return fields


def recurring_field_addition(emit, node, left, right):
    # A field that receives a String in this loop can be numeric on one
    # iteration and text on the next. Adapt +, not the receiver lookup.
    if (emit.loop_string_fields and _field_path(node.left) in emit.loop_string_fields):
        return call('_ExtensionAdd', left, right)
    return None


def _text_fact(node, facts):
    if type(node) is p.Constant and type(node.value) is str:
        return _UTF16_TEXT if _SURROGATE(node.value) else _TEXT
    if type(node) is p.Name:
        return facts.get(node.id)
    if getattr(node, 'bsl_local_text_result', False):
        return _POSSIBLE_TEXT
    if getattr(node, 'bsl_utf16_units', False):
        return _UTF16_TEXT
    if getattr(node, 'bsl_text_result', False):
        return _BUILTIN_TEXT
    argument = getattr(node, 'bsl_forwarded_actual', None)
    if argument is not None and _text_fact(argument, facts) in (_TEXT, _BUILTIN_TEXT, _UTF16_TEXT, _POSSIBLE_TEXT):
        return _POSSIBLE_TEXT
    if _field_is_text(node, facts):
        return _UTF16_TEXT
    return None


def _additions(node, facts):
    """Use the same exception at every + in this expression, in operand order."""
    if _intrinsic(node, '_String'):
        node.args[0] = _additions(node.args[0], facts)[0]
        node.args[1] = _additions(node.args[1], facts)[0]
        return node, _UTF16_TEXT
    if type(node) is not p.BinOp or type(node.op) is not p.Add:
        fact = _text_fact(node, facts)
        simple = (type(node) in (p.Constant, p.Name) or scalar_literal_addend(node)
                  or type(node) is p.Call and fact is not None and all(
                      type(argument) is p.Constant for argument in node.args))
        if not simple:
            facts.clear()  # Don't carry earlier bindings past effectful operands.
        return node, fact
    left, left_fact = _additions(node.left, facts)
    right, right_fact = _additions(node.right, facts)
    node.left, node.right = left, right
    if left_fact is _POSSIBLE_TEXT:
        # test_dynamic_add_evaluates_operands_once_in_order: a BSL call can
        # change the Val parameter before return. Adapt just the String result.
        return p.copy_location(call('_ExtensionAdd', left, right), node), _POSSIBLE_TEXT
    if left_fact is _TEXT and right_fact is _TEXT:
        return node, _TEXT
    if (left_fact is _TEXT or left_fact is _UTF16_TEXT
            or left_fact is _BUILTIN_TEXT and scalar_literal_addend(right)):
        return p.copy_location(call('_String', left, right), node), _UTF16_TEXT
    facts.clear()  # Plain Python addition can invoke user code.
    return node, None


def apply(statements, facts):
    """Track names and fresh literal Structure fields within one block only."""
    if len(statements) != 1:
        facts.clear()
        return
    statement = statements[0]
    if type(statement) in (p.Return, p.Expr):
        statement.value = _additions(statement.value, facts)[0]
        facts.clear()
        return
    if (type(statement) is not p.Assign or len(statement.targets) != 1
            or type(statement.targets[0]) is not p.Name):
        facts.clear()
        return
    target = statement.targets[0].id
    value = statement.value
    if (_intrinsic(value, '_Structure') and value.args
          and type(value.args[0]) is p.Constant and type(value.args[0].value) is str
          and all(type(item) is p.Constant for item in value.args[1:])):
        keys = (part.strip(_WHITESPACE) for part in value.args[0].value.split(','))
        fields = {
            key.casefold(): i + 1 < len(value.args) and type(value.args[i + 1].value) is str
            for i, key in enumerate(key for key in keys if key)
        }
        fact = frozenset(key for key, is_text in fields.items() if is_text)
    else:
        statement.value, fact = _additions(value, facts)
    if fact is None:
        facts.pop(target, None)
    else:
        facts[target] = fact

def session_writes(nodes):
    """Track command writes and an initial self-update of a session name."""
    names, self_updates = set(), set()
    for node in nodes:
        kind = type(node)
        if kind is b.Assign and type(node.target) is b.Name:
            key = node.target.name.casefold()
            value = node.value
            while type(value) is b.Group:
                value = value.expression
            if key not in names and type(value) is b.Binary and value.operator == '+':
                left = value.left
                while type(left) is b.Group:
                    left = left.expression
                if type(left) is b.Name and left.name.casefold() == key:
                    # test_later_execution_observes_changed_state_type: the
                    # assignment's read takes place before its first store.
                    self_updates.add(id(value))
            names.add(key)
        elif kind is b.For or kind is b.ForEach:
            names.add(node.name.casefold())
        elif kind is b.Var:
            names.update(key.casefold() for key in node.names)
    return names, self_updates


def needs_session_addition(emit, node, left):
    if emit.session_writes is None or emit.in_routine or type(left) is not p.Name:
        return False
    writes, self_updates = emit.session_writes
    return (left.id not in emit.module_declarations
            and (left.id not in writes or id(node) in self_updates))


def session_argument_may_call_python(emit, argument):
    """A direct Val binding can receive an object from the live Python session."""
    if emit.session_writes is None or emit.in_routine or type(argument) is not p.Name:
        return False
    writes, _ = emit.session_writes
    return argument.id not in writes and argument.id not in emit.module_declarations


def session_addition(left, right):
    # The same prepared command can receive a Number, ordinary String or
    # UTF-16 units from an earlier command. Do not snapshot that type.
    return call('_ExtensionAdd', left, right)


def adapt_python_result_parameters(definition, parameters):
    """Apply the Python-effect addition rule at a direct Val binding."""
    if not parameters:
        return
    nodes = tuple(p.walk(definition))
    # Evaluate/Execute may also write a name without a Python assignment.
    if any(type(node) is p.Name and node.id in ('_Eval', '_Execute') for node in nodes):
        return
    receiving = parameters - {node.id for node in nodes
                              if type(node) is p.Name and type(node.ctx) is p.Store}
    if not receiving:
        return

    class Addition(p.NodeTransformer):
        def visit_BinOp(self, node):
            self.generic_visit(node)
            if type(node.op) is p.Add and type(node.left) is p.Name and node.left.id in receiving:
                return p.copy_location(call('_ExtensionAdd', node.left, node.right), node)
            return node

    Addition().visit(definition)

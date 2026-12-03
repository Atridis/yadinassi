"""Straight-line string-left addition; no dynamic operator fallback."""
import ast as p

from yadinassi.text.strings import _WHITESPACE
from ..direct_python_ast import call
from .direct_scalar_lowering import _SURROGATE, scalar_literal_addend


_TEXT = object()
_BUILTIN_TEXT = object()
_UTF16_TEXT = object()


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


def apply(statements, facts):
    """Track names and fresh literal Structure fields within one block only."""
    if len(statements) != 1 or type(statements[0]) is not p.Assign:
        facts.clear()
        return
    assignment = statements[0]
    if len(assignment.targets) != 1 or type(assignment.targets[0]) is not p.Name:
        facts.clear()
        return
    target = assignment.targets[0].id
    value = assignment.value

    if type(value) is p.Constant:
        fact = None if type(value.value) is not str else (
            _UTF16_TEXT if _SURROGATE(value.value) else _TEXT)
    elif type(value) is p.Name:
        fact = facts.get(value.id)
    elif getattr(value, 'bsl_utf16_units', False) or getattr(value, 'bsl_text_result', False):
        # Only canonical calls carry these tags. Nested actuals might mutate
        # other bindings; they cannot alter the builtin's own result type.
        if any(type(argument) is not p.Constant for argument in value.args):
            facts.clear()
        fact = _UTF16_TEXT if getattr(value, 'bsl_utf16_units', False) else _BUILTIN_TEXT
    elif (_intrinsic(value, '_Structure') and value.args
          and type(value.args[0]) is p.Constant and type(value.args[0].value) is str
          and all(type(item) is p.Constant for item in value.args[1:])):
        keys = (part.strip(_WHITESPACE) for part in value.args[0].value.split(','))
        fields = {
            key.casefold(): i + 1 < len(value.args) and type(value.args[i + 1].value) is str
            for i, key in enumerate(key for key in keys if key)
        }
        fact = frozenset(key for key, is_text in fields.items() if is_text)
    elif type(value) is p.BinOp and type(value.op) is p.Add:
        left, right = value.left, value.right
        literal_addend = scalar_literal_addend(right)
        simple_right = type(right) in (p.Constant, p.Name) or literal_addend
        left_fact = facts.get(left.id) if type(left) is p.Name else None
        if left_fact is _TEXT and (
                type(right) is p.Name and facts.get(right.id) is _TEXT
                or type(right) is p.Constant and type(right.value) is str and not _SURROGATE(right.value)):
            # Neither operand can need coercion or surrogate repair.
            fact = _TEXT
        elif (_field_is_text(left, facts)
                or simple_right and (left_fact is _TEXT or left_fact is _UTF16_TEXT)
                or left_fact is _BUILTIN_TEXT and literal_addend):
            assignment.value = p.copy_location(call('_String', left, right), value)
            if not simple_right:
                facts.clear()  # The RHS may have effects after the left read.
            fact = _UTF16_TEXT  # An unmatched unit can still be left in the result.
        else:
            facts.clear()
            return
    else:
        facts.clear()
        return

    if fact is None:
        facts.pop(target, None)
    else:
        facts[target] = fact

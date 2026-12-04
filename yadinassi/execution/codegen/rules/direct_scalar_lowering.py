"""Scalar adaptations which differ from ordinary Python operators."""
import ast as p
import re
from decimal import Decimal
from yadinassi.syntax import ast as b
from ..direct_python_ast import call, literal, name
from yadinassi.temporal.dates import _DIRECT_EQUALITY_DATE_STATE

_COMPARISONS = ('=', '<>', '<', '<=', '>', '>=')
_ORDER = {'<': '_Less', '<=': '_LessEqual', '>': '_Greater', '>=': '_GreaterEqual'}
_SURROGATE = re.compile(r'[\ud800-\udfff]').search

# These native calls can return a lone UTF-16 surrogate. Tag only calls already
# bound to the builtin implementation, never a user or runtime-dispatched call.
_UTF16_UNIT_PRODUCERS = frozenset((
    'char', 'символ', 'left', 'лев', 'right', 'прав', 'mid', 'сред',
))


def builtin_result(key, invocation):
    if key in _UTF16_UNIT_PRODUCERS:
        invocation.bsl_utf16_units = True
    elif key in ('string', 'строка'):
        invocation.bsl_text_result = True
    return invocation


def condition(self,x):
    root=x
    while type(root) is b.Group:root=root.expression
    value=self.expr(x)
    if (type(root) is b.Binary and root.operator in (*_COMPARISONS,'AND','OR')
            or type(root) is b.Unary and root.operator=='NOT'
            or type(root) is b.Literal and type(root.value) in (bool,Decimal)):
        return value
    return call('_Truth',value)



def unary(emit, node):
    if node.operator == 'NOT':
        return p.UnaryOp(op=p.Not(), operand=emit.condition(node.operand))
    if type(node.operand) is b.Literal and type(node.operand.value) is Decimal:
        value = node.operand.value
        return emit.literal(value.copy_negate() if node.operator == '-' else value)
    operand = emit.temp()
    capture = p.NamedExpr(target=name(operand, True), value=emit.expr(node.operand))
    integer = p.Compare(left=call('_ValueType', capture), ops=[p.Is()], comparators=[name('_IntegerType')])
    negative = node.operator == '-'
    direct = p.UnaryOp(op=p.USub() if negative else p.UAdd(), operand=name(operand))
    if negative:
        # Unary minus on the whole number zero must retain its reported sign.
        direct = p.IfExp(test=name(operand), body=direct, orelse=name('_NegativeZero'))
    # test_context_independent_sign_and_division: Decimal unary operators
    # round in Python's active context. Its exact sign change must not.
    return p.IfExp(test=integer, body=direct,
                   orelse=call('_DecimalSign', name(operand), literal(node.operator)))


def _text_literal(node):
    return type(node) is p.Constant and type(node.value) is str


def scalar_literal_addend(node):
    """Presentation is needed for literal numbers, booleans and Undefined."""
    return ((type(node) is p.Constant and type(node.value) in (int, bool, type(None)))
            or getattr(node, 'bsl_decimal_literal', False))


def _text_suffix(node):
    # In the native DOM captures (DM-19/DM-31), the ordinary prefix
    # S(value) + ":" is text. Only the following addition needs BSL
    # presentation of a missing attribute, not another field rule.
    return type(node) is p.BinOp and type(node.op) is p.Add and _text_literal(node.right)


def binary(operator, left, right):
    # The exception belongs to + itself, whether used in a statement,
    # call argument or condition (test_default_string_return_is_adapted).
    if operator == '+' and getattr(left, 'bsl_local_text_result', False):
        adapted = call('_ExtensionAdd', left, right)
        adapted.bsl_local_text_result = True
        return adapted
    # test_operand_order_and_close_are_preserved: a registered Python
    # function can produce a String at this exact addition. It still uses
    # BSL presentation, without changing other additions in the routine.
    if operator == '+' and getattr(left, 'bsl_python_result', False):
        return call('_ExtensionAdd', left, right)
    if operator == '+' and _text_literal(left) and _text_literal(right):
        # Raw UTF-16 code units are accepted in source strings. Only those
        # literals need the string adapter; ordinary pairs stay Python +.
        if _SURROGATE(left.value) or _SURROGATE(right.value):
            return call('_String', left, right)
        return None
    if operator == '+' and (
            _text_literal(left)
            or _text_suffix(left) and not _text_literal(right)
            or type(left) is p.Call and (
                getattr(left, 'bsl_utf16_units', False)
                or (getattr(left, 'bsl_text_result', False) and scalar_literal_addend(right))
                or type(left.func) is p.Name and left.func.id == '_String')):
        return call('_String', left, right)
    boolean_edge = _boolean_comparison(operator, left, right)
    if boolean_edge is not None:
        return boolean_edge
    # test_python_direct_array_equality: a pair of lists only exists when
    # neither emitted operand is a Python literal. Keep literal sites direct.
    if operator in ('=', '<>') and not any(type(value) is p.Constant for value in (left, right)):
        return call('_EqualArrays' if operator == '=' else '_UnequalArrays', left, right)
    if operator in _ORDER and not any(
            type(value) is p.Constant and type(value.value) is not str
            for value in (left, right)):
        # A prepared comparison may see a pair of strings on a later run.
        # Keep one small operator-specific call, never an operator lookup in a loop.
        return call(_ORDER[operator], left, right)
    if operator == '/':
        return call('_Divide', left, right)
    if operator == '%':
        return call('_Remainder', left, right)
    return None


_BOOLEAN_COMPARISONS = dict(zip(('=', '<>', '<', '<=', '>', '>='), (
    '_BooleanEqual', '_BooleanUnequal', '_BooleanLess', '_BooleanLessEqual',
    '_BooleanGreater', '_BooleanGreaterEqual',
)))


def _boolean_literal(value):
    return type(value) is p.Constant and type(value.value) is bool


def _known_operand(value):
    return type(value) is p.Constant or getattr(value, 'bsl_decimal_literal', False)


def _boolean_comparison(operator, left, right):
    # test_registered_host_objects_keep_unrelated_equality: do not call a
    # Python object's comparison protocol when BSL compares it to Boolean.
    # test_all_comparison_operand_effects_once_in_order_without_host_hooks:
    # an explicitly registered function can return an opaque value or Boolean.
    name = _BOOLEAN_COMPARISONS.get(operator)
    if name and (
        (_boolean_literal(left) and not _known_operand(right))
        or (_boolean_literal(right) and not _known_operand(left))
        or (getattr(left, 'bsl_python_result', False)
            and getattr(right, 'bsl_python_result', False))
    ):
        return call(name, left, right)
    return None


def _opaque_boolean_pair(left, right):
    lhs, rhs = type(left), type(right)
    if rhs is bool:
        lhs, rhs = rhs, lhs
    # A Date outside the measured range must raise before comparing to
    # any primitive. Keep the Date operator, including its diagnostic.
    return (lhs is bool and rhs is not bool and rhs is not int and rhs is not Decimal
            and rhs is not _DIRECT_EQUALITY_DATE_STATE[0])


def boolean_helpers(equal, unequal, *ordering):
    def boolean_equal(left, right):
        return not _opaque_boolean_pair(left, right) and equal(left, right)

    def boolean_unequal(left, right):
        return _opaque_boolean_pair(left, right) or unequal(left, right)

    def ordered(compare):
        def apply(left, right):
            if _opaque_boolean_pair(left, right):
                raise TypeError('Несовместимые типы при сравнении')
            return compare(left, right)
        return apply

    return dict(zip(_BOOLEAN_COMPARISONS.values(), (boolean_equal, boolean_unequal, *map(ordered, ordering))))

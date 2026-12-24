"""Clean-sheet direct emitter: Python owns control flow and scalar arithmetic."""
import ast as p
from dataclasses import replace
from .rules import direct_goto, direct_call_rules, direct_call_lowering, direct_reference_lowering, direct_flow_lowering
from .rules import direct_routine_lowering, direct_scalar_lowering, direct_object_lowering, direct_constructor_lowering
from .rules import direct_catalog_budget, direct_user_message_calls, direct_member_omissions
from .direct_python_ast import _node, arguments, attr, call, literal, name
from .rules.direct_reference_lowering import SELF_NAMES
from .direct_access_runtime import (bsl_iterable, equal_arrays, metered, owned_index, owned_iterable,
                                    owned_set_index, owns_property_output, read_bracket, unequal_arrays, write_bracket)
from .direct_reference_runtime import (bind_index_reference, cell_actual,
                                       field_reference, fragment_reference, host_reference, indexed_actual,
                                       lexical_reference, member_actual)
from decimal import Decimal
from types import FunctionType

from yadinassi.syntax import ast as b
from .direct_collections import Program, _argument_count_error, _Cell, _host_omission_error, _host_omission_values, _OMITTED_REF
from yadinassi.execution.direct.python_direct_plain_map import PlainMap
from yadinassi.execution.direct.python_direct_plain_array import PlainArray
from .direct_errors import handled_error, parsed_source_lines, reraise_handled
from .direct_structure import _DirectStructure, new_structure
from . import direct_slot_adapters as slots
from yadinassi.execution.direct.python_direct_names import CHARS_ALIASES, DIALOG_ENUM_ALIASES, DIRECT_FIELD_NAMES, NAMES as SYSTEM_NAMES
from yadinassi.types.errors import BSLRuntimeError
from .direct_live_state import UNSET, missing, source_reference, host_reference as live_host_reference, _ForwardReference
from .direct_boundaries import BoundaryViolation, _MISSING as _SERVICE_MISSING
from yadinassi.execution.direct.python_direct_eval import bind_eval
from yadinassi.execution.direct.python_direct_execute import FragmentScope, execute_fragment
from yadinassi.types.values import HostFunction, Reference
from .direct_scalar_semantics import (concatenate, decimal_sign, extension_add, greater, greater_equal,
                                      less, less_equal, presentation, truth)
from yadinassi.execution.direct.python_direct import PythonDirectUnsupported
from yadinassi.execution.direct.python_direct_numbers import _NEGATIVE_ZERO, divide, remainder, public_number
from yadinassi.execution.direct.python_direct_dynamic_new import construct
from yadinassi.execution.direct.python_direct_error_info import raise_arity_error, raise_error


def source_shapes(bound, named):
    prepare=getattr(bound,'prepare_argument_shapes',None)
    if prepare is not None:prepare(named)
    return bound


def unchanged(value):
    return value


_BINARY = {'+': p.Add, '-': p.Sub, '*': p.Mult}
_COMPARE = {'=': p.Eq, '<>': p.NotEq, '<': p.Lt, '<=': p.LtE, '>': p.Gt, '>=': p.GtE}
_MISSING = object()


def self_read(context,state,key):
    return state[key] if key in state else context.current_module()


def self_write(state,key,value):
    if key not in state:raise ValueError('Модульное имя только для чтения: '+key)
    state[key]=value


def self_reference(context,state,key):
    return source_reference(state,key) if key in state else _Cell(context.current_module())


def procedure_value_error(key):
    raise TypeError('Процедура не возвращает значение: '+key)


def nonconstructible(key, missing=False):
    if missing:
        raise TypeError('Тип не определен: '+key)
    raise TypeError('Тип нельзя создать оператором Новый: '+key)
_OP = dict(_Truth=truth, _PublicNumber=public_number, _Divide=divide, _Remainder=remainder, _DecimalSign=decimal_sign,
           _IntegerType=int, _NegativeZero=_NEGATIVE_ZERO,
           _EqualArrays=equal_arrays, _UnequalArrays=unequal_arrays,
           _Less=less, _LessEqual=less_equal, _Greater=greater, _GreaterEqual=greater_equal, _ValueType=type,
           _AdvanceFor=direct_flow_lowering.advance_for_counter, _GotoTransfer=direct_goto.GotoTransfer,_String=concatenate, _ExtensionAdd=extension_add, _Missing=_MISSING, _OmittedRef=_OMITTED_REF, _ServiceMissing=_SERVICE_MISSING, _Unset=UNSET, _Map=PlainMap, _EmptyArray=PlainArray, _Nonconstructible=nonconstructible, _SelfRead=self_read, _SelfWrite=self_write, _SelfRef=self_reference,
           _Recoverable=(ArithmeticError,TypeError,AttributeError,ValueError,IndexError,NameError,RecursionError,BSLRuntimeError),
           _Handled=handled_error, _Reraise=reraise_handled, _Raise=raise_error,
           _RaiseArity=raise_arity_error, _InvalidCallArity=_argument_count_error,
           _ProcedureValue=procedure_value_error, _Presentation=presentation,
           _LexicalRef=lexical_reference, _FragmentRef=fragment_reference, _Eval=bind_eval, _Execute=execute_fragment, _GetAttr=getattr, _SourceShapes=source_shapes, _VarRef=source_reference, _LiveHostRef=live_host_reference, _Cell=_Cell,
           _BindIndexRef=bind_index_reference, _HostRef=host_reference, _IndexedActual=indexed_actual, _MemberActual=member_actual, _CellActual=cell_actual, _Unchanged=unchanged, _ImportedRef=_ForwardReference,
           _Construct=construct, _Array=PlainArray, _Structure=new_structure, _Omissions=_host_omission_values, _InvalidOmissions=_host_omission_error)
_OP.update(direct_call_rules.HELPERS)
_OP.update(direct_scalar_lowering.boolean_helpers(equal_arrays, unequal_arrays, less, less_equal, greater, greater_equal))
_OP.update(_ReferencePair=slots.reference_pair, _SlotReference=slots.slot_reference,
           _IndexPair=slots.index_pair, _FieldPair=slots.field_pair,
           _KeywordPair=slots.keyword_pair, _ExportSlotRoutine=slots.export_slot_routine,
           _MissingSlot=missing, _LocalStorage=slots.LocalStorage,
           _SlotType=type, _HostReferenceType=Reference, _HostStorage=slots.host_storage)


def requires_reference(bound,index):
    test=getattr(bound,'requires_reference',None)
    return test is not None and test(index)


_OP.update(_RequiresReference=requires_reference,_OwnedIndex=owned_index,_OwnedSetIndex=owned_set_index,_Metered=metered,_OwnedIterable=owned_iterable,_BSLIterable=bsl_iterable,_FieldRef=field_reference,_OwnsPropertyOutput=owns_property_output)
from yadinassi.temporal.dates import BSLDate as _DateIndexReceiver


def _reject_date_index_write():
    raise TypeError('Индексирование даты не поддерживается')


_OP.update(_WriteBracket=write_bracket, _ReadBracket=read_bracket,
           _DateIndexReceiver=_DateIndexReceiver, _RejectDateIndexWrite=_reject_date_index_write)
_OP.update(direct_object_lowering.HELPERS)
_OP.update(direct_user_message_calls.HELPERS)
_OP.update(direct_member_omissions.ARITY_HELPERS)
_OP.update(direct_member_omissions.OMISSION_HELPERS)


def bind(template,state):
    # Helpers are closures, never Python names exposed through BSL state.
    # A compiled BSL global has no Python builtin fallback.
    old=dict.get(state,'__builtins__',_MISSING)
    dict.__setitem__(state,'__builtins__',{})
    try:
        return FunctionType(template.__code__,state,closure=template.__closure__)
    finally:
        if old is _MISSING:
            dict.__delitem__(state,'__builtins__')
        else:
            dict.__setitem__(state,'__builtins__',old)


class Emit:
    # The emitter selects direct Python constructs. BSL-specific behavior is
    # attached here by operation, not by running a second generator.
    omissions=staticmethod(direct_call_lowering.omissions)
    local_call=direct_call_lowering.local_call
    service_call=direct_call_lowering.service_call
    bound_call=direct_call_lowering.bound_call
    actual_address=direct_call_lowering.actual_address
    reference=direct_reference_lowering.reference
    address=direct_reference_lowering.address
    fragment_arguments=direct_reference_lowering.fragment_arguments
    address_definitions=direct_reference_lowering.address_definitions
    index=direct_object_lowering.index
    routine=direct_routine_lowering.routine
    condition=direct_scalar_lowering.condition
    block=direct_flow_lowering.block
    loop_condition=direct_flow_lowering.loop_condition
    jump=direct_flow_lowering.jump
    loop_control=direct_flow_lowering.loop_control
    goto_block=direct_flow_lowering.goto_block

    def __init__(self, filename):
        self.filename=filename
        self.number=0
        self.constants=[]
        self.date_index_writes=[]
        self.loop=[]
        self.loop_string_fields=frozenset()
        self.dispatch=[]
        self.has_jumps=False
        self.goto_labels={}
        self.goto_transfers={}
        self.tail=None
        self.tail_requires_value=False
        self.globals=set()
        self.written=set()
        self.session_writes=None
        self.locals=set()
        self.module_declarations=set()
        self.routines={}
        self.parameters={}
        self.routine_bodies={}
        self.procedures=frozenset()
        self.in_async=False
        self.async_routines=frozenset()
        self.references=set()
        self.slot_keys={}
        self.boxed_locals={}
        self.routine_slot_keys={}
        self.addresses={}
        self.reference_services=set()
        self.value_services=frozenset()
        self.fragment=False
        self.in_routine=False
        self.owned=False
        self.externals=frozenset()
        self.standalone_metadata=()
        self.current_module=False
        self.meter_loops=False
        self.source_scopes=False
        self.server_services=set()
        self.persistent_services=frozenset()
        self.import_roots=frozenset()
        self.source_dispatch=False
        self.record_module_exports=frozenset()
        self.scalar_routines=False
        self.shadowable=frozenset()
        self.implicit_shadows=set()
        self.shadows=frozenset()
        self.constructor_profile=None
        self.ordinary_constructors={}
        self.constructor_bindings={}
        self.direct_constructor_registry=None
        self.plain_constructor_context=False
        self.constructor_owner=None
        self.plain_static_names=False
        self.tree_constructors=()
        self.host_extensions=False
        self.embedded_factory_methods=False
        self.python_functions=frozenset()
        self.python_result_parameters={}
        self.named_services=frozenset()
        self.plain_calls=False
        self.plain_builtin_names=()
        self.call_slots={}
        self.plain_functions={}
        self.invocation_services=frozenset()
        self.catalog_budget=False
        self.bound_constructors=frozenset()
        self.configuration_dispatch=False
        self.configuration_modules=frozenset()
        self.uses_property_receiver=False
        self.uses_native_structure=False
        self.uses_native_collections = False

    def plain_target(self, key):
        from types import FunctionType
        from yadinassi.execution.direct.python_direct_services import plain_intrinsic_implementation

        entry = self.plain_builtin_names.get(key) if self.plain_calls else None
        if entry is not None and type(entry[1]) is FunctionType:
            # Definitions in this snapshot are canonical, not mutable host
            # registrations. Context-bound methods still use their live owner.
            function = plain_intrinsic_implementation(entry[1])
            symbol = '_Builtin_' + function.__name__
            if symbol in self.plain_functions and self.plain_functions[symbol] is not function:
                symbol += '_' + self.temp()
            self.plain_functions[symbol] = function
            return name(symbol)
        slot=self.call_slots.get(key)
        if slot is None:
            slot=self.call_slots[key]=self.temp()
        return name(slot)

    def temp(self):
        self.number+=1
        return f'_T{self.number}'

    def outside_routine_scope(self,key):
        # A live storage key is not a lexical declaration, including in a
        # form handler. Explicit externals are resolved before slot lookup.
        return (self.in_routine and not self.host_extensions
                and key not in self.locals and key not in self.module_declarations)

    def var(self,key,store=False):
        spelling=key
        key=key.casefold()
        if not store and self.outside_routine_scope(key):
            return call('_MissingSlot',literal(spelling))
        if key in self.references:
            return p.Subscript(value=name(key),slice=name(self.slot_keys[key]),
                               ctx=p.Store() if store else p.Load())
        if key in self.boxed_locals:
            return p.Subscript(value=name(self.boxed_locals[key]),slice=literal(0),
                               ctx=p.Store() if store else p.Load())
        if key not in self.locals:
            self.globals.add(key)
            if store:self.written.add(key)
            if self.fragment:
                return p.Subscript(value=name('_S'),slice=literal(key),ctx=p.Store() if store else p.Load())
        return name(key,store)

    def opaque(self,value):
        pos=len(self.constants)
        self.constants.append(value)
        return p.Subscript(value=name('_K'),slice=literal(pos),ctx=p.Load())

    def literal(self,value):
        if type(value) is Decimal:
            if value.as_tuple().exponent==0 and not (value.is_zero() and value.is_signed()):
                return literal(int(value))
            node = self.opaque(value)
            node.bsl_decimal_literal = True
            return node
        if type(value) in (bool,str,type(None)):
            return literal(value)
        return self.opaque(value)

    def expr(self,x,want_value=True):
        value=self.expression(x,want_value)
        if self.catalog_budget:
            value=direct_catalog_budget.expression(value)
        token=x.token
        if type(x) is b.Call and type(x.callee) is b.Name:
            # A bare call starts at its callee, not at the opening parenthesis.
            token=x.callee.token
        return _node(value,token)

    def external(self,key):
        return key in self.externals and key not in self.locals and key not in self.module_declarations

    def implicit_self(self,key):
        return (self.current_module and key in SELF_NAMES
                and key not in self.locals and key not in self.module_declarations)

    def write_self(self,key,value):
        return p.Expr(value=call('_SelfWrite',name('_S'),literal(key),value))

    def read_external(self,key):
        return call(attr(name('_C'),'external_get'),literal(key))

    def write_external(self,key,value):
        if self.meter_loops:
            value=call('_PublicNumber',value)
        return p.Expr(value=call(attr(name('_C'),'external_set'),literal(key),value))

    def import_path(self,expr):
        attributes=[]
        while True:
            if type(expr) is b.Group:
                expr=expr.expression
            elif type(expr) is b.Attribute:
                attributes.append(expr.name.casefold())
                expr=expr.object
            else:
                break
        if type(expr) is not b.Name:
            return None
        key=expr.name.casefold()
        if key not in self.import_roots or key in self.locals:
            return None
        return (key,*reversed(attributes))

    def expression(self,x,want_value):
        path=self.import_path(x)
        if path is not None:
            return call(attr(name('_C'),'import_get'),literal(path))
        if type(x) is b.Literal:return self.literal(x.value)
        if type(x) is b.Name:
            key=x.name.casefold()
            if key in self.shadows:
                value=self.var(key)
                return p.IfExp(test=p.Compare(left=value,ops=[p.Is()],comparators=[name('_Unset')]),
                    body=call(attr(name('_C'),'external_get'),literal(key)),orelse=self.var(key))
            if key not in self.locals and key not in self.module_declarations:
                if self.current_module and key in SELF_NAMES:
                    return call('_SelfRead',name('_C'),name('_S'),literal(key))
                if key in self.standalone_metadata:
                    return direct_object_lowering.standalone_metadata_read(self, key)
                if key in self.externals:
                    return self.read_external(key)
                captured = direct_call_rules.lower_notification_reference(self, key)
                if captured is not None:
                    return captured
                # Dialog enums are immutable data, not permission to show a dialog.
                configured_dialog_enum = self.configuration_dispatch and key in DIALOG_ENUM_ALIASES
                if key in SYSTEM_NAMES and (not self.owned or configured_dialog_enum):
                    if key in CHARS_ALIASES:
                        return call(attr(name('_C'),'character_namespace'),literal(key))
                    node = self.opaque(SYSTEM_NAMES[key])
                    if configured_dialog_enum or (self.plain_static_names and key in DIRECT_FIELD_NAMES):
                        node.bsl_direct_field_namespace = True
                    return node
            return self.var(x.name)
        if type(x) is b.Group:return self.expr(x.expression,want_value)
        if type(x) is b.Await:
            if not self.in_async:
                raise PythonDirectUnsupported('Await outside an asynchronous routine')
            return p.Yield(value=call('_AwaitRequest',self.expr(x.operand)))
        if type(x) is b.Conditional:
            return p.IfExp(test=self.condition(x.condition),
                           body=self.expr(x.when_true),orelse=self.expr(x.when_false))
        if type(x) is b.Unary:
            return direct_scalar_lowering.unary(self, x)
        if type(x) is b.Binary:
            op=x.operator
            if op in ('AND','OR'):
                return p.BoolOp(op=p.And() if op=='AND' else p.Or(),
                                values=[self.condition(x.left),self.condition(x.right)])
            l,r=self.expr(x.left),self.expr(x.right)
            adapted=direct_scalar_lowering.binary(op,l,r)
            if adapted is not None:
                return adapted
            if op == '+':
                from .rules import direct_text_addition
                recurring = direct_text_addition.recurring_field_addition(self,x,l,r)
                if recurring is not None:return recurring
                if direct_text_addition.needs_session_addition(self,x,l):
                    return direct_text_addition.session_addition(l,r)
            if op in _BINARY or op in _COMPARE:
                node = (p.BinOp(left=l,op=_BINARY[op](),right=r) if op in _BINARY
                        else p.Compare(left=l,ops=[_COMPARE[op]()],comparators=[r]))
                # Python can call a host value's operator method. Keep the
                # Python operator, but don't assume it preserved VM bindings.
                node.bsl_may_rebind = not all(type(value) is p.Constant for value in (l, r))
                return node
        if type(x) is b.Index:
            return self.index(x)
        if type(x) is b.Attribute:
            return direct_object_lowering.field(self,x)
        if type(x) is b.DynamicNew or type(x) is b.New:
            return direct_constructor_lowering.lower(self, x, want_value)
        if type(x) is b.Call:
            c=x.callee
            while type(c) is b.Group:c=c.expression
            if type(c) is not b.Name and type(c) is not b.Attribute:
                omitted=self.omissions(x.arguments)
                bound=call(attr(name('_C'),'resolve_extension_value'),self.expr(c),
                           require_value=literal(want_value),allow_references=literal(True))
                return self.bound_call(bound,x.arguments,omitted,references=True)
            path=self.import_path(c)
            if path is not None:
                omitted=self.omissions(x.arguments)
                options={'require_value':literal(want_value),'argument_count':literal(len(x.arguments))}
                if omitted:options['omitted']=literal(omitted)
                bound=call(attr(name('_C'),'resolve_import_call'),literal(path),**options)
                return self.bound_call(bound,x.arguments,omitted,references=True)
            if type(c) is b.Name:
                key=c.name.casefold()
                if key in self.routines:
                    return self.local_call(key,x.arguments,want_value,x.token)
                if self.plain_calls:
                    exceptional=direct_call_rules.lower(self,key,x.arguments,want_value)
                    if exceptional is not None:return exceptional
                    stored = direct_user_message_calls.stored(self, key, c.name, x.arguments, want_value)
                    if stored is not None:return stored
                    actuals=(literal(None) if type(arg) is b.OmittedArgument else self.expr(arg)
                             for arg in x.arguments)
                    return direct_scalar_lowering.builtin_result(key, call(self.plain_target(key),*actuals))
                if self.configuration_dispatch and key in self.locals:
                    stored = direct_user_message_calls.stored(self, key, c.name, x.arguments, want_value)
                    if stored is not None:
                        return stored
                invocation = self.service_call(c.name, x.arguments, want_value)
                if (key in self.python_functions and key not in self.persistent_services
                        and key not in self.locals and not self.external(key)):
                    invocation.bsl_python_result = True
                return invocation
            return direct_object_lowering.member_call(self, x, c, want_value)
        raise PythonDirectUnsupported(f'clean emitter: {type(x).__name__}')


    def stmt(self,n):
        statements=self.statement(n)
        if self.catalog_budget:
            statements=direct_catalog_budget.statements(statements)
        return [_node(stmt,n.token) for stmt in statements]

    def statement(self,n):
        kind=type(n)
        if kind is b.Assign:
            t=n.target
            value=self.expr(n.value)
            path=self.import_path(t)
            if path is not None:
                write=call(attr(name('_C'),'resolve_import_write'),literal(path))
                return [p.Expr(value=call(write,value))]
            if type(t) is b.Name:
                key=t.name.casefold()
                if self.external(key):
                    return [self.write_external(key,value)]
                if self.implicit_self(key):
                    return [self.write_self(key,value)]
                target=self.var(t.name,True)
            elif type(t) is b.Index:
                return direct_object_lowering.index_assignment(self,t,value)
            elif type(t) is b.Attribute:
                if self.meter_loops:value=call('_PublicNumber',value)
                return direct_object_lowering.field_assignment(self,t,value)
            else:raise PythonDirectUnsupported('clean emitter: assignment target')
            return [p.Assign(targets=[target],value=value)]
        if kind in (b.Import,b.Label):return []
        if kind is b.Goto:return [self.jump(self.goto_transfers[id(n)])]
        if kind is b.ExpressionStatement:
            if n is self.tail:
                return [p.Return(value=self.expr(n.expression,self.tail_requires_value))]
            return [p.Expr(value=self.expr(n.expression,want_value=False))]
        if kind is b.Var:
            if self.locals:
                return [p.Assign(targets=[self.var(k,True)],value=literal(None)) for k in n.names]
            self.written.update(k.casefold() for k in n.names)
            return [p.Expr(value=call(attr(name('_S'),'setdefault'),literal(k.casefold()),literal(None))) for k in n.names]
        if kind is b.If:
            tail=self.block(n.otherwise)
            for condition,body in reversed(n.branches):
                tail=[p.If(test=self.condition(condition),body=self.block(body) or [p.Pass()],orelse=tail)]
            return tail
        if kind in (b.While,b.ForEach,b.For):
            prefix=[]
            advance=None
            if kind is b.For:
                first,last=self.expr(n.start),self.expr(n.end)
                exact_integer_limits = all(
                    type(limit) is p.Constant and type(limit.value) is int for limit in (first, last))
                if not isinstance(last,p.Constant):
                    if not isinstance(first,p.Constant):
                        slot=self.temp()
                        prefix.append(p.Assign(targets=[name(slot,True)],value=first))
                        first=name(slot)
                    slot=self.temp()
                    prefix.append(p.Assign(targets=[name(slot,True)],value=last))
                    last=name(slot)
                key=n.name.casefold()
                if self.external(key):
                    prefix.append(self.write_external(key,first))
                    counter=self.read_external(key)
                    advance=direct_flow_lowering.for_counter(
                        self,n,key,read=counter,assign=lambda value:self.write_external(key,value))
                elif self.implicit_self(key):
                    prefix.append(self.write_self(key,first))
                    counter=call('_SelfRead',name('_C'),name('_S'),literal(key))
                    advance=direct_flow_lowering.for_counter(
                        self,n,key,read=counter,assign=lambda value:self.write_self(key,value))
                else:
                    prefix.append(p.Assign(targets=[self.var(key,True)],value=first))
                    counter=self.var(key)
                    advance=direct_flow_lowering.for_counter(
                        self,n,key,read=counter,target=self.var(key,True),
                        assign=lambda value:p.Assign(targets=[self.var(key,True)],value=value))
                test=p.Compare(left=counter,ops=[p.LtE()],comparators=[last])
                # An externally supplied loop limit can also run a Python
                # comparison before the first statement of the loop body.
                test.bsl_may_rebind = not exact_integer_limits
            self.loop.append(advance)
            try:body,repeated_test=direct_flow_lowering.repeated_body(self,n)
            finally:self.loop.pop()
            if repeated_test is not None:test=repeated_test
            if advance is not None:
                body.append(advance)
            if kind is b.ForEach:
                iterable=direct_flow_lowering.loop_iterable(self,self.expr(n.collection))
                key=n.name.casefold()
                external=self.external(key)
                if external or self.implicit_self(key):
                    item=self.temp()
                    target=name(item,True)
                    write=self.write_external if external else self.write_self
                    body.insert(0,write(key,name(item)))
                else:
                    target=self.var(key,True)
                return [p.For(target=target,iter=iterable,body=body or [p.Pass()],orelse=[])]
            return prefix+[p.While(test=self.loop_condition(test),body=body or [p.Pass()],orelse=[])]
        if kind is b.Execute:
            return [p.Expr(value=call('_Execute',self.expr(n.expression),*self.fragment_arguments()))]
        if kind in (b.Break,b.Continue):
            return self.loop_control(kind is b.Continue)
        if kind is b.Try:
            caught=self.temp()
            note=call('_Handled',name('_C'),name(caught),literal(self.filename),name('_Source'))
            handler=p.With(items=[p.withitem(context_expr=note,optional_vars=None)],body=self.block(n.handler) or [p.Pass()])
            return [p.Try(body=self.block(n.body) or [p.Pass()],handlers=[p.ExceptHandler(type=name('_Recoverable'),name=caught,
                body=[handler])],orelse=[],finalbody=[])]
        if kind is b.Raise:
            if n.value is None:
                return [p.Expr(value=call('_Reraise',name('_C')))]
            description=call('_Presentation',self.expr(n.value))
            args=n.optional_arguments or ()
            if len(args)>4:
                return [p.Expr(value=call('_RaiseArity',description))]
            options=p.Tuple(elts=[literal(None) if type(arg) is b.OmittedArgument
                                  else self.expr(arg) for arg in args],ctx=p.Load())
            t=n.token
            return [p.Expr(value=call('_Raise',name('_C'),description,options,
                                      literal(self.filename),literal(t.line),
                                      literal(t.column),literal(t.source_line)))]
        if kind is b.Return:
            value=literal(None) if n.value is None else self.expr(n.value)
            if self.scalar_routines:
                value=call(attr(name('_C'),'scalar_result'),call('_PublicNumber',value))
            elif self.in_async:
                value=call('_PublicNumber',value)
            return [p.Return(value=value)]
        raise PythonDirectUnsupported(f'clean emitter: {kind.__name__}')


def compile_module(vm,program,nodes,source_text,source_name,*,_exports=False,fragment=False,require_value=False,
                   owned=False,module_names=(),external_names=(),current_module=False,reference_names=(),meter_loops=False,retain_generated=True,source_scopes=False,source_dispatch=False,scalar_routines=False,shadowable_externals=(),value_services=(),constructor_profile=None,catalog_budget=False,bound_constructors=(),configuration_dispatch=False,configuration_modules=(),standalone_metadata=(),server_services=(),record_module_exports=(),constructor_owner=None):
    filename=source_name or (program[0].token.source if program else '<строка>')
    compiler=Emit(filename)
    compiler.has_jumps=any(type(n) is b.Goto for n in nodes) if nodes else direct_goto.has_goto(program)
    if compiler.has_jumps:
        compiler.goto_labels,compiler.goto_transfers=direct_goto.plan(program,PythonDirectUnsupported)
    compiler.fragment=fragment
    compiler.owned=owned
    compiler.externals=frozenset(key.casefold() for key in external_names)
    compiler.standalone_metadata=standalone_metadata
    compiler.current_module=current_module or not owned
    compiler.meter_loops=meter_loops
    compiler.source_scopes=source_scopes
    compiler.source_dispatch=source_dispatch
    compiler.record_module_exports=record_module_exports
    compiler.catalog_budget=catalog_budget
    compiler.bound_constructors=frozenset(bound_constructors)
    compiler.constructor_owner=constructor_owner
    compiler.configuration_dispatch=configuration_dispatch
    compiler.configuration_modules=frozenset(configuration_modules)
    compiler.scalar_routines=scalar_routines
    compiler.shadowable=frozenset(shadowable_externals)
    compiler.value_services=frozenset(value_services)
    if constructor_profile is None and vm is not None:
        # Root code and its Eval/Execute fragments use the same static names.
        # Reject an unknown New before any earlier fragment statement can run.
        constructor_profile=vm.types if vm.allow_extensions else vm._builtin_types
    if constructor_profile is not None:
        compiler.constructor_profile=(constructor_profile if type(constructor_profile) is dict
                                      else frozenset(constructor_profile))
    if vm is not None:
        from yadinassi.execution.direct.python_direct_imports import import_names
        compiler.import_roots=frozenset(import_names(vm,program))
        compiler.host_extensions=vm.allow_extensions
        compiler.plain_calls=not fragment and not vm.allow_extensions and vm.database_context is None
        if compiler.plain_calls:compiler.plain_builtin_names=vm._builtin_functions
        compiler.invocation_services=frozenset(getattr(vm,'_direct_invocation_ports',()))
        if compiler.host_extensions:
            if not owned and not source_dispatch:
                compiler.embedded_factory_methods=any(
                    type(entry) is HostFunction and getattr(entry, '_python_extension_factory', False) is True
                    for entry in vm.types.values())
                compiler.python_functions=frozenset(
                    key for key, entry in vm.functions.items()
                    if type(entry) is HostFunction and getattr(entry, '_public_number_arguments', False) is True)
            compiler.named_services=frozenset(vm.functions) | frozenset(getattr(vm,'_direct_routine_modules',()))
        # Runtime-recognized types include read-only types and bindings with
        # explicit diagnostics even when no callable constructor is registered.
        from yadinassi.execution.direct.python_direct_services import ORDINARY_CONSTRUCTORS
        from yadinassi.execution.direct.python_direct_value_tree import CONSTRUCTOR_NAMES
        compiler.ordinary_constructors=ORDINARY_CONSTRUCTORS
        compiler.tree_constructors=CONSTRUCTOR_NAMES
        if (compiler.plain_calls and not owned and not source_dispatch
                and not configuration_dispatch and vm._family_owner is vm):
            compiler.plain_static_names = True
        if (not owned and not source_dispatch and not configuration_dispatch):
            from yadinassi.db.database_context import SQLiteDBContext
            if vm.database_context is None or type(vm.database_context) is SQLiteDBContext:
                compiler.direct_constructor_registry = vm.types
                compiler.plain_constructor_context = not vm.allow_extensions and vm._family_owner is vm

    compiler.reference_services={key for key,module in getattr(vm,'_direct_routine_modules',{}).items()
                                 if module.signatures[key][3]}
    compiler.reference_services.update(reference_names)
    compiler.reference_services.update(key for key,value in getattr(vm,'functions',{}).items()
                                       if type(value) is HostFunction and value.reference_parameters)
    declarations=[node for node in program if type(node) is b.Routine]
    if not owned:
        compiler.persistent_services=frozenset(getattr(vm,'_direct_routine_modules',()))
        compiler.server_services={node.name.casefold() for node in declarations
                                  if node.execution_context=='server'}
        compiler.server_services.update(key for key,module in getattr(vm,'_direct_routine_modules',{}).items()
                                       if key in module.server_names)
    compiler.server_services.update(server_services)
    routines=declarations if owned else [node for node in declarations if node.execution_context=='client' and not node.is_dual]
    compiler.reference_services.update(node.name.casefold() for node in declarations
                                       if node not in routines and any(not param.by_value for param in node.parameters))
    declarations_in_source={
        key.casefold() for node in program if type(node) is b.Var and (owned or node.execution_context=='client')
        for key in node.names}
    if declarations_in_source & compiler.externals:
        raise PythonDirectUnsupported('external names collide with module declarations')
    compiler.module_declarations={key.casefold() for key in module_names}|set(getattr(vm,'module_names',()))|declarations_in_source
    if (not owned and not fragment and vm is not None
            and vm._family_owner.__dict__.get('_standalone_script') is not True):
        from .rules.direct_text_addition import session_writes
        compiler.session_writes=session_writes(nodes)
    compiler.routines={node.name.casefold():compiler.temp() for node in routines}
    if compiler.configuration_dispatch:
        compiler.async_routines=frozenset(node.name.casefold() for node in routines if node.is_async)
    # Async parameters are values, including those written without Val.
    routines=[replace(node,parameters=[replace(param,by_value=True) for param in node.parameters])
              if node.is_async else node for node in routines]
    compiler.parameters={node.name.casefold():node.parameters for node in routines}
    compiler.routine_slot_keys={
        key:{param.name.casefold():compiler.temp() for param in params if not param.by_value}
        for key,params in compiler.parameters.items()
    }
    compiler.routine_bodies={node.name.casefold():node.body for node in routines}
    compiler.procedures=frozenset(node.name.casefold() for node in routines if not node.is_function)
    defs=[]
    async_bodies={}
    for node in routines:
        routine=compiler.routine(node)
        if node.is_async:
            key=node.name.casefold()
            public_name=routine.name
            routine.name=compiler.temp()
            async_bodies['@async:'+key]=routine.name
            public_args=routine.args
            routine.args=arguments(tuple(param.name.casefold() for param in node.parameters))
            defs.append(routine)
            actuals=p.Tuple(elts=[name(param.name.casefold()) for param in node.parameters],ctx=p.Load())
            start=call(attr(name('_C'),'start_async'),call('_BindAsync',name('naked_module'),name('_S')),
                       name('_K'),literal('@async:'+key),actuals,literal(not node.is_function))
            routine=p.FunctionDef(name=public_name,args=public_args,body=[p.Return(value=start)],decorator_list=[])
        defs.append(routine)
    ordinary=[node for node in program if type(node) not in (b.Routine,b.ServerInitializer)
              and not (not owned and type(node) is b.Var and node.execution_context!='client')]
    if ordinary and type(ordinary[-1]) is b.ExpressionStatement:
        compiler.tail=ordinary[-1]
        compiler.tail_requires_value=require_value
    declarations_first=[node for node in ordinary if type(node) is b.Var]
    executable=[node for node in ordinary if type(node) is not b.Var]
    body=[stmt for node in declarations_first for stmt in compiler.stmt(node)]
    body.extend(compiler.block(executable))
    if compiler.tail is None or compiler.goto_labels:
        body.append(p.Return(value=name('_S')))
    if compiler.globals and not fragment:
        body.insert(0,p.Global(names=sorted(compiler.globals)))
    if compiler.python_result_parameters:
        from .rules.direct_text_addition import adapt_python_result_parameters
        for definition in defs:
            adapt_python_result_parameters(
                definition, compiler.python_result_parameters.get(definition.name, ()))
    if routines:
        bindings={**compiler.routines,**async_bodies}
        exports=p.Dict(keys=[literal(k) for k in bindings],
                       values=[call('_ExportSlotRoutine',name(v),
                                    literal(tuple(compiler.routine_slot_keys[k].get(p.name.casefold())
                                                  for p in compiler.parameters[k])),
                                    literal(tuple(p.name.casefold() for p in compiler.parameters[k])))
                               if compiler.routine_slot_keys.get(k) else name(v)
                               for k,v in bindings.items()])
        initialize=[]
        if _exports:
            initialize=[p.Expr(value=call(attr(name('_S'),'setdefault'),literal(key),literal(None)))
                        for key in sorted(compiler.module_declarations)]
        body[:0]=[*initialize,*defs,p.If(test=name('_Bind'),body=[p.Return(value=exports)],orelse=[])]
    if compiler.call_slots:
        slots=p.Tuple(elts=[name(slot,True) for slot in compiler.call_slots.values()],ctx=p.Store())
        body.insert(0,p.Assign(targets=[slots],value=call(
            attr(name('_C'),'plain_callables'),literal(tuple(compiler.call_slots)))))
    if (compiler.plain_constructor_context and not compiler.has_jumps
            and (compiler.uses_native_structure or compiler.uses_native_collections or compiler.constructor_bindings)):
        body = direct_object_lowering.lower_native_fields(body, compiler.constructor_bindings)
    elif (compiler.host_extensions and compiler.direct_constructor_registry is not None and not compiler.has_jumps
          and (compiler.uses_native_structure or compiler.uses_native_collections or compiler.constructor_bindings)):
        body = direct_object_lowering.lower_native_fields(body, compiler.constructor_bindings, embedded=True)
    elif (not compiler.has_jumps and (compiler.source_dispatch or compiler.configuration_dispatch)
          and (compiler.uses_native_structure or compiler.uses_native_collections or compiler.constructor_bindings)):
        body = direct_object_lowering.lower_native_fields(body, compiler.constructor_bindings, checked_detached=True)
    direct_object_lowering.guard_dynamic_date_index_writes(compiler)
    entry=p.FunctionDef(name='naked_module',args=arguments(('_S','_K','_C','_Bind')),
                        body=body,decorator_list=[])
    diagnostic_source=parsed_source_lines(nodes,filename) if source_text is None and nodes else source_text
    diagnostic_source=diagnostic_source or ''
    helpers={**_OP,'_Source':diagnostic_source,**compiler.constructor_bindings,**compiler.plain_functions}
    if compiler.embedded_factory_methods:
        from yadinassi.execution.direct.python_direct_embedded_objects import bind as bind_embedded_object
        helpers['_BindEmbeddedObject'] = bind_embedded_object
    if compiler.uses_property_receiver:
        from .direct_property_receiver import property_receiver
        if compiler.embedded_factory_methods:
            from functools import partial
            property_receiver = partial(property_receiver, embedded=True)
        helpers['_PropertyReceiver'] = property_receiver
    if async_bodies:
        from yadinassi.application.async_runtime import AwaitRequest
        helpers.update(_AwaitRequest=AwaitRequest,_BindAsync=bind)
    helper_names=tuple(helpers)
    factory=p.FunctionDef(name='_factory',args=arguments(helper_names),
                          body=[entry,p.Return(value=name('naked_module'))],decorator_list=[])
    tree=p.fix_missing_locations(p.Module(body=[factory],type_ignores=[]))
    ns={}
    exec(compile(tree,filename,'exec'),ns)
    template=ns['_factory'](*helpers.values())
    published=tuple(compiler.written)
    def run(state,constants,context,bind_only=False):
        # Only the public observation uses Decimal. No conversion or
        # publication runs in the body of the generated loop.
        try:
            if fragment:
                if type(state) is not FragmentScope:
                    raise BoundaryViolation('fragment requires its live scope')
                execute=template
            else:
                execute=bind(template,state)
            result=execute(state,constants,context,bind_only or _exports)
            return Decimal(result) if type(result) is int else result
        finally:
            if not bind_only and not fragment and not _exports:
                for key in published:
                    value=state.get(key)
                    if type(value) is int:state[key]=Decimal(value)
    program=Program(None,tuple(compiler.constants),run,
                   source_name=filename,source_text=diagnostic_source,
                   _generated_tree=entry if retain_generated else None)
    program._source_implicit_shadows=frozenset(compiler.implicit_shadows)
    return program


def compile_owned(program, *, source_text, source_name, module_names=(), external_names=(),
                  exports=False, retain_generated=True, current_module=False, reference_names=(), meter_loops=False, source_scopes=False, source_dispatch=False, scalar_routines=False, shadowable_externals=(), value_services=(), constructor_profile=None, catalog_budget=False, bound_constructors=(),configuration_dispatch=False,configuration_modules=(),server_services=(),record_module_exports=(),constructor_owner=None):
    if shadowable_externals and not (source_scopes and source_dispatch):
        raise ValueError('shadowable external names require a source scope')
    return compile_module(None,program,(),source_text,source_name,_exports=exports,owned=True,
                          module_names=module_names,external_names=external_names,
                          current_module=current_module,reference_names=reference_names,
                          meter_loops=meter_loops,retain_generated=retain_generated,source_scopes=source_scopes,source_dispatch=source_dispatch,scalar_routines=scalar_routines,
                          shadowable_externals=shadowable_externals,value_services=value_services,constructor_profile=constructor_profile,catalog_budget=catalog_budget,bound_constructors=bound_constructors,configuration_dispatch=configuration_dispatch,configuration_modules=configuration_modules,
                          server_services=server_services,record_module_exports=record_module_exports,constructor_owner=constructor_owner)

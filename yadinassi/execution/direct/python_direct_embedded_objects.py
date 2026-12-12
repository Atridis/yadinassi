"""Member and field access on explicitly registered Python factory objects."""
from weakref import WeakValueDictionary

from yadinassi.types.values import BSLObject
from .python_direct_numbers import public_number
from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation


def remember(vm, value):
    if issubclass(type(value), BSLObject):
        owner = vm._family_owner
        state = vars(owner)
        record = state.get('_direct_embedded_objects')
        if record is None or record[0] != owner._family_generation:
            record = state['_direct_embedded_objects'] = (
                owner._family_generation, WeakValueDictionary())
        record[1][id(value)] = value
    return value


def owns(context, value):
    owner = context.vm._family_owner
    record = vars(owner).get('_direct_embedded_objects')
    return (record is not None and record[0] == owner._family_generation
            and record[1].get(id(value)) is value)


class Fields:
    __slots__ = ('context', 'value')

    def __init__(self, context, value):
        context._check_effect()
        self.context, self.value = context, value

    def _require_owner(self):
        if not owns(self.context, self.value):
            raise BoundaryViolation('registered Python object owner changed')

    def __getitem__(self, name):
        self._require_owner()
        return self.context._run('get_member', name.casefold(),
                                 lambda: self.value.get_member(name), ())

    def __setitem__(self, name, value):
        self._require_owner()
        self.context._run('set_member', name.casefold(),
                          lambda: self.value.set_member(name, public_number(value)), ())


def bind(context, value, name, direct_name, require_value):
    if not owns(context, value):
        return None
    # Returning a native object from a custom factory does not replace any
    # existing concrete BSL methods, nor does it retype the returned object.
    if any(direct_name in vars(cls) for cls in type.__getattribute__(type(value), '__mro__')):
        return None
    context._check_effect()
    function = context._run('call_member', name.casefold(), lambda: value.get_method(name), ())
    target = context.resolve_callable(function, require_value=require_value)

    def invoke(*arguments):
        context._check_effect()
        return target(*map(public_number, arguments))
    return invoke

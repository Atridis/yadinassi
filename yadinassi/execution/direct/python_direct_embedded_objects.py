"""Member calls on objects created by explicitly registered Python factories."""
from weakref import WeakValueDictionary

from yadinassi.types.values import BSLObject
from .python_direct_numbers import public_number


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


def bind(context, value, name, direct_name, require_value):
    vm = context.vm
    owner = vm._family_owner
    record = vars(owner).get('_direct_embedded_objects')
    if (record is None or record[0] != owner._family_generation
            or record[1].get(id(value)) is not value):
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

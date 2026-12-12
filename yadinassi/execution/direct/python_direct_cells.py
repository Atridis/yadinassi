"""Exact one-element lists internally; reference adapters only at boundaries."""
from yadinassi.execution.codegen.direct_collections import _Reference,_UNSET_REF
from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
from .python_direct_numbers import public_number


def NativeCell(value=_UNSET_REF):return [value]


def call_with_host_lends(function, positions, arguments):
    from yadinassi.types.values import Reference

    active = True

    def lend(reference):
        def read():
            if not active:
                raise BoundaryViolation('host reference lend expired')
            return reference.get()

        def write(value):
            if not active:
                raise BoundaryViolation('host reference lend expired')
            reference.set(value)

        return Reference(read, write)

    try:
        # Lexical/name slots are borrowed, not owned by the Python recipient.
        # Explicit table and resource addresses keep their own owner lifetime.
        return function(*(lend(arg) if (i in positions and type(arg) is Reference
                                        and getattr(arg, '_direct_name_sink', False) is True)
                          else public_number(arg) for i, arg in enumerate(arguments)))
    finally:
        active = False


def check_local_reference(context, vm, generation):
    # This is an address lease, not an ambient context audit.
    context._check_lease()
    if (context.vm is not vm or vm._family_owner is not vm
            or vm._family_generation != generation or vm._family_closed):
        raise BoundaryViolation('local reference activation changed')

class ReferenceCell:
    __slots__=('reference','context')
    def __init__(self,reference,context):self.reference=reference;self.context=context
    def __getitem__(self,index):
        self.context._check()
        try:return self.reference.get()
        finally:self.context._check()
    def __setitem__(self,index,value):
        self.context._check()
        try:self.reference.set(value)
        finally:self.context._check()

class PlainReferenceCell(ReferenceCell):
    __slots__=()

    def __getitem__(self,index):
        if self.context.vm._family_closed:
            raise BoundaryViolation('python-direct interpreter was closed during execution')
        try:return self.reference.get()
        finally:
            if self.context.vm._family_closed:
                raise BoundaryViolation('python-direct interpreter was closed during execution')

    def __setitem__(self,index,value):
        # The RHS or the replaced value's finalizer can close an embedding.
        # Check that one lifetime condition, not the full context on every access.
        if self.context.vm._family_closed:
            raise BoundaryViolation('python-direct interpreter was closed during execution')
        try:self.reference.set(value)
        finally:
            if self.context.vm._family_closed:
                raise BoundaryViolation('python-direct interpreter was closed during execution')


class CellReference(_Reference):
    __slots__=('cell',)
    def __init__(self,cell):self.cell=cell
    @property
    def value(self):return self.cell[0]
    @value.setter
    def value(self,value):self.cell[0]=value


def reference(cell):
    if type(cell) in (ReferenceCell,PlainReferenceCell):return CellReference(cell)
    if type(cell) is not PublishedModuleCell and (type(cell) is not list or len(cell)!=1):
        raise TypeError('invalid internal cell')
    if cell[0] is _UNSET_REF:raise NameError('Uninitialized reference')
    return CellReference(cell)


def adapt(value,context):
    if type(value) in (ReferenceCell,PlainReferenceCell):value=value.reference
    if isinstance(value,_Reference):
        if not context._verify_context:return PlainReferenceCell(value,context)
        return ReferenceCell(value,context)
    # A public array value is not confused with our private address ABI.
    return NativeCell(value)


def fragment_binding(cell):
    from .python_direct_execute import local_binding
    return local_binding(lambda:cell[0],lambda value:cell.__setitem__(0,value),
                         lambda:cell[0] is not _UNSET_REF,cell)


def host_reference(getter,setter,name,storage,activation,context):
    from yadinassi.execution.codegen.direct_collections import _host_name_reference
    from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
    def check():
        context._check()
        if not activation[0]:raise BoundaryViolation('expired routine reference')
    def get():
        check();return getter()
    def set(value):
        check();setter(value);check()
    if type(storage) is ReferenceCell and storage.context is context:
        from yadinassi.execution.codegen.direct_live_state import _ForwardReference
        from yadinassi.runtime import Interpreter
        from yadinassi.types.values import Reference
        owner=getattr(context,'vm',None)
        forwarded=storage.reference
        if (type(owner) is Interpreter and owner.allow_extensions is True
                and owner.database_context is None and owner._configuration_runtime is None
                and not getattr(context,'_server_side',False)
                and type(forwarded) is _ForwardReference and type(forwarded.reference) is Reference):
            # Source binding already verified the name. Do not read a
            # caller-owned getter just to forward its address to an extension.
            check()
            reference=Reference(get,set)
            reference._direct_name_sink=True
            return reference
    reference=_host_name_reference(get,set,name)
    if (getattr(context,'_check_lent_reference',False) is True
            and (storage is None or type(storage) is list and len(storage)==1)):
        from .python_direct_lent_refs import remember
        def check_lend(lend):
            context._check(_lent=lend)
            if not activation[0]:raise BoundaryViolation('expired routine reference')
        def read_lent(lend):
            check_lend(lend);return getter()
        def write_lent(value,lend):
            check_lend(lend);setter(value);check_lend(lend)
        remember(reference,context,read_lent,write_lent)
    return reference


class PublishedModuleCell:
    """A lexical module cell also visible to an enclosing external call."""
    __slots__=('cell','state','key')
    def __init__(self,cell,state,key):
        self.cell,self.state,self.key=cell,state,key
    def __getitem__(self,index):
        return self.cell[index]
    def __setitem__(self,index,value):
        self.cell[index]=value
        self.state[self.key]=public_number(value)


def module_property_reference(cell, name):
    """Bind a Structure output to the live module slot, not its published copy."""
    from yadinassi.types.values import Reference
    from yadinassi.execution.codegen.direct_live_state import UNSET, _ForwardReference, missing
    value=cell[0]
    if value is UNSET:missing(name)
    return _ForwardReference(value) if type(value) is Reference else CellReference(cell)

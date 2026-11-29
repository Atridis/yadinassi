"""Weak provenance separating source codecs from detached codec objects."""
from weakref import ref
from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation, SOURCE_FRAME

_HANDLES={}

def mark_source_owned(value):
    identity=id(value)
    def expired(reference):
        if _HANDLES.get(identity) is reference:_HANDLES.pop(identity,None)
    _HANDLES[identity]=ref(value,expired)

def reject_source_owned(value):
    reference=_HANDLES.get(id(value))
    if reference is not None and reference() is value:
        raise BoundaryViolation('source-owned codec handle requires its owning application boundary')


def detached_event(receiver):
    if SOURCE_FRAME.get() is not None:
        raise BoundaryViolation('raw codec events require a detached interpreter')
    reject_source_owned(receiver)


def detached_event_slot(method):
    @property
    def bind(receiver):
        if SOURCE_FRAME.get() is not None or _HANDLES:
            detached_event(receiver)
        return method.__get__(receiver)
    return bind


def source_string_slot(method, operation, *, format, value=False):
    @property
    def bind(receiver):
        boundary = SOURCE_FRAME.get()
        if boundary is not None:
            if format == 'xml':
                from .source import python_direct_source_xdto_xml as codec
            else:
                from .source import python_direct_source_xdto_json as codec
            return codec.resolve(boundary, receiver, operation, require_value=value)
        if _HANDLES:
            reject_source_owned(receiver)
        return method.__get__(receiver)
    return bind

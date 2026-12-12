"""Application-owned values with measured same-context aliasing; no disk storage."""
import re
import weakref
from yadinassi.types.unique_identifiers import BSLUUID
from yadinassi.formats.storage.value_storage import capture

_ADDRESS=re.compile(r'yadinassi-temp:[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}')
_OMITTED=object()


def put_marker(*args):
    raise ValueError('temporary storage requires the executing application')
def get_marker(*args):
    raise ValueError('temporary storage requires the executing application')
def delete_marker(*args):
    raise ValueError('temporary storage requires the executing application')
def recognize_marker(*args):
    raise ValueError('temporary storage requires the executing application')
MARKERS=(put_marker,get_marker,delete_marker,recognize_marker)


class ApplicationTemporaryStorage:
    def __init__(self,application):
        self._application=weakref.ref(application)
        self._entries={}
        self._closed=False

    def authorize(self,caller):
        app=self._application()
        if (self._closed or app is None or caller._configuration_runtime is not app
                or caller._family_owner is not app.interpreter
                or caller._scheduler is not app.interpreter._scheduler):
            raise ValueError('temporary storage belongs to another or closed application')
        app.require_open();caller._require_family()
        if app.state not in ('starting','running') or caller.execution_context!='server':
            raise ValueError('temporary storage requires an active server application context')
        return app

    @staticmethod
    def is_address(address):
        return type(address) is str and len(address)==51 and _ADDRESS.fullmatch(address) is not None

    def put(self,caller,value,owner=_OMITTED):
        self.authorize(caller)
        if type(owner) is BSLUUID:
            address='yadinassi-temp:'+BSLUUID().text
            if address in self._entries:raise ValueError('temporary storage address collision')
            owner_id=owner.text
        elif self.is_address(owner) and owner in self._entries:
            address=owner;owner_id=self._entries[address][1]
        else:
            # Ownerless/cross-event and missing-address behavior await native
            # measurement. Do not silently create persistent ambient storage.
            raise ValueError('temporary storage requires an explicit UUID owner or owned existing address')
        # Validate only the value crossing this operation's boundary. Store its
        # original identity, not the validation snapshot.
        self._capture(value, caller)
        self._entries[address]=(value,owner_id)
        return address

    def _capture(self, value, caller):
        return capture(value)

    def get(self,caller,address):
        self.authorize(caller)
        if not self.is_address(address):raise ValueError('invalid temporary storage address')
        entry=self._entries.get(address)
        if entry is None:return None
        self._capture(entry[0], caller)
        return entry[0]

    def delete(self,caller,address):
        self.authorize(caller)
        if not self.is_address(address):raise ValueError('invalid temporary storage address')
        self._entries.pop(address,None)

    def recognize(self,caller,address):
        self.authorize(caller)
        if type(address) is not str:raise TypeError('temporary storage address requires String')
        return self.is_address(address)

    def close(self):
        self._closed=True;self._entries.clear()

    def invoke(self,caller,marker,arguments):
        self.authorize(caller)
        if marker is put_marker and 1<=len(arguments)<=2:return self.put(caller,*arguments)
        if len(arguments)!=1:raise TypeError('temporary storage function arity')
        if marker is get_marker:return self.get(caller,*arguments)
        if marker is delete_marker:return self.delete(caller,*arguments)
        if marker is recognize_marker:return self.recognize(caller,*arguments)
        raise ValueError('unknown temporary storage operation')


class SourceTemporaryStorage(ApplicationTemporaryStorage):
    """The same in-memory store, owned by one explicit source application.

    This does not turn source admission into a strict configuration/storage
    grant. Only the server family may use these synchronous in-memory operations.
    """
    def _capture(self, value, caller):
        if caller is not None:
            return capture(value, _source_direct=True)
        return capture(value)

    def authorize(self, caller):
        app = self._application()
        if (self._closed or app is None
                or getattr(caller, 'application', None) is not app
                or caller._family_owner is not app.interpreter
                or caller._scheduler is not app.interpreter._scheduler):
            raise ValueError('temporary storage belongs to another or closed source application')
        app.require_open()
        caller._require_family()
        if caller.execution_context != 'server':
            raise ValueError('temporary storage requires an active server application context')
        return app


class SourceTemporaryCall:
    def __init__(self, owner, operation):
        if not any(operation is marker for marker in MARKERS):
            raise ValueError('unknown temporary storage operation')
        self.owner = owner
        self.operation = operation

    def authorize_call(self, caller, count):
        self.owner.authorize(caller)
        if not (1 <= count <= 2 if self.operation is put_marker else count == 1):
            raise TypeError('temporary storage function arity')

    def invoke(self, caller, arguments):
        return self.owner.invoke(caller, self.operation, arguments)


_DIRECT_TEMPORARY_ABI = tuple(
    (cls, name, getattr(cls, name))
    for cls, names in (
        (SourceTemporaryCall, ('authorize_call', 'invoke')),
        (SourceTemporaryStorage, ('authorize', '_capture')),
        (ApplicationTemporaryStorage, ('put', 'get', 'delete', 'recognize', 'invoke', 'is_address',
                                       '_capture')),
    ) for name in names)

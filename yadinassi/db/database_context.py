"""Host-selected SQLite application database, separate from BSL object semantics."""
from .catalog.catalog_backend import BackendError


def _backend_type():
    # The ABI retains the class as defined, not a later replacement of the
    # public module attribute. No SQLite code is imported by a bare VM.
    from .sqlite.sqlite_catalog import _SQLITE_BACKEND_CLASS

    return _SQLITE_BACKEND_CLASS


def require_database_context() -> str:
    raise ValueError('db required for further code execution')


class SQLiteDBContext:
    """A local SQLite file. Opening does not execute stored configuration code."""
    def __init__(self, path):
        self._backend = _backend_type()(path)
        self.path = self._backend.path

    @classmethod
    def create(cls, path, configuration, *, activate=True):
        result = object.__new__(cls)
        result._backend = _backend_type().create(path, configuration, activate=activate)
        result.path = result._backend.path
        return result

    @classmethod
    def create_posting(cls, path, configuration):
        """Create a fresh source-granted recorder database, never migrate one."""
        result = object.__new__(cls)
        result._backend = _backend_type().create_posting(path, configuration)
        result.path = result._backend.path
        return result

    @classmethod
    def create_inventory(cls, path, configuration):
        """Fresh explicit typed-reference inventory, never scalar-profile upgrade."""
        result = object.__new__(cls)
        result._backend = _backend_type().create_inventory(path, configuration)
        result.path = result._backend.path
        return result

    @classmethod
    def create_inventory_enum(cls, path, configuration):
        """Fresh exact enum inventory profile; not an existing database upgrade."""
        result = object.__new__(cls)
        result._backend = _backend_type().create_inventory_enum(path, configuration)
        result.path = result._backend.path
        return result

    @classmethod
    def create_main_demo(cls, path, configuration):
        result = object.__new__(cls)
        result._backend = _backend_type().create_main_demo(path, configuration)
        result.path = result._backend.path
        return result

    @classmethod
    def create_inventory_enum_application(cls, path, configuration):
        """Fresh full-source inventory forms grant; no conversion of a core DB."""
        result = object.__new__(cls)
        result._backend = _backend_type().create_inventory_enum_application(path, configuration)
        result.path = result._backend.path
        return result

    @classmethod
    def create_inventory_application(cls, path, configuration):
        """Fresh full-source inventory forms grant; no conversion of a core DB."""
        result = object.__new__(cls)
        result._backend = _backend_type().create_inventory_application(path, configuration)
        result.path = result._backend.path
        return result

    @classmethod
    def create_accumulation(cls, path, configuration):
        """Create a separate fresh accumulation profile with an explicit source grant."""
        result = object.__new__(cls)
        result._backend = _backend_type().create_accumulation(path, configuration)
        result.path = result._backend.path
        return result

    @property
    def backend(self):
        return self._backend

    def require_active(self, *, tabular_sections=False):
        if type(tabular_sections) is not bool: raise BackendError('invalid_input')
        if self._backend.storage_version == 5 or not self._backend.activated:
            raise BackendError('unsupported')
        # Callers opt in explicitly. The BSL adapter and bounded reference-row
        # editor do so; other consumers retain the default refusal.
        if self._backend.capabilities().catalog_tabular_sections and not tabular_sections:
            raise BackendError('unsupported')

    def connection_string(self):
        # Host identity, not a claim of native connection-string syntax parity.
        return 'SQLite=' + self.path

    def close(self):
        self._backend.close()

    def __enter__(self):
        return self

    def __exit__(self, *unused):
        self.close()

# Definition-time ABI for the direct live movement ownership traversal.
_DIRECT_MOVEMENT_PARENT_CLASSES=tuple((cls,cls.__mro__,tuple(vars(cls).items()))
    for cls in dict.fromkeys(base for receiver in (SQLiteDBContext,) for base in receiver.__mro__))

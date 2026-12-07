"""Explicit, execution-scoped compatibility for native 1C checkpoints.

The host operating system and environment never select a target implicitly.
Python helpers outside an interpreter retain the original Windows behavior.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from threading import get_ident


WINDOWS_8_3_27_2342 = "windows-8.3.27.2342"
LINUX_8_3_27_1508 = "linux-8.3.27.1508"

_TARGETS = (WINDOWS_8_3_27_2342, LINUX_8_3_27_1508)


@dataclass(eq=False)
class _TargetScope:
    name: str
    parent: "_TargetScope | None"
    active: bool = True
    resource_owner: tuple | None = None
    resource_boundary: object = None


_current_scope: ContextVar[_TargetScope | None] = ContextVar(
    "yadinassi_native_target", default=None)


def validate_native_target(name: str) -> str:
    """Accept only exact, supported target names, without aliases or coercion."""
    if type(name) is not str:
        raise TypeError("native_target must be a string")
    if name not in _TARGETS:
        raise ValueError(f"Unsupported native_target: {name!r}; expected one of {_TARGETS!r}")
    return name


def current_native_target() -> str:
    """Return the active execution target, or the historical Windows default."""
    scope = _current_scope.get()
    # A host callback may copy its context into detached asynchronous work.
    # Such a copy must not keep a completed interpreter execution alive.
    while scope is not None and not scope.active:
        scope = scope.parent
    return scope.name if scope is not None else WINDOWS_8_3_27_2342


def _resource_owner(scope):
    # An ambient compatibility target is not an authorization.
    if scope is None or not scope.active or scope.resource_owner is None:
        return None
    owner, generation, thread = scope.resource_owner
    if (thread != get_ident() or owner._family_generation != generation
            or owner._family_owner._family_generation != generation
            or owner._family_closed or owner._family_released
            or owner._family_owner._family_closed or not owner._direct_active):
        return None
    return owner


def current_resource_owner():
    """The exact active execution, never an inherited compatibility target."""
    return _resource_owner(_current_scope.get())


def current_resource_boundary():
    scope = _current_scope.get()
    owner = _resource_owner(scope)
    if owner is None:
        return None
    boundary = scope.resource_boundary
    return boundary if boundary is not None and boundary.vm is owner else None


def current_embedded_resource_boundary():
    scope = _current_scope.get()
    if scope is None or scope.resource_owner is None or not scope.resource_owner[0].allow_extensions:
        return None
    owner = _resource_owner(scope)
    if owner is None:
        return None
    boundary = scope.resource_boundary
    return boundary if boundary is not None and boundary.vm is owner else None


@contextmanager
def target_context(name: str, *, _resource_owner=None) -> Iterator[_TargetScope]:
    """Temporarily select a target, restoring the caller on every exit path."""
    scope = _TargetScope(validate_native_target(name), _current_scope.get())
    if _resource_owner is not None:
        scope.resource_owner = _resource_owner, _resource_owner._family_generation, get_ident()
    token = _current_scope.set(scope)
    try:
        yield scope
    finally:
        scope.active = False
        scope.resource_owner = scope.resource_boundary = None
        _current_scope.reset(token)

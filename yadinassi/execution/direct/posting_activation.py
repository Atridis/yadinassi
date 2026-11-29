"""The current direct posting callback, for operations on its owned data."""

from contextvars import ContextVar

ACTIVE_POSTING = ContextVar('direct_posting_event', default=None)

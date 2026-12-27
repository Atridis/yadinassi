"""Detached, bounded pages of an already validated read-only report projection.

This object cannot read a database or resolve a receipt. A page is another view
of the original saved snapshot, not a new query; Refresh must install a new one.
The owning application retires it on form mutation, new filters or shutdown.
"""
import json
import secrets

from .protocol import MAX_LINE_BYTES


class ReportPageError(ValueError):
    pass


PAGE_ROWS = 50


def _encode(value):
    try:
        return json.dumps(value, ensure_ascii=False, allow_nan=False,
                          separators=(',', ':')).encode('utf-8')
    except (TypeError, ValueError, UnicodeError, RecursionError):
        raise ReportPageError('invalid_projection') from None


class ReportPages:
    """One application-owned sealed snapshot, with opaque idempotent cursors.

    Admission and scalar/column validation precede install. No producer or caller
    receives a mutable alias to retained data. A retired cursor never re-targets
    a later report, even when both have the same source and filter values.
    """
    def __init__(self):
        self._nonce = secrets.token_urlsafe(24)
        self._generation = 0
        self.clear()

    def clear(self):
        self._header = None
        self._rows = ()
        self._bounds = ()
        self._cursors = ()
        self._snapshot = None

    @property
    def active(self):
        return self._header is not None

    def install(self, projection):
        # A failed refresh must not leave navigation into a different old result.
        self.clear()
        if (type(projection) is not dict or type(projection.get('columns')) is not list
                or not projection['columns']
                or type(projection.get('rows')) is not list
                or 'page' in projection):
            raise ReportPageError('invalid_projection')
        header = _encode({k: v for k, v in projection.items() if k != 'rows'})
        rows = []
        for row in projection['rows']:
            if type(row) is not list or len(row) != len(projection['columns']):
                raise ReportPageError('invalid_projection')
            raw = _encode(row)
            rows.append(raw)
        # Pack against the real NDJSON frame and its page metadata, not a
        # second report-size quota. offset cannot take more digits than total.
        generation = self._generation + 1
        snapshot = f'report-{self._nonce}-{generation}'
        token = 'page-' + '_' * 32  # token_urlsafe(24) encoded length
        page = dict(snapshot=snapshot, cursor=token, previous=token, next=token,
                    offset=len(rows), total=len(rows))
        overhead = len(_encode(dict(rows=[], page=page))) - 2  # braces already in header
        available = MAX_LINE_BYTES - len(header) - overhead - 4  # separator and NDJSON LF
        if available < 0:
            raise ReportPageError('unsupported')
        bounds = []
        start = used = 0
        for index, raw in enumerate(rows):
            charge = len(raw) + 1
            if charge > available:
                raise ReportPageError('unsupported')
            if index - start == PAGE_ROWS or used + charge > available:
                bounds.append((start, index))
                start, used = index, 0
            used += charge
        bounds.append((start, len(rows)))
        self._generation = generation
        cursors = tuple('page-' + secrets.token_urlsafe(24) for _ in bounds)
        if len(set(cursors)) != len(cursors):
            raise ReportPageError('unavailable')
        self._header, self._rows = header, tuple(rows)
        self._bounds, self._cursors = tuple(bounds), cursors
        self._snapshot = snapshot
        return self.read(snapshot, cursors[0])

    def read(self, snapshot, cursor):
        if (type(snapshot) is not str or type(cursor) is not str
                or snapshot != self._snapshot or not self.active
                or cursor not in self._cursors):
            raise ReportPageError('retired_page')
        index = self._cursors.index(cursor)
        start, end = self._bounds[index]
        page = {'snapshot': snapshot, 'cursor': cursor,
            'previous': self._cursors[index - 1] if index else None,
            'next': self._cursors[index + 1] if index + 1 < len(self._bounds) else None,
            'offset': start, 'total': len(self._rows)}
        # The header and rows are already detached JSON bytes. Assemble the
        # exact frame, enforce its byte boundary and decode it once.
        raw = b''.join((self._header[:-1], b',"rows":[',
                        b','.join(self._rows[start:end]), b'],"page":',
                        _encode(page), b'}'))
        if len(raw) + 1 > MAX_LINE_BYTES:
            self.clear()
            raise ReportPageError('unsupported')
        return json.loads(raw)

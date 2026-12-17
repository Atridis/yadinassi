"""TS-C1: bounded standalone Sort observations, never assumed native answers.

Rows owner labels encode structure, not native Rows-wrapper identity. The shared
per-case registry records actual tree, columns, column and row identity across
both snapshots. Parsing a missing-method capture is not an availability pass.
"""
import re
from typing import NamedTuple

IDS = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz'
CASE_COUNT = 21
MAX_OUTPUT_BYTES = 8192
MAX_COLUMNS = 3
NODE_LIMITS = tuple(18 if case in (8, 9) else 0 if case == 10 else 8
                    for case in range(1, CASE_COUNT + 1))
CALIBRATION_RECORD = b'TS-C1: [-]\n'


class ObservationError(ValueError):
    pass


class AvailabilityError(ValueError):
    pass


class RowObservation(NamedTuple):
    row: int
    parent: int | None
    owner: int
    level: int
    children_owner: int
    child_count: int
    cells: tuple


def need(condition):
    if not condition:
        raise ObservationError('tree_sort_observation_invalid')


def snapshot_size(columns, nodes):
    return 5 + 13 * columns + nodes * (6 + 2 * columns)


def maximum_record_size(case):
    need(type(case) is int and 1 <= case <= CASE_COUNT)
    return len(f'TS-{case}: [S/') + 2 * snapshot_size(MAX_COLUMNS, NODE_LIMITS[case - 1]) + 3


MAX_ENCODED_BYTES = len(CALIBRATION_RECORD) + sum(maximum_record_size(case)
                                                   for case in range(1, CASE_COUNT + 1))


def decode_snapshot(raw, case, registry):
    """Parse bounded observations; do not enforce a presumed Sort result."""
    pos = 0

    def take(count):
        nonlocal pos
        need(pos + count <= len(raw))
        value = raw[pos:pos + count]
        pos += count
        return value

    def identity(kind, optional=False):
        value = take(1)
        if optional and value == '_':
            return None
        need(value in IDS)
        index = IDS.index(value)
        need(index <= len(registry))
        if index == len(registry):
            registry.append(kind)
        need(registry[index] == kind)
        return index

    def owner_label(expected):
        value = take(1)
        need(value in IDS and IDS.index(value) == expected)
        return expected

    def digit():
        value = take(1)
        need(value in '0123456789')
        return int(value)

    tree = identity('tree')
    rows_owner = owner_label(tree)
    columns = identity('columns')
    count = digit()
    need(count <= MAX_COLUMNS)
    schema = []
    for _ in range(count):
        column = identity('column')
        fields = take(12)
        need(re.fullmatch(r'[a-m]{2}[0-9][UNS][0-9]{2}[01][0-9][01][012][0-9][01]', fields) is not None)
        schema.append((column, fields))
    count_char = take(1)
    need(count_char in IDS)
    node_count = IDS.index(count_char)
    need(node_count <= NODE_LIMITS[case - 1])
    nodes = []
    for _ in range(node_count):
        row = identity('row')
        parent = identity('row', optional=True)
        owner = identity('tree')
        level = digit()
        children_owner = owner_label(row)
        child_count = digit()
        cells = []
        for _ in range(count):
            cell = take(2)
            need(re.fullmatch(r'(?:N[0-9]|S[a-r]|[UL]_|B[01])', cell) is not None)
            cells.append((cell[0], cell[1]))
        nodes.append(RowObservation(row, parent, owner, level, children_owner,
                                    child_count, tuple(cells)))
    need(pos == len(raw))
    return {'tree': tree, 'rows_owner': rows_owner, 'columns': columns,
            'schema': tuple(schema), 'nodes': tuple(nodes)}


def validate_payload(payload, case):
    need(type(case) is int and 1 <= case <= CASE_COUNT and type(payload) is bytes)
    try:
        text = payload.decode('ascii')
    except UnicodeDecodeError:
        raise ObservationError('tree_sort_observation_invalid') from None
    parts = text.split('/')
    # XB/XO are finite observer failures, never action outcomes or valid evidence.
    need(len(parts) == 3 and parts[0] in ('S', 'M', 'A', 'O'))
    registry = []
    snapshots = tuple(decode_snapshot(part, case, registry) for part in parts[1:])
    return {'case': case, 'status': parts[0], 'snapshots': snapshots,
            'identities': tuple(registry)}


def validate_output(raw):
    """Validate a capture, including calibration, without claiming availability."""
    need(type(raw) is bytes and len(raw) <= MAX_OUTPUT_BYTES)
    need(all(value == 10 or 32 <= value <= 126 for value in raw))
    lines = raw.splitlines(keepends=True)
    need(len(lines) == CASE_COUNT + 1 and lines[0] == CALIBRATION_RECORD)
    result = []
    for case, line in enumerate(lines[1:], 1):
        prefix = f'TS-{case}: ['.encode('ascii')
        need(line.startswith(prefix) and line.endswith(b']\n')
             and len(line) <= maximum_record_size(case))
        result.append(validate_payload(line[len(prefix):-2], case))
    return tuple(result)


def require_available(raw):
    """Require successful EN-default and RU-explicit-False positive controls.

    Still not a native parity or completeness assertion: only a validated capture
    from the real platform can establish native answers to the remaining cases.
    """
    result = validate_output(raw)
    if any(result[index]['status'] != 'S' for index in (0, 1)):
        raise AvailabilityError('tree_sort_positive_controls_failed')
    return result


def matches_stable_policy(native, actual):
    """Match the fixed probe, allowing only the stable order in TS-8 and TS-9."""
    try:
        native_cases = require_available(native)
        actual_cases = require_available(actual)
    except (ObservationError, AvailabilityError):
        return False
    for case, (n, a, native_line, actual_line) in enumerate(zip(
            native_cases, actual_cases, native.splitlines()[1:], actual.splitlines()[1:]), 1):
        if case not in (8, 9):
            if native_line != actual_line:
                return False
            continue
        if (n['status'] != 'S' or a['status'] != 'S'
                or native_line.rsplit(b'/', 1)[0] != actual_line.rsplit(b'/', 1)[0]):
            return False
        before, after = n['snapshots']
        actual_after = a['snapshots'][1]
        rows = before['nodes']
        if (len(rows) != 18 or any(len(row.cells) != 3 or row.cells[0][0] != 'N'
                                   or row.parent is not None for row in rows)):
            return False
        stable = tuple(sorted(rows, key=lambda row: row.cells[0][1], reverse=case == 9))
        native_tags = 'rcoflibqnkhejmgpda' if case == 8 else 'adpgmjbqnkheilfocr'
        by_tag = {row.cells[2][1]: row for row in rows}
        if (by_tag.keys() != set(native_tags)
                or after['nodes'] != tuple(by_tag[tag] for tag in native_tags)
                or tuple(row.cells[0] for row in after['nodes']) != tuple(row.cells[0] for row in stable)):
            return False
        if any(before[name] != snap[name] for snap in (after, actual_after)
               for name in ('tree', 'rows_owner', 'columns', 'schema')):
            return False
        if actual_after['nodes'] != stable:
            return False
    return True

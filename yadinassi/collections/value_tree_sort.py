"""Stable Rows.Sort with atomic validation before mutation."""
from decimal import Decimal

from yadinassi.temporal.dates import BSLDate
from yadinassi.text.sort_keys import text_sort_key
from yadinassi.types.values import BSLType


def _invalid():
    raise ValueError('Сортировка дерева: неверная структура')


def _numeric(value):
    if type(value) is int:
        return value
    if type(value) is not Decimal:
        raise TypeError('Сортировка дерева: поддерживаются только числовые ключи')
    if not value.is_finite():
        raise ValueError('Сортировка дерева: ожидается конечное число')
    return value


def _date_key(value):
    if type(value) is not BSLDate:
        raise TypeError('Сортировка дерева: ожидается дата')
    return value.require_known().ticks


def _text_key(value):
    if type(value) is not str:
        raise TypeError('Сортировка дерева: ожидается строка')
    return text_sort_key(value)


def sort_rows(receiver, selector, recursive=False, comparison=None):
    from .value_trees import (BSLValueTree, BSLValueTreeRow, BSLValueTreeRowCollection,
                             BSLValueTreeColumn, BSLValueTreeColumnCollection)
    if type(selector) is not str:
        raise TypeError('Сортировка дерева: ожидается строка колонок')
    if type(recursive) is not bool:
        raise TypeError('Сортировка дерева: ожидается Булево рекурсии')
    if comparison is not None:
        raise TypeError('Сортировка дерева: объект сравнения пока не поддерживается')
    if type(receiver) is not BSLValueTreeRowCollection or type(receiver.tree) is not BSLValueTree:
        _invalid()
    from .value_trees import _cell_description_fields, _registry_owned
    tree = receiver.tree
    if (type(tree.columns) is not BSLValueTreeColumnCollection or tree.columns.table is not tree
            or type(tree.columns.items) is not list or not _registry_owned(tree._all_rows,tree)
            or type(tree.rows) is not BSLValueTreeRowCollection or tree.rows.tree is not tree
            or tree.rows.parent is not None):
        _invalid()
    registered = set()
    for row in tree._all_rows:
        if type(row) is not BSLValueTreeRow:
            _invalid()
        registered.add(id(row))
    # Verify a child receiver's ancestry without recursive host calls.
    ancestor = receiver
    depth = 0
    ancestors = []
    active = set()
    while ancestor is not tree.rows:
        if id(ancestor) in active:
            _invalid()
        active.add(id(ancestor))
        parent = ancestor.parent
        if (type(parent) is not BSLValueTreeRow or parent.tree is not tree or parent._deleted is not False
                or parent.rows is not ancestor or id(parent) not in registered
                or type(parent.collection) is not BSLValueTreeRowCollection
                or parent.collection.tree is not tree or parent.parent is not parent.collection.parent):
            _invalid()
        siblings = parent.collection.items
        if type(siblings) is not list:
            _invalid()
        if not any(candidate is parent for candidate in siblings):
            _invalid()
        depth += 1
        if type(parent.depth) is not int or parent.depth < 0:
            _invalid()
        ancestors.append(parent)
        ancestor = parent.collection
    for expected, parent in enumerate(reversed(ancestors)):
        if parent.depth != expected:
            _invalid()
    receiver._live()
    schema = {}
    for column in tree.columns.items:
        if (type(column) is not BSLValueTreeColumn or column.table is not tree
                or column._deleted is not False or type(column.name) is not str):
            _invalid()
        name = column.name.casefold()
        if name in schema:
            _invalid()
        schema[name] = column
    specs = []
    names = set()
    for token in selector.split(','):
        parts = token.split()
        if not 1 <= len(parts) <= 2:
            raise ValueError('Сортировка дерева: неподдерживаемая строка порядка')
        name = parts[0].casefold()
        if name in names:
            raise ValueError('Сортировка дерева: повторная колонка пока не измерена')
        column = schema.get(name)
        if column is None:
            raise ValueError('Сортировка дерева: колонка не найдена')
        direction = parts[1].casefold() if len(parts) == 2 else 'asc'
        if direction not in ('asc', 'desc', 'возр', 'убыв'):
            raise ValueError('Сортировка дерева: направление пока не измерено')
        names.add(name)
        types = _cell_description_fields(column.value_type)['types']
        if type(types) is not tuple:
            _invalid()
        key = _numeric if types else None
        if len(types) == 1:
            if types[0] is BSLType.DATE:
                key = _date_key
            elif types[0] is BSLType.STRING:
                key = _text_key
        specs.append((column, direction in ('desc', 'убыв'), key))
    key_functions = [key for _, _, key in specs]
    column_ids = {id(column) for column in tree.columns.items}
    plans = []
    pending = [(receiver, depth)]
    visited = set()
    while pending:
        collection, expected_depth = pending.pop()
        if (type(collection) is not BSLValueTreeRowCollection or collection.tree is not tree
                or type(collection.items) is not list):
            _invalid()
        rows = list(collection.items)
        keys = {}
        for row in rows:
            if (type(row) is not BSLValueTreeRow or row.tree is not tree or row.collection is not collection
                    or row.parent is not collection.parent or row._deleted is not False or id(row) not in registered
                    or type(row.depth) is not int or row.depth != expected_depth
                    or type(row.cells) is not dict or row in visited):
                _invalid()
            visited.add(row)
            if len(row.cells) != len(column_ids):
                _invalid()
            # Inspect key types/identity before dict lookup: a foreign key with
            # a colliding hash must never run its equality hook.
            for column in row.cells:
                if type(column) is not BSLValueTreeColumn or id(column) not in column_ids:
                    _invalid()
            row_keys = []
            for index, (column, _, _) in enumerate(specs):
                value = row.cells[column]
                key = key_functions[index]
                if key is None:
                    if type(value) is BSLDate:
                        key = _date_key
                    elif type(value) is str:
                        key = _text_key
                    else:
                        key = _numeric
                    key_functions[index] = key
                row_keys.append(key(value))
            keys[row] = tuple(row_keys)
            if recursive:
                if (type(row.rows) is not BSLValueTreeRowCollection or row.rows.parent is not row
                        or row.rows.tree is not tree or type(row.rows.items) is not list):
                    _invalid()
                if row.rows.items:
                    pending.append((row.rows, expected_depth + 1))
        plans.append((collection, rows, keys))
    # Compute complete private permutations before modifying any live receiver.
    for collection, rows, keys in plans:
        # Stable passes from the least to the most significant key also
        # preserve the input order of ties for descending keys.
        for index in reversed(range(len(specs))):
            rows.sort(key=lambda row: keys[row][index], reverse=specs[index][1])
    for collection, rows, _ in plans:
        collection.items[:] = rows

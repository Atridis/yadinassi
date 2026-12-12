"""SQLite-only groups-and-items graph, separate from scalar layouts."""
from uuid import UUID
from yadinassi.db.catalog.catalog_backend import BackendError, CatalogKey

HIERARCHY_DDL = ('CREATE TABLE catalog_hierarchy(catalog_id TEXT NOT NULL REFERENCES catalog_schema(identity),record_id TEXT NOT NULL,parent_id TEXT,is_folder INTEGER NOT NULL,PRIMARY KEY(catalog_id,record_id))',)


def _id(raw):
    if type(raw) is not str or len(raw) != 36: raise BackendError('integrity')
    result = UUID(raw)
    if not result.int or str(result) != raw: raise BackendError('integrity')
    return result


def clear(view):
    view._hierarchy_cache = None


def validate(graph, *, error='integrity'):
    # Each successfully visited path joins an already validated tree or root.
    complete = set()
    for identity in graph:
        path = set()
        current = identity
        while current is not None and current not in complete:
            if current in path: raise BackendError(error)
            path.add(current)
            parent = graph[current][0]
            if parent is not None and (parent not in graph or not graph[parent][1]):
                raise BackendError(error)
            current = parent
        complete.update(path)


def load(view, schema):
    if schema.hierarchy == 'none': return {}
    if view._backend.storage_version != 10: raise BackendError('unsupported')
    cache = getattr(view, '_hierarchy_cache', None)
    if cache is None:
        cache = {}; view._hierarchy_cache = cache
    if schema.identity in cache: return cache[schema.identity]
    connection = view._connection
    args = (str(schema.identity),)
    graph = {}
    for record, parent, folder in connection.execute(
            'SELECT record_id,parent_id,is_folder FROM catalog_hierarchy WHERE catalog_id=?',args):
        identity = _id(record)
        if identity in graph or type(folder) is not int or folder not in (0, 1):
            raise BackendError('integrity')
        graph[identity] = (None if parent is None else _id(parent), bool(folder))
    table,_,where,source_args = view._source(schema)
    ids = set(graph)
    for row in connection.execute('SELECT record_id FROM %s WHERE %s' % (table,where),source_args):
        identity = _id(row[0])
        if identity not in ids: raise BackendError('integrity')
        ids.remove(identity)
    if ids: raise BackendError('integrity')
    validate(graph)
    cache[schema.identity] = graph
    return graph


def values(view, schema, identity):
    if schema.hierarchy == 'none': return None, False
    parent, folder = load(view, schema)[identity]
    return (None if parent is None else CatalogKey(view.database_id,schema.identity,parent)), folder


def check_draft(view, schema, draft):
    if type(draft.is_folder) is not bool: raise BackendError('invalid_input')
    if schema.hierarchy == 'none':
        if draft.parent is not None or draft.is_folder: raise BackendError('invalid_input')
        return
    if view._backend.storage_version != 10: raise BackendError('unsupported')
    parent = draft.parent
    if parent is not None:
        if (type(parent) is not CatalogKey or type(parent.database_id) is not UUID
                or type(parent.catalog_id) is not UUID or type(parent.record_id) is not UUID
                or parent.database_id != view.database_id or parent.catalog_id != schema.identity
                or not parent.record_id.int):
            raise BackendError('invalid_input')


def prepare(view, schema, draft, *, creating):
    if schema.hierarchy == 'none': return
    graph = load(view,schema)
    old = graph.get(draft.key.record_id)
    if creating and old is not None: raise BackendError('duplicate_identity')
    if not creating and old is None: raise BackendError('conflict')
    if old is not None and old[1] is not draft.is_folder: raise BackendError('invalid_input')
    parent = None if draft.parent is None else draft.parent.record_id
    if parent is not None and parent not in graph: raise BackendError('not_found')
    if parent is not None and not graph[parent][1]: raise BackendError('invalid_input')
    # The loaded graph is acyclic. Only this record's outgoing edge changes.
    # Following the proposed parent chain is sufficient, even for a moved subtree.
    while parent is not None:
        if parent == draft.key.record_id: raise BackendError('invalid_input')
        parent = graph[parent][0]


def store(view, schema, draft, *, creating):
    if schema.hierarchy == 'none': return
    row = (None if draft.parent is None else str(draft.parent.record_id),int(draft.is_folder),str(schema.identity),str(draft.key.record_id))
    if creating:
        view._connection.execute('INSERT INTO catalog_hierarchy(parent_id,is_folder,catalog_id,record_id) VALUES(?,?,?,?)',row)
    else:
        view._connection.execute('UPDATE catalog_hierarchy SET parent_id=?,is_folder=? WHERE catalog_id=? AND record_id=?',row)
    clear(view)

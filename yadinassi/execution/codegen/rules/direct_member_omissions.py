"""Concrete member-call arity and omission rules backed by tests."""
from yadinassi.formats.xml.xdto_values import BSLXDTOList, BSLXDTODataValue, BSLXDTODataObject
from yadinassi.formats.xml.xml_io import BSLXMLReader
from yadinassi.formats.xml.xml_writer import BSLXMLWriter
from yadinassi.formats.json.json_processing import BSLJSONReader, BSLJSONWriter
from yadinassi.syntax import ast as b
from ..direct_python_ast import attr, call, literal, name

_COLUMN_PARAMETERS = ('name', 'value_type', 'title', 'width')
_LIST_PARAMETERS = ('value', 'presentation', 'check', 'picture')


def _unpack_group(node):
    while type(node) is b.Group:
        node = node.expression
    return node


def invalid_file_arguments():
    raise TypeError('Пропуск обязательного аргумента или неверное количество аргументов OpenFile')


def copy_table_defaults(value):
    from yadinassi.collections.plain_value_table_runtime import BSLValueTable
    from ..direct_boundaries import BoundaryViolation
    if type(value) is not BSLValueTable:
        raise BoundaryViolation('copy defaults require an exact detached ValueTable')
    return value.copy()


def bind_collection_defaults(context, receiver, insert, count, positions, *, columns_only=False):
    from yadinassi.collections.plain_value_table_runtime import BSLValueTable, BSLValueTableColumnCollection
    from yadinassi.collections.value_trees import BSLValueTree, BSLValueTreeColumnCollection
    from yadinassi.collections.value_lists import BSLValueList
    from ..direct_boundaries import BoundaryViolation
    from ..direct_collections import _host_omission_error

    kind = type(receiver)
    if kind is BSLValueList and not columns_only:
        parameters = _LIST_PARAMETERS
        method = receiver.insert if insert else receiver.add
    elif kind is BSLValueTableColumnCollection:
        parameters = _COLUMN_PARAMETERS
        table = receiver.table
        if type(table) is not BSLValueTable or table.columns is not receiver:
            raise BoundaryViolation('invalid column collection owner')
        if table._bounded_slice_read:
            raise ValueError('bounded table slice is readonly')
        method = receiver.insert if insert else receiver.add
    elif kind is BSLValueTreeColumnCollection:
        parameters = _COLUMN_PARAMETERS
        table = receiver.table
        if type(table) is not BSLValueTree or table.columns is not receiver:
            raise BoundaryViolation('invalid tree column collection owner')
        method = receiver.insert if insert else receiver.add
    else:
        _host_omission_error()
    if insert:
        parameters = ('index', *parameters)
    if count > len(parameters):
        _host_omission_error()

    keys = tuple(parameters[index] for index in positions)
    if kind is BSLValueList:
        return lambda *values: method(**dict(zip(keys, values)))
    verify = getattr(context, '_verify_context', False)

    def apply(*values):
        if verify:
            context._check_effect()
        if receiver.table is not table or table.columns is not receiver:
            raise BoundaryViolation('column collection owner changed during Add/Insert')
        return method(**dict(zip(keys, values)))

    return apply


_JSON_READER_READ = BSLJSONReader._bsl_value_read


def bind_json_read_omissions(reader):
    from ..direct_collections import _host_omission_error
    if type(reader) is not BSLJSONReader:
        return _host_omission_error()
    return _JSON_READER_READ.__get__(reader, BSLJSONReader)


OMISSION_HELPERS = {'_InvalidFileArguments': invalid_file_arguments,
                '_BindJSONReadOmissions': bind_json_read_omissions,
                '_CopyTableDefaults': copy_table_defaults,
                '_BindCollectionDefaults': bind_collection_defaults}


def lower_omissions(emit, receiver, arguments, omitted, prefix, operation, *, receiver_ast=None):
    def receiver_expr():
        return emit.expr(receiver) if receiver_ast is None else receiver_ast

    # Native Light: malformed JSONReader.Read(, Arg()) and Read(Arg(),)
    # evaluate Arg, then reject arity without advancing the cursor.
    if (prefix == '_bsl_value_' and operation == 'read'
            and type(_unpack_group(receiver)) is b.Name
            and len(arguments) == 2 and len(omitted) == 1):
        bound = call('_BindJSONReadOmissions', receiver_expr())
        return call(bound, *(literal(None) if i in omitted else emit.expr(arg)
                             for i, arg in enumerate(arguments)))

    # The HTTP methods own their own defaults; no argument mapping for other
    # types' Get or unrelated calls.
    if prefix == '_bsl_proc_' and operation == 'setbodyfromstring' and len(arguments) == 3 and tuple(omitted) == (1,):
        target = attr(receiver_expr(), prefix + 'setbodyfromstring_bom')
        return call(target, emit.expr(arguments[0]), bom=emit.expr(arguments[2]))
    if (prefix == '_bsl_proc_' and operation == 'set' and 2 < len(arguments) <= 6
            and omitted[0] >= 2):
        return call(attr(receiver_expr(), prefix + 'set_proxy_defaults'),
                    *(literal(None) if i in omitted else emit.expr(arg) for i, arg in enumerate(arguments)))
    if operation in ('get', 'post', 'callhttpmethod'):
        required = 2 if operation == 'callhttpmethod' else 1
        if len(arguments) == required + 1 and tuple(omitted) == (required,):
            return call(attr(receiver_expr(), prefix + operation + '_default_output'),
                        *(emit.expr(item) for item in arguments[:required]))
    if prefix == '_bsl_proc_' and operation == 'openfile':
        count = len(arguments)
        if omitted[0] == 0 or count > 4:
            return call('_InvalidFileArguments')
        # Bind the reader/writer slot first. A reader cannot accept two
        # optional positions; passing a single Path must not hide that.
        if count == 2 and omitted == (1,):
            return call(attr(receiver_expr(), prefix + 'openfile_defaults'), emit.expr(arguments[0]))
        if count == 3 and omitted == (1, 2):
            return call(attr(receiver_expr(), prefix + 'openfile_writer_defaults'), emit.expr(arguments[0]))
        if count == 4 and omitted == (1,):
            return call(attr(receiver_expr(), prefix + 'openfile_bom_settings'), emit.expr(arguments[0]),
                        add_bom=emit.expr(arguments[2]), settings=emit.expr(arguments[3]))
    # Native collection replay and ValueTree copy: Add(Name, , Title, Width).
    # Skip the type through the column method's actual Python default.
    if operation == 'add' and len(arguments) == 4 and tuple(omitted) == (1,):
        target = attr(receiver_expr(), prefix + 'add_column_defaults')
        return call(target, emit.expr(arguments[0]), title=emit.expr(arguments[2]),
                    width=emit.expr(arguments[3]))
    # Table Columns.Add/Insert defaults come from the concrete Python method.
    root = _unpack_group(receiver)
    owner = _unpack_group(root.object) if type(root) is b.Attribute else None
    stored_receiver = type(root) is b.Name or (
        type(owner) is b.Name and not emit.owned and emit.implicit_self(owner.name.casefold())
    )
    if (operation in ('add', 'insert') and type(root) is b.Attribute
            and root.name.casefold() in ('columns', 'колонки')):
        parameters = _COLUMN_PARAMETERS
        if operation == 'insert':
            parameters = ('index', *parameters)
        if len(arguments) > len(parameters) or (operation == 'insert' and 0 in omitted):
            return call('_InvalidOmissions')
        if emit.host_extensions:
            # A registered Python actual can close or reparent an admitted
            # table. Use the same binding as a named column collection.
            positions = tuple(i for i in range(len(arguments)) if i not in omitted)
            bound = call('_BindCollectionDefaults', name('_C'), receiver_expr(),
                         literal(operation == 'insert'), literal(len(arguments)), literal(positions),
                         columns_only=literal(True))
            return call(bound, *(emit.expr(arguments[i]) for i in positions))
        target = attr(receiver_expr(), prefix + operation + '_table_column_defaults')
        return call(target, **{key: emit.expr(argument)
                               for i, (key, argument) in enumerate(zip(parameters, arguments))
                               if i not in omitted})
    if operation == 'copy' and len(arguments) == 2 and tuple(omitted) == (0, 1):
        if type(root) is not b.Name:
            return call('_InvalidOmissions')
        return call('_CopyTableDefaults', receiver_expr())
    if prefix == '_bsl_proc_' and operation == 'fillvalues' and len(arguments) == 2 and tuple(omitted) == (1,):
        return call(attr(receiver_expr(), prefix + 'fillvalues_table_defaults'), emit.expr(arguments[0]))
    # Imported document sections expose a columns-only overload. Query
    # results and other Unload receivers do not provide this slot.
    if emit.source_dispatch and operation == 'unload' and len(arguments) == 2 and tuple(omitted) == (0,):
        target = attr(receiver_expr(), prefix + 'unload_columns_only')
        return call(target, emit.expr(arguments[1]))
    # Native table projections select columns while leaving rows at default.
    if operation == 'copy' and len(arguments) == 2 and tuple(omitted) == (0,):
        if not stored_receiver:
            return call('_InvalidOmissions')
        target = attr(receiver_expr(), prefix + 'copy_columns_only')
        return call(target, columns=emit.expr(arguments[1]))
    # TextReader.Open(Path, , , ) uses the declared defaults. Only concrete
    # text openers expose this slot; other Open operations remain unsupported.
    if prefix == '_bsl_proc_' and operation == 'open' and 2 <= len(arguments) <= 5:
        # Native file-family case 06: leave Splitter at its default, but pass Append.
        if len(arguments) == 4 and tuple(omitted) == (2,):
            target = attr(receiver_expr(), prefix + 'open_append')
            return call(target, emit.expr(arguments[0]), emit.expr(arguments[1]),
                        append=emit.expr(arguments[3]))
        count = omitted[0]
        if count > 0 and tuple(omitted) == tuple(range(count, len(arguments))):
            target = attr(receiver_expr(), prefix + 'open_defaults')
            return call(target, *(emit.expr(arg) for arg in arguments[:count]))
    # An explicit trailing Count omission uses DataHashing's own default.
    if (prefix == '_bsl_proc_' and operation == 'append' and type(receiver) is b.Name
            and len(arguments) == 2 and tuple(omitted) == (1,)):
        return call(attr(receiver_expr(), prefix + 'append_defaults'), emit.expr(arguments[0]))
    # DataWriter.WriteLine(Text, , Splitter) leaves the encoding unchanged.
    if (prefix == '_bsl_proc_' and operation == 'writeline' and type(receiver) is b.Name
            and len(arguments) == 3 and tuple(omitted) == (1,)):
        return call(attr(receiver_expr(), prefix + 'writeline_splitter'),
                    emit.expr(arguments[0]), splitter=emit.expr(arguments[2]))
    # XMLReader.SetString(Text, Settings, ) uses the reader's schema default.
    if (prefix == '_bsl_proc_' and operation == 'setstring' and len(arguments) == 3
            and tuple(omitted) == (2,)):
        target = attr(receiver_expr(), prefix + 'setstring_schema_default')
        return call(target, emit.expr(arguments[0]), emit.expr(arguments[1]))
    # TextDocument.Read/Write(Path, , Separator) reuse the actual Python defaults.
    # Other Read/Write receivers do not expose these concrete slots.
    if (prefix == '_bsl_proc_' and operation in ('read', 'write')
            and type(_unpack_group(receiver)) is b.Name
            and 2 <= len(arguments) <= 3 and 0 not in omitted):
        parameters = ('filename', 'encoding', 'separator')
        target = attr(receiver_expr(), prefix + operation + '_text_defaults')
        return call(target, **{key: emit.expr(argument)
                               for i, (key, argument) in enumerate(zip(parameters, arguments))
                               if i not in omitted})
    # Stream readers use their own trailing defaults; writers share the
    # specific omitted-encoding / explicit AddBOM form on their own slot.
    if (prefix == '_bsl_proc_' and operation == 'openstream' and type(receiver) is b.Name
            and 2 <= len(arguments) <= 4 and omitted[0] > 0):
        # JSON keeps writer settings alongside AddBOM; XML keeps encoding
        # when both reader settings and schemas are omitted.
        if len(arguments) == 4:
            if tuple(omitted) == (1,):
                target = attr(receiver_expr(), prefix + 'openstream_bom_settings')
                return call(target, emit.expr(arguments[0]), add_bom=emit.expr(arguments[2]),
                            settings=emit.expr(arguments[3]))
            if tuple(omitted) == (1, 2):
                target = attr(receiver_expr(), prefix + 'openstream_encoding')
                return call(target, emit.expr(arguments[0]), encoding=emit.expr(arguments[3]))
        if len(arguments) >= 3 and tuple(omitted) == (1, *range(3, len(arguments))):
            target = attr(receiver_expr(), prefix + 'openstream_bom')
            return call(target, emit.expr(arguments[0]), add_bom=emit.expr(arguments[2]))
        count = omitted[0]
        if tuple(omitted) == tuple(range(count, len(arguments))):
            target = attr(receiver_expr(), prefix + 'openstream_defaults')
            return call(target, *(emit.expr(arg) for arg in arguments[:count]))
    # A named or directly exported value can be a ValueList or a Columns alias.
    # A factory call is still rejected before evaluating the receiver.
    if not stored_receiver or operation not in ('add', 'insert'):
        return call('_InvalidOmissions')
    insert = operation == 'insert'
    if (insert and 0 in omitted) or len(arguments) > len(_COLUMN_PARAMETERS) + insert:
        return call('_InvalidOmissions')
    positions = tuple(i for i in range(len(arguments)) if i not in omitted)
    if (type(root) is b.Name and not insert and positions == (0, 2) and type(arguments[2]) is b.Literal
            and type(arguments[2].value) is bool):
        # A Boolean in the third slot here can be ValueList.Check, not
        # ValueTableColumn.Title. Keep that native signature direct.
        target = attr(receiver_expr(), prefix + 'add_omitted')
        return call(target, emit.expr(arguments[0]), literal(''), emit.expr(arguments[2]))
    target = call('_BindCollectionDefaults', name('_C'), receiver_expr(),
                  literal(insert), literal(len(arguments)), literal(positions))
    return call(target, *(emit.expr(arguments[i]) for i in positions))


# Native receiver-dependent calls with effectful actuals.
def require_single_xdto_add(value):
    if type(value) is BSLXDTOList:
        raise TypeError('source XDTO Add requires exactly one argument')
    return value


def require_no_xdto_type_arguments(value):
    kind = type(value)
    if kind is BSLXDTODataValue or kind is BSLXDTODataObject:
        raise TypeError('source XDTO Type requires no arguments')
    return value


def require_no_xdto_factory_arguments(value):
    if type(value) is BSLXDTODataObject:
        raise TypeError('source XDTO Factory requires no arguments')
    return value


def require_string_codec_arity(value, operation, positional_count):
    kind = type(value)
    if kind is BSLXMLReader or kind is BSLJSONReader:
        expected = 1 if operation == 'setstring' else 0
    elif kind is BSLXMLWriter or kind is BSLJSONWriter:
        expected = 0
    else:
        return value
    if positional_count != expected:
        raise TypeError('source string codec method argument count')
    return value


_SOURCE_FACTORY_CODEC_COUNTS = {'readxml':2, 'writexml':4, 'readjson':2, 'writejson':2}


def reject_invalid_source_factory_codec_arguments(value):
    from yadinassi.formats.xml.xdto_io import BSLXDTOFactory
    if type(value) is BSLXDTOFactory:
        raise TypeError('source XDTO codec method argument count')
    return value


def reject_source_session_arguments(value):
    from yadinassi.application.source_host_session import SourceHostSession
    if type(value) is SourceHostSession:
        raise TypeError('source session query takes no arguments')
    return value


def reject_source_constant_arguments(value, operation):
    from yadinassi.db.metadata.source_constants_runtime import SourceConstantSet
    from yadinassi.db.metadata.source_constant_managers import SourceConstantValueManager
    kind = type(value)
    if kind is SourceConstantValueManager or (kind is SourceConstantSet and operation != 'metadata'):
        raise TypeError('source constant method takes no arguments')
    return value


ARITY_HELPERS = {
    '_SingleXDTOAdd': require_single_xdto_add,
    '_NoXDTOTypeArguments': require_no_xdto_type_arguments,
    '_NoXDTOFactoryArguments': require_no_xdto_factory_arguments,
    '_SourceStringCodecArity': require_string_codec_arity,
    '_InvalidSourceFactoryCodecArguments': reject_invalid_source_factory_codec_arguments,
    '_NoSourceSessionArguments': reject_source_session_arguments,
    '_NoSourceConstantArguments': reject_source_constant_arguments,
}


def bind_receiver_arity(emit, operation, value, positional_count):
    if emit.source_dispatch and positional_count:
        # These are receiver-dependent: other Add/Type methods keep their slots.
        if operation == 'add' and positional_count > 1:
            return call('_SingleXDTOAdd', value)
        if operation == 'type':
            return call('_NoXDTOTypeArguments', value)
        if operation == 'factory':
            return call('_NoXDTOFactoryArguments', value)
        if operation in ('read', 'write', 'metadata'):
            return call('_NoSourceConstantArguments', value, literal(operation))
        if operation == 'getbackgroundjob':
            return call('_NoSourceSessionArguments', value)
        supplied = _SOURCE_FACTORY_CODEC_COUNTS.get(operation)
        if supplied is not None and positional_count != supplied:
            return call('_InvalidSourceFactoryCodecArguments', value)
        if operation in ('setstring', 'close'):
            return call('_SourceStringCodecArity', value, literal(operation), literal(positional_count))
    return value

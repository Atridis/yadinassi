"""Closed application SELECT grammar; this AST is never database SQL.

Field projections, joins, grouping, aggregates and ordering are admitted.
Nested membership SELECTs are uncorrelated.
"""
from dataclasses import dataclass, fields, replace
from decimal import Decimal
from functools import lru_cache
import re



@dataclass(frozen=True, slots=True)
class Field:
    parts: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Aggregate:
    function: str
    field: object | None
    distinct: bool = False


@dataclass(frozen=True, slots=True)
class NullLiteral:
    pass


@dataclass(frozen=True, slots=True)
class Expression:
    operator: str
    arguments: tuple


@dataclass(frozen=True, slots=True)
class Source:
    catalog: str
    alias: str
    section: str | None = None
    temporary: bool = False
    external: bool = False
    family: str = 'catalog'
    period_boundary: object = None
    derived: object = None
    virtual_condition: object = None


@dataclass(frozen=True, slots=True)
class Destroy:
    name: str


@dataclass(frozen=True, slots=True)
class Join:
    source: Source
    kind: str
    predicate: object


@dataclass(frozen=True, slots=True)
class Parameter:
    name: str


@dataclass(frozen=True, slots=True)
class EnumLiteral:
    enum_name: str
    value_name: str


@dataclass(frozen=True, slots=True)
class Periodicity:
    kind: str


@dataclass(frozen=True, slots=True)
class Comparison:
    field: object
    operator: str
    value: object


@dataclass(frozen=True, slots=True)
class Membership:
    field: object
    values: object


@dataclass(frozen=True, slots=True)
class VirtualMembership:
    """Closed virtual-table array argument, not ordinary relational IN."""
    field: object
    values: object


@dataclass(frozen=True, slots=True)
class Hierarchy:
    field: object
    root: object


@dataclass(frozen=True, slots=True)
class Predicate:
    kind: str
    terms: tuple


@dataclass(frozen=True, slots=True)
class Projection:
    field: object
    alias: str
    explicit_alias: bool = False


@dataclass(frozen=True, slots=True)
class Order:
    field: object
    descending: bool


@dataclass(frozen=True, slots=True)
class Select:
    catalog: str
    source_alias: str
    projections: tuple[Projection, ...]
    predicate: Comparison | Predicate | None
    order: tuple[Order, ...]
    limit: int | None
    section: str | None = None
    joins: tuple[Join, ...] = ()
    groups: tuple[object, ...] = ()
    having: Comparison | Predicate | None = None
    distinct: bool = False
    temporary: bool = False
    into: str | None = None
    external: bool = False
    family: str = 'catalog'
    period_boundary: object = None
    derived: object = None
    virtual_condition: object = None


@dataclass(frozen=True, slots=True)
class Union:
    arms: tuple[Select, ...]
    all: tuple[bool, ...]
    order: tuple[Order, ...]
    into: str | None = None


_AGGREGATES = {'count':'count', 'количество':'count', 'sum':'sum', 'сумма':'sum',
               'avg':'avg', 'среднее':'avg', 'min':'min', 'минимум':'min',
               'max':'max', 'максимум':'max'}
_KEYWORDS = {
    'union':'union', 'объединить':'union', 'all':'all', 'все':'all',
    'into':'into', 'поместить':'into', 'destroy':'destroy', 'уничтожить':'destroy',
    'select':'select', 'выбрать':'select', 'top':'top', 'первые':'top',
    'from':'from', 'из':'from', 'as':'as', 'как':'as',
    'where':'where', 'где':'where', 'order':'order', 'упорядочить':'order',
    'by':'by', 'по':'by', 'asc':'asc', 'возр':'asc', 'desc':'desc', 'убыв':'desc',
    'in':'in', 'в':'in', 'hierarchy':'hierarchy', 'иерархии':'hierarchy', 'between':'between', 'между':'between',
    'and':'and', 'и':'and', 'or':'or', 'или':'or',
    'distinct':'distinct', 'различные':'distinct',
    'inner':'inner', 'внутреннее':'inner', 'left':'left', 'левое':'left',
    'right':'right', 'правое':'right', 'full':'full', 'полное':'full',
    'outer':'outer', 'внешнее':'outer', 'join':'join', 'соединение':'join',
    'on':'on', 'group':'group', 'сгруппировать':'group',
    'having':'having', 'имеющие':'having',
    'case':'case', 'выбор':'case', 'when':'when', 'когда':'when',
    'then':'then', 'тогда':'then', 'else':'else', 'иначе':'else',
    'end':'case_end', 'конец':'case_end',
    'is':'is', 'есть':'is', 'not':'not', 'не':'not', 'null':'null',
    'true':'true', 'истина':'true', 'false':'false', 'ложь':'false',
}
_TOKEN = re.compile(r'\s+|"(?:[^"\r\n]|"")*"|[0-9]+(?:\.[0-9]+)?|[^\W\d]\w*|<=|>=|<>|[&.,;()=<>+*/\-]', re.UNICODE)
_IDENTIFIER = re.compile(r'[^\W\d]\w*\Z', re.UNICODE)


def identifier(value):
    return type(value) is str and 0 < len(value) <= 128 and _IDENTIFIER.fullmatch(value) is not None


def _lex(text):
    if type(text) is not str:
        raise TypeError('Query text requires String')
    if not text:
        raise ValueError('Query text is empty')
    result = []
    pos = 0
    while pos < len(text):
        match = _TOKEN.match(text, pos)
        if match is None:
            raise ValueError('Unsupported query syntax')
        raw = match.group(); pos = match.end()
        if raw.isspace():
            continue
        if raw.startswith('"'):
            token = ('string', raw[1:-1].replace('""', '"'))
        elif raw[0].isascii() and raw[0].isdigit():
            if len(raw) > 39 or sum(c.isdigit() for c in raw) > 38:
                raise ValueError('Query number outside supported bounds')
            token = ('number', raw)
        elif identifier(raw):
            token = (_KEYWORDS.get(raw.casefold(), 'name'), raw)
        else:
            token = (raw, raw)
        result.append(token)
    return result + [('end', '')]


class _Parser:
    def __init__(self, text):
        self.tokens = _lex(text)
        self.position = 0

    def peek(self):
        return self.tokens[self.position][0]

    def take(self, kind):
        if self.peek() != kind:
            raise ValueError('Unsupported query syntax')
        value = self.tokens[self.position][1]
        self.position += 1
        return value

    def accept(self, kind):
        if self.peek() != kind:
            return False
        self.position += 1
        return True

    def field(self):
        parts = [self.take('name')]
        if self.accept('.'):
            parts.append(self.take('name'))
            if self.accept('.'):
                parts.append(self.take('name'))
        return Field(tuple(parts))

    def expression(self, *, aggregates=True, precedence=0):
        if self.peek() in ('+', '-'):
            operator = self.peek(); self.position += 1
            operand = self.expression(aggregates=aggregates, precedence=3)
            left = ((operand.copy_negate() if operator == '-' else operand) if type(operand) is Decimal
                    else Expression('unary' + operator, (operand,)))
        elif self.accept('('):
            left = self.expression(aggregates=aggregates)
            self.take(')')
        elif self.accept('case'):
            branches = []
            while self.accept('when'):
                condition = self.condition()
                self.take('then')
                branches.append((condition, self.expression(aggregates=aggregates)))
            if not branches: raise ValueError('CASE requires WHEN')
            otherwise = self.expression(aggregates=aggregates) if self.accept('else') else None
            self.take('case_end')
            left = Expression('case', (tuple(branches), otherwise))
        elif (self.peek() == 'name' and self.tokens[self.position + 1][0] == '('):
            function = self.take('name').casefold()
            self.take('(')
            if function in ('isnull', 'естьnull'):
                first = self.expression(aggregates=aggregates)
                self.take(',')
                left = Expression('coalesce', (first, self.expression(aggregates=aggregates)))
            elif function in ('value', 'значение'):
                family = self.take('name').casefold()
                if family not in ('enum', 'перечисление'):
                    raise ValueError('VALUE requires a declared enumeration literal')
                self.take('.')
                enum_name = self.take('name')
                self.take('.')
                left = EnumLiteral(enum_name, self.take('name'))
            elif aggregates and function in _AGGREGATES:
                function = _AGGREGATES[function]
                distinct = self.accept('distinct')
                field = None if self.accept('*') else self.expression(aggregates=False)
                if field is None and (function != 'count' or distinct):
                    raise ValueError('Only COUNT(*) admits a wildcard')
                left = Aggregate(function, field, distinct)
            else: raise ValueError('Unsupported query function or nested aggregate')
            self.take(')')
        elif self.accept('null'):
            left = NullLiteral()
        elif self.peek() == 'name':
            left = self.field()
        else:
            left = self.scalar()
        priorities = {'+': 1, '-': 1, '*': 2, '/': 2}
        while self.peek() in priorities and priorities[self.peek()] > precedence:
            operator = self.peek(); self.position += 1
            right = self.expression(aggregates=aggregates, precedence=priorities[operator])
            left = Expression(operator, (left, right))
        return left

    def source(self):
        if self.accept('('):
            derived = self.statement()
            if derived.into is not None:
                raise ValueError('Derived source cannot create a temporary table')
            self.take(')'); self.take('as')
            alias = self.take('name')
            return Source(alias, alias, derived=derived)
        if self.accept('&'):
            name = self.take('name')
            alias = self.take('name') if self.accept('as') else name
            return Source(name, alias, external=True)
        family = self.take('name')
        if self.peek() != '.':
            alias = self.take('name') if self.accept('as') else family
            return Source(family, alias, temporary=True)
        if family.casefold() not in ('catalog', 'справочник', 'document', 'документ', 'informationregister', 'регистрсведений', 'accumulationregister', 'регистрнакопления'):
            raise ValueError('Unsupported query source family')
        self.take('.')
        catalog = self.take('name')
        section = self.take('name') if self.accept('.') else None
        source_family = ('document' if family.casefold() in ('document', 'документ') else
                         'accumulation_register' if family.casefold() in ('accumulationregister', 'регистрнакопления') else
                         'information_register' if family.casefold() in ('informationregister', 'регистрсведений') else 'catalog')
        boundary = None
        virtual_condition = None
        if source_family == 'information_register' and section is not None:
            names={'slicelast':'last','срезпоследних':'last','slicefirst':'first','срезпервых':'first'}
            if section.casefold() not in names: raise ValueError('Unsupported information-register virtual source')
            section=names[section.casefold()]
            self.take('('); self.take('&'); boundary=Parameter(self.take('name'))
            if self.accept(',') and self.peek() != ')':
                virtual_condition = self.dimension_condition()
            self.take(')')
        if source_family == 'accumulation_register' and section is not None:
            names = {'balance': 'balance', 'остатки': 'balance',
                     'turnovers': 'turnovers', 'обороты': 'turnovers',
                     'balanceandturnovers': 'balance_and_turnovers',
                     'остаткииобороты': 'balance_and_turnovers'}
            if section.casefold() not in names:
                raise ValueError('Unsupported accumulation-register virtual source')
            section = names[section.casefold()]
            self.take('('); self.take('&'); start = Parameter(self.take('name'))
            boundary = (start,)
            if section == 'balance':
                if self.accept(',') and self.peek() != ')':
                    virtual_condition = self.dimension_condition()
            else:
                self.take(','); self.take('&'); boundary += (Parameter(self.take('name')),)
                if self.accept(','):
                    if self.peek() not in (',', ')'):
                        periodicity = {'day': 'day', 'день': 'day',
                                       'month': 'month', 'месяц': 'month'}.get(self.take('name').casefold())
                        if periodicity is None:
                            raise ValueError('Unsupported accumulation periodicity')
                        boundary += (Periodicity(periodicity),)
                    if self.accept(','):
                        # BalanceAndTurnovers has an intervening completion
                        # method slot. Only its native default (empty) is open.
                        if section == 'balance_and_turnovers':
                            if self.peek() != ')':
                                self.take(',')
                                if self.peek() != ')':
                                    virtual_condition = self.dimension_condition()
                        elif self.peek() != ')':
                            virtual_condition = self.dimension_condition()
            self.take(')')
        alias = self.take('name') if self.accept('as') else (section or catalog)
        return Source(catalog, alias, section, family=source_family, period_boundary=boundary, virtual_condition=virtual_condition)

    def dimension_condition(self):
        """Explicit virtual argument, never an inferred WHERE pushdown."""
        terms = []
        while True:
            if self.accept('('):
                terms.append(self.dimension_condition())
                self.take(')')
            else:
                field = Field((self.take('name'),))
                if self.accept('in'):
                    # Native typed12 case4: the parentheses are required for
                    # both Array and FixedArray. No lists/literals/subquery.
                    self.take('('); self.take('&')
                    terms.append(VirtualMembership(field, Parameter(self.take('name'))))
                    self.take(')')
                else:
                    self.take('='); self.take('&')
                    terms.append(Comparison(field, 'eq', Parameter(self.take('name'))))
            if not self.accept('and'):
                break
        return terms[0] if len(terms) == 1 else Predicate('and', tuple(terms))

    def scalar(self):
        if self.accept('&'):
            return Parameter(self.take('name'))
        if self.peek() == 'string':
            return self.take('string')
        if self.accept('true'):
            return True
        if self.accept('false'):
            return False
        sign = '-' if self.accept('-') else ''
        if not sign:
            self.accept('+')
        return Decimal(sign + self.take('number'))

    def condition(self):
        terms = [self.conjunction()]
        while self.accept('or'):
            terms.append(self.conjunction())
        return terms[0] if len(terms) == 1 else Predicate('or', tuple(terms))

    def conjunction(self):
        terms = [self.atom()]
        while self.accept('and'):
            terms.append(self.atom())
        return terms[0] if len(terms) == 1 else Predicate('and', tuple(terms))

    def atom(self):
        if self.accept('not'):
            return Predicate('not', (self.atom(),))
        if self.peek() == '(':
            # Decide from the matching close instead of recursively reparsing a
            # failed predicate as arithmetic. This bounds work for nested input.
            nesting, close = 0, None
            for position in range(self.position, len(self.tokens)):
                token = self.tokens[position][0]
                if token == '(': nesting += 1
                elif token == ')':
                    nesting -= 1
                    if nesting == 0:
                        close = position
                        break
            if close is None: raise ValueError('Unclosed query parenthesis')
            follows = self.tokens[close + 1][0]
            if follows not in ('=', '<>', '<', '<=', '>', '>=', 'is', 'in', 'not', 'between', '+', '-', '*', '/'):
                self.position += 1
                result = self.condition()
                self.take(')')
                return result
        field = self.expression()
        if self.accept('is'):
            negate = self.accept('not')
            self.take('null')
            return Comparison(field, 'is_not_null' if negate else 'is_null', None)
        negate = self.accept('not')
        if self.peek() in ('in', 'between'):
            operator = self.peek(); self.position += 1
            if operator == 'between':
                lower = self.expression(); self.take('and'); upper = self.expression()
                result = Predicate('and', (Comparison(field, 'ge', lower), Comparison(field, 'le', upper)))
            elif self.accept('hierarchy'):
                self.take('('); root=self.expression(); self.take(')')
                result=Hierarchy(field,root)
                return Predicate('not',(result,)) if negate else result
            else:
                if self.peek() == '&':
                    self.take('&'); values = Parameter(self.take('name'))
                else:
                    self.take('(')
                    if self.peek() == 'select':
                        values = self.statement()
                        if values.into is not None: raise ValueError('Membership subquery cannot create a temporary table')
                    else:
                        items = [self.expression()]
                        while self.accept(','):
                            items.append(self.expression())
                        values = tuple(items)
                    self.take(')')
                result = Membership(field, values)
            return Predicate('not', (result,)) if negate else result
        if negate: raise ValueError('NOT after an expression requires IN or BETWEEN')
        operators = {'=':'eq', '<>':'ne', '<':'lt', '<=':'le', '>':'gt', '>=':'ge'}
        if self.peek() not in operators:
            raise ValueError('Unsupported query comparison')
        operator = operators[self.peek()]
        self.position += 1
        return Comparison(field, operator, self.expression())

    def parse(self, *, complete=True):
        self.take('select')
        distinct = self.accept('distinct')
        limit = None
        if self.accept('top'):
            raw = self.take('number')
            if not raw.isascii() or not raw.isdigit():
                raise ValueError('TOP requires a positive integer')
            limit = int(raw)
            if limit < 1:
                raise ValueError('TOP outside supported bounds')
        projections = []
        while True:
            field = self.expression()
            explicit = self.accept('as')
            if explicit: alias = self.take('name')
            elif type(field) is Aggregate: alias = field.function
            elif type(field) is Field: alias = field.parts[-1]
            else: raise ValueError('Computed query projection requires AS alias')
            projections.append(Projection(field, alias, explicit))
            if not self.accept(','):
                break
        if len({p.alias.casefold() for p in projections}) != len(projections):
            raise ValueError('Duplicate query output column')
        into = self.take('name') if self.accept('into') else None
        self.take('from')
        source = self.source()
        joins = []
        while self.peek() in ('inner', 'left', 'right', 'full', 'join'):
            kind = self.peek() if self.peek() in ('left', 'right', 'full') else 'inner'
            if kind != 'inner': self.take(kind); self.accept('outer')
            else: self.accept('inner')
            self.take('join')
            other = self.source()
            if not self.accept('on'): self.take('by')
            joins.append(Join(other, kind, self.condition()))
        aliases = [source.alias.casefold()] + [j.source.alias.casefold() for j in joins]
        if len(set(aliases)) != len(aliases): raise ValueError('Duplicate query source alias')
        predicate = self.condition() if self.accept('where') else None
        groups = []
        if self.accept('group'):
            self.take('by')
            while True:
                groups.append(self.expression(aggregates=False))
                if not self.accept(','): break
        having = self.condition() if self.accept('having') else None
        order = []
        if self.accept('order'):
            self.take('by')
            while True:
                field = self.expression()
                descending = self.accept('desc')
                if not descending:
                    self.accept('asc')
                order.append(Order(field, descending))
                if not self.accept(','):
                    break
        if complete: self.take('end')
        return Select(source.catalog, source.alias, tuple(projections), predicate,
                      tuple(order), limit, source.section, tuple(joins), tuple(groups), having, distinct, source.temporary, into, source.external, source.family, source.period_boundary, source.derived, source.virtual_condition)


    def statement(self):
        first = self.parse(complete=False)
        if self.peek() != 'union': return first
        arms, modes = [first], []
        while self.accept('union'):
            if arms[-1].order:
                raise ValueError('UNION admits only one final output ORDER BY')
            modes.append(self.accept('all'))
            arm = self.parse(complete=False)
            if arm.into is not None:
                raise ValueError('UNION INTO belongs only to the first SELECT')
            arms.append(arm)
        order = arms[-1].order
        arms[-1] = replace(arms[-1], order=())
        arms[0] = replace(arms[0], into=None)
        return Union(tuple(arms), tuple(modes), order, first.into)


def parse_query(text):
    parser = _Parser(text)
    result = parser.statement()
    parser.take('end')
    return result


def parse_package(text):
    """Parse a complete package, with one optional trailing semicolon."""
    parser = _Parser(text)
    statements = []
    while True:
        if parser.accept('destroy'):
            statement = Destroy(parser.take('name'))
        else:
            statement = parser.statement()
        statements.append(statement)
        if not parser.accept(';') or parser.peek() == 'end':
            break
    parser.take('end')
    return tuple(statements)


@lru_cache(maxsize=128)
def execution_package(text):
    """Parse lazily at Execute and share successful syntax by exact text."""
    # Only immutable grammar nodes are shared, never bound metadata, parameter
    # values, temp tables, execution budgets, or query results.
    return parse_package(text)


# Leaves contain only scalar grammar data. Rewriting a source can change
# the source itself or its ancestors, never an independent expression.
_SOURCE_TREE_BRANCHES = (Aggregate, Expression, Source, Join, Comparison,
                         Membership, VirtualMembership, Hierarchy, Predicate,
                         Projection, Order, Select, Union)


def rewrite_sources(node, source_changes):
    """Rewrite immutable query sources, sharing untouched syntax with the parser."""
    if type(node) is tuple:
        result = tuple(rewrite_sources(item, source_changes) for item in node)
        for old, new in zip(node, result):
            if old is not new:
                return result
        return node
    if type(node) not in _SOURCE_TREE_BRANCHES:
        return node
    changes = {}
    for field in fields(node):
        old = getattr(node, field.name)
        new = rewrite_sources(old, source_changes)
        if new is not old:
            changes[field.name] = new
    if type(node) in (Select, Source) and node.derived is None:
        changes.update(source_changes(node))
    return replace(node, **changes) if changes else node


def walk_nodes(value):
    """Walk only closed grammar nodes, including nested membership sources."""
    from dataclasses import fields
    node_types = (Field, Aggregate, NullLiteral, Expression, Source, Destroy, Join,
                  Parameter, EnumLiteral, Periodicity, Comparison, Membership, VirtualMembership, Hierarchy, Predicate, Projection, Order, Select, Union)
    if type(value) is tuple:
        for item in value: yield from walk_nodes(item)
    elif type(value) in node_types:
        yield value
        for field in fields(value): yield from walk_nodes(getattr(value, field.name))


def selects(statements):
    return (node for node in walk_nodes(statements) if type(node) is Select)


def extended_filters(statement):
    return any(type(node) is Membership or (type(node) is Source and node.derived is not None)
               or (type(node) is Select and node.derived is not None)
               or (type(node) is Predicate and node.kind == 'not')
               for node in walk_nodes(statement))

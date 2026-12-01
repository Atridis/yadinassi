"""Recursive-descent statements and precedence-climbing expressions."""

from dataclasses import fields

from . import ast
from yadinassi.types.errors import BSLError, IncompleteInput
from .lexer import Lexer, Token
from yadinassi.types.values import NULL


PRECEDENCE = {
    "OR": 1, "AND": 2,
    "=": 3, "<>": 3, "<": 3, "<=": 3, ">": 3, ">=": 3,
    "+": 4, "-": 4,
    "*": 5, "/": 5, "%": 5,
}


def reject_loop_local_var(token: Token) -> None:
    """Report an invalid procedural declaration at its Var token."""
    raise BSLError("Объявление переменной внутри цикла подпрограммы недопустимо",
                   token.source, token.line, token.column)


def validate_supplied_loop_declarations(statements: list[ast.Node]) -> None:
    """Apply the source rule to routine bodies provided as ASTs."""
    stack = [(node.body, False) for node in reversed(statements) if type(node) is ast.Routine]
    while stack:
        value, in_loop = stack.pop()
        kind = type(value)
        if kind in (list, tuple):
            stack.extend((item, in_loop) for item in reversed(value))
        elif kind in (ast.For, ast.ForEach, ast.While):
            stack.append((value.body, True))
        elif kind is ast.If:
            stack.append((value.otherwise, in_loop))
            stack.extend((body, in_loop) for _, body in reversed(value.branches))
        elif kind is ast.Try:
            stack.extend(((value.handler, in_loop), (value.body, in_loop)))
        elif kind is ast.Var and in_loop:
            reject_loop_local_var(value.token)


class Parser:
    def __init__(self, tokens: list[Token], compilation_context: str | None = None):
        self.compilation_context = compilation_context
        self.tokens = tokens
        self.pos = 0
        self.loop_depth = 0
        self.block_depth = 0
        self.handler_depth = 0
        self.routine_kind: str | None = None
        self.routine_is_async = False
        self.parameter_names: set[str] = set()

    @property
    def current(self) -> Token:
        return self.tokens[self.pos]

    def accept(self, kind: str) -> Token | None:
        if self.current.kind == kind:
            token = self.current
            self.pos += 1
            return token
        return None

    def fail(self, message: str) -> None:
        token = self.current
        error = IncompleteInput if token.kind == "EOF" else BSLError
        raise error(message, token.source, token.line, token.column)

    def expect(self, kind: str) -> Token:
        token = self.accept(kind)
        if token is None:
            self.fail(f"Ожидается {kind}, получено {self.current.value!r}")
        return token

    def parse(self) -> list[ast.Node]:
        statements = []
        routines = set()
        regions = []
        while self.current.kind != "EOF":
            self.region_directives(regions)
            if self.current.kind == "EOF":
                break
            if self.accept(";"):
                continue
            if token := self.accept("IMPORT"):
                statements.append(ast.Import(token, token.value))
                continue
            if token := self.accept("SERVERROOTBEGIN"):
                body = self.block({"SERVERROOTEND"})
                self.expect("SERVERROOTEND")
                if any(isinstance(node, (ast.Var, ast.Import)) for node in body):
                    self.fail("Серверный инициализатор не допускает объявлений и импортов")
                statements.append(ast.ServerInitializer(token, body))
                continue
            execution_context = "client"
            module_context = True
            is_dual = False
            annotation = (self.accept("ATCLIENT") or self.accept("ATSERVER")
                          or self.accept("ATSERVERNOCONTEXT")
                          or self.accept("ATCLIENTATSERVERNOCONTEXT"))
            if annotation:
                is_dual = annotation.kind == "ATCLIENTATSERVERNOCONTEXT"
                module_context = annotation.kind not in {"ATSERVERNOCONTEXT", "ATCLIENTATSERVERNOCONTEXT"}
                execution_context = ("client" if annotation.kind == "ATCLIENT" or
                                     is_dual and self.compilation_context == "dual_client" else "server")
                annotation_context = ("dual_" + execution_context if is_dual else
                                      execution_context if module_context else "server_nocontext")
                if not module_context and self.current.kind == "VAR":
                    self.fail("Директива без контекста недопустима для переменной")
                if self.current.kind not in ("ASYNC", "FUNCTION", "PROCEDURE", "VAR"):
                    self.fail("После директивы исполнения ожидается объявление процедуры, функции или переменной")
                if self.compilation_context and annotation_context != self.compilation_context:
                    if self.accept("ASYNC"):
                        if self.current.kind not in ("FUNCTION", "PROCEDURE"):
                            self.fail("После Асинх ожидается процедура или функция")
                    ending = ";" if self.current.kind == "VAR" else "END" + self.current.kind
                    while self.current.kind not in {ending, "EOF"}:
                        self.pos += 1
                    self.expect(ending)
                    continue
            async_token = self.accept("ASYNC")
            if async_token:
                if self.current.kind not in ("FUNCTION", "PROCEDURE"):
                    self.fail("После Асинх ожидается процедура или функция")
                if is_dual:
                    self.fail("Асинх для двойной подпрограммы без контекста пока не поддерживается")
                if execution_context != "client":
                    self.fail("Асинх поддерживается только на клиенте")
            if self.current.kind in ("FUNCTION", "PROCEDURE"):
                token = self.current
                kind = token.kind
                self.pos += 1
                name = self.expect("IDENT").value
                if name.casefold() in routines:
                    self.fail(f"Повторное объявление процедуры или функции: {name}")
                routines.add(name.casefold())
                self.expect("(")
                parameters = self.parameters()
                exported = bool(self.accept("EXPORT"))
                self.routine_kind = kind
                self.routine_is_async = bool(async_token)
                self.parameter_names = {parameter.name.casefold() for parameter in parameters}
                try:
                    body = self.block({"END" + kind})
                    self.expect("END" + kind)
                finally:
                    self.routine_kind = None
                    self.routine_is_async = False
                    self.parameter_names = set()
                statements.append(ast.Routine(
                    token, name, parameters, kind == "FUNCTION", exported, body,
                    execution_context=execution_context, is_async=bool(async_token),
                    module_context=module_context, is_dual=is_dual))
                # Routine brackets are not statements and need no semicolon.
                continue
            node = self.statement()
            if annotation and isinstance(node, ast.Var):
                node.execution_context = execution_context
                if execution_context == "server" and node.exported_names:
                    self.fail("Экспорт серверной переменной пока не поддерживается")
            statements.append(node)
            separated = self.accept(";") or isinstance(statements[-1], ast.Label)
            self.region_directives(regions)
            if not separated and self.current.kind != "EOF":
                self.fail("Ожидается ';' между операторами")
        self.expect("EOF")
        validate_labels(statements)
        validate_async(statements)
        return statements

    def parameters(self) -> list[ast.Parameter]:
        parameters = []
        names = set()
        if self.accept(")"):
            return parameters
        while True:
            by_value = bool(self.accept("VAL"))
            token = self.expect("IDENT")
            name = token.value
            if name.casefold() in names:
                self.fail(f"Повторное объявление параметра: {name}")
            names.add(name.casefold())
            default = self.parameter_default() if self.accept("=") else None
            parameters.append(ast.Parameter(token, name, by_value, default))
            if not self.accept(","):
                self.expect(")")
                return parameters

    def parameter_default(self) -> ast.Node:
        # BSL defaults are constants, not arbitrary expressions or Python defaults.
        token = self.current
        if token.kind in ("+", "-"):
            self.pos += 1
            value = self.expect("NUMBER")
            default = ast.Unary(token, token.kind, ast.Literal(value, value.value))
        elif token.kind in ("NUMBER", "STRING", "DATE", "TRUE", "FALSE", "UNDEFINED", "NULL"):
            default = self.primary()
        else:
            self.fail("Ожидается литерал значения параметра по умолчанию")
        if self.current.kind not in (",", ")"):
            self.fail("Значение параметра по умолчанию должно быть литералом")
        return default

    def block(self, endings: set[str]) -> list[ast.Node]:
        self.block_depth += 1
        try:
            return self._block(endings)
        finally:
            self.block_depth -= 1

    def _block(self, endings: set[str]) -> list[ast.Node]:
        statements = []
        regions = []
        while True:
            self.region_directives(regions)
            if self.current.kind in endings:
                break
            if self.current.kind == "EOF":
                self.fail("Не завершен блок: ожидается " + "/".join(sorted(endings)))
            if self.accept(";"):
                continue
            statements.append(self.statement())
            separated = self.accept(";") or isinstance(statements[-1], ast.Label)
            self.region_directives(regions)
            if not separated and self.current.kind not in endings:
                self.fail("Ожидается ';' между операторами")
        if regions:
            self.fail("Область пересекает границу синтаксической конструкции")
        return statements

    def region_directives(self, regions: list[Token]) -> None:
        # Regions share the surrounding statement list and its variable/routine scope.
        # Each block owns its nesting, so a region cannot cross a routine or branch.
        while self.current.kind in {"REGION", "ENDREGION"}:
            if self.current.kind == "REGION":
                regions.append(self.current)
            elif not regions:
                self.fail("Область пересекает границу синтаксической конструкции")
            else:
                regions.pop()
            self.pos += 1

    def statement(self) -> ast.Node:
        token = self.current
        if self.accept("EXECUTE"):
            if self.accept("("):
                expression = self.expression()
                self.expect(")")
            else:
                expression = self.expression()
            return ast.Execute(token, expression)
        if self.accept("~"):
            name = self.expect("IDENT").value
            self.expect(":")
            return ast.Label(token, name)
        if self.accept("GOTO"):
            self.expect("~")
            return ast.Goto(token, self.expect("IDENT").value)
        if token.kind in {"ATCLIENT", "ATSERVER", "ATSERVERNOCONTEXT", "ATCLIENTATSERVERNOCONTEXT"}:
            self.fail("Директива исполнения допустима только перед подпрограммой уровня модуля")
        if token.kind == "IMPORT":
            self.fail("Импорт допустим только на уровне модуля")
        if token.kind in ("ASYNC", "FUNCTION", "PROCEDURE"):
            self.fail("Процедуры и функции допустимы только на уровне модуля")
        if self.accept("RETURN"):
            if self.routine_kind is None:
                self.fail("Возврат допустим только внутри процедуры или функции")
            empty = self.current.kind in {";", "ENDPROCEDURE", "ENDFUNCTION", "ENDIF", "ELSE", "ELSIF", "ENDDO", "EXCEPT", "ENDTRY", "ENDREGION"}
            if self.routine_kind == "PROCEDURE" and not empty:
                self.fail("Процедура не может возвращать значение")
            return ast.Return(token, None if empty else self.expression())
        if self.accept("TRY"):
            body = self.block({"EXCEPT"})
            self.expect("EXCEPT")
            self.handler_depth += 1
            try:
                handler = self.block({"ENDTRY"})
                self.expect("ENDTRY")
            finally:
                self.handler_depth -= 1
            return ast.Try(token, body, handler)
        if self.accept("RAISE"):
            empty = self.current.kind in {
                ";", "EOF", "ENDPROCEDURE", "ENDFUNCTION", "ENDIF", "ELSE",
                "ELSIF", "ENDDO", "EXCEPT", "ENDTRY", "ENDREGION",
            }
            if empty and not self.handler_depth:
                self.fail("ВызватьИсключение без выражения допустимо только внутри Исключение")
            if empty:
                return ast.Raise(token, None)
            # A leading group is still an ordinary expression (Raise (a) + b).
            # Only a comma after its first expression selects the functional form.
            start = self.pos
            if self.accept("("):
                value = self.expression()
                if self.accept(","):
                    optional = []
                    while True:
                        if self.current.kind in {",", ")"}:
                            optional.append(ast.OmittedArgument(self.current))
                        else:
                            optional.append(self.expression())
                        if len(optional) > 4:
                            self.fail("ВызватьИсключение ожидает не более 5 аргументов")
                        if not self.accept(","):
                            break
                    self.expect(")")
                    return ast.Raise(token, value, optional)
                self.pos = start
            return ast.Raise(token, self.expression())
        if self.accept("IF"):
            branches = []
            while True:
                condition = self.expression()
                self.expect("THEN")
                branches.append((condition, self.block({"ELSIF", "ELSE", "ENDIF"})))
                if not self.accept("ELSIF"):
                    break
            otherwise = self.block({"ENDIF"}) if self.accept("ELSE") else []
            self.expect("ENDIF")
            return ast.If(token, branches, otherwise)
        if self.accept("FOR"):
            if self.accept("EACH"):
                name = self.expect("IDENT").value
                self.expect("IN")
                collection = self.expression()
                return ast.ForEach(token, name, collection, self.loop_body())
            name = self.expect("IDENT").value
            self.expect("=")
            start = self.expression()
            self.expect("TO")
            end = self.expression()
            return ast.For(token, name, start, end, self.loop_body())
        if self.accept("WHILE"):
            condition = self.expression()
            return ast.While(token, condition, self.loop_body())
        if token.kind in ("BREAK", "CONTINUE"):
            if not self.loop_depth:
                self.fail("Прервать/Продолжить допустимы только внутри цикла")
            self.pos += 1
            return ast.Break(token) if token.kind == "BREAK" else ast.Continue(token)
        if self.accept("VAR"):
            if self.routine_kind is not None and self.loop_depth:
                reject_loop_local_var(token)
            if self.compilation_context == "server" and self.routine_kind is None and self.block_depth:
                self.fail("Объявления внутри серверного инициализатора не поддерживаются")
            names = []
            exported = []
            while True:
                name = self.expect("IDENT").value
                names.append(name)
                if self.current.kind == "EXPORT":
                    if self.routine_kind is not None or self.block_depth:
                        self.fail("Экспорт переменной поддерживается только на уровне модуля")
                    self.pos += 1
                    exported.append(name)
                if not self.accept(","):
                    break
            for name in names:
                if name.casefold() in self.parameter_names:
                    self.fail(f"Переменная уже объявлена как параметр: {name}")
            return ast.Var(token, names, tuple(exported))
        # Assignment is a statement, while '=' in an expression is comparison.
        if token.kind == "IDENT":
            start = self.pos
            target = self.postfix(self.primary())
            if self.accept("="):
                if not isinstance(target, (ast.Name, ast.Index, ast.Attribute)):
                    self.fail("Недопустимая цель присваивания")
                return ast.Assign(token, target, self.expression())
            self.pos = start
        return ast.ExpressionStatement(token, self.expression())

    def loop_body(self) -> list[ast.Node]:
        self.expect("DO")
        self.loop_depth += 1
        try:
            body = self.block({"ENDDO"})
            self.expect("ENDDO")
            return body
        finally:
            self.loop_depth -= 1

    def expression(self, minimum: int = 1) -> ast.Node:
        token = self.current
        if token.kind == "AWAIT":
            if not self.routine_is_async:
                self.fail("Ждать допустимо только внутри асинхронной подпрограммы клиента")
            self.pos += 1
            # Bounded implementation: Await binds like a numeric unary operator.
            # Calls/member/index access belong to its operand; group a compound
            # operand explicitly. Native binary-operator precedence is unverified.
            left = ast.Await(token, self.expression(6))
        elif token.kind in ("+", "-", "NOT"):
            self.pos += 1
            # NOT binds less tightly than comparisons, but more tightly than AND.
            left = ast.Unary(token, token.kind, self.expression(3 if token.kind == "NOT" else 6))
        else:
            left = self.postfix(self.primary())
        while PRECEDENCE.get(self.current.kind, 0) >= minimum:
            token = self.current
            self.pos += 1
            right = self.expression(PRECEDENCE[token.kind] + 1)
            left = ast.Binary(token, left, token.kind, right)
        return left

    def primary(self) -> ast.Node:
        token = self.current
        if token.kind in ("NUMBER", "STRING", "DATE", "TRUE", "FALSE", "UNDEFINED", "NULL"):
            self.pos += 1
            value = {"TRUE": True, "FALSE": False, "UNDEFINED": None, "NULL": NULL}.get(token.kind, token.value)
            return ast.Literal(token, value)
        if self.accept("IDENT"):
            return ast.Name(token, token.value)
        if self.accept("REGION"):
            # EDT admits a complete expression as a region's contents, including
            # an optional trailing semicolon. The region adds no runtime node.
            value = self.expression()
            self.accept(";")
            self.expect("ENDREGION")
            return value
        if self.accept("?"):
            self.expect("(")
            condition = self.expression()
            self.expect(",")
            when_true = self.expression()
            self.expect(",")
            when_false = self.expression()
            self.expect(")")
            return ast.Conditional(token, condition, when_true, when_false)
        if self.accept("("):
            value = self.expression()
            self.expect(")")
            return ast.Group(token, value)
        if self.accept("NEW"):
            if self.accept("("):
                type_expression = self.expression()
                parameters = self.expression() if self.accept(",") else None
                self.expect(")")
                return ast.DynamicNew(token, type_expression, parameters)
            name = self.expect("IDENT").value
            arguments = self.arguments() if self.accept("(") else []
            return ast.New(token, name, arguments)
        self.fail(f"Ожидается выражение, получено {token.value!r}")

    def postfix(self, value: ast.Node) -> ast.Node:
        while True:
            if token := self.accept("("):
                value = ast.Call(token, value, self.arguments())
            elif self.current.kind == ".":
                receiver = value
                while isinstance(receiver, ast.Group):
                    receiver = receiver.expression
                # Native BSL rejects direct member access on a static New,
                # including a parenthesized New. This is a syntax restriction,
                # independent of the type or the member's runtime availability.
                # Functional New(...) is not covered by that native evidence.
                if isinstance(receiver, ast.New):
                    self.fail("Недопустимое обращение к свойству или методу "
                              "непосредственно после конструктора")
                token = self.expect(".")
                # Execute and the documented JSONValueType.Null are member
                # names after a dot, without changing their standalone tokens.
                # Stream.Seek is named Перейти in Russian, also a statement
                # keyword. After a dot it is an ordinary member, not a jump.
                member = self.accept("EXECUTE") or self.accept("NULL") or self.accept("GOTO") or self.expect("IDENT")
                value = ast.Attribute(token, value, member.value)
            elif token := self.accept("["):
                index = self.expression()
                self.expect("]")
                value = ast.Index(token, value, index)
            else:
                return value

    def arguments(self) -> list[ast.Node]:
        arguments = []
        if self.accept(")"):
            return arguments
        while True:
            if self.current.kind in {",", ")"}:
                arguments.append(ast.OmittedArgument(self.current))
            else:
                arguments.append(self.expression())
            if not self.accept(","):
                break
        self.expect(")")
        return arguments



def validate_async(statements: list[ast.Node]) -> None:
    """Validate async scope even for caller-supplied ASTs, before any effects.

    Walk expression fields and all branches, including unreachable bodies. Routine
    parameter defaults are outside the async body and cannot contain Await.
    """
    def fail(node: ast.Node, message: str) -> None:
        token = node.token
        raise BSLError(message, token.source, token.line, token.column)

    def visit(value: object, in_routine: bool = False, is_async: bool = False,
              top_level: bool = False) -> None:
        if isinstance(value, ast.ServerInitializer):
            if not top_level:
                fail(value, "Серверный инициализатор допустим только на уровне модуля")
            # Initializers have their own synchronous server scope, never the
            # enclosing caller's async permission (including supplied ASTs).
            visit(value.body, False, False)
        elif isinstance(value, ast.Routine):
            if in_routine or not top_level:
                fail(value, "Процедуры и функции допустимы только на уровне модуля")
            if type(value.is_async) is not bool:
                fail(value, "Признак асинхронной подпрограммы должен быть булевым")
            if type(value.is_dual) is not bool:
                fail(value, "Признак двойной подпрограммы должен быть булевым")
            if value.is_dual:
                if value.module_context is not False or value.execution_context not in {"client", "server"}:
                    fail(value, "Двойная подпрограмма требует сторону клиента или сервера без контекста")
                if value.is_async:
                    fail(value, "Асинх для двойной подпрограммы без контекста пока не поддерживается")
            if value.is_async and (value.execution_context != "client" or not value.module_context):
                fail(value, "Асинх поддерживается только на клиенте")
            visit(value.parameters, True, False)
            visit(value.body, True, value.is_async)
        elif isinstance(value, ast.Node):
            if isinstance(value, ast.Await) and not is_async:
                fail(value, "Ждать допустимо только внутри асинхронной подпрограммы клиента")
            for field in fields(value):
                if field.name != "token":
                    visit(getattr(value, field.name), in_routine, is_async)
        elif isinstance(value, (list, tuple)):
            for item in value:
                visit(item, in_routine, is_async, top_level)

    visit(statements, top_level=True)


def validate_labels(statements: list[ast.Node]) -> None:
    """Resolve one routine/module at a time, before any execution side effects.

    The current interpreter supports jumping within an active statement list or
    outward to an ancestor list. Entering an inactive block is deliberately an
    explicit implementation boundary, not an asserted restriction of native BSL.
    """
    labels: dict[str, tuple[ast.Label, tuple[int, ...]]] = {}
    jumps: list[tuple[ast.Goto, tuple[int, ...]]] = []

    def fail(node: ast.Node, message: str) -> None:
        token = node.token
        raise BSLError(message, token.source, token.line, token.column)

    def collect(body: list[ast.Node], parents: tuple[int, ...]) -> None:
        path = (*parents, id(body))
        for node in body:
            if isinstance(node, ast.Label):
                name = node.name.casefold()
                if name in labels:
                    fail(node, f"Повторное объявление метки: {node.name}")
                labels[name] = (node, path)
            elif isinstance(node, ast.Goto):
                jumps.append((node, path))
            elif isinstance(node, (ast.Routine, ast.ServerInitializer)):
                validate_labels(node.body)
            elif isinstance(node, ast.If):
                for _, branch in node.branches:
                    collect(branch, path)
                collect(node.otherwise, path)
            elif isinstance(node, (ast.For, ast.ForEach, ast.While)):
                collect(node.body, path)
            elif isinstance(node, ast.Try):
                collect(node.body, path)
                collect(node.handler, path)

    collect(statements, ())
    for node, path in jumps:
        target = labels.get(node.name.casefold())
        if target is None:
            fail(node, f"Метка не определена: {node.name}")
        target_path = target[1]
        if path[:len(target_path)] != target_path:
            fail(node, f"Переход внутрь другого блока пока не поддерживается: {node.name}")


def parse(text: str, source: str = "<строка>", *,
          compilation_profile: str = "standalone") -> list[ast.Node]:
    client = Parser(Lexer(text, source, compilation_profile=compilation_profile).tokens(), "client").parse()
    server_tokens = Lexer(text, source, execution_context="server",
                          server_declarations_only=True,
                          compilation_profile=compilation_profile).tokens()
    server = Parser(server_tokens, "server").parse()
    nocontext_tokens = Lexer(text, source, execution_context="server_nocontext",
                             compilation_profile=compilation_profile).tokens()
    nocontext = Parser(nocontext_tokens, "server_nocontext").parse()
    # Side selection and logical context are independent. Compile two bodies,
    # retaining the original function token as their shared family provenance.
    dual = []
    for profile in ("dual_client", "dual_server"):
        tokens = Lexer(text, source, execution_context=profile,
                       compilation_profile=compilation_profile).tokens()
        dual.extend(Parser(tokens, profile).parse())
    dual = [node for node in dual if isinstance(node, ast.Routine) and node.is_dual]
    if dual:
        by_position = {}
        for node in dual:
            token = node.token
            by_position.setdefault((token.line, token.column), []).append(node)
        for family in by_position.values():
            if len(family) == 1:
                # Only the preprocessor may produce a lone variant. Keep its
                # provenance off the ordinary Routine schema.
                family[0]._dual_single_side = True
    return [node for node in client if not (
        isinstance(node, (ast.Routine, ast.Var)) and node.execution_context == "server"
    )] + [node for node in server if (
        isinstance(node, ast.ServerInitializer) or
        isinstance(node, (ast.Routine, ast.Var)) and node.execution_context == "server"
    )] + [node for node in nocontext if (
        isinstance(node, ast.Routine) and not node.module_context
    )] + dual


def parse_expression(text: str, source: str = "<Вычислить>") -> ast.Node:
    """Parse exactly one BSL expression, without module preprocessing/effects."""
    parser = Parser(Lexer(text, source, allow_directives=False).tokens())
    expression = parser.expression()
    parser.expect("EOF")
    return expression


def parse_fragment(text: str, source: str = "<Выполнить>") -> list[ast.Node]:
    """Parse a complete dynamic statement fragment, without module declarations."""
    tokens = Lexer(text, source, allow_directives=False).tokens()
    # Reject declarations anywhere, including unreachable branches, before effects.
    for token in tokens:
        if token.kind in {"VAR", "ASYNC", "FUNCTION", "PROCEDURE", "ATCLIENT",
                          "ATSERVER", "ATSERVERNOCONTEXT", "ATCLIENTATSERVERNOCONTEXT", "IMPORT"}:
            raise BSLError("Выполнить: объявления и импорт недопустимы",
                           token.source, token.line, token.column)
    # A fresh parser intentionally has no surrounding routine/loop/handler/labels.
    # Return and external Break/Continue/Goto/Raise therefore cannot escape it.
    return Parser(tokens).parse()


# Prepared plans own strong references to their exact mutable AST generation.
# They are never looked up by id(list): object-id reuse cannot alias a plan.
from dataclasses import dataclass as _plan_dataclass
from types import MappingProxyType as _ReadOnlyLabels


def _control_flow_children(node):
    if isinstance(node, (ast.Routine, ast.ServerInitializer, ast.For, ast.ForEach, ast.While)):
        return (node.body,)
    if isinstance(node, ast.If):
        return (*[body for _, body in node.branches], node.otherwise)
    if isinstance(node, ast.Try):
        return (node.body, node.handler)
    return ()


@_plan_dataclass(frozen=True, slots=True, eq=False)
class PreparedBlock:
    source: object
    statements: tuple
    types: tuple
    names: tuple
    children: tuple
    labels: object

    def matches(self, source):
        if source is not self.source or len(source) != len(self.statements):
            return False
        for node, old, kind, name, children in zip(
                source, self.statements, self.types, self.names, self.children):
            if node is not old or type(node) is not kind:
                return False
            if isinstance(node, (ast.Label, ast.Goto)) and node.name != name:
                return False
            # Canonical containers always own child blocks, even when empty.
            # Leaves need no child enumeration; identity/type guards stay above.
            if children:
                current = _control_flow_children(node)
                if len(current) != len(children):
                    return False
                for child, body in zip(children, current):
                    if not child.matches(body):
                        return False
        return True

    def find(self, source):
        if source is self.source:
            return self
        for children in self.children:
            for child in children:
                found = child.find(source)
                if found is not None:
                    return found
        return None


def prepare_control_flow(statements):
    """Validate and snapshot only control-flow structure, never Literal values.

    The immutable indexes are reusable, but source AST remains mutable. A caller
    must structurally recheck before reuse; this is not O(1) invalidation.
    """
    validate_labels(statements)

    def prepare(body):
        nodes = tuple(body)
        return PreparedBlock(body, nodes, tuple(type(node) for node in nodes),
            tuple(node.name if isinstance(node, (ast.Label, ast.Goto)) else None for node in nodes),
            tuple(tuple(prepare(child) for child in _control_flow_children(node)) for node in nodes),
            _ReadOnlyLabels({node.name.casefold(): index for index, node in enumerate(nodes)
                             if isinstance(node, ast.Label)}))

    return prepare(statements)

"""JavaScript / TypeScript inspection on a token stream.

Why a lexer and not a full parser: the facts NOESIS extracts (imports,
top-level declarations, route registrations, calls to known sinks) are all
visible at token level once strings, template literals, regular expressions
and comments are classified correctly. That classification is what the v0.3
regex scanner lacked. A complete ECMAScript + TypeScript + JSX grammar
(Tree-sitter, esprima) would add a native or Node dependency to the backend
for little additional signal; see ALGORITHMS.md for the evaluation.

Known limitations:
- JSX text is lexed as code. An apostrophe in JSX text opens a string that is
  closed at the end of the line, so damage is confined to that line.
- Type-level constructs are recognised only for declarations
  (interface/type/enum) and `import type`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..evidence.redact import has_token_shape, is_secret_name, looks_like_credential
from .base import ImportRef, ParseResult, RouteDecl, SignalSink, Symbol


@dataclass
class Token:
    kind: str  # id | str | tpl | num | regex | p
    value: str
    line: int
    has_expr: bool = False


_PUNCT3 = ('===', '!==', '...', '**=', '>>>', '<<=', '>>=', '&&=', '||=', '??=')
_PUNCT2 = ('=>', '==', '!=', '<=', '>=', '&&', '||', '??', '?.', '++', '--', '+=', '-=', '*=', '/=', '%=', '&=', '|=', '^=', '**', '<<', '>>')
_REGEX_AFTER_KEYWORDS = frozenset({'return', 'typeof', 'instanceof', 'in', 'of', 'new', 'delete', 'void', 'throw', 'case', 'do', 'else', 'yield', 'await'})


def _regex_allowed(previous: Token | None) -> bool:
    if previous is None:
        return True
    if previous.kind in ('str', 'tpl', 'num', 'regex'):
        return False
    if previous.kind == 'id':
        return previous.value in _REGEX_AFTER_KEYWORDS
    return previous.value not in (')', ']', '++', '--')


def tokenize(source: str) -> list[Token]:
    """Single pass, O(n). Template literal nesting uses an explicit stack."""
    tokens: list[Token] = []
    n = len(source)
    i = 0
    line = 1
    # For each open template expression, the brace depth at which it closes.
    template_stack: list[tuple[Token, int, int]] = []
    brace_depth = 0

    def scan_template(start: int, token: Token, start_index: int) -> int:
        """Scan template characters from `start`. Returns index after the
        closing backtick, or after `${` (pushing onto the stack)."""
        nonlocal line, brace_depth
        j = start
        while j < n:
            char = source[j]
            if char == '\\':
                j += 2
                continue
            if char == '\n':
                line += 1
            elif char == '`':
                token.value = source[start_index:j + 1]
                return j + 1
            elif char == '$' and j + 1 < n and source[j + 1] == '{':
                token.has_expr = True
                brace_depth += 1
                template_stack.append((token, brace_depth, start_index))
                return j + 2
            j += 1
        token.value = source[start_index:]
        return n

    while i < n:
        char = source[i]
        if char == '\n':
            line += 1
            i += 1
            continue
        if char in ' \t\r\f\v\ufeff':
            i += 1
            continue
        if char == '/' and i + 1 < n and source[i + 1] == '/':
            end = source.find('\n', i)
            i = n if end < 0 else end
            continue
        if char == '/' and i + 1 < n and source[i + 1] == '*':
            end = source.find('*/', i + 2)
            end = n if end < 0 else end + 2
            line += source.count('\n', i, end)
            i = end
            continue
        if char.isalpha() or char in '_$#' or ord(char) > 127:
            j = i + 1
            while j < n and (source[j].isalnum() or source[j] in '_$' or ord(source[j]) > 127):
                j += 1
            tokens.append(Token('id', source[i:j], line))
            i = j
            continue
        if char.isdigit() or (char == '.' and i + 1 < n and source[i + 1].isdigit()):
            j = i + 1
            while j < n and (source[j].isalnum() or source[j] in '._'):
                j += 1
            tokens.append(Token('num', source[i:j], line))
            i = j
            continue
        if char in '"\'':
            j = i + 1
            while j < n and source[j] != char and source[j] != '\n':
                j += 2 if source[j] == '\\' else 1
            tokens.append(Token('str', source[i + 1:min(j, n)], line))
            i = j + 1 if j < n and source[j] == char else j
            continue
        if char == '`':
            token = Token('tpl', '', line)
            tokens.append(token)
            i = scan_template(i + 1, token, i)
            continue
        if char == '}' and template_stack and template_stack[-1][1] == brace_depth:
            token, _, start_index = template_stack.pop()
            brace_depth -= 1
            i = scan_template(i + 1, token, start_index)
            continue
        if char == '/':
            previous = tokens[-1] if tokens else None
            next_char = source[i + 1] if i + 1 < n else ''
            jsx_tag = previous is not None and previous.value == '<' or next_char == '>'
            if not jsx_tag and _regex_allowed(previous):
                j = i + 1
                in_class = False
                while j < n and source[j] != '\n':
                    current = source[j]
                    if current == '\\':
                        j += 2
                        continue
                    if current == '[':
                        in_class = True
                    elif current == ']':
                        in_class = False
                    elif current == '/' and not in_class:
                        break
                    j += 1
                j += 1
                while j < n and source[j].isalpha():
                    j += 1
                tokens.append(Token('regex', source[i:j], line))
                i = j
                continue
        three = source[i:i + 3]
        two = source[i:i + 2]
        if three in _PUNCT3:
            tokens.append(Token('p', three, line))
            i += 3
            continue
        if two in _PUNCT2:
            tokens.append(Token('p', two, line))
            i += 2
            continue
        if char == '{':
            brace_depth += 1
        elif char == '}':
            brace_depth = max(0, brace_depth - 1)
        tokens.append(Token('p', char, line))
        i += 1
    return tokens


HTTP_METHODS = {'get', 'post', 'put', 'patch', 'delete', 'all', 'options', 'head'}
NEXT_HANDLER_NAMES = {'GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD', 'OPTIONS'}
NEST_ROUTE_DECORATORS = {'Get', 'Post', 'Put', 'Patch', 'Delete', 'All', 'Options', 'Head'}
_ROUTER_RECEIVER_RE = re.compile(r'^(?:app|router|server|api|fastify|hono|route|r)$|(?:Router|App|router|app)$')
_AUTH_IDENT_RE = re.compile(
    r'^(?:require|ensure|with|is|check|verify|authenticate|validate)(?:Auth\w*|Authenticated|User|Admin|Role\w*|Token|Session|Jwt|JWT|Permission\w*|Login)$'
    r'|^(?:auth|jwt|session)(?:Middleware|Guard|Required|Check|Handler)$'
    r'|^(?:getServerSession|getServerAuthSession|currentUser|clerkMiddleware|expressjwt|checkJwt|AuthGuard|RolesGuard|authenticateToken|protectedProcedure|withApiAuthRequired|withPageAuthRequired)$'
)
_DB_RECEIVER_RE = re.compile(r'(?i)(?:^|_)(?:db|database|pool|client|conn|connection|sql|knex|pg|mysql|sequelize|tx|trx)$')
_SQL_RE = re.compile(r'(?i)\b(?:select\b.+\bfrom|insert\s+into|update\s+\w+\s+set|delete\s+from)\b', re.S)
_SQL_START_RE = re.compile(r'(?i)^\s*(?:select|insert|update|delete|with)\b')
_ZOD_METHODS = {'object', 'string', 'number', 'array', 'enum', 'union', 'boolean', 'record', 'tuple', 'discriminatedUnion'}
_DECLARATION_KEYWORDS = {'function', 'const', 'let', 'var', 'class', 'interface', 'type', 'import', 'export'}


class _Walker:
    def __init__(self, tokens: list[Token], sink: SignalSink):
        self.t = tokens
        self.sink = sink
        self.imports: list[ImportRef] = []
        self.symbols: list[Symbol] = []
        self.routes: list[RouteDecl] = []
        self.child_process_names: set[str] = set()
        self.controller_prefix = ''

    def at(self, index: int) -> Token | None:
        return self.t[index] if 0 <= index < len(self.t) else None

    def is_p(self, index: int, value: str) -> bool:
        token = self.at(index)
        return token is not None and token.kind == 'p' and token.value == value

    def is_id(self, index: int, value: str | None = None) -> bool:
        token = self.at(index)
        return token is not None and token.kind == 'id' and (value is None or token.value == value)

    def string_at(self, index: int) -> str | None:
        token = self.at(index)
        if token is None:
            return None
        if token.kind == 'str' or (token.kind == 'tpl' and not token.has_expr):
            return token.value[1:-1] if token.kind == 'tpl' else token.value
        return None

    def receiver(self, dot_index: int) -> str:
        """Dotted receiver ending just before the `.` at dot_index."""
        parts: list[str] = []
        k = dot_index - 1
        while k >= 0:
            token = self.t[k]
            if token.kind != 'id':
                break
            parts.append(token.value)
            if k - 1 >= 0 and self.t[k - 1].kind == 'p' and self.t[k - 1].value in ('.', '?.'):
                k -= 2
                continue
            break
        return '.'.join(reversed(parts))

    # Statements --------------------------------------------------------------

    def parse_import(self, i: int) -> int:
        token = self.t[i]
        if self.is_p(i + 1, '(') or self.is_p(i + 1, '.'):
            return i + 1  # dynamic import / import.meta: handled as expressions
        spec = self.string_at(i + 1)
        if spec is not None:
            self.imports.append(ImportRef(spec, token.line, 'side-effect'))
            return i + 2
        kind = 'type' if self.is_id(i + 1, 'type') and not self.is_p(i + 2, ',') and not self.is_id(i + 2, 'from') else 'static'
        names: list[str] = []
        j = i + 1
        limit = min(len(self.t), i + 400)
        while j < limit:
            current = self.t[j]
            if current.kind == 'id' and current.value == 'from':
                spec = self.string_at(j + 1)
                if spec is not None:
                    self.imports.append(ImportRef(spec, token.line, kind, tuple(names)))
                    self._note_child_process(spec, names)
                    return j + 2
            if current.kind == 'id' and current.value == 'require' and self.is_p(j + 1, '('):
                spec = self.string_at(j + 2)
                if spec is not None:
                    self.imports.append(ImportRef(spec, token.line, 'require', tuple(names)))
                    return j + 3
            if current.kind == 'p' and current.value == ';':
                break
            # `a as b` binds b locally; keep only the local name.
            if current.kind == 'id' and current.value not in ('type', 'as', 'from') and not self.is_id(j + 1, 'as'):
                names.append(current.value)
            j += 1
        return i + 1

    def _note_child_process(self, spec: str, names: list[str]) -> None:
        if spec in ('child_process', 'node:child_process'):
            self.child_process_names.update(names)

    def parse_export_from(self, i: int) -> int | None:
        """`export * from 'x'` and `export { a } from 'x'`."""
        j = i + 1
        kind = 'reexport'
        if self.is_id(j, 'type'):
            kind = 'type'
            j += 1
        if self.is_p(j, '*'):
            j += 1
            if self.is_id(j, 'as'):
                j += 2
        elif self.is_p(j, '{'):
            depth = 0
            while j < len(self.t):
                if self.is_p(j, '{'):
                    depth += 1
                elif self.is_p(j, '}'):
                    depth -= 1
                    if depth == 0:
                        j += 1
                        break
                j += 1
        else:
            return None
        if self.is_id(j, 'from'):
            spec = self.string_at(j + 1)
            if spec is not None:
                self.imports.append(ImportRef(spec, self.t[i].line, kind))
                return j + 2
        return None

    def declaration(self, i: int, depth: int) -> None:
        token = self.t[i]
        exported = self.is_id(i - 1, 'export') or (self.is_id(i - 1, 'default') and self.is_id(i - 2, 'export')) or (
            self.is_id(i - 1, 'async') and self.is_id(i - 2, 'export')
        )
        if token.value == 'function':
            j = i + 1 + (1 if self.is_p(i + 1, '*') else 0)
            if self.is_id(j):
                name = self.t[j].value
                if depth == 0 or exported:
                    self.symbols.append(Symbol(name, 'function', token.line, None, exported))
                if exported and name in NEXT_HANDLER_NAMES:
                    self.routes.append(RouteDecl(name, None, token.line, name))
        elif token.value == 'class' and self.is_id(i + 1) and self.t[i + 1].value not in ('extends', 'implements'):
            if depth == 0 or exported:
                self.symbols.append(Symbol(self.t[i + 1].value, 'class', token.line, None, exported))
        elif token.value in ('interface', 'enum') and self.is_id(i + 1) and depth == 0:
            self.symbols.append(Symbol(self.t[i + 1].value, 'type', token.line, None, exported))
        elif token.value == 'type' and self.is_id(i + 1) and depth == 0 and (self.is_p(i + 2, '=') or self.is_p(i + 2, '<')):
            self.symbols.append(Symbol(self.t[i + 1].value, 'type', token.line, None, exported))
        elif token.value in ('const', 'let', 'var') and self.is_id(i + 1) and depth == 0:
            name = self.t[i + 1].value
            j = i + 2
            if self.is_p(j, ':'):  # skip a simple type annotation
                while j < len(self.t) and not self.is_p(j, '=') and not self.is_p(j, ';') and j < i + 40:
                    j += 1
            kind = 'variable'
            if self.is_p(j, '='):
                k = j + 1 + (1 if self.is_id(j + 1, 'async') else 0)
                if self.is_id(k, 'function') or (self.is_id(k) and self.is_p(k + 1, '=>')):
                    kind = 'function'
                elif self.is_p(k, '('):
                    depth_paren = 0
                    m = k
                    while m < len(self.t) and m < k + 200:
                        if self.is_p(m, '('):
                            depth_paren += 1
                        elif self.is_p(m, ')'):
                            depth_paren -= 1
                            if depth_paren == 0:
                                break
                        m += 1
                    if self.is_p(m + 1, '=>') or (self.is_p(m + 1, ':') and any(self.is_p(x, '=>') for x in range(m + 2, min(m + 12, len(self.t))))):
                        kind = 'function'
            self.symbols.append(Symbol(name, kind, token.line, None, exported))
            if exported and kind == 'function' and name in NEXT_HANDLER_NAMES:
                self.routes.append(RouteDecl(name, None, token.line, name))

    # Expressions -------------------------------------------------------------

    def call_args_contain(self, open_index: int, predicate) -> bool:
        depth = 0
        for k in range(open_index, min(len(self.t), open_index + 300)):
            token = self.t[k]
            if token.kind == 'p' and token.value in '([{':
                depth += 1
            elif token.kind == 'p' and token.value in ')]}':
                depth -= 1
                if depth == 0:
                    return False
            elif predicate(k):
                return True
        return False

    def expression(self, i: int) -> None:
        token = self.t[i]
        line = token.line
        previous = self.at(i - 1)
        after_dot = previous is not None and previous.kind == 'p' and previous.value in ('.', '?.')
        value = token.value
        calls = self.is_p(i + 1, '(')

        if value == 'import' and calls:
            spec = self.string_at(i + 2)
            if spec is not None:
                self.imports.append(ImportRef(spec, line, 'dynamic'))
        elif value == 'require' and calls and not after_dot:
            spec = self.string_at(i + 2)
            if spec is not None:
                names: list[str] = []
                if self.is_p(i - 1, '=') and self.is_id(i - 2):
                    names.append(self.t[i - 2].value)
                elif self.is_p(i - 1, '=') and self.is_p(i - 2, '}'):
                    k = i - 3
                    while k >= 0 and not self.is_p(k, '{'):
                        if self.t[k].kind == 'id':
                            names.append(self.t[k].value)
                        k -= 1
                self.imports.append(ImportRef(spec, line, 'require', tuple(sorted(names))))
                self._note_child_process(spec, names)

        # Routes
        if after_dot and value.lower() in HTTP_METHODS and calls:
            receiver = self.receiver(i - 1)
            path = self.string_at(i + 2)
            if path is not None and path.startswith('/') and _ROUTER_RECEIVER_RE.search(receiver.split('.')[-1]):
                method = value.upper()
                self.routes.append(RouteDecl(method, path, line, None))
                self.sink.add('route', f'{method} {path}', line, 'low', 'high', 'js.router-call')
                if self.call_args_contain(i + 1, lambda k: self.t[k].kind == 'id' and bool(_AUTH_IDENT_RE.match(self.t[k].value))):
                    self.sink.add('auth', f'Auth middleware on {method} {path}', line, 'low', 'high', 'js.route-middleware')
        if self.is_p(i - 1, '@') and calls:
            if value == 'Controller':
                self.controller_prefix = (self.string_at(i + 2) or '').strip('/')
            elif value in NEST_ROUTE_DECORATORS:
                sub = (self.string_at(i + 2) or '').strip('/')
                path = '/' + '/'.join(part for part in (self.controller_prefix, sub) if part)
                self.routes.append(RouteDecl(value.upper(), path, line, None))
                self.sink.add('route', f'{value.upper()} {path}', line, 'low', 'high', 'js.nest-route')
            elif value in ('UseGuards', 'Roles', 'Authorized', 'Auth'):
                self.sink.add('auth', f'@{value} decorator', line, 'low', 'high', 'js.auth-decorator')
            elif re.match(r'^(?:Is[A-Z]\w*|ValidateNested|Min|Max|Length|Matches)$', value):
                self.sink.add('validation', f'class-validator @{value}', line, 'low', 'high', 'js.class-validator')

        # Authentication
        if _AUTH_IDENT_RE.match(value) and previous is not None and not (previous.kind == 'id' and previous.value in _DECLARATION_KEYWORDS):
            following = self.at(i + 1)
            if following is not None and following.kind == 'p' and following.value in ('(', ',', ')'):
                self.sink.add('auth', f'{value} used', line, 'low', 'high', 'js.auth-ident')
        elif value == 'verify' and after_dot and calls and self.receiver(i - 1).split('.')[-1] in ('jwt', 'jsonwebtoken', 'jose'):
            self.sink.add('auth', 'JWT verified', line, 'low', 'high', 'js.jwt-verify')
        elif value == 'authenticate' and after_dot and calls and self.receiver(i - 1) == 'passport':
            self.sink.add('auth', 'passport.authenticate()', line, 'low', 'high', 'js.passport')
        elif value == 'auth' and calls and not after_dot and previous is not None and previous.value in ('await', '=', '(', 'return'):
            self.sink.add('auth', 'auth() session lookup', line, 'low', 'medium', 'js.auth-call')

        # Validation
        if after_dot and calls:
            receiver = self.receiver(i - 1)
            leaf = receiver.split('.')[-1] if receiver else ''
            if receiver == 'z' and value in _ZOD_METHODS:
                self.sink.add('validation', f'Zod schema z.{value}()', line, 'low', 'high', 'js.zod')
            elif value in ('parse', 'safeParse', 'parseAsync', 'safeParseAsync', 'validate', 'validateSync', 'validateAsync') and (
                leaf.lower().endswith(('schema', 'validator', 'dto')) or receiver.startswith('z.')
            ):
                self.sink.add('validation', f'{leaf}.{value}()', line, 'low', 'high', 'js.schema-parse')
            elif receiver in ('Joi', 'yup', 'v', 'valibot') and value in ('object', 'string', 'number', 'array'):
                self.sink.add('validation', f'{receiver}.{value}() schema', line, 'low', 'high', 'js.schema-lib')
            elif receiver in ('DOMPurify', 'validator', 'xss') or (receiver == 'ajv' and value in ('compile', 'validate')):
                self.sink.add('validation', f'{receiver}.{value}()', line, 'low', 'high', 'js.sanitize')
        elif calls and not after_dot and value in ('sanitizeHtml', 'escapeHtml', 'validationResult', 'escape'):
            self.sink.add('validation', f'{value}()', line, 'low', 'medium', 'js.sanitize')
        elif value == 'ValidationPipe':
            self.sink.add('validation', 'NestJS ValidationPipe', line, 'low', 'high', 'js.validation-pipe')

        # Database
        if after_dot and calls:
            receiver = self.receiver(i - 1)
            leaf = receiver.split('.')[-1] if receiver else ''
            if value in ('$queryRawUnsafe', '$executeRawUnsafe'):
                self.sink.add('database', f'prisma.{value}() with a runtime string', line, 'high', 'high', 'js.prisma-unsafe')
            elif value in ('query', 'execute', 'raw', 'exec', 'run', 'all') and (_DB_RECEIVER_RE.search(leaf) or receiver.startswith(('prisma', 'knex'))):
                first = self.at(i + 2)
                interpolated = first is not None and first.kind == 'tpl' and first.has_expr and bool(_SQL_RE.search(first.value))
                concatenated = first is not None and first.kind == 'str' and bool(_SQL_START_RE.match(first.value)) and self.is_p(i + 3, '+')
                if interpolated or concatenated:
                    self.sink.add('database', f'SQL text built by {"interpolation" if interpolated else "concatenation"} in {leaf}.{value}()', line, 'high', 'high', 'js.sql-interpolation')
                else:
                    self.sink.add('database', f'Database call {leaf}.{value}()', line, 'medium', 'high', 'js.db-call')
            elif receiver.startswith('prisma.') and value in ('findMany', 'findUnique', 'findFirst', 'create', 'update', 'delete', 'upsert', 'deleteMany', 'updateMany'):
                self.sink.add('database', f'Prisma {receiver}.{value}()', line, 'medium', 'high', 'js.prisma')
            elif receiver in ('mongoose', 'sequelize') or value in ('aggregate', 'insertOne', 'insertMany', 'findOneAndUpdate', 'updateOne', 'deleteOne'):
                self.sink.add('database', f'Database call {receiver}.{value}()', line, 'medium', 'medium', 'js.db-call')
        elif value in ('$queryRaw', '$executeRaw') and after_dot:
            self.sink.add('database', f'prisma.{value} tagged template (parameterised)', line, 'medium', 'high', 'js.prisma-raw')

        # External calls
        if value == 'fetch' and calls and (not after_dot or self.receiver(i - 1) in ('window', 'globalThis', 'self')):
            self.sink.add('external', 'fetch() request', line, 'medium', 'high', 'js.fetch')
        elif after_dot and calls and self.receiver(i - 1) in ('axios', 'got', 'ky', 'superagent', 'http', 'https', 'undici') and value in ('get', 'post', 'put', 'patch', 'delete', 'request', 'head'):
            self.sink.add('external', f'{self.receiver(i - 1)}.{value}() request', line, 'medium', 'high', 'js.http-client')
        elif value in ('axios', 'got') and calls and not after_dot:
            self.sink.add('external', f'{value}() request', line, 'medium', 'high', 'js.http-client')
        elif value == 'WebSocket' and self.is_id(i - 1, 'new'):
            self.sink.add('external', 'WebSocket connection', line, 'medium', 'high', 'js.websocket')

        # Configuration
        if value == 'env' and after_dot and self.receiver(i - 1) in ('process', 'import.meta', 'meta'):
            self.sink.add('config', 'Environment read', line, 'low', 'high', 'js.env')

        # Dangerous sinks
        if value == 'eval' and calls and not after_dot:
            self.sink.add('dangerous', 'eval() call', line, 'high', 'high', 'js.eval')
        elif value == 'Function' and self.is_id(i - 1, 'new') and calls:
            self.sink.add('dangerous', 'new Function() compiles a string', line, 'high', 'high', 'js.function-ctor')
        elif value in ('setTimeout', 'setInterval') and calls and self.at(i + 2) is not None and self.at(i + 2).kind == 'str':
            self.sink.add('dangerous', f'{value}() with a string argument evaluates code', line, 'high', 'high', 'js.timer-string')
        elif value in ('exec', 'execSync') and calls and (
            (after_dot and self.receiver(i - 1) in ('child_process', 'cp', 'childProcess', 'proc'))
            or (not after_dot and value in self.child_process_names)
        ):
            self.sink.add('dangerous', f'child_process.{value}() runs a shell command', line, 'high', 'high', 'js.child-process')
        elif value in ('spawn', 'spawnSync', 'execFile') and calls and self.call_args_contain(
            i + 1, lambda k: self.is_id(k, 'shell') and self.is_p(k + 1, ':') and self.is_id(k + 2, 'true')
        ):
            self.sink.add('dangerous', f'{value}() with shell: true', line, 'high', 'high', 'js.child-process')
        elif value in ('innerHTML', 'outerHTML') and after_dot and self.is_p(i + 1, '='):
            literal = self.at(i + 2) is not None and self.at(i + 2).kind == 'str'
            self.sink.add('dangerous', f'{value} assignment', line, 'medium' if literal else 'high', 'high', 'js.inner-html')
        elif value == 'dangerouslySetInnerHTML':
            self.sink.add('dangerous', 'dangerouslySetInnerHTML', line, 'high', 'medium', 'js.dangerous-html')
        elif value in ('write', 'writeln') and after_dot and calls and self.receiver(i - 1) == 'document':
            self.sink.add('dangerous', 'document.write()', line, 'medium', 'high', 'js.document-write')
        elif value in ('runInNewContext', 'runInThisContext', 'runInContext') and after_dot:
            self.sink.add('dangerous', f'vm.{value}()', line, 'high', 'high', 'js.vm')

        # Credential-like literals: `apiKey = "..."`, `apiKey: "..."`, `"apiKey": "..."`.
        following = self.at(i + 1)
        if following is not None and following.kind == 'p' and following.value in ('=', ':') and is_secret_name(value):
            literal = self.string_at(i + 2)
            if literal is not None and looks_like_credential(literal):
                confidence = 'high' if has_token_shape(literal) else 'medium'
                self.sink.add('secret', f'Credential-like literal assigned to {value}', line, 'critical', confidence, 'js.secret-literal')

    def walk(self) -> None:
        depth = 0
        i = 0
        tokens = self.t
        while i < len(tokens):
            token = tokens[i]
            if token.kind == 'p':
                if token.value == '{':
                    depth += 1
                elif token.value == '}':
                    depth = max(0, depth - 1)
                i += 1
                continue
            if token.kind == 'str':
                following = self.at(i + 1)
                if following is not None and following.kind == 'p' and following.value == ':' and is_secret_name(token.value):
                    literal = self.string_at(i + 2)
                    if literal is not None and looks_like_credential(literal):
                        self.sink.add('secret', f'Credential-like literal for key {token.value}', token.line, 'critical', 'medium', 'js.secret-literal')
                elif has_token_shape(token.value):
                    self.sink.add('secret', 'Provider token format in string literal', token.line, 'critical', 'high', 'js.token-shape')
                i += 1
                continue
            if token.kind != 'id':
                i += 1
                continue
            previous = self.at(i - 1)
            after_dot = previous is not None and previous.kind == 'p' and previous.value in ('.', '?.')
            if not after_dot:
                if token.value == 'import' and not self.is_p(i + 1, '(') and not self.is_p(i + 1, '.'):
                    i = self.parse_import(i)
                    continue
                if token.value == 'export':
                    end = self.parse_export_from(i)
                    if end is not None:
                        i = end
                        continue
                if token.value in ('function', 'class', 'interface', 'enum', 'type', 'const', 'let', 'var'):
                    self.declaration(i, depth)
            self.expression(i)
            i += 1


def parse_javascript(content: str, language: str) -> ParseResult:
    lines = content.splitlines()
    try:
        tokens = tokenize(content)
    except (IndexError, ValueError) as exc:  # defensive: the lexer should not raise
        return ParseResult(language, 'js-lexer', ok=False, error=f'Lexer error: {exc}', line_count=len(lines))
    sink = SignalSink(lines, 'lexer')
    walker = _Walker(tokens, sink)
    walker.walk()

    imports = sorted(set(walker.imports), key=lambda item: (item.line, item.specifier, item.kind))
    seen_symbols: set[tuple[str, int]] = set()
    symbols: list[Symbol] = []
    for symbol in sorted(walker.symbols, key=lambda s: (s.line, s.name)):
        if (symbol.name, symbol.line) not in seen_symbols:
            seen_symbols.add((symbol.name, symbol.line))
            symbols.append(symbol)
    return ParseResult(
        language=language,
        parser='js-lexer',
        line_count=len(lines),
        imports=imports,
        symbols=symbols,
        routes=sorted(set(walker.routes), key=lambda r: (r.line, r.method, r.path or '')),
        signals=sorted(sink.signals, key=lambda s: (s.line, s.category, s.rule)),
        signals_dropped=sink.dropped,
    )

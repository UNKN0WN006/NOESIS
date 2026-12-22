"""Python inspection on the standard-library AST.

Working on the AST rather than lines means string contents, comments and
docstrings never produce findings, keyword arguments (`shell=True`,
`Loader=SafeLoader`) are read exactly, and import aliases are followed:
`from subprocess import run as sh; sh(cmd, shell=True)` is still recognised.
"""

from __future__ import annotations

import ast
import sys

from ..evidence.redact import has_token_shape, is_secret_name, looks_like_credential
from .base import ImportRef, ParseResult, RouteDecl, SignalSink, Symbol
from .patterns import scan_patterns

HTTP_DECORATORS = {'get', 'post', 'put', 'patch', 'delete', 'options', 'head', 'route', 'api_route', 'websocket'}
AUTH_DECORATOR_WORDS = (
    'login_required', 'auth_required', 'requires_auth', 'require_auth', 'jwt_required',
    'permission_required', 'permission_classes', 'roles_required', 'role_required',
    'admin_required', 'staff_member_required', 'user_passes_test', 'authenticated',
    'requires_login', 'protected', 'token_required', 'superuser_required',
)
AUTH_DEPENDENCY_WORDS = ('user', 'auth', 'token', 'verify', 'permission', 'principal', 'session', 'admin', 'scope')
AUTH_CALLS = {
    'jwt.decode': 'JWT decoded and verified',
    'jwt.verify': 'JWT verified',
    'authenticate': 'Credentials checked with authenticate()',
    'check_password': 'Password hash comparison',
    'verify_password': 'Password hash comparison',
    'check_password_hash': 'Password hash comparison',
    'has_permission': 'Permission check',
    'has_perm': 'Permission check',
}
SCHEMA_BASES = {'BaseModel', 'Schema', 'Serializer', 'ModelSerializer', 'Form', 'FlaskForm', 'ModelForm', 'TypedDict', 'SQLModel'}
VALIDATION_CALL_ATTRS = {
    'model_validate': 'Pydantic model validation',
    'model_validate_json': 'Pydantic model validation',
    'parse_obj': 'Pydantic model validation',
    'is_valid': 'Serializer/form validation',
    'validate': 'Explicit validate() call',
    'load': None,  # only schema.load; checked separately
    'full_clean': 'Django model validation',
}
DB_EXECUTE_ATTRS = {'execute', 'executemany', 'executescript', 'raw', 'exec_driver_sql'}
DB_RECEIVER_WORDS = ('cursor', 'cur', 'conn', 'connection', 'db', 'session', 'engine', 'objects', 'database', 'pool')
HTTP_CLIENT_MODULES = {'requests', 'httpx', 'aiohttp', 'urllib3'}
HTTP_CLIENT_METHODS = {'get', 'post', 'put', 'patch', 'delete', 'head', 'request', 'stream'}
DESERIALIZERS = {
    'pickle.load': 'pickle deserialisation', 'pickle.loads': 'pickle deserialisation',
    'cPickle.loads': 'pickle deserialisation', 'dill.loads': 'dill deserialisation',
    'marshal.loads': 'marshal deserialisation', 'shelve.open': 'shelve (pickle-backed) store',
    'jsonpickle.decode': 'jsonpickle deserialisation', 'yaml.unsafe_load': 'yaml.unsafe_load',
}
SHELL_CALLS = {'os.system': 'Shell command via os.system', 'os.popen': 'Shell command via os.popen'}
SUBPROCESS_CALLS = {'subprocess.run', 'subprocess.call', 'subprocess.check_call', 'subprocess.check_output', 'subprocess.Popen', 'subprocess.getoutput', 'subprocess.getstatusoutput'}


def _dotted(node: ast.AST) -> str | None:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return '.'.join(reversed(parts))
    if isinstance(node, ast.Call):
        inner = _dotted(node.func)
        if inner:
            parts.append(inner + '()')
            return '.'.join(reversed(parts))
    return None


def _string_constant(node: ast.AST | None) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _is_formatted_string(node: ast.AST) -> bool:
    """f-strings, `%` formatting, `+` concatenation and `.format()` on strings."""
    if isinstance(node, ast.JoinedStr):
        return any(isinstance(value, ast.FormattedValue) for value in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Mod, ast.Add)):
        return isinstance(node.left, (ast.Constant, ast.JoinedStr, ast.BinOp)) and not (
            isinstance(node.left, ast.Constant) and isinstance(node.right, ast.Constant)
        )
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'format':
        return isinstance(node.func.value, ast.Constant)
    return False


def _keyword(call: ast.Call, name: str) -> ast.AST | None:
    return next((kw.value for kw in call.keywords if kw.arg == name), None)


class _Inspector(ast.NodeVisitor):
    def __init__(self, sink: SignalSink):
        self.sink = sink
        self.imports: list[ImportRef] = []
        self.symbols: list[Symbol] = []
        self.routes: list[RouteDecl] = []
        self.aliases: dict[str, str] = {}
        self.schema_classes: set[str] = set()
        self._class_depth = 0
        self._function_depth = 0

    def canonical(self, dotted: str | None) -> str | None:
        """Expand the first segment through import aliases."""
        if not dotted:
            return None
        head, _, tail = dotted.partition('.')
        expanded = self.aliases.get(head)
        if expanded is None:
            return dotted
        return f'{expanded}.{tail}' if tail else expanded

    # Imports -----------------------------------------------------------------

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.imports.append(ImportRef(alias.name, node.lineno, 'static'))
            local = alias.asname or alias.name.split('.')[0]
            self.aliases[local] = alias.name if alias.asname else alias.name.split('.')[0]

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        specifier = '.' * node.level + (node.module or '')
        names = tuple(alias.name for alias in node.names)
        self.imports.append(ImportRef(specifier, node.lineno, 'from', names))
        if node.level == 0 and node.module:
            for alias in node.names:
                self.aliases[alias.asname or alias.name] = f'{node.module}.{alias.name}'

    # Definitions -------------------------------------------------------------

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        bases = {(_dotted(base) or '').split('.')[-1] for base in node.bases}
        kind = 'class'
        if bases & SCHEMA_BASES or bases & self.schema_classes:
            self.schema_classes.add(node.name)
            self.sink.add('validation', f'Schema class {node.name}', node.lineno, 'low', 'high', 'py.schema-class')
        if self._function_depth == 0:
            self.symbols.append(Symbol(node.name, kind, node.lineno, getattr(node, 'end_lineno', None), self._class_depth == 0))
        for statement in node.body:
            if isinstance(statement, ast.Assign):
                for target in statement.targets:
                    if isinstance(target, ast.Name) and target.id in ('permission_classes', 'authentication_classes'):
                        self.sink.add('auth', f'{target.id} declared on {node.name}', statement.lineno, 'low', 'high', 'py.drf-permissions')
        self._class_depth += 1
        self.generic_visit(node)
        self._class_depth -= 1

    def _function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        if self._function_depth == 0:
            kind = 'method' if self._class_depth else 'function'
            exported = self._class_depth == 0 and not node.name.startswith('_')
            self.symbols.append(Symbol(node.name, kind, node.lineno, getattr(node, 'end_lineno', None), exported))

        for decorator in node.decorator_list:
            self._decorator(decorator, node)

        arguments = node.args.args + node.args.kwonlyargs + node.args.posonlyargs
        defaults = list(node.args.defaults) + [d for d in node.args.kw_defaults if d is not None]
        for default in defaults:
            if isinstance(default, ast.Call):
                name = (_dotted(default.func) or '').split('.')[-1]
                if name in ('Depends', 'Security') and default.args:
                    dependency = (_dotted(default.args[0]) or '').lower()
                    if any(word in dependency for word in AUTH_DEPENDENCY_WORDS):
                        self.sink.add('auth', f'Auth dependency {dependency} on {node.name}', default.lineno, 'low', 'high', 'py.depends-auth')
        for argument in arguments:
            annotation = _dotted(argument.annotation) if argument.annotation else None
            if annotation and annotation.split('.')[-1] in self.schema_classes:
                self.sink.add('validation', f'{node.name} parameter typed with schema {annotation}', argument.lineno, 'low', 'high', 'py.schema-param')

        self._function_depth += 1
        self.generic_visit(node)
        self._function_depth -= 1

    visit_FunctionDef = _function
    visit_AsyncFunctionDef = _function

    def _decorator(self, decorator: ast.AST, function: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        call = decorator if isinstance(decorator, ast.Call) else None
        name = _dotted(call.func if call else decorator) or ''
        leaf = name.split('.')[-1]
        if call and leaf in HTTP_DECORATORS and '.' in name:
            route = _string_constant(call.args[0]) if call.args else _string_constant(_keyword(call, 'path') or _keyword(call, 'rule'))
            if route is not None or leaf != 'route':
                methods = [leaf.upper()]
                if leaf in ('route', 'api_route'):
                    listed = _keyword(call, 'methods')
                    if isinstance(listed, (ast.List, ast.Tuple, ast.Set)):
                        methods = [m for m in (_string_constant(e) for e in listed.elts) if m] or ['ANY']
                    else:
                        methods = ['GET'] if leaf == 'route' else ['ANY']
                for method in methods:
                    self.routes.append(RouteDecl(method.upper(), route, decorator.lineno, function.name))
                self.sink.add('route', f'{"/".join(methods)} {route or ""} → {function.name}'.strip(), decorator.lineno, 'low', 'high', 'py.route-decorator')
                for keyword in call.keywords:
                    if keyword.arg == 'dependencies':
                        text = ast.unparse(keyword.value).lower()
                        if any(word in text for word in AUTH_DEPENDENCY_WORDS):
                            self.sink.add('auth', f'Route dependencies on {function.name}', decorator.lineno, 'low', 'high', 'py.route-dependencies')
            return
        lowered = name.lower()
        if any(word in lowered for word in AUTH_DECORATOR_WORDS):
            self.sink.add('auth', f'@{name} on {function.name}', decorator.lineno, 'low', 'high', 'py.auth-decorator')

    # Calls -------------------------------------------------------------------

    def visit_Call(self, node: ast.Call) -> None:
        raw = _dotted(node.func)
        name = self.canonical(raw) or ''
        leaf = name.split('.')[-1] if name else ''
        line = node.lineno

        if name in ('eval', 'exec') and raw in ('eval', 'exec'):
            first = node.args[0] if node.args else None
            constant = _string_constant(first) is not None
            self.sink.add('dangerous', f'{name}() on {"a constant" if constant else "a computed value"}', line,
                          'medium' if constant else 'high', 'high', f'py.{name}')
        elif name in SHELL_CALLS:
            self.sink.add('dangerous', SHELL_CALLS[name], line, 'high', 'high', 'py.os-shell')
        elif name in SUBPROCESS_CALLS:
            shell = _keyword(node, 'shell')
            if isinstance(shell, ast.Constant) and shell.value is True:
                self.sink.add('dangerous', f'{leaf}(..., shell=True)', line, 'high', 'high', 'py.subprocess-shell')
            elif name in ('subprocess.getoutput', 'subprocess.getstatusoutput'):
                self.sink.add('dangerous', f'{leaf}() runs through the shell', line, 'high', 'high', 'py.subprocess-shell')
        elif name in DESERIALIZERS:
            self.sink.add('dangerous', DESERIALIZERS[name], line, 'high', 'high', 'py.deserialize')
        elif name == 'yaml.load':
            loader = _dotted(_keyword(node, 'Loader')) if _keyword(node, 'Loader') is not None else None
            if loader is None and len(node.args) > 1:
                loader = _dotted(node.args[1])
            if not loader or 'safe' not in loader.lower():
                self.sink.add('dangerous', 'yaml.load without SafeLoader', line, 'high', 'high', 'py.yaml-load')

        if leaf in DB_EXECUTE_ATTRS and isinstance(node.func, ast.Attribute):
            receiver = (_dotted(node.func.value) or '').lower()
            if any(word in receiver for word in DB_RECEIVER_WORDS) or leaf in ('executescript', 'exec_driver_sql'):
                first = node.args[0] if node.args else None
                if first is not None and _is_formatted_string(first):
                    self.sink.add('database', f'SQL text built by string formatting in {leaf}()', line, 'high', 'high', 'py.sql-format')
                else:
                    self.sink.add('database', f'Database call {receiver}.{leaf}()', line, 'medium', 'high', 'py.db-execute')
        elif name in ('sqlalchemy.text', 'text') and node.args and _is_formatted_string(node.args[0]):
            self.sink.add('database', 'SQLAlchemy text() built by string formatting', line, 'high', 'medium', 'py.sql-format')
        elif leaf in ('query', 'add', 'commit', 'scalars') and isinstance(node.func, ast.Attribute) and 'session' in (_dotted(node.func.value) or '').lower():
            self.sink.add('database', f'ORM session.{leaf}()', line, 'medium', 'high', 'py.orm-session')

        head = name.split('.')[0]
        if head in HTTP_CLIENT_MODULES and leaf in HTTP_CLIENT_METHODS:
            self.sink.add('external', f'Outbound HTTP via {name}()', line, 'medium', 'high', 'py.http-client')
        elif name in ('urllib.request.urlopen', 'urlopen', 'socket.create_connection'):
            self.sink.add('external', f'Outbound connection via {name}()', line, 'medium', 'high', 'py.http-client')

        if name in ('os.getenv', 'os.environ.get', 'dotenv.load_dotenv', 'load_dotenv', 'environ.get'):
            self.sink.add('config', f'Configuration read via {name}()', line, 'low', 'high', 'py.config')

        if name in AUTH_CALLS:
            self.sink.add('auth', AUTH_CALLS[name], line, 'low', 'high', 'py.auth-call')
        elif leaf in AUTH_CALLS:
            self.sink.add('auth', AUTH_CALLS[leaf], line, 'low', 'medium', 'py.auth-call')

        title = VALIDATION_CALL_ATTRS.get(leaf)
        if title and isinstance(node.func, ast.Attribute):
            self.sink.add('validation', title, line, 'low', 'medium', 'py.validate-call')
        elif leaf == 'load' and isinstance(node.func, ast.Attribute) and 'schema' in (_dotted(node.func.value) or '').lower():
            self.sink.add('validation', 'Marshmallow schema.load()', line, 'low', 'medium', 'py.validate-call')
        elif name in ('jsonschema.validate', 'bleach.clean', 'markupsafe.escape', 'html.escape'):
            self.sink.add('validation', f'{name}()', line, 'low', 'high', 'py.validate-call')

        if name == 'importlib.import_module':
            target = _string_constant(node.args[0]) if node.args else None
            if target:
                self.imports.append(ImportRef(target, line, 'dynamic'))

        if name.endswith('urls.path') or (name in ('path', 're_path') and raw in ('path', 're_path')):
            route = _string_constant(node.args[0]) if node.args else None
            if route is not None:
                self.routes.append(RouteDecl('ANY', '/' + route.lstrip('^/'), line, None))
                self.sink.add('route', f'URL pattern {route}', line, 'low', 'medium', 'py.django-path')

        for keyword in node.keywords:
            if keyword.arg and is_secret_name(keyword.arg):
                self._secret(keyword.arg, keyword.value, line)
        self.generic_visit(node)

    # Credential-like literals -------------------------------------------------

    def _secret(self, name: str, value: ast.AST, line: int) -> None:
        literal = _string_constant(value)
        if literal is not None and looks_like_credential(literal):
            confidence = 'high' if has_token_shape(literal) else 'medium'
            self.sink.add('secret', f'Credential-like literal assigned to {name}', line, 'critical', confidence, 'py.secret-literal')

    def visit_Assign(self, node: ast.Assign) -> None:
        for target in node.targets:
            name = target.id if isinstance(target, ast.Name) else target.attr if isinstance(target, ast.Attribute) else None
            if name and is_secret_name(name):
                self._secret(name, node.value, node.lineno)
            elif isinstance(target, ast.Subscript) and _dotted(target.value) in ('os.environ', 'app.config', 'config', 'settings'):
                key = _string_constant(target.slice)
                if key and is_secret_name(key):
                    self._secret(key, node.value, node.lineno)
        if self._class_depth == 0 and self._function_depth == 0:
            for target in node.targets:
                if isinstance(target, ast.Name):
                    self.symbols.append(Symbol(target.id, 'variable', node.lineno, None, not target.id.startswith('_')))
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if isinstance(node.target, ast.Name) and node.value is not None and is_secret_name(node.target.id):
            self._secret(node.target.id, node.value, node.lineno)
        self.generic_visit(node)

    def visit_Dict(self, node: ast.Dict) -> None:
        for key, value in zip(node.keys, node.values):
            name = _string_constant(key)
            if name and is_secret_name(name):
                self._secret(name, value, getattr(value, 'lineno', node.lineno))
        self.generic_visit(node)

    def visit_Subscript(self, node: ast.Subscript) -> None:
        if _dotted(node.value) == 'os.environ' and isinstance(node.ctx, ast.Load):
            self.sink.add('config', 'Configuration read via os.environ[...]', node.lineno, 'low', 'high', 'py.config')
        self.generic_visit(node)


def parse_python(content: str) -> ParseResult:
    lines = content.splitlines()
    try:
        tree = ast.parse(content, type_comments=False)
    except (SyntaxError, ValueError) as exc:
        # Source containing null bytes raises ValueError on some versions.
        result = scan_patterns(content, 'Python')
        line = getattr(exc, 'lineno', None)
        result.ok = False
        result.error = f'{type(exc).__name__}{f" at line {line}" if line else ""}: {getattr(exc, "msg", str(exc))}'[:300]
        return result
    except RecursionError:
        result = scan_patterns(content, 'Python')
        result.ok = False
        result.error = 'RecursionError: expression nesting exceeds the parser limit'
        return result

    sink = SignalSink(lines, 'ast')
    inspector = _Inspector(sink)
    # Schema classes may be declared after the functions that use them.
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            bases = {(_dotted(base) or '').split('.')[-1] for base in node.bases}
            if bases & SCHEMA_BASES:
                inspector.schema_classes.add(node.name)
    try:
        inspector.visit(tree)
    except RecursionError:
        return ParseResult('Python', 'python-ast', ok=False, error='RecursionError while walking the AST', line_count=len(lines))

    signals = sorted(sink.signals, key=lambda s: (s.line, s.category, s.rule))
    return ParseResult(
        language='Python',
        parser='python-ast',
        line_count=len(lines),
        imports=sorted(set(inspector.imports), key=lambda i: (i.line, i.specifier)),
        symbols=sorted(inspector.symbols, key=lambda s: (s.line, s.name)),
        routes=sorted(inspector.routes, key=lambda r: (r.line, r.method)),
        signals=signals,
        signals_dropped=sink.dropped,
    )


STDLIB_MODULES = frozenset(getattr(sys, 'stdlib_module_names', ()))

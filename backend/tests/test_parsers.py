from backend.analysis.parsers import ParseResult, parse_source
from backend.analysis.parsers.javascript import tokenize


def kinds(result, category):
    return [s for s in result.signals if s.category == category]


# Python ---------------------------------------------------------------------------

PY = '''"""Docstring that mentions eval(x) and os.system."""
import os, subprocess as sp
from subprocess import run as sh
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from . import deps
from ..core.db import get_conn
import yaml, pickle, requests

router = APIRouter()
SECRET_KEY = "dev-only-3f9a1c7e2b"
API_TOKEN = os.getenv("API_TOKEN")
PLACEHOLDER_PASSWORD = "changeme"

class Item(BaseModel):
    name: str

@router.get("/items/{item_id}")
async def read_item(item_id: int, user=Depends(get_current_user)):
    cur = get_conn().cursor()
    cur.execute(f"SELECT * FROM items WHERE id = {item_id}")
    cur.execute("SELECT * FROM items WHERE id = ?", (item_id,))

@router.post("/items")
def create(item: Item):
    sh(item.name, shell=True)
    sp.run(["ls"], check=True)
    yaml.load(open("x"))
    yaml.load(open("x"), Loader=yaml.SafeLoader)
    pickle.loads(b"")
    requests.post("https://example.com", json={})
    s = "eval(x)"  # eval(y)
    return eval(item.name)

@app.route("/admin", methods=["GET", "POST"])
@login_required
def admin(): pass
'''


def test_python_imports_symbols_and_routes():
    result, elapsed = parse_source(PY, 'Python')
    assert result.ok and result.parser == 'python-ast' and elapsed >= 0
    specifiers = {(i.specifier, i.kind) for i in result.imports}
    assert ('.', 'from') in specifiers and ('..core.db', 'from') in specifiers and ('yaml', 'static') in specifiers
    assert next(i for i in result.imports if i.specifier == '.').names == ('deps',)
    names = {s.name: s for s in result.symbols}
    assert names['Item'].kind == 'class' and names['read_item'].end_line == 22
    routes = {(r.method, r.path, r.handler) for r in result.routes}
    assert routes == {('GET', '/items/{item_id}', 'read_item'), ('POST', '/items', 'create'), ('GET', '/admin', 'admin'), ('POST', '/admin', 'admin')}


def test_python_signals_are_precise():
    result, _ = parse_source(PY, 'Python')
    dangerous = {s.title for s in kinds(result, 'dangerous')}
    # Alias followed: `sh` is subprocess.run.
    assert 'run(..., shell=True)' in dangerous
    assert 'yaml.load without SafeLoader' in dangerous
    assert 'pickle deserialisation' in dangerous
    assert 'eval() on a computed value' in dangerous
    # Only one yaml.load finding: the SafeLoader call is not reported.
    assert sum(1 for s in kinds(result, 'dangerous') if 'yaml' in s.title) == 1
    # `sp.run([...])` without shell is not a finding, nor is eval in a string, comment or docstring.
    lines = {s.line for s in kinds(result, 'dangerous')}
    assert 27 not in lines and 32 not in lines and 1 not in lines
    database = kinds(result, 'database')
    assert [s.severity for s in database] == ['high', 'medium']
    secrets = kinds(result, 'secret')
    assert len(secrets) == 1 and secrets[0].line == 11 and '3f9a1c7e2b' not in secrets[0].snippet
    assert any(s.rule == 'py.depends-auth' for s in kinds(result, 'auth'))
    assert any(s.rule == 'py.auth-decorator' for s in kinds(result, 'auth'))
    assert any(s.rule == 'py.schema-param' for s in kinds(result, 'validation'))


def test_python_syntax_error_falls_back_to_labelled_patterns():
    result, _ = parse_source('def broken(:\n    eval(x)\n    s = "os.system(y)"\n', 'Python')
    assert not result.ok and result.parser == 'pattern' and 'SyntaxError' in result.error
    assert [s.method for s in result.signals] == ['pattern']
    assert result.signals[0].line == 2  # the string on line 3 is blanked before matching


def test_python_pathological_input_does_not_crash():
    nested = 'x = ' + '(' * 5000 + '1' + ')' * 5000 + '\n'
    result, _ = parse_source(nested, 'Python')
    assert isinstance(result, ParseResult)
    binary, _ = parse_source('abc\x00def', 'Python')
    assert not binary.ok and binary.error == 'Binary content'


def test_signal_cap_per_category():
    source = '\n'.join(f'os.system("cmd{i}")' for i in range(30)) + '\nimport os\n'
    result, _ = parse_source(source, 'Python')
    assert len(kinds(result, 'dangerous')) == 8 and result.signals_dropped == 22


def test_parse_result_round_trips_through_cache_format():
    result, _ = parse_source(PY, 'Python')
    assert ParseResult.from_dict(result.to_dict()) == result


# JavaScript / TypeScript ---------------------------------------------------------------

def test_tokenizer_distinguishes_regex_division_and_templates():
    tokens = tokenize('const r = /a\\/b[/]/g; const d = a / b / c; const t = `x ${`y ${z}`} w`; // c\n/* d */')
    kinds_ = [(t.kind, t.value) for t in tokens]
    assert ('regex', '/a\\/b[/]/g') in kinds_
    assert sum(1 for k, v in kinds_ if k == 'p' and v == '/') == 2
    templates = [t for t in tokens if t.kind == 'tpl']
    assert templates[0].has_expr and templates[0].value.startswith('`x') and templates[0].value.endswith('w`')
    assert not any(k == 'id' and v in ('c', 'd') for k, v in kinds_[-3:])


def test_tokenizer_handles_jsx_closing_tags_and_line_numbers():
    tokens = tokenize('const a = <div>\n  <span>{x}</span>\n</div>\nconst b = 1')
    assert not any(t.kind == 'regex' for t in tokens)
    assert next(t for t in tokens if t.value == 'b').line == 4


JS = r'''
import React, { useState as useS } from 'react'
import type { Foo } from "./types"
import './styles.css'
export * from './lib/format'
export { a as b } from './lib/a'
const { exec } = require('child_process')
const q = `SELECT * FROM users WHERE id = ${id}`
// eval(x) in a comment
const s = "eval(y)"
export async function GET(req) { return Response.json(await db.query(`select * from t where a = ${req.q}`)) }
export const handler = async (req, res) => { exec('ls ' + req.query.dir) }
router.get('/items/:id', requireAuth, async (req, res) => { await pool.query("SELECT * FROM items WHERE id = " + req.params.id) })
axios.get('/api/users')
const apiKey = "AbCdEf123456"
el.innerHTML = html
const D = () => <p>Don't panic</p>
const lazy = import('./pages/Admin')
interface Props { a: string }
const schema = z.object({ name: z.string() }); schema.parse(body)
'''


def test_js_imports_of_every_kind():
    result, _ = parse_source(JS, 'TypeScript')
    found = {(i.specifier, i.kind) for i in result.imports}
    assert found == {
        ('react', 'static'), ('./types', 'type'), ('./styles.css', 'side-effect'), ('./lib/format', 'reexport'),
        ('./lib/a', 'reexport'), ('child_process', 'require'), ('./pages/Admin', 'dynamic'),
    }
    assert next(i for i in result.imports if i.specifier == 'react').names == ('React', 'useS')


def test_js_routes_and_signals():
    result, _ = parse_source(JS, 'TypeScript')
    assert {(r.method, r.path) for r in result.routes} == {('GET', None), ('GET', '/items/:id')}
    titles = {(s.category, s.title) for s in result.signals}
    assert ('dangerous', 'child_process.exec() runs a shell command') in titles
    assert ('database', 'SQL text built by interpolation in db.query()') in titles
    assert ('database', 'SQL text built by concatenation in pool.query()') in titles
    assert ('auth', 'Auth middleware on GET /items/:id') in titles
    assert ('secret', 'Credential-like literal assigned to apiKey') in titles
    assert ('validation', 'Zod schema z.object()') in titles
    # axios.get('/api/users') is a client call, not a route.
    assert not any(r.path == '/api/users' for r in result.routes)
    assert not any(s.category == 'dangerous' and s.line in (9, 10) for s in result.signals)
    symbols = {s.name: s for s in result.symbols}
    assert symbols['GET'].exported and symbols['handler'].kind == 'function' and symbols['Props'].kind == 'type'


def test_duplicate_imports_are_collapsed():
    source = "import a from './a'\nimport a from './a'\nimport { b } from './a'\n"
    result, _ = parse_source(source, 'JavaScript')
    assert len({(i.specifier, i.line) for i in result.imports}) == len(result.imports)


# Unsupported languages ------------------------------------------------------------------

def test_go_and_java_use_labelled_patterns():
    go = 'package main\nimport (\n  "os"\n  "example.com/app/db"\n)\nfunc main() { exec.Command("sh", "-c", os.Args[1]) }\n'
    result, _ = parse_source(go, 'Go')
    assert result.parser == 'pattern' and {i.specifier for i in result.imports} == {'os', 'example.com/app/db'}
    assert all(s.method == 'pattern' for s in result.signals)
    java = 'import java.sql.Statement;\nclass A { void f() { stmt.executeQuery("SELECT * FROM t WHERE id=" + id); } }\n'
    result, _ = parse_source(java, 'Java')
    assert result.imports[0].specifier == 'java.sql.Statement'
    assert any(s.rule == 'pattern.sql-concat' for s in result.signals)


def test_unknown_language_text_is_handled():
    result, _ = parse_source('SELECT 1;\n-- eval(x)\n', 'SQL')
    assert result.ok and result.parser == 'pattern'

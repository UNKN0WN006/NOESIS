"""IBM Bob integration (optional).

Modes:
  local  the deterministic NOESIS engine only (default)
  cli    BOB_CLI_COMMAND receives the prompt on stdin and prints JSON
  http   the prompt is POSTed to BOB_API_ENDPOINT as {"prompt": ...}

The local engine always runs first. Bob's structured findings are merged into
the report with `provenance: "bob"`, so the graph, evidence and file views
never depend on an external service. The prompt contains paths, roles,
redacted evidence snippets and review paths; it never contains file content.
"""

from __future__ import annotations

import json
import shlex
import subprocess
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from ..analysis.evidence.redact import redact, sanitize_message
from ..models import AnalysisResult, ArchitectureComponent, EntryPoint, PrivilegeIssue, RefactorSuggestion

INSTRUCTIONS = """You are reviewing a repository summary produced by a static analyser.
Return strict JSON with any of these keys:
  architecture:      [{name, desc, files[], risk_level}]
  entry_points:      [{path, handler, auth, risk_level, input_types[]}]
  privilege_issues:  [{component, issue, severity, rationale, affected_entry_points[]}]
  suggestions:       [{why, fix, files[], severity, effort, code_snippet}]
Severity values: critical, high, medium, low.
Separate observed evidence from inference. A missing authentication or
validation signal is not proof that protection is absent. Do not describe
import relationships as executed paths. Do not produce exploit code."""

MAX_PROMPT_FILES = 2_000


class BobError(Exception):
    pass


@dataclass
class BobOutcome:
    mode: str
    ok: bool
    accepted: dict[str, int] = field(default_factory=dict)
    rejected: int = 0
    error: str | None = None
    duration_ms: int = 0


def build_prompt(result: AnalysisResult) -> str:
    summary = {
        'repository': result.repo_url,
        'commit': result.commit_sha,
        'coverage': result.coverage.model_dump(),
        'files': [{'path': f.path, 'role': f.role, 'inspected': f.inspected} for f in result.files if f.source][:MAX_PROMPT_FILES],
        'entry_points': [{'path': e.path, 'routes': e.routes, 'auth_observed': e.auth_method is not None} for e in result.entry_points],
        'evidence': [
            {'path': e.path, 'line': e.line, 'category': e.category, 'title': e.title, 'snippet': e.evidence}
            for e in result.source_evidence
        ],
        'review_paths': [
            {'entry': p.entry_file, 'steps': p.steps, 'sink': p.sink, 'sink_type': p.sink_type,
             'auth_observed': p.auth_observed, 'validation_observed': p.validation_observed}
            for p in result.attack_paths
        ],
        'import_cycles': result.graph.cycles,
        'limitations': result.limitations,
    }
    # Snippets are already redacted; redact again so a future field cannot leak.
    return redact(INSTRUCTIONS + '\n\nRepository summary:\n' + json.dumps(summary, indent=1, sort_keys=True))


def run_cli(prompt: str, command: str, timeout_s: float) -> str:
    argv = shlex.split(command)
    if not argv:
        raise BobError('BOB_CLI_COMMAND is empty')
    try:
        # No shell: the command string is split, never interpreted.
        completed = subprocess.run(argv, input=prompt, text=True, capture_output=True, timeout=timeout_s, check=False)
    except FileNotFoundError as exc:
        raise BobError(f'Bob CLI not found: {argv[0]}') from exc
    except subprocess.TimeoutExpired as exc:
        raise BobError(f'Bob CLI did not finish within {timeout_s:.0f} s') from exc
    if completed.returncode != 0:
        raise BobError(f'Bob CLI exited with {completed.returncode}: {sanitize_message((completed.stderr or "").strip(), 400)}')
    return completed.stdout


def run_http(prompt: str, endpoint: str, api_key: str | None, timeout_s: float) -> str:
    import requests

    headers = {'Content-Type': 'application/json'}
    if api_key:
        headers['Authorization'] = f'Bearer {api_key}'
    try:
        response = requests.post(endpoint, headers=headers, json={'prompt': prompt}, timeout=timeout_s)
    except requests.RequestException as exc:
        raise BobError(f'Bob endpoint request failed: {type(exc).__name__}') from exc
    if response.status_code >= 400:
        raise BobError(f'Bob endpoint returned {response.status_code}')
    try:
        data = response.json()
    except ValueError:
        return response.text
    if isinstance(data, dict):
        for key in ('response', 'output', 'text', 'content'):
            if isinstance(data.get(key), str) and data[key].strip():
                return data[key]
        return json.dumps(data)
    return response.text


EXPECTED_KEYS = ('architecture', 'components', 'entry_points', 'privilege_issues', 'suggestions')


def parse_response(text: str) -> dict[str, Any]:
    """The first JSON object in the text that has at least one expected key.

    Models often wrap JSON in prose or code fences; raw_decode at each `{`
    finds a complete object without guessing where it ends.
    """
    text = text.strip()
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            return data
    except ValueError:
        pass
    decoder = json.JSONDecoder()
    position = text.find('{')
    while position != -1:
        try:
            data, _ = decoder.raw_decode(text, position)
        except ValueError:
            position = text.find('{', position + 1)
            continue
        if isinstance(data, dict) and any(key in data for key in EXPECTED_KEYS):
            return data
        position = text.find('{', position + 1)
    raise BobError('Bob response contained no JSON object with analysis keys')


def merge(result: AnalysisResult, payload: dict[str, Any]) -> tuple[dict[str, int], int]:
    accepted: dict[str, int] = {}
    rejected = 0

    def take(key: str, model, target: list, rename: dict[str, str] | None = None, defaults: dict[str, Any] | None = None) -> None:
        nonlocal rejected
        items = payload.get(key) or []
        if not isinstance(items, list):
            rejected += 1
            return
        count = 0
        for item in items[:200]:
            if not isinstance(item, dict):
                rejected += 1
                continue
            data = {**(defaults or {}), **item, 'provenance': 'bob'}
            for old, new in (rename or {}).items():
                if old in data and new not in data:
                    data[new] = data.pop(old)
            try:
                target.append(model.model_validate(data))
                count += 1
            except ValidationError:
                rejected += 1
        accepted[key] = count

    take('architecture' if 'architecture' in payload else 'components', ArchitectureComponent, result.architecture,
         {'description': 'desc'}, defaults={'desc': ''})
    take('entry_points', EntryPoint, result.entry_points, {'auth_method': 'auth'})
    take('privilege_issues', PrivilegeIssue, result.privilege_issues, defaults={'rationale': ''})
    take('suggestions', RefactorSuggestion, result.suggestions, {'reason': 'why', 'recommendation': 'fix', 'impacted_files': 'files'},
         defaults={'effort': 'medium', 'files': []})
    return accepted, rejected


def write_export(directory: Path, result: AnalysisResult, outcome: BobOutcome | None) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    name = result.repo_url.rstrip('/').rsplit('/', 1)[-1]
    stamp = datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')
    path = directory / f'noesis_{name}_{stamp}_{result.session_id[:8]}.json'
    payload = {
        'metadata': {
            'session_id': result.session_id, 'repo_url': result.repo_url, 'commit_sha': result.commit_sha,
            'exported_at': stamp, 'bob': outcome.__dict__ if outcome else None,
        },
        'analysis': result.to_wire(),
    }
    path.write_text(redact(json.dumps(payload, indent=2, sort_keys=True)))
    return path

"""
Lightweight GitHub repository snapshot generator.

This module retrieves repository metadata and a recursive file tree
using the GitHub REST API, then applies conservative heuristics to
classify files and identify likely entry points and sensitive files.
The logic is intentionally explicit and dependency-light.
"""

import base64
import os
import requests
import logging
from typing import Dict, Any, List, Set
from collections import defaultdict

logger = logging.getLogger(__name__)

# GitHub API patterns for common file types indicating architecture
LANGUAGE_INDICATORS = {
    '.py': 'Python',
    '.js': 'JavaScript',
    '.ts': 'TypeScript',
    '.java': 'Java',
    '.go': 'Go',
    '.rs': 'Rust',
    '.cpp': 'C++',
    '.cs': 'C#',
}

# Architectural pattern heuristics: file path → component role
COMPONENT_HEURISTICS = {
    'auth': ['auth', 'security', 'permission', 'acl', 'oauth', 'jwt', 'session'],
    'api': ['api', 'route', 'handler', 'endpoint', 'controller'],
    'database': ['db', 'model', 'query', 'migration', 'schema', 'repository'],
    'ui': ['ui', 'component', 'template', 'view', 'page', 'client', 'frontend'],
    'admin': ['admin', 'panel', 'dashboard', 'management'],
    'external': ['plugin', 'webhook', 'integration', 'external', 'vendor'],
}

# Sensitive patterns often indicating critical files
SENSITIVE_PATTERNS = {
    'config': ['config', 'settings', 'env', '.env', 'secret', 'credential'],
    'crypto': ['encrypt', 'hash', 'token', 'key', 'signature', 'ssl', 'tls'],
    'validation': ['validate', 'sanitize', 'escape', 'filter', 'check'],
    'access': ['permission', 'role', 'grant', 'deny', 'access', 'auth'],
}

ENTRY_POINT_SUFFIXES = (
    'route.py', 'route.js', 'route.ts',
    'handler.py', 'handler.js', 'handler.ts',
    'main.py', 'server.py', 'app.py',
    'server.js', 'server.ts',
    'main.go', 'main.rs',
)

ENTRY_POINT_EXACT_PATHS = {
    'src/main.ts',
    'src/main.tsx',
    'src/index.ts',
    'src/index.tsx',
    'main.ts',
    'main.tsx',
}

IGNORED_PATH_SEGMENTS = {
    '.git/', '.next/', '.turbo/', 'node_modules/', 'dist/', 'build/', 'coverage/',
    'out/', 'public/', 'assets/', 'screenshots/', 'docs/', 'documentation/',
}

IGNORED_EXTENSIONS = {
    '.md', '.png', '.jpg', '.jpeg', '.gif', '.svg', '.webp', '.ico', '.pdf', '.txt',
    '.mp4', '.mov', '.avi', '.webm', '.lock', '.map',
}

IGNORED_FILENAMES = {
    '.env.example',
}

SOURCE_EXTENSIONS = {
    '.py', '.js', '.jsx', '.ts', '.tsx', '.java', '.go', '.rs', '.cpp', '.c', '.cs',
    '.php', '.rb', '.sql', '.kt', '.swift',
}


class GitHubAPIError(Exception):
    """GitHub API interaction failed."""
    pass


def parse_repo_url(repo_url: str) -> tuple[str, str]:
    """Return (owner, repo) for common GitHub URL formats.

    Supports HTTPS and SSH GitHub URLs.
    """
    # HTTPS form: https://github.com/owner/repo or with .git
    if repo_url.startswith(('https://github.com/', 'https://www.github.com/')):
        path = repo_url.split('github.com/', 1)[1].rstrip('/')
        parts = path.split('/')
        if len(parts) == 2:
            return parts[0], parts[1].removesuffix('.git')

    # SSH form: git@github.com:owner/repo.git
    if repo_url.startswith('git@github.com:'):
        path = repo_url.replace('git@github.com:', '').rstrip('/')
        parts = path.split('/')
        if len(parts) == 2:
            return parts[0], parts[1].removesuffix('.git')

    raise ValueError(f'Unsupported GitHub URL: {repo_url}')


def fetch_repo_snapshot(repo_url: str, github_token: str = None) -> Dict[str, Any]:
    """Retrieve repository metadata and produce an analyzed file snapshot.

    The returned snapshot contains a conservative classification of files,
    likely entry points, and files that match sensitive patterns.

    Args:
        repo_url: repository URL
        github_token: optional token for authenticated requests

    Returns:
        Dict with metadata, file list, and classifications

    Raises:
        GitHubAPIError: on unrecoverable API failures or invalid URL
    """
    try:
        owner, repo = parse_repo_url(repo_url)
    except ValueError as e:
        raise GitHubAPIError(str(e))

    repo_api = f'https://api.github.com/repos/{owner}/{repo}'
    headers = {'Authorization': f'token {github_token}'} if github_token else {}

    try:
        repo_resp = requests.get(repo_api, headers=headers, timeout=10)
        repo_resp.raise_for_status()
        repo_data = repo_resp.json()
    except requests.RequestException as e:
        raise GitHubAPIError(f'Failed to fetch repository metadata: {e}')

    default_branch = repo_data.get('default_branch') or 'main'
    tree_api = f'https://api.github.com/repos/{owner}/{repo}/git/trees/{default_branch}?recursive=1'
    try:
        tree_resp = requests.get(tree_api, headers=headers, timeout=10)
        tree_resp.raise_for_status()
        tree_data = tree_resp.json()
        if tree_data.get('truncated'):
            logger.warning('GitHub returned a truncated repository tree; analysis will be partial')
    except requests.RequestException as e:
        raise GitHubAPIError(f'Failed to fetch repository tree: {e}')

    files: List[Dict[str, Any]] = []
    components: Dict[str, Set[str]] = defaultdict(set)
    languages: Set[str] = set()
    entry_point_candidates: List[str] = []
    critical_files: List[str] = []

    for item in tree_data.get('tree', []):
        path = item.get('path', '')
        item_type = item.get('type', 'blob')
        path_lower = path.lower()

        if _should_ignore_path(path_lower):
            continue

        if item_type != 'blob':
            continue

        files.append({
            'path': path,
            'type': item_type,
            'size': item.get('size', 0),
            'sha': item.get('sha'),
        })

        # Language inference
        for ext, lang in LANGUAGE_INDICATORS.items():
            if path.endswith(ext):
                languages.add(lang)
                break

        if not _is_source_file(path_lower):
            continue

        matched_role = False
        for component, keywords in COMPONENT_HEURISTICS.items():
            if any(kw in path_lower for kw in keywords):
                components[component].add(path)
                matched_role = True

        if not matched_role:
            components['core'].add(path)

        if _is_entry_point_candidate(path_lower):
            entry_point_candidates.append(path)

        for keywords in SENSITIVE_PATTERNS.values():
            if any(kw in path_lower for kw in keywords):
                critical_files.append(path)
                break

    source_documents, source_fetch_failures = _fetch_source_documents(
        owner, repo, files, components, entry_point_candidates, critical_files, headers
    )

    return {
        'owner': owner,
        'repo': repo,
        'repo_url': repo_url,
        'language': repo_data.get('language', 'Unknown'),
        'description': repo_data.get('description', ''),
        'is_private': repo_data.get('private', False),
        'files': files,
        'file_count': len(files),
        'languages_detected': sorted(list(languages)),
        'components': {k: sorted(list(v)) for k, v in components.items()},
        'entry_point_candidates': entry_point_candidates,
        'critical_files': critical_files,
        'created_at': repo_data.get('created_at'),
        'last_updated': repo_data.get('updated_at'),
        'tree_truncated': bool(tree_data.get('truncated')),
        'default_branch': default_branch,
        'source_documents': source_documents,
        'source_fetch_failures': source_fetch_failures,
    }


def _should_ignore_path(path_lower: str) -> bool:
    """Return True for generated, documentation, and binary asset paths."""
    if path_lower in IGNORED_FILENAMES:
        return True

    if any(segment in path_lower for segment in IGNORED_PATH_SEGMENTS):
        return True

    return any(path_lower.endswith(ext) for ext in IGNORED_EXTENSIONS)


def _is_entry_point_candidate(path_lower: str) -> bool:
    """Return True for likely server-side entry points and route handlers."""
    if path_lower in ENTRY_POINT_EXACT_PATHS:
        return False

    if '/api/' in path_lower and path_lower.endswith(('.py', '.js', '.ts')):
        return True

    if any(path_lower.endswith(suffix) for suffix in ENTRY_POINT_SUFFIXES):
        return True

    if '/routes/' in path_lower or '/handlers/' in path_lower:
        return True

    return False


def _is_source_file(path_lower: str) -> bool:
    """Return True for files likely to contain executable application logic."""
    return any(path_lower.endswith(ext) for ext in SOURCE_EXTENSIONS)


def _fetch_source_documents(
    owner: str,
    repo: str,
    files: List[Dict[str, Any]],
    components: Dict[str, Set[str]],
    entry_points: List[str],
    critical_files: List[str],
    headers: Dict[str, str],
) -> tuple[List[Dict[str, Any]], int]:
    """Fetch a bounded set of high-value source blobs for source inspection."""
    default_files = '28' if headers.get('Authorization') else '14'
    default_bytes = '750000' if headers.get('Authorization') else '420000'
    max_files = max(1, int(os.getenv('NOESIS_SOURCE_MAX_FILES', default_files)))
    max_total = max(32000, int(os.getenv('NOESIS_SOURCE_MAX_BYTES', default_bytes)))
    max_single = max(8000, int(os.getenv('NOESIS_SOURCE_FILE_MAX_BYTES', '120000')))

    entry_set = set(entry_points)
    critical_set = set(critical_files)
    role_by_path: Dict[str, Set[str]] = defaultdict(set)
    for role, paths in components.items():
        for path in paths:
            role_by_path[path].add(role)

    candidates = []
    for item in files:
        path = item.get('path', '')
        size = int(item.get('size') or 0)
        if not _is_source_file(path.lower()) or size <= 0 or size > max_single:
            continue

        score = min(size // 4096, 20)
        if path in entry_set:
            score += 90
        if path in critical_set:
            score += 65
        roles = role_by_path.get(path, set())
        if roles & {'auth', 'admin'}:
            score += 55
        if roles & {'api', 'database', 'external'}:
            score += 40
        candidates.append((score, item))

    candidates.sort(key=lambda pair: (pair[0], pair[1].get('size', 0)), reverse=True)
    documents: List[Dict[str, Any]] = []
    used = 0
    failures = 0

    for _, item in candidates:
        if len(documents) >= max_files:
            break
        size = int(item.get('size') or 0)
        if used + size > max_total:
            continue
        sha = item.get('sha')
        if not sha:
            continue

        blob_api = f'https://api.github.com/repos/{owner}/{repo}/git/blobs/{sha}'
        try:
            response = requests.get(blob_api, headers=headers, timeout=10)
            response.raise_for_status()
            payload = response.json()
            if payload.get('encoding') != 'base64':
                failures += 1
                continue
            raw = base64.b64decode(payload.get('content', ''), validate=False)
            content = raw.decode('utf-8', errors='replace')
        except (requests.RequestException, ValueError, TypeError) as exc:
            failures += 1
            logger.debug('Could not fetch source blob %s: %s', item.get('path'), exc)
            continue

        analyzed_bytes = len(raw)
        used += analyzed_bytes
        documents.append({
            'path': item.get('path'),
            'sha': sha,
            'size_bytes': size,
            'analyzed_bytes': analyzed_bytes,
            'content': content,
        })

    return documents, failures

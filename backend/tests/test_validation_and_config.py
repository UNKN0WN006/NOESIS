import pytest
from pydantic import ValidationError

from backend.config import ANONYMOUS_BUDGET, AUTHENTICATED_BUDGET, ConfigError, load_settings
from backend.ingestion.classify import is_entry_candidate, is_ignored, language_of, role_of
from backend.models import AnalyzeRequest, parse_github_url


@pytest.mark.parametrize('url', [
    'https://github.com/acme/widget',
    'https://github.com/acme/widget/',
    'https://github.com/acme/widget.git',
    'https://www.github.com/Acme-Org/widget_2.0',
])
def test_valid_repository_urls(url):
    owner, repo = parse_github_url(url)
    assert owner.lower().startswith('acme') and repo


@pytest.mark.parametrize('url', [
    '', 'github.com/acme/widget', 'http://github.com/acme/widget', 'https://gitlab.com/acme/widget',
    'https://github.com/acme', 'https://github.com/acme/widget/tree/main', 'https://github.com/acme/widget?x=1',
    'https://github.com/acme/widget#readme', 'https://user:pass@github.com/acme/widget',
    'https://github.com:8443/acme/widget', 'git@github.com:acme/widget.git', 'https://github.com/../etc',
    'https://github.com/acme/..', 'https://github.com/-acme/widget', 'https://evil.com/github.com/acme/widget',
    'https://github.com.evil.com/acme/widget', 'https://github.com/' + 'a' * 300 + '/b',
])
def test_invalid_repository_urls_are_rejected(url):
    with pytest.raises(ValueError):
        parse_github_url(url)
    with pytest.raises(ValidationError):
        AnalyzeRequest(repo_url=url)


def test_request_normalises_url_and_validates_ref():
    request = AnalyzeRequest(repo_url='https://github.com/acme/widget.git/', ref='release/1.2')
    assert request.repo_url == 'https://github.com/acme/widget' and request.ref == 'release/1.2'
    for ref in ('../main', '/main', 'main/', 'a b', 'x' * 201):
        with pytest.raises(ValidationError):
            AnalyzeRequest(repo_url='https://github.com/acme/widget', ref=ref)
    with pytest.raises(ValidationError):
        AnalyzeRequest(repo_url='https://github.com/acme/widget', unexpected=1)


def test_settings_validation_reports_every_problem():
    with pytest.raises(ConfigError) as error:
        load_settings({'PORT': 'eighty', 'NOESIS_FETCH_CONCURRENCY': '99', 'BOB_MODE': 'magic', 'NOESIS_DEMO_MODE': 'maybe'})
    message = str(error.value)
    assert 'PORT' in message and 'NOESIS_FETCH_CONCURRENCY' in message and 'BOB_MODE' in message and 'NOESIS_DEMO_MODE' in message


def test_settings_budgets_and_secrets():
    assert load_settings({}).source_budget == ANONYMOUS_BUDGET
    settings = load_settings({'GITHUB_TOKEN': 'ghp_x', 'NOESIS_SOURCE_MAX_FILES': '7'})
    assert settings.source_budget.max_files == 7 and settings.source_budget.max_bytes == AUTHENTICATED_BUDGET.max_bytes
    assert 'ghp_x' not in repr(settings) and 'ghp_x' not in str(settings.public_view())
    with pytest.raises(ConfigError):
        load_settings({'BOB_MODE': 'http'})
    with pytest.raises(ConfigError):
        load_settings({'BOB_MODE': 'http', 'BOB_API_ENDPOINT': 'http://bob.example.com'})
    with pytest.raises(ConfigError):
        load_settings({'NOESIS_SOURCE_MAX_BYTES': '20000', 'NOESIS_SOURCE_FILE_MAX_BYTES': '40000'})


@pytest.mark.parametrize('path,ignored', [
    ('src/layout/Header.tsx', False), ('rebuild/x.py', False), ('node_modules/a/index.js', True),
    ('web/dist/app.js', True), ('a/.git/config', True), ('img/logo.png', True), ('docs/guide.md', False),
])
def test_ignore_rules_match_whole_segments(path, ignored):
    assert is_ignored(path) is ignored


def test_roles_use_identifier_words_not_substrings():
    assert role_of('feedback/form.py') == 'core'
    assert role_of('src/keyboard.ts') == 'core'
    assert role_of('core/db.py') == 'database'
    assert role_of('tests/auth/test_login.py') == 'tests'
    assert role_of('app/admin/views.py') == 'admin'
    assert language_of('types.d.ts') is None  # declaration files carry no runtime code
    assert is_entry_candidate('pages/api/users.ts') and not is_entry_candidate('web/src/api/client.ts')

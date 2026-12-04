"""GitHub REST API integration and repository URL validation for RepoSentry."""

from __future__ import annotations

import base64
import binascii
import os
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qs, quote, urlsplit

import requests

GITHUB_API_BASE_URL = 'https://api.github.com'
DEFAULT_TIMEOUT = (5, 10)  # (connect timeout, read timeout) in seconds
MAX_README_BYTES = 512 * 1024
MAX_FILE_BYTES = 256 * 1024

OWNER_PATTERN = re.compile(r'^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$')
REPO_PATTERN = re.compile(r'^[A-Za-z0-9._-]{1,100}$')
ALLOWED_GITHUB_HOSTS = frozenset({'github.com', 'www.github.com'})


class GitHubAPIError(Exception):
    """Base exception for user-facing GitHub integration errors."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class InvalidGitHubURLError(GitHubAPIError):
    """Raised when a supplied repository URL is invalid or not a GitHub repo."""


class RepositoryNotFoundError(GitHubAPIError):
    """Raised when the target GitHub repository does not exist or is inaccessible."""


class RepositoryAccessError(GitHubAPIError):
    """Raised when a repository is private or access is forbidden."""


class RateLimitExceededError(GitHubAPIError):
    """Raised when GitHub REST API rate limits are exceeded."""


class GitHubNetworkError(GitHubAPIError):
    """Raised on connection failures or request timeouts."""


class UnexpectedAPIResponseError(GitHubAPIError):
    """Raised when GitHub returns malformed or unexpected payloads."""


def parse_github_url(raw_url: str) -> tuple[str, str]:
    """Validate a public GitHub repository URL and return (owner, repo).

    Accepts canonical repository URLs such as:
    - https://github.com/django/django
    - https://github.com/pallets/flask/
    - https://github.com/python/cpython.git
    """
    if not isinstance(raw_url, str):
        raise InvalidGitHubURLError('Please enter a valid GitHub repository URL.')

    cleaned = raw_url.strip()
    if not cleaned:
        raise InvalidGitHubURLError('Please enter a public GitHub repository URL.')

    if any(ch.isspace() for ch in cleaned):
        raise InvalidGitHubURLError(
            'Repository URL must not contain spaces. Example: https://github.com/django/django'
        )

    parsed = urlsplit(cleaned)

    if parsed.scheme.lower() not in {'http', 'https'}:
        raise InvalidGitHubURLError(
            'URL must start with https:// or http:// (for example, https://github.com/django/django).'
        )

    if parsed.username is not None or parsed.password is not None:
        raise InvalidGitHubURLError('Invalid GitHub repository URL format.')

    hostname = (parsed.hostname or '').lower()
    if hostname not in ALLOWED_GITHUB_HOSTS:
        raise InvalidGitHubURLError(
            'Only github.com repository URLs are supported (for example, https://github.com/django/django).'
        )

    try:
        port = parsed.port
    except ValueError as exc:
        raise InvalidGitHubURLError('Invalid port in repository URL.') from exc

    if port is not None:
        raise InvalidGitHubURLError('Custom ports are not permitted in GitHub repository URLs.')

    if parsed.query or parsed.fragment:
        raise InvalidGitHubURLError(
            'Please provide a clean repository URL without query parameters or fragments '
            '(for example, https://github.com/django/django).'
        )

    path_segments = [seg for seg in parsed.path.split('/') if seg]
    if len(path_segments) != 2:
        raise InvalidGitHubURLError(
            'URL must point directly to a repository in the format https://github.com/{owner}/{repo}.'
        )

    owner, repo = path_segments
    if repo.endswith('.git'):
        repo = repo[:-4]

    if not owner or not repo or repo in {'.', '..'}:
        raise InvalidGitHubURLError(
            'URL must include both a valid GitHub owner and repository name.'
        )

    if not OWNER_PATTERN.match(owner) or not REPO_PATTERN.match(repo):
        raise InvalidGitHubURLError(
            'The owner or repository name contains unsupported characters.'
        )

    return owner, repo


def _build_headers() -> dict[str, str]:
    """Construct safe GitHub REST API headers without exposing secrets."""
    headers = {
        'Accept': 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2022-11-28',
        'User-Agent': 'RepoSentry-Analyzer/1.0',
    }
    token = os.environ.get('GITHUB_TOKEN', '').strip()
    if token:
        headers['Authorization'] = f'Bearer {token}'
    return headers


def _get_header(headers: Any, name: str) -> str | None:
    """Case-insensitive header lookup supporting both dict and CaseInsensitiveDict."""
    if not headers:
        return None
    target = name.lower()
    for key, value in headers.items():
        if str(key).lower() == target:
            return value
    return None


def _format_rate_limit_message(response: requests.Response) -> str:
    """Return a clear user-friendly message when GitHub rate limits are reached."""
    reset_header = _get_header(response.headers, 'X-RateLimit-Reset')
    if reset_header and str(reset_header).isdigit():
        reset_dt = datetime.fromtimestamp(int(reset_header), tz=timezone.utc)
        reset_str = reset_dt.strftime('%H:%M:%S UTC')
        return (
            f'GitHub API rate limit exceeded. Unauthenticated requests reset at {reset_str}. '
            'Please try again shortly.'
        )
    return 'GitHub API rate limit exceeded. Please wait a few minutes before trying again.'


def _parse_iso_datetime(value: str | None) -> datetime | None:
    """Parse an ISO-8601 UTC timestamp from GitHub API responses."""
    if not value or not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        return None


def _parse_last_page_from_link_header(link_header: str | None) -> int | None:
    """Extract the last page number from a GitHub Link pagination header."""
    if not link_header:
        return None
    for part in link_header.split(','):
        if 'rel="last"' in part:
            match = re.search(r'<([^>]+)>', part)
            if match:
                query = parse_qs(urlsplit(match.group(1)).query)
                page_vals = query.get('page')
                if page_vals and page_vals[0].isdigit():
                    return int(page_vals[0])
    return None


def _request_github_json(
    endpoint: str,
    *,
    params: dict[str, Any] | None = None,
    session: requests.Session | None = None,
    allow_empty_204: bool = False,
) -> tuple[Any, requests.Response]:
    """Perform a safe GET request against api.github.com and return parsed JSON."""
    url = f'{GITHUB_API_BASE_URL}{endpoint}'
    http = session or requests

    try:
        response = http.get(
            url,
            headers=_build_headers(),
            params=params,
            timeout=DEFAULT_TIMEOUT,
        )
    except requests.Timeout as exc:
        raise GitHubNetworkError(
            'The request to GitHub timed out. Please check your connection and try again.'
        ) from exc
    except requests.ConnectionError as exc:
        raise GitHubNetworkError(
            'Could not connect to the GitHub API. Please verify your internet connection.'
        ) from exc
    except requests.RequestException as exc:
        raise GitHubNetworkError(
            'A network error occurred while communicating with GitHub.'
        ) from exc

    status = response.status_code

    if allow_empty_204 and status == 204:
        return [], response

    if status == 404:
        raise RepositoryNotFoundError(
            'Repository not found. Make sure the repository exists and is public.',
            status_code=404,
        )

    if status == 429:
        raise RateLimitExceededError(_format_rate_limit_message(response), status_code=429)

    if status == 403:
        remaining = _get_header(response.headers, 'X-RateLimit-Remaining')
        body_text = (response.text or '').lower()
        if str(remaining) == '0' or 'rate limit' in body_text:
            raise RateLimitExceededError(_format_rate_limit_message(response), status_code=403)
        raise RepositoryAccessError(
            'Access to this repository resource is restricted or unavailable publicly.',
            status_code=403,
        )

    if status == 401:
        raise RepositoryAccessError(
            'Authentication is required or invalid for accessing this GitHub resource.',
            status_code=401,
        )

    if status >= 500:
        raise UnexpectedAPIResponseError(
            f'GitHub API returned an unexpected server error (HTTP {status}). Please try again later.',
            status_code=status,
        )

    if not (200 <= status < 300):
        raise UnexpectedAPIResponseError(
            f'GitHub API returned an unexpected response (HTTP {status}).',
            status_code=status,
        )

    try:
        payload = response.json()
    except ValueError as exc:
        raise UnexpectedAPIResponseError(
            'GitHub returned an invalid JSON response.',
            status_code=status,
        ) from exc

    return payload, response


def fetch_repository_metadata(
    owner: str,
    repo: str,
    session: requests.Session | None = None,
) -> dict[str, Any]:
    """Fetch and normalize repository metadata from GET /repos/{owner}/{repo}."""
    payload, _ = _request_github_json(f'/repos/{owner}/{repo}', session=session)
    if not isinstance(payload, dict):
        raise UnexpectedAPIResponseError('Unexpected repository metadata format from GitHub.')

    owner_data = payload.get('owner') if isinstance(payload.get('owner'), dict) else {}
    license_data = payload.get('license') if isinstance(payload.get('license'), dict) else {}

    is_private = payload.get('private')
    visibility = payload.get('visibility')
    if not visibility:
        if is_private is True:
            visibility = 'private'
        elif is_private is False:
            visibility = 'public'
        else:
            visibility = None

    return {
        'name': payload.get('name'),
        'full_name': payload.get('full_name'),
        'owner': {
            'login': owner_data.get('login'),
            'avatar_url': owner_data.get('avatar_url'),
            'html_url': owner_data.get('html_url'),
            'type': owner_data.get('type'),
        },
        'description': payload.get('description'),
        'language': payload.get('language'),
        'stars': payload.get('stargazers_count'),
        'forks': payload.get('forks_count'),
        'open_issues': payload.get('open_issues_count'),
        'watchers': payload.get('subscribers_count'),
        'created_at': _parse_iso_datetime(payload.get('created_at')),
        'updated_at': _parse_iso_datetime(payload.get('updated_at')),
        'pushed_at': _parse_iso_datetime(payload.get('pushed_at')),
        'default_branch': payload.get('default_branch'),
        'visibility': visibility,
        'html_url': payload.get('html_url'),
        'homepage': payload.get('homepage') or None,
        'license_name': license_data.get('name') or license_data.get('spdx_id'),
        'topics': payload.get('topics') if isinstance(payload.get('topics'), list) else [],
        'is_fork': payload.get('fork'),
        'archived': payload.get('archived'),
        'size_kb': payload.get('size'),
    }


def fetch_root_contents(
    owner: str,
    repo: str,
    ref: str | None = None,
    session: requests.Session | None = None,
) -> dict[str, Any]:
    """Fetch root-level directory entries from GET /repos/{owner}/{repo}/contents."""
    params = {'ref': ref} if ref else None
    try:
        payload, _ = _request_github_json(
            f'/repos/{owner}/{repo}/contents',
            params=params,
            session=session,
        )
    except RepositoryNotFoundError:
        return {
            'available': False,
            'items': [],
            'note': 'Root directory contents are unavailable (the repository may be empty).',
        }

    if not isinstance(payload, list):
        return {
            'available': False,
            'items': [],
            'note': 'Unexpected root contents structure returned by GitHub.',
        }

    entries = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        entries.append(
            {
                'name': item.get('name', ''),
                'path': item.get('path', ''),
                'type': item.get('type', 'file'),
                'size': item.get('size'),
                'html_url': item.get('html_url'),
            }
        )

    # Sort directories first, then files alphabetically (case-insensitive)
    entries.sort(key=lambda entry: (0 if entry['type'] == 'dir' else 1, entry['name'].lower()))

    return {
        'available': True,
        'items': entries,
        'dir_count': sum(1 for entry in entries if entry['type'] == 'dir'),
        'file_count': sum(1 for entry in entries if entry['type'] != 'dir'),
        'note': None,
    }


def fetch_contributors(
    owner: str,
    repo: str,
    per_page: int = 30,
    max_pages: int = 1,
    session: requests.Session | None = None,
) -> dict[str, Any]:
    """Fetch repository contributors with bounded pagination."""
    contributors: list[dict[str, Any]] = []
    has_more = False
    estimated_min_total: int | None = None

    try:
        for page in range(1, max_pages + 1):
            payload, response = _request_github_json(
                f'/repos/{owner}/{repo}/contributors',
                params={'per_page': per_page, 'page': page},
                session=session,
                allow_empty_204=True,
            )
            if not isinstance(payload, list):
                return {
                    'available': False,
                    'items': [],
                    'count': None,
                    'has_more': False,
                    'note': 'Contributor data format was unavailable.',
                }

            for item in payload:
                if not isinstance(item, dict):
                    continue
                contributors.append(
                    {
                        'login': item.get('login'),
                        'avatar_url': item.get('avatar_url'),
                        'html_url': item.get('html_url'),
                        'contributions': item.get('contributions'),
                        'type': item.get('type'),
                    }
                )

            last_page = _parse_last_page_from_link_header(_get_header(response.headers, 'Link'))
            if last_page and last_page > page:
                has_more = True
                estimated_min_total = max(len(contributors), (last_page - 1) * per_page + 1)
                if page >= max_pages:
                    break
            else:
                has_more = len(payload) == per_page and page >= max_pages and last_page is not None
                break
    except (RepositoryAccessError, RepositoryNotFoundError, UnexpectedAPIResponseError):
        # Some large repositories disable anonymous contributor lists or empty repos return 404/204.
        return {
            'available': False,
            'items': [],
            'count': None,
            'has_more': False,
            'note': 'Contributor list is unavailable from the GitHub API for this repository.',
        }

    return {
        'available': True,
        'items': contributors,
        'count': len(contributors),
        'estimated_min_total': estimated_min_total,
        'has_more': has_more,
        'note': None,
    }


def fetch_recent_commits(
    owner: str,
    repo: str,
    branch: str | None = None,
    per_page: int = 10,
    max_pages: int = 1,
    session: requests.Session | None = None,
) -> dict[str, Any]:
    """Fetch recent commits with bounded pagination from GET /repos/{owner}/{repo}/commits."""
    commits: list[dict[str, Any]] = []
    has_more = False

    try:
        for page in range(1, max_pages + 1):
            params: dict[str, Any] = {'per_page': per_page, 'page': page}
            if branch:
                params['sha'] = branch

            payload, response = _request_github_json(
                f'/repos/{owner}/{repo}/commits',
                params=params,
                session=session,
                allow_empty_204=True,
            )
            if not isinstance(payload, list):
                return {
                    'available': False,
                    'items': [],
                    'count': None,
                    'has_more': False,
                    'note': 'Commit history format was unavailable.',
                }

            for item in payload:
                if not isinstance(item, dict):
                    continue
                commit_obj = item.get('commit') if isinstance(item.get('commit'), dict) else {}
                commit_author = (
                    commit_obj.get('author') if isinstance(commit_obj.get('author'), dict) else {}
                )
                gh_author = item.get('author') if isinstance(item.get('author'), dict) else {}
                raw_message = commit_obj.get('message') or ''
                headline = raw_message.splitlines()[0] if raw_message else ''

                commits.append(
                    {
                        'sha': item.get('sha', ''),
                        'short_sha': (item.get('sha') or '')[:7],
                        'message': headline,
                        'author_name': gh_author.get('login') or commit_author.get('name'),
                        'author_avatar_url': gh_author.get('avatar_url'),
                        'date': _parse_iso_datetime(commit_author.get('date')),
                        'html_url': item.get('html_url'),
                    }
                )

            last_page = _parse_last_page_from_link_header(_get_header(response.headers, 'Link'))
            if last_page and last_page > page:
                has_more = True
                if page >= max_pages:
                    break
            else:
                break
    except (RepositoryNotFoundError, RepositoryAccessError, UnexpectedAPIResponseError) as exc:
        # Empty repositories return HTTP 409 ("Git Repository is empty") on /commits.
        note = 'Commit history is unavailable for this repository.'
        if exc.status_code == 409:
            note = 'Commit history is empty (repository has no commits yet).'
        return {
            'available': False,
            'items': [],
            'count': None,
            'has_more': False,
            'note': note,
        }

    return {
        'available': True,
        'items': commits,
        'count': len(commits),
        'has_more': has_more,
        'note': None,
    }


def fetch_repository_overview(
    repo_url: str,
    session: requests.Session | None = None,
) -> dict[str, Any]:
    """Validate repo_url and fetch repository metadata, root structure, contributors, and commits."""
    owner, repo = parse_github_url(repo_url)

    owns_session = session is None
    active_session = session or requests.Session()
    try:
        metadata = fetch_repository_metadata(owner, repo, session=active_session)
        default_branch = metadata.get('default_branch')

        contents = fetch_root_contents(
            owner,
            repo,
            ref=default_branch,
            session=active_session,
        )
        contributors = fetch_contributors(
            owner,
            repo,
            per_page=30,
            max_pages=1,
            session=active_session,
        )
        commits = fetch_recent_commits(
            owner,
            repo,
            branch=default_branch,
            per_page=10,
            max_pages=1,
            session=active_session,
        )
    finally:
        if owns_session:
            active_session.close()

    return {
        'submitted_url': f'https://github.com/{owner}/{repo}',
        'owner_name': owner,
        'repo_name': repo,
        'metadata': metadata,
        'contents': contents,
        'contributors': contributors,
        'commits': commits,
    }


def _decode_github_file_payload(
    payload: dict[str, Any],
    *,
    max_bytes: int,
) -> dict[str, Any]:
    """Safely decode a GitHub Contents API file payload with size and binary checks."""
    name = payload.get('name') or ''
    path = payload.get('path') or name
    size = payload.get('size')
    html_url = payload.get('html_url')

    if isinstance(size, int) and size > max_bytes:
        return {
            'available': True,
            'exists': True,
            'name': name,
            'path': path,
            'size': size,
            'html_url': html_url,
            'content': None,
            'too_large': True,
            'is_binary': False,
            'note': f'File exceeds the {max_bytes // 1024} KB inspection limit.',
        }

    encoding = (payload.get('encoding') or '').lower()
    raw_content = payload.get('content')
    if raw_content is None:
        return {
            'available': False,
            'exists': True,
            'name': name,
            'path': path,
            'size': size,
            'html_url': html_url,
            'content': None,
            'too_large': False,
            'is_binary': False,
            'note': 'File content was not included in the GitHub API response.',
        }

    if encoding == 'base64':
        try:
            decoded_bytes = base64.b64decode(raw_content, validate=False)
        except (binascii.Error, ValueError):
            return {
                'available': False,
                'exists': True,
                'name': name,
                'path': path,
                'size': size,
                'html_url': html_url,
                'content': None,
                'too_large': False,
                'is_binary': True,
                'note': 'File content could not be decoded as base64 text.',
            }
    elif isinstance(raw_content, str):
        decoded_bytes = raw_content.encode('utf-8', errors='replace')
    else:
        return {
            'available': False,
            'exists': True,
            'name': name,
            'path': path,
            'size': size,
            'html_url': html_url,
            'content': None,
            'too_large': False,
            'is_binary': True,
            'note': 'Unsupported file encoding returned by GitHub.',
        }

    if len(decoded_bytes) > max_bytes:
        return {
            'available': True,
            'exists': True,
            'name': name,
            'path': path,
            'size': len(decoded_bytes),
            'html_url': html_url,
            'content': None,
            'too_large': True,
            'is_binary': False,
            'note': f'File exceeds the {max_bytes // 1024} KB inspection limit.',
        }

    if b'\x00' in decoded_bytes:
        return {
            'available': True,
            'exists': True,
            'name': name,
            'path': path,
            'size': size if isinstance(size, int) else len(decoded_bytes),
            'html_url': html_url,
            'content': None,
            'too_large': False,
            'is_binary': True,
            'note': 'File appears to contain binary data and was skipped safely.',
        }

    try:
        text = decoded_bytes.decode('utf-8')
    except UnicodeDecodeError:
        return {
            'available': True,
            'exists': True,
            'name': name,
            'path': path,
            'size': size if isinstance(size, int) else len(decoded_bytes),
            'html_url': html_url,
            'content': None,
            'too_large': False,
            'is_binary': True,
            'note': 'File is not valid UTF-8 text and was skipped safely.',
        }

    if text:
        control_chars = sum(1 for ch in text if ord(ch) < 32 and ch not in '\n\r\t')
        if control_chars / len(text) > 0.10:
            return {
                'available': True,
                'exists': True,
                'name': name,
                'path': path,
                'size': size if isinstance(size, int) else len(decoded_bytes),
                'html_url': html_url,
                'content': None,
                'too_large': False,
                'is_binary': True,
                'note': 'File contains excessive control characters and was skipped safely.',
            }

    return {
        'available': True,
        'exists': True,
        'name': name,
        'path': path,
        'size': size if isinstance(size, int) else len(decoded_bytes),
        'html_url': html_url,
        'content': text,
        'too_large': False,
        'is_binary': False,
        'note': None,
    }


def fetch_repository_tree(
    owner: str,
    repo: str,
    branch: str | None = None,
    session: requests.Session | None = None,
) -> dict[str, Any]:
    """Fetch bounded repository file tree using GET /repos/{owner}/{repo}/git/trees/{branch}?recursive=1."""
    if not branch:
        return {
            'available': False,
            'items': [],
            'truncated': False,
            'note': 'Default branch was unavailable for recursive tree inspection.',
        }

    encoded_branch = quote(branch, safe='')
    try:
        payload, _ = _request_github_json(
            f'/repos/{owner}/{repo}/git/trees/{encoded_branch}',
            params={'recursive': '1'},
            session=session,
        )
    except (RepositoryNotFoundError, RepositoryAccessError, UnexpectedAPIResponseError):
        return {
            'available': False,
            'items': [],
            'truncated': False,
            'note': 'Recursive repository tree is unavailable; using root directory contents.',
        }

    if not isinstance(payload, dict) or not isinstance(payload.get('tree'), list):
        return {
            'available': False,
            'items': [],
            'truncated': False,
            'note': 'Unexpected tree response format from GitHub.',
        }

    items: list[dict[str, Any]] = []
    for entry in payload['tree']:
        if not isinstance(entry, dict):
            continue
        path = entry.get('path')
        if not path:
            continue
        items.append(
            {
                'path': path,
                'type': entry.get('type', 'blob'),
                'size': entry.get('size'),
            }
        )

    return {
        'available': True,
        'items': items,
        'truncated': bool(payload.get('truncated', False)),
        'note': (
            'Repository tree was truncated by GitHub due to size; root contents are also included.'
            if payload.get('truncated')
            else None
        ),
    }


def fetch_readme_file(
    owner: str,
    repo: str,
    branch: str | None = None,
    session: requests.Session | None = None,
    max_bytes: int = MAX_README_BYTES,
) -> dict[str, Any]:
    """Fetch repository README via GET /repos/{owner}/{repo}/readme safely."""
    params = {'ref': branch} if branch else None
    try:
        payload, _ = _request_github_json(
            f'/repos/{owner}/{repo}/readme',
            params=params,
            session=session,
        )
    except RepositoryNotFoundError:
        return {
            'available': True,
            'exists': False,
            'name': None,
            'path': None,
            'size': None,
            'html_url': None,
            'content': None,
            'too_large': False,
            'is_binary': False,
            'note': 'No README file was found in this repository.',
        }
    except (RepositoryAccessError, UnexpectedAPIResponseError):
        return {
            'available': False,
            'exists': False,
            'name': None,
            'path': None,
            'size': None,
            'html_url': None,
            'content': None,
            'too_large': False,
            'is_binary': False,
            'note': 'README content could not be retrieved from the GitHub API.',
        }

    if not isinstance(payload, dict):
        return {
            'available': False,
            'exists': False,
            'name': None,
            'path': None,
            'size': None,
            'html_url': None,
            'content': None,
            'too_large': False,
            'is_binary': False,
            'note': 'Unexpected README payload format from GitHub.',
        }

    return _decode_github_file_payload(payload, max_bytes=max_bytes)


def fetch_file_content(
    owner: str,
    repo: str,
    file_path: str,
    branch: str | None = None,
    session: requests.Session | None = None,
    max_bytes: int = MAX_FILE_BYTES,
) -> dict[str, Any]:
    """Fetch a single text file safely from GET /repos/{owner}/{repo}/contents/{path}."""
    cleaned_path = (file_path or '').strip().lstrip('/')
    if not cleaned_path or '..' in cleaned_path.split('/'):
        return {
            'available': False,
            'exists': False,
            'name': cleaned_path,
            'path': cleaned_path,
            'size': None,
            'html_url': None,
            'content': None,
            'too_large': False,
            'is_binary': False,
            'note': 'Invalid file path requested.',
        }

    encoded_path = '/'.join(quote(segment, safe='') for segment in cleaned_path.split('/'))
    params = {'ref': branch} if branch else None

    try:
        payload, _ = _request_github_json(
            f'/repos/{owner}/{repo}/contents/{encoded_path}',
            params=params,
            session=session,
        )
    except RepositoryNotFoundError:
        return {
            'available': True,
            'exists': False,
            'name': cleaned_path.rsplit('/', 1)[-1],
            'path': cleaned_path,
            'size': None,
            'html_url': None,
            'content': None,
            'too_large': False,
            'is_binary': False,
            'note': f'{cleaned_path} was not found.',
        }
    except (RepositoryAccessError, UnexpectedAPIResponseError):
        return {
            'available': False,
            'exists': False,
            'name': cleaned_path.rsplit('/', 1)[-1],
            'path': cleaned_path,
            'size': None,
            'html_url': None,
            'content': None,
            'too_large': False,
            'is_binary': False,
            'note': f'Could not retrieve {cleaned_path} from GitHub.',
        }

    if not isinstance(payload, dict) or payload.get('type') != 'file':
        return {
            'available': False,
            'exists': False,
            'name': cleaned_path.rsplit('/', 1)[-1],
            'path': cleaned_path,
            'size': None,
            'html_url': None,
            'content': None,
            'too_large': False,
            'is_binary': False,
            'note': f'{cleaned_path} is not a standard file.',
        }

    return _decode_github_file_payload(payload, max_bytes=max_bytes)

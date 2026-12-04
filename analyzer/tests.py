import base64
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import requests
from django.test import Client, TestCase
from django.urls import reverse

from .activity_analyzer import analyze_activity
from .analyzer import analyze_repository
from .dependency_analyzer import (
    analyze_dependencies,
    parse_gradle_build,
    parse_package_json,
    parse_pipfile,
    parse_pom_xml,
    parse_pyproject_toml,
    parse_requirements_txt,
)
from .github_api import (
    GitHubNetworkError,
    InvalidGitHubURLError,
    RateLimitExceededError,
    RepositoryAccessError,
    RepositoryNotFoundError,
    UnexpectedAPIResponseError,
    fetch_repository_overview,
    parse_github_url,
)
from .models import (
    RepositoryAnalysis,
    deserialize_report_from_storage,
    serialize_report_for_storage,
)
from .readme_analyzer import analyze_readme
from .recommendations import generate_recommendations
from .scoring import calculate_health_score, classify_health_score
from .structure_analyzer import analyze_structure


def _mock_response(status_code=200, json_data=None, headers=None, text=''):
    resp = MagicMock(spec=requests.Response)
    resp.status_code = status_code
    resp.headers = headers or {}
    resp.text = text
    if json_data is not None:
        resp.json.return_value = json_data
    else:
        resp.json.side_effect = ValueError('No JSON payload')
    return resp


class GitHubURLValidationTests(TestCase):
    """Tests for strict GitHub repository URL parsing and rejection."""

    def test_valid_github_urls(self):
        self.assertEqual(parse_github_url('https://github.com/django/django'), ('django', 'django'))
        self.assertEqual(parse_github_url('https://github.com/pallets/flask/'), ('pallets', 'flask'))
        self.assertEqual(parse_github_url('https://github.com/python/cpython.git'), ('python', 'cpython'))
        self.assertEqual(parse_github_url('http://www.github.com/my-org/repo.v2'), ('my-org', 'repo.v2'))

    def test_rejects_invalid_and_malformed_urls(self):
        invalid_urls = [
            '',
            '   ',
            'not-a-url',
            'ftp://github.com/django/django',
            'https://gitlab.com/django/django',
            'https://github.com/django',
            'https://github.com/django/django/tree/main',
            'https://github.com/django/django?tab=readme',
            'https://github.com/django/django#section',
            'https://github.com:8443/django/django',
            'https://user@github.com/django/django',
            'https://github.com/django/..',
            'https://github.com/-badowner/repo',
            'https://github.com/django/django with spaces',
        ]
        for bad_url in invalid_urls:
            with self.subTest(bad_url=bad_url):
                with self.assertRaises(InvalidGitHubURLError):
                    parse_github_url(bad_url)


class GitHubAPIIntegrationTests(TestCase):
    """Tests for GitHub REST API client integration using mocked HTTP responses."""

    def test_fetch_repository_overview_success_and_endpoints(self):
        repo_payload = {
            'name': 'django',
            'full_name': 'django/django',
            'owner': {
                'login': 'django',
                'avatar_url': 'https://avatars.githubusercontent.com/u/27804?v=4',
                'html_url': 'https://github.com/django',
                'type': 'Organization',
            },
            'description': 'The Web framework for perfectionists with deadlines.',
            'language': 'Python',
            'stargazers_count': 80000,
            'forks_count': 31000,
            'open_issues_count': 0,
            'created_at': '2012-04-28T02:47:18Z',
            'updated_at': '2026-12-01T10:00:00Z',
            'pushed_at': '2026-12-01T09:30:00Z',
            'default_branch': 'main',
            'visibility': 'public',
            'html_url': 'https://github.com/django/django',
            'license': {'name': 'BSD 3-Clause "New" or "Revised" License'},
            'topics': ['python', 'django'],
            'fork': False,
            'archived': False,
            'size': 250000,
        }
        contents_payload = [
            {'name': 'README.rst', 'path': 'README.rst', 'type': 'file', 'size': 4200, 'html_url': 'https://github.com/django/django/blob/main/README.rst'},
            {'name': 'django', 'path': 'django', 'type': 'dir', 'size': 0, 'html_url': 'https://github.com/django/django/tree/main/django'},
        ]
        contributors_payload = [
            {'login': 'alice', 'avatar_url': 'https://example.com/a.png', 'html_url': 'https://github.com/alice', 'contributions': 420, 'type': 'User'},
        ]
        commits_payload = [
            {
                'sha': '1234567890abcdef',
                'html_url': 'https://github.com/django/django/commit/1234567890abcdef',
                'commit': {
                    'message': 'Fixed ORM edge case\n\nDetailed body',
                    'author': {'name': 'Alice', 'date': '2026-12-01T09:30:00Z'},
                },
                'author': {'login': 'alice', 'avatar_url': 'https://example.com/a.png'},
            }
        ]

        mock_session = MagicMock(spec=requests.Session)
        mock_session.get.side_effect = [
            _mock_response(200, repo_payload),
            _mock_response(200, contents_payload),
            _mock_response(
                200,
                contributors_payload,
                headers={'Link': '<https://api.github.com/repos/django/django/contributors?per_page=30&page=10>; rel="last"'},
            ),
            _mock_response(200, commits_payload),
        ]

        result = fetch_repository_overview('https://github.com/django/django', session=mock_session)

        called_urls = [call.args[0] for call in mock_session.get.call_args_list]
        self.assertEqual(
            called_urls,
            [
                'https://api.github.com/repos/django/django',
                'https://api.github.com/repos/django/django/contents',
                'https://api.github.com/repos/django/django/contributors',
                'https://api.github.com/repos/django/django/commits',
            ],
        )
        self.assertEqual(mock_session.get.call_args_list[1].kwargs['params'], {'ref': 'main'})
        self.assertEqual(mock_session.get.call_args_list[3].kwargs['params'], {'per_page': 10, 'page': 1, 'sha': 'main'})

        self.assertEqual(result['metadata']['full_name'], 'django/django')
        self.assertEqual(result['metadata']['open_issues'], 0)
        # Directories should be sorted before files
        self.assertEqual([item['name'] for item in result['contents']['items']], ['django', 'README.rst'])
        self.assertTrue(result['contributors']['has_more'])
        self.assertEqual(result['commits']['items'][0]['short_sha'], '1234567')
        self.assertEqual(result['commits']['items'][0]['message'], 'Fixed ORM edge case')

    def test_404_raises_repository_not_found(self):
        mock_session = MagicMock(spec=requests.Session)
        mock_session.get.return_value = _mock_response(404, {'message': 'Not Found'})

        with self.assertRaises(RepositoryNotFoundError):
            fetch_repository_overview('https://github.com/django/nonexistent-repo-xyz', session=mock_session)

    def test_rate_limit_403_and_429_raise_rate_limit_error(self):
        mock_session = MagicMock(spec=requests.Session)
        mock_session.get.return_value = _mock_response(
            403,
            {'message': 'API rate limit exceeded'},
            headers={'X-RateLimit-Remaining': '0', 'X-RateLimit-Reset': '1796428800'},
            text='API rate limit exceeded',
        )
        with self.assertRaises(RateLimitExceededError):
            fetch_repository_overview('https://github.com/django/django', session=mock_session)

        mock_session.get.return_value = _mock_response(429, {'message': 'Too Many Requests'})
        with self.assertRaises(RateLimitExceededError):
            fetch_repository_overview('https://github.com/django/django', session=mock_session)

    def test_403_without_rate_limit_raises_access_error(self):
        mock_session = MagicMock(spec=requests.Session)
        mock_session.get.return_value = _mock_response(
            403,
            {'message': 'Forbidden'},
            headers={'X-RateLimit-Remaining': '55'},
            text='Forbidden',
        )
        with self.assertRaises(RepositoryAccessError):
            fetch_repository_overview('https://github.com/org/private-repo', session=mock_session)

    def test_network_timeout_and_connection_error(self):
        mock_session = MagicMock(spec=requests.Session)
        mock_session.get.side_effect = requests.Timeout('Read timed out')
        with self.assertRaises(GitHubNetworkError):
            fetch_repository_overview('https://github.com/django/django', session=mock_session)

        mock_session.get.side_effect = requests.ConnectionError('Connection failed')
        with self.assertRaises(GitHubNetworkError):
            fetch_repository_overview('https://github.com/django/django', session=mock_session)

    def test_invalid_json_raises_unexpected_response_error(self):
        mock_session = MagicMock(spec=requests.Session)
        mock_session.get.return_value = _mock_response(200, json_data=None)
        with self.assertRaises(UnexpectedAPIResponseError):
            fetch_repository_overview('https://github.com/django/django', session=mock_session)


class RepositoryViewTests(TestCase):
    """Tests for Phase 2 landing page form submission and report rendering."""

    def test_home_page_renders_successfully(self):
        response = self.client.get(reverse('analyzer:home'))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'home.html')
        self.assertContains(
            response,
            'Understand Your Repository. Improve Your Code Quality.',
        )

    def test_invalid_url_submission_shows_friendly_error(self):
        response = self.client.post(reverse('analyzer:home'), {'repo_url': 'https://gitlab.com/a/b'})
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'home.html')
        self.assertContains(response, 'Only github.com repository URLs are supported')

    @patch('analyzer.views.analyze_repository')
    def test_valid_submission_renders_report_and_escapes_untrusted_text(self, mock_analyze):
        mock_analyze.return_value = {
            'submitted_url': 'https://github.com/pallets/flask',
            'owner_name': 'pallets',
            'repo_name': 'flask',
            'metadata': {
                'name': 'flask',
                'full_name': 'pallets/flask',
                'owner': {
                    'login': 'pallets',
                    'avatar_url': 'https://avatars.githubusercontent.com/u/16748505?v=4',
                    'html_url': 'https://github.com/pallets',
                    'type': 'Organization',
                },
                'description': '<script>alert("xss")</script>Python micro framework',
                'language': 'Python',
                'stars': 68000,
                'forks': 16000,
                'open_issues': 0,
                'created_at': None,
                'updated_at': None,
                'pushed_at': None,
                'default_branch': 'main',
                'visibility': 'public',
                'html_url': 'https://github.com/pallets/flask',
                'license_name': 'BSD 3-Clause',
                'topics': ['python', 'flask'],
                'is_fork': False,
                'archived': False,
                'size_kb': 5000,
            },
            'contents': {
                'available': True,
                'items': [
                    {'name': 'src', 'path': 'src', 'type': 'dir', 'size': 0, 'html_url': 'https://github.com/pallets/flask/tree/main/src'},
                    {'name': 'README.md', 'path': 'README.md', 'type': 'file', 'size': 2048, 'html_url': 'https://github.com/pallets/flask/blob/main/README.md'},
                ],
                'dir_count': 1,
                'file_count': 1,
                'note': None,
            },
            'contributors': {
                'available': False,
                'items': [],
                'count': None,
                'has_more': False,
                'note': 'Contributor list is unavailable from the GitHub API for this repository.',
            },
            'commits': {
                'available': True,
                'items': [
                    {
                        'sha': 'abcdef1234567',
                        'short_sha': 'abcdef1',
                        'message': 'Release prep <img src=x onerror=alert(1)>',
                        'author_name': 'maintainer',
                        'date': None,
                        'html_url': 'https://github.com/pallets/flask/commit/abcdef1234567',
                    }
                ],
                'count': 1,
                'has_more': False,
                'note': None,
            },
            'readme': {
                'available': True,
                'exists': True,
                'file_name': 'README.md',
                'file_path': 'README.md',
                'html_url': 'https://github.com/pallets/flask/blob/main/README.md',
                'file_size_bytes': 2048,
                'word_count': 240,
                'heading_count': 5,
                'is_empty': False,
                'is_binary': False,
                'too_large': False,
                'sections': {
                    'overview': {'label': 'Project Overview', 'present': True},
                    'installation': {'label': 'Installation', 'present': True},
                    'usage': {'label': 'Usage', 'present': True},
                    'features': {'label': 'Features', 'present': False},
                    'technologies': {'label': 'Technology Stack', 'present': False},
                    'contribution': {'label': 'Contribution Guidelines', 'present': True},
                    'license': {'label': 'License Information', 'present': True},
                },
                'sections_detected_count': 5,
                'sections_total': 7,
                'coverage_percent': 71,
                'positive_findings': ['README file present (README.md).'],
                'improvement_areas': ['Features section missing from README.'],
                'note': 'Section detection checks structural headings and keywords; it does not verify technical accuracy.',
            },
            'structure': {
                'available': True,
                'project_type': 'Python',
                'detected_stacks': ['Python'],
                'root_directories': ['src', 'tests'],
                'important_files_found': ['README.md', 'pyproject.toml'],
                'missing_recommended_files': [],
                'dependency_manifest_paths': ['pyproject.toml'],
                'components': {
                    'readme': {'label': 'README', 'present': True, 'paths': ['README.md']},
                    'tests': {'label': 'Tests (Directory / Files)', 'present': True, 'paths': ['tests']},
                },
                'positive_findings': ['Detected project type: Python.'],
                'improvement_areas': [],
                'note': None,
            },
            'dependencies': {
                'available': True,
                'manifest_files_detected': 1,
                'parsed_files': ['pyproject.toml'],
                'parse_errors': [],
                'skipped_files': [],
                'dependencies': [
                    {'name': 'Werkzeug', 'version': '>=3.0.0', 'group': 'runtime', 'source_file': 'pyproject.toml'},
                ],
                'total_count': 1,
                'positive_findings': ['Detected 1 declared dependencies.'],
                'improvement_areas': [],
                'note': 'Dependency inventory reflects declared packages in inspected manifest files.',
            },
            'activity': {
                'available': True,
                'activity_level': 'Recent Activity',
                'activity_badge': 'success',
                'activity_summary': 'Latest sampled commit occurred 2 day(s) ago.',
                'latest_commit_age_days': 2,
                'recent_authors_count': 1,
                'days_since_pushed': 2,
                'metadata_update_note': None,
                'positive_findings': ['Active recent commit history.'],
                'improvement_areas': [],
                'note': 'Activity summary distinguishes repository metadata updates from code commits.',
            },
            'positive_findings': ['README file present (README.md).', 'Detected project type: Python.'],
            'improvement_areas': ['Features section missing from README.'],
            'warnings': [],
            'health_score': {
                'overall_score': 78,
                'max_score': 100,
                'classification': 'Good',
                'badge_class': 'primary',
                'ring_color': '#2563eb',
                'classification_summary': 'Solid engineering fundamentals with a few targeted opportunities to improve.',
                'categories': [
                    {
                        'key': 'readme_quality',
                        'name': 'README Quality',
                        'score': 16,
                        'max_score': 20,
                        'percentage': 80,
                        'status': 'Available',
                        'awarded_reasons': ['Readable README.md is present (+5).'],
                        'deducted_reasons': ['Features section not detected (-1).'],
                        'missing_data': [],
                        'applicable_note': None,
                    },
                ],
                'missing_data_items': ['Contributor count could not be retrieved from the GitHub API.'],
                'has_missing_data': True,
                'disclaimer': 'This score summarizes observable repository documentation, structure, dependency files, and activity signals.',
            },
            'recommendations': [
                {
                    'key': 'missing_ci',
                    'priority': 'Medium',
                    'priority_badge': 'warning',
                    'category': 'Development Practices',
                    'title': 'Configure CI/CD workflows (e.g., GitHub Actions)',
                    'description': 'No workflow configuration was found.',
                    'why_it_matters': 'Continuous integration automatically runs tests before merging.',
                }
            ],
        }

        response = self.client.post(
            reverse('analyzer:home'),
            {'repo_url': 'https://github.com/pallets/flask'},
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'report.html')
        self.assertEqual(RepositoryAnalysis.objects.count(), 1)
        self.assertContains(response, 'pallets/flask')
        self.assertContains(response, 'Overall Health Assessment')
        self.assertContains(response, '78')
        self.assertContains(response, 'Good')
        self.assertContains(response, 'Category-Wise Score Breakdown')
        self.assertContains(response, 'Actionable Recommendations')
        self.assertContains(response, 'Medium Priority')
        self.assertContains(response, 'Strengths')
        self.assertContains(response, 'Weaknesses')
        self.assertContains(response, 'B. README Analysis')
        self.assertContains(response, 'C. Project Structure')
        self.assertContains(response, 'D. Detected Dependencies')
        self.assertContains(response, 'E. Development Activity')
        self.assertContains(response, 'Werkzeug')
        self.assertContains(response, 'Analyze Another Repository')
        # Zero open issues must display '0', unavailable contributors must display 'Unavailable'
        self.assertContains(response, 'Unavailable')
        # Ensure untrusted HTML/script content is escaped
        self.assertNotContains(response, '<script>alert("xss")</script>')
        self.assertContains(response, '&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;')
        self.assertNotContains(response, '<img src=x onerror=alert(1)>')

    @patch('analyzer.views.analyze_repository')
    def test_api_error_renders_home_with_message(self, mock_analyze):
        mock_analyze.side_effect = RepositoryNotFoundError('Repository not found. Make sure the repository exists and is public.')
        response = self.client.post(
            reverse('analyzer:home'),
            {'repo_url': 'https://github.com/django/missing-repo'},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'home.html')
        self.assertContains(response, 'Repository not found.')


class ReadmeAnalyzerTests(TestCase):
    """Tests for Phase 3 README analysis."""

    def test_readme_exists_and_installation_detected(self):
        content = (
            '# RepoSentry\n\n'
            '## Overview\nAnalyze GitHub repositories cleanly.\n\n'
            '## Features\n- Fast checks\n\n'
            '## Tech Stack\nPython and Django.\n\n'
            '## Installation\nRun `pip install -r requirements.txt`.\n\n'
            '## Usage\nRun `python manage.py runserver`.\n\n'
            '## Contributing\nOpen a pull request.\n\n'
            '## License\nMIT License.\n'
        )
        result = analyze_readme(
            {
                'available': True,
                'exists': True,
                'name': 'README.md',
                'path': 'README.md',
                'size': len(content.encode('utf-8')),
                'content': content,
                'is_binary': False,
                'too_large': False,
            }
        )
        self.assertTrue(result['exists'])
        self.assertEqual(result['file_name'], 'README.md')
        self.assertGreaterEqual(result['heading_count'], 7)
        self.assertGreater(result['word_count'], 20)
        self.assertTrue(result['sections']['overview']['present'])
        self.assertTrue(result['sections']['installation']['present'])
        self.assertTrue(result['sections']['usage']['present'])
        self.assertTrue(result['sections']['features']['present'])
        self.assertTrue(result['sections']['technologies']['present'])
        self.assertTrue(result['sections']['contribution']['present'])
        self.assertTrue(result['sections']['license']['present'])
        self.assertEqual(result['coverage_percent'], 100)

    def test_readme_rst_headings_detected(self):
        rst_content = (
            'Django\n'
            '======\n\n'
            'Installation\n'
            '------------\n'
            'Install with pip.\n'
        )
        result = analyze_readme(
            {
                'available': True,
                'exists': True,
                'name': 'README.rst',
                'path': 'README.rst',
                'size': len(rst_content),
                'content': rst_content,
            }
        )
        self.assertTrue(result['exists'])
        self.assertEqual(result['heading_count'], 2)
        self.assertTrue(result['sections']['installation']['present'])

    def test_readme_missing(self):
        result = analyze_readme({'available': True, 'exists': False, 'note': 'No README file found.'})
        self.assertTrue(result['available'])
        self.assertFalse(result['exists'])
        self.assertEqual(result['coverage_percent'], 0)
        self.assertTrue(any('missing' in msg.lower() for msg in result['improvement_areas']))

    def test_empty_readme(self):
        result = analyze_readme(
            {
                'available': True,
                'exists': True,
                'name': 'README.md',
                'path': 'README.md',
                'size': 0,
                'content': '   \n\t  ',
            }
        )
        self.assertTrue(result['exists'])
        self.assertTrue(result['is_empty'])
        self.assertEqual(result['word_count'], 0)
        self.assertTrue(any('empty' in msg.lower() for msg in result['improvement_areas']))

    def test_binary_and_oversized_readme_handled_safely(self):
        binary_res = analyze_readme(
            {
                'available': True,
                'exists': True,
                'name': 'README.md',
                'path': 'README.md',
                'size': 1024,
                'content': None,
                'is_binary': True,
                'note': 'Binary file skipped.',
            }
        )
        self.assertTrue(binary_res['is_binary'])
        self.assertIsNone(binary_res['word_count'])

        large_res = analyze_readme(
            {
                'available': True,
                'exists': True,
                'name': 'README.md',
                'path': 'README.md',
                'size': 2_000_000,
                'content': None,
                'too_large': True,
                'note': 'Exceeds size limit.',
            }
        )
        self.assertTrue(large_res['too_large'])
        self.assertIsNone(large_res['word_count'])


class StructureAnalyzerTests(TestCase):
    """Tests for Phase 3 technology-aware structure analysis."""

    def test_python_project_detection_and_tech_aware_checks(self):
        contents = {
            'available': True,
            'items': [
                {'name': 'app', 'path': 'app', 'type': 'dir'},
                {'name': 'tests', 'path': 'tests', 'type': 'dir'},
                {'name': 'README.md', 'path': 'README.md', 'type': 'file'},
                {'name': 'requirements.txt', 'path': 'requirements.txt', 'type': 'file'},
                {'name': '.gitignore', 'path': '.gitignore', 'type': 'file'},
                {'name': 'LICENSE', 'path': 'LICENSE', 'type': 'file'},
            ],
        }
        tree = {
            'available': True,
            'items': [
                {'path': 'app', 'type': 'tree'},
                {'path': 'app/__init__.py', 'type': 'blob'},
                {'path': 'app/main.py', 'type': 'blob'},
                {'path': 'tests', 'type': 'tree'},
                {'path': 'tests/test_main.py', 'type': 'blob'},
                {'path': '.github/workflows/ci.yml', 'type': 'blob'},
                {'path': 'Dockerfile', 'type': 'blob'},
                {'path': '.env.example', 'type': 'blob'},
            ],
        }
        result = analyze_structure({'language': 'Python', 'license_name': 'MIT'}, contents, tree)
        self.assertEqual(result['project_type'], 'Python')
        self.assertTrue(result['components']['tests']['present'])
        self.assertTrue(result['components']['ci_cd']['present'])
        self.assertTrue(result['components']['dockerfile']['present'])
        self.assertTrue(result['components']['env_example']['present'])
        # Python project should not be penalized for lacking package.json or pom.xml
        self.assertNotIn('package.json', result['missing_recommended_files'])
        self.assertNotIn('pom.xml or build.gradle', result['missing_recommended_files'])
        self.assertEqual(result['missing_recommended_files'], [])

    def test_javascript_project_detection(self):
        contents = {
            'available': True,
            'items': [
                {'name': 'src', 'path': 'src', 'type': 'dir'},
                {'name': 'package.json', 'path': 'package.json', 'type': 'file'},
                {'name': 'README.md', 'path': 'README.md', 'type': 'file'},
            ],
        }
        tree = {
            'available': True,
            'items': [
                {'path': 'src', 'type': 'tree'},
                {'path': 'src/index.js', 'type': 'blob'},
                {'path': 'src/app.test.js', 'type': 'blob'},
                {'path': 'package.json', 'type': 'blob'},
            ],
        }
        result = analyze_structure({'language': 'JavaScript'}, contents, tree)
        self.assertEqual(result['project_type'], 'JavaScript')
        self.assertTrue(result['components']['tests']['present'])
        self.assertIn('.gitignore', result['missing_recommended_files'])
        self.assertIn('LICENSE', result['missing_recommended_files'])
        self.assertNotIn('requirements.txt or pyproject.toml', result['missing_recommended_files'])

    def test_java_project_detection_and_missing_tests(self):
        contents = {
            'available': True,
            'items': [
                {'name': 'src', 'path': 'src', 'type': 'dir'},
                {'name': 'pom.xml', 'path': 'pom.xml', 'type': 'file'},
            ],
        }
        tree = {
            'available': True,
            'items': [
                {'path': 'src', 'type': 'tree'},
                {'path': 'src/main/java/App.java', 'type': 'blob'},
                {'path': 'pom.xml', 'type': 'blob'},
            ],
        }
        result = analyze_structure({'language': 'Java'}, contents, tree)
        self.assertEqual(result['project_type'], 'Java')
        self.assertFalse(result['components']['tests']['present'])
        self.assertIn('tests/ directory or test files', result['missing_recommended_files'])


class DependencyAnalyzerTests(TestCase):
    """Tests for Phase 3 multi-format dependency manifest parsing."""

    def test_parse_requirements_txt(self):
        raw = (
            '# Core web dependencies\n'
            'Django>=5.2,<6.0  # framework\n'
            '-r base.txt\n'
            'uvicorn[standard]==0.30.0; python_version >= "3.10"\n'
            'requests\\\n'
            '>=2.31\n'
            'pytest\n'
        )
        deps = parse_requirements_txt(raw)
        self.assertEqual(len(deps), 4)
        self.assertEqual(deps[0], {'name': 'Django', 'version': '>=5.2,<6.0', 'group': 'runtime', 'source_file': 'requirements.txt'})
        self.assertEqual(deps[1]['name'], 'uvicorn[standard]')
        self.assertEqual(deps[2], {'name': 'requests', 'version': '>=2.31', 'group': 'runtime', 'source_file': 'requirements.txt'})
        self.assertEqual(deps[3]['version'], 'Unspecified')

    def test_parse_package_json(self):
        raw = '{"dependencies": {"express": "^4.19.2"}, "devDependencies": {"jest": "^29.7.0"}}'
        deps = parse_package_json(raw)
        self.assertEqual(len(deps), 2)
        self.assertEqual(deps[0], {'name': 'express', 'version': '^4.19.2', 'group': 'runtime', 'source_file': 'package.json'})
        self.assertEqual(deps[1], {'name': 'jest', 'version': '^29.7.0', 'group': 'dev', 'source_file': 'package.json'})

    def test_parse_pyproject_toml_pep621_and_poetry(self):
        raw = (
            '[project]\n'
            'dependencies = ["fastapi>=0.110.0", "pydantic"]\n'
            '[project.optional-dependencies]\n'
            'dev = ["pytest>=8.0"]\n'
            '[tool.poetry.dependencies]\n'
            'python = "^3.12"\n'
            'httpx = "^0.27.0"\n'
        )
        deps = parse_pyproject_toml(raw)
        names = [d['name'] for d in deps]
        self.assertEqual(names, ['fastapi', 'pydantic', 'pytest', 'httpx'])
        self.assertEqual(deps[2]['group'], 'optional (dev)')

    def test_parse_pipfile_pom_and_gradle(self):
        pipfile_deps = parse_pipfile('[packages]\ndjango = ">=5.0"\n[dev-packages]\nblack = "*"\n')
        self.assertEqual(len(pipfile_deps), 2)

        pom = (
            '<project xmlns="http://maven.apache.org/POM/4.0.0">'
            '<dependencies><dependency><groupId>org.springframework.boot</groupId>'
            '<artifactId>spring-boot-starter-web</artifactId><version>3.3.0</version>'
            '</dependency></dependencies></project>'
        )
        pom_deps = parse_pom_xml(pom)
        self.assertEqual(pom_deps[0]['name'], 'org.springframework.boot:spring-boot-starter-web')
        self.assertEqual(pom_deps[0]['version'], '3.3.0')

        gradle_deps = parse_gradle_build(
            'dependencies {\n'
            '    implementation "com.google.guava:guava:33.2.1-jre"\n'
            '    testImplementation \'org.junit.jupiter:junit-jupiter:5.10.2\'\n'
            '}\n'
        )
        self.assertEqual(len(gradle_deps), 2)
        self.assertEqual(gradle_deps[1]['group'], 'test')

    def test_malformed_dependency_files_handled_gracefully(self):
        result = analyze_dependencies(
            [
                {'available': True, 'exists': True, 'path': 'package.json', 'content': '{bad json'},
                {'available': True, 'exists': True, 'path': 'pyproject.toml', 'content': '[broken toml'},
                {'available': True, 'exists': True, 'path': 'pom.xml', 'content': '<!DOCTYPE foo><project/>'},
            ]
        )
        self.assertEqual(result['total_count'], 0)
        self.assertEqual(len(result['parse_errors']), 3)
        self.assertTrue(any('malformed' in msg.lower() for msg in result['improvement_areas']))


class ActivityAnalyzerTests(TestCase):
    """Tests for Phase 3 activity analysis."""

    def test_valid_recent_commit_data(self):
        now = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
        metadata = {
            'created_at': now - timedelta(days=200),
            'updated_at': now - timedelta(days=1),
            'pushed_at': now - timedelta(days=2),
        }
        contributors = {'available': True, 'count': 5, 'has_more': False, 'items': []}
        commits = {
            'available': True,
            'count': 2,
            'items': [
                {'author_name': 'alice', 'date': now - timedelta(days=2), 'message': 'Fix bug'},
                {'author_name': 'bob', 'date': now - timedelta(days=10), 'message': 'Add tests'},
            ],
        }
        result = analyze_activity(metadata, contributors, commits, now=now)
        self.assertEqual(result['activity_level'], 'Recent Activity')
        self.assertEqual(result['latest_commit_age_days'], 2)
        self.assertEqual(result['recent_authors_count'], 2)
        self.assertIsNone(result['metadata_update_note'])

    def test_missing_commit_and_contributor_data_distinguished_from_zero(self):
        now = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
        metadata = {
            'created_at': now - timedelta(days=400),
            'updated_at': now - timedelta(days=3),
            'pushed_at': now - timedelta(days=150),
        }
        result = analyze_activity(
            metadata,
            {'available': False, 'count': None, 'items': []},
            {'available': False, 'count': None, 'items': [], 'note': 'Commit history unavailable.'},
            now=now,
        )
        self.assertEqual(result['activity_level'], 'Unavailable')
        self.assertIsNone(result['commits_sampled_count'])
        self.assertIsNone(result['contributors_count'])
        self.assertIsNotNone(result['metadata_update_note'])


class CentralAnalyzerIntegrationTests(TestCase):
    """End-to-end integration tests for analyze_repository with mocked HTTP responses."""

    def test_analyze_repository_combines_all_analyzers(self):
        readme_text = '# Sample App\n\n## Installation\npip install -r requirements.txt\n\n## Usage\npython app.py\n'
        reqs_text = 'Django>=5.2,<6.0\nrequests>=2.31\n'

        mock_session = MagicMock(spec=requests.Session)
        mock_session.get.side_effect = [
            _mock_response(
                200,
                {
                    'name': 'sample-app',
                    'full_name': 'octocat/sample-app',
                    'owner': {'login': 'octocat', 'type': 'User'},
                    'description': 'Demo Python app',
                    'language': 'Python',
                    'stargazers_count': 10,
                    'forks_count': 2,
                    'open_issues_count': 1,
                    'default_branch': 'main',
                    'visibility': 'public',
                    'html_url': 'https://github.com/octocat/sample-app',
                    'license': {'name': 'MIT License'},
                },
            ),
            _mock_response(
                200,
                [
                    {'name': 'tests', 'path': 'tests', 'type': 'dir', 'size': 0},
                    {'name': 'README.md', 'path': 'README.md', 'type': 'file', 'size': len(readme_text)},
                    {'name': 'requirements.txt', 'path': 'requirements.txt', 'type': 'file', 'size': len(reqs_text)},
                    {'name': '.gitignore', 'path': '.gitignore', 'type': 'file', 'size': 42},
                ],
            ),
            _mock_response(200, [{'login': 'octocat', 'contributions': 15}]),
            _mock_response(
                200,
                [
                    {
                        'sha': '1111111222222',
                        'commit': {'message': 'Initial commit', 'author': {'name': 'octocat', 'date': '2026-12-01T12:00:00Z'}},
                    }
                ],
            ),
            _mock_response(
                200,
                {
                    'tree': [
                        {'path': 'README.md', 'type': 'blob'},
                        {'path': 'requirements.txt', 'type': 'blob'},
                        {'path': '.gitignore', 'type': 'blob'},
                        {'path': 'tests', 'type': 'tree'},
                        {'path': 'tests/test_app.py', 'type': 'blob'},
                        {'path': '.github/workflows/test.yml', 'type': 'blob'},
                    ],
                    'truncated': False,
                },
            ),
            _mock_response(
                200,
                {
                    'name': 'README.md',
                    'path': 'README.md',
                    'size': len(readme_text),
                    'encoding': 'base64',
                    'content': base64.b64encode(readme_text.encode('utf-8')).decode('ascii'),
                },
            ),
            _mock_response(
                200,
                {
                    'type': 'file',
                    'name': 'requirements.txt',
                    'path': 'requirements.txt',
                    'size': len(reqs_text),
                    'encoding': 'base64',
                    'content': base64.b64encode(reqs_text.encode('utf-8')).decode('ascii'),
                },
            ),
        ]

        report = analyze_repository('https://github.com/octocat/sample-app', session=mock_session)
        self.assertEqual(report['structure']['project_type'], 'Python')
        self.assertTrue(report['readme']['sections']['installation']['present'])
        self.assertEqual(report['dependencies']['total_count'], 2)
        self.assertEqual(report['dependencies']['dependencies'][0]['name'], 'Django')
        self.assertTrue(report['activity']['commits_available'])
        self.assertEqual(report['warnings'], [])
        self.assertIn('health_score', report)
        self.assertEqual(report['health_score']['max_score'], 100)
        self.assertEqual(len(report['health_score']['categories']), 6)
        self.assertIn('recommendations', report)

    def test_partial_optional_failure_does_not_crash_report(self):
        mock_session = MagicMock(spec=requests.Session)
        mock_session.get.side_effect = [
            _mock_response(
                200,
                {
                    'name': 'partial-app',
                    'full_name': 'octocat/partial-app',
                    'owner': {'login': 'octocat', 'type': 'User'},
                    'language': 'Python',
                    'default_branch': 'main',
                    'visibility': 'public',
                },
            ),
            _mock_response(
                200,
                [{'name': 'requirements.txt', 'path': 'requirements.txt', 'type': 'file', 'size': 20}],
            ),
            _mock_response(200, []),
            _mock_response(200, []),
            # Tree fails with 500 -> graceful fallback to root contents
            _mock_response(500, {'message': 'Server Error'}),
            # README hits rate limit -> graceful warning instead of crashing whole report
            _mock_response(429, {'message': 'Too Many Requests'}),
            # Manifest fetch times out -> graceful warning
            requests.Timeout('Timed out'),
        ]

        report = analyze_repository('https://github.com/octocat/partial-app', session=mock_session)
        self.assertEqual(report['metadata']['full_name'], 'octocat/partial-app')
        self.assertEqual(report['structure']['project_type'], 'Python')
        self.assertFalse(report['readme']['available'])
        self.assertGreaterEqual(len(report['warnings']), 2)
        self.assertTrue(report['health_score']['has_missing_data'])


class HealthScoringTests(TestCase):
    """Tests for Phase 4 transparent 100-point health scoring engine."""

    def test_classification_boundaries(self):
        self.assertEqual(classify_health_score(100)['label'], 'Excellent')
        self.assertEqual(classify_health_score(80)['label'], 'Excellent')
        self.assertEqual(classify_health_score(79)['label'], 'Good')
        self.assertEqual(classify_health_score(60)['label'], 'Good')
        self.assertEqual(classify_health_score(59)['label'], 'Needs Improvement')
        self.assertEqual(classify_health_score(40)['label'], 'Needs Improvement')
        self.assertEqual(classify_health_score(39)['label'], 'Poor')
        self.assertEqual(classify_health_score(0)['label'], 'Poor')

    def test_well_maintained_python_repo_scores_excellent(self):
        analysis = {
            'metadata': {'description': 'Clean Python tool', 'license_name': 'MIT'},
            'readme': {
                'available': True,
                'exists': True,
                'file_name': 'README.md',
                'word_count': 300,
                'heading_count': 6,
                'is_empty': False,
                'is_binary': False,
                'too_large': False,
                'sections': {
                    'overview': {'present': True},
                    'installation': {'present': True},
                    'usage': {'present': True},
                    'features': {'present': True},
                    'technologies': {'present': True},
                    'contribution': {'present': True},
                    'license': {'present': True},
                },
            },
            'structure': {
                'available': True,
                'project_type': 'Python',
                'root_directories': ['src', 'tests'],
                'important_files_found': ['README.md', '.gitignore', 'LICENSE', 'pyproject.toml'],
                'components': {
                    'readme': {'present': True, 'paths': ['README.md']},
                    'gitignore': {'present': True, 'paths': ['.gitignore']},
                    'license': {'present': True, 'paths': ['LICENSE']},
                    'source_dirs': {'present': True, 'paths': ['src']},
                    'tests': {'present': True, 'paths': ['tests', 'tests/test_app.py']},
                    'ci_cd': {'present': True, 'paths': ['.github/workflows/ci.yml']},
                    'dependency_manifests': {'present': True, 'paths': ['pyproject.toml']},
                    'dockerfile': {'present': True, 'paths': ['Dockerfile']},
                    'env_example': {'present': True, 'paths': ['.env.example']},
                    'config_files': {'present': True, 'paths': ['ruff.toml']},
                },
            },
            'dependencies': {
                'parsed_files': ['pyproject.toml'],
                'parse_errors': [],
                'skipped_files': [],
                'dependencies': [
                    {'name': 'Django', 'version': '>=5.2', 'group': 'runtime'},
                    {'name': 'requests', 'version': '>=2.31', 'group': 'runtime'},
                ],
            },
            'activity': {
                'commits_available': True,
                'commits_sampled_count': 10,
                'latest_commit_age_days': 4,
                'contributors_available': True,
                'contributors_count': 5,
                'contributors_has_more': False,
            },
        }

        score = calculate_health_score(analysis)
        self.assertEqual(score['max_score'], 100)
        self.assertEqual(score['overall_score'], 100)
        self.assertEqual(score['classification'], 'Excellent')
        self.assertFalse(score['has_missing_data'])
        self.assertEqual(sum(c['score'] for c in score['categories']), score['overall_score'])

    def test_poor_repo_scores_low_with_clear_deductions(self):
        analysis = {
            'metadata': {'description': '', 'license_name': None},
            'readme': {'available': True, 'exists': False, 'sections': {}},
            'structure': {
                'available': True,
                'project_type': 'Python',
                'root_directories': [],
                'important_files_found': ['app.py'],
                'components': {
                    'readme': {'present': False, 'paths': []},
                    'gitignore': {'present': False, 'paths': []},
                    'license': {'present': False, 'paths': []},
                    'source_dirs': {'present': False, 'paths': []},
                    'tests': {'present': False, 'paths': []},
                    'ci_cd': {'present': False, 'paths': []},
                    'dependency_manifests': {'present': False, 'paths': []},
                    'dockerfile': {'present': False, 'paths': []},
                    'env_example': {'present': False, 'paths': []},
                    'config_files': {'present': False, 'paths': []},
                },
            },
            'dependencies': {'parsed_files': [], 'parse_errors': [], 'skipped_files': [], 'dependencies': []},
            'activity': {
                'commits_available': True,
                'commits_sampled_count': 1,
                'latest_commit_age_days': 500,
                'contributors_available': True,
                'contributors_count': 1,
            },
        }
        score = calculate_health_score(analysis)
        self.assertLess(score['overall_score'], 40)
        self.assertEqual(score['classification'], 'Poor')
        self.assertTrue(any(cat['deducted_reasons'] for cat in score['categories']))

    def test_html_css_static_site_not_penalized_for_manifests_or_unit_tests(self):
        analysis = {
            'metadata': {'description': 'Portfolio site', 'license_name': 'MIT'},
            'readme': {
                'available': True,
                'exists': True,
                'file_name': 'README.md',
                'word_count': 160,
                'heading_count': 4,
                'sections': {
                    'overview': {'present': True},
                    'installation': {'present': True},
                    'usage': {'present': True},
                    'features': {'present': True},
                    'technologies': {'present': True},
                    'contribution': {'present': True},
                    'license': {'present': True},
                },
            },
            'structure': {
                'available': True,
                'project_type': 'HTML/CSS',
                'root_directories': ['assets', 'css'],
                'important_files_found': ['README.md', '.gitignore', 'LICENSE'],
                'components': {
                    'readme': {'present': True, 'paths': ['README.md']},
                    'gitignore': {'present': True, 'paths': ['.gitignore']},
                    'license': {'present': True, 'paths': ['LICENSE']},
                    'source_dirs': {'present': False, 'paths': []},
                    'tests': {'present': False, 'paths': []},
                    'ci_cd': {'present': False, 'paths': []},
                    'dependency_manifests': {'present': False, 'paths': []},
                    'dockerfile': {'present': False, 'paths': []},
                    'env_example': {'present': False, 'paths': []},
                    'config_files': {'present': False, 'paths': []},
                },
            },
            'dependencies': {'parsed_files': [], 'parse_errors': [], 'skipped_files': [], 'dependencies': []},
            'activity': {
                'commits_available': True,
                'commits_sampled_count': 6,
                'latest_commit_age_days': 10,
                'contributors_available': True,
                'contributors_count': 2,
            },
        }
        score = calculate_health_score(analysis)
        dep_cat = next(c for c in score['categories'] if c['key'] == 'dependency_management')
        dev_cat = next(c for c in score['categories'] if c['key'] == 'development_practices')
        self.assertEqual(dep_cat['score'], 15)
        self.assertIsNotNone(dep_cat['applicable_note'])
        self.assertGreaterEqual(dev_cat['score'], 12)
        self.assertIsNotNone(dev_cat['applicable_note'])

    def test_unavailable_data_handled_fairly_and_reported_separately(self):
        analysis = {
            'metadata': {'description': 'Test', 'license_name': None},
            'readme': {'available': False, 'exists': False, 'note': 'Rate limited on README'},
            'structure': {'available': False, 'components': {}},
            'dependencies': {'parsed_files': [], 'parse_errors': [], 'skipped_files': [], 'dependencies': []},
            'activity': {
                'commits_available': False,
                'contributors_available': False,
                'activity_summary': 'Commit API unavailable',
            },
        }
        score = calculate_health_score(analysis)
        self.assertGreater(score['overall_score'], 0)
        self.assertTrue(score['has_missing_data'])
        self.assertGreaterEqual(len(score['missing_data_items']), 3)


class RecommendationEngineTests(TestCase):
    """Tests for Phase 4 practical recommendation generation."""

    def test_generates_prioritized_recommendations_for_detected_gaps(self):
        analysis = {
            'metadata': {'description': '', 'license_name': None},
            'readme': {'available': True, 'exists': False, 'sections': {}},
            'structure': {
                'available': True,
                'project_type': 'Python',
                'components': {
                    'gitignore': {'present': False},
                    'license': {'present': False},
                    'dependency_manifests': {'present': False},
                    'tests': {'present': False},
                    'ci_cd': {'present': False},
                    'config_files': {'present': False},
                    'env_example': {'present': False},
                },
            },
            'dependencies': {
                'parse_errors': [{'file': 'requirements.txt', 'error': 'Invalid syntax'}],
                'dependencies': [],
            },
            'activity': {
                'commits_available': True,
                'latest_commit_age_days': 420,
            },
        }
        recs = generate_recommendations(analysis)
        keys = [r['key'] for r in recs]
        self.assertIn('missing_readme', keys)
        self.assertIn('missing_gitignore', keys)
        self.assertIn('missing_dependency_manifest', keys)
        self.assertIn('missing_tests', keys)
        self.assertIn('missing_license', keys)
        self.assertIn('malformed_manifest', keys)
        self.assertIn('stale_commit_activity', keys)
        # Verify High priority comes before Medium and Low
        priorities = [r['priority'] for r in recs]
        order = {'High': 0, 'Medium': 1, 'Low': 2}
        self.assertEqual(priorities, sorted(priorities, key=lambda p: order[p]))
        self.assertTrue(all(r['why_it_matters'] for r in recs))

    def test_static_html_css_does_not_get_false_manifest_or_test_recommendations(self):
        analysis = {
            'metadata': {'description': 'Static site', 'license_name': 'MIT'},
            'readme': {
                'available': True,
                'exists': True,
                'word_count': 120,
                'sections': {
                    'installation': {'present': True},
                    'usage': {'present': True},
                    'contribution': {'present': True},
                },
            },
            'structure': {
                'available': True,
                'project_type': 'HTML/CSS',
                'components': {
                    'gitignore': {'present': True},
                    'license': {'present': True},
                    'dependency_manifests': {'present': False},
                    'tests': {'present': False},
                    'ci_cd': {'present': False},
                    'config_files': {'present': True},
                    'env_example': {'present': False},
                },
            },
            'dependencies': {'parse_errors': [], 'dependencies': []},
            'activity': {'commits_available': True, 'latest_commit_age_days': 15},
        }
        recs = generate_recommendations(analysis)
        keys = [r['key'] for r in recs]
        self.assertNotIn('missing_dependency_manifest', keys)
        self.assertNotIn('missing_tests', keys)
        self.assertNotIn('missing_ci', keys)


class AnalysisHistoryTests(TestCase):
    """Tests for Phase 5 SQLite analysis history persistence, deduplication, and deletion."""

    def _sample_report(self, *, owner='django', repo='django', score=91, classification='Excellent'):
        now = datetime(2026, 12, 5, 1, 0, tzinfo=timezone.utc)
        return {
            'submitted_url': f'https://github.com/{owner}/{repo}',
            'owner_name': owner,
            'repo_name': repo,
            'metadata': {
                'name': repo,
                'full_name': f'{owner}/{repo}',
                'owner': {'login': owner, 'type': 'Organization'},
                'description': 'Web framework',
                'language': 'Python',
                'stars': 80000,
                'forks': 31000,
                'open_issues': 250,
                'created_at': now - timedelta(days=3650),
                'updated_at': now - timedelta(days=1),
                'pushed_at': now - timedelta(days=1),
                'default_branch': 'main',
                'visibility': 'public',
                'html_url': f'https://github.com/{owner}/{repo}',
                'license_name': 'BSD 3-Clause',
                'topics': ['python'],
            },
            'contents': {'available': True, 'items': [], 'dir_count': 0, 'file_count': 0},
            'contributors': {'available': True, 'items': [], 'count': 30, 'has_more': True},
            'commits': {
                'available': True,
                'items': [
                    {
                        'sha': 'abcdef123456',
                        'short_sha': 'abcdef1',
                        'message': 'Fix query planner',
                        'author_name': 'dev',
                        'date': now - timedelta(days=1),
                    }
                ],
                'count': 1,
            },
            'tree': {'available': True, 'items': [{'path': 'README.rst', 'type': 'blob'}], 'truncated': False},
            'readme': {
                'available': True,
                'exists': True,
                'file_name': 'README.rst',
                'file_size_bytes': 1024,
                'word_count': 200,
                'heading_count': 5,
                'sections': {},
                'sections_detected_count': 5,
                'sections_total': 7,
                'coverage_percent': 71,
            },
            'structure': {
                'available': True,
                'project_type': 'Python',
                'detected_stacks': ['Python'],
                'root_directories': ['django', 'tests'],
                'important_files_found': ['README.rst'],
                'missing_recommended_files': [],
                'components': {},
            },
            'dependencies': {
                'available': True,
                'parsed_files': ['pyproject.toml'],
                'parse_errors': [],
                'dependencies': [],
                'total_count': 0,
                'note': 'Inventory only.',
            },
            'activity': {
                'available': True,
                'activity_level': 'Recent Activity',
                'activity_badge': 'success',
                'activity_summary': 'Active recently.',
                'latest_commit_age_days': 1,
                'recent_authors_count': 1,
                'days_since_pushed': 1,
                'created_at': now - timedelta(days=3650),
                'updated_at': now - timedelta(days=1),
                'pushed_at': now - timedelta(days=1),
                'oldest_sampled_commit_date': now - timedelta(days=2),
                'latest_commit': {'date': now - timedelta(days=1)},
            },
            'positive_findings': ['README file present.'],
            'improvement_areas': [],
            'warnings': [],
            'health_score': {
                'overall_score': score,
                'max_score': 100,
                'classification': classification,
                'badge_class': 'success' if score >= 80 else 'primary',
                'ring_color': '#16a34a',
                'classification_summary': 'Strong engineering signals.',
                'categories': [],
                'missing_data_items': [],
                'has_missing_data': False,
                'disclaimer': 'Observable signals only.',
            },
            'recommendations': [],
        }

    def test_serialization_roundtrip_restores_datetimes_and_trims_tree(self):
        report = self._sample_report()
        stored = serialize_report_for_storage(report)
        self.assertEqual(stored['tree']['items'], [])
        self.assertIsInstance(stored['metadata']['created_at'], str)

        restored = deserialize_report_from_storage(stored)
        self.assertIsInstance(restored['metadata']['created_at'], datetime)
        self.assertIsInstance(restored['commits']['items'][0]['date'], datetime)
        self.assertIsInstance(restored['activity']['latest_commit']['date'], datetime)

    def test_save_from_report_prevents_duplicate_records(self):
        first = RepositoryAnalysis.save_from_report(
            self._sample_report(owner='django', repo='django', score=85, classification='Excellent')
        )
        second = RepositoryAnalysis.save_from_report(
            self._sample_report(owner='Django', repo='Django', score=91, classification='Excellent')
        )
        self.assertEqual(RepositoryAnalysis.objects.count(), 1)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(second.health_score, 91)

    def test_history_list_search_detail_and_delete_flow(self):
        # Empty state
        empty_resp = self.client.get(reverse('analyzer:history'))
        self.assertEqual(empty_resp.status_code, 200)
        self.assertContains(empty_resp, 'No repository analyses saved yet')

        django_rec = RepositoryAnalysis.save_from_report(
            self._sample_report(owner='django', repo='django', score=91, classification='Excellent')
        )
        flask_rec = RepositoryAnalysis.save_from_report(
            self._sample_report(owner='pallets', repo='flask', score=84, classification='Excellent')
        )

        # History list displays both
        list_resp = self.client.get(reverse('analyzer:history'))
        self.assertEqual(list_resp.status_code, 200)
        self.assertContains(list_resp, 'django/django')
        self.assertContains(list_resp, 'pallets/flask')

        # Search filter
        filter_resp = self.client.get(reverse('analyzer:history'), {'q': 'pallets'})
        self.assertContains(filter_resp, 'pallets/flask')
        self.assertNotContains(filter_resp, 'django/django')

        # Revisit report detail from history
        detail_resp = self.client.get(reverse('analyzer:report_detail', args=[django_rec.pk]))
        self.assertEqual(detail_resp.status_code, 200)
        self.assertTemplateUsed(detail_resp, 'report.html')
        self.assertContains(detail_resp, 'django/django')
        self.assertContains(detail_resp, 'Recent Analysis History')
        self.assertContains(detail_resp, 'pallets/flask')

        # Confirmation page (GET)
        confirm_resp = self.client.get(reverse('analyzer:delete_history', args=[flask_rec.pk]))
        self.assertEqual(confirm_resp.status_code, 200)
        self.assertTemplateUsed(confirm_resp, 'confirm_delete.html')
        self.assertContains(confirm_resp, 'pallets/flask')

        # Delete (POST)
        delete_resp = self.client.post(reverse('analyzer:delete_history', args=[flask_rec.pk]), follow=True)
        self.assertEqual(delete_resp.status_code, 200)
        self.assertTemplateUsed(delete_resp, 'history.html')
        self.assertEqual(RepositoryAnalysis.objects.count(), 1)
        self.assertContains(delete_resp, 'Removed pallets/flask from analysis history.')

        # Deleted report detail returns 404
        missing_resp = self.client.get(reverse('analyzer:report_detail', args=[flask_rec.pk]))
        self.assertEqual(missing_resp.status_code, 404)

    def test_csrf_protection_enforced_on_post_routes(self):
        record = RepositoryAnalysis.save_from_report(self._sample_report())
        csrf_client = Client(enforce_csrf_checks=True)
        home_post = csrf_client.post(reverse('analyzer:home'), {'repo_url': 'https://github.com/django/django'})
        del_post = csrf_client.post(reverse('analyzer:delete_history', args=[record.pk]))
        self.assertEqual(home_post.status_code, 403)
        self.assertEqual(del_post.status_code, 403)

"""Technology-aware project structure analyzer for RepoSentry."""

from __future__ import annotations

import posixpath
import re
from typing import Any

DEPENDENCY_FILENAMES = (
    'requirements.txt',
    'pyproject.toml',
    'Pipfile',
    'package.json',
    'pom.xml',
    'build.gradle',
    'build.gradle.kts',
)

TEST_DIR_NAMES = frozenset({'test', 'tests', '__tests__', 'spec', 'specs'})
SOURCE_DIR_NAMES = frozenset({'src', 'app', 'lib', 'pkg', 'packages', 'core', 'server', 'client'})
CI_CONFIG_FILES = frozenset({
    '.gitlab-ci.yml',
    '.travis.yml',
    'jenkinsfile',
    'azure-pipelines.yml',
    '.circleci/config.yml',
})
ENV_EXAMPLE_FILES = frozenset({'.env.example', '.env.sample', '.env.template'})
DOCKER_FILES = frozenset({
    'dockerfile',
    'docker-compose.yml',
    'docker-compose.yaml',
    'compose.yml',
    'compose.yaml',
})
GENERAL_CONFIG_FILENAMES = frozenset({
    '.editorconfig',
    '.flake8',
    '.pylintrc',
    'ruff.toml',
    '.ruff.toml',
    'mypy.ini',
    'pytest.ini',
    'tox.ini',
    'setup.cfg',
    '.eslintrc',
    '.eslintrc.js',
    '.eslintrc.cjs',
    '.eslintrc.json',
    '.prettierrc',
    '.prettierrc.json',
    'tsconfig.json',
    'vite.config.js',
    'vite.config.ts',
    'webpack.config.js',
    'checkstyle.xml',
    '.clang-format',
    'cmakelists.txt',
    'makefile',
    'meson.build',
})

PYTHON_TEST_FILE_RE = re.compile(r'^(test_.+|.+_test)\.py$', re.IGNORECASE)
JS_TEST_FILE_RE = re.compile(r'^.+\.(test|spec)\.(js|jsx|ts|tsx|mjs|cjs)$', re.IGNORECASE)
JAVA_TEST_FILE_RE = re.compile(r'^.+Tests?\.java$')
CPP_TEST_FILE_RE = re.compile(r'^(.+_test|test_.+)\.(c|cc|cpp|cxx)$', re.IGNORECASE)


def _collect_entries(contents_data: dict[str, Any], tree_data: dict[str, Any] | None) -> tuple[list[dict[str, str]], list[str]]:
    """Merge tree and root contents without duplicating paths."""
    by_path: dict[str, str] = {}
    root_dirs: list[str] = []

    if tree_data and tree_data.get('available'):
        for item in tree_data.get('items', []):
            path = item.get('path', '')
            if not path:
                continue
            item_type = 'dir' if item.get('type') == 'tree' else 'file'
            by_path[path] = item_type

    if contents_data and contents_data.get('available'):
        for item in contents_data.get('items', []):
            path = item.get('path') or item.get('name', '')
            if not path:
                continue
            item_type = 'dir' if item.get('type') == 'dir' else 'file'
            by_path.setdefault(path, item_type)
            if item_type == 'dir' and '/' not in path:
                root_dirs.append(item.get('name') or path)

    if not root_dirs:
        root_dirs = sorted(
            {path for path, typ in by_path.items() if typ == 'dir' and '/' not in path},
            key=str.lower,
        )

    entries = [{'path': p, 'type': t} for p, t in sorted(by_path.items(), key=lambda kv: kv[0].lower())]
    return entries, sorted(set(root_dirs), key=str.lower)


def _detect_project_type(
    entries: list[dict[str, str]],
    primary_language: str | None,
) -> tuple[str, list[str]]:
    """Determine project category using files first, supported by GitHub primary language."""
    file_paths = [e['path'] for e in entries if e['type'] == 'file']
    basenames = {posixpath.basename(p).lower(): p for p in file_paths}
    lower_paths = [p.lower() for p in file_paths]

    stack_scores: dict[str, int] = {
        'Python': 0,
        'JavaScript': 0,
        'Java': 0,
        'HTML/CSS': 0,
        'C/C++': 0,
    }

    # Manifest signals (strongest evidence)
    if any(name in basenames for name in ('requirements.txt', 'pyproject.toml', 'pipfile', 'setup.py', 'setup.cfg', 'manage.py')):
        stack_scores['Python'] += 4
    if 'package.json' in basenames or 'tsconfig.json' in basenames:
        stack_scores['JavaScript'] += 4
    if any(name in basenames for name in ('pom.xml', 'build.gradle', 'build.gradle.kts', 'settings.gradle', 'gradlew')):
        stack_scores['Java'] += 4
    if any(name in basenames for name in ('cmakelists.txt', 'meson.build')):
        stack_scores['C/C++'] += 4
    if 'makefile' in basenames and any(p.endswith(('.c', '.cpp', '.cc', '.h', '.hpp')) for p in lower_paths):
        stack_scores['C/C++'] += 3

    # Source extension signals
    if any(p.endswith('.py') for p in lower_paths):
        stack_scores['Python'] += 2
    if any(p.endswith(('.js', '.jsx', '.ts', '.tsx', '.mjs')) for p in lower_paths):
        stack_scores['JavaScript'] += 2
    if any(p.endswith('.java') for p in lower_paths):
        stack_scores['Java'] += 2
    if any(p.endswith(('.c', '.cpp', '.cc', '.cxx', '.h', '.hpp')) for p in lower_paths):
        stack_scores['C/C++'] += 2
    if any(p.endswith(('.html', '.htm')) for p in lower_paths) and any(p.endswith(('.css', '.scss', '.sass')) for p in lower_paths):
        stack_scores['HTML/CSS'] += 2
    elif 'index.html' in basenames:
        stack_scores['HTML/CSS'] += 2

    # Primary language tie-breaker / signal when root-only tree has few files
    lang_map = {
        'python': 'Python',
        'javascript': 'JavaScript',
        'typescript': 'JavaScript',
        'java': 'Java',
        'html': 'HTML/CSS',
        'css': 'HTML/CSS',
        'scss': 'HTML/CSS',
        'c': 'C/C++',
        'c++': 'C/C++',
    }
    mapped_lang = lang_map.get((primary_language or '').strip().lower())
    if mapped_lang:
        stack_scores[mapped_lang] += 2

    strong_stacks = [stack for stack, score in stack_scores.items() if score >= 4]
    detected_stacks = [
        stack
        for stack, score in sorted(stack_scores.items(), key=lambda kv: (-kv[1], kv[0]))
        if score >= 2
    ]

    if len(strong_stacks) >= 2:
        return 'Mixed', strong_stacks
    if len(strong_stacks) == 1:
        return strong_stacks[0], detected_stacks
    if detected_stacks:
        # Avoid classifying Python/JS projects with a templates/*.html folder as HTML/CSS if primary_language isn't HTML/CSS
        return detected_stacks[0], detected_stacks
    return 'Other', []


def analyze_structure(
    metadata: dict[str, Any],
    contents_data: dict[str, Any],
    tree_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Inspect repository tree and root contents with technology-aware rules."""
    entries, root_dirs = _collect_entries(contents_data, tree_data)
    if not entries:
        return {
            'available': False,
            'project_type': 'Other',
            'detected_stacks': [],
            'root_directories': [],
            'important_files_found': [],
            'missing_recommended_files': [],
            'dependency_manifest_paths': [],
            'components': {},
            'positive_findings': [],
            'improvement_areas': [],
            'note': 'Repository structure could not be inspected.',
        }

    project_type, detected_stacks = _detect_project_type(entries, metadata.get('language'))

    file_entries = [e['path'] for e in entries if e['type'] == 'file']
    dir_entries = [e['path'] for e in entries if e['type'] == 'dir']

    readme_files = [p for p in file_entries if posixpath.basename(p).lower().startswith('readme')]
    gitignore_files = [p for p in file_entries if posixpath.basename(p).lower() == '.gitignore']
    license_files = [
        p
        for p in file_entries
        if posixpath.basename(p).lower().startswith(('license', 'licence', 'copying'))
    ]
    has_license = bool(license_files) or bool(metadata.get('license_name'))

    test_dirs = [
        d
        for d in dir_entries
        if posixpath.basename(d).lower() in TEST_DIR_NAMES or d.lower() == 'src/test'
    ]
    test_files = [
        p
        for p in file_entries
        if (
            PYTHON_TEST_FILE_RE.match(posixpath.basename(p))
            or JS_TEST_FILE_RE.match(posixpath.basename(p))
            or JAVA_TEST_FILE_RE.match(posixpath.basename(p))
            or CPP_TEST_FILE_RE.match(posixpath.basename(p))
        )
    ]

    source_dirs = [
        d
        for d in root_dirs
        if d.lower() in SOURCE_DIR_NAMES
    ]
    if not source_dirs:
        # Recognize Python packages at root (dirs containing __init__.py) or Java src/main
        pkg_roots = {
            p.split('/', 1)[0]
            for p in file_entries
            if p.endswith('/__init__.py') and p.count('/') == 1
        }
        if pkg_roots:
            source_dirs = sorted(pkg_roots, key=str.lower)

    ci_files = [
        p
        for p in file_entries
        if (
            (p.lower().startswith('.github/workflows/') and p.lower().endswith(('.yml', '.yaml')))
            or p.lower() in CI_CONFIG_FILES
            or posixpath.basename(p).lower() in {'.gitlab-ci.yml', '.travis.yml', 'jenkinsfile'}
        )
    ]

    docker_files = [
        p
        for p in file_entries
        if posixpath.basename(p).lower() in DOCKER_FILES
        or posixpath.basename(p).lower().startswith('dockerfile.')
    ]
    env_example_files = [
        p for p in file_entries if posixpath.basename(p).lower() in ENV_EXAMPLE_FILES
    ]
    config_files = [
        p
        for p in file_entries
        if posixpath.basename(p).lower() in GENERAL_CONFIG_FILENAMES
    ]

    manifest_targets_lower = {name.lower(): name for name in DEPENDENCY_FILENAMES}
    dependency_manifests = [
        p
        for p in file_entries
        if posixpath.basename(p).lower() in manifest_targets_lower
    ]
    # Prioritize root-level manifests first, then shallower paths
    dependency_manifests.sort(key=lambda p: (p.count('/'), p.lower()))

    important_files_found: list[str] = []
    for group in (
        readme_files[:2],
        gitignore_files[:1],
        license_files[:1],
        dependency_manifests[:4],
        ci_files[:2],
        docker_files[:2],
        env_example_files[:1],
        config_files[:4],
    ):
        for path in group:
            if path not in important_files_found:
                important_files_found.append(path)

    components = {
        'readme': {'label': 'README', 'present': bool(readme_files), 'paths': readme_files[:2]},
        'gitignore': {'label': '.gitignore', 'present': bool(gitignore_files), 'paths': gitignore_files[:2]},
        'license': {'label': 'LICENSE', 'present': has_license, 'paths': license_files[:2]},
        'source_dirs': {'label': 'Source Directories', 'present': bool(source_dirs), 'paths': source_dirs[:4]},
        'tests': {
            'label': 'Tests (Directory / Files)',
            'present': bool(test_dirs or test_files),
            'paths': (test_dirs + test_files)[:4],
        },
        'ci_cd': {'label': 'CI/CD Workflows', 'present': bool(ci_files), 'paths': ci_files[:3]},
        'dependency_manifests': {
            'label': 'Dependency Manifests',
            'present': bool(dependency_manifests),
            'paths': dependency_manifests[:4],
        },
        'dockerfile': {'label': 'Docker Config', 'present': bool(docker_files), 'paths': docker_files[:2]},
        'env_example': {'label': 'Env Example', 'present': bool(env_example_files), 'paths': env_example_files[:2]},
        'config_files': {'label': 'Config / Linter Files', 'present': bool(config_files), 'paths': config_files[:4]},
    }

    missing_recommended_files: list[str] = []
    positive_findings: list[str] = []
    improvement_areas: list[str] = []

    positive_findings.append(f'Detected project type: {project_type}.')

    if gitignore_files:
        positive_findings.append('Version control ignore file (.gitignore) is present.')
    else:
        missing_recommended_files.append('.gitignore')
        improvement_areas.append('Missing .gitignore file to exclude build artifacts and local environment files.')

    if has_license:
        positive_findings.append('Repository license is configured.')
    else:
        missing_recommended_files.append('LICENSE')
        improvement_areas.append('Missing LICENSE file to clarify usage and contribution permissions.')

    # Technology-aware dependency & testing checks
    active_stacks = set(detected_stacks) if project_type == 'Mixed' else {project_type}

    if 'Python' in active_stacks:
        has_py_manifest = any(
            posixpath.basename(p).lower() in {'requirements.txt', 'pyproject.toml', 'pipfile', 'setup.py'}
            for p in file_entries
        )
        if has_py_manifest:
            positive_findings.append('Python dependency/packaging manifest detected.')
        else:
            missing_recommended_files.append('requirements.txt or pyproject.toml')
            improvement_areas.append('Python project has no requirements.txt, pyproject.toml, or Pipfile.')

    if 'JavaScript' in active_stacks:
        has_pkg_json = any(posixpath.basename(p).lower() == 'package.json' for p in file_entries)
        if has_pkg_json:
            positive_findings.append('JavaScript package.json manifest detected.')
        else:
            missing_recommended_files.append('package.json')
            improvement_areas.append('JavaScript project is missing a package.json manifest.')

    if 'Java' in active_stacks:
        has_java_build = any(
            posixpath.basename(p).lower() in {'pom.xml', 'build.gradle', 'build.gradle.kts'}
            for p in file_entries
        )
        if has_java_build:
            positive_findings.append('Java build configuration (Maven/Gradle) detected.')
        else:
            missing_recommended_files.append('pom.xml or build.gradle')
            improvement_areas.append('Java project is missing a pom.xml or build.gradle build file.')

    if 'C/C++' in active_stacks:
        has_cpp_build = any(
            posixpath.basename(p).lower() in {'cmakelists.txt', 'makefile', 'meson.build'}
            for p in file_entries
        )
        if has_cpp_build:
            positive_findings.append('C/C++ build configuration detected.')
        else:
            missing_recommended_files.append('CMakeLists.txt or Makefile')
            improvement_areas.append('C/C++ project has no CMakeLists.txt, Makefile, or meson.build.')

    # Testing check (appropriate for code projects; optional for pure static HTML/CSS)
    if test_dirs or test_files:
        positive_findings.append(
            f'Automated test artifacts detected ({len(test_dirs)} test dirs, {len(test_files)} test files sampled).'
        )
    elif project_type != 'HTML/CSS':
        missing_recommended_files.append('tests/ directory or test files')
        improvement_areas.append('No dedicated tests directory or test files were detected.')

    if ci_files:
        positive_findings.append('CI/CD workflow configuration detected.')
    elif project_type != 'HTML/CSS':
        missing_recommended_files.append('.github/workflows/*.yml')
        improvement_areas.append('No CI/CD workflow configuration (such as GitHub Actions) was detected.')

    return {
        'available': True,
        'project_type': project_type,
        'detected_stacks': detected_stacks,
        'root_directories': root_dirs,
        'important_files_found': important_files_found,
        'missing_recommended_files': missing_recommended_files,
        'dependency_manifest_paths': dependency_manifests,
        'components': components,
        'positive_findings': positive_findings,
        'improvement_areas': improvement_areas,
        'note': tree_data.get('note') if tree_data else None,
    }

"""Multi-ecosystem dependency manifest parser for RepoSentry."""

from __future__ import annotations

import json
import posixpath
import re
import tomllib
import xml.etree.ElementTree as ET
from typing import Any

PEP508_SPLIT_RE = re.compile(r'^\s*([A-Za-z0-9_.\-]+(?:\[[A-Za-z0-9_.,\-\s]+\])?)\s*(.*)$')
GRADLE_STRING_DEP_RE = re.compile(
    r"""^[ \t]*(implementation|api|compileOnly|runtimeOnly|testImplementation|testRuntimeOnly|testCompileOnly|annotationProcessor|compile)[ \t]*\(?[ \t]*(['"])([^'"\n]+)\2[ \t]*\)?""",
    re.MULTILINE,
)


def _clean_requirement_spec(raw_line: str) -> tuple[str, str] | None:
    """Parse a single PEP 508 / requirements.txt dependency line into (name, version_spec)."""
    line = raw_line.split(';', 1)[0].strip()
    if not line:
        return None

    if ' @ ' in line:
        name_part, url_part = line.split(' @ ', 1)
        name = name_part.strip()
        return (name, f'@ {url_part.strip()}') if name else None

    match = PEP508_SPLIT_RE.match(line)
    if not match:
        return None

    name = match.group(1).strip()
    version_spec = match.group(2).strip()
    return name, (version_spec if version_spec else 'Unspecified')


def parse_requirements_txt(content: str, source_file: str = 'requirements.txt') -> list[dict[str, str]]:
    """Parse Python requirements.txt content safely without executing anything."""
    dependencies: list[dict[str, str]] = []
    # Join backslash line continuations
    normalized_lines: list[str] = []
    buffer = ''
    for raw_line in content.splitlines():
        stripped = raw_line.strip()
        if stripped.endswith('\\'):
            buffer += stripped[:-1].strip() + ' '
        else:
            buffer += stripped
            normalized_lines.append(buffer.strip())
            buffer = ''
    if buffer.strip():
        normalized_lines.append(buffer.strip())

    for line in normalized_lines:
        # Remove inline comments preceded by whitespace or leading comments
        if not line or line.startswith('#'):
            continue
        line = re.sub(r'\s+#.*$', '', line).strip()
        if not line:
            continue
        if line.startswith(('-', '--')):
            # Skip pip flags such as -r, -c, --index-url, --hash, -e
            continue

        parsed = _clean_requirement_spec(line)
        if parsed:
            name, version = parsed
            dependencies.append(
                {
                    'name': name,
                    'version': version,
                    'group': 'runtime',
                    'source_file': source_file,
                }
            )

    return dependencies


def _format_toml_dep_spec(spec: Any) -> str:
    """Normalize a Poetry/Pipfile TOML dependency specification into a readable string."""
    if isinstance(spec, str):
        return spec.strip() or 'Unspecified'
    if isinstance(spec, dict):
        if 'version' in spec and isinstance(spec['version'], str):
            return spec['version'].strip() or 'Unspecified'
        if 'git' in spec:
            return f"git ({spec['git']})"
        if 'path' in spec:
            return f"path ({spec['path']})"
        return 'Unspecified'
    if isinstance(spec, list) and spec:
        return _format_toml_dep_spec(spec[0])
    return 'Unspecified'


def parse_pyproject_toml(content: str, source_file: str = 'pyproject.toml') -> list[dict[str, str]]:
    """Parse PEP 621 and Poetry dependencies from pyproject.toml using tomllib."""
    data = tomllib.loads(content)
    if not isinstance(data, dict):
        raise ValueError('pyproject.toml root must be a TOML table.')

    dependencies: list[dict[str, str]] = []

    # PEP 621 [project]
    project = data.get('project')
    if isinstance(project, dict):
        proj_deps = project.get('dependencies')
        if isinstance(proj_deps, list):
            for entry in proj_deps:
                if isinstance(entry, str):
                    parsed = _clean_requirement_spec(entry)
                    if parsed:
                        dependencies.append(
                            {
                                'name': parsed[0],
                                'version': parsed[1],
                                'group': 'runtime',
                                'source_file': source_file,
                            }
                        )

        opt_deps = project.get('optional-dependencies')
        if isinstance(opt_deps, dict):
            for group_name, entries in opt_deps.items():
                if not isinstance(entries, list):
                    continue
                for entry in entries:
                    if isinstance(entry, str):
                        parsed = _clean_requirement_spec(entry)
                        if parsed:
                            dependencies.append(
                                {
                                    'name': parsed[0],
                                    'version': parsed[1],
                                    'group': f'optional ({group_name})',
                                    'source_file': source_file,
                                }
                            )

    # Poetry [tool.poetry]
    tool = data.get('tool')
    poetry = tool.get('poetry') if isinstance(tool, dict) else None
    if isinstance(poetry, dict):
        poetry_deps = poetry.get('dependencies')
        if isinstance(poetry_deps, dict):
            for name, spec in poetry_deps.items():
                if str(name).lower() == 'python':
                    continue
                dependencies.append(
                    {
                        'name': str(name),
                        'version': _format_toml_dep_spec(spec),
                        'group': 'runtime',
                        'source_file': source_file,
                    }
                )

        poetry_dev = poetry.get('dev-dependencies')
        if isinstance(poetry_dev, dict):
            for name, spec in poetry_dev.items():
                dependencies.append(
                    {
                        'name': str(name),
                        'version': _format_toml_dep_spec(spec),
                        'group': 'dev',
                        'source_file': source_file,
                    }
                )

        groups = poetry.get('group')
        if isinstance(groups, dict):
            for group_name, group_cfg in groups.items():
                if not isinstance(group_cfg, dict):
                    continue
                grp_deps = group_cfg.get('dependencies')
                if isinstance(grp_deps, dict):
                    for name, spec in grp_deps.items():
                        dependencies.append(
                            {
                                'name': str(name),
                                'version': _format_toml_dep_spec(spec),
                                'group': str(group_name),
                                'source_file': source_file,
                            }
                        )

    return dependencies


def parse_pipfile(content: str, source_file: str = 'Pipfile') -> list[dict[str, str]]:
    """Parse [packages] and [dev-packages] from a Pipfile."""
    data = tomllib.loads(content)
    if not isinstance(data, dict):
        raise ValueError('Pipfile root must be a TOML table.')

    dependencies: list[dict[str, str]] = []
    for section, group in (('packages', 'runtime'), ('dev-packages', 'dev')):
        pkgs = data.get(section)
        if isinstance(pkgs, dict):
            for name, spec in pkgs.items():
                dependencies.append(
                    {
                        'name': str(name),
                        'version': _format_toml_dep_spec(spec),
                        'group': group,
                        'source_file': source_file,
                    }
                )
    return dependencies


def parse_package_json(content: str, source_file: str = 'package.json') -> list[dict[str, str]]:
    """Parse dependencies, devDependencies, and peerDependencies from package.json."""
    data = json.loads(content)
    if not isinstance(data, dict):
        raise ValueError('package.json root must be a JSON object.')

    dependencies: list[dict[str, str]] = []
    section_map = (
        ('dependencies', 'runtime'),
        ('devDependencies', 'dev'),
        ('peerDependencies', 'peer'),
    )
    for key, group in section_map:
        section = data.get(key)
        if section is None:
            continue
        if not isinstance(section, dict):
            raise ValueError(f'package.json "{key}" must be an object.')
        for name, version in section.items():
            dependencies.append(
                {
                    'name': str(name),
                    'version': str(version).strip() if version is not None else 'Unspecified',
                    'group': group,
                    'source_file': source_file,
                }
            )
    return dependencies


def _strip_xml_ns(tag: str) -> str:
    """Remove XML namespace prefix from an ElementTree tag name."""
    return tag.split('}', 1)[1] if '}' in tag else tag


def parse_pom_xml(content: str, source_file: str = 'pom.xml') -> list[dict[str, str]]:
    """Safely parse Maven dependencies from pom.xml."""
    if '<!DOCTYPE' in content.upper() or '<!ENTITY' in content.upper():
        raise ValueError('XML DOCTYPE/ENTITY declarations are rejected for safety.')

    root = ET.fromstring(content)
    dependencies: list[dict[str, str]] = []

    for elem in root.iter():
        if _strip_xml_ns(elem.tag) != 'dependency':
            continue
        fields: dict[str, str] = {}
        for child in elem:
            tag = _strip_xml_ns(child.tag)
            if child.text and child.text.strip():
                fields[tag] = child.text.strip()
        group_id = fields.get('groupId', '')
        artifact_id = fields.get('artifactId', '')
        if not artifact_id:
            continue
        full_name = f'{group_id}:{artifact_id}' if group_id else artifact_id
        dependencies.append(
            {
                'name': full_name,
                'version': fields.get('version', 'Managed / Unspecified'),
                'group': fields.get('scope', 'compile'),
                'source_file': source_file,
            }
        )

    return dependencies


def parse_gradle_build(content: str, source_file: str = 'build.gradle') -> list[dict[str, str]]:
    """Extract standard string-notation dependencies from build.gradle or build.gradle.kts."""
    # Strip /* ... */ block comments and // line comments
    cleaned = re.sub(r'/\*.*?\*/', '', content, flags=re.DOTALL)
    cleaned = re.sub(r'//.*', '', cleaned)

    dependencies: list[dict[str, str]] = []
    for match in GRADLE_STRING_DEP_RE.finditer(cleaned):
        config_name = match.group(1)
        coord = match.group(3).strip()
        parts = coord.split(':')
        if len(parts) >= 2:
            name = f'{parts[0]}:{parts[1]}'
            version = parts[2] if len(parts) >= 3 and parts[2] else 'Managed / Unspecified'
            group = 'test' if config_name.lower().startswith('test') else config_name
            dependencies.append(
                {
                    'name': name,
                    'version': version,
                    'group': group,
                    'source_file': source_file,
                }
            )
    return dependencies


def analyze_dependencies(manifest_files: list[dict[str, Any]]) -> dict[str, Any]:
    """Analyze fetched dependency manifest files and return a consolidated inventory."""
    all_dependencies: list[dict[str, str]] = []
    parsed_files: list[str] = []
    parse_errors: list[dict[str, str]] = []
    skipped_files: list[str] = []

    for file_obj in manifest_files:
        path = file_obj.get('path') or file_obj.get('name') or ''
        basename = posixpath.basename(path).lower()

        if not file_obj.get('available') or not file_obj.get('exists'):
            skipped_files.append(f'{path}: {file_obj.get("note") or "unavailable"}')
            continue

        if file_obj.get('is_binary') or file_obj.get('too_large') or file_obj.get('content') is None:
            skipped_files.append(f'{path}: {file_obj.get("note") or "skipped safely"}')
            continue

        content = file_obj['content']
        try:
            if basename == 'requirements.txt':
                items = parse_requirements_txt(content, source_file=path)
            elif basename == 'pyproject.toml':
                items = parse_pyproject_toml(content, source_file=path)
            elif basename == 'pipfile':
                items = parse_pipfile(content, source_file=path)
            elif basename == 'package.json':
                items = parse_package_json(content, source_file=path)
            elif basename == 'pom.xml':
                items = parse_pom_xml(content, source_file=path)
            elif basename in {'build.gradle', 'build.gradle.kts'}:
                items = parse_gradle_build(content, source_file=path)
            else:
                skipped_files.append(f'{path}: unsupported manifest format')
                continue

            parsed_files.append(path)
            all_dependencies.extend(items)
        except (ValueError, json.JSONDecodeError, tomllib.TOMLDecodeError, ET.ParseError) as exc:
            parse_errors.append(
                {
                    'file': path,
                    'error': f'Could not parse {path}: {exc}',
                }
            )

    positive_findings: list[str] = []
    improvement_areas: list[str] = []

    if parsed_files:
        positive_findings.append(
            f'Parsed {len(parsed_files)} dependency manifest(s): {", ".join(parsed_files)}.'
        )
    if all_dependencies:
        unspecified_count = sum(
            1 for dep in all_dependencies if 'unspecified' in dep['version'].lower()
        )
        positive_findings.append(f'Detected {len(all_dependencies)} declared dependencies.')
        if unspecified_count > 0 and unspecified_count == len(all_dependencies):
            improvement_areas.append(
                'Declared dependencies do not specify version constraints, which can hurt reproducible builds.'
            )
    elif parsed_files and not parse_errors:
        improvement_areas.append(
            'Dependency manifest file(s) were found, but no declared dependencies were detected.'
        )

    if parse_errors:
        improvement_areas.append(
            f'Failed to parse {len(parse_errors)} malformed dependency file(s).'
        )

    return {
        'available': bool(parsed_files or parse_errors or manifest_files),
        'manifest_files_detected': len(manifest_files),
        'parsed_files': parsed_files,
        'parse_errors': parse_errors,
        'skipped_files': skipped_files,
        'dependencies': all_dependencies,
        'total_count': len(all_dependencies),
        'positive_findings': positive_findings,
        'improvement_areas': improvement_areas,
        'note': (
            'Dependency inventory reflects declared packages in inspected manifest files. '
            'No code was executed and vulnerability scanning is not included.'
        ),
    }

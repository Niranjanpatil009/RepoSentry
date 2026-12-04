"""Database models and persistence helpers for RepoSentry analysis history."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from typing import Any

from django.db import models
from django.utils import timezone


def _serialize_value(value: Any) -> Any:
    """Recursively convert datetime instances into ISO-8601 strings for JSONField."""
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _serialize_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_serialize_value(item) for item in value]
    return value


def _parse_iso_datetime(value: Any) -> datetime | None:
    """Restore an ISO-8601 timestamp string back into a datetime object."""
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def serialize_report_for_storage(report: dict[str, Any]) -> dict[str, Any]:
    """Prepare an analysis report dictionary for compact, JSON-safe SQLite storage."""
    trimmed = deepcopy(report)
    tree = trimmed.get('tree')
    if isinstance(tree, dict) and 'items' in tree:
        # Individual tree entries are already summarized in structure; omit raw bulk paths.
        tree['items'] = []
    return _serialize_value(trimmed)


def deserialize_report_from_storage(stored_data: dict[str, Any]) -> dict[str, Any]:
    """Restore datetime fields in a stored report so templates format dates consistently."""
    restored = deepcopy(stored_data) if isinstance(stored_data, dict) else {}

    metadata = restored.get('metadata')
    if isinstance(metadata, dict):
        for field in ('created_at', 'updated_at', 'pushed_at'):
            metadata[field] = _parse_iso_datetime(metadata.get(field))

    commits = restored.get('commits')
    if isinstance(commits, dict) and isinstance(commits.get('items'), list):
        for commit in commits['items']:
            if isinstance(commit, dict):
                commit['date'] = _parse_iso_datetime(commit.get('date'))

    activity = restored.get('activity')
    if isinstance(activity, dict):
        for field in ('created_at', 'updated_at', 'pushed_at', 'oldest_sampled_commit_date'):
            activity[field] = _parse_iso_datetime(activity.get(field))
        latest = activity.get('latest_commit')
        if isinstance(latest, dict):
            latest['date'] = _parse_iso_datetime(latest.get('date'))

    return restored


class RepositoryAnalysis(models.Model):
    """Stores completed repository health reports for revisiting and comparison."""

    canonical_slug = models.CharField(max_length=255, unique=True)
    owner = models.CharField(max_length=100)
    repository_name = models.CharField(max_length=150)
    full_name = models.CharField(max_length=255)
    repository_url = models.URLField(max_length=500)
    primary_language = models.CharField(max_length=80, blank=True, default='')
    project_type = models.CharField(max_length=50, blank=True, default='Other')
    health_score = models.PositiveSmallIntegerField()
    classification = models.CharField(max_length=40)
    badge_class = models.CharField(max_length=20, default='secondary')
    stars_count = models.PositiveIntegerField(null=True, blank=True)
    report_data = models.JSONField()
    analyzed_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ['-analyzed_at']
        verbose_name = 'Repository Analysis'
        verbose_name_plural = 'Repository Analyses'

    def __str__(self) -> str:
        return f'{self.full_name} ({self.health_score}/100 - {self.classification})'

    @classmethod
    def save_from_report(cls, report: dict[str, Any]) -> 'RepositoryAnalysis':
        """Create or update the history record for the analyzed repository."""
        metadata = report.get('metadata', {})
        structure = report.get('structure', {})
        health = report.get('health_score', {})

        owner = (metadata.get('owner', {}).get('login') or report.get('owner_name') or '').strip()
        repo_name = (metadata.get('name') or report.get('repo_name') or '').strip()
        full_name = (metadata.get('full_name') or f'{owner}/{repo_name}').strip()
        canonical_slug = full_name.lower()

        stars_val = metadata.get('stars')
        stars_count = stars_val if isinstance(stars_val, int) and stars_val >= 0 else None

        defaults = {
            'owner': owner[:100],
            'repository_name': repo_name[:150],
            'full_name': full_name[:255],
            'repository_url': (metadata.get('html_url') or report.get('submitted_url') or '')[:500],
            'primary_language': (metadata.get('language') or '')[:80],
            'project_type': (structure.get('project_type') or 'Other')[:50],
            'health_score': max(0, min(100, int(health.get('overall_score', 0)))),
            'classification': (health.get('classification') or 'Unavailable')[:40],
            'badge_class': (health.get('badge_class') or 'secondary')[:20],
            'stars_count': stars_count,
            'report_data': serialize_report_for_storage(report),
            'analyzed_at': timezone.now(),
        }

        record, _ = cls.objects.update_or_create(
            canonical_slug=canonical_slug[:255],
            defaults=defaults,
        )
        return record

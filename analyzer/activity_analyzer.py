"""Repository development activity analyzer for RepoSentry."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def _days_since(dt: datetime | None, now: datetime) -> int | None:
    """Compute non-negative whole days elapsed since a timezone-aware datetime."""
    if dt is None:
        return None
    aware_dt = dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    delta = now - aware_dt
    return max(0, delta.days)


def analyze_activity(
    metadata: dict[str, Any],
    contributors_data: dict[str, Any],
    commits_data: dict[str, Any],
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Summarize commit, contributor, and timestamp signals fairly without over-interpreting metrics."""
    current_time = now or datetime.now(timezone.utc)

    commits_available = bool(commits_data.get('available'))
    commit_items = commits_data.get('items', []) if commits_available else []
    commits_count = len(commit_items) if commits_available else None

    latest_commit = commit_items[0] if commit_items else None
    latest_commit_date = latest_commit.get('date') if latest_commit else None
    days_since_last_commit = _days_since(latest_commit_date, current_time)

    recent_commit_authors = sorted(
        {
            str(item['author_name'])
            for item in commit_items
            if item.get('author_name')
        },
        key=str.lower,
    )

    oldest_sampled_commit_date = commit_items[-1].get('date') if len(commit_items) > 1 else None

    contributors_available = bool(contributors_data.get('available'))
    contributors_count = contributors_data.get('count') if contributors_available else None
    contributors_has_more = bool(contributors_data.get('has_more')) if contributors_available else False

    updated_at = metadata.get('updated_at')
    pushed_at = metadata.get('pushed_at')
    created_at = metadata.get('created_at')

    days_since_updated = _days_since(updated_at, current_time)
    days_since_pushed = _days_since(pushed_at, current_time)

    # Determine activity classification carefully without labeling old repos "abandoned"
    if not commits_available:
        activity_level = 'Unavailable'
        activity_badge = 'secondary'
        activity_summary = (
            commits_data.get('note')
            or 'Recent commit history could not be retrieved from the GitHub API.'
        )
    elif commits_count == 0:
        activity_level = 'No Commits Detected'
        activity_badge = 'secondary'
        activity_summary = 'No commits were found on the default branch.'
    elif days_since_last_commit is not None and days_since_last_commit <= 30:
        activity_level = 'Recent Activity'
        activity_badge = 'success'
        activity_summary = (
            f'Latest sampled commit occurred {days_since_last_commit} day(s) ago '
            f'with {len(recent_commit_authors)} distinct author(s) across {commits_count} recent commit(s).'
        )
    elif days_since_last_commit is not None and days_since_last_commit <= 180:
        activity_level = 'Moderate Activity'
        activity_badge = 'primary'
        activity_summary = (
            f'Latest sampled commit occurred {days_since_last_commit} day(s) ago '
            f'across {commits_count} sampled commit(s).'
        )
    else:
        activity_level = 'Infrequent Recent Commits'
        activity_badge = 'warning'
        if days_since_last_commit is not None:
            activity_summary = (
                f'Latest sampled commit was {days_since_last_commit} day(s) ago. '
                'Older commit dates may reflect a stable or feature-complete project rather than abandonment.'
            )
        else:
            activity_summary = 'Commit timestamps were unavailable for recency evaluation.'

    positive_findings: list[str] = []
    improvement_areas: list[str] = []

    if commits_available and commits_count and commits_count > 0:
        if days_since_last_commit is not None and days_since_last_commit <= 90:
            positive_findings.append(f'Active recent commit history (latest commit {days_since_last_commit} day(s) ago).')
        elif days_since_last_commit is not None and days_since_last_commit > 365:
            improvement_areas.append(
                f'No commits detected in the last {days_since_last_commit} days; verify maintenance status if adopting for new work.'
            )
    elif commits_available and commits_count == 0:
        improvement_areas.append('Repository has zero commits on its default branch.')

    if contributors_available and contributors_count is not None:
        if contributors_count >= 2:
            label = f'{contributors_count}+' if contributors_has_more else str(contributors_count)
            positive_findings.append(f'Multiple contributors recorded ({label} contributors).')
        elif contributors_count == 1:
            positive_findings.append('Single contributor repository.')

    # Explicit caveat when updated_at is much newer than pushed_at / latest commit
    metadata_update_note = None
    if days_since_updated is not None and days_since_pushed is not None:
        if days_since_updated < 30 and days_since_pushed > 90:
            metadata_update_note = (
                'Repository metadata was updated recently, while the latest code push was '
                f'{days_since_pushed} day(s) ago. Metadata updates alone do not prove active coding.'
            )

    return {
        'available': commits_available or contributors_available,
        'activity_level': activity_level,
        'activity_badge': activity_badge,
        'activity_summary': activity_summary,
        'commits_available': commits_available,
        'commits_sampled_count': commits_count,
        'latest_commit': latest_commit,
        'latest_commit_age_days': days_since_last_commit,
        'oldest_sampled_commit_date': oldest_sampled_commit_date,
        'recent_commit_authors': recent_commit_authors,
        'recent_authors_count': len(recent_commit_authors) if commits_available else None,
        'contributors_available': contributors_available,
        'contributors_count': contributors_count,
        'contributors_has_more': contributors_has_more,
        'created_at': created_at,
        'updated_at': updated_at,
        'pushed_at': pushed_at,
        'days_since_updated': days_since_updated,
        'days_since_pushed': days_since_pushed,
        'metadata_update_note': metadata_update_note,
        'positive_findings': positive_findings,
        'improvement_areas': improvement_areas,
        'note': (
            'Activity summary distinguishes repository metadata updates from code commits and '
            'does not equate stars or forks with engineering quality.'
        ),
    }

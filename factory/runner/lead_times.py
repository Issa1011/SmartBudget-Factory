"""Lead times from GitHub issue label events (Approved, Building, Your QA, Done).

Read-only: events are fetched with `gh api` and never written back to GitHub.
The pure functions below take already fetched events, so tests need no network.
"""
from datetime import datetime
import json
from statistics import mean, median
import subprocess

STATUS_LABELS = ('Approved', 'Building', 'Your QA', 'Done')


def fetch_label_events(repo, issue, run=subprocess.run):
    """Return labeled/unlabeled status events for one issue, oldest first."""
    jq = ('.[] | select((.event == "labeled" or .event == "unlabeled") and .label != null)'
          ' | {event, label: .label.name, created_at}')
    proc = run(['gh', 'api', '--paginate', f'repos/{repo}/issues/{issue}/events?per_page=100', '--jq', jq],
               capture_output=True, text=True, timeout=120, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f'gh api failed for issue #{issue}: {proc.stderr.strip()[:300]}')
    return parse_gh_lines(proc.stdout)


def parse_gh_lines(text):
    events = [json.loads(line) for line in text.splitlines() if line.strip()]
    return sorted((e for e in events if e['label'] in STATUS_LABELS), key=lambda e: e['created_at'])


def _time(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00'))


def issue_lead_times(events):
    """Seconds from the first Approved label to the first later Your QA and Done labels.

    None means the event is missing (for example no Approved label was ever set).
    """
    labeled = [e for e in events if e['event'] == 'labeled']
    approved = next((e['created_at'] for e in labeled if e['label'] == 'Approved'), None)

    def first_after(label):
        if approved is None:
            return None
        return next((e['created_at'] for e in labeled
                     if e['label'] == label and _time(e['created_at']) >= _time(approved)), None)

    your_qa, done = first_after('Your QA'), first_after('Done')

    def seconds(end):
        return None if end is None else (_time(end) - _time(approved)).total_seconds()

    return {
        'first_approved_at': approved,
        'first_your_qa_at': your_qa,
        'done_at': done,
        'building_labels': sum(e['label'] == 'Building' for e in labeled),
        'approved_to_first_your_qa_seconds': seconds(your_qa),
        'approved_to_done_seconds': seconds(done),
    }


def summary(rows):
    """Median and mean over tasks where the duration is known; counts the rest as missing."""
    result = {}
    for key in ('approved_to_first_your_qa_seconds', 'approved_to_done_seconds'):
        values = [r[key] for r in rows.values() if r.get(key) is not None]
        result[key] = {
            'count': len(values),
            'missing_issues': sorted(i for i, r in rows.items() if r.get(key) is None),
            'median': round(median(values), 1) if values else None,
            'mean': round(mean(values), 1) if values else None,
        }
    return result


def format_duration(seconds):
    """Danish compact duration: '2 d 03:15' or '0:42' (hours:minutes)."""
    if seconds is None:
        return '–'
    minutes = int(round(seconds / 60))
    days, rest = divmod(minutes, 24 * 60)
    hours, minutes = divmod(rest, 60)
    return (f'{days} d ' if days else '') + f'{hours}:{minutes:02d}'

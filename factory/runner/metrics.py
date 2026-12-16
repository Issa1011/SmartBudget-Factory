"""Small durable accounting ledger; stores identifiers/times, never prompts or logs."""
import argparse
from contextlib import contextmanager
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3

FIELDS = ('attempts', 'questions', 'stuck', 'retries', 'qa_iterations', 'runtime_seconds')


@contextmanager
def database():
    path = Path(os.environ.get('FACTORY_METRICS_DB',
                str(Path(__file__).resolve().parents[1] / 'state' / 'metrics.sqlite3')))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=0o600, exist_ok=True)
    with sqlite3.connect(path, timeout=10) as db:
        db.executescript('''
            CREATE TABLE IF NOT EXISTS attempts (
                task_id TEXT PRIMARY KEY, issue INTEGER NOT NULL, kind TEXT,
                status TEXT, started TEXT, finished TEXT, seconds REAL, source TEXT, request_id TEXT UNIQUE);
            CREATE TABLE IF NOT EXISTS events (
                event_id TEXT PRIMARY KEY, issue INTEGER NOT NULL, kind TEXT NOT NULL,
                occurred_at TEXT, source TEXT);
            CREATE TABLE IF NOT EXISTS coverage (
                issue INTEGER PRIMARY KEY, complete TEXT NOT NULL);
        ''')
        yield db


def record_task(task, source='runner'):
    """Upsert a single accepted attempt; continuation kind is fixed at acceptance."""
    seconds = None
    if task.get('started_at') and task.get('finished_at'):
        seconds = max(0, (datetime.fromisoformat(task['finished_at']) -
                          datetime.fromisoformat(task['started_at'])).total_seconds())
    issue = task['issue_number']
    with database() as db:
        db.execute('INSERT OR IGNORE INTO coverage VALUES (?,?)',
                   (issue, json.dumps(list(FIELDS) if source == 'runner' else [])))
        db.execute('''INSERT INTO attempts VALUES (?,?,?,?,?,?,?,?,?)
            ON CONFLICT(task_id) DO UPDATE SET status=excluded.status,
            started=excluded.started, finished=excluded.finished, seconds=excluded.seconds''',
            (task['task_id'], issue, task.get('attempt_kind', 'unknown'), task['status'],
             task.get('started_at'), task.get('finished_at'), seconds, source, task.get('request_id')))
        if task['status'] == 'waiting_for_you':
            db.execute('INSERT OR IGNORE INTO events VALUES (?,?,?,?,?)',
                       ('question:' + task['task_id'], issue, 'question', task.get('finished_at'), source))


def has_request(request_id):
    with database() as db:
        return db.execute('SELECT 1 FROM attempts WHERE request_id=?', (request_id,)).fetchone() is not None


def record_event(data):
    if (type(data.get('issue_number')) is not int or data['issue_number'] <= 0 or
            data.get('kind') not in ('done', 'stuck') or
            not isinstance(data.get('event_id'), str) or not 1 <= len(data['event_id']) <= 200):
        raise ValueError('Expected positive issue_number, done/stuck kind and stable event_id.')
    # One Done per issue, even if the workflow delivers a different request ID.
    key = 'done:' + str(data['issue_number']) if data['kind'] == 'done' else data['event_id']
    with database() as db:
        existing = db.execute('SELECT issue,kind FROM events WHERE event_id=?', (key,)).fetchone()
        if existing and existing != (data['issue_number'], data['kind']):
            raise ValueError('event_id belongs to another event.')
        db.execute('INSERT OR IGNORE INTO coverage VALUES (?,?)',
                   (data['issue_number'], json.dumps(list(FIELDS))))
        db.execute('INSERT OR IGNORE INTO events VALUES (?,?,?,?,?)',
                   (key, data['issue_number'], data['kind'], data.get('occurred_at'), 'n8n'))


def import_history(data):
    """Explicit, repeatable import of reviewed metadata; no GitHub writes."""
    for task in data['attempts']:
        record_task(task, task['source'])
    with database() as db:
        for item in data['coverage']:
            db.execute('INSERT INTO coverage VALUES (?,?) ON CONFLICT(issue) DO UPDATE SET complete=excluded.complete',
                       (item['issue_number'], json.dumps(item['complete'])))
        for event in data['events']:
            db.execute('INSERT OR IGNORE INTO events VALUES (?,?,?,?,?)',
                       (event['event_id'], event['issue_number'], event['kind'], event.get('occurred_at'), event['source']))


def report():
    with database() as db:
        db.row_factory = sqlite3.Row
        attempts = [dict(r) for r in db.execute('SELECT * FROM attempts')]
        events = [dict(r) for r in db.execute('SELECT * FROM events')]
        coverage = {r['issue']: set(json.loads(r['complete'])) for r in db.execute('SELECT * FROM coverage')}
    rows = []
    for issue, complete in sorted(coverage.items()):
        aa = [a for a in attempts if a['issue'] == issue]
        ee = [e for e in events if e['issue'] == issue]
        done = any(e['kind'] == 'done' for e in ee)
        runtime_complete = 'runtime_seconds' in complete and all(a['seconds'] is not None for a in aa)
        values = dict(attempts=len(aa), questions=sum(e['kind'] == 'question' for e in ee),
                      stuck=sum(e['kind'] == 'stuck' for e in ee), retries=sum(a['kind'] == 'retry' for a in aa),
                      qa_iterations=sum(a['kind'] == 'qa' for a in aa),
                      runtime_seconds=round(sum(a['seconds'] or 0 for a in aa), 3))
        missing = [k for k in FIELDS if k not in complete or (k == 'runtime_seconds' and not runtime_complete)]
        first = None
        if done and len(aa) > 1:
            first = False
        elif done and len(aa) == 1 and 'attempts' in complete and aa[0]['status'] == 'completed':
            first = True
        rows.append(dict(issue_number=issue, done=done, first_run=first,
                         known=values, missing=missing))
    return {'tasks_done': sum(r['done'] for r in rows),
            'done_first_run': sum(r['first_run'] is True for r in rows),
            'first_run_unknown': [r['issue_number'] for r in rows if r['done'] and r['first_run'] is None],
            'totals': {k: {'known': round(sum(r['known'][k] for r in rows), 3),
                           'missing_issues': [r['issue_number'] for r in rows if k in r['missing']]} for k in FIELDS},
            'tasks': rows}


def format_report(data):
    lines = [f"Done: {data['tasks_done']} | First run: {data['done_first_run']} | First run unknown: {data['first_run_unknown']}"]
    table = [['Issue', 'Done', 'First', 'Attempts', 'Questions', 'Stuck', 'Retries', 'QA', 'Seconds']]
    for row in data['tasks']:
        values = [str(row['known'][k]) + ('+?' if k in row['missing'] else '') for k in FIELDS]
        table.append([str(row['issue_number']), str(row['done']),
                      '?' if row['first_run'] is None else str(row['first_run']), *values])
    widths = [max(len(row[i]) for row in table) for i in range(len(table[0]))]
    lines.extend('  '.join(value.ljust(widths[i]) for i, value in enumerate(row)).rstrip() for row in table)
    lines.append('+? = known lower bound, missing history; ? = unknown. Seconds exclude queue/preparation and human waiting.')
    return '\n'.join(lines)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--import-history', type=Path)
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()
    if args.import_history:
        import_history(json.loads(args.import_history.read_text()))
    data = report()
    print(json.dumps(data, indent=2) if args.json else format_report(data))

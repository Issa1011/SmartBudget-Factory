"""Small durable accounting ledger; stores identifiers/times, never prompts or logs."""
import argparse
from contextlib import contextmanager
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3

if __package__:
    from . import lead_times
else:
    import lead_times

# 'attempts' are Building attempts; resumptions after an owner's answer are counted as 'answers'.
FIELDS = ('attempts', 'answers', 'questions', 'stuck', 'retries', 'qa_iterations', 'runtime_seconds')
REPOSITORY = 'Issa1011/SmartBudget-Factory'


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
        if 'attempts' in complete:
            complete = complete | {'answers'}  # Older coverage lists predate the separate count.
        building = [a for a in aa if a['kind'] != 'answer']
        values = dict(attempts=len(building), answers=len(aa) - len(building),
                      questions=sum(e['kind'] == 'question' for e in ee),
                      stuck=sum(e['kind'] == 'stuck' for e in ee), retries=sum(a['kind'] == 'retry' for a in aa),
                      qa_iterations=sum(a['kind'] == 'qa' for a in aa),
                      runtime_seconds=round(sum(a['seconds'] or 0 for a in aa), 3))
        missing = [k for k in FIELDS if k not in complete or (k == 'runtime_seconds' and not runtime_complete)]
        first = None
        # An answer to an agent question resumes the same Building attempt, so it is not a new try.
        if done and len(building) > 1:
            first = False
        elif (done and len(building) == 1 and 'attempts' in complete
              and any(a['status'] == 'completed' for a in aa)):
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
    table = [['Issue', 'Done', 'First', 'Attempts', 'Answers', 'Questions', 'Stuck', 'Retries', 'QA', 'Seconds']]
    for row in data['tasks']:
        values = [str(row['known'][k]) + ('+?' if k in row['missing'] else '') for k in FIELDS]
        table.append([str(row['issue_number']), str(row['done']),
                      '?' if row['first_run'] is None else str(row['first_run']), *values])
    widths = [max(len(row[i]) for row in table) for i in range(len(table[0]))]
    lines.extend('  '.join(value.ljust(widths[i]) for i, value in enumerate(row)).rstrip() for row in table)
    lines.append('+? = known lower bound, missing history; ? = unknown. Seconds exclude queue/preparation and human waiting.')
    return '\n'.join(lines)


def build_document(events_by_issue, generated_at, repository=REPOSITORY):
    """Combine the SQLite ledger with GitHub label lead times; pure given its inputs."""
    data = report()
    rows = {row['issue_number']: lead_times.issue_lead_times(events_by_issue.get(row['issue_number'], []))
            for row in data['tasks']}
    for row in data['tasks']:
        row['lead_times'] = rows[row['issue_number']]
    data['lead_time_summary'] = lead_times.summary(rows)
    return {'generated_at': generated_at, 'repository': repository, **data}


def _cell(row, key):
    return str(row['known'][key]) + ('+?' if key in row['missing'] else '')


def render_markdown(doc):
    yes_no = {True: 'ja', False: 'nej', None: '?'}
    lines = [
        '# Factory-metrics',
        '',
        f"Genereret: {doc['generated_at']} fra `{doc['repository']}` og den lokale metrics-database.",
        'Filen er genereret af `factory/runner/metrics.py --write-docs`; ret den ikke i hånden.',
        '',
        '## Pr. opgave',
        '',
        '| Issue | Done | Første forsøg | Building-forsøg | Svar på spørgsmål | Waiting for you | Stuck '
        '| Retries | QA-tilbagesendelser | Arbejdstid (s) | Approved → første Your QA | Approved → Done |',
        '|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|',
    ]
    for row in doc['tasks']:
        lt = row['lead_times']
        lines.append('| ' + ' | '.join([
            f"#{row['issue_number']}", yes_no[row['done']], yes_no[row['first_run']],
            *(_cell(row, k) for k in FIELDS),
            lead_times.format_duration(lt['approved_to_first_your_qa_seconds']),
            lead_times.format_duration(lt['approved_to_done_seconds'])]) + ' |')
    totals, lts = doc['totals'], doc['lead_time_summary']

    def total(key, unit=''):
        missing = totals[key]['missing_issues']
        return f"{totals[key]['known']}{unit}" + (f" (mangler data for {', '.join('#%d' % i for i in missing)})" if missing else '')

    def lead(key):
        s = lts[key]
        if not s['count']:
            return 'ingen målinger'
        text = (f"median {lead_times.format_duration(s['median'])}, gennemsnit "
                f"{lead_times.format_duration(s['mean'])} ({s['count']} opgaver)")
        return text + (f"; mangler {', '.join('#%d' % i for i in s['missing_issues'])}" if s['missing_issues'] else '')

    unknown = ', '.join('#%d' % i for i in doc['first_run_unknown']) or 'ingen'
    lines += [
        '',
        '## Samlet',
        '',
        f"- Done: {doc['tasks_done']}",
        f"- Done i første forsøg: {doc['done_first_run']} (ukendt: {unknown})",
        f"- Building-forsøg: {total('attempts')}",
        f"- Svar på spørgsmål (genoptagelser): {total('answers')}",
        f"- Waiting for you: {total('questions')}",
        f"- Stuck: {total('stuck')}",
        f"- Retries: {total('retries')}",
        f"- QA-tilbagesendelser (`/factory qa`): {total('qa_iterations')}",
        f"- Målt arbejdstid: {total('runtime_seconds', ' s')}",
        f"- Approved → første Your QA: {lead('approved_to_first_your_qa_seconds')}",
        f"- Approved → Done: {lead('approved_to_done_seconds')}",
        '',
        '## Sådan er tallene beregnet',
        '',
        '- **Gennemløbstider** kommer fra GitHubs issue-events (label-tidspunkter), læst med `gh api`. '
        'Start er første gang `Approved` blev sat; slut er første `Your QA` henholdsvis `Done` derefter. '
        'Tiden er kalendertid og omfatter ventetid på ejeren, Stuck-perioder og retries. Varighed vises som t:mm '
        '(og dage, `d`). Median og gennemsnit er kun over opgaver med begge tidspunkter.',
        '- **Building-forsøg** er accepterede runner-forsøg: første forsøg, retries og QA-forsøg. '
        'Et svar på agentens spørgsmål genoptager samme forsøg og tælles særskilt som *svar på spørgsmål*.',
        '- **Første forsøg** betyder Done med præcis ét Building-forsøg (spørgsmål/svar tillades) og kendt, '
        'komplet forsøgshistorik. Flere Building-forsøg giver *nej*; ufuldstændig historik giver *?*.',
        '- **Waiting for you** tæller agentens spørgsmål (ét pr. runner-forsøg). **Stuck** tæller hver registreret '
        'Stuck-hændelse. **QA-tilbagesendelser** er accepterede `/factory qa`-forsøg.',
        '- **Arbejdstid** er runnerens målte tid fra workerstart til slut (Codex, tests og publicering) og '
        'udelukker kø, klargøring og menneskelig ventetid.',
        '',
        '## Begrænsninger',
        '',
        '- `+?` betyder en kendt nedre grænse, hvor historikken mangler; `?` betyder ukendt. Manglende data er ikke nul.',
        '- #2, #3 og #7 blev delvist kørt før metrics-databasen fandtes; deres forsøg og arbejdstid er ufuldstændige. '
        'Label-historikken på GitHub er komplet, men ældre manuelle kørsler kan ikke skelnes sikkert, '
        'så den bruges kun til gennemløbstider.',
        '- Starten er *første* `Approved`. Hvis `Approved` blev fjernet og først sat igen senere (#2 og #3), '
        'tæller hele mellemperioden med; derfor er deres tider lange og trækker gennemsnittet op. Medianen er mere robust.',
        '- #9 indeholder en bevidst fejltest (Stuck og retry) og en QA-rettelse, hvor `Approved` blev sprunget over '
        'før QA-forsøget (det oprindelige forløb før rettelsen af QA-flowet).',
        '- Ejer og factory deler GitHub-konto, så label-events viser ikke, om et menneske eller n8n satte labelen.',
        f"- Tallene er en lille stikprøve ({doc['tasks_done']} færdige opgaver) og egner sig ikke til statistiske konklusioner.",
        '',
    ]
    return '\n'.join(lines)


def write_docs(directory, events_by_issue, generated_at, repository=REPOSITORY):
    doc = build_document(events_by_issue, generated_at, repository)
    directory = Path(directory)
    (directory / 'metrics.json').write_text(json.dumps(doc, indent=2, ensure_ascii=False) + '\n')
    (directory / 'metrics.md').write_text(render_markdown(doc))
    return doc


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--import-history', type=Path)
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--write-docs', action='store_true',
                        help='Read label events with gh api and write docs/metrics.md and docs/metrics.json.')
    parser.add_argument('--repo', default=REPOSITORY)
    parser.add_argument('--docs-dir', type=Path, default=Path(__file__).resolve().parents[2] / 'docs')
    args = parser.parse_args()
    if args.import_history:
        import_history(json.loads(args.import_history.read_text()))
    if args.write_docs:
        issues = [row['issue_number'] for row in report()['tasks']]
        events = {issue: lead_times.fetch_label_events(args.repo, issue) for issue in issues}
        generated = datetime.now().astimezone().isoformat(timespec='seconds')
        write_docs(args.docs_dir, events, generated, args.repo)
        print(f'Wrote {args.docs_dir / "metrics.md"} and {args.docs_dir / "metrics.json"}')
    else:
        data = report()
        print(json.dumps(data, indent=2) if args.json else format_report(data))

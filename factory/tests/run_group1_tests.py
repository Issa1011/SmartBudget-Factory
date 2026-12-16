"""Actual n8n quality/metrics branches, synthetic issues and PRs only."""
from pathlib import Path
import json
import sys

namespace = {'__name__': 'group1_helpers', '__file__': __file__}
source = Path(__file__).with_name('run_workflow_tests.py').read_text()
exec(source[:source.index('cases=')], namespace)
api, execute = namespace['api'], namespace['execute']
results = []


def quality(name, files, flagged):
    api('/scenario/completed', {})
    api('/control', {'files': files})
    execute('collect-runner-results')
    state = api('/state')
    labels = [x['name'] for x in state['issues'][0]['labels']]
    assert ('Flagged' in labels) == flagged, (name, labels)
    assert 'Building' in labels
    warnings = [c for c in state['comments']['9002'] if 'FACTORY-FLAGGED' in c['body']]
    assert len(warnings) == int(flagged), (name, warnings)
    body = state['prs'][0]['body']
    assert 'Runner task ID: current' in body, body
    assert ('<!-- FACTORY-FLAGGED-SECTION -->' in body) == flagged, body
    if flagged:
        assert 'agent may have made the tests pass by changing the tests' in warnings[0]['body']
        section = body[body.index('<!-- FACTORY-FLAGGED-SECTION -->'):]
        assert 'may have made the tests pass by changing the tests' in section, section
        for item in files:
            if item.get('filename', '').endswith(('conftest.py', 'test_existing.py', 'test_old.py', 'test_last.py')):
                assert json.dumps(item['filename']) in section, (item, section)
        execute('collect-runner-results')
        again = api('/state')
        assert len([c for c in again['comments']['9002'] if 'FACTORY-FLAGGED' in c['body']]) == 1
        assert again['prs'][0]['body'].count('<!-- FACTORY-FLAGGED-SECTION -->') == 1, again['prs'][0]['body']
    execute('track-pull-requests')
    labels = [x['name'] for x in api('/state')['issues'][0]['labels']]
    assert 'Your QA' in labels and ('Flagged' in labels) == flagged, labels


cases = [
    ('new-test', [{'filename': 'smartbudget/tests/test_new.py', 'status': 'added'}], False),
    ('renamed-into-new-test', [{'filename': 'smartbudget/test_new.py', 'previous_filename': 'smartbudget/helper.py', 'status': 'renamed'}], False),
    ('modified-test', [{'filename': 'smartbudget/test_existing.py', 'status': 'modified'}], True),
    ('deleted-test', [{'filename': 'smartbudget/tests/test_old.py', 'status': 'removed'}], True),
    ('renamed-test', [{'filename': 'smartbudget/helper.py', 'previous_filename': 'smartbudget/tests/test_old.py', 'status': 'renamed'}], True),
    ('github-added', [{'filename': '.github/workflows/ci.yml', 'status': 'added'}], True),
    ('github-removed', [{'filename': '.github/CODEOWNERS', 'status': 'removed'}], True),
    ('github-renamed', [{'filename': 'smartbudget/config.yml', 'previous_filename': '.github/config.yml', 'status': 'renamed'}], True),
    ('conftest-root-added', [{'filename': 'conftest.py', 'status': 'added'}], True),
    ('conftest-package-modified', [{'filename': 'smartbudget/conftest.py', 'status': 'modified'}], True),
    ('second-page', [{'filename': f'smartbudget/file{i}.py', 'status': 'modified'} for i in range(100)] + [{'filename': 'smartbudget/test_last.py', 'status': 'modified'}], True),
]
for name, files, flagged in cases:
    try:
        quality(name, files, flagged)
        results.append({'scenario': name, 'result': 'PASS'})
        print('PASS', name, flush=True)
    except Exception as error:
        results.append({'scenario': name, 'result': 'FAIL', 'error': str(error)[:2000]})
        print('FAIL', name, str(error)[:1000], flush=True)

for scenario, workflow, label, kind in [
        ('failed', 'collect-runner-results', 'Stuck', 'stuck'),
        ('track_closed', 'track-pull-requests', 'Stuck', 'stuck'),
        ('track_merged', 'track-pull-requests', 'Done', 'done'),
        ('refine_failure', 'refine-task', 'Stuck', 'stuck'),
        ('qa', 'start-task', 'Approved', None),
        ('qa_approved', 'start-task', 'Building', None)]:
    try:
        api('/scenario/' + scenario, {})
        api('/control', {'extra_labels': ['Flagged', 'documentation']})
        execute(workflow)
        state = api('/state')
        assert set(l['name'] for l in state['issues'][0]['labels']) == {label, 'Flagged', 'documentation'}
        if kind:
            assert len(state['metrics']) == 1 and state['metrics'][0]['kind'] == kind, state['metrics']
            execute(workflow)
            assert len(api('/state')['metrics']) == 1
        else:
            assert state['metrics'] == []
        results.append({'scenario': scenario, 'result': 'PASS'})
        print('PASS', scenario, flush=True)
    except Exception as error:
        results.append({'scenario': scenario, 'result': 'FAIL', 'error': str(error)[:2000]})
        print('FAIL', scenario, str(error)[:1000], flush=True)

if len(sys.argv) > 1:
    Path(sys.argv[1]).write_text(json.dumps(results, indent=2))
sys.exit(any(r['result'] == 'FAIL' for r in results))

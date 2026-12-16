"""One end-to-end fixture lifecycle; owner approvals and agent outputs are simulated."""
# Import reusable functions without running the independent scenario suite.
from pathlib import Path
namespace={'__name__':'chain_helpers','__file__':str(Path(__file__))}
source=Path(__file__).with_name('run_workflow_tests.py').read_text()
exec(source[:source.index('cases=')],namespace)
api,execute=namespace['api'],namespace['execute']
import json,sys
steps=[]
def run(workflow,expected):
 execute(workflow);s=api('/state');actual=[l['name'] for l in s['issues'][0]['labels']]
 assert actual==[expected],(workflow,actual,expected)
 steps.append({'workflow':workflow,'status':expected,'result':'PASS'})
 print('PASS',workflow,'->',expected,flush=True)
 return s
api('/scenario/refine',{})
run('refine-task','Ready for approval')
api('/control',{'label':'Approved'}) # Simulated human approval, fixture only.
s=run('start-task','Building')
api('/control',{'task_status':'failed'})
run('collect-runner-results','Stuck')
api('/control',{'command':'/factory retry '+s['tasks'][-1]['task_id']})
run('start-task','Building')
api('/control',{'task_status':'completed'})
run('collect-runner-results','Building')
s=run('track-pull-requests','Your QA')
api('/control',{'command':'/factory qa '+s['tasks'][-1]['task_id']+'\nCorrect empty data.'})
s=run('start-task','Approved')
assert len(s['tasks'])==2, 'Approval must not launch the QA attempt yet'
run('track-pull-requests','Approved')
run('start-task','Building')
# Old PR must not return a running QA revision to Your QA.
run('track-pull-requests','Building')
api('/control',{'task_status':'completed'})
run('collect-runner-results','Building')
run('track-pull-requests','Your QA')
api('/control',{'merge':True}) # Simulated human merge, fixture only.
run('track-pull-requests','Done')
if len(sys.argv)>1:Path(sys.argv[1]).write_text(json.dumps(steps,indent=2))

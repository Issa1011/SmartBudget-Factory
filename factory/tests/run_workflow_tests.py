"""Run exported workflows against workflow_harness in a disposable n8n container."""
import json,subprocess,urllib.request,sys
from pathlib import Path
BASE='http://127.0.0.1:8818'
CONTAINER='smartbudget-basic-b-qa'
def api(path,data=None):
 return json.load(urllib.request.urlopen(urllib.request.Request(BASE+path,data=None if data is None else json.dumps(data).encode(),headers={'Content-Type':'application/json'})))
def execute(workflow):
 proc=subprocess.run(['docker','exec',CONTAINER,'n8n','execute','--id=qa-'+workflow,'--rawOutput'],capture_output=True,text=True,timeout=180)
 data=None
 for i,c in enumerate(proc.stdout):
  if c=='{':
   try:
    value,_=json.JSONDecoder().raw_decode(proc.stdout[i:])
    if isinstance(value,dict) and 'status' in value and 'data' in value:data=value;break
   except ValueError:pass
 if not data or data['status']!='success':
  raise AssertionError(str(data.get('data',{}).get('resultData',{}).get('error')) if data else (proc.stdout+proc.stderr)[-2000:])
 return data
cases=[('refine','refine-task','Ready for approval'),('refine_feedback','refine-task','Ready for approval'),('refine_failure','refine-task','Stuck'),('start','start-task','Building'),('retry','start-task','Building'),('drop','start-task','Dropped'),('qa','start-task','Approved'),('qa_approved','start-task','Building'),('answer','start-task','Building'),('failed','collect-runner-results','Stuck'),('completed','collect-runner-results','Building'),('upsert','collect-runner-results','Building'),('track_open','track-pull-requests','Your QA'),('track_closed','track-pull-requests','Stuck'),('track_merged','track-pull-requests','Done'),('track_stale','track-pull-requests','Building'),('track_running','track-pull-requests','Building'),('track_approved','track-pull-requests','Approved'),
 ('flagged','collect-runner-results',['Building','Flagged']),('flagged_upsert','collect-runner-results',['Building','Flagged']),
 ('track_flagged','track-pull-requests',['Your QA','Flagged'])]
cases += [(name,'start-task',label) for name,label in [
 ('qa_foreign_comment','Your QA'),('qa_foreign_issue','Your QA'),
 ('qa_empty','Your QA'),('qa_stale','Your QA'),('qa_dropped','Your QA'),
 ('qa_superseded','Stuck'),('qa_done','Done')]]
results=[]
for scenario,workflow,label in cases:
 try:
  api('/scenario/'+scenario,{})
  execution=execute(workflow);s=api('/state')
  assert [l['name'] for l in s['issues'][0]['labels']]==(label if isinstance(label,list) else [label]),s
  if scenario in ('start','retry','qa_approved','answer'):
   assert len([c for c in s['calls'] if c['path']=='/tasks'])==1,s
   task=s['tasks'][-1];assert task['task_id']=='new-attempt'
   assert 'Runner task ID: new-attempt' in s['comments']['9001'][-1]['body']
   if scenario!='start':assert task['previous_task_id']=='current'
   if scenario=='qa_approved':assert task['owner_answer']=='Fix empty data.'
  if scenario=='qa':
   assert len(s['tasks'])==1 and not any(c['path']=='/tasks' for c in s['calls']),s
   assert [c['body'].get('labels') for c in s['calls']]==[['Approved']],s
  if scenario.startswith('qa_') and scenario!='qa_approved':
   assert not any(c['path']=='/tasks' or c['body'].get('labels')==['Approved'] for c in s['calls']),s
  if scenario=='drop':assert s['tasks'][0]['status']=='dropped'
  if scenario=='failed':
   assert 'failed' in s['comments']['9001'][-1]['body']
   assert 'Controlled fixture failure' not in s['comments']['9001'][-1]['body']
  if scenario in ('completed','upsert'):
   assert len(s['prs'])==1 and 'Runner task ID: current' in s['prs'][0]['body'],s
   assert 'returncode' in s['prs'][0]['body'] and 'PRIVATE' not in s['prs'][0]['body'],s
  label_calls=[c for c in s['calls'] if c['path'].endswith('/labels')]
  if scenario in ('flagged','flagged_upsert'):
   pr=s['prs'][0];body=pr['body']
   assert [l['name'] for l in pr['labels']]==['Flagged'],pr
   assert sorted(c['path'].split('/')[-2] for c in label_calls)==['9001','9002'],s
   assert all(c['body']=={'labels':['Flagged']} for c in label_calls),s
   # Flagged is added beside the state label; no state edit is made by Collect.
   assert not any(c['path'].endswith('/issues/9001') for c in s['calls']),s
   assert '<!-- FACTORY-FLAGGED -->' in body and 'may have made the tests pass by changing the tests' in body,body
   assert '- `smartbudget/tests/test_expenses.py`' in body and "- `smartbudget/tests/test_'odd.py`" in body,body
   assert '"returncode":0' in body and 'Runner task ID: current' in body and 'PRIVATE' not in body,body
   execute(workflow);again=api('/state')
   assert [l['name'] for l in again['issues'][0]['labels']]==['Building','Flagged'],again
   assert [l['name'] for l in again['prs'][0]['labels']]==['Flagged'],again
  elif scenario=='track_flagged':
   assert [c['path'] for c in label_calls]==['/repos/Issa1011/SmartBudget-Factory/issues/9001/labels'],s
  else:
   assert not label_calls,s
   assert all('FACTORY-FLAGGED' not in p.get('body','') for p in s['prs']),s
  if scenario in ('track_stale','track_running','track_approved'):assert s['calls']==[],s
  if scenario in ('failed','start','drop','track_closed'):
   before=len(s['calls']);execute(workflow);assert len(api('/state')['calls'])==before,'Repeat produced extra writes'
  results.append({'scenario':scenario,'workflow':workflow,'result':'PASS'})
  print('PASS',scenario,flush=True)
 except Exception as e:
  results.append({'scenario':scenario,'workflow':workflow,'result':'FAIL','error':str(e)[:2000]});print('FAIL',scenario,str(e)[:500],flush=True)
if len(sys.argv)>1:Path(sys.argv[1]).write_text(json.dumps(results,indent=2))
sys.exit(any(r['result']=='FAIL' for r in results))

"""Advisory review acceptance tests in disposable n8n; no real GitHub writes."""
from pathlib import Path
import json,sys
namespace={'__name__':'review_helpers','__file__':__file__}
source=Path(__file__).with_name('run_workflow_tests.py').read_text()
exec(source[:source.index('cases=')],namespace)
api,execute=namespace['api'],namespace['execute']
results=[]
scenarios=['completed','upsert','review_existing','review_failure','review_invalid','review_claim',
 'review_unsupported','review_missing_patch','review_diff_failure','review_comments_error',
 'review_pagination','review_large','review_stale','review_closed','review_done',
 'review_race','review_publish_failure','review_test_claim']
if '--real' in sys.argv:scenarios=['review_real']
if '--timeout' in sys.argv:scenarios=['review_timeout']
for scenario in scenarios:
 try:
  api('/scenario/'+scenario,{})
  execute('collect-runner-results');s=api('/state')
  comments=[c for c in s['comments']['9002'] if c['body'].startswith('<!-- FACTORY-AI-REVIEW')];calls=s['review_calls']
  if scenario in ('review_done','review_comments_error','review_pagination','review_existing','review_race'):
   assert not calls,s
   if scenario=='review_race':assert len(comments)==1 and comments[0]['body'].endswith('Earlier reservation'),s
  else:
   assert len(comments)==1,s
   body=comments[0]['body']
   assert body.startswith('<!-- FACTORY-AI-REVIEW commit:abc -->'),body
   assert 'Private failure detail' not in body and 'PRIVATE-LOG-SENTINEL' not in body,body
   if scenario in ('review_stale','review_closed'):assert 'skipped' in body and 'Potentially satisfied' not in body,body
   elif scenario=='review_publish_failure':assert 'requested' in body,body
   elif scenario in ('review_failure','review_timeout','review_invalid','review_claim','review_unsupported','review_missing_patch','review_diff_failure'):assert 'Review unavailable' in body,body
   else:
    assert 'Potentially satisfied criteria' in body and 'Possible gaps' in body and 'Uncertainties' in body,body
    assert 'no tests were run by this reviewer' in body,body
    if scenario in ('review_test_claim','review_real'):
     assert 'no test-file changes' in body,body
     satisfied=body.split('### Potentially satisfied criteria')[1].split('### Possible gaps')[0]
     assert 'regression test' not in satisfied.lower(),body
   if scenario in ('review_missing_patch','review_diff_failure'):assert not calls,s
   else:
    assert len(calls)==1,s
    prompt=json.loads(calls[0]['prompt'])
    assert prompt['approved_specification']==s['tasks'][-1]['specification']
    assert prompt['changes'][0]['patch']==s['files'][0].get('patch','') or scenario=='review_large'
    assert calls[0]['model']=='llama3.2:latest'
    if scenario=='review_large':assert 'truncated' in body and 'first 20' in body,body
   # Repeated collection must never call the model again for this head commit.
   execute('collect-runner-results');again=api('/state')
   assert len(again['review_calls'])==len(calls),again
   assert len([c for c in again['comments']['9002'] if c['body'].startswith('<!-- FACTORY-AI-REVIEW')])==1,again
  if scenario in ('completed','upsert','review_failure','review_timeout','review_invalid','review_claim','review_publish_failure'):
   execute('track-pull-requests');s=api('/state')
   assert s['issues'][0]['labels']==[{'name':'Your QA'}],s
  if scenario=='upsert':
   api('/control',{'label':'Building','new_commit':'next-commit'})
   execute('collect-runner-results');s=api('/state')
   assert len(s['comments']['9002'])==2 and len(s['review_calls'])==2,s
   assert s['comments']['9002'][-1]['body'].startswith('<!-- FACTORY-AI-REVIEW commit:next-commit -->')
  results.append({'scenario':scenario,'result':'PASS'});print('PASS',scenario,flush=True)
 except Exception as e:
  results.append({'scenario':scenario,'result':'FAIL','error':str(e)[:1500]});print('FAIL',scenario,str(e)[:1500],flush=True)
output=next((x for x in sys.argv[1:] if x not in ('--real','--timeout')),None)
if output:Path(output).write_text(json.dumps(results,indent=2))
sys.exit(any(r['result']=='FAIL' for r in results))

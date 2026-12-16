"""Isolated HTTP fixtures for executing exported workflows in a disposable n8n.
Never calls GitHub, Ollama or the production runner. See docs/basic-b-qa.md.
"""
import copy,json,sys
from pathlib import Path
from flask import Flask,request,jsonify

app=Flask(__name__)
state={}
BASE='http://host.docker.internal:8818'
REPO='Issa1011/SmartBudget-Factory'

def reset(name):
 state.clear();state.update(issues=[],comments={},tasks=[],prs=[],calls=[],sequence=100,review_calls=[],review_mode=name,metrics=[])
 issue={'number':9001,'title':'Fixture task','body':'Fixture requirements','user':{'login':'Issa1011'},'state':'open',
        'comments_url':BASE+'/repos/'+REPO+'/issues/9001/comments','labels':[{'name':'Approved'}]}
 spec={'id':1,'user':{'login':'Issa1011'},'issue_url':BASE+'/repos/'+REPO+'/issues/9001','body':'[AI-SPECIFICATION]\nFixture approved specification'}
 start={**spec,'id':2,'body':'[FACTORY-STATUS] Task started automatically by the Python runner.\nRunner task ID: current'}
 task={'task_id':'current','issue_number':9001,'title':'Fixture task','specification':'Fixture approved specification','status':'failed','error':'Controlled fixture failure','result':None}
 state['issues']=[issue];state['comments']={'9001':[spec],'9002':[]}
 state['files']=[{'filename':'smartbudget/example.py','status':'modified','patch':'@@ -1 +1 @@\n-return amount\n+return max(amount, 0)'}]
 if name=='refine':issue['labels']=[{'name':'Ideas'}];state['comments']['9001']=[]
 elif name=='refine_failure':issue['labels']=[{'name':'Ideas'}];state['ollama_error']=True;state['comments']['9001']=[]
 elif name=='refine_feedback':
  issue['labels']=[{'name':'Ready for approval'}];state['comments']['9001'].append({**spec,'id':2,'body':'Use current month only.'})
 elif name!='start':
  state['tasks']=[task];state['comments']['9001'].append(start)
  if name=='failed':issue['labels']=[{'name':'Building'}]
  elif name in ['retry','drop']:
   issue['labels']=[{'name':'Stuck'}];state['comments']['9001'].append({**spec,'id':3,'body':'/factory '+name+' current'})
  elif name.startswith('qa'):
   issue['labels']=[{'name':'Your QA'}];task.update(status='completed',error=None,result={'pushed':True,'commit_hash':'abc'})
   state['comments']['9001'].append({**spec,'id':3,'body':'/factory qa current\nFix empty data.'})
   if name=='qa_approved':issue['labels']=[{'name':'Approved'}]
   elif name=='qa_foreign_comment':state['comments']['9001'][-1]['user']={'login':'another-user'}
   elif name=='qa_foreign_issue':issue['user']={'login':'another-user'}
   elif name=='qa_empty':state['comments']['9001'][-1]['body']='/factory qa current'
   elif name=='qa_stale':state['comments']['9001'][-1]['body']='/factory qa old\nFix empty data.'
   elif name=='qa_dropped':task['status']='dropped'
   elif name=='qa_superseded':task['resumed_by']='newer'
   elif name=='qa_done':issue.update(state='closed',labels=[{'name':'Done'}])
  elif name=='answer':
   issue['labels']=[{'name':'Waiting for you'}];task.update(status='waiting_for_you',result={'message':'Which category?'})
   state['comments']['9001'] += [{**spec,'id':3,'body':'[FACTORY-QUESTION]\nWhich category?\nRunner task ID: current'},{**spec,'id':4,'body':'Free text.'}]
  else:
   task.update(status='completed',error=None,result={'pushed':True,'commit_hash':'abc','branch':'issue-9001','message':'Fixture implementation','tests':{'returncode':0,'stdout':'fixture passed /Users/PRIVATE/test.py','stderr':'PRIVATE-LOG-SENTINEL','command':['/Users/PRIVATE/python'],'timed_out':False}})
   issue['labels']=[{'name':'Building'}]
   if name.startswith(('track','review_')) or name=='upsert':
    pr={'number':9002,'title':'Fixture PR','body':'Runner task ID: current\nRunner commit: abc','head':{'ref':'issue-9001','sha':'abc','repo':{'full_name':REPO}},'base':{'ref':'main'},'state':'open','draft':False,'merged':False}
    state['prs']=[pr]
    if name=='track_stale':pr['body']='Runner task ID: old\nRunner commit: abc';pr['state']='closed'
    elif name=='track_closed':issue['labels']=[{'name':'Your QA'}];pr['state']='closed'
    elif name=='track_merged':issue['labels']=[{'name':'Your QA'}];pr.update(state='closed',merged=True);issue['state']='closed'
    elif name=='track_running':task['status']='running'
    elif name=='track_approved':issue['labels']=[{'name':'Approved'}]
    elif name=='upsert':pr['body']='Runner task ID: old\nRunner commit: oldsha'
 if name.startswith('review_'):
  task['specification']='Acceptance Criteria:\n1. Negative amounts must be clamped to zero.\n2. Add a regression test.'
  if name=='review_done':issue.update(state='closed',labels=[{'name':'Done'}]);state['prs'][0].update(state='closed',merged=True)
  elif name=='review_missing_patch':state['files'][0].pop('patch')
  elif name=='review_large':state['files']=[{'filename':f'smartbudget/file{i}.py','status':'modified','patch':'+'+'x'*5000} for i in range(100)]
  elif name=='review_pagination':state['comments']['9002']=[{**spec,'id':i,'body':'Old discussion'} for i in range(100)]
  elif name=='review_existing':state['comments']['9002']=[{**spec,'id':50,'body':'<!-- FACTORY-AI-REVIEW commit:abc -->\nExisting review'}]
 return state

@app.route('/scenario/<name>',methods=['POST'])
def scenario(name):return jsonify(reset(name))
@app.post('/control')
def control():
 data=request.json; issue=state['issues'][0]
 if 'label' in data:issue['labels']=[{'name':data['label']}]
 if 'extra_labels' in data:issue['labels'] += [{'name':x} for x in data['extra_labels']]
 if 'files' in data:state['files']=data['files']
 if 'command' in data:
  state['sequence']+=1
  state['comments']['9001'].append({'id':state['sequence'],'user':{'login':'Issa1011'},
    'issue_url':BASE+'/repos/'+REPO+'/issues/9001','body':data['command']})
 if 'task_status' in data:
  task=state['tasks'][-1];task['status']=data['task_status']
  if data['task_status']=='failed':task.update(error='Controlled chain failure',result=None)
  elif data['task_status']=='completed':
   commit='commit-'+str(len(state['tasks']))
   task.update(error=None,result={'pushed':True,'commit_hash':commit,'branch':'issue-9001','message':'Fixture implementation','tests':{'returncode':0,'stdout':'fixture passed','timed_out':False}})
   for p in state['prs']:p['head']['sha']=commit
 if data.get('merge'):
  state['prs'][0].update(state='closed',merged=True);issue['state']='closed'
 if 'review_mode' in data:state['review_mode']=data['review_mode']
 if 'new_commit' in data:
  state['tasks'][-1]['result']['commit_hash']=data['new_commit'];state['prs'][0]['head']['sha']=data['new_commit']
 return jsonify(state)
@app.get('/state')
def get_state():return jsonify(state)
@app.get('/health')
def health():return jsonify(status='ok')
@app.route('/tasks',methods=['GET','POST'])
def tasks():
 if request.method=='GET':return jsonify(state['tasks'])
 body=request.json;state['calls'].append({'path':'/tasks','body':body})
 existing=next((t for t in state['tasks'] if t.get('request_id')==body.get('request_id')),None)
 if existing:return jsonify(existing)
 previous=next((t for t in state['tasks'] if t['task_id']==body.get('previous_task_id')),None)
 task={**body,'task_id':'new-attempt' if not any(t['task_id'].startswith('new-attempt') for t in state['tasks']) else 'new-attempt-'+str(len(state['tasks'])+1),'status':'queued','request_payload':body}
 if previous:previous['resumed_by']=task['task_id']
 state['tasks'].append(task);return jsonify(task),202
@app.post('/tasks/<tid>/drop')
def drop(tid):
 task=next(t for t in state['tasks'] if t['task_id']==tid);task['status']='dropped';return jsonify(task)
@app.post('/metrics/events')
def metric_event():
 event=request.json
 if not any(e['event_id']==event['event_id'] for e in state['metrics']):state['metrics'].append(event)
 return jsonify(recorded=True)
@app.post('/repos/'+REPO+'/issues/<int:number>/labels')
def add_labels(number):
 item=next(i for i in state['issues']+state['prs'] if i['number']==number)
 labels=item.setdefault('labels',[])
 for name in request.json['labels']:
  if not any(l['name']==name for l in labels):labels.append({'name':name})
 return jsonify(labels)
@app.post('/api/generate')
def ollama():
 if request.json.get('system','').startswith('You are a non-authoritative static code reviewer'):
  state['review_calls'].append(request.json)
  mode=state.get('review_mode')
  if mode=='review_timeout':
   import time
   time.sleep(2)
  if mode=='review_failure':return jsonify(error='Private failure detail must not be published'),500
  if mode=='review_invalid':return jsonify(done=True,response='not JSON')
  if mode=='review_stale':state['prs'][0]['head']['sha']='changed-during-review'
  if mode=='review_closed':state['prs'][0].update(state='closed',merged=True)
  if mode=='review_real':
   import urllib.request
   req=urllib.request.Request('http://127.0.0.1:11434/api/generate',data=json.dumps(request.json).encode(),headers={'Content-Type':'application/json'})
   return jsonify(json.load(urllib.request.urlopen(req,timeout=125)))
  result={'satisfied':[{'criterion':'Negative amounts clamped to zero','file':'smartbudget/example.py','evidence':'+return max(amount, 0)','reason':'The added line clamps the result; static inference only.'}], 'possible_gaps':['No regression test is present in the supplied diff.'],'uncertainties':['Runtime behavior has not been tested by this reviewer.']}
  if mode=='review_claim':result['uncertainties']=['I ran pytest and all tests passed.']
  if mode=='review_test_claim':result['satisfied'][0].update(criterion='Add a regression test',reason='This production change adds a regression test.')
  if mode=='review_unsupported':result['satisfied'][0]['evidence']='invented code'
  if mode=='review_large':result['satisfied']=[]
  return jsonify(done=True,response=json.dumps(result))
 if state.get('ollama_error'):return jsonify(error='Controlled Ollama failure'),500
 return jsonify(response='Title: Fixture specification\nObjective: Verify workflow\nOpen Questions: None')
@app.route('/repos/'+REPO+'/issues',methods=['GET'])
def issues():
 label=request.args.get('labels');status=request.args.get('state','open')
 return jsonify([i for i in state['issues'] if (not label or label in [l['name'] for l in i['labels']]) and (status=='all' or i['state']==status)])
@app.route('/repos/'+REPO+'/issues/<int:number>',methods=['GET','PATCH'])
def issue(number):
 item=next(i for i in state['issues']+state['prs'] if i['number']==number)
 if request.method=='PATCH':
  state['calls'].append({'path':request.path,'body':request.json})
  if 'labels' in request.json:item['labels']=[{'name':l} for l in request.json['labels']]
 return jsonify(item)
@app.route('/repos/'+REPO+'/issues/<int:number>/comments',methods=['GET','POST'])
def comments(number):
 items=state['comments'][str(number)]
 if number==9002 and state.get('review_mode')=='review_comments_error':return jsonify(error='Fixture GitHub error'),500
 if request.method=='GET':return jsonify(items)
 state['sequence']+=1
 c={'id':state['sequence'],'body':request.json['body'],'user':{'login':'Issa1011'},'issue_url':BASE+'/repos/'+REPO+'/issues/'+str(number)}
 items.append(c);state['calls'].append({'path':request.path,'body':request.json})
 if number==9002 and state.get('review_mode')=='review_race':
  items.append({**c,'id':c['id']-1,'body':'<!-- FACTORY-AI-REVIEW commit:abc -->\nEarlier reservation'})
 return jsonify(c),201
@app.route('/repos/'+REPO+'/issues/comments/<int:comment_id>',methods=['PATCH','DELETE'])
def edit_comment(comment_id):
 items=state['comments']['9002'];comment=next(c for c in items if c['id']==comment_id)
 if state.get('review_mode')=='review_publish_failure':return jsonify(error='Fixture publication failure'),500
 state['calls'].append({'path':request.path,'body':request.json if request.method=='PATCH' else {}})
 if request.method=='DELETE':items.remove(comment);return '',204
 comment['body']=request.json['body'];return jsonify(comment)
@app.get('/repos/'+REPO+'/pulls/<int:number>/files')
def pr_files(number):
 if state.get('review_mode')=='review_diff_failure':return jsonify(error='Fixture diff unavailable'),500
 page=int(request.args.get('page',1));size=int(request.args.get('per_page',100))
 return jsonify(state['files'][(page-1)*size:page*size])
@app.route('/repos/'+REPO+'/pulls',methods=['GET','POST'])
def prs():
 if request.method=='GET':return jsonify([p for p in state['prs'] if request.args.get('state','all')=='all' or p['state']==request.args['state']])
 p={**request.json,'number':9002,'state':'open','draft':False,'merged':False,'head':{'ref':request.json['head'],'sha':state['tasks'][-1]['result']['commit_hash'],'repo':{'full_name':REPO}},'base':{'ref':'main'}};state['prs'].append(p);return jsonify(p)
@app.route('/repos/'+REPO+'/pulls/<int:number>',methods=['GET','PATCH'])
def pr(number):
 p=next(p for p in state['prs'] if p['number']==number)
 if request.method=='PATCH':p.update(request.json)
 return jsonify(p)

def export(directory,review_timeout=None):
 directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
 for file in (Path(__file__).resolve().parents[1]/'workflows').glob('*.json'):
  w=json.loads(file.read_text());w['id']='qa-'+file.stem;w['name']='QA '+file.stem;w['active']=False
  w.pop('activeVersion',None);w.pop('activeVersionId',None)
  for n in w['nodes']:
   p=n['parameters'];n.pop('credentials',None)
   if n['type']=='n8n-nodes-base.scheduleTrigger':n.update(type='n8n-nodes-base.manualTrigger',typeVersion=1,parameters={})
   elif n['type']=='n8n-nodes-base.github':
    resource=p.get('resource','issue');op=p.get('operation','create');url=BASE+'/repos/'+REPO;method='GET';body=None
    if resource=='repository':
     filters=p.get('getRepositoryIssuesFilters',{}) if op!='getPullRequests' else p.get('getRepositoryPullRequestsFilters',{})
     from urllib.parse import urlencode
     url+=('/pulls' if op=='getPullRequests' else '/issues')+'?'+urlencode(filters)
    elif resource=='pullRequest':
     url+='/pulls';method='POST';body={k:p[k] for k in ['base','head','title','body']}
    else:
     num=p['issueNumber'];expr=num[3:-2].strip() if isinstance(num,str) and num.startswith('={{') else str(num)
     url='={{ '+json.dumps(url+'/issues/')+' + ('+expr+')'+(' + "/comments"' if op=='createComment' else '')+' }}'
     if op=='edit':
      method='PATCH';labels=p.get('editFields',{}).get('labels',[])
      body={'labels':'={{ ('+labels[3:-2].strip()+').map(x=>x.label) }}' if isinstance(labels,str) else [i['label'] for i in labels]}
     elif op=='createComment':method='POST';body={'body':p['body']}
    params={'method':method,'url':url,'options':{}}
    if body is not None:
     def js(v):
      if isinstance(v,str) and v.startswith('={{'):return '('+v[3:-2].strip()+')'
      return json.dumps(v)
     params.update(sendBody=True,specifyBody='json',jsonBody='={{ ({'+','.join(json.dumps(k)+':'+js(v) for k,v in body.items())+'}) }}')
    n.update(type='n8n-nodes-base.httpRequest',typeVersion=4.2,parameters=params)
   elif n['type']=='n8n-nodes-base.httpRequest':
    for key in ['authentication','nodeCredentialType','genericAuthType']:p.pop(key,None)
    p['url']=p['url'].replace('https://api.github.com',BASE).replace('http://host.docker.internal:8000',BASE).replace('http://host.docker.internal:11434',BASE)
    if review_timeout is not None and n['name']=='Ollama advisory review':p['options']['timeout']=review_timeout
  (directory/file.name).write_text(json.dumps(w))
if __name__=='__main__':
 if len(sys.argv)>1 and sys.argv[1]=='export':export(sys.argv[2],int(sys.argv[3]) if len(sys.argv)>3 else None)
 else:reset('start');app.run(host='0.0.0.0',port=8818)

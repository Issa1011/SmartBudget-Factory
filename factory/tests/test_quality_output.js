const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const workflow=JSON.parse(fs.readFileSync(path.join(__dirname,'../workflows/collect-runner-results.json')));
const code=name=>new Function('$input','$',workflow.nodes.find(n=>n.name===name).parameters.jsCode);
const context={pr_number:9002,issue_number:9001,sha:'abc',base_sha:'base'};
const lookup=()=>({itemMatching:()=>({json:context})});
const evaluate=pages=>code('Evaluate quality changes')({all:()=>pages.map(json=>({json}))},lookup);
const files=body=>evaluate([{statusCode:200,body}]);

test('new tests and renaming a production file into a new test do not flag',()=>{
 assert.deepEqual(files([{filename:'smartbudget/test_new.py',status:'added'}]),[]);
 assert.deepEqual(files([{filename:'smartbudget/test_new.py',previous_filename:'smartbudget/helper.py',status:'renamed'}]),[]);
});
test('existing tests and both sides of .github renames flag',()=>{
 for(const status of ['modified','removed','renamed']){
  assert.equal(files([{filename:'smartbudget/tests/test_old.py',status}]).length,1);
 }
 assert.equal(files([{filename:'smartbudget/helper.py',previous_filename:'smartbudget/test_old.py',status:'renamed'}]).length,1);
 for(const status of ['added','copied','modified','removed','renamed']){
  assert.equal(files([{filename:'.github/CODEOWNERS',status}]).length,1);
 }
 assert.equal(files([{filename:'smartbudget/config.yml',previous_filename:'.github/config.yml',status:'renamed'}]).length,1);
});
test('all pages are inspected and the API limit is explicitly incomplete',()=>{
 const clean=Array.from({length:100},(_,i)=>({filename:'smartbudget/file'+i+'.py',status:'modified'}));
 assert.equal(evaluate([{statusCode:200,body:clean},{statusCode:200,body:[{filename:'smartbudget/test_last.py',status:'removed'}]}]).length,1);
 assert.match(files(Array(3000).fill(clean[0]))[0].json.warning,/inspection incomplete/);
});
test('API failure conservatively flags an incomplete inspection',()=>{
 assert.match(evaluate([{error:'fixture failure'}])[0].json.warning,/inspection incomplete/);
});
test('stale or closed PR never publishes a warning for the previous head',()=>{
 const check=code('Keep current quality warning');
 const run=pr=>check({all:()=>[{json:pr}]},lookup);
 assert.equal(run({state:'open',head:{sha:'abc'},base:{sha:'base'}}).length,1);
 assert.deepEqual(run({state:'closed',head:{sha:'abc'},base:{sha:'base'}}),[]);
 assert.deepEqual(run({state:'open',head:{sha:'new'},base:{sha:'base'}}),[]);
 assert.deepEqual(run({state:'open',head:{sha:'abc'},base:{sha:'new'}}),[]);
});
test('conftest.py flags in any location, also when added',()=>{
 for(const filename of ['conftest.py','smartbudget/conftest.py','smartbudget/tests/conftest.py']){
  for(const status of ['added','modified','removed']){
   assert.equal(files([{filename,status}]).length,1,filename+' '+status);
  }
 }
 assert.equal(files([{filename:'smartbudget/helper.py',previous_filename:'smartbudget/conftest.py',status:'renamed'}]).length,1);
 assert.deepEqual(files([{filename:'smartbudget/my_conftest.py',status:'added'}]),[]);
});
test('PR description section lists the flagged files between markers',()=>{
 const [{json}]=files([{filename:'smartbudget/conftest.py',status:'modified'},{filename:'smartbudget/tests/test_<x>.py',status:'removed'}]);
 assert.match(json.section,/^<!-- FACTORY-FLAGGED-SECTION -->\n### Flagged/);
 assert.match(json.section,/<!-- \/FACTORY-FLAGGED-SECTION -->$/);
 assert.match(json.section,/may have made the tests pass by changing the tests/);
 assert.ok(json.section.includes('- "smartbudget/conftest.py" (modified)'));
 assert.ok(json.section.includes('- "smartbudget/tests/test_&lt;x&gt;.py" (removed)'));
});
test('PR description keeps owner text, replaces an old section and skips unchanged bodies',()=>{
 const prepare=code('Prepare flagged PR description');
 const section='<!-- FACTORY-FLAGGED-SECTION -->\nnew list\n<!-- /FACTORY-FLAGGED-SECTION -->';
 const run=body=>prepare({all:()=>[{json:{pr_number:9002,section}}]},()=>({itemMatching:()=>({json:{body}})}));
 assert.equal(run('Closes #9001\nRunner task ID: current')[0].json.body,'Closes #9001\nRunner task ID: current\n\n'+section);
 const old='Closes #9001\n\n<!-- FACTORY-FLAGGED-SECTION -->\nold list\n<!-- /FACTORY-FLAGGED-SECTION -->\nOwner note';
 assert.equal(run(old)[0].json.body,'Closes #9001\n\nOwner note\n\n'+section);
 assert.deepEqual(run('Closes #9001\n\n'+section),[]);
 assert.equal(run(null)[0].json.body,section);
});

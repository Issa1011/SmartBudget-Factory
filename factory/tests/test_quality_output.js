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

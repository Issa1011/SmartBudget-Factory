// Exercise the exported formatter itself: escaping must preserve quoted code.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const workflow=JSON.parse(fs.readFileSync(path.join(__dirname,'../workflows/collect-runner-results.json'),'utf8'));
const format=new Function('$input','$',workflow.nodes.find(n=>n.name==='Format advisory result').parameters.jsCode);
test('PR evidence preserves array indexing, operators and file names when escaped',()=>{
 const evidence='+return items[0] * rate_per_unit';
 const file='smartbudget/unit_price.py';
 const context={sha:'abc',marker:'<!-- FACTORY-AI-REVIEW commit:abc -->',can_review:true,specification:'Calculate unit price',changes:[{file,patch:evidence}],limitations:[]};
 const response={statusCode:200,body:{done:true,response:JSON.stringify({satisfied:[{criterion:'Calculate unit price',file,evidence,reason:'Static inference only.'}],possible_gaps:[],uncertainties:[]})}};
 const result=format({all:()=>[{json:response}]},()=>({itemMatching:()=>({json:context})}))[0].json.review_body;
 assert.ok(result.includes('items\\[0\\] \\* rate\\_per\\_unit'));
 assert.ok(result.includes('smartbudget/unit\\_price.py'));
 assert.ok(!result.includes('Review unavailable'));
});

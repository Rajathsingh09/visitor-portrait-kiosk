// Exercise the actual page handlers with a fake clipboard; no real clipboard or network.
const fs=require('node:fs'), vm=require('node:vm'), assert=require('node:assert/strict');
const nodes=new Map();
function element(id){
  if(!nodes.has(id))nodes.set(id,{value:'',checked:false,disabled:false,hidden:false,textContent:'',listeners:{},
    addEventListener(type,fn){this.listeners[type]=fn;},focus(){this.focused=true;}});
  return nodes.get(id);
}
const context=vm.createContext({document:{getElementById:element,querySelectorAll:()=>[]},
  navigator:{clipboard:{readText:async()=> '  fake-key-for-paste-test  '}},
  fetch:async()=>({ok:false,json:async()=>({error:'Startup intentionally offline for this test'})}),
  setTimeout,URL,console});
vm.runInContext(fs.readFileSync('web/style-test.js','utf8'),context);
(async()=>{
  await element('pasteKey').listeners.click();
  assert.equal(element('key').value,'fake-key-for-paste-test');
  assert.equal(element('key').focused,true);
  assert.match(element('keyStatus').textContent,/pasted and hidden/);
  context.navigator.clipboard.readText=async()=>{throw new Error('Permission denied');};
  await element('pasteKey').listeners.click();
  assert.match(element('keyStatus').textContent,/desktop dialog/);
  vm.runInContext('updateRequests()',context);
  assert.equal(element('key').disabled,false,'Key entry must remain editable even with no API calls selected');
  element('paper').value='A5';element('orientation').value='portrait';element('coverage').value='0.7';
  vm.runInContext(`sourceMatchesSaved=true;
    catalog={styles:[{id:'ascii',ai_prompt:'original ascii recipe'}]};
    currentResult={layout:{paper:'A5',orientation:'portrait',coverage:0.7},
      variants:[{name:'ai-ascii',ai_prompt:'original ascii recipe'}]};`,context);
  assert.equal(vm.runInContext("readyVariant('ai','ascii')",context),true,'Restored original prompts must not trigger duplicate paid requests');
  vm.runInContext("currentResult.variants[0].ai_prompt='enhanced ascii recipe'",context);
  assert.equal(vm.runInContext("readyVariant('ai','ascii')",context),false,'Enhanced output is stale after reverting the prompt');
  console.log('Passed: paste, denied-clipboard fallback, editable key field, restored prompt reuse. No real clipboard or API used.');
})().catch(error=>{console.error(error);process.exitCode=1;});

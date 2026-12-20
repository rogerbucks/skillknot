window.__calls=[];
(function(){
 var store={},subs={};
 function emit(c){(subs[c]||[]).forEach(function(cb){cb({docs:Object.keys(store[c]||{}).map(function(id){return {id:id,data:function(){return JSON.parse(JSON.stringify(store[c][id]))}}})})})}
 function doc(path){var p=path.split('/'),c=p[0],id=p[1];store[c]=store[c]||{};return {
  set:function(o){store[c][id]=JSON.parse(JSON.stringify(o));setTimeout(function(){emit(c)});return Promise.resolve()},
  update:function(o){Object.assign(store[c][id],o);setTimeout(function(){emit(c)});return Promise.resolve()},
  delete:function(){delete store[c][id];setTimeout(function(){emit(c)});return Promise.resolve()}}}
 window.__store=store;window.__emit=emit;
 store.topics={t1:{name:'Test topic',createdAt:1,w5:{}}};
 store.items={i1:{topic:'t1',kind:'framework',ref:'F1',name:'NIST CSF',code:'CSF',status:'not checked'}};
 var db={doc:doc,collection:function(c){return {onSnapshot:function(cb){subs[c]=subs[c]||[];subs[c].push(cb);setTimeout(function(){emit(c)});return function(){}}}}};
 var sample=function(msgs,opts){window.__calls.push({msgs:msgs,tools:(opts.tools||[]).map(function(t){return t.name})});
  var tools={};(opts.tools||[]).forEach(function(t){tools[t.name]=t});
  var txt=typeof msgs==='string'?msgs:msgs[msgs.length-1].content;
  if(/You check a rule set/.test(txt))return Promise.resolve({text:JSON.stringify({summary:'One conflict.',findings:[{severity:'High',rules:['10','24'],issue:'Rule 10 and rule 24 disagree on internal pages.',test:'Rule 10 says every page; rule 24 says internal pages only.',suggestion:'Internal pages appear only in internal navigation.',kind:'finding'}]})});
  var m=/note ([a-z0-9]+)\)/.exec(txt);
  if(tools.derive_item&&m)return Promise.all([tools.derive_item.execute({noteId:m[1],kind:'document',name:'ISO 27001',code:'ISO/IEC 27001'}),tools.derive_item.execute({noteId:m[1],kind:'framework',name:'CCM',code:'CCM'})]).then(function(r){return {text:'Added ISO 27001 beside your note. '+r}});
  if(tools.get_model&&/model check/.test(txt))return Promise.all([tools.get_model.execute({}),tools.add_relationship.execute({from:'NIST CSF',label:'supersedes',to:'Fluff policy'}),tools.add_relationship.execute({from:'NIST CSF',label:'maps to',to:'Fluff policy'})]).then(function(r){var m=JSON.parse(r[0]);return {text:'kinds '+m.kinds.length+'; verbs '+m.verbs.length+'; strengths '+m.mappingStrengths.map(function(x){return x.id}).join(',')+' | '+r[1]+' | '+r[2]}});
  return Promise.resolve({text:'Nothing to add.'})};
 var user={id:function(){return Promise.resolve('u1')},profiles:function(ids){var o={};ids.forEach(function(i){o[i]={name:i==='u2'?'Sam':'Alex'}});return Promise.resolve(o)}};
 window.__saved=[];var downloads={save:function(r){window.__saved.push({filename:r.filename,data:String(r.data)});return Promise.resolve({status:'saved'})}};
 window.claude={use:function(n){return Promise.resolve(n==='db'?db:(n==='user'?user:(n==='downloads'?downloads:sample)))}};
})();

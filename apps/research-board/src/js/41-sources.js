/* ---------- workspace data sources (stream G) ---------- */
// A workspace can start from what the owner already has: an Obsidian vault folder, web pages,
// or a third-party app through the viewer's own connectors. Each source keeps its filters
// (sub-folders, tags, words) and imports into Master data as not checked, with a link back to
// where each record came from. Re-running updates what changed and never makes anything official.
var FEED_TYPES=[['obsidian','Obsidian vault (choose the folder)'],['web','Web pages'],['connector','An app through your connectors']];
function feedsHere(){return (S.feeds||[]).filter(function(f){return T&&f.topic===T.id})}
function csv(v){return String(v||'').split(',').map(function(x){return x.trim()}).filter(Boolean)}
function feedForm(fd){
 var c=(fd&&fd.config)||{},fl=(fd&&fd.filters)||{};
 openForm(fd?'Edit data source':'Add a data source',[
  {id:'name',label:'Name',value:fd?fd.name:'',placeholder:'My standards vault'},
  {id:'type',label:'Type',type:'select',options:FEED_TYPES,value:fd?fd.type:'obsidian'},
  {id:'kind',label:'Import as',type:'select',options:KINDS.map(function(k){return [k[0],k[1]]}),value:fd?fd.kind:'term',hint:'A note\'s own "kind" or "type" property wins when it names a kind in this workspace.'},
  {id:'folders',label:'Obsidian: only these sub-folders',value:(fl.folders||[]).join(', '),placeholder:'Research/Standards, Glossary',hint:'Comma-separated, from the vault root. Empty means the whole vault.'},
  {id:'exclude',label:'Obsidian: leave out these sub-folders',value:(fl.exclude||[]).join(', '),placeholder:'Daily, Templates'},
  {id:'tags',label:'Only notes with any of these tags',value:(fl.tags||[]).join(', '),placeholder:'standard, framework'},
  {id:'words',label:'Only records containing these words',value:(fl.words||[]).join(', ')},
  {id:'urls',label:'Web: page addresses, one per line',type:'textarea',value:(c.urls||[]).join('\n')},
  {id:'ask',label:'Web or app: what to pick out',value:c.ask||'',placeholder:'Standards, frameworks and key terms'},
  {id:'server',label:'App: connector name',value:c.server||'',placeholder:'Notion'},
  {id:'tool',label:'App: tool name',value:c.tool||'',placeholder:'search'},
  {id:'args',label:'App: tool input (JSON), the saved view or search',type:'textarea',value:c.args?JSON.stringify(c.args):'',placeholder:'{"query":"standards"}'},
  {id:'refresh',label:'Refresh',type:'select',options:[['manual','When I run it'],['daily','Remind me daily'],['weekly','Remind me weekly']],value:fd?fd.refresh:'manual'}],'Save',function(v){
  if(!v.name)throw new Error('Name the source.');
  var urls=String(v.urls||'').split('\n').map(function(x){return x.trim()}).filter(Boolean).slice(0,10);
  if(v.type==='web'){if(!urls.length)throw new Error('Give at least one page address.');if(urls.some(function(u){return !/^https:\/\//.test(u)}))throw new Error('Page addresses must start with https://');}
  var args={};if(v.type==='connector'){if(!v.server||!v.tool)throw new Error('Give the connector and tool names.');if(v.args){try{args=JSON.parse(v.args)}catch(e){throw new Error('The tool input must be JSON.')}}}
  var o={topic:T.id,name:v.name,type:v.type,kind:v.kind,refresh:v.refresh,filters:{folders:csv(v.folders),exclude:csv(v.exclude),tags:csv(v.tags).map(function(t){return t.replace(/^#/,'').toLowerCase()}),words:csv(v.words).map(function(w){return w.toLowerCase()})},
   config:{urls:urls,ask:v.ask,server:v.server,tool:v.tool,args:args,vault:c.vault||''},lastRun:fd?fd.lastRun||0:0,lastCount:fd?fd.lastCount||0:0,createdAt:fd?fd.createdAt:now()};
  return put('feeds',fd?fd.id:uid(),o);
 });
}
// --- Obsidian ---
function parseNote(path,text){
 var fm={},body=text,m=/^---\r?\n([\s\S]*?)\r?\n---\r?\n?/.exec(text);
 if(m){body=text.slice(m[0].length);var key='';m[1].split(/\r?\n/).forEach(function(l){var kv=/^([A-Za-z0-9_-]+):\s*(.*)$/.exec(l);if(kv){key=kv[1].toLowerCase();var val=kv[2].trim();if(/^\[.*\]$/.test(val))fm[key]=val.slice(1,-1).split(',').map(function(x){return x.trim().replace(/^["']|["']$/g,'')}).filter(Boolean);else fm[key]=val.replace(/^["']|["']$/g,'')}else{var li=/^\s*-\s+(.*)$/.exec(l);if(li&&key){if(!Array.isArray(fm[key]))fm[key]=fm[key]?[fm[key]]:[];fm[key].push(li[1].trim().replace(/^["']|["']$/g,''))}}})}
 var tags=[].concat(fm.tags||[]).map(function(t){return String(t).replace(/^#/,'').toLowerCase()});(body.match(/(^|\s)#([A-Za-z][\w\/-]*)/g)||[]).forEach(function(t){tags.push(t.trim().slice(1).toLowerCase())});
 var links=[];body.replace(/\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]/g,function(_,t){links.push(t.trim());return _});
 var file=path.split('/').pop().replace(/\.md$/i,''),paras=body.replace(/^#.*$/mg,'').replace(/(^|\s)#[A-Za-z][\w\/-]*/g,'$1').split(/\n\s*\n/).map(function(p){return p.replace(/\s+/g,' ').trim()}).filter(Boolean);
 return {path:path,title:str(fm.title)||file,file:file,fm:fm,tags:tags,links:links,first:paras[0]||'',body:body};
}
function inFolders(path,fl){var p=path.split('/').slice(1).join('/');var dir=p.split('/').slice(0,-1).join('/');
 var under=function(list){return list.some(function(f){f=f.replace(/^\/|\/$/g,'');return dir===f||dir.indexOf(f+'/')===0})};
 if(fl.exclude&&fl.exclude.length&&under(fl.exclude))return false;return !(fl.folders&&fl.folders.length)||under(fl.folders)}
function passes(n,fl){if(fl.tags&&fl.tags.length&&!n.tags.some(function(t){return fl.tags.indexOf(t)>=0||fl.tags.some(function(x){return t.indexOf(x+'/')===0})}))return false;
 if(fl.words&&fl.words.length){var t=(n.title+' '+n.body).toLowerCase();if(!fl.words.some(function(w){return t.indexOf(w)>=0}))return false}return true}
function hashOf(s){var h=0;s=String(s);for(var i=0;i<s.length;i++){h=(h*31+s.charCodeAt(i))|0}return String(h)}
function importNotes(fd,files){
 var vault=files.length?String(files[0].webkitRelativePath||files[0].name).split('/')[0]:'';
 var md=files.filter(function(f){return /\.md$/i.test(f.name)&&inFolders(f.webkitRelativePath||('x/'+f.name),fd.filters||{})});
 return Promise.all(md.map(function(f){return f.text().then(function(t){return parseNote(f.webkitRelativePath||('x/'+f.name),t)})})).then(function(notes){
  notes=notes.filter(function(n){return passes(n,fd.filters||{})}).slice(0,500);
  return upsertRecords(fd,notes.map(function(n){var k=kindIds().indexOf(String(n.fm.kind||n.fm.type||'').toLowerCase())>=0?String(n.fm.kind||n.fm.type).toLowerCase():fd.kind;
   return {ref:'obsidian://open?vault='+encodeURIComponent(vault)+'&file='+encodeURIComponent(n.path.split('/').slice(1).join('/').replace(/\.md$/i,'')),kind:k,name:n.title,code:str(n.fm.code),owner:str(n.fm.owner),version:str(n.fm.version),definition:str(n.fm.definition)||trunc(n.first,400),aka:akaList(n.fm.aliases||n.fm.aka),url:/^https:\/\//.test(str(n.fm.source||n.fm.url))?str(n.fm.source||n.fm.url):'',note:'From Obsidian: '+n.path,file:n.file,links:n.links,hash:hashOf(n.title+'|'+n.body+'|'+JSON.stringify(n.fm))}}),{vault:vault});
 });
}
// --- shared: write imported records, update changed ones, link wikilinks ---
function upsertRecords(fd,recs,extra){
 var byRef={};I.forEach(function(i){if(i.ext&&i.ext.feed===fd.id)byRef[i.ext.ref]=i});
 var cnt={},added=0,changed=0,same=0,jobs=[],idOf={};
 KINDS.forEach(function(k){cnt[k[0]]=I.filter(function(i){return i.kind===k[0]}).reduce(function(m,i){return Math.max(m,parseInt(String(i.ref).replace(/^[A-Z]+/,''),10)||0)},0)});
 recs.forEach(function(r){var old=byRef[r.ref]||null;
  if(!old){var dup=findItem(r.name);if(dup){idOf[r.file||r.name]=dup.id;same++;return}}
  if(old&&old.ext.hash===r.hash){idOf[r.file||r.name]=old.id;same++;return}
  var pre=(KINDS.filter(function(k){return k[0]===r.kind})[0]||KINDS[0])[2],id=old?old.id:uid();idOf[r.file||r.name]=id;
  var o={topic:T.id,kind:r.kind,ref:old?old.ref:pre+(++cnt[r.kind]),name:r.name,code:r.code||'',owner:r.owner||'',version:r.version||'',asOf:r.asOf||'',url:r.url||'',impact:old?old.impact:'Medium',status:'not checked',key:old?!!old.key:false,own:false,note:r.note,definition:r.definition||'',aka:r.aka||[],f:old?old.f||{}:{},ext:{feed:fd.id,ref:r.ref,hash:r.hash,at:today()},fromFeed:fd.id,createdAt:old?old.createdAt:now()};
  if(old)changed++;else added++;jobs.push(put('items',id,o));if(o.url)jobs.push(addSource(o.url,o.name,o.owner,'linked'));
 });
 var links=0;recs.forEach(function(r){var a=idOf[r.file||r.name];(r.links||[]).forEach(function(t){var b=idOf[t]||(findItem(t)||{}).id;if(!a||!b||a===b)return;if(R.some(function(x){return x.from===a&&x.to===b}))return;links++;jobs.push(put('relations',uid(),{topic:T.id,from:a,to:b,label:'references',status:'my link',note:'linked in the source',why:'The source note links to it.',by:'import',createdAt:now()}))})});
 return Promise.all(jobs).then(function(){var cfg=Object.assign({},fd.config||{},extra||{});return patch('feeds',fd.id,{lastRun:now(),lastCount:added+changed,config:cfg,lastResult:added+' new, '+changed+' changed, '+same+' unchanged or already here, '+links+' links'})}).then(function(){toast(fd.name+': '+added+' new, '+changed+' changed, '+links+' links. All not checked.')});
}
// --- web and app: Claude picks out records from what the source returns ---
var FEED_SCHEMA='{"items":[{"kind":"one of the workspace kinds","name":"name first","code":"","owner":"","version":"","definition":"plain English, one sentence","aka":["other names"],"url":"https://... where it is stated"}]}';
function extractRecords(fd,content,web){
 var p='Pick out '+(fd.config.ask||'the key standards, frameworks and terms')+' from '+(web?'this page: '+content:'this data from '+fd.config.server+':\n'+trunc(content,12000))+'\nWorkspace kinds: '+kindIds().join(', ')+'. Only what the source states; no guesses. At most 20 records. Return ONLY JSON: '+FEED_SCHEMA;
 return S.sample(p,{webSearch:!!web,modelTier:'default',cache:false}).then(function(res){var d=parseJson(res.text)||{};
  return arr(d.items).slice(0,20).map(function(x){var nm=str(x&&x.name);var k=kindIds().indexOf(str(x&&x.kind))>=0?str(x.kind):fd.kind;var u=str(x&&x.url);
   return {ref:(web?content:fd.config.server+':'+fd.config.tool)+'#'+nm.toLowerCase(),kind:k,name:nm,code:str(x&&x.code),owner:str(x&&x.owner),version:str(x&&x.version),definition:str(x&&x.definition),aka:akaList(x&&x.aka),url:/^https:\/\//.test(u)?u:(web?content:''),note:'From '+fd.name+(web?': '+content:''),hash:hashOf(JSON.stringify(x))}}).filter(function(r){return r.name&&passes({title:r.name,body:r.definition||'',tags:[]},Object.assign({},fd.filters,{tags:[]}))});
 });
}
function runFeed(fd){
 if(fd.type==='obsidian'){var inp=h('input',{type:'file',multiple:true,webkitdirectory:true,style:'display:none'});document.body.append(inp);
  return new Promise(function(ok,no){inp.onchange=function(){var fs=[].slice.call(inp.files||[]);inp.remove();if(!fs.length)return ok();importNotes(fd,fs).then(ok,no)};inp.click()})}
 if(!S.sample)return Promise.reject(new Error('Claude is not available here, so web and app sources cannot run.'));
 if(fd.type==='web')return fd.config.urls.reduce(function(p,u){return p.then(function(all){return extractRecords(fd,u,true).then(function(r){return all.concat(r)})})},Promise.resolve([])).then(function(recs){recs.forEach(function(r){if(/^https:\/\//.test(r.url))addSource(r.url,r.name,r.owner,'search')});return upsertRecords(fd,recs)});
 return claude.use('mcp').then(function(mcp){if(!mcp)throw new Error('Your connectors are not available to this app here. The app must declare "'+fd.config.server+'" and you must allow it.');
  return mcp.callTool(fd.config.server,fd.config.tool,fd.config.args||{})}).then(function(res){var c=res&&res.payload!=null?res.payload:res;return extractRecords(fd,typeof c==='string'?c:JSON.stringify(c),false)}).then(function(recs){return upsertRecords(fd,recs)});
}
function feedDue(fd){var d={daily:864e5,weekly:6048e5}[fd.refresh];return !!d&&(!fd.lastRun||now()-fd.lastRun>d)}
VIEWS.feeds=function(){
 if(!T)return noTopic();
 var fs=feedsHere(),root=h('div',{class:'stack'}),n=I.filter(function(i){return i.fromFeed}).length;
 root.append(sec('Data sources',h('p',{class:'sowhat',text:'Start this workspace from what you already have. Everything imported lands in Master data as not checked, with a link back to where it came from. Only your Confirm makes anything official.'+(n?' '+n+' items came from sources so far.':'')}),
  h('div',{class:'row'},btn('Add a data source',function(){feedForm()})),
  fs.length?tbl(['Source','Filters','Last run',''],fs.map(function(fd){var fl=fd.filters||{};return h('tr',{'data-id':fd.id},td(h('b',{text:fd.name}),h('div',{class:'small mute',text:(FEED_TYPES.filter(function(t){return t[0]===fd.type})[0]||['',''])[1]+' \u2192 '+fd.kind}),feedDue(fd)?h('span',{class:'pill todo',text:'Refresh due'}):null),
   td([fl.folders&&fl.folders.length?'Folders: '+fl.folders.join(', '):'',fl.exclude&&fl.exclude.length?'Not: '+fl.exclude.join(', '):'',fl.tags&&fl.tags.length?'Tags: '+fl.tags.join(', '):'',fl.words&&fl.words.length?'Words: '+fl.words.join(', '):'',fd.type==='web'?(fd.config.urls||[]).length+' page(s)':'',fd.type==='connector'?fd.config.server+' / '+fd.config.tool:''].filter(Boolean).join('; ')||'Everything'),
   td(fd.lastRun?new Date(fd.lastRun).toLocaleString():'Never',fd.lastResult?h('div',{class:'small mute',text:fd.lastResult}):null),
   td(h('div',{class:'acts'},btn(fd.type==='obsidian'?'Choose folder and import':'Run',guard(function(){return runFeed(fd)}),'primary'),btn('Edit',function(){feedForm(fd)}),btn('Delete',function(){askConfirm('Delete data source','Delete "'+fd.name+'"? Items it imported stay in Master data.','Delete',function(){return del('feeds',fd.id)})},'danger'))))})):h('p',{class:'empty',text:'No data sources yet.'})));
 root.append(sec('How each kind of source works',h('ul',{class:'small'},
  h('li',null,h('b',{text:'Obsidian: '}),'choose the vault folder on this device. Sub-folders, tags and words pick which notes come in. A note\'s title, aliases, first paragraph and properties (code, owner, version, source) fill the record; [[links]] between notes become "references" links. Nothing is uploaded anywhere: the notes are read in this page.'),
  h('li',null,h('b',{text:'Web pages: '}),'Claude reads each page and picks out what you asked for, with the page as the source.'),
  h('li',null,h('b',{text:'Apps: '}),'the app calls one tool of your connector (for example a saved view or search in Notion or Google Drive) with your own sign-in, then Claude picks out the records. The app must list that connector, and you approve it the first time.'))));
 return root;
};

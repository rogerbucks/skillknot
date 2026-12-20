/* ---------- data model (stream O, step 1: defaults as data, read only) ---------- */
// The kinds, relationship verbs and mapping strengths, with plain meanings, so a person
// and Claude read the same model. Per-topic editing comes after private storage (stream P).
var KIND_FIELDS={
 document:{fields:['name','code','owner','version','asOf','url','note'],required:['name'],suggested:['owner','version'],meaning:'A published document or standard, owned by someone, with versions.'},
 framework:{fields:['name','code','owner','version','asOf','url','note'],required:['name'],suggested:['owner'],meaning:'A framework, regime or source that organises requirements or guidance.'},
 term:{fields:['name','code','note'],required:['name'],suggested:['note'],meaning:'A word or phrase the subject uses, with its plain-English meaning.'}
};
var VERB_MODEL={
 'contains':{inverse:'is part of',meaning:'The first holds the second as one of its parts.'},
 'is part of':{inverse:'contains',meaning:'The first is one of the parts of the second.'},
 'maps to':{inverse:'is mapped from',meaning:'The first corresponds to the second in another scheme. Say how closely with a strength.',strength:true},
 'implements':{inverse:'is implemented by',meaning:'The first puts the second into practice.'},
 'supersedes':{inverse:'is superseded by',meaning:'The first replaces the second.',sameKind:true},
 'depends on':{inverse:'is needed by',meaning:'The first needs the second to work or make sense.'},
 'references':{inverse:'is referenced by',meaning:'The first cites the second.'}
};
// The five SKOS mapping relations, in plain English.
var STRENGTHS=[
 ['exact','Exact match','Interchangeable: same meaning in both schemes.'],
 ['close','Close match','Close enough to use in place of each other in most cases.'],
 ['broader','Broader','The target is wider than the source.'],
 ['narrower','Narrower','The target is narrower than the source.'],
 ['related','Related','Linked in meaning, but neither covers the other.']
];
function dataModel(){
 return {
  kinds:KINDS.map(function(k){var m=KIND_FIELDS[k[0]]||{};return {kind:k[0],label:k[1],refPrefix:k[2],meaning:m.meaning||'',fields:m.fields||[],required:m.required||[],suggested:m.suggested||[]}}),
  verbs:VERBS.map(function(v){var m=VERB_MODEL[v]||{};return {verb:v,inverse:m.inverse||'',meaning:m.meaning||'',sameKindOnly:!!m.sameKind,takesStrength:!!m.strength}}),
  extraFields:KINDS.reduce(function(o,k){var x=T?extraFields(k[0]):[];if(x.length)o[k[0]]=x.map(function(f){return {id:f.id,label:f.label,type:f.type,role:f.role,options:f.options}});return o},{}),
  viewNeeds:Object.keys(VIEW_NEEDS).map(function(v){var fit=T?viewFit(v):{ok:false,why:''};return {view:VIEW_NEEDS[v].label,fits:fit.ok,why:fit.why}}),
  mappingStrengths:STRENGTHS.map(function(s){return {id:s[0],label:s[1],meaning:s[2]}}),
  statuses:[['official','Published by the owner and confirmed by the person'],['my link','An unofficial link'],['not checked','Not yet verified at the owner\'s source']].map(function(s){return {status:s[0],meaning:s[1]}}),
  rules:['Only the person\'s Confirm makes anything official.','Relationship labels never imply order.','One fact lives in one place; every other place is a view.']
 };
}
// Warn (never block) when a relationship breaks the model. Returns '' when it fits.
function relCheck(a,b,label,strength){
 var v=String(label||'').toLowerCase().trim(),m=VERB_MODEL[v];
 if(!m)return 'The verb "'+label+'" is not in the model. Known verbs: '+VERBS.join(', ')+'.';
 if(m.sameKind&&a&&b&&a.kind!==b.kind)return '"'+v+'" joins things of the same kind, but this joins a '+a.kind+' to a '+b.kind+'.';
 if(a&&b&&a.id&&a.id===b.id)return 'An item cannot relate to itself.';
 if(m.strength&&!strengthOf(strength))return '"'+v+'" should say how close the match is: '+STRENGTHS.map(function(s){return s[0]}).join(', ')+'.';
 return '';
}
function modelTool(){return {name:'get_model',description:'Read the data model: kinds of item and their fields, relationship verbs with meanings and inverses, the five mapping strengths, and the trust statuses. Read it before adding items or relationships.',inputSchema:{type:'object',properties:{}},execute:function(){return JSON.stringify(dataModel())}}}

/* ---------- vocabulary and relationship helpers (stream O, steps 2-4) ---------- */
function akaList(v){return (Array.isArray(v)?v:String(v||'').split(',')).map(function(x){return String(x).trim()}).filter(Boolean).slice(0,12)}
// Find an item by its name, then its synonyms, then its code, ignoring case.
function findItem(name){var n=String(name||'').toLowerCase().trim();if(!n)return null;return I.find(function(i){return String(i.name||'').toLowerCase()===n})||I.find(function(i){return akaList(i.aka).some(function(a){return a.toLowerCase()===n})})||I.find(function(i){return String(i.code||'').toLowerCase()===n})||null}
function strengthOf(id){return STRENGTHS.filter(function(s){return s[0]===id})[0]||null}
// The text shown on an arrow: the verb, plus the strength for "maps to".
function relLabel(r){var s=strengthOf(r&&r.strength);return String((r&&r.label)||'')+(s&&String(r.label).toLowerCase()==='maps to'?' ('+s[0]+')':'')}
function whoMade(r){return r&&r.by==='claude'?'Claude':(r&&r.by==='you'?'you':'')}

/* ---------- per-topic model (stream O, step 1b) ---------- */
// Each topic can add its own kinds and verbs on top of the defaults. They are kept on the
// topic record (topic.model), so they follow the topic's privacy and sharing.
var BASE_KINDS=KINDS.slice(),BASE_VERBS=VERBS.slice(),BASE_KF=Object.assign({},KIND_FIELDS),BASE_VM=Object.assign({},VERB_MODEL);
var GEN_FIELDS=['name','code','owner','version','asOf','url','note'];
function kindIds(){return KINDS.map(function(k){return k[0]})}
function okKind(k){return kindIds().indexOf(k)>=0?k:'document'}
function topicModel(t){var m=(t&&t.model)||{};return {kinds:Array.isArray(m.kinds)?m.kinds:[],verbs:Array.isArray(m.verbs)?m.verbs:[],fields:(m.fields&&typeof m.fields==='object')?m.fields:{}}}
// Rebuild KINDS, VERBS and their meanings in place for the current topic.
function applyTopicModel(t){
 var m=topicModel(t);
 KINDS.length=0;BASE_KINDS.forEach(function(k){KINDS.push(k)});VERBS.length=0;BASE_VERBS.forEach(function(v){VERBS.push(v)});
 Object.keys(KIND_FIELDS).forEach(function(k){delete KIND_FIELDS[k]});Object.assign(KIND_FIELDS,BASE_KF);
 Object.keys(VERB_MODEL).forEach(function(k){delete VERB_MODEL[k]});Object.assign(VERB_MODEL,BASE_VM);
 m.kinds.forEach(function(k){if(!k||!k.id||BASE_KF[k.id])return;KINDS.push([k.id,k.label||k.id,k.prefix||k.id.charAt(0).toUpperCase()]);KIND_FIELDS[k.id]={fields:GEN_FIELDS,required:['name'],suggested:[],meaning:k.meaning||'',custom:true}});
 m.verbs.forEach(function(v){if(!v||!v.verb||BASE_VM[v.verb])return;VERBS.push(v.verb);VERB_MODEL[v.verb]={inverse:v.inverse||'',meaning:v.meaning||'',sameKind:!!v.sameKind,custom:true};if(v.inverse&&!VERB_MODEL[v.inverse]){VERB_MODEL[v.inverse]={inverse:v.verb,meaning:'Reverse of "'+v.verb+'".',custom:true,inverseOnly:true}}});
}
function saveTopicModel(m){if(!m.fields)m.fields=topicModel(T).fields;return patch('topics',T.id,{model:m})}
function modelPanel(){
 if(!T)return;
 var m=topicModel(T),used=function(k){return I.some(function(i){return i.kind===k})},usedV=function(v){return R.some(function(r){return String(r.label).toLowerCase()===v})};
 var kinds=tbl(['Kind','Ref','Meaning',''],KINDS.map(function(k){var kf=KIND_FIELDS[k[0]]||{};return h('tr',null,td(h('b',{text:k[1]})),td(h('span',{class:'mono',text:k[2]})),td(kf.meaning||''),td(btn('Fields ('+extraFields(k[0]).length+')',function(){fieldsPanel(k[0])}),kf.custom?btn('Remove',guard(function(){if(used(k[0]))throw new Error('Items still use this kind. Move or delete them first.');return saveTopicModel({kinds:m.kinds.filter(function(x){return x.id!==k[0]}),verbs:m.verbs}).then(modelPanel)}),'danger'):h('span',{class:'small mute',text:'default'})))}));
 var verbs=tbl(['Verb','Reverse','Meaning',''],VERBS.concat(Object.keys(VERB_MODEL).filter(function(k){return VERB_MODEL[k].inverseOnly&&VERBS.indexOf(k)<0})).map(function(v){var vm=VERB_MODEL[v]||{};return h('tr',null,td(h('b',{text:v})),td(vm.inverse||''),td(vm.meaning||'',vm.sameKind?h('div',{class:'small mute',text:'Same kind only'}):null,vm.strength?h('div',{class:'small mute',text:'Takes a match strength'}):null),td(vm.custom&&!vm.inverseOnly?btn('Remove',guard(function(){if(usedV(v))throw new Error('Relationships still use this verb.');return saveTopicModel({kinds:m.kinds,verbs:m.verbs.filter(function(x){return x.verb!==v})}).then(modelPanel)}),'danger'):h('span',{class:'small mute',text:vm.inverseOnly?'reverse of "'+vm.inverse+'"':'default'})))}));
 modal('Data model for '+T.name,h('div',{class:'stack'},
  h('p',{class:'small',text:'The kinds of thing this workspace tracks and the ways they connect. Claude reads this before it adds anything. Defaults apply to every workspace; what you add here applies to this one only.'}),
  h('h3',{text:'Kinds'}),kinds,h('div',{class:'row'},btn('Add kind',kindForm)),
  h('h3',{text:'Relationship verbs'}),verbs,h('div',{class:'row'},btn('Add verb',verbForm)),
  h('h3',{text:'Match strengths for "maps to"'}),h('ul',{class:'small'},STRENGTHS.map(function(s){return h('li',null,h('b',{text:s[1]+': '}),s[2])}))));
}
function kindForm(){var m=topicModel(T);openForm('Add a kind',[
 {id:'label',label:'Name (plural)',placeholder:'Regulations',hint:'For example Regulations, Controls, Processes, Roles.'},
 {id:'prefix',label:'Reference letter',placeholder:'R',hint:'One or two capital letters. Items get refs like R1, R2.'},
 {id:'meaning',label:'What it means',type:'textarea'}],'Add',function(v){
 if(!v.label)throw new Error('Name the kind.');var id=v.label.toLowerCase().replace(/[^a-z0-9]+/g,'-').replace(/^-|-$/g,'').replace(/s$/,'');
 var pre=String(v.prefix||v.label.charAt(0)).toUpperCase().replace(/[^A-Z]/g,'').slice(0,2);
 if(!id||!pre)throw new Error('Use letters in the name and the reference letter.');
 if(kindIds().indexOf(id)>=0)throw new Error('A kind called "'+id+'" already exists. Singular and plural names count as the same kind.');if(KINDS.some(function(k){return k[2]===pre}))throw new Error('Another kind already uses '+pre+'.');
 return saveTopicModel({kinds:m.kinds.concat([{id:id,label:v.label,prefix:pre,meaning:v.meaning}]),verbs:m.verbs}).then(function(){setTimeout(modelPanel,50);return false})})}
function verbForm(){var m=topicModel(T);openForm('Add a relationship verb',[
 {id:'verb',label:'Verb',placeholder:'is governed by',hint:'Neutral words. No order words such as then, next or before.'},
 {id:'inverse',label:'Reverse',placeholder:'governs'},
 {id:'meaning',label:'What it means',type:'textarea'},
 {id:'sameKind',type:'check',label:'Only between things of the same kind'}],'Add',function(v){
 var vb=v.verb.toLowerCase();if(!vb)throw new Error('Name the verb.');if(ORDER_WORDS.test(vb)||ORDER_WORDS.test(v.inverse))throw new Error('That implies an order. Use a neutral verb.');
 if(VERB_MODEL[vb])throw new Error('That verb already exists.');
 return saveTopicModel({kinds:m.kinds,verbs:m.verbs.concat([{verb:vb,inverse:v.inverse.toLowerCase(),meaning:v.meaning,sameKind:v.sameKind}])}).then(function(){setTimeout(modelPanel,50);return false})})}

/* ---------- decision records (stream O, step 7: rationale) ---------- */
// A decision records the question, the options with arguments for and against, which option
// was chosen, why, and what follows from it (IBIS: issue, positions, arguments). Claude may
// propose one as open; only a person marks it decided.
function decsHere(){return (S.decs||[]).filter(function(d){return T&&d.topic===T.id}).sort(function(a,b){return (b.createdAt||0)-(a.createdAt||0)})}
function optLines(v){return String(v||'').split('\n').map(function(l){return l.trim()}).filter(Boolean).slice(0,6).map(function(l){var p=l.split('|');return {text:p[0].trim(),pro:(p[1]||'').trim(),con:(p[2]||'').trim()}}).filter(function(o){return o.text})}
function decForm(d){
 openForm(d?'Edit decision':'Record a decision',[
  {id:'question',label:'Question',value:d?d.question:'',placeholder:'Which framework do we map everything to?'},
  {id:'options',label:'Options, one per line: option | for | against',type:'textarea',rows:5,value:d?(d.options||[]).map(function(o){return [o.text,o.pro,o.con].join(' | ')}).join('\n'):''},
  {id:'context',label:'Context',type:'textarea',value:d?d.context||'':'',hint:'What made this a question now.'}],'Save',function(v){
  if(!v.question)throw new Error('State the question.');var opts=optLines(v.options);if(opts.length<2)throw new Error('Give at least two options.');
  var o={topic:T.id,question:v.question,options:opts,context:v.context,status:d?d.status:'open',chosen:d&&d.chosen!=null&&d.chosen<opts.length?d.chosen:null,why:d?d.why||'':'',effects:d?d.effects||'':'',by:d?d.by||'you':'you',createdAt:d?d.createdAt:now()};
  return put('decisions',d?d.id:uid(),o);
 });
}
function decideForm(d){
 openForm('Decide: '+trunc(d.question,60),[
  {id:'chosen',label:'Chosen option',type:'select',options:(d.options||[]).map(function(o,i){return [String(i),o.text]}),value:d.chosen!=null?String(d.chosen):'0'},
  {id:'why',label:'Why',type:'textarea',value:d.why||'',hint:'The reason, in a sentence or two. This is the rationale people will read later.'},
  {id:'effects',label:'What follows from it',type:'textarea',value:d.effects||''}],'Decide',function(v){
  if(!v.why)throw new Error('Say why.');
  return patch('decisions',d.id,{chosen:parseInt(v.chosen,10),why:v.why,effects:v.effects,status:'decided',decidedBy:S.me||'',decidedAt:today()});
 });
}
VIEWS.decisions=function(){
 if(!T)return noTopic();
 var ds=decsHere(),open=ds.filter(function(d){return d.status==='open'});
 var root=h('div',{class:'stack'});
 root.append(sec('Decisions',h('p',{class:'sowhat',text:ds.length?(open.length+' open, '+(ds.length-open.length)+' decided. Each one keeps the options, the arguments and why one was chosen.'):'No decisions yet. Record one when a choice changes what the board says or how it is built.'}),
  h('div',{class:'row'},btn('Record a decision',function(){decForm()}))));
 ds.forEach(function(d){
  root.append(h('section',{class:'card dec','data-id':d.id},
   h('div',{class:'row'},h('h3',{text:d.question}),h('span',{class:'sp'}),d.status==='decided'?h('span',{class:'pill ok',text:'Decided'+(d.decidedAt?' '+d.decidedAt:'')}):(d.status==='superseded'?h('span',{class:'pill neu',text:'Superseded'}):h('span',{class:'pill todo',text:'Open'})),d.by==='claude'?h('span',{class:'pill gov',text:'proposed by Claude'}):null),
   d.context?h('p',{class:'small mute',text:d.context}):null,
   tbl(['Option','For','Against'],(d.options||[]).map(function(o,i){return h('tr',{class:d.chosen===i&&d.status==='decided'?'chosen':''},td(h('b',{text:(d.chosen===i&&d.status==='decided'?'\u2713 ':'')+o.text})),td(o.pro||'\u2013'),td(o.con||'\u2013'))})),
   d.status==='decided'?h('p',null,h('b',{text:'Why: '}),d.why):null,d.effects?h('p',{class:'small'},h('b',{text:'What follows: '}),d.effects):null,
   h('div',{class:'acts'},d.status!=='superseded'?btn(d.status==='decided'?'Change decision':'Decide',function(){decideForm(d)}):null,btn('Edit',function(){decForm(d)}),
    d.status==='decided'?btn('Mark superseded',guard(function(){return patch('decisions',d.id,{status:'superseded'})})):null,
    btn('Delete',function(){askConfirm('Delete decision','Delete this decision record? The rationale goes with it.','Delete',function(){return del('decisions',d.id)})},'danger'))));
 });
 return root;
};
function decisionTool(){return {name:'add_decision',description:'Propose an open decision record: the question, at least two options with arguments for and against, and context. Only the person can decide it.',inputSchema:{type:'object',properties:{question:{type:'string'},context:{type:'string'},options:{type:'array',items:{type:'object',properties:{text:{type:'string'},for:{type:'string'},against:{type:'string'}},required:['text']}}},required:['question','options']},execute:function(a){
 var opts=(Array.isArray(a.options)?a.options:[]).slice(0,6).map(function(o){return {text:str(o&&o.text),pro:str(o&&o['for']),con:str(o&&o.against)}}).filter(function(o){return o.text});
 if(!str(a.question))throw new Error('State the question.');if(opts.length<2)throw new Error('Give at least two options.');
 return put('decisions',uid(),{topic:T.id,question:str(a.question),context:str(a.context),options:opts,status:'open',chosen:null,why:'',effects:'',by:'claude',createdAt:now()}).then(function(){return 'proposed as open; the person decides'})}}}

/* ---------- typed field sets per kind (stream O, for the view types) ---------- */
// A kind can carry extra typed fields. Each field may have a role that views look for
// (start, end, date, lat...). A view declares the roles it needs; viewFit says whether the
// items in hand have them, and if not, why the view does not fit (type only when it fits).
var FTYPES=[['text','Text'],['date','Date'],['number','Number'],['percent','Percent 0-100'],['select','Choice from a list'],['bool','Yes or no'],['item','Link to another item']];
var FIELD_SETS={
 plan:{label:'Plan item',fields:[['start','Start','date','start'],['end','End','date','end'],['duration','Duration (days)','number','duration'],['milestone','Milestone','bool','milestone'],['dependsOn','Depends on','item','dependsOn'],['pstatus','Status','select','status','Not started,In progress,Blocked,Done'],['powner','Owner','text','owner'],['done','Percent done','percent','percent']]},
 timeline:{label:'Timeline point',fields:[['when','Date','date','date'],['order','Order number','number','order']]},
 place:{label:'Place',fields:[['lat','Latitude','number','lat'],['lon','Longitude','number','lon'],['region','Region','text','region']]},
 column:{label:'Board column',fields:[['column','Column','select','column','To do,Doing,Done']]}
};
var VIEW_NEEDS={
 plan:{label:'Project plan',all:[['start'],['end','duration']]},schedule:{label:'Schedule',all:[['start'],['end','duration']]},
 timeline:{label:'Timeline',all:[['date','order','start']]},map:{label:'Map',all:[['lat','region']]},
 grid:{label:'Grid',all:[['column','status']]},lanes:{label:'Lanes',all:[['column','status']]},
 radial:{label:'Radial',centre:true},ego:{label:'Ego',centre:true},
 tree:{label:'Tree',verb:['contains','is part of']},containment:{label:'Containment',verb:['contains','is part of']},
 matrix:{label:'Matrix',verb:['maps to']},flow:{label:'Flow',verb:['depends on']}
};
function extraFields(kind){var m=topicModel(T),x=(m.fields||{})[kind];return Array.isArray(x)?x:[]}
function fieldsFor(kind){return extraFields(kind)}
function fieldByRole(kind,role){return extraFields(kind).filter(function(f){return f.role===role})[0]||null}
function fval(it,f){var v=it&&it.f?it.f[f.id]:undefined;return v==null?'':v}
function hasRole(it,role){var f=fieldByRole(it.kind,role);return !!(f&&fval(it,f)!==''&&fval(it,f)!==false)}
// Does this view fit these items? {ok, why}. A view fits when at least one item has every needed role.
function viewFit(view,items){
 var n=VIEW_NEEDS[view];items=items||I;if(!n)return {ok:true,why:''};
 if(n.verb){var ok=R.some(function(r){return n.verb.indexOf(String(r.label).toLowerCase())>=0});return {ok:ok,why:ok?'':n.label+' needs "'+n.verb.join('" or "')+'" relationships, and there are none.'}}
 if(n.centre)return {ok:items.length>1,why:items.length>1?'':n.label+' needs a centre item and things linked to it.'};
 var fit=items.filter(function(it){return n.all.every(function(any){return any.some(function(role){return hasRole(it,role)})})});
 if(fit.length)return {ok:true,why:fit.length<items.length?(items.length-fit.length)+' of '+items.length+' items lack the fields and are left out.':''};
 return {ok:false,why:n.label+' needs '+n.all.map(function(any){return any.join(' or ')}).join(' and ')+' on at least one item. Add a field set to the kind (Data model) and fill it in.'};
}
function addFieldSet(kind,setId){var m=topicModel(T),fs=Object.assign({},m.fields||{}),cur=(fs[kind]||[]).slice(),set=FIELD_SETS[setId];
 set.fields.forEach(function(d){if(cur.some(function(f){return f.id===d[0]}))return;cur.push({id:d[0],label:d[1],type:d[2],role:d[3]||'',options:d[4]?d[4].split(','):[]})});fs[kind]=cur;
 return saveTopicModel({kinds:m.kinds,verbs:m.verbs,fields:fs})}
function addField(kind,v){var m=topicModel(T),fs=Object.assign({},m.fields||{}),cur=(fs[kind]||[]).slice();
 var id=String(v.label||'').toLowerCase().replace(/[^a-z0-9]+/g,'');if(!id)throw new Error('Name the field.');if(cur.some(function(f){return f.id===id})||GEN_FIELDS.indexOf(id)>=0)throw new Error('That field already exists.');
 cur.push({id:id,label:v.label,type:v.type,role:'',options:v.type==='select'?String(v.options||'').split(',').map(function(s){return s.trim()}).filter(Boolean).slice(0,12):[]});
 if(v.type==='select'&&cur[cur.length-1].options.length<2)throw new Error('A choice needs 2 to 12 values, separated by commas.');fs[kind]=cur;return saveTopicModel({kinds:m.kinds,verbs:m.verbs,fields:fs})}
function removeField(kind,id){var m=topicModel(T),fs=Object.assign({},m.fields||{});fs[kind]=(fs[kind]||[]).filter(function(f){return f.id!==id});return saveTopicModel({kinds:m.kinds,verbs:m.verbs,fields:fs})}
function fieldsPanel(kind){
 var kd=KINDS.filter(function(k){return k[0]===kind})[0];if(!kd)return;var fs=extraFields(kind);
 modal('Fields for '+kd[1].toLowerCase(),h('div',{class:'stack'},
  h('p',{class:'small',text:'Every item has name, code, owner, version, date, source and note. Add fields here when a view needs them, for example start and end dates for a project plan.'}),
  fs.length?tbl(['Field','Type','Used by views as',''],fs.map(function(f){return h('tr',null,td(h('b',{text:f.label})),td((FTYPES.filter(function(t){return t[0]===f.type})[0]||['',f.type])[1]+(f.options&&f.options.length?': '+f.options.join(', '):'')),td(f.role||'\u2013'),td(btn('Remove',guard(function(){return removeField(kind,f.id).then(function(){setTimeout(function(){fieldsPanel(kind)},50)})}),'danger')))})):h('p',{class:'empty',text:'No extra fields.'}),
  h('h3',{text:'Add a field set'}),h('div',{class:'row'},Object.keys(FIELD_SETS).map(function(s){return btn(FIELD_SETS[s].label,guard(function(){return addFieldSet(kind,s).then(function(){setTimeout(function(){fieldsPanel(kind)},50)})}))})),
  h('h3',{text:'Or one field'}),formEl([{id:'label',label:'Field name'},{id:'type',label:'Type',type:'select',options:FTYPES,value:'text'},{id:'options',label:'Choices (for a choice field)',placeholder:'Low, Medium, High'}],'Add field',function(v){return addField(kind,v).then(function(){setTimeout(function(){fieldsPanel(kind)},50);return false})})));
}
// Form inputs for an item's extra fields, and reading them back.
function extraInputs(kind,it){return extraFields(kind).map(function(f){var v=fval(it,f);
 if(f.type==='bool')return {id:'x_'+f.id,type:'check',label:f.label,value:!!v};
 if(f.type==='select')return {id:'x_'+f.id,label:f.label,type:'select',options:[['','Not set']].concat(f.options.map(function(o){return [o,o]})),value:v};
 if(f.type==='item')return {id:'x_'+f.id,label:f.label,type:'select',options:[['','None']].concat(I.filter(function(i){return !it||i.id!==it.id}).map(function(i){return [i.id,nameCode(i)]})),value:v};
 return {id:'x_'+f.id,label:f.label+(f.type==='percent'?' (0-100)':''),type:f.type==='date'?'date':(f.type==='text'?'text':'number'),value:v}})}
function readExtra(kind,v){var o={};extraFields(kind).forEach(function(f){var x=v['x_'+f.id];if(f.type==='number'||f.type==='percent'){if(x===''||x==null)return;x=Number(x);if(isNaN(x))throw new Error(f.label+' must be a number.');if(f.type==='percent'&&(x<0||x>100))throw new Error(f.label+' must be 0 to 100.')}
 if(x===''||x==null)return;o[f.id]=x});return o}
function extraLine(it){var p=extraFields(it.kind).filter(function(f){var v=fval(it,f);return v!==''&&v!==false}).map(function(f){var v=fval(it,f);if(f.type==='bool')return f.label;if(f.type==='item'){var x=itemById(v);return f.label+': '+(x?x.name:'?')}return f.label+': '+v+(f.type==='percent'?'%':'')});return p.length?p.join(' \u00b7 '):''}

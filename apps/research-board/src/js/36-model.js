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
  mappingStrengths:STRENGTHS.map(function(s){return {id:s[0],label:s[1],meaning:s[2]}}),
  statuses:[['official','Published by the owner and confirmed by the person'],['my link','An unofficial link'],['not checked','Not yet verified at the owner\'s source']].map(function(s){return {status:s[0],meaning:s[1]}}),
  rules:['Only the person\'s Confirm makes anything official.','Relationship labels never imply order.','One fact lives in one place; every other place is a view.']
 };
}
// Warn (never block) when a relationship breaks the model. Returns '' when it fits.
function relCheck(a,b,label){
 var v=String(label||'').toLowerCase().trim(),m=VERB_MODEL[v];
 if(!m)return 'The verb "'+label+'" is not in the model. Known verbs: '+VERBS.join(', ')+'.';
 if(m.sameKind&&a&&b&&a.kind!==b.kind)return '"'+v+'" joins things of the same kind, but this joins a '+a.kind+' to a '+b.kind+'.';
 if(a&&b&&a.id&&a.id===b.id)return 'An item cannot relate to itself.';
 if(m.strength&&arguments.length>3&&!strengthOf(arguments[3]))return '"maps to" should say how close the match is: '+STRENGTHS.map(function(s){return s[0]}).join(', ')+'.';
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

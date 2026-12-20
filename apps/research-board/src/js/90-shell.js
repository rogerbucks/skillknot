/* ---------- shell ---------- */
function save(){try{localStorage.setItem('rb.topic',S.topicId||'')}catch(e){}}
function go(v){if(location.hash==='#'+v){draw()}else location.hash=v}
function readHash(){var v=(location.hash||'').slice(1);S.view=VIEWNAMES.indexOf(v)>=0?v:'overview'}
function render(){if(S.raf)return;S.raf=requestAnimationFrame(function(){S.raf=0;draw()})}
function pick(){
 var list=S.topics;
 if(S.topicId&&!list.some(function(t){return t.id===S.topicId}))S.topicId=null;
 if(!S.topicId&&list.length){var sv='';try{sv=localStorage.getItem('rb.topic')||''}catch(e){}S.topicId=list.some(function(t){return t.id===sv})?sv:list.slice().sort(function(a,b){return (a.createdAt||0)-(b.createdAt||0)})[0].id}
 T=list.find(function(t){return t.id===S.topicId})||null;
 function mine(a){return a.filter(function(o){return T&&o.topic===T.id})}
 I=mine(S.items);R=mine(S.rels);Q=mine(S.qs);P=mine(S.plans);SR=mine(S.srcs);RV=mine(S.revs);EL=mine(S.els);LY=mine(S.lay);PG=mine(S.pgs);CN=mine(S.cns);CM=mine(S.cms);
}
function draw(){
 if(S.dragging)return;
 pick();
 if(Object.keys(S.loaded).length>=Object.keys(COLL).length)trackChanges();
 var sig=S.topics.map(function(t){return t.id+t.name}).join('|')+'|'+S.topicId;
 if(sig!==S.hsig){S.hsig=sig;var sel=$('#topicSel');sel.replaceChildren.apply(sel,S.topics.slice().sort(function(a,b){return (a.createdAt||0)-(b.createdAt||0)}).map(function(t){return h('option',{value:t.id,text:t.name})}));sel.value=S.topicId||'';sel.disabled=!S.topics.length}
 var fails=T?checks().filter(function(c){return c.block&&!c.ok}).length:0,oq=T?openQs().length:0;
 var labels={overview:'Overview',nav:'Navigator',map:'Board',pages:'Pages',containers:'Containers',data:'Master data',research:'Research',claude:'Ask Claude',review:'Review',plan:'.Plan',rules:'.Rules',how:'How it works'};
 var tabs=$('#tabs');tabs.replaceChildren.apply(tabs,VIEWNAMES.map(function(v){
  var b=v==='research'&&oq?h('span',{class:'bd',text:oq}):(v==='review'&&fails?h('span',{class:'bd red',text:fails}):(v==='plan'&&P.length?h('span',{class:'bd',text:P.length}):null));
  return h('a',{href:'#'+v,'aria-current':S.view===v?'page':null},labels[v],b)}));
 var ban=$('#banner'),notes=[];
 if(S.dbNull)notes.push('Storage is not available in this view, so nothing can be saved. Sign in to Claude and reopen.');
 else if(S.slow)notes.push('Your data may be out of date: the store has not answered yet.');
 ban.replaceChildren.apply(ban,notes.map(function(n){return h('div',{class:'banner',text:n,style:'margin-bottom:12px'})}));
 var ae=document.activeElement;
 beat();var hn=$('#hereNow');if(hn){var hp=hereNow();hn.textContent=hp.length?'Here now: '+hp.map(function(p){return S.names[p.id]||'Someone'}).join(', '):''}
 if(S.view==='claude'&&ae&&ae.id==='chatIn')return;
 if(S.view==='nav'&&ae&&ae.id==='navq')return;
 if(ae&&ae.id==='sideq'&&S.view!=='map'&&S.view!=='pages'){drawSide();return}
 var y=window.scrollY,root=$('#view');root.replaceChildren(VIEWS[S.view]());window.scrollTo(0,y);
 document.title='Research board app';drawSide();
}
$('#topicSel').addEventListener('change',function(e){S.topicId=e.target.value;S.focus='';save();render()});
$('#newTopic').addEventListener('click',newTopic);
window.addEventListener('hashchange',function(){readHash();S.focus='';render();window.scrollTo(0,0)});
dlg.addEventListener('close',function(){render()});

function start(prev){
 if(prev&&prev.view&&VIEWNAMES.indexOf(prev.view)>=0&&!location.hash)S.view=prev.view;else readHash();
 if(prev&&prev.topicId)S.topicId=prev.topicId;
 draw();
 var C=window.claude;
 if(!C||!C.use){S.dbNull=true;draw();return}
 C.use('db').then(function(db){
  if(!db){S.dbNull=true;draw();return}
  S.db=db;
  var slow=setTimeout(function(){S.slow=true;render()},10000),n=0,total=Object.keys(COLL).length;
  Object.keys(COLL).forEach(function(k){
   db.collection(COLL[k]).onSnapshot(function(snap){
    S[k]=snap.docs.map(function(d){var o=d.data()||{};return Object.assign({},o,{id:d.id})});
    if(!S.loaded[k]){S.loaded[k]=1;n++;if(n>=total){clearTimeout(slow);S.slow=false}}
    render();
   },function(e){toast('Could not read '+COLL[k]+'.');});
  });
 }).catch(function(){S.dbNull=true;draw()});
 startPeople();
 C.use('sample').then(function(sm){
  S.sample=sm||null;
  if(sm&&sm.limits){return Promise.resolve(sm.limits()).then(function(l){S.limits=l||{}},function(){S.limits={}})}
 }).then(render,render);
}
var hot=window.claude&&window.claude.hot;
if(hot&&hot.snapshot)hot.snapshot(function(){return {view:S.view,topicId:S.topicId}});
if(hot&&hot.ready)hot.ready(start);else start((hot&&hot.data)||{});
})();

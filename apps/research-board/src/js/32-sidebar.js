/* ---------- side bar: navigator and minimap ---------- */
function sideOpen(){try{return localStorage.getItem('rb.side')!=='0'}catch(e){return true}}
function initSide(){
 var side=$('#side');if(!side||side.dataset.ready)return;side.dataset.ready='1';
 var q=h('input',{id:'sideq',type:'search',placeholder:'Filter pages, containers, elements','aria-label':'Filter'});
 q.addEventListener('input',function(){S.navq=q.value;drawSide();if(S.focusOn||S.view==='nav')render()});
 var fo=h('input',{type:'checkbox',id:'sidefocus'});fo.addEventListener('change',function(){S.focusOn=fo.checked;render()});
 side.append(h('div',{class:'sidehead'},h('b',{text:'Navigator'}),h('button',{class:'linkbtn small',type:'button',onclick:function(){toggleSide(false)},text:'Hide'})),q,h('label',{class:'small'},fo,' Focus: dim what does not match'),h('div',{id:'sidebody'}));
 var tg=$('#sideToggle');if(tg)tg.addEventListener('click',function(){toggleSide(!document.body.classList.contains('side-on'))});
 if(sideOpen()&&window.innerWidth>=1100)document.body.classList.add('side-on');
}
function toggleSide(on){document.body.classList.toggle('side-on',on);try{localStorage.setItem('rb.side',on?'1':'0')}catch(e){}if(on)drawSide()}
function drawSide(){
 initSide();var body=$('#sidebody');if(!body||!document.body.classList.contains('side-on'))return;
 var q=$('#sideq');if(q&&document.activeElement!==q)q.value=S.navq||'';
 if(!T){body.replaceChildren(h('p',{class:'mute small',text:'Make a topic to start.'}));return}
 var nq=(S.navq||'').trim().toLowerCase(),link=function(t,fn,cur){return cur?h('b',{text:t}):h('a',{href:'#',onclick:function(e){e.preventDefault();fn();if(window.innerWidth<1100)toggleSide(false)},text:t})};
 var kids=function(pid,d){return PG.filter(function(p){return (p.parent||'')===(pid||'')}).sort(function(a,b){return (a.at||0)-(b.at||0)}).map(function(p){var sub=d<6?kids(p.id,d+1):[];var hit=navMatch(nq,pageText(p));if(!hit&&!sub.length)return null;return h('li',null,link(p.name,function(){openPage(p.id)},S.view==='pages'&&S.page===p.id),sub.length?h('ul',null,sub):null)}).filter(Boolean)};
 var pt=kids('',0),cs=allCs().filter(function(c){return navMatch(nq,c.name)||(nq&&c.kind!=='kanban'&&elemsOf(c).items.some(function(i){return navMatch(nq,i.name)}))});
 var ws=S.topics.slice().sort(function(a,b){return (a.createdAt||0)-(b.createdAt||0)});
 var nEl=nq?I.filter(function(i){return navMatch(nq,i.name+' '+(i.code||''))}).length+EL.filter(function(e){return e.type==='note'&&navMatch(nq,e.text)}).length:0;
 var mm=null;try{var bx=boardBoxes(MAIN);if(bx.length){var W=Math.max.apply(null,bx.map(function(b){return b.x+b.w}))+20,Hh=Math.max.apply(null,bx.map(function(b){return b.y+b.h}))+20;
  mm=s('svg',{class:'mm sidemm',viewBox:'0 0 '+W+' '+Hh,width:'100%',height:Math.min(160,Math.round(232*Hh/W)),role:'img','aria-label':'Minimap of the Board. Click to jump there.'},s('rect',{x:0,y:0,width:W,height:Hh,class:'mmbg'}),
   bx.map(function(b){var st=b.kind==='note'?'note':({'official':'ok','my link':'link'}[b.o.status]||'todo');return s('rect',{class:'mmb '+st+(focusDim(b.o)?' dim':''),x:b.x,y:b.y,width:b.w,height:b.h,rx:6})}));
  mm.addEventListener('click',function(e){var p=svgPt(mm,e);S.fit=false;go('map');setTimeout(function(){var w=document.querySelector('#view .boardwrap');if(w)w.scrollTo({left:Math.max(0,p.x-w.clientWidth/2),top:Math.max(0,p.y-w.clientHeight/2)})},120)})}}catch(e){}
 body.replaceChildren(
  h('h4',{text:'Workspaces'}),h('ul',{class:'navl'},ws.map(function(t){return h('li',null,link(t.name,function(){S.topicId=t.id;save();render()},t.id===S.topicId))})),
  h('h4',{text:'Board'}),mm?h('div',null,mm):h('p',{class:'small mute',text:'Nothing on the Board yet.'}),h('div',null,link('Open the Board',function(){go('map')},S.view==='map')),
  h('h4',{text:'Pages'}),pt.length?h('ul',{class:'navl tree'},pt):h('p',{class:'small mute',text:PG.length?'No pages match.':'No pages yet.'}),
  h('h4',{text:'Containers'}),h('ul',{class:'navl'},cs.map(function(c){var ps=pagesShowing(c.id);return h('li',null,link(c.name,function(){if(c.id==='main')go('map');else if(ps.length)openPage(ps[0].id);else go('containers')}),h('span',{class:'small mute',text:'  '+(VIEWKINDS[c.kind]||c.kind)}))})),
  nq?h('p',{class:'small'},link(nEl+' matching elements: open in Navigator',function(){go('nav')})):null);
}

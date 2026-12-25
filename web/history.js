'use strict';
let logRepo='', logState='all';
function logRows(){
 return db().tasks.filter(t=>(!logRepo||t.repo===logRepo)&&(logState==='all'||group(t)===logState))
     .sort((a,b)=>String(b.created).localeCompare(String(a.created)));
}
function logText(){
 return logRows().map(t=>[`## ${nameOf(t)} · ${t.version||trim(t.head||t.start)} · ${label(t)}`,
  date(t.created,true)+'  '+titleOf(t),t.notes,t.review_url,t.run_url,t.merge||t.head].filter(Boolean).join('\n')).join('\n\n');
}
function historyView(){
 if(logRepo&&!project(logRepo))logRepo='';
 const rows=logRows();
 const head=`<div class="row between gap loghead"><div><h2>迭代记录 <small>${rows.length}</small></h2>
 <p class="muted">按创建时间排列，点击任意版本查看说明、提交与核验结果。</p></div>
 ${btn('copyLog','Copy','复制当前列表','outline','',rows.length?'':'disabled')}</div>`;
 const bar=`<div class="row gap logbar"><select id="logRepo" aria-label="筛选项目">${opts([['','全部项目'],...db().projects.map(p=>[p.repo,p.name])],logRepo)}</select>
 <select id="logState" aria-label="筛选状态">${opts([['all','全部状态'],...GROUPS.slice(1),['closed','已关闭']],logState)}</select>
 ${logRepo||logState!=='all'?btn('resetLog','X','清除筛选','plain muted small'):''}<div class="spacer"></div>
 <span class="muted small">${ic('CircleCheck',15)} 已验证 ${rows.filter(t=>group(t)==='done').length} 项</span></div>`;
 const table=`<div class="loggrid"><div class="logrow logtitle"><span>项目 / 版本</span><span>迭代内容</span><span>状态</span><span class="logsha">合并提交</span><span>创建时间</span><i></i></div>
 ${rows.map(t=>`<button class="logrow" data-do="version" data-v="${esc(t.id)}">
 <span class="row gap">${avatar(project(t.repo),32)}<span class="grow"><b class="cut">${esc(nameOf(t))}</b><code class="mono cut">${esc(t.version||trim(t.start))}</code></span></span>
 <span><b class="cut">${esc(titleOf(t))}</b><span class="sub cut">${esc(t.notes||t.branch)}</span></span>
 <span>${pill(t)}</span><code class="mono muted logsha">${esc(trim(t.merge)||'—')}</code>
 <time>${date(t.created,true)}</time>${ic('ChevronRight',16)}</button>`).join('')||`<div class="empty logempty">${ic('History',30)}<h3>没有符合条件的迭代</h3>${btn('new','Plus','新建迭代','plain ink',logRepo)}</div>`}</div>`;
 return `<div class="pg scroll">${head}${bar}${table}</div>`;
}
document.addEventListener('change',e=>{
 if(e.target.id==='logRepo')logRepo=e.target.value;
 else if(e.target.id==='logState')logState=e.target.value;
 else return;
 resetScroll();render();
});

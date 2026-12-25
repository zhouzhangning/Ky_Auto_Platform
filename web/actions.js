'use strict';
const dlg=$('#dialog');
let frozen=false, discovered=null, proof=null, mode='', writing=false, moveTimer, pickerCache=[];
function modal(title,inside,footer='',size='',kind=''){
 $('#toast').className='';mode=kind;dlg.className=size;
 dlg.innerHTML=`<div class="mhead row between"><h3>${title}</h3>${ib('close','X','关闭')}</div><div class="mbody">${inside}<div id="alert" role="alert"></div></div>${footer?`<div class="mfoot row gap">${footer}</div>`:''}`;
 if(!dlg.open)dlg.showModal();dlg.querySelector('.mbody').scrollTop=0;
 setTimeout(()=>dlg.querySelector('[autofocus]')?.focus(),20);
}
const item=(n,l,h='')=>`<label class="field"><span>${l}</span>${n}${h?`<small>${h}</small>`:''}</label>`;
const field=(key,l,v='',ph='',attrs='',h='')=>item(`<input name="${key}" value="${esc(v)}" placeholder="${esc(ph)}" ${attrs}>`,l,h);
const val=k=>dlg.querySelector(`[name="${k}"]`)?.value.trim()||'';
const opts=(arr,sel)=>arr.map(([v,t])=>`<option value="${esc(v)}" ${v===sel?'selected':''}>${esc(t)}</option>`).join('');
const foot=(a,text,v='',n='')=>btn('close','','取消','outline')+btn(a,n,text,'primary',v);
const note=(s,w=false)=>`<div class="notice ${w?'warning':''}">${ic(w?'TriangleAlert':'Info',16)}<div>${s}</div></div>`;
function close(){if(!writing){dlg.close();mode=''}}
function fail(e){
 if(dlg.open){const x=$('#alert');x.className='';x.textContent=e.message;x.scrollIntoView({block:'nearest'})}
 else toast(e.message,true)
}
async function copy(txt){
 if(demo&&mode!=='settings'&&txt.startsWith('演练工作区'))return toast('演练没有真实目录');
 if(api)await request('copy',{text:txt});else await navigator.clipboard.writeText(txt);
 toast('已复制到剪贴板');
}
function route(page='home',repo='',id=''){
 $('#toast').className='';section=page;scope=repo;activeId=id;query='';filter='all';sortNew=true;tab=page==='history'?'notes':'process';resetScroll();render();
}
function resetScroll(){$$('#view .scroll,#view .tasklist,#view .detail-scroll').forEach(x=>x.scrollTop=0)}
function useDemo(yes){
 close();$('#toast').className='';logRepo='';logState='all';demo=yes;if(yes&&!demoData)demoData=sample();route();
}
function spaces(){
 modal('切换工作区',`<div class="choices">${choice('live','Monitor','本机工作区',real.projects.length+' 个已接入项目 · 数据保存在本机',!demo)+choice('demo','FlaskConical','演练空间','示例项目与版本，仅在本次运行中保留',demo)}</div>`);
}
const choice=(a,n,title,desc,on=false,v='')=>btn(a,'',`<span class="pr-icon">${ic(n,20)}</span><div class="grow"><b>${esc(title)}</b><p class="sub cut">${esc(desc)}</p></div>${ic(on?'Check':'ChevronRight')}`,'choice '+(on?'selected':''),v);
function addProject(){
 if(demo)return modal('接入真实项目',note('项目登记功能在本机工作区使用。演练进度将保留至本次关闭软件。'),foot('goAdd','返回本机并接入'));
 discovered=null;
 modal('接入本地项目',`<p class="desc">选择 Git 仓库根目录，读取远程地址、主干和发布工作流。</p>
 <div class="row end gap"><div class="grow">${field('root','本地路径','','D:\\projects\\my-app','autofocus')}</div>${btn('pick','FolderOpen','浏览','outline inputbtn')}</div>
 ${field('remote','Git 远程','origin','','maxlength="64"')}
 <div class="divider"></div><div class="row between"><div><b>从多个项目中选择</b><p class="sub">只查找父目录下一层带工作流的仓库。</p></div>${btn('scan','FolderSearch','查找项目','outline')}</div><div id="found"></div>`,foot('identify','识别项目','','ArrowRight'),'wide','add');
}
function configure(d,remote){
 discovered={...d,remote};
 const best=d.workflows.find(x=>/deploy|release|cloudflare/i.test(x))||d.workflows[0];
 const nm=d.root.split(/[\\/]/).pop();
 modal('确认项目配置',`<div class="repohead">${ic('FolderGit2',22)}<div class="grow"><b>${esc(d.repo)}</b><div class="mono cut muted" title="${esc(d.root)}">${esc(d.root)}</div></div></div>
 ${field('name','项目名称',nm,'','maxlength="80"')}
 <div class="formgrid">${field('base','远端基线分支',d.default_base||'main')+item(`<select name="workflow">${opts(d.workflows.map(w=>[w,w]),best)}</select>`,'生产工作流')}</div>
 ${field('targets','部署目标','','例如 worker:my-api, pages:my-web','autocomplete="off"','按「类型:资源名」填写，小写英文、数字和连字符。多项用英文逗号分隔。')}
 ${note('登记后从指定基线创建新任务。请确认工作流监听主干推送，并按使用指南配置每个目标的核验步骤。')}`,
 btn('add','ArrowLeft','重新选择','plain muted')+btn('bind','Check','保存并接入','primary'),'wide','bind');
}
const versionParts=s=>/^v?(\d+)\.(\d+)\.(\d+)$/i.exec(s||'')?.slice(1).map(Number);
function suggest(repo,level=2){
 const vs=db().tasks.filter(t=>t.repo===repo).map(t=>versionParts(t.version)).filter(Boolean).sort((a,b)=>b[0]-a[0]||b[1]-a[1]||b[2]-a[2]);
 if(!vs.length)return ['v1.0.0','v0.1.0','v0.0.1'][level];
 const a=vs[0].map((n,i)=>i>level?0:i===level?n+1:n);return 'v'+a.join('.');
}
function iteration(repo,id){
 const t=id?task(id):null;
 repo=t?.repo||repo||scope||db().projects[0]?.repo;
 if(!repo)return addProject();
 modal(t?'编辑迭代':'新建迭代',
 item(`<select name="repo" ${t?'disabled':''}>${opts(db().projects.map(p=>[p.repo,p.name]),repo)}</select>`,'所属项目')+
 field('title','迭代标题',t?.title,'例如 优化项目权限管理','maxlength="160" autofocus')+
 `<div class="row gap end"><div class="grow">${field('version','版本号',t?.version??suggest(repo,1),'v1.0.0','maxlength="64"')}</div><div class="segment">${['补丁','次版本','主版本'].map((x,i)=>btn('bump','',x,'',2-i)).join('')}</div></div>
 <p class="micro muted" id="baseDesc"></p>`+
 item(`<textarea name="notes" rows="4" maxlength="10000" placeholder="记录需求、改动范围和验收标准…">${esc(t?.notes)}</textarea>`,'版本说明')+
 note(t?'仅更新本地记录，不改动 Git 标签、提交或线上版本。':demo?'仅新建演练记录，不会拉取代码。':'将拉取远端基线，在独立目录创建开发分支。不会覆盖原目录或自动发布。'),
 foot(t?'saveEdit':'create',t?'保存修改':'创建工作区',t?.id||'',t?'Check':'GitBranch'),'wide','iteration');
 baseDesc();
}
function baseDesc(){
 const p=project(val('repo')), n=$('#baseDesc');if(n&&p)n.textContent='基线 '+p.remote+'/'+p.base+'    ·    版本号用于本地追踪';
}
function preview(t,changes,submit){
 proof=changes.head;
 const blocked=changes.dirty||!changes.commits.length||(t.head===changes.head&&t.state!=='PUSH_UNCERTAIN');
 modal(submit?'检查并送审':'代码变更',
 `<div class="repohead">${avatar(project(t.repo))}<div class="grow"><b>${esc(titleOf(t))}</b><p class="sub mono cut">${esc(t.repo)} · ${esc(t.base)} ← ${esc(t.branch)}</p></div></div>
 <div class="sub muted cut" title="${esc(t.work)}">目录　${esc(t.work)}</div><div class="sub muted">目标　${esc(t.targets.join(' · '))}</div>
 <div class="row small muted">当前提交　<code class="mono">${esc(changes.head)}</code></div>
 <div class="subheading">提交 · ${changes.commits.length}</div><div class="filelist">${changes.commits.map(c=>`<div><code>${esc(trim(c.sha))}</code><span>${esc(c.title)}</span></div>`).join('')||'没有新提交'}</div>
 <div class="subheading">变更文件 · ${changes.files.length}</div><div class="filelist">${changes.files.map(f=>`<div><code>${esc(f.status)}</code><span>${esc(f.path)}</span></div>`).join('')||'没有文件变动'}</div>
 ${changes.truncated?note('仅显示部分变更，完整内容请在工作目录核对。',true):''}
 ${blocked?note(changes.dirty?'存在未提交的文件。请在工作目录检查并提交，随后重新查看。':!changes.commits.length?'此工作区尚无新提交。':'此版本已经送审，请通过现有 PR 验收。',true):submit?note(demo?'模拟推送并创建 PR，演练不联网。':'确认后会推送上方提交至任务分支，创建或更新 GitHub PR。合并由你在 GitHub 完成。',true):''}`,
 submit&&!blocked?foot('submit',demo?'模拟送审':'确认送审',t.id,'Send'):btn('close','','关闭','outline'),'wide','review');
}
function config(p){
 modal('项目配置',`${field('name','显示名称',p.name,'','maxlength="80"')}<div class="keylist">${[['仓库',p.repo],['本地路径',p.root],['基线分支',p.remote+'/'+p.base],['工作流',p.workflow],['发布目标',p.targets.join(' · ')]].map(([l,t])=>`<div><small>${l}</small><code>${esc(t)}</code>${ib('copy','Copy','复制',t)}</div>`).join('')}</div><div class="row gap">${btn('folder','FolderOpen','项目目录','outline',p.repo)}${btn('workflow','ExternalLink','查看工作流','outline',p.repo)}</div><p class="sub">仓库与目标使用固定绑定，以免将旧任务误发到其他位置。</p>`,foot('rename','保存名称',p.repo),'wide','config');
}
function prefs(){
 modal('设置',`<div class="row gap settings-head"><img src="relay.svg" width="41"><div><h3>Relay 发布助手</h3><span class="sub">Windows 桌面版 · v${esc(real.appVersion)}</span></div><div class="spacer"></div>${btn('updates','ExternalLink','查看新版','outline')}</div>
 ${item(`<select name="theme">${opts([['light','浅色'],['dark','深色'],['system','跟随系统']],theme)}</select>`,'外观')}
 <label class="toggle"><input type="checkbox" name="watch" ${watchOn?'checked':''}><span>自动追踪待验收和发布中的任务<small>仅在本机工作区打开时查询，暂停不会取消云端工作流。</small></span></label>
 <div class="keylist">${[['Git',real.git],['GitHub CLI',real.gh],['数据目录',real.home]].map(([l,t])=>`<div><small>${l}</small><code>${esc(t||'未检测到')}</code>${t?ib('copy','Copy','复制',t):''}</div>`).join('')}</div>
 <p class="sub">更新程序时先关闭窗口，再用新版替换同一位置的 EXE。保留 state 和 work 文件夹。更新不会自动合并或发布业务代码。</p>`,foot('savePrefs','保存设置'),'wide','settings');
}
function help(){
 modal('使用指南',`<div class="guide">${[
 ['接入可信的 Git 仓库','选择项目根目录，核对远端、主干、Actions 工作流和唯一目标名。需要 Git 与登录过的 gh。项目应限制直接推送主干。'],
 ['创建版本与交给 Codex','输入版本与需求，程序从登记的远端分支创建新工作区。复制 Codex 指令，在该目录开发、测试并提交。版本标签只保存在本机。'],
 ['核对提交，发起审核','检查文件和提交后确认送审。用户在 GitHub 审核本次 PR，由已配置的主干工作流触发发布。程序不会替你合并。'],
 ['确认真实上线','每个目标都要有执行成功的线上核验步骤。步骤名按下方格式配置，实际步骤必须验证在线版本和关键功能。跳过、缺失或重复均算未核实。'],
 ].map(([n,t],i)=>`<div><b>${i+1}</b><div><strong>${n}</strong><p class="sub">${t}</p></div></div>`).join('')}</div>
 <div class="codebox mono">verify-live worker:my-api &#36;{{ github.sha }}</div>
 <p class="sub">若结果存疑，先在 GitHub 检查实际运行和目标版本。恢复连接后查询已有任务，不重复推送。Ctrl K 查找迭代，Ctrl N 新建，Esc 关闭。</p>`,btn('demo','Play','体验演练','outline')+btn('close','','知道了','primary'),'wide');
}
function quick(){
 modal('搜索项目和迭代',`<input autofocus id="quick" placeholder="项目名、版本号、标题、提交或 PR 编号…" maxlength="100"><div id="results" class="choices"></div>`,'','wide','search');
 results('');
}
function results(q){
 const s=q.toLowerCase(),ps=db().projects.filter(p=>(p.repo+p.name).toLowerCase().includes(s));
 const ts=db().tasks.filter(t=>[nameOf(t),t.title,t.version,t.branch,t.head,t.merge,t.pr?'#'+t.pr:''].join(' ').toLowerCase().includes(s));
 $('#results').innerHTML=ps.slice(0,6).map(p=>choice('jumpProject','Folder',p.name,p.repo,false,p.repo)).join('')+
 ts.slice(0,40).map(t=>choice('jump','GitCommitHorizontal',titleOf(t),nameOf(t)+' · '+(t.version||t.branch)+' · '+label(t),false,t.id)).join('')||'<p class="muted">未找到匹配项。</p>';
}

function applyTheme(){
 document.documentElement.dataset.theme=theme==='system'?(matchMedia('(prefers-color-scheme:dark)').matches?'dark':'light'):theme;
}
function updateTask(t,sim){
 const d=sim?demoData:real;
 d.tasks=[t,...d.tasks.filter(x=>x.id!==t.id)].sort((a,b)=>String(b.updated).localeCompare(String(a.updated)));
}
async function sync(silent=false){
 if(loading)return;
 loading=true;$('#header [data-do="sync"]')?.classList.add('spin');
 try{
  const r=await request('snapshot');real=r;lastRead=shortTime(new Date());bootError='';render();
  if(!silent)toast(demo?'演练使用本次模拟数据':'已读取本机记录');
 }catch(e){bootError=e.message;render()}
 finally{loading=false;$('#header [data-do="sync"]')?.classList.remove('spin')}
}
function demoCheck(t){
 const head=t.head||'bd30aef8'.repeat(5);
 return {dirty:false,head,commits:[{sha:head,title:t.title},{sha:'54efaa32',title:'补充回归测试'}],files:[{status:'M',path:'src/app.ts'},{status:'A',path:'src/components/Calendar.tsx'},{status:'M',path:'tests/app.test.ts'}]};
}
async function poll(t,automatic=false){
 if(!t||inFlight.has(t.id))return;
 const sim=demo;
 inFlight.add(t.id);
 const prev=t.state;
 if(!automatic)$('#view .dtop [data-do="status"]')?.classList.add('spin');
 try{
  let x;
  if(sim){
   if(!['RUNNING','FAILED','UNVERIFIED'].includes(t.state)){toast('演练中请使用当前任务的主操作');return}
   x={...t,state:t.state==='RUNNING'?'VERIFIED':'RUNNING',attempt:t.state==='RUNNING'?t.attempt:t.attempt+1,updated:new Date().toISOString()};
  }else x=await request('status',{id:t.id});
  updateTask(x,sim);
  if(x.state==='UNKNOWN')paused.add(t.id);
  if(sim===demo&&!dlg.open&&(prev!==x.state||!automatic)){
   if(activeId===t.id&&filter!=='all'&&filter!==group(x))filter='all';
   toast((sim?'演练 · ':'')+nameOf(x)+' · '+label(x),group(x)==='bad');
  }
 }catch(e){
  paused.add(t.id);
  if(sim===demo&&!sim)await sync(true);
  if(sim===demo)toast(e.message+' 已暂停此任务的自动查询。',true)
 }
 finally{
  inFlight.delete(t.id);
  if(sim===demo&&!frozen)render()
 }
}
async function external(repo,path=''){
 if(demo){toast('演练不会访问 GitHub');return}
 if(!/^[\w.-]+\/[\w.-]+$/.test(repo))throw Error('仓库地址无效。');
 await request('openUrl',{url:'https://github.com/'+repo+path});
}
function ps(s){return "'"+String(s).replaceAll("'","''")+"'"}
function codexPrompt(t){
 const cli=real.frozen?`& ${ps(real.engine)} cli`:`python -B ${ps(real.home+'\\ship.py')}`;
 return `项目 ${nameOf(t)} · ${t.version}
任务：${titleOf(t)}
${t.notes||''}
已创建独立工作区：${t.work}
工作分支：${t.branch}
基线：${t.base} @ ${t.start}
请只在上述工作区继续开发，不要再拉取或切换主干。先阅读项目约定，核对路径和分支，完成后运行本项目测试，审查差异，仅提交本次修改。返回提交、测试和验收步骤。由我在发布助手中确认送审，不要自行推送、合并或部署。${demo?'\n本段为演练示例，禁止执行。':`
如需查询已有任务状态，可使用 PowerShell：
$env:SHIP_HOME = ${ps(real.home)}
${cli} status ${ps(t.work)}`}`;
}
function updatedView(t){
 updateTask(t,demo);close();route('home',scope===t.repo?scope:'',t.id);
}
async function action(a,v,b){
 const t=task(v),p=project(v);
 switch(a){
 case 'close':close();return;
 case 'collapse':compact=!compact;storePref('compact',compact?'1':'0');nav();return;
 case 'page':route(v);return;
 case 'resetLog':logRepo='';logState='all';resetScroll();render();return;
 case 'copyLog':await copy(logText());return;
 case 'version':route('home','',v);tab='notes';render();return;
 case 'jumpProject':close();
 case 'project':route('home',v);return;
 case 'jump':close();route('home','',v);return;
 case 'space':spaces();return;
 case 'demo':useDemo(true);return;
 case 'live':useDemo(false);return;
 case 'goAdd':useDemo(false);addProject();return;
 case 'help':help();return;
 case 'settings':prefs();return;
 case 'updates':
  if(demo){toast('请在本机工作区查看 GitHub 发布页');return}
  await request('openUrl',{url:'https://github.com/zhouzhangning/Ky_Auto_Platform/releases/latest'});return;
 case 'savePrefs':
  theme=val('theme');watchOn=$('[name="watch"]').checked;storePref('theme',theme);storePref('watch',watchOn?'1':'0');applyTheme();close();render();toast('设置已保存');return;
 case 'sync':await sync();return;
 case 'search':quick();return;
 case 'filter':filter=v;resetScroll();render();return;
 case 'sort':sortNew=!sortNew;render();return;
 case 'reset':case 'clearquery':filter='all';query='';render();return;
 case 'tab':tab=v;$('#view .detail-scroll').scrollTop=0;render();return;
 case 'select':activeId=v;tab=section==='history'?'notes':'process';$('#view .detail-scroll').scrollTop=0;render();return;
 case 'copy':await copy(v);return;
 case 'copyWork':await copy(t.work);return;
 case 'copyNote':await copy([nameOf(t)+' '+t.version,t.title,t.notes,'状态 · '+label(t),t.review_url||'',t.run_url||'',t.merge||t.head||''].filter(Boolean).join('\n'));return;
 case 'handoff':await copy(codexPrompt(t));return;
 case 'folder':case 'openWork':
  if(demo){toast('演练项目不使用本机目录');return}await request('openFolder',a==='folder'?{repo:v}:{id:v});return;
 case 'projectInfo':config(p);return;
 case 'workflow':await external(p.repo,'/actions/workflows/'+p.workflow);return;
 case 'rename':{
  const name=val('name');if(!name)throw Error('请填写项目名称。');
  if(!demo)await request('rename',{repo:v,name});
  p.name=name;close();render();toast('项目名称已更新');return;
 }
 case 'add':addProject();return;
 case 'pick':{
  const pick=await request('pickFolder');if(pick.path)$('[name="root"]').value=pick.path;return;
 }
 case 'scan':{
  const {path}=await request('pickFolder');if(!path)return;
  const {candidates}=await request('scan',{folder:path});
  $('#found').innerHTML=candidates.map(c=>choice('usePath','FolderGit2',c.name,c.workflows.join(' · '),false,c.root)).join('')||'<p class="sub">未找到带 GitHub 工作流的仓库，请选择其他父目录。</p>';return;
 }
 case 'usePath':$('[name="root"]').value=v;
 case 'identify':{
  const root=val('root'),remote=val('remote')||'origin';
  if(!root)throw Error('请先选择项目根目录。');
  const result=await request('info',{root,remote});
  if(result.registered)throw Error('该项目已接入，请在项目库中查看。');
  if(!result.workflows.length)throw Error('项目中没有 .github/workflows 工作流，请先配置主干发布流程。');
  configure(result,remote);return;
 }
 case 'bind':{
  const {root,remote,repo}=discovered;
  const targets=val('targets').split(/[\s，,]+/).filter(Boolean);
  if(!targets.length)throw Error('请填写至少一个实际发布目标。');
  const result=await request('bind',{root,remote,repo,targets,base:val('base'),workflow:val('workflow'),name:val('name')});
  real.projects.push(result);close();route('home',result.repo);toast('已保存项目配置');return;
 }
 case 'new':iteration(v||(section==='history'?logRepo:''));return;
 case 'edit':iteration('',v);return;
 case 'bump':$('[name="version"]').value=suggest(val('repo'),Number(v));return;
 case 'saveEdit':case 'create':{
  const meta={title:val('title'),version:val('version'),notes:val('notes')},repo=val('repo'),create=a==='create';
  if(!meta.title||!meta.version)throw Error('请填写迭代标题和版本号。');
  if(db().tasks.some(x=>x.repo===repo&&x.id!==v&&x.version?.toLowerCase()===meta.version.toLowerCase()))throw Error('同一项目已有该版本号，请核对迭代记录。');
  const now=new Date().toISOString(),id='example-'+Date.now();
  const x=demo?{...(create?{...project(repo),state:'READY',id,work:'演练工作区 / '+project(repo).name,branch:'codex/'+id,start:'fd42cc44'.repeat(5),created:now}:t),...meta,updated:now}:
   await request(create?'start':'edit',{...meta,repo,id:v});
  updatedView(x);toast(create?'工作区已就绪':'已保存版本说明');return;
 }
 case 'changes':case 'review':
  preview(t,demo?demoCheck(t):await request('inspect',{id:v}),a==='review');return;
 case 'basecheck':{
  const x=await request('baseline',{id:v});modal('远端基线',note(x.current?'创建任务时的基线仍是远端最新提交。':'远端已更新，请在新基线上重新集成并测试。',!x.current)+`<div class="codebox">任务　${esc(x.start)}<br>远端　${esc(x.remote_head)}</div>`,btn('close','','知道了','primary'));return;
 }
 case 'submit':{
  const x=demo?{...t,head:proof,pr:218,state:'WAIT_REVIEW',updated:new Date().toISOString()}:await request('submit',{id:v,confirm:true,expected_head:proof});
  updatedView(x);toast(demo?'已模拟送审':'已提交 PR，等待 GitHub 验收');return;
 }
 case 'prLink':case 'pr':
  if(demo&&a==='pr'){
   updatedView({...t,run_id:9876002,attempt:1,merge:'9fc006de'.repeat(5),state:'RUNNING',updated:new Date().toISOString()});toast('已模拟合并。点击「模拟继续」查看核验结果。');return;
  }
  await external(t.repo,'/pull/'+t.pr);return;
 case 'run':await external(t.repo,'/actions/runs/'+t.run_id);return;
 case 'status':await poll(t);return;
 case 'pause':
  if(!watchOn||paused.has(v)){watchOn=true;storePref('watch','1');paused.delete(v);seen.delete(v);toast('已恢复自动追踪')}else{paused.add(v);toast('已暂停本机查询，云端仍会继续运行')}render();return;
 }
}
document.addEventListener('click',async ev=>{
 const b=ev.target.closest('button[data-do]');if(!b||b.disabled||frozen)return;
 const {do:a,v}=b.dataset;
 const busy=['bind','pick','scan','identify','usePath','create','saveEdit','submit','changes','review','basecheck','rename','openWork','folder'].includes(a);
 if(busy){
  frozen=true;b.disabled=true;b.classList.add('busy');const tip=$('dialog[open] #alert');
  if(tip){
   tip.className='waiting';
   tip.textContent=({create:'正在获取远端基线并创建独立工作区，请稍候…',submit:'正在推送指定提交并核对 PR，请勿重复操作…',identify:'正在识别仓库…',scan:'正在查找项目…'})[a]||'';
  }
 }
 try{await action(a,v,b)}catch(e){
  if(!demo&&['submit','create','bind'].includes(a)){
   if(a==='submit')b.remove();
   await sync(true)
  }
  fail(e)
 }
 finally{if(busy){frozen=false;b.disabled=false;b.classList.remove('busy');const waiting=$('#alert.waiting');if(waiting)waiting.textContent=''}}
});
dlg.addEventListener('cancel',ev=>{if(frozen)ev.preventDefault()});
dlg.addEventListener('input',e=>{if(e.target.id==='quick')results(e.target.value.trim())});
dlg.addEventListener('change',e=>{if(e.target.name==='repo'&&mode==='iteration'){$('[name="version"]').value=suggest(val('repo'),1);baseDesc()}});
document.addEventListener('keydown',ev=>{
 if(frozen)return;
 if(dlg.open){if(ev.key==='Enter'&&ev.target.id==='quick')$('#results button')?.click();return}
 if(ev.ctrlKey&&['k','n'].includes(ev.key.toLowerCase())){ev.preventDefault();if(ev.key.toLowerCase()==='k')quick();else iteration()}
});
setInterval(()=>{
 if(frozen||loading||dlg.open||!watchOn||demo||bootError||inFlight.size>=2)return;
 const now=Date.now();
 const t=real.tasks.filter(t=>pending(t)&&!paused.has(t.id)&&!inFlight.has(t.id)
   &&now-(seen.get(t.id)||0)>(t.state==='WAIT_REVIEW'?35000:15000)).sort((a,b)=>(seen.get(a.id)||0)-(seen.get(b.id)||0))[0];
 if(t){seen.set(t.id,now);poll(t,true)}
},3500);
applyTheme();matchMedia('(prefers-color-scheme:dark)').addEventListener('change',applyTheme);
if(!api){demo=true;demoData=sample();render()}else sync(true);

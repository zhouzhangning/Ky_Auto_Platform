'use strict';
const $=s=>document.querySelector(s), $$=s=>Array.from(document.querySelectorAll(s));
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const ic=(name,size=17)=>`<svg class="i" aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round">${glyphs[name]||glyphs.CircleHelp}</svg>`;
const btn=(a,n,t='',cl='',v='',extra='')=>`<button type="button" data-do="${a}" data-v="${esc(v)}" class="${cl}" ${extra}>${n?ic(n):''}${t}</button>`;
const ib=(a,n,tip,v='',cl='')=>btn(a,n,'','ib '+cl,v,`title="${esc(tip)}" aria-label="${esc(tip)}"`);
const trim=(s,lim=8)=>String(s||'').slice(0,lim);
const api=window.chrome?.webview, queue=new Map();let seq=0;
api?.addEventListener('message',ev=>{
 const m=typeof ev.data==='string'?JSON.parse(ev.data):ev.data, x=queue.get(m.id);if(!x)return;
 clearTimeout(x.timer);queue.delete(m.id);m.ok?x.resolve(m.result):x.reject(new Error(m.error||'操作未能完成'));
});
function request(action,data={}){
 if(!api)return Promise.reject(new Error('请在发布助手桌面程序内打开。'));
 return new Promise((resolve,reject)=>{
  const id=++seq,timer=setTimeout(()=>{queue.delete(id);reject(new Error('等待超时。请先核对记录，不要重复提交。'))},360000);
  queue.set(id,{resolve,reject,timer});api.postMessage({id,action,data});
 });
}
function storePref(k,v){try{localStorage.setItem('relay.'+k,v)}catch{}}
function pref(k,d){try{return localStorage.getItem('relay.'+k)??d}catch{return d}}
const EMPTY=()=>({projects:[],tasks:[],warnings:[],git:'',gh:'',home:'',appVersion:'1.0.1'});
let real=EMPTY(),demoData, demo=false, section='home',scope='',activeId='',filter='all',query='',sortNew=true,tab='process',
    loading=false, lastRead='', bootError='', compact=pref('compact','0')==='1', theme=pref('theme','light'),watchOn=pref('watch','1')==='1',
    paused=new Set(),inFlight=new Set(),seen=new Map(),toastTimer;
const db=()=>demo?demoData:real;
const project=repo=>db().projects.find(p=>p.repo===repo);
const task=id=>db().tasks.find(t=>t.id===id);
const nameOf=t=>project(t.repo)?.name||t.repo.split('/').pop();
const shortTime=t=>new Date(t).toLocaleTimeString('zh-CN',{hour12:false,hour:'2-digit',minute:'2-digit'});
function date(t,full=false){
 if(!t||!Number.isFinite(Date.parse(t)))return '—';
 const d=new Date(t), now=new Date(),pad=n=>('0'+n).slice(-2), part=`${pad(d.getMonth()+1)}-${pad(d.getDate())}`;
 if(full)return `${d.getFullYear()}-${part} ${shortTime(d)}`;
 return d.toDateString()===now.toDateString()?shortTime(d):d.getFullYear()===now.getFullYear()?part:`${d.getFullYear()}-${part}`;
}
const STATES={
 SKIPPED:['bad','发布已跳过'],READY:['dev','开发中'],WAIT_REVIEW:['review','待验收'],WAIT_COMMIT:['run','等待提交'],WAIT_RUN:['run','等待触发'],RUNNING:['run','发布中'],
 VERIFIED:['done','已验证'],UNVERIFIED:['bad','待核实'],FAILED:['bad','发布失败'],CLOSED:['closed','已关闭'],UNKNOWN:['bad','状态未知'],
 CHANGED:['bad','提交已变更'],AMBIGUOUS:['bad','多条运行'],CREATING:['bad','创建待核实'],PUSH_UNCERTAIN:['bad','推送待确认'],PR_UNCERTAIN:['bad','送审待确认']};
const GROUPS=[['all','全部迭代','Layers'],['dev','开发中','CodeXml'],['review','待验收','GitPullRequest'],['run','发布中','Rocket'],['bad','需处理','CircleAlert'],['done','已验证','CircleCheck']];
const group=t=>(STATES[t.state]||STATES.UNKNOWN)[0],label=t=>(STATES[t.state]||STATES.UNKNOWN)[1],
      pill=t=>`<span class="pill ${group(t)}"><i></i>${label(t)}</span>`, titleOf=t=>t.title||t.version||t.branch,
      pending=t=>['review','run'].includes(group(t));
function avatar(p,n=34){
 const j=(p?.repo||'').split('').reduce((x,a)=>x+a.charCodeAt(0),0)%6;
 const k=p?.glyph||['Boxes','Orbit','AppWindow','Layers','Cloud','Package'][j];
 return `<span class="avatar av${p?.color??j}" style="width:${n}px;height:${n}px">${ic(k,Math.round(n*.57))}</span>`;
}
function sample(){
 const x=EMPTY(), records=[
 ['Nova Web','nova','Orbit',0,['worker:nova-api','pages:nova-web']],
 ['Studio Desktop','studio','Box',1,['desktop:studio']],['Docs Hub','docs','Layers',2,['pages:docs']],
 ['Atlas API','atlas','Waypoints',3,['worker:atlas']]];
 x.projects=records.map(([name,key,glyph,color,targets])=>({name,glyph,color,targets,repo:'demo/'+key,base:'main',workflow:'release.yml',root:'示例目录 / '+key,remote:'origin'}));
 const samples=[
 [0,'v2.4.0','新增日历视图与活动筛选','WAIT_REVIEW','可在月历中按活动类型筛选，键盘操作支持跨月切换。',3],
 [1,'v1.8.3','修复多屏窗口位置偏移','RUNNING','修复跨显示器切换时的缩放与定位问题。',12],
 [2,'v3.2.1','更新文档搜索索引','FAILED','调整增量索引构建流程与中文分词。',27],
 [3,'v1.5.0','增加批量导出接口','READY','为报表增加批量导出能力。',80],
 [0,'v2.3.2','优化成员权限设置','VERIFIED','统一组织和项目的权限入口。',1540],
 [1,'v1.8.2','改进自动保存提示','VERIFIED','区分已保存与离线状态。',2890],
 [2,'v3.2.0','优化移动端文档目录','VERIFIED','增加侧边折叠菜单。',4475],
 [3,'v1.4.0','统计接口性能优化','VERIFIED','按日期范围优化查询。',6100]];
 x.tasks=samples.map(([pi,version,title,state,notes,age],i)=>{
  const p=x.projects[pi],dt=new Date(Date.now()-age*60000).toISOString();
  const t={...p,id:'sample-'+i,version,title,state,notes,updated:dt,created:dt,work:'演练工作区 / '+p.name,branch:'codex/'+['calendar','display','search','export','access','save','mobile','stats'][i],start:'bf427ac8'.repeat(5)};
  if(state!=='READY')Object.assign(t,{pr:128-i,head:('b8af99e'+i).repeat(5)});
  if(['RUNNING','FAILED','VERIFIED'].includes(state))Object.assign(t,{merge:('a6f901e'+i).repeat(5),run_id:54321621-i,attempt:1});
  return t;
 });return x;
}
function toast(text,error=false){
 const tip=$('dialog[open] #alert');if(tip){tip.className=error?'':'feedback';tip.textContent=text;tip.scrollIntoView({block:'nearest'});return}
 const node=$('#toast');clearTimeout(toastTimer);node.className='show'+(error?' error':'');
 node.innerHTML=ic(error?'CircleAlert':'CircleCheck')+`<span>${esc(text)}</span>`;toastTimer=setTimeout(()=>node.className='',error?6500:2700);
}
const commands={home:['LayoutDashboard','发布工作台'],projects:['FolderKanban','项目库'],history:['History','版本记录']};
function nav(){
 const scroll=$('.projects-scroll')?.scrollTop||0;
 document.body.classList.toggle('compact',compact);
 const navbtn=(a,n,text,v,isOn=false,addon='')=>btn(a,n,`<span class="grow">${esc(text)}</span>${addon}`,'navbtn '+(isOn?'on':''),v,`title="${esc(text)}"`);
 $('#side').innerHTML=`<div class="brand"><img src="relay.svg" alt=""><b>Relay</b><span>发布助手</span></div>
 <div class="switcher">${btn('space',demo?'FlaskConical':'Monitor',`<span class="grow">${demo?'演练空间':'本机工作区'}</span>${ic('ChevronsUpDown',14)}`,'workspace '+(demo?'demo':''),'','title="切换工作区"')}</div>
 <div class="navset">${Object.entries(commands).map(([k,[n,text]])=>navbtn('page',n,text,k,k===section&&!scope)).join('')}</div>
 <div class="side-label">我的项目 <span>${db().projects.length}</span>${ib('add','Plus','接入项目')}</div>
 <div class="projects-scroll">${db().projects.map(p=>btn('project','',avatar(p,23)+`<span class="grow">${esc(p.name)}</span>`+(db().tasks.some(t=>t.repo===p.repo&&group(t)==='bad')?'<i class="red-dot"></i>':''),'navbtn project '+(scope===p.repo?'on':''),p.repo,`title="${esc(p.name)}"`)).join('')||btn('add','FolderPlus','接入本地项目','emptyadd')}</div>
 <div class="sidebot">${navbtn('help','CircleHelp','使用指南','')+navbtn('settings','Settings','设置','')}<div class="footbrand"><i></i><span>Relay Desktop</span><small>v${esc(real.appVersion)}</small></div></div>`;
 $('.projects-scroll').scrollTop=scroll;
}
function header(){
 $('#header').innerHTML=`<div class="crumb">${ib('collapse','PanelLeft',compact?'展开侧栏':'收起侧栏')}<em></em>${scope?btn('page','','项目库','plain muted','projects')+ic('ChevronRight',14):''}<strong>${esc(scope?project(scope)?.name:commands[section][1])}</strong>${demo?'<span class="demo-badge">演练 · 示例数据</span>':''}</div>
 <div class="tools">${btn('search','Search','搜索 <kbd>Ctrl K</kbd>','searchbtn')+ib('sync','RefreshCw',lastRead?'重新读取本机记录，上次 '+lastRead:'重新读取记录','',loading?'spin':'')+btn(db().projects.length?'new':'add','Plus',db().projects.length?'新建迭代':'接入项目','primary')}</div>`;
}
function landing(){
 return `<div class="welcome scroll"><div class="landing">
 <div class="intro"><div class="kicker">${ic('Layers',15)} RELAY &nbsp; / &nbsp; WORKSPACE</div>
 <h1>从一个本地项目开始</h1><p>连接 GitHub 仓库，在独立的工作区开发。<br>提交审核后，在这里跟踪版本和上线结果。</p>
 <div class="row gap">${btn('add','FolderPlus','接入本地项目','primary big')+btn('demo','Play','体验演练','outline big')}</div></div>
 <div class="hero-art" aria-hidden="true"><div class="lattice"></div><svg viewBox="0 0 460 310" fill="none"><g stroke-width="1.6"><path stroke="#a8b2e9" d="M0 156H98Q116 156 126 138L146 105Q155 89 174 89H346Q365 89 378 73L402 41Q410 30 427 30H460"/><path stroke="#7775ea" d="M35 223H119Q135 223 147 205L170 170Q179 155 198 155H273Q290 155 299 139L318 109Q329 89 345 89H460"/><path stroke="#b7c4e6" d="M92 155H177Q194 155 205 174L233 220Q244 239 262 239H402Q417 239 431 219L460 179"/><path stroke="#b8b5f6" stroke-dasharray="4 6" d="M29 65H112Q129 65 140 85L166 130Q180 155 199 155H460"/></g>
 <g fill="white" stroke="#8e91ea" stroke-width="3"><circle cx="98" cy="156" r="5"/><circle cx="344" cy="89" r="5"/><circle cx="344" cy="239" r="5"/><circle cx="140" cy="85" r="5"/></g></svg>
 <div class="tile mainlogo"><img src="relay.svg" alt=""></div><div class="tile tl">${ic('GitBranch',24)}</div><div class="tile tr">${ic('Cloud',26)}</div><div class="tile br">${ic('CircleCheck',23)}</div></div></div>
 <div class="setup-title"><h3>开始前检查</h3>${btn('sync','RefreshCw','重新检测','plain muted small')}</div>
 <div class="prereqs">${[['Git','GitBranch',real.git,'同步基线，隔离每次开发'],['GitHub CLI','Terminal',real.gh,'创建 PR，跟踪工作流'],['发布工作流','Workflow','','接入时选择仓库中的 YAML 文件']].map(([title,n,path,info],k)=>`<div class="prereq"><div class="pr-icon">${ic(n,20)}</div><div class="grow"><b>${title}</b><div class="sub">${info}</div></div><span class="check ${path?'good':k===2?'':'warn'}" title="${esc(path)}">${ic(path?'CircleCheck':k===2?'CircleDashed':'TriangleAlert',15)}${path?'已检测':k===2?'待配置':'未检测'}</span></div>`).join('')}</div>
 <p class="helper">${ic('ShieldCheck',15)}接入只保存本地配置，不会上传代码。送审和合并需要单独操作。</p></div>`;
}
function projectList(){
 return `<div class="scroll pg"><div class="row between"><div><h2>已接入项目 <small>${db().projects.length}</small></h2><p class="muted">每个项目使用独立的基线、工作流和发布目标。</p></div>${btn('add','FolderPlus','接入项目','outline')}</div>
 <div class="projectgrid">${db().projects.map(p=>{
 const ts=db().tasks.filter(t=>t.repo===p.repo),done=ts.find(t=>t.state==='VERIFIED');
 return `<article class="projectcard"><div class="row gap">${avatar(p,44)}<div class="grow"><button data-do="project" data-v="${esc(p.repo)}" class="project-name cut">${esc(p.name)}</button><div class="mono muted cut">${esc(p.repo)}</div></div>${ib('projectInfo','Settings2','项目配置',p.repo)}</div>
 <div class="row meta">${ic('GitBranch',15)}<span class="cut">${esc(p.base)}</span>${ic('Workflow',15)}<span class="cut">${esc(p.workflow)}</span></div>
 <div class="tags">${p.targets.map(t=>`<span>${esc(t)}</span>`).join('')}</div>
 <div class="row between pcfoot"><span>最近验证 <b>${esc(done?.version||trim(done?.merge)||'—')}</b></span>${btn('new','Plus','新建迭代','plain ink',p.repo)}</div></article>`
 }).join('')}</div></div>`;
}
function render(){
 let focus=$('#view .detail-scroll'), list=$('#view .tasklist'), old=[focus?.scrollTop,list?.scrollTop,$('#view .scroll')?.scrollTop];
 if(scope&&!project(scope))scope='';
 nav();header();
 $('#view').innerHTML=bootError?`<div class="empty">${ic('CircleAlert',35)}<h3>无法读取工作区</h3><p>${esc(bootError)}</p>${btn('sync','RefreshCw','重新连接','primary')}</div>`:!db().projects.length?landing():section==='projects'?projectList():section==='history'?historyView():board();
 [$('#view .detail-scroll'),$('#view .tasklist'),$('#view .scroll')].forEach((e,i)=>{if(e)e.scrollTop=old[i]||0});
}

function board(){
 const repoTasks=db().tasks.filter(t=>!scope||t.repo===scope);
 let chosen=repoTasks.filter(t=>(filter==='all'||group(t)===filter)&&(!query||[t.title,t.version,t.branch,nameOf(t),t.notes,t.merge,t.pr].join(' ').toLowerCase().includes(query.toLowerCase())));
 if(!sortNew)chosen=chosen.slice().reverse();
 const active=chosen.find(t=>t.id===activeId)||chosen[0];
 if(activeId!==active?.id){activeId=active?.id||'';tab='process'}
 const p=project(scope);
 const head=`${demo?`<div class="demobar">${ic('FlaskConical',15)}<span>模拟操作仅在本次演练中生效，不连接 GitHub。</span>${btn('live','','返回本机工作区','plain ink')}</div>`:''}
 ${db().warnings.length?`<div class="notice warning">${esc(db().warnings[0])}</div>`:''}
 ${p?`<div class="projectline row gap">${avatar(p)}<div class="grow"><b>${esc(p.repo)}</b><div class="mono cut muted">${esc(p.root)}</div></div>${btn('projectInfo','Settings2','项目配置','outline',p.repo)}</div>`:''}
 <div class="metrics">${GROUPS.map(([k,txt,n])=>`<button class="metric ${k} ${filter===k?'selected':''}" data-do="filter" data-v="${k}"><span class="metricicon">${ic(n,19)}</span><span>${txt}<b>${k==='all'?repoTasks.length:repoTasks.filter(t=>group(t)===k).length}</b></span></button>`).join('')}</div>`;
 return `<div class="board">${head}<div class="panes ">
 <div class="master"><div class="row between panehead"><h3>${filter==='all'?'近期迭代':GROUPS.find(g=>g[0]===filter)[1]}<small>${chosen.length}</small></h3>${btn('sort',sortNew?'ArrowDown':'ArrowUp',sortNew?'更新时间':'最早更新','plain muted small')}</div>
 ${query?`<div class="searchfilter row between">搜索 “${esc(query)}”${ib('clearquery','X','取消搜索')}</div>`:''}
 <div class="tasklist">${chosen.map(t=>`<button data-do="select" data-v="${esc(t.id)}" class="task ${t.id===activeId?'active':''}">${avatar(project(t.repo),36)}<div class="grow">
 <div class="row gap"><b class="cut">${esc(nameOf(t))}</b><code class="version cut">${esc(t.version||trim(t.head||t.start))}</code><div class="spacer"></div><time>${date(t.updated)}</time></div>
 <div class="tasktitle cut">${esc(titleOf(t))}</div><div class="row between">${pill(t)}<span class="micro mono">${t.pr?'#'+esc(t.pr):esc(trim(t.start))}</span></div></div></button>`).join('')||`<div class="empty">${ic('ListFilter',26)}<h3>${repoTasks.length?'没有匹配的迭代':'还没有迭代记录'}</h3>${repoTasks.length?btn('reset','','清除筛选','plain ink'):'<p>创建工作区后，任务会显示在这里。</p>'}</div>`}</div></div>
 <div class="detail">${active?details(active):`<div class="empty">${ic('Layers',40)}<h3>${repoTasks.length?'请选择其他状态':'开始新版本'}</h3><p>${repoTasks.length?'当前筛选下没有要处理的任务。':'从远端基线创建独立工作区。'}</p>${btn('new','Plus','新建迭代','primary')}</div>`}</div>
 </div></div>`;
}
const detailText={
 SKIPPED:'GitHub 跳过了这次发布。请检查工作流触发条件和仓库变量，核实本次是否需要上线。',
 PUSH_UNCERTAIN:'推送结果不明。请先查询现有审核单和远端任务分支。若确认上次未完成，可重新核对提交后送审。',
 PR_UNCERTAIN:'创建审核单时未返回结果。请在 GitHub 检查该任务分支，必要时手动建立 PR 后查询，避免重复提交。',
 CREATING:'工作区创建中断，请先检查任务目录和 Git 工作树，再决定是否新建。',
 READY:'在独立目录开发并提交变更。送审前可查看文件范围和提交记录。',WAIT_REVIEW:'请在 GitHub 核对变更与检查结果。合并后自动跟踪本次发布。',
 RUNNING:'正在等待目标工作流完成。关闭窗口不会中断云端发布。',WAIT_RUN:'尚未发现与合并提交匹配的运行。请检查主干触发条件。',WAIT_COMMIT:'PR 已合并，正在等待 GitHub 返回合并提交。',
 VERIFIED:'本次运行已通过全部约定核验。这里保留的是当次结果。',FAILED:'工作流未成功。请先核实已生效的目标，再决定如何恢复。',
 UNVERIFIED:'缺少与本次提交匹配的线上核验。即使工作流成功，也不能确认已上线。',UNKNOWN:'上次请求结果不明确。先查询已有记录，避免重复送审。',
 CHANGED:'远端提交已经改变，请重新检查变更和验收版本。',AMBIGUOUS:'匹配到多次运行，需要手动核对。',CLOSED:'此 PR 已关闭，未合并。'};
function details(t){
 const p=project(t.repo),g=group(t),idx=g==='dev'?0:g==='review'?1:t.state==='VERIFIED'?4:t.state==='UNVERIFIED'?3:t.merge||t.run_id?2:1;
 const pathBtns=btn('openWork','FolderOpen','工作目录','outline',t.id)+ib('copyWork','Copy','复制目录路径',t.id);
 const msg=t.repo==='zhouzhangning/ky_auto_platform'&&t.workflow==='release.yml'&&['WAIT_RUN','SKIPPED'].includes(t.state)?
 '自动发布需要开启 RELAY_AUTO_RELEASE 并将 VERSION 的变更合入 main。手动发布的结果请在 GitHub Releases 查看。':detailText[t.state]||t.message||'请先检查工作目录和云端状态。';
 const canWatch=pending(t)&&!demo, watching=canWatch&&watchOn&&!paused.has(t.id);
 const act=g==='dev'?btn('handoff','Terminal','复制 Codex 指令','outline',t.id)+btn('review','GitPullRequest','检查并送审','primary',t.id):
   g==='review'?btn('review','GitCommitHorizontal','核对变更','outline',t.id)+btn('pr','ExternalLink',demo?'模拟验收合并':'在 GitHub 验收','primary',t.id):
   g==='closed'?btn('new','Plus','新建迭代','primary',t.repo):
   (t.state==='PUSH_UNCERTAIN'?btn('review','GitCommitHorizontal','重新核对','outline',t.id):'')+(t.run_url||t.run_id?btn('run','ExternalLink','运行日志','outline',t.id):'')+(g==='done'?btn('new','Plus','下一版本','primary',t.repo):btn('status','RefreshCw',demo?'模拟继续':'查询结果','primary',t.id));
 const meta=(txt,v,copy=false)=>`<div class="metaline"><span>${txt}</span><code class="cut" title="${esc(v)}">${esc(v||'—')}</code>${copy&&v?ib('copy','Copy','复制',v):''}</div>`;
 const line=`<div class="flow">${['本地开发','审核合并','自动部署','线上核验'].map((s,i)=>{
 const passed=i<idx,now=i===idx,styl=now?(g==='bad'||g==='closed'?'err':'now'):passed?'passed':'';
 return `<div class="station ${styl}"><span>${passed?ic('Check',14):now?ic(g==='bad'?'CircleAlert':['CodeXml','GitPullRequest','CloudUpload','ShieldCheck'][i],15):i+1}</span><b>${s}</b></div>`}).join('')}</div>`;
 const basic=`${line}<div class="result ${g}"><div class="row gap">${ic(g==='bad'?'CircleAlert':g==='done'?'CircleCheck':g==='run'?'Activity':'Info',16)}<strong>${label(t)}</strong>${canWatch?btn('pause',watching?'Pause':'Play',watching?'暂停追踪':'继续追踪','plain small',t.id):''}</div><p>${esc(msg)}</p>${t.checked_utc?`<p class="small muted">上次查询 · ${date(t.checked_utc,true)}</p>`:''}${t.missing?.length?`<p>缺少核验 · ${esc(t.missing.join(' / '))}</p>`:''}</div>
 <div class="subheading">发布目标 <small>${t.targets.length}</small></div>
 ${t.targets.map(k=>`<div class="target">${ic(k.startsWith('desktop:')?'Monitor':k.startsWith('pages:')?'Globe':'Cloud',17)}<span class="mono cut">${esc(k)}</span><div class="spacer"></div><span class="small ${g==='done'?'good':'muted'}">${g==='done'?'核验通过':g==='bad'?'待核实':g==='run'?'待核验':'未开始'}</span></div>`).join('')}
 ${meta('工作流',t.workflow)}${meta('开发分支',t.branch,true)}
 ${t.pr?`<div class="metaline"><span>审核单</span>${btn('prLink','GitPullRequest','#'+esc(t.pr),'plain ink',t.id)}</div>`:''}
 ${t.run_id?meta('运行编号',String(t.run_id)+' · 第 '+t.attempt+' 次'):''}`;
 const notes=`<div class="subheading">迭代说明${ib('edit','Pencil','编辑版本与说明',t.id)}</div><div class="noteblock">${esc(t.notes||'暂未填写说明。')}</div><div class="row gap">${btn('copyNote','Copy','复制版本记录','outline',t.id)}${btn('handoff','Terminal','复制 Codex 指令','outline',t.id)}</div><div class="subheading">版本信息</div>${meta('创建于',date(t.created,true))}${meta('最后更新',date(t.updated,true))}${meta('项目仓库',t.repo,true)}${meta('基线分支',t.base)}${meta('基线提交',t.start,true)}${meta('送审提交',t.head,true)}${meta('合并提交',t.merge,true)}${meta('工作区路径',t.work,true)}`;
 return `<div class="detail-scroll"><div class="dtop row gap">${avatar(p,38)}<div class="grow"><div class="row gap"><b class="cut">${esc(nameOf(t))}</b><code class="version cut">${esc(t.version||trim(t.start))}</code></div><div class="muted small cut">${esc(t.repo)}</div></div>${ib('edit','Pencil','编辑版本与说明',t.id)}${ib('status','RefreshCw','查询此任务',t.id,inFlight.has(t.id)?'spin':'')}</div>
 <h2>${esc(titleOf(t))}</h2><div class="row gap minor">${ic('Clock3',14)}${date(t.updated,true)}<span>·</span>${ic('GitBranch',14)}<span class="cut">${esc(t.base)}</span></div>
 <div class="tabs">${[['process','发布进度'],['notes','版本说明'],['files','代码变更']].map(([k,n])=>btn('tab','',n,tab===k?'chosen':'',k)).join('')}</div>
 ${tab==='notes'?notes:tab==='files'?`<div class="subheading">本机工作区</div><p class="codebox">${esc(t.work)}</p><div class="row gap">${pathBtns}</div><div class="subheading">提交与文件</div><p class="muted">对比当前工作树与创建迭代时的基线，展示提交和文件清单。</p>${btn('changes','Files','查看变更','outline',t.id)}${!demo?btn('basecheck','GitCompareArrows','检查远端基线','plain ink',t.id):''}`:basic}
 </div><div class="dactions row gap">${ib('openWork','FolderOpen','打开工作目录',t.id)}<div class="spacer"></div>${act}</div>`;
}

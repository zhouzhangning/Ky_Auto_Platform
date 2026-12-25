'use strict';
// Discovery is read-only. Bind revalidates the selected remote before saving.
let lookup=0, pendingLookup, localRemotes=[];
function addProject(){
 if(demo)return modal('接入真实项目',note('项目登记功能在本机工作区使用。演练进度将保留至本次关闭软件。'),foot('goAdd','返回本机并接入'));
 ++lookup;discovered=null;localRemotes=[];
 modal('接入本地项目',`<div class="row between pathlabel"><b>本地仓库</b>${btn('scan','FolderSearch','从父目录查找','plain ink small')}</div>
 <div class="row gap pathline"><input name="root" aria-label="本地仓库路径" placeholder="选择或粘贴本地 Git 仓库根目录" autocomplete="off" autofocus>
 ${btn('pick','FolderOpen','浏览','outline')}</div>
 <div id="found"></div><div id="remoteInfo" aria-live="polite"></div>
 <div id="projectFields"></div>`,
 `<span class="sub connect-hint">${ic('ShieldCheck',15)} 仅保存本机配置</span><div class="spacer"></div>${foot('bind','保存并接入','','Check')}`,'wide connect','add');
 clearLookup();
}
function rootValue(){
 const raw=val('root');
 return /^"[^"]+"$/.test(raw)?raw.slice(1,-1).trim():raw;
}
function clearLookup(){
 clearTimeout(pendingLookup);
 ++lookup;discovered=null;localRemotes=[];
 $('#alert').textContent='';$('#projectFields').innerHTML='';
 $('#found').innerHTML='';dlg.querySelector('[data-do="bind"]').disabled=true;
 $('#remoteInfo').innerHTML=`<div class="pathintro">${ic('GitBranch',19)}<div><strong>自动识别 Git 远程</strong>
 <p class="sub">只需本地目录，无需输入 GitHub 网址或 origin。多个远程可分别选择。</p></div></div>`;
}
function currentLookup(id){return lookup===id&&mode==='add'&&dlg.open&&!!$('#remoteInfo')}
function lookupError(error){
 $('#remoteInfo').innerHTML=note(esc(error),true)+btn('identify','RefreshCw','重新识别','plain ink small retry');
}
function queueLookup(now=false){
 clearLookup();
 const root=rootValue(), id=lookup;
 if(!root)return;
 if(/^(?:https?:\/\/|git@|ssh:\/\/)/i.test(root)){
  lookupError('这里需要电脑上的项目文件夹。请先将仓库克隆到本地，再选择根目录。');return;
 }
 $('#remoteInfo').innerHTML=`<p class="lookup-progress spin">${ic('RefreshCw',15)} 正在读取本地 Git 配置…</p>`;
 pendingLookup=setTimeout(async()=>{
  if(!currentLookup(id))return;
  try{
   const d=await request('remotes',{root});
   if(!currentLookup(id))return;
   localRemotes=d.remotes;
   if(!localRemotes.length)return lookupError('此仓库没有 Git 远程。请在 Git 中关联 GitHub 仓库，或重新选择已有远程的本地项目。');
   if(localRemotes.length===1){
    const r=localRemotes[0];
    if(!r.repo||r.error)return lookupError(r.error||'无法使用此远程，请检查 GitHub 地址。');
    return selectRemote(0)
   }
   const choices=localRemotes.map((r,i)=>`<option value="${i}" ${r.error||!r.repo?'disabled':''}>${esc(r.name||'不可用的远程')}　·　${esc(r.repo||r.error)}</option>`).join('');
   $('#remoteInfo').innerHTML=item(`<select name="remoteChoice"><option value="">请选择要使用的 GitHub 仓库</option>${choices}</select>`,'Git 远程 · '+localRemotes.length+' 个')+
    (localRemotes.some(r=>r.repo&&!r.error)?'':note('未找到可用的 GitHub 远程，请核对仓库地址和推送设置。',true));
  }catch(e){if(currentLookup(id))lookupError(e.message)}
 },now?0:380);
}
async function selectRemote(index){
 const id=++lookup;
 discovered=null;$('#projectFields').innerHTML='';$('#alert').textContent='';
 dlg.querySelector('[data-do="bind"]').disabled=true;
 const selected=localRemotes[index];
 if(!selected||!selected.repo||selected.error)return;
 if(localRemotes.length===1)$('#remoteInfo').innerHTML='';
 $('#projectFields').innerHTML=`<p class="lookup-progress spin">${ic('RefreshCw',15)} 正在核对分支与工作流…</p>`;
 try{
  const result=await request('info',{root:rootValue(),remote:selected.name});
  if(!currentLookup(id))return;
  if(result.repo!==selected.repo)throw Error('远程配置已变化，请重新识别仓库。');
  if(result.registered||real.projects.some(p=>p.repo===result.repo)){
   $('#projectFields').innerHTML=note('这个仓库已接入。请在项目库查看原有配置和版本记录。')+btn('jumpProject','FolderGit2','查看已接入项目','plain ink retry',result.repo);
   return;
  }
  if(!result.workflows.length)throw Error('此项目没有 GitHub Actions 工作流。请先在 .github/workflows 中配置部署文件，再重新识别。');
  configure(result,selected.name);
 }catch(e){
  if(currentLookup(id))$('#projectFields').innerHTML=note(esc(e.message),true)+btn('identify','RefreshCw','重新识别','plain ink small retry');
 }
}
function configure(d,remote){
 discovered={...d,remote};
 const best=d.workflows.find(x=>/^(deploy|release|cloudflare)\.ya?ml$/i.test(x))||d.workflows.find(x=>/deploy|release|cloudflare/i.test(x))||d.workflows[0];
 const nm=d.root.split(/[\\/]/).pop();
 const relay=d.repo==='zhouzhangning/ky_auto_platform';
 $('#projectFields').innerHTML=`<div class="repohead selected-repo">${ic('FolderGit2',22)}<div class="grow"><b class="cut" title="${esc(d.repo)}">${esc(d.repo)}</b><div class="sub cut">${esc(remote)}　·　GitHub</div></div>${ib('identify','RefreshCw','重新识别')}</div>
 <div class="formgrid">${field('name','项目名称',nm,'','maxlength="80"')+field('base','远端基线分支',d.default_base||'main')}</div>
 ${item(`<select name="workflow">${opts(d.workflows.map(w=>[w,w]),best)}</select>`,'GitHub Actions 工作流')}
 ${field('targets','部署目标',relay?'desktop:relay':'','例如 worker:my-api, pages:my-web','autocomplete="off"','填写工作流核验的目标，多个目标用逗号分隔。')}
 <div id="flowHint"></div>
 <div class="worklocation">${ic('FolderOpen',15)}<span>工作区</span><code>${esc(d.work_parent||'')}</code></div>`;
 dlg.querySelector('[data-do="bind"]').disabled=false;
 workflowHint();
}
function workflowHint(){
 const workflow=val('workflow');
 $('#flowHint').innerHTML=/^(checks?|ci|tests?|lint)\.ya?ml$/i.test(workflow)
   ?note('这个文件名通常用于运行测试。请确认它包含部署和线上核验步骤。仅通过测试不会标记为已发布。',true)
   :discovered.repo==='zhouzhangning/ky_auto_platform'&&workflow==='release.yml'
    ?note('桌面版发布默认手动触发。开启自动发布后，合并到 main 并更新 VERSION 才会发布。')
    :note('请确认工作流监听基线分支推送，并为每个目标配置线上核验步骤。');
}

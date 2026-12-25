const {chromium}=require(process.env.RELAY_PLAYWRIGHT||'playwright');
const assert=require('node:assert/strict'),fs=require('node:fs');
fs.mkdirSync('.build',{recursive:true});
const url=require('node:url').pathToFileURL(require('node:path').resolve('web/index.html')).href;
(async()=>{
const browser=await chromium.launch({channel:'msedge',headless:true,args:['--disable-background-networking','--disable-sync','--no-first-run']});
try{
const page=await browser.newPage({offline:true,viewport:{width:1370,height:824}});page.setDefaultTimeout(3600);
const errors=[];page.on('pageerror',e=>{errors.push(e.message);console.log(e.message)});page.on('console',m=>{if(m.type()==='error')console.log(m.text())});
await page.addInitScript(()=>{
let receive;
const mock={projects:[],tasks:[],warnings:[],home:'D:\\Relay',git:'git.exe',gh:'gh.exe',appVersion:'1.0.1'};
const one={name:'team.dev',repo:'abc/demo',error:''},two={name:'origin',repo:'abc/fork',error:''};
window.chrome.webview={addEventListener(e,fn){receive=fn},postMessage(m){
const {root,remote}=m.data;
const result=m.action==='snapshot'?mock:m.action==='remotes'?{root,remotes:root.endsWith('empty')?[]:root.endsWith('multi')?[one,two,{name:'bad',error:'不可用'}]:[one]}:
 m.action==='info'?{root,repo:remote==='origin'?two.repo:one.repo,work_parent:'D:\\Relay\\work',default_base:'main',workflows:['checks.yml','deploy.yml']}:
 m.action==='scan'?{candidates:[{name:'demo',root:'D:\\demo',workflows:['checks.yml','deploy.yml']}]}:
 m.action==='bind'?m.data:m.action==='pickFolder'?{path:'D:\\demo'}:{ok:true};setTimeout(()=>receive({data:{id:m.id,result,ok:true}}),root?.endsWith('slow')?850:20)}}
});
await page.goto(url);
const act=(k,v)=>page.locator('[data-do="'+k+'"]'+(v===undefined?'':'[data-v="'+v+'"]')).first().click();
const snap=name=>page.screenshot({path:'.build/'+name+'.png'});
await page.waitForSelector('.welcome');await snap('home');
await act('add');const root=page.locator('[name=root]'),save=page.locator('[data-do=bind]');
assert.equal(await page.locator('input[name=remote]').count(),0);assert.ok(await save.isDisabled());
await root.fill('https://github.com/example/app');await page.getByText(/这里需要电脑/).waitFor();
await root.fill('D:\\empty');await page.getByText(/没有 Git 远程/).waitFor();
await root.fill('D:\\slow');await page.waitForTimeout(470);await root.fill('D:\\multi');
await page.waitForSelector('[name=remoteChoice]');await page.waitForTimeout(500);assert.ok(await save.isDisabled());await snap('multi');
assert.equal(await page.locator('option:disabled').count(),1);
await page.selectOption('[name=remoteChoice]','1');await page.getByText('abc/fork',{exact:true}).waitFor();assert.ok(await save.isEnabled());
await page.selectOption('[name=workflow]','checks.yml');await page.getByText(/仅通过测试/).waitFor();
await page.selectOption('[name=remoteChoice]','');assert.ok(await save.isDisabled());
await act('scan');await act('usePath');await page.getByText('abc/demo',{exact:true}).waitFor();
await act('close');await act('add');await act('pick');await page.waitForSelector('[name="targets"]');await snap('bind');
assert.ok((await page.innerText('.selected-repo')).includes('team.dev'));assert.equal(await page.inputValue('[name=workflow]'),'deploy.yml');
await page.fill('[name="targets"]','pages:demo');await act('bind');await page.waitForSelector('.board');
await act('space');await act('demo');await page.waitForSelector('.result.review');await page.waitForTimeout(280);await snap('desk');await act('pr');await page.waitForSelector('.result.run');
await page.locator('.dactions [data-do="status"]').click();await page.waitForSelector('.result.done');await act('new');
await page.fill('[name="title"]','创建迭代测试');await act('bump','2');await snap('new');await act('create');
await page.waitForSelector('.result.dev');await act('review');await snap('confirm');await act('submit');await page.waitForSelector('.result.review');
await act('tab','notes');await act('edit');await page.fill('[name="notes"]','版本更新确认');await act('saveEdit');await act('tab','notes');
assert.ok((await page.innerText('.noteblock')).includes('版本更新确认'));
await act('page','projects');await snap('projects');await act('page','history');await snap('history');
assert.equal(await page.locator('button.logrow').count(),9);await page.selectOption('#logRepo','demo/nova');await page.selectOption('#logState','done');
assert.equal(await page.locator('button.logrow').count(),2);await act('copyLog');await act('version');await page.waitForSelector('.noteblock');
await page.keyboard.press('Control+k');await page.fill('#quick','创建迭代测试');await page.keyboard.press('Enter');
await page.waitForSelector('.detail-scroll');await act('settings');await page.selectOption('[name="theme"]','dark');await act('savePrefs');
await page.setViewportSize({width:970,height:620});await snap('dark');
for(const k of ['dev','review','run','done','bad','all'])await act('filter',k);
await act('collapse');await act('space');await page.locator('dialog [data-do="live"]').click();await page.waitForSelector('.board');await snap('compact');
await act('new');await page.fill('[name="title"]','窄屏测试');await page.fill('[name="notes"]','中文长文本'.repeat(120));await snap('mobile');await act('close');
assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
console.log('Interactivity OK; errors:',errors);assert.equal(errors.length,0)
}finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})

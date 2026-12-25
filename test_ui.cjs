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
const mock={projects:[],tasks:[],warnings:[],home:'D:\\Relay',git:'git.exe',gh:'gh.exe',appVersion:'1.0.0'};
window.chrome.webview={addEventListener(e,fn){receive=fn},postMessage(m){
const result=m.action==='snapshot'?mock:m.action==='info'?{root:'D:\\demo',repo:'abc/demo',default_base:'main',workflows:['deploy.yml']}:
 m.action==='bind'?m.data:m.action==='pickFolder'?{path:'D:\\demo'}:{ok:true};setTimeout(()=>receive({data:{id:m.id,result,ok:true}}),20)}}
});
await page.goto(url);
const act=(k,v)=>page.locator('[data-do="'+k+'"]'+(v===undefined?'':'[data-v="'+v+'"]')).first().click();
const snap=name=>page.screenshot({path:'.build/'+name+'.png'});
await page.waitForSelector('.welcome');await snap('home');
await act('add');await act('pick');await page.waitForTimeout(120);await act('identify');await page.waitForSelector('[name="targets"]');await snap('bind');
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

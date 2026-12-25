"""Windows packaged-app smoke test. Run explicitly: python -B test_exe.py [path-to-exe]."""
import ctypes
import argparse
from contextlib import contextmanager
from ctypes import wintypes
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time

CDP = r"""
const [port,root,phase,repo]=process.argv.slice(1);
const remote=repo!=='example/relay-fixture';
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const deadline=Date.now()+45000;
async function target(){
 while(Date.now()<deadline){
   try {
    const tabs=await (await fetch('http://127.0.0.1:'+port+'/json/list')).json();
    const page=tabs.find(t=>t.url==='https://relay.invalid/index.html'&&t.webSocketDebuggerUrl);
    if(page){
     const address=new URL(page.webSocketDebuggerUrl);
     if(!['127.0.0.1','localhost'].includes(address.hostname)||address.port!==port||address.protocol!=='ws:')throw Error('Not loopback');
     return address;
    }
   }catch{}
   await sleep(250);
 }
 throw Error('The application WebView2 page was not reachable');
}
(async()=>{
 // Attach to the WebView target directly. Older WebView2 versions need not expose a browser context.
 const socket=new WebSocket(await target());
 await new Promise((resolve,reject)=>{socket.onopen=resolve;socket.onerror=()=>reject(Error('WebView2 socket failed'))});
 let seq=0;
 async function evaluate(expression){
  return new Promise((resolve,reject)=>{
   const id=++seq,timer=setTimeout(()=>reject(Error('WebView2 did not respond')),5000);
   socket.onmessage=event=>{
    const answer=JSON.parse(event.data);
    if(answer.id!==id)return;
    clearTimeout(timer);
    if(answer.error||answer.result.exceptionDetails)return reject(Error('WebView2 evaluation failed: '+JSON.stringify(answer.error||answer.result.exceptionDetails).slice(0,200)));
    resolve(answer.result.result.value);
   };
   socket.send(JSON.stringify({id,method:'Runtime.evaluate',params:{expression,returnByValue:true}}));
  });
 }
 const q=JSON.stringify;
 const elem=s=>'document.querySelector('+q(s)+')';
 async function waitFor(s,timeout=15000){
   for(const end=Date.now()+timeout;Date.now()<end;){
    if(await evaluate('Boolean('+elem(s)+'?.getClientRects().length)'))return;
    await sleep(120);
   }
   throw Error('Missing visible element '+s);
 }
 async function text(s){await waitFor(s);return evaluate(elem(s)+'.innerText')}
 async function click(s){await waitFor(s);await evaluate(elem(s)+'.click()')}
 async function fill(s,v){
  await waitFor(s);
  await evaluate('((e,v)=>{e.value=v;e.dispatchEvent(new Event("input",{bubbles:true}));})('+elem(s)+','+q(v)+')');
 }
 try{
  if(phase==='bind'){
   await click('.welcome button[data-do=add]');
   await fill('input[name=root]',root);
   const alias=remote?'origin':'team.dev';
   if(!(await text('.selected-repo')).includes(alias)) throw Error('Wrong alias');
   if(await evaluate('!!document.querySelector("input[name=remote]")')) throw Error('Unexpected remote input');
   if(remote&&!(await text('.worklocation')).includes('.relay-work')) throw Error('Wrong work folder');
   await fill('[name=targets]','desktop:relay-fixture');
   await fill('input[name=name]','中文验收');
   await click('[data-do=bind]:enabled');
  }
  const name=await text('#side [data-do=project][data-v="'+repo+'"]');
  if(!name.includes('中文验收'))throw Error('Chinese name not displayed');
  if(remote){
   if(phase==='bind'){
    await click('#header button[data-do=new]');
    await fill('input[name=title]','只读远端验收');
    await click('button[data-do=create]');
   }
   await waitFor('.result.dev',65000);
   if(!(await text('.detail-scroll h2')).includes('只读远端验收')) throw Error('Task not restored');
   await click('button[data-do=review]');
   await waitFor('dialog[open] .notice');
   if(!(await text('dialog[open]')).includes('此工作区尚无新提交。')) throw Error('Missing empty diff warning');
   if(await evaluate('!!document.querySelector("[data-do=submit]")'))throw Error('Unexpected submit button');
   await click('dialog[open] button[data-do=close]');
  }
  console.log(phase,'OK',name);
 }catch(e){
  console.error(await evaluate('document.body.innerText.slice(-750)'));
  throw e;
 }finally{socket.close()}
})().catch(e=>{console.error(e);process.exit(1)});
"""


def close(proc, cache):
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    if proc.poll() is None:
        k.OpenEventW.restype = wintypes.HANDLE
        handle = k.OpenEventW(2, False, "Local\\RelayTestClose-" + str(proc.pid))
        if handle:
            k.SetEvent(wintypes.HANDLE(handle))
            k.CloseHandle(wintypes.HANDLE(handle))
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
    # WebView2 owns its profile after the parent exits. Probe without modifying it.
    lockfile = cache / "browser/EBWebView/lockfile"
    k.CreateFileW.restype = wintypes.HANDLE
    until = time.monotonic() + 30
    while time.monotonic() < until:
        handle = k.CreateFileW(str(lockfile), 0x80, 0, None, 3, 0, None)
        if handle != wintypes.HANDLE(-1).value:
            k.CloseHandle(wintypes.HANDLE(handle))
            break
        if ctypes.get_last_error() in (2, 3):
            break
        time.sleep(0.3)
    time.sleep(0.8)


@contextmanager
def isolated_copy(parent):
    folder = tempfile.TemporaryDirectory(prefix="Relay-", dir=parent)
    root = Path(folder.name).resolve()
    try:
        yield root
    finally:
        # Browser cache databases and anti-virus scans can release files later.
        until = time.monotonic() + 45
        while True:
            if root.parent != parent or root.resolve() != root:
                raise RuntimeError("Unexpected test directory: " + str(root))
            try:
                folder.cleanup()
                break
            except OSError:
                if time.monotonic() >= until:
                    raise
                time.sleep(0.5)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("exe", type=Path, nargs="?", default=Path(__file__).with_name("发布助手.exe"))
    parser.add_argument("--read-public", action="store_true", help="Clone/fetch Ky_Auto_Platform over HTTPS in a temporary directory")
    args = parser.parse_args()
    src = args.exe
    repo = "zhouzhangning/ky_auto_platform" if args.read_public else "example/relay-fixture"
    with isolated_copy(src.resolve().parent) as temp:
        exe = Path(shutil.copy2(src, temp / "发布助手.exe"))
        git = temp / "中文验收"
        git.mkdir()
        data = git if args.read_public else temp / "data"
        hooks = temp / "hooks"
        hooks.mkdir()
        env = {k:v for k,v in os.environ.items() if not k.upper().startswith(("GIT_", "GH_", "WEBVIEW2_"))}
        env.update(SHIP_HOME=str(data), RELAY_CACHE=str(temp / "cache"), RELAY_TEST_OFFSCREEN="1",
                   GIT_ALLOW_PROTOCOL="file", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                   GIT_TEMPLATE_DIR=str(hooks), GIT_TERMINAL_PROMPT="0")
        if args.read_public:
            env["GIT_ALLOW_PROTOCOL"]="https"
            subprocess.run(["git","clone","--no-tags","--single-branch","-b","main",
                            "https://github.com/zhouzhangning/Ky_Auto_Platform.git",str(git)],
                           cwd=temp,env=env,check=True,timeout=120)
        else:
            for params in (["init","-b","main"],["remote","add","team.dev","https://github.com/example/relay-fixture.git"]):
                subprocess.run(["git",*params],cwd=git,env=env,check=True)
            workflow = git / ".github/workflows/deploy.yml"
            workflow.parent.mkdir(parents=True)
            workflow.write_text("name: Desktop smoke test\non: push\n", encoding="utf-8")
        for phase in ("bind","reopen"):
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = str(sock.getsockname()[1])
            env["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = "--remote-debugging-port=" + port
            proc = subprocess.Popen([str(exe)], cwd=temp, env=env)
            try:
                subprocess.run([env.get("RELAY_NODE","node"),"-e",CDP,port,str(git),phase,repo],
                               cwd=Path(__file__).resolve().parent,env=env,check=True,timeout=135)
                profiles = json.loads((data/"state/projects.json").read_text(encoding="utf-8"))
                assert len(profiles)==1 and profiles[0]["repo"]==repo
                assert profiles[0]["targets"]==["desktop:relay-fixture"]
                if args.read_public:
                    work, = (git.parent/(git.name+".relay-work")).iterdir()
                    assert not (git/"work").exists()
                    sha = subprocess.check_output(["git","rev-parse","HEAD"],cwd=git,env=env)
                    assert subprocess.check_output(["git","rev-parse","HEAD"],cwd=work,env=env)==sha
                    print("Isolated worktree matches main", sha.decode().strip())
                else:
                    assert not (data/"work").exists()
            finally:
                close(proc, temp / "cache")
            assert proc.returncode==0, proc.returncode


if __name__ == "__main__":
    main()

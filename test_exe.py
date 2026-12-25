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
const {chromium}=require(process.env.RELAY_PLAYWRIGHT || 'playwright');
const [port,root,phase,repo]=process.argv.slice(1);
const remote=repo!=='example/relay-fixture';
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
(async()=>{
 const url='http://127.0.0.1:'+port;
 const end=Date.now()+45000;
 while(Date.now()<end){
   try {
    const tabs=await (await fetch(url+'/json/list')).json();
    if(tabs.some(t=>t.url.startsWith('https://relay.invalid/index.html'))) break;
   } catch {}
   await sleep(250);
 }
 const browser=await chromium.connectOverCDP(url,{timeout:5000});
 const page=browser.contexts().flatMap(c=>c.pages()).find(p=>p.url().startsWith('https://relay.invalid/index.html'));
 if(!page) throw Error('Missing Relay WebView');
 page.setDefaultTimeout(12000);
 const el=s=>page.locator(s+':visible').first();
 try{
  if(phase==='bind'){
   await el('button[data-do=add]').click();
   await el('input[name=root]').fill(root);
   await el('.selected-repo').waitFor();
   const alias=remote?'origin':'team.dev';
   if(!(await el('.selected-repo').innerText()).includes(alias)) throw Error('Wrong alias');
   if(await page.locator('input[name=remote]').count()) throw Error('Unexpected remote input');
   if(remote&&!(await el('.worklocation').innerText()).includes('.relay-work')) throw Error('Wrong work folder');
   await el('[name=targets]').fill('desktop:relay-fixture');
   if(await el('input[name=name]').count()) await el('input[name=name]').fill('中文验收');
   await el('[data-do=bind]').click();
  }
  const item=el('#side [data-do=project][data-v="'+repo+'"]');
  await item.waitFor();
  if(!(await item.innerText()).includes('中文验收')) throw Error('Chinese name not displayed');
  if(remote){
   if(phase==='bind'){
    await el('button[data-do=new]').click();
    await el('input[name=title]').fill('只读远端验收');
    await el('button[data-do=create]').click();
   }
   await el('.result.dev').waitFor({timeout:65000});
   if(!(await el('.detail-scroll h2').innerText()).includes('只读远端验收')) throw Error('Task not restored');
   await el('button[data-do=review]').click();
   await page.getByText('此工作区尚无新提交。').waitFor();
   if(await el('[data-do=submit]').count()) throw Error('Unexpected submit button');
   await el('button[data-do=close]').click();
  }
  console.log(phase, 'OK', await item.innerText());
 } catch(e){
  console.error((await page.locator('body').innerText()).slice(-900));
  throw e;
 } finally { await browser.close(); }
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

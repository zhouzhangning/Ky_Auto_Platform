"""Path-based GitHub PR release helper. Python 3.11+, Git and GitHub CLI."""
from __future__ import annotations

import argparse
import collections
import contextlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid
from urllib.parse import urlencode


def data_root():
    configured = Path(os.environ.get("SHIP_HOME", ""))
    return configured.resolve() if configured.is_absolute() else Path(__file__).resolve().parent


HOME = data_root()
REPO = r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}/[a-zA-Z0-9_.-]{1,100}"
SHA = r"[0-9a-f]{40}"
KEY = r"t-[0-9a-f]{12}"


class Stop(Exception):
    """An operation would be ambiguous, or its success cannot be confirmed."""


def require(ok, why):
    if not ok:
        raise Stop(why)


def echo(info):
    print(json.dumps(info, ensure_ascii=False, separators=(",", ":")), flush=True)


def prepare_external_tools():
    """Reset the PyInstaller DLL search path before the desktop worker starts threads."""
    if sys.platform == "win32" and getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        import ctypes
        if not ctypes.windll.kernel32.SetDllDirectoryW(None):
            raise ctypes.WinError()


def command_env():
    env = dict(os.environ, GH_HOST="github.com", GH_PROMPT_DISABLED="1",
               GIT_TERMINAL_PROMPT="0", GH_NO_UPDATE_NOTIFIER="1", NO_COLOR="1")
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE",
                "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GH_REPO"):
        env.pop(key, None)
    for key in list(env):
        if key.upper().startswith(("_PYI_", "_MEIPASS", "PYINSTALLER_")):
            del env[key]
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle and "PATH" in env:
        root = Path(bundle).resolve()
        env["PATH"] = os.pathsep.join(item for item in env["PATH"].split(os.pathsep)
                                    if item and not Path(os.path.abspath(item.strip('"'))).is_relative_to(root))
    return env


def run(args, *, data=None, timeout=60):
    env = command_env()
    try:
        r = subprocess.run(args, cwd=HOME if HOME.is_dir() else Path(__file__).resolve().parent,
                           env=env, shell=False, capture_output=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                           input=data if data is not None else b"", timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise Stop(f"{args[0]} 超时，写操作可能已生效，请先用 status 查询。") from exc
    if r.returncode:
        # Never echo URLs with embedded credentials or arbitrary remote log data.
        reason = r.stderr.decode("utf-8", "replace")
        code = re.search(r"HTTP [0-9]{3}", reason)
        operation = args[3] if args[0] == "git" else args[1]
        raise Stop(f"{args[0]} {operation} 失败 ({code[0] if code else r.returncode})。"
                   "核对仓库权限、登录和网络。发起写入后先查 status，不要盲目重发。")
    return r.stdout.decode("utf-8", "strict").strip()


def git(root, *args):
    return run(["git", "-C", str(root), *args], timeout=180)


def api(path, body=None):
    args = ["gh", "api", "--hostname", "github.com", "--method",
            "GET" if body is None else "POST", "-H", "X-GitHub-Api-Version: 2026-03-10", path]
    if body is not None:
        args += ["--input", "-"]
    return json.loads(run(args, data=None if body is None else json.dumps(body).encode()))


def root_at(path):
    path = Path(path).resolve(strict=True)
    require(path == Path(git(path, "rev-parse", "--show-toplevel")).resolve(),
            "请给出 Git 工作树根目录，不能用仓库里的子目录。")
    return path


def common(root):
    return Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()


# Sensitive-looking names must not be echoed even when they are syntactically
# valid ref names. Never return the actual URL to the desktop renderer.
_TOKEN_HINT = re.compile(r"(?:gh[pousr]_|github_pat_|glpat-)", re.IGNORECASE)


def valid_remote_name(name):
    return (isinstance(name, str) and 0 < len(name) <= 256
            and not _TOKEN_HINT.search(name)
            and all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", part)
                    and ".." not in part and not part.endswith((".", ".lock"))
                    for part in name.split("/")))


def parse_remote(url):
    match = re.fullmatch(r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)("
                         + REPO + r")/?", url, re.IGNORECASE)
    require(match and not _TOKEN_HINT.search(url),
            "请使用不含凭据的 GitHub.com HTTPS 或 SSH 地址。")
    repo = match[1].removesuffix(".git")
    require(repo.split("/")[1] not in ("", ".", ".."), "仓库标识无效。")
    return repo.lower()


def remote_repo(root, remote):
    require(valid_remote_name(remote),
            "请选择本地 Git 远程名称（如 origin）。可用 git remote 查看名称，无需填写仓库网址。")
    try:
        urls = git(root, "remote", "get-url", "--all", remote).splitlines()
        push = git(root, "remote", "get-url", "--push", "--all", remote).splitlines()
    except Stop as exc:
        raise Stop("无法读取该远程，请用 git remote 确认名称和地址后重新识别。") from exc
    require(len(urls) == len(push) == 1, "要求唯一的抓取和推送地址。")
    repo = parse_remote(urls[0])
    require(repo == parse_remote(push[0]), "推送和抓取地址不属于同一仓库。")
    mirror = git(root, "config", "--type=bool", "--default=false", "--get", f"remote.{remote}.mirror")
    require(mirror == "false", "禁止使用镜像推送远程。")
    return repo


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with tmp.open("x", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


@contextlib.contextmanager
def locked(name):
    # OS releases the advisory lock on process exit, including an interrupted wait.
    locks = HOME / "state" / "locks"
    locks.mkdir(parents=True, exist_ok=True)
    with (locks / name).open("a+b") as f:
        try:
            if os.name == "nt":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise Stop("已有操作正在更新同一条记录，请稍后查看。") from exc
        yield


def registry():
    f = HOME / "state" / "projects.json"
    return read(f) if f.exists() else []


def bind(root, repo, remote, base, workflow, targets):
    root = root_at(root)
    require(re.fullmatch(REPO, repo) and remote_repo(root, remote) == repo.lower(),
            "登记仓库和实际 Git 远程不一致。")
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./-]*", base), "基线分支名无效。")
    git(root, "check-ref-format", "--branch", base)
    require(re.fullmatch(r"[a-zA-Z0-9_-][\w.-]*\.ya?ml", workflow), "请给出工作流文件名。")
    require(targets and len(set(targets)) == len(targets) and all(
        re.fullmatch(r"[a-z0-9-]+:[a-z0-9_.-]+", t) for t in targets),
        "每个目标须唯一，格式为类型:全局唯一名称，使用小写。")
    profile = dict(root=str(root), common=str(common(root)), repo=repo.lower(),
                   remote=remote, base=base, workflow=workflow, targets=sorted(targets))
    with locked("projects"):
        all_projects = registry()
        for p in all_projects:
            if p == profile:
                return profile
            require(Path(p["common"]) != Path(profile["common"]) and p["repo"] != profile["repo"],
                    "此仓库已登记，变更绑定前请人工核对登记表。")
            require(not set(targets).intersection(p["targets"]), "部署目标已由其他登记项目负责。")
        save(HOME / "state" / "projects.json", all_projects + [profile])
    return profile


def info(root, remote):
    root = root_at(root)
    shared = common(root)
    return dict(root=str(root), repo=remote_repo(root, remote),
                branch=git(root, "branch", "--show-current") or "DETACHED",
                dirty=bool(git(root, "status", "--porcelain")),
                worktrees=sum(line.startswith("worktree ") for line in
                              git(root, "worktree", "list", "--porcelain").splitlines()),
                workflows=sorted(p.name for p in (root / ".github/workflows").glob("*.y*ml")),
                registered=any(Path(p["common"]) == shared and Path(p["root"]) == root
                               for p in registry()))


def work_parents():
    # Only these locations can contain a task. Never derive a parent from a task file.
    return HOME / "work", HOME.parent / (HOME.name + ".relay-work")


def _direct(path):
    try:
        require(path.resolve() == path, "工作区或任务记录路径发生跳转，请核对目录。")
    except (OSError, RuntimeError) as exc:
        raise Stop("无法核实工作区或任务记录路径，请检查目录权限和链接。") from exc
    return path


def work_parent(root):
    """Choose the new task location without changing existing records or creating folders."""
    root = Path(root).resolve()
    normal, sibling = work_parents()
    parent = sibling if root == HOME else normal
    require(not parent.is_relative_to(root),
            "数据目录位于项目内部。请将 SHIP_HOME 指向仓库外的独立目录，重启后重新接入。")
    require(not parent.exists() or parent.is_dir(), "工作区位置已被文件占用，请检查工作目录。")
    return _direct(parent)


def task_file(key):
    require(isinstance(key, str) and re.fullmatch(KEY, key), "无效的任务编号。")
    return _direct(HOME / "state" / "tasks" / (key + ".json"))


def record(work):
    work = Path(work).absolute()
    require(work.parent in work_parents() and re.fullmatch(KEY, work.name),
            "请使用 start 返回的独立任务路径。")
    _direct(work)
    return task_file(work.name)


def load_task(work):
    task = read(record(work))
    require(isinstance(task, dict) and isinstance(task.get("work"), str)
            and Path(task["work"]) == Path(work).resolve(), "任务目录和记录不匹配。")
    if Path(task["work"]).parent != HOME / "work":
        require(isinstance(task.get("root"), str) and Path(task["root"]) == HOME,
                "外部工作区只能用于数据目录所在的项目。")
    return task


def pin(task):
    save(record(task["work"]), task)


def validate_work(task):
    key = record(task["work"]).stem
    require(task.get("branch") == f"codex/{key}" and task["branch"] != task.get("base"),
            "任务分支与工作目录不匹配或与基线相同，禁止推送。")
    require(isinstance(task.get("start"), str) and re.fullmatch(SHA, task["start"]),
            "任务起始提交无效，请核对记录。")
    path = root_at(task["work"])
    profile = {key: task[key] for key in
               ("root", "common", "repo", "remote", "base", "workflow", "targets")}
    require(profile in registry(),
            "登记表有变动，旧任务不能继续写入。")
    require(common(path) == Path(task["common"]) and remote_repo(path, task["remote"]) == task["repo"],
            "仓库位置或远程发生变化。")
    require(git(path, "branch", "--show-current") == task["branch"], "工作分支已改变。")


def start(root):
    root = root_at(root)
    if root.parent in work_parents() and re.fullmatch(KEY, root.name):
        task = load_task(root)
        validate_work(task)
        return task
    profiles = [p for p in registry() if root == Path(p["root"]) and common(root) == Path(p["common"])]
    require(len(profiles) == 1, "此根目录尚未登记，请先核对 info，再用 bind 登记。")
    p = profiles[0]
    require(remote_repo(root, p["remote"]) == p["repo"], "远程已改变。")
    key = "t-" + uuid.uuid4().hex[:12]
    folder, branch = work_parent(root) / key, "codex/" + key
    require(branch != p["base"], "任务分支与基线相同，请重试。")
    require(not folder.exists() and not root.is_relative_to(folder)
            and not folder.is_relative_to(root), "任务目录必须位于项目外部。")
    require(not record(folder).exists(), "任务编号已存在，请重试。")
    try:
        folder.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise Stop(f"无法创建工作区 {folder.parent}，请检查目录权限。") from exc
    _direct(folder.parent)
    require(not git(root, "branch", "--list", branch), "任务名重复，请重试。")
    # Never advance origin/main or touch FETCH_HEAD in the caller's checkout.
    git(root, "fetch", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head",
        "--refmap=", "--no-prune", p["remote"], f"refs/heads/{p['base']}:refs/heads/{branch}")
    sha = git(root, "rev-parse", "--verify", "refs/heads/" + branch)
    task = dict(p, work=str(folder), branch=branch, start=sha, state="CREATING")
    pin(task)
    git(root, "worktree", "add", str(folder), branch)
    validate_work(task)
    require(git(folder, "rev-parse", "HEAD") == sha, "工作树基线不匹配。")
    task["state"] = "READY"
    pin(task)
    return task

def run_matches(t, row):
    return (row.get("event") == "push" and row.get("head_branch") == t["base"]
            and row.get("head_sha") == t["merge"]
            and row.get("path") == ".github/workflows/" + t["workflow"]
            and (row.get("repository") or {}).get("full_name", t["repo"]).lower() == t["repo"])


def probe(t):
    """Bind a single production run and require current-attempt evidence for every target."""
    require(t.get("targets") and re.fullmatch(SHA, t["merge"]), "缺少目标或合并提交。")
    prefix = f"repos/{t['repo']}/actions"
    t.pop("missing", None)
    if "run_id" not in t:
        filters = urlencode(dict(branch=t["base"], event="push", head_sha=t["merge"], per_page=100))
        rows = api(f"{prefix}/workflows/{t['workflow']}/runs?{filters}")
        matches = [r for r in rows["workflow_runs"] if run_matches(t, r)]
        if rows["total_count"] > len(rows["workflow_runs"]) or len(matches) > 1:
            return "AMBIGUOUS"
        if not matches:
            return "WAIT_RUN"
        t["run_id"] = int(matches[0]["id"])
    path = f"{prefix}/runs/{t['run_id']}"
    row = api(path)
    if not run_matches(t, row) or row["id"] != t["run_id"]:
        return "UNVERIFIED"
    t["attempt"] = attempt = int(row["run_attempt"])
    t["run_url"] = f"https://github.com/{t['repo']}/actions/runs/{t['run_id']}"
    if row["status"] != "completed":
        return "RUNNING"
    if row["conclusion"] == "skipped":
        return "SKIPPED"
    if row["conclusion"] != "success":
        return "FAILED"
    proof = collections.defaultdict(list)
    page, seen = 1, set()
    while True:
        extra = f"&page={page}" if page > 1 else ""
        result = api(f"{path}/attempts/{attempt}/jobs?per_page=100{extra}")
        for job in result["jobs"]:
            if (job["id"] in seen or job.get("run_attempt") != attempt
                    or job.get("run_id") != t["run_id"] or job.get("head_sha") != t["merge"]):
                return "UNVERIFIED"
            seen.add(job["id"])
            for step in job.get("steps") or []:
                proof[step["name"]].append(all(item.get("status") == "completed" and
                    item.get("conclusion") == "success" for item in (job, step)))
        if len(seen) == result["total_count"]:
            break
        if not result["jobs"] or len(seen) > result["total_count"] or page >= 50:
            return "UNVERIFIED"
        page += 1
    t["missing"] = [k for k in t["targets"] if proof[f"verify-live {k} {t['merge']}"] != [True]]
    if t["missing"]:
        return "UNVERIFIED"
    # A rerun may have started between reading the metadata and reading the steps.
    last = api(path)
    if not run_matches(t, last) or int(last["run_attempt"]) != attempt:
        return "RUNNING"
    return "VERIFIED" if last["status"] == "completed" and last["conclusion"] == "success" else "UNVERIFIED"


def find_pr(t):
    query = urlencode(dict(state="all", base=t["base"], head=t["repo"].split("/")[0] + ":" + t["branch"]))
    rows = api(f"repos/{t['repo']}/pulls?{query}")
    require(len(rows) <= 1, "匹配到多个 PR，需人工核对。")
    if rows:
        item = rows[0]
        require(item["head"]["repo"]["full_name"].lower() == t["repo"]
                and item["head"]["ref"] == t["branch"] and item["base"]["ref"] == t["base"],
                "PR 对应的仓库或分支不匹配。")
        return int(item["number"])
    return None


def read_pr(t):
    fields = "number,state,isCrossRepository,baseRefName,headRefName,headRefOid,mergeCommit"
    row = json.loads(run(["gh", "pr", "view", str(t["pr"]), "-R", "github.com/" + t["repo"],
                          "--json", fields]))
    require(row["number"] == t["pr"] and row["isCrossRepository"] is False
            and row["baseRefName"] == t["base"] and row["headRefName"] == t["branch"],
            "PR 仓库或目标分支已改变，停止关联。")
    return row


def submit(work, expected_head=None):
    """Write only the recorded feature branch. Never update a production ref or dispatch."""
    with locked("submit-" + record(work).stem):
        return _submit(Path(work).resolve(), expected_head)


def _submit(work, expected_head):
    t = load_task(work)
    validate_work(t)
    require(not t.get("merge") and t["state"] != "CREATING", "此任务不能再提交。")
    require(not git(work, "status", "--porcelain"), "有未提交文件，请先审核并提交本次变更。")
    head = git(work, "rev-parse", "HEAD")
    require(expected_head is None or head == expected_head, "本地提交已变更，请重新核对后送审。")
    require(head != t["start"], "没有新提交。")
    git(work, "merge-base", "--is-ancestor", t["start"], head)
    refs = git(work, "ls-remote", "--exit-code", t["remote"], "refs/heads/" + t["base"])
    require(refs.split()[0] == t["start"], "远端基线已前进。保留当前任务，基于最新基线重新集成并验证。")
    route = "repos/" + t["repo"]
    repo = api(route)
    require(repo["full_name"].lower() == t["repo"] and repo["archived"] is False, "远端仓库不可用或已更名。")
    flow = api(route + "/actions/workflows/" + t["workflow"])
    require(flow["path"] == ".github/workflows/" + t["workflow"] and flow["state"] == "active",
            "指定工作流尚未启用。")
    number = t.get("pr") or find_pr(t)
    if number:
        t["pr"] = number
        row = read_pr(t)
        require(row["state"] == "OPEN" and row["headRefOid"] in
                (t.get("head"), t.get("previous_head"), head),
                "PR 已关闭、合并或被其他提交更新，先查询状态。")
        if row["headRefOid"] == head:
            t.pop("previous_head", None)
            t.update(head=head, state="WAIT_REVIEW")
            pin(t)
            return t
        git(work, "merge-base", "--is-ancestor", row["headRefOid"], head)
        # An interrupted push can leave the existing PR on its prior revision.
        # Permit a retry only if the remote still matches a known commit.
        t["previous_head"] = row["headRefOid"]
    require(t.get("state") != "PR_UNCERTAIN" or number,
            "上次创建 PR 结果不明。请先在 GitHub 查找该分支，必要时手工开 PR 后再 status。")
    t.update(head=head, state="PUSH_UNCERTAIN")
    pin(t)
    git(work, "push", "--no-follow-tags", "--recurse-submodules=no", t["remote"],
        f"{head}:refs/heads/{t['branch']}")
    if not number:
        t.update(state="PR_UNCERTAIN")
        pin(t)
        title = git(work, "log", "-1", "--format=%s", head)[:160] or t["branch"]
        opened = api(route + "/pulls", dict(title=title, base=t["base"], head=t["branch"],
                     body="Review the current head commit, checks and preview before merging."))
        t["pr"] = int(opened["number"])
    checked = read_pr(t)
    require(checked["headRefOid"] == head, "PR 远端头提交与本地不一致，请先检查远端。")
    t.pop("previous_head", None)
    t["state"] = "WAIT_REVIEW"
    pin(t)
    return t


def refresh(t):
    if "head" not in t:
        return t["state"]
    if not t.get("pr"):
        n = find_pr(t)
        if not n:
            return t["state"]
        t["pr"] = n
    if not t.get("merge"):
        row = read_pr(t)
        if row["headRefOid"] != t["head"]:
            return "CHANGED"
        if row["state"] == "OPEN":
            return "WAIT_REVIEW"
        if row["state"] != "MERGED":
            return "CLOSED"
        merged = (row.get("mergeCommit") or {}).get("oid", "")
        if not re.fullmatch(SHA, merged):
            return "WAIT_COMMIT"
        t["merge"] = merged
    return probe(t)

LABEL = dict(READY="工作区已就绪", CREATING="工作区待核实", WAIT_REVIEW="等待验收合并",
             SKIPPED="已跳过发布，检查工作流条件与版本号",
             WAIT_RUN="已合并，尚未确认工作流触发", WAIT_COMMIT="合并提交待确认",
             RUNNING="云端执行中", FAILED="工作流未成功，核查各目标实际状态",
             VERIFIED="本次工作流已通过全部约定的线上核验", UNVERIFIED="缺少有效线上核验，不能确认发布",
             CHANGED="PR 头提交已改变，需重新验收", AMBIGUOUS="多个运行匹配，需核查",
             CLOSED="PR 已关闭，未合并", PUSH_UNCERTAIN="推送待确认", PR_UNCERTAIN="PR 创建待确认")
PENDING = {"WAIT_REVIEW", "WAIT_RUN", "WAIT_COMMIT", "RUNNING"}


def show(t):
    keys = ("work", "repo", "branch", "base", "start", "workflow", "targets", "head", "pr",
            "merge", "run_id", "attempt", "run_url", "missing", "state", "checked_utc")
    data = {k: t[k] for k in keys if k in t}
    data["message"] = LABEL.get(t["state"], t["state"])
    if t.get("pr"):
        data["review_url"] = f"https://github.com/{t['repo']}/pull/{t['pr']}"
    return data


def check(t):
    """Refresh a task held under locked(record(work).stem). Return the new state."""
    try:
        t["state"] = refresh(t)
    except (Stop, OSError, ValueError, KeyError, TypeError, KeyboardInterrupt):
        # Preserve the exact run ID when the request for its jobs failed.
        if t.get("pr"):
            t["state"] = "UNKNOWN"
            pin(t)
        raise
    t["checked_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    pin(t)
    return t["state"]


def watch(work, seconds):
    until = time.monotonic() + seconds
    last, delay = None, 5
    while True:
        with locked(record(work).stem):
            t = load_task(work)
            state = check(t)
        change = (state, t.get("head"), t.get("run_id"), t.get("attempt"))
        if change != last:
            echo(show(t))
            last, delay = change, 5
        if state not in PENDING:
            return 0 if state in ("VERIFIED", "READY") else 1
        left = until - time.monotonic()
        if seconds == 0 or left <= 0:
            if seconds:
                echo(dict(state="TIMEOUT", message="本机已停止等待，云端未取消。用 watch 继续查询。"))
            return 3
        time.sleep(min(delay, left))
        delay = min(30, delay + 5)


def main():
    cli = argparse.ArgumentParser(description="GitHub 同仓 PR 发布助手。只向任务分支推送，用户在 GitHub 合并。")
    sub = cli.add_subparsers(dest="cmd", required=True)
    for cmd, description in [
        ("info", "离线识别 Git 仓库和工作流"), ("bind", "首次登记本地项目"),
        ("start", "从登记分支的远端最新提交创建独立任务，传任务目录则续作"),
        ("submit", "推送已提交的任务，创建或更新 PR 并等待"),
        ("watch", "按任务续查到完成"), ("status", "按任务查询一次"),
        ("projects", "列出已登记项目，不联网"),
        ("list", "查看本机所有任务的上次记录，离线")]:
        p = sub.add_parser(cmd, help=description)
        if cmd not in ("list", "projects"):
            p.add_argument("path", type=Path)
        if cmd in ("info", "bind"):
            p.add_argument("--remote", default="origin")
        if cmd == "bind":
            p.add_argument("--repo", required=True)
            p.add_argument("--base", required=True)
            p.add_argument("--workflow", required=True)
            p.add_argument("--target", dest="targets", action="append", required=True)
        if cmd in ("submit", "watch"):
            p.add_argument("--seconds", type=int, default=1800)
    a = cli.parse_args()
    if a.cmd == "projects":
        echo(registry())
    elif a.cmd == "list":
        for path in sorted((HOME / "state" / "tasks").glob("t-*.json"),
                           key=lambda p: p.stat().st_mtime, reverse=True):
            echo(show(read(path)))
    elif a.cmd == "info":
        echo(info(a.path, a.remote))
    elif a.cmd == "bind":
        echo(bind(a.path, a.repo, a.remote, a.base, a.workflow, a.targets))
    elif a.cmd == "start":
        echo(show(start(a.path)))
    else:
        seconds = getattr(a, "seconds", 0)
        require(0 <= seconds <= 86400, "等待时间应为 0 到 86400 秒。")
        if a.cmd == "submit":
            with locked(record(a.path).stem):
                task = submit(a.path.resolve())
            echo(show(task))
        return watch(a.path, seconds)
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        sys.exit(main())
    except (Stop, OSError, ValueError, KeyError, TypeError) as exc:
        echo(dict(state="UNKNOWN", message=str(exc) if isinstance(exc, Stop)
                  else f"无法确认结果 ({type(exc).__name__})。核对工具、路径、配置和接口返回。"))
        sys.exit(2)
    except KeyboardInterrupt:
        echo(dict(state="INTERRUPTED", message="已停止本机等待，未取消云端操作。请用 status 查询。"))
        sys.exit(3)

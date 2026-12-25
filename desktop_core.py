"""Synchronous, allowlisted desktop API. The host sets ship.HOME and runs calls off the UI thread."""
from __future__ import annotations

from datetime import datetime, timezone
import os
from pathlib import Path
import re
import shutil
import stat

import ship

PROJECT_KEYS = ("repo", "root", "remote", "base", "workflow", "targets")
META = {"version": 80, "title": 256, "notes": 10000}
MAX_PROJECTS = 100
MAX_FILES = 500
MAX_COMMITS = 100


def _text(data, key, limit=256, *, default=None):
    value = data.get(key, default)
    ship.require(isinstance(value, str) and "\0" not in value, f"字段 {key} 无效。")
    value = value.strip()
    ship.require(default is not None or value, f"请填写 {key}。")
    ship.require(len(value) <= limit, f"字段 {key} 最长 {limit} 个字符。")
    return value


def _folder(value):
    path = Path(value)
    ship.require(path.is_absolute() and not str(path).startswith(("\\\\", "//")),
                 "请选择本机目录的完整路径。")
    ship.require(path.is_dir(), "找不到目录，请确认路径仍然存在。")
    return path.resolve(strict=True)


def _iso(timestamp=None):
    dt = datetime.now(timezone.utc) if timestamp is None else datetime.fromtimestamp(timestamp, timezone.utc)
    return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _names_file():
    return ship.HOME / "state" / "desktop_names.json"


def _names():
    path = _names_file()
    names = ship.read(path) if path.exists() else {}
    ship.require(isinstance(names, dict) and all(isinstance(v, str) for v in names.values()),
                 "项目名称文件有误，请检查 desktop_names.json。")
    return names


def _project(profile, names):
    item = {key: profile[key] for key in PROJECT_KEYS}
    ship.require(re.fullmatch(ship.REPO, item["repo"]), "项目仓库标识无效。")
    item["name"] = names.get(item["repo"]) or Path(item["root"]).name or item["repo"]
    return item


def _profile(repo):
    matches = [p for p in ship.registry() if p["repo"] == repo.lower()]
    ship.require(len(matches) == 1, "项目未登记或登记重复，请重新检查项目清单。")
    return matches[0]


def _rename(profile, name):
    with ship.locked("desktop_names"):
        names = _names()
        if name:
            names[profile["repo"]] = name
            ship.save(_names_file(), names)
        return _project(profile, names)


def _work(key):
    path = ship.task_file(key)
    task = ship.read(path)
    ship.require(isinstance(task, dict) and isinstance(task.get("work"), str), "任务目录记录无效。")
    work = Path(task["work"])
    ship.require(work.is_absolute() and ship.record(work) == path, "任务对应的目录已改变。")
    return work


def _task(task):
    ship.require(re.fullmatch(ship.REPO, task["repo"]), "任务仓库标识无效。")
    path = ship.record(task["work"])
    st = path.stat()
    created = task.get("created") or _iso(getattr(st, "st_birthtime", st.st_mtime))
    row = ship.show(task)
    row.update(id=path.stem, created=created, updated=_iso(st.st_mtime))
    for key in META:
        row[key] = task.get(key, "")
    # The view only receives generated GitHub links, not addresses from the disk.
    row.pop("run_url", None)
    if isinstance(row.get("run_id"), int):
        row["run_url"] = f"https://github.com/{task['repo']}/actions/runs/{row['run_id']}"
    return row


def _snapshot():
    projects, tasks, warnings = [], [], []
    invalid = (OSError, ValueError, TypeError, KeyError, AttributeError, ship.Stop)
    try:
        names = _names()
    except invalid:
        names = {}
        warnings.append("项目名称文件暂时无法读取，已使用目录名。")
    try:
        for profile in ship.registry():
            projects.append(_project(profile, names))
    except invalid:
        warnings.append("登记表读取异常，请检查 state/projects.json。")
    for path in (ship.HOME / "state" / "tasks").glob("t-*.json"):
        try:
            tasks.append(_task(ship.load_task(_work(path.stem))))
        except invalid:
            warnings.append(f"无法读取任务记录 {path.name}，已跳过。")
    tasks.sort(key=lambda t: (t["updated"], t["id"]), reverse=True)
    return dict(projects=projects, tasks=tasks, warnings=warnings, home=str(ship.HOME),
                git=shutil.which("git") or "", gh=shutil.which("gh") or "")


def _plain(path):
    # Scan only direct entries, without walking junctions or symlinks.
    st = path.lstat()
    return not (stat.S_ISLNK(st.st_mode) or
                getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _scan(data):
    folder = _folder(_text(data, "folder", 32767))
    candidates = []
    for root in folder.iterdir():
        try:
            if not root.is_dir() or not _plain(root):
                continue
            if not (root / ".git").exists() or not _plain(root / ".git"):
                continue
            config = root / ".github"
            workflows = config / "workflows"
            if not config.is_dir() or not _plain(config) or not workflows.is_dir() or not _plain(workflows):
                continue
            files = sorted(p.name for p in workflows.iterdir()
                           if p.suffix in {".yml", ".yaml"} and _plain(p) and p.is_file())
            if files:
                candidates.append(dict(root=str(root), name=root.name, workflows=files))
                if len(candidates) >= MAX_PROJECTS:
                    break
        except OSError:
            continue
    return {"candidates": sorted(candidates, key=lambda p: p["name"].casefold())}


def _remotes(data):
    """List local aliases only. Resolve and verify each independently without fetching."""
    root = _folder(_text(data, "root", 32767))
    try:
        root = ship.root_at(root)
        names = ship.git(root, "remote").splitlines()
    except ship.Stop as exc:
        raise ship.Stop("无法读取 Git 仓库，请选择包含 .git 的项目根目录并检查访问权限。") from exc
    rows = []
    for name in names:
        if not ship.valid_remote_name(name):
            rows.append(dict(name="", repo="", error="远程名称格式不受支持或可能包含凭据，已隐藏。"))
            continue
        try:
            repo = ship.remote_repo(root, name)
        except ship.Stop as exc:
            rows.append(dict(name=name, repo="", error=str(exc)))
        except UnicodeError:
            rows.append(dict(name=name, repo="", error="无法读取远程地址，请检查 Git 配置的字符编码。"))
        else:
            rows.append(dict(name=name, repo=repo, error=""))
    return {"root": str(root), "remotes": rows}


def _info(data):
    root = _folder(_text(data, "root", 32767))
    remote = _text(data, "remote", default="origin")
    details = ship.info(root, remote)
    details["work_parent"] = str(ship.work_parent(root))
    # A local symbolic reference is enough. Discovery must never fetch or push.
    prefix = f"refs/remotes/{remote}/"
    try:
        ref = ship.git(root, "symbolic-ref", "--quiet", prefix + "HEAD")
    except ship.Stop:
        ref = ""
    details["default_base"] = ref.removeprefix(prefix) if ref.startswith(prefix) else "main"
    return details


def _bind(data):
    name = _text(data, "name", default="")
    targets = data.get("targets")
    ship.require(isinstance(targets, list) and targets and all(isinstance(t, str) for t in targets),
                 "请填写至少一个部署目标。")
    root = _folder(_text(data, "root", 32767))
    workflow = _text(data, "workflow")
    ship.require(re.fullmatch(r"[a-zA-Z0-9_-][\w.-]*\.ya?ml", workflow),
                 "请选择工作流文件名。")
    ship.require((root / ".github" / "workflows" / workflow).is_file(),
                 "未找到该工作流文件，请重新识别项目。")
    profile = ship.bind(root, _text(data, "repo"), _text(data, "remote", default="origin"),
                        _text(data, "base"), workflow, [t.strip() for t in targets])
    return _rename(profile, name)


def _metadata(data):
    return {key: _text(data, key, limit, default="") for key, limit in META.items() if key in data}


def _start(data):
    profile = _profile(_text(data, "repo"))
    meta = _metadata(data)
    root = _folder(profile["root"])
    ship.require(root.parent not in ship.work_parents(), "请从原项目目录创建迭代。")
    started = ship.start(root)
    with ship.locked(ship.record(started["work"]).stem):
        task = ship.load_task(started["work"])
        task.update(meta, created=_iso())
        ship.pin(task)
        return _task(task)


def _inspect(task):
    work = _folder(task["work"])
    ship.validate_work(task)
    base = task["start"]
    ship.require(re.fullmatch(ship.SHA, base), "任务缺少有效基线。")
    head = ship.git(work, "rev-parse", "--verify", "HEAD")
    ship.require(re.fullmatch(ship.SHA, head), "无法识别当前提交。")
    log = ship.git(work, "log", "--no-show-signature", "-z", "--format=%H%x00%s",
                   f"--max-count={MAX_COMMITS + 1}", f"{base}..{head}", "--")
    fields = log.split("\0")
    commits = [dict(sha=sha, title=title[:500]) for sha, title in zip(fields[::2], fields[1::2])]
    diff = ship.git(work, "diff", "--no-ext-diff", "--no-textconv", "--name-status",
                    "-z", "--no-renames", base, "--").split("\0")
    changes = {name: status for status, name in zip(diff[::2], diff[1::2]) if name}
    # Ordinary changes are already in the diff. Include untracked and conflicted files too.
    status = ship.git(work, "status", "--porcelain=v2", "-z", "--no-renames", "--untracked-files=all")
    for item in status.split("\0"):
        if item.startswith("? "):
            changes[item[2:]] = "??"
        elif item.startswith("u "):
            changes[item.split(" ", 10)[-1]] = "U"
        elif item.startswith("1 "):
            fields = item.split(" ", 8)
            changes.setdefault(fields[-1], fields[1].strip(".") or "M")
    files = [dict(path=p, status=s) for p, s in sorted(changes.items())[:MAX_FILES]]
    return dict(head=head, dirty=bool(status), commits=commits[:MAX_COMMITS], files=files,
                truncated=len(changes) > MAX_FILES or len(commits) > MAX_COMMITS)


def _baseline(task):
    work = _folder(task["work"])
    ship.validate_work(task)
    ref = "refs/heads/" + task["base"]
    result = ship.git(work, "ls-remote", "--refs", "--exit-code", task["remote"], ref)
    found = result.split()
    ship.require(len(found) == 2 and found[1] == ref and re.fullmatch(ship.SHA, found[0]),
                 "远端基线无法唯一定位，请核查登记分支。")
    return dict(base=task["base"], start=task["start"], remote_head=found[0],
                current=task["start"] == found[0])


def _open_folder(data):
    if "id" in data:
        work = _work(data["id"])
        task = ship.load_task(work)
        path = _folder(task["work"])
        ship.require(path == work.resolve(), "任务目录已改变。")
    else:
        profile = _profile(_text(data, "repo"))
        path = _folder(profile["root"])
        ship.require(path == Path(profile["root"]), "登记目录已改变。")
    ship.require(hasattr(os, "startfile"), "当前系统不支持打开资源管理器。")
    os.startfile(str(path))
    return {"ok": True}


def _action(action, data):
    if action == "snapshot":
        return _snapshot()
    if action == "scan":
        return _scan(data)
    if action == "remotes":
        return _remotes(data)
    if action == "info":
        return _info(data)
    if action == "bind":
        return _bind(data)
    if action == "rename":
        return _rename(_profile(_text(data, "repo")), _text(data, "name"))
    if action == "start":
        return _start(data)
    if action == "openFolder":
        return _open_folder(data)
    ship.require(action in ("submit", "status", "edit", "inspect", "baseline"), "不支持此操作。")
    work = _work(data.get("id"))
    with ship.locked(work.name):
        task = ship.load_task(work)
        if action == "inspect":
            return _inspect(task)
        if action == "baseline":
            return _baseline(task)
        if action == "submit":
            ship.require(data.get("confirm") is True, "请先确认送审。")
            expected = _text(data, "expected_head", 40, default="")
            ship.require(re.fullmatch(ship.SHA, expected), "请先检查当前提交，再确认送审。")
            task = ship.submit(work, expected_head=expected)
        elif action == "status":
            ship.check(task)
        else:
            task.setdefault("created", _task(task)["created"])
            task.update(_metadata(data))
            ship.pin(task)
        return _task(task)


def handle(action: str, data: dict) -> dict:
    """Only registered projects and internally identified tasks may perform operations."""
    ship.require(isinstance(action, str) and isinstance(data, dict), "桌面操作参数无效。")
    try:
        return _action(action, data)
    except FileNotFoundError as exc:
        if exc.filename in ("git", "gh"):
            raise ship.Stop(f"未找到 {exc.filename}，请先安装并检查 PATH。") from exc
        raise ship.Stop("记录或文件不存在，请刷新列表并检查工作目录、Git 与 GitHub CLI。") from exc
    except PermissionError as exc:
        raise ship.Stop("没有权限访问文件，请检查项目目录与数据目录的读写权限。") from exc
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        raise ship.Stop("操作未能完成，请检查本机记录、Git 工具和工作目录。") from exc

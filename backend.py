"""Local JSON-lines bridge for Relay. No TCP port and no arbitrary command API."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import os
import sys
import threading
import ship
import desktop_core

VERSION = Path(__file__).with_name("VERSION").read_text(encoding="ascii").strip()
WRITE = threading.Lock()
ACTIONS = frozenset("snapshot info remotes scan bind start rename status edit submit openFolder inspect baseline".split())


def process(request):
    rid = None
    try:
        rid = request.get("id")
        action, data = request.get("action"), request.get("data", {})
        ship.require(type(rid) is int and action in ACTIONS and isinstance(data, dict),
                     "无法识别桌面请求。")
        result = desktop_core.handle(action, data)
        if action == "snapshot":
            engine = Path(os.environ.get("RELAY_ENGINE") or sys.executable)
            result.update(appVersion=VERSION, engine=str(engine.resolve()),
                          frozen=bool(getattr(sys, "frozen", False)))
        return {"id": rid, "ok": True, "result": result}
    except ship.Stop as exc:
        return {"id": rid, "ok": False, "error": str(exc)}
    except Exception as exc:
        return {"id": rid, "ok": False, "error": f"操作未完成（{type(exc).__name__}）。请重新读取结果。 "}


def send(item):
    msg = json.dumps(process(item), ensure_ascii=False, separators=(",", ":"))
    with WRITE:
        sys.stdout.buffer.write((msg + "\n").encode("utf-8", "replace"))
        sys.stdout.buffer.flush()


def serve():
    with ThreadPoolExecutor(max_workers=4) as pool:
        for raw in sys.stdin.buffer:
            try:
                item = json.loads(raw.decode("utf-8-sig"))
            except (ValueError, UnicodeError):
                item = {}
            pool.submit(send, item)


if __name__ == "__main__":
    ship.prepare_external_tools()
    if sys.argv[1:2] == ["cli"]:
        if not os.environ.get("SHIP_HOME") or not Path(os.environ["SHIP_HOME"]).is_absolute():
            raise SystemExit("Set SHIP_HOME to the desktop data folder.")
        del sys.argv[1]
        sys.stdout.reconfigure(encoding="utf-8")
        try:
            sys.exit(ship.main())
        except (ship.Stop, OSError, ValueError, KeyError, TypeError) as exc:
            ship.echo({"state":"UNKNOWN", "message":str(exc) if isinstance(exc, ship.Stop)
                       else "检查数据目录和工具配置。"})
            sys.exit(2)
    serve()

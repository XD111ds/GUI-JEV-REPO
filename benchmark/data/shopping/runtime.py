import json
from pathlib import Path

from .verifier import verify


ROOT = Path(__file__).resolve().parent


async def setup(task, desktop):
    desktop.exec(["install", "-d", "-o", "user", "-g", "user", "/opt/shop", "/opt/shop/share"], user="root")
    await desktop.write_bytes("/tmp/window_switching.py", (ROOT / "window_switching.py").read_bytes())
    desktop.exec(["python3", "/tmp/window_switching.py"])
    for src, dst in [(ROOT / "shop_server.py", "/opt/shop/shop_server.py"),
                     (ROOT / "setup_desktop.py", "/opt/shop/setup_desktop.py"),
                     (task.folder / task.setup_data["store"], "/opt/shop/task.json"),
                     (task.folder / task.setup_data["list"], "/opt/shop/share/shopping_list.html")]:
        await desktop.write_bytes(dst, src.read_bytes())
    desktop.exec(["python3", "/opt/shop/setup_desktop.py"], timeout=150)
    return {}


async def evaluate(task, desktop, state, end_reason):
    data = await desktop.read_bytes("/opt/shop/share/shop_state.json")
    store = json.loads((task.folder / task.setup_data["store"]).read_text())
    try:
        return verify({**store, **task.goals}, json.loads(data))
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        return {"score": 0, "errors": [type(exc).__name__]}

import json
import time
from pathlib import Path

from jev_desktop import Desktop

HERE = Path(__file__).resolve().parent


def initialize(builder):
    mount = builder.volume("sockets").name
    dest = "/run/jev-apps"
    relay = (HERE / "relay.py").read_bytes()
    proxy = builder.container("routes", "desktop", start=False, entrypoint=["/usr/bin/python3", "-IB", "/tmp/routes.py", "apps"],
        command=[], volumes={mount: {"bind": dest, "mode": "rw"}}, cap_drop=["ALL"], healthcheck={"test": ["NONE"]})
    builder.upload(proxy, "/tmp/routes.py", relay, uid=1000, gid=1000)
    proxy.start()
    guest = builder.container("desktop", "desktop", offline=True, cpu=2, memory="4g", cap_drop=["ALL"], shm_size="1g",
        volumes={mount: {"bind": dest, "mode": "ro"}}, extra_hosts={h: "127.0.0.1" for h in ("kanban.test", "glpi.test", "odoo.test")})
    builder.wait_health(guest)
    desktop = Desktop(guest.id)
    builder.upload(guest, "/tmp/routes.py", relay, uid=1000, gid=1000)
    guest.exec_run(["python3", "-IB", "/tmp/routes.py", "desktop"], detach=True, user="user")
    apps = builder.receipt["applications"]
    profile = "/home/user/.config/jev-business"
    desktop.exec(["mkdir", "-p", profile + "/Default"])
    roots = {k: {"children": [], "date_added": "0", "date_modified": "0", "id": str(i), "name": n, "type": "folder"}
             for i, (k, n) in enumerate((("bookmark_bar", "Bookmarks bar"), ("other", "Other bookmarks"), ("synced", "Mobile bookmarks")), 1)}
    for i, (k, title) in enumerate((("odoo", "Odoo"), ("glpi", "Service Desk"), ("planka", "Work Queue")), 4):
        roots["bookmark_bar"]["children"].append({"date_added": "0", "id": str(i), "name": title, "type": "url",
            "url": apps[k].get("initial_url", apps[k]["origin"] + "/web")})
    for name, obj in (("Bookmarks", {"roots": roots, "version": 1}), ("Preferences", {"bookmark_bar": {"show_on_all_tabs": True},
            "credentials_enable_service": False, "profile": {"password_manager_enabled": False}, "intl": {"accept_languages": "en-US,en"}})):
        builder.upload(guest, profile + "/Default/" + name, json.dumps(obj).encode(), uid=1000, gid=1000)
    guest.exec_run(["chromium", "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage", "--no-first-run",
        "--no-default-browser-check", "--no-proxy-server", "--password-store=basic", "--start-maximized",
        "--remote-debugging-address=127.0.0.1", "--remote-debugging-port=19222", "--user-data-dir="+profile, "about:blank"],
        detach=True, user="user")
    deadline = time.monotonic() + 40
    while desktop.exec(["python3", "-c", "import socket; socket.create_connection(('127.0.0.1',19222),1).close()"], check=False).returncode:
        if time.monotonic() >= deadline:
            raise TimeoutError("Browser did not start")
        time.sleep(.25)
    account = builder.private["accounts"]["blake"]
    params = {k: account[k] for k in ("email", "password")}
    params.update(board=apps["planka"]["initial_url"], planka=apps["planka"]["operator_id"], odoo=apps["odoo"]["operator_id"])
    builder.upload(guest, "/tmp/login.js", (HERE / "login.js").read_bytes(), uid=1000, gid=1000)
    desktop.exec(["/opt/jev-playwright/node", "/tmp/login.js"], data=json.dumps(params).encode(), timeout=420)
    guest.reload()
    cfg = guest.attrs["HostConfig"]
    if cfg["NetworkMode"] != "none" or cfg["Privileged"] or any((guest.ports or {}).values()):
        raise RuntimeError("Desktop is not isolated")
    active = desktop.exec(["xdotool", "getactivewindow", "getwindowname"]).stdout.decode()
    if "Work Queue" not in active:
        raise RuntimeError("The signed-in board is not the active desktop window")
    for line in desktop.exec(["cat", "/proc/net/tcp", "/proc/net/tcp6"]).stdout.decode().splitlines():
        fields = line.split()
        if len(fields) > 3 and fields[3] == "0A":
            addr = fields[1].split(":")[0]
            if not (len(addr) == 8 and bytes.fromhex(addr)[::-1][0] == 127 or addr == "00000000000000000000000001000000"):
                raise RuntimeError("Unexpected non-loopback desktop listener")
    return guest.id

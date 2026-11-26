import os
import secrets
import signal
import socket
import subprocess
import time
from pathlib import Path


RUNTIME = Path("/run/user/1000")
READY = RUNTIME / "desktop-ready"


def wait_for(predicate, name, processes, timeout=45):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if any(p.poll() is not None for p in processes):
            raise RuntimeError(f"A desktop service exited during {name}")
        if predicate():
            return
        time.sleep(0.2)
    raise RuntimeError(f"Timed out waiting for {name}")


def window_manager():
    r = subprocess.run(["wmctrl", "-m"], capture_output=True, timeout=3)
    return r.returncode == 0 and b"Name: GNOME Shell" in r.stdout


def main():
    if os.getuid() != 1000 or {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise SystemExit("Run as the image user with --network none.")
    status = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines() if ":" in line)
    if status["NoNewPrivs"].strip() != "1" or int(status["CapBnd"].strip(), 16) != 0:
        raise SystemExit("Use --cap-drop=ALL --security-opt=no-new-privileges.")
    os.umask(0o077)
    READY.unlink(missing_ok=True)
    (RUNTIME / "machine-id").write_text(secrets.token_hex(16) + "\n")
    cookie = Path(os.environ["XAUTHORITY"])
    cookie.unlink(missing_ok=True)
    cookie.touch(mode=0o600, exist_ok=False)
    subprocess.run(["xauth", "-f", str(cookie), "source", "-"],
                   input=f"add :1 MIT-MAGIC-COOKIE-1 {secrets.token_hex(16)}\n".encode(), check=True)
    processes = []

    def start(args):
        p = subprocess.Popen(args)
        processes.append(p)
        return p

    def stop(signum, frame):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        start(["Xvfb", ":1", "-screen", "0", "1920x1080x24", "-auth", str(cookie), "-nolisten", "tcp", "-noreset"])
        for name in ("system-bus", "bus"):
            address = RUNTIME / name
            address.unlink(missing_ok=True)
            start(["dbus-daemon", "--session", "--nofork", "--nopidfile", f"--address=unix:path={address}"])
            wait_for(address.is_socket, name, processes)
        start(["/usr/bin/python3", "-m", "dbusmock", "--system", "-t", "logind"])
        wait_for(lambda: subprocess.run(["xdpyinfo"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0,
                 "X11", processes)
        subprocess.run(["xdg-user-dirs-update"], check=True)
        subprocess.run(["dbus-update-activation-environment", "--all"], check=True)
        start(["pulseaudio", "--daemonize=no", "--exit-idle-time=-1", "--log-level=error"])
        for schema, key, value in [
            ("org.gnome.desktop.session", "idle-delay", "uint32 0"),
            ("org.gnome.desktop.screensaver", "lock-enabled", "false"),
            ("org.gnome.desktop.interface", "enable-animations", "false"),
            ("org.gnome.shell", "welcome-dialog-last-shown-version", "'999'"),
        ]:
            subprocess.run(["gsettings", "set", schema, key, value], check=True)
        start(["gnome-shell", "--x11", "--mode=ubuntu"])
        wait_for(window_manager, "GNOME Shell", processes)
        READY.write_text("ready\n")
        while all(p.poll() is None for p in processes):
            time.sleep(1)
        raise RuntimeError("A desktop service exited")
    finally:
        READY.unlink(missing_ok=True)
        for p in reversed(processes):
            if p.poll() is None:
                p.terminate()


if __name__ == "__main__":
    main()

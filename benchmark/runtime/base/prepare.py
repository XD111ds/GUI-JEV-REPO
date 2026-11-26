import os
import subprocess
from pathlib import Path


def main():
    if (Path(__file__).resolve() != Path("/tmp/osworld-jev-prepare.py") or
            not Path("/usr/share/osworld-jev/packages.txt").is_file() or os.getuid() != 0):
        raise RuntimeError("Expected the OSWorld-JEV build stage")
    for name in ["/etc/ssl/private/ssl-cert-snakeoil.key", "/etc/ssl/certs/ssl-cert-snakeoil.pem",
                 "/var/lib/systemd/random-seed", "/var/lib/dbus/machine-id",
                 "/var/cache/debconf/passwords.dat-old", "/etc/machine-id"]:
        Path(name).unlink(missing_ok=True)
    for path in Path("/etc/ssh").glob("ssh_host_*_key*"):
        if path.is_file() or path.is_symlink():
            path.unlink()
    for path in Path("/var/log").rglob("*"):
        if path.is_file() and not path.is_symlink():
            path.unlink()
    os.symlink("/run/user/1000/machine-id", "/etc/machine-id")
    os.symlink("/etc/machine-id", "/var/lib/dbus/machine-id")
    f = Path("/usr/share/osworld-jev/sources.tsv")
    f.write_bytes(subprocess.check_output(["dpkg-query", "-W", "-f=${source:Package}\t${source:Version}\n"]))


if __name__ == "__main__":
    main()

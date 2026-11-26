import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LOCK = json.loads((ROOT / "images.json").read_text())
BASE = "ghcr.io/xd111ds/osworld-jev-desktop@sha256:d3e479a66287c010d5156738504e91eb845ea3ee113fbb8da8a71b611eedad29"


def docker(*args):
    subprocess.run(["docker", *args], check=True)


def get(url, path, digest):
    h = hashlib.sha256()
    with urllib.request.urlopen(url, timeout=120) as response, path.open("xb") as stream:
        while block := response.read(1024 * 1024):
            h.update(block)
            stream.write(block)
    if h.hexdigest() != digest:
        raise ValueError("Source hash mismatch: " + path.name)


def pull(ref, identity=None):
    docker("pull", "--platform", "linux/amd64", ref)
    if identity:
        value = subprocess.check_output(["docker", "image", "inspect", "-f", "{{.Id}}", ref], text=True).strip()
        if value != identity:
            raise RuntimeError("Image config mismatch: " + ref)


def build():
    pull(BASE)
    pull(LOCK["php"]["ref"], LOCK["php"]["id"])
    with tempfile.TemporaryDirectory(prefix="osworld-jev-build-") as work:
        stage = Path(work) / "desktop"
        shutil.copytree(ROOT / "desktop", stage)
        get("https://storage.googleapis.com/chromium-browser-snapshots/Linux_x64/1681086/chrome-linux.zip",
            stage / "chromium.zip", "4cd65eb42af4eb7942b0af2a328af13b3808db672ad62b2d4af84e27aa17ba3b")
        get("https://files.pythonhosted.org/packages/e4/76/6d409e37e82cdd5dda3df1ab958130ae32b46e42458bd4fc93d7eb8749cb/playwright-1.56.0-py3-none-manylinux1_x86_64.whl",
            stage / "playwright.whl", "404be089b49d94bc4c1fe0dfb07664bda5ffe87789034a03bffb884489bdfb5c")
        docker("build", "--network", "none", "-t", "osworld-jev-desktop:built", str(stage))
        source = ROOT / "applications/glpi"
        stage = Path(work) / "glpi"
        stage.mkdir()
        for name in ("Dockerfile", "apache.conf", "php.ini", "common.php", "install.php", "bootstrap.php", "verify.php"):
            shutil.copy(source / name, stage / name)
        get("https://github.com/glpi-project/glpi/releases/download/10.0.28/glpi-10.0.28.tgz",
            stage / "glpi.tgz", "3e5bede7854414b14acd302f7102ab74968f0c74a89928d8329098b17fafd8e9")
        debs = stage / "debs"
        debs.mkdir()
        lines = []
        for path, sha in json.loads((source / "debs.json").read_text()):
            name = Path(path).name
            get("https://snapshot.debian.org/archive/debian/20261001T000000Z/" + urllib.parse.quote(path), debs / name, sha)
            lines.append(sha + "  " + name)
        (debs / "SHA256SUMS").write_text("\n".join(lines) + "\n")
        docker("build", "--network", "none", "-t", "osworld-jev-glpi:built", str(stage))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", action="store_true")
    args = parser.parse_args()
    for name in ("planka", "postgres", "odoo", "mariadb"):
        spec = LOCK[name]
        pull(spec["ref"], spec["id"])
    if args.build:
        build()
        print("export OSWORLD_JEV_IMAGE=osworld-jev-desktop:built OSWORLD_JEV_GLPI_IMAGE=osworld-jev-glpi:built")
    else:
        for name in ("desktop", "glpi"):
            pull(LOCK[name])


if __name__ == "__main__":
    main()

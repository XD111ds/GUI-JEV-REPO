import io
import ipaddress
import json
import os
import re
import secrets
import stat
import tarfile
import tempfile
import time
from pathlib import Path

import docker


PROJECT = Path(__file__).resolve().parents[1]
IMAGES = json.loads((PROJECT / "images.json").read_text())
ROOT = Path(tempfile.gettempdir()) / ("osworld-jev-" + str(os.getuid()))
LABEL = "org.osworld-jev.episode"


def image_id(client, name):
    spec = IMAGES[name]
    if isinstance(spec, str):
        value = os.environ.get("OSWORLD_JEV_" + ("IMAGE" if name == "desktop" else "GLPI_IMAGE"), spec)
        return client.images.get(value).id
    return client.images.get(spec["id"]).id


def owned(client, resource: dict, labels: dict):
    collection = {"container": client.containers, "volume": client.volumes, "network": client.networks}[resource["kind"]]
    try:
        found = collection.get(resource["id"])
    except docker.errors.NotFound:
        return None
    actual = found.labels if resource["kind"] == "container" else found.attrs.get("Labels", {})
    if found.name != resource["name"] or any((actual or {}).get(key) != value for key, value in labels.items()):
        raise RuntimeError("Bundle resource ownership differs from its creation receipt")
    if resource["kind"] == "volume":
        if found.attrs["CreatedAt"] != resource["created_at"]:
            raise RuntimeError("Bundle volume was replaced")
    elif found.id != resource["id"]:
        raise RuntimeError("Bundle resource ID was replaced")
    return found


class Builder:
    def __init__(self, client, receipt, private, directory):
        self.client, self.receipt, self.private, self.directory = client, receipt, private, directory
        self.network = None

    def save(self):
        with tempfile.NamedTemporaryFile(dir=self.directory, mode="w", delete=False) as f:
            json.dump([self.receipt, self.private], f)
        os.replace(f.name, self.directory / "state.json")

    def record(self, kind, resource, role):
        row = {"kind": kind, "id": resource.name if kind == "volume" else resource.id,
               "name": resource.name, "role": role, "removed": False}
        if kind == "volume":
            row["created_at"] = resource.attrs["CreatedAt"]
        self.receipt["resources"].append(row)
        self.save()

    def volume(self, role):
        obj = self.client.volumes.create(self.receipt["prefix"] + "-" + role, labels=self.receipt["labels"])
        self.record("volume", obj, role)
        return obj

    def container(self, role, image, *, cpu=1, memory="1g", aliases=None, start=True, offline=False, **kwargs):
        net = self.network.name
        endpoint = {} if offline else {"networking_config": {net: self.client.api.create_endpoint_config(aliases=aliases or [role])}}
        obj = self.client.containers.create(image_id(self.client, image), name=self.receipt["prefix"] + "-" + role,
            labels=self.receipt["labels"], mem_limit=memory, nano_cpus=int(cpu * 1e9), pids_limit=768,
            network="none" if offline else net, security_opt=["no-new-privileges"], **endpoint, **kwargs)
        self.record("container", obj, role)
        if start:
            obj.start()
        return obj

    def url(self, obj, port):
        obj.reload()
        net = obj.attrs["NetworkSettings"]["Networks"]
        if set(net) != {self.network.name} or net[self.network.name]["NetworkID"] != self.network.id or any((obj.ports or {}).values()):
            raise RuntimeError("Application is not on the private episode network")
        addr = ipaddress.IPv4Address(net[self.network.name]["IPAddress"])
        return f"http://{addr}:{port}"

    def upload(self, container, path: str, data: bytes, *, uid: int = 0, gid: int = 0, mode: int = 0o600) -> None:
        target = Path(path)
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w") as archive:
            entry = tarfile.TarInfo(target.name)
            entry.size, entry.uid, entry.gid, entry.mode = len(data), uid, gid, mode
            archive.addfile(entry, io.BytesIO(data))
        if not container.put_archive(str(target.parent), buffer.getvalue()):
            raise RuntimeError("Failed to upload an instance's private initialization file")

    def execute(self, container, argv, *, user=None):
        result = container.exec_run(argv, user=user)
        if result.exit_code:
            raise RuntimeError(f"{container.name.rsplit('-', 1)[-1]}: {argv[0]} exited {result.exit_code}")
        return result.output

    def wait_health(self, container, timeout=180):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            container.reload()
            state = container.attrs["State"]
            health = state.get("Health", {}).get("Status")
            if health == "healthy":
                return
            if not state["Running"] or health == "unhealthy":
                raise RuntimeError(f"{container.name} did not start")
            time.sleep(1)
        raise TimeoutError(f"{container.name} did not become ready")


def state_dir(bundle=None):
    ROOT.mkdir(mode=0o700, exist_ok=True)
    info = ROOT.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("Unsafe episode state directory")
    if not re.fullmatch("[0-9a-f]{24}", bundle or ""):
        raise ValueError("Invalid episode ID")
    return ROOT / bundle


def load(client, bundle):
    path = state_dir(bundle)
    receipt, private = json.loads((path / "state.json").read_text())
    if receipt["bundle_id"] != bundle or receipt["labels"] != {LABEL: bundle}:
        raise ValueError("Wrong episode owner")
    return Builder(client, receipt, private, path)


def remove(builder):
    receipt = builder.receipt
    for kind in ("container", "volume", "network"):
        for resource in reversed(receipt["resources"]):
            if resource["kind"] != kind or resource["removed"]:
                continue
            obj = owned(builder.client, resource, receipt["labels"])
            if obj is not None:
                if kind == "container":
                    obj.remove(force=True, v=True)
                else:
                    obj.remove()
            resource["removed"] = True
            builder.save()
    (builder.directory / "state.json").unlink()
    builder.directory.rmdir()


def create(client, seed, setup_date):
    from .backends import initialize_backends
    from .desktop import initialize
    from .seed import validate_seed

    validate_seed(seed)
    for name in ("desktop", "glpi", "postgres", "mariadb", "odoo", "planka"):
        image_id(client, name)
    bundle = secrets.token_hex(12)
    directory = state_dir(bundle)
    directory.mkdir(mode=0o700)
    receipt = {"bundle_id": bundle, "prefix": "jev-" + bundle, "labels": {LABEL: bundle}, "resources": [],
               "status": "creating", "business": True, "setup_date": setup_date}
    names = ("Alex", "Blake", "Casey", "Drew", "Erin", "Fran", "Gray", "Harper")
    private = {"accounts": {n.lower(): {"name": n, "username": n.lower(), "email": n.lower()+"@offline.invalid",
               "password": secrets.token_urlsafe(24)} for n in names}, "secrets": {k: secrets.token_urlsafe(32)
               for k in ("planka_database", "planka_signing", "odoo_database", "odoo_master", "glpi_database", "glpi_root")}}
    builder = Builder(client, receipt, private, directory)
    builder.save()
    try:
        net = client.networks.create(receipt["prefix"], driver="bridge", internal=True, labels=receipt["labels"])
        builder.network = net
        builder.record("network", net, "apps")
        if not net.attrs.get("Internal"):
            raise RuntimeError("Application network is not internal")
        initialize_backends(builder, seed=seed)
        receipt["desktop_container_id"] = initialize(builder)
        receipt["status"] = "ready"
        builder.save()
        return {"bundle_id": bundle, "container": receipt["desktop_container_id"]}
    except BaseException:
        remove(builder)
        raise

from __future__ import annotations

import json

from .bundle import PROJECT, owned

DATABASE = "osworld_odoo"
ORIGIN = "http://odoo.test:8069"


def initialize(builder) -> dict:
    database_volume = builder.volume("odoo-db-data")
    data_volume = builder.volume("odoo-data")
    addons_volume = builder.volume("odoo-addons")
    database = builder.container(
        "odoo-db", "postgres", cpu=0.5, memory="512m", aliases=["odoo-db"],
        environment={
            "POSTGRES_DB": DATABASE, "POSTGRES_USER": "odoo",
            "POSTGRES_PASSWORD": builder.private["secrets"]["odoo_database"],
        },
        volumes={database_volume.name: {"bind": "/var/lib/postgresql/data", "mode": "rw"}},
        healthcheck={
            "test": ["CMD", "pg_isready", "-U", "odoo", "-d", DATABASE],
            "interval": 2_000_000_000, "timeout": 2_000_000_000, "retries": 60,
        },
    )
    builder.wait_health(database, timeout=180)

    preparation = builder.container(
        "odoo-init", "odoo", cpu=1.0, memory="3g", user="root",
        entrypoint=["/bin/bash", "-lc"], command=["exec sleep infinity"],
        volumes={
            data_volume.name: {"bind": "/var/lib/odoo", "mode": "rw"},
            addons_volume.name: {"bind": "/mnt/extra-addons", "mode": "rw"},
        },
        environment={"TZ": "UTC", "ODOO_RC": "/run/cua/odoo.conf"},
    )
    uid = int(builder.execute(preparation, ["id", "-u", "odoo"]).decode().strip())
    gid = int(builder.execute(preparation, ["id", "-g", "odoo"]).decode().strip())
    builder.execute(preparation, ["mkdir", "-p", "/run/cua"])
    builder.execute(preparation, ["chown", "-R", f"{uid}:{gid}", "/var/lib/odoo", "/run/cua"])
    config = (PROJECT / "applications/odoo/odoo.conf.template").read_text()
    for placeholder, value in {
        "@DB_HOST@": "odoo-db", "@DB_USER@": "odoo",
        "@DB_PASSWORD@": builder.private["secrets"]["odoo_database"],
        "@MASTER_PASSWORD@": builder.private["secrets"]["odoo_master"],
    }.items():
        config = config.replace(placeholder, value)
    private = {
        "database": DATABASE,
        "users": {key: {"login": account["email"], "password": account["password"]} for key, account in builder.private["accounts"].items()},
    }
    builder.upload(preparation, "/run/cua/odoo.conf", config.encode(), uid=uid, gid=gid)
    builder.upload(preparation, "/run/cua/private.json", json.dumps(private).encode(), uid=uid, gid=gid)
    builder.upload(
        preparation, "/run/cua/bootstrap.py",
        (PROJECT / "applications/odoo/bootstrap.py").read_bytes(), uid=uid, gid=gid, mode=0o644,
    )
    builder.execute(preparation, [
        "odoo", "-c", "/run/cua/odoo.conf", "-d", DATABASE,
        "-i", "crm,sale_management,project,contacts,mail,stock",
        "--without-demo=all", "--stop-after-init", "--no-http", "--max-cron-threads=0",
    ], user="odoo")
    reports = {}
    for mode in ("bootstrap", "verify"):
        report_path = "/run/cua/" + mode + "-report.json"
        builder.execute(preparation, [
            "env", "CUA_ODOO_PRIVATE=/run/cua/private.json", "CUA_ODOO_REPORT=" + report_path,
            "CUA_ODOO_MODE=" + mode, "/bin/sh", "-c",
            "exec odoo shell -c /run/cua/odoo.conf -d osworld_odoo --no-http --max-cron-threads=0 < /run/cua/bootstrap.py",
        ], user="odoo")
        report = json.loads(builder.execute(preparation, ["cat", report_path], user="odoo"))
        if report["status"] != "baseline_configuration_verified":
            raise RuntimeError("Odoo initialization report did not verify the baseline")
        reports[mode] = report

    probe = (
        "import urllib.request; "
        "o=urllib.request.build_opener(urllib.request.ProxyHandler({})); "
        "r=o.open('http://127.0.0.1:8069/web/login',timeout=5); "
        "raise SystemExit(0 if r.status==200 and b'name=\"login\"' in r.read(1048576) else 1)"
    )
    service = builder.container(
        "odoo", "odoo", cpu=1.0, memory="3g", aliases=["odoo.test"], start=False,
        environment={"TZ": "UTC", "ODOO_RC": "/etc/odoo/odoo.conf"},
        volumes={
            data_volume.name: {"bind": "/var/lib/odoo", "mode": "rw"},
            addons_volume.name: {"bind": "/mnt/extra-addons", "mode": "ro"},
        },
        command=["odoo", "-c", "/etc/odoo/odoo.conf", "-d", DATABASE],
        healthcheck={
            "test": ["CMD", "python3", "-c", probe], "interval": 5_000_000_000,
            "timeout": 10_000_000_000, "retries": 60, "start_period": 30_000_000_000,
        },
    )
    builder.upload(service, "/etc/odoo/odoo.conf", config.encode(), uid=uid, gid=gid)
    service.start()
    builder.wait_health(service, timeout=300)
    resource = next(item for item in builder.receipt["resources"] if item["kind"] == "container" and item["id"] == preparation.id)
    actual = owned(builder.client, resource, builder.receipt["labels"])
    if actual is not None:
        actual.stop(timeout=15)
        actual.remove()
    if owned(builder.client, resource, builder.receipt["labels"]) is not None:
        raise RuntimeError("Odoo preparation container remains after removal")
    resource["removed"] = True
    builder.save()
    verified = reports["verify"]
    return {
        "origin": ORIGIN, "api_url": builder.url(service, 8069),
        "database": DATABASE, "container_id": service.id,
        "operator": "blake", "operator_id": verified["users"]["blake"]["id"],
        "operator_login": builder.private["accounts"]["blake"]["email"],
        "users": verified["users"], "bootstrap": reports.get("bootstrap"), "verification": verified,
        "runtime_configuration": {"service_timezone": "UTC", "user_timezone": "Asia/Hong_Kong", "max_cron_threads": 1, "only_active_cron_model": "ir.autovacuum", "database_manager_listed": False},
        "preparation_container_removed": True, "gui_controls_verified": False,
    }

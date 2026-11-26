from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

from applications.planka.bootstrap import initialize as initialize_planka


def wait_http(url: str, *, timeout: int = 180) -> None:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with opener.open(url, timeout=5) as response:
                if response.status == 200:
                    return
        except (OSError, urllib.error.URLError):
            pass
        time.sleep(2)
    raise TimeoutError("An owned application HTTP endpoint did not become available")


def planka(builder) -> dict:
    secret = builder.private["secrets"]
    accounts = builder.private["accounts"]
    database = builder.volume("planka-database")
    pg = builder.container("planka-db", "postgres", aliases=["planka-db"], environment={"POSTGRES_DB": "planka", "POSTGRES_USER": "planka", "POSTGRES_PASSWORD": secret["planka_database"]}, volumes={database.name: {"bind": "/var/lib/postgresql/data", "mode": "rw"}}, healthcheck={"test": ["CMD", "pg_isready", "-U", "planka", "-d", "planka"], "interval": 2_000_000_000, "timeout": 2_000_000_000, "retries": 90})
    builder.wait_health(pg)
    app_volumes = {}
    for role, path in (("planka-avatars", "/app/public/user-avatars"), ("planka-backgrounds", "/app/public/project-background-images"), ("planka-attachments", "/app/private/attachments")):
        volume = builder.volume(role)
        app_volumes[volume.name] = {"bind": path, "mode": "rw"}
    app = builder.container("planka", "planka", aliases=["kanban.test"], memory="1g", start=False, environment={"BASE_URL": "http://kanban.test:1337", "DATABASE_URL": "postgresql://planka:" + secret["planka_database"] + "@planka-db/planka", "SECRET_KEY": secret["planka_signing"], "DEFAULT_ADMIN_EMAIL": accounts["alex"]["email"], "DEFAULT_ADMIN_PASSWORD": accounts["alex"]["password"], "DEFAULT_ADMIN_NAME": "Alex", "DEFAULT_ADMIN_USERNAME": "alex", "ALLOW_ALL_TO_CREATE_PROJECTS": "false", "SHOW_DETAILED_AUTH_ERRORS": "false", "TZ": "UTC"}, volumes=app_volumes)
    app.start()
    base = builder.url(app, 1337)
    wait_http(base + "/")
    public, tokens = initialize_planka(base, accounts)
    builder.private["planka"] = dict(tokens, api_url=base)
    builder.save()
    return dict(public, origin="http://kanban.test:1337", api_url=base, initial_url="http://kanban.test:1337/boards/" + public["board_id"])


def glpi(builder) -> dict:
    secret = builder.private["secrets"]
    database = builder.volume("glpi-database")
    db = builder.container("glpi-db", "mariadb", aliases=["glpi-db"], memory="1g", environment={"MARIADB_DATABASE": "glpi", "MARIADB_USER": "glpi", "MARIADB_PASSWORD": secret["glpi_database"], "MARIADB_ROOT_PASSWORD": secret["glpi_root"]}, volumes={database.name: {"bind": "/var/lib/mysql", "mode": "rw"}}, healthcheck={"test": ["CMD", "healthcheck.sh", "--connect", "--innodb_initialized"], "interval": 2_000_000_000, "timeout": 5_000_000_000, "retries": 90})
    builder.wait_health(db)
    builder.execute(db, ["sh", "-c", 'MYSQL_PWD="$MARIADB_ROOT_PASSWORD" mariadb -uroot -e "GRANT SELECT ON mysql.time_zone_name TO \'glpi\'@\'%\';"'])
    volumes = {}
    for role, path in (("glpi-config", "/var/www/glpi/config"), ("glpi-files", "/var/www/glpi/files")):
        volume = builder.volume(role)
        volumes[volume.name] = {"bind": path, "mode": "rw"}
    app = builder.container("glpi", "glpi", aliases=["glpi.test"], memory="1g", start=False, volumes=volumes)
    app.start()
    builder.execute(app, ["mkdir", "-p", "/run/custom-osworld"])
    private = {"db": {"host": "glpi-db", "port": 3306, "name": "glpi", "user": "glpi", "password": secret["glpi_database"]}, "origin": "http://glpi.test", "users": {name: {"password": value["password"]} for name, value in builder.private["accounts"].items()}}
    builder.upload(app, "/run/custom-osworld/private.json", json.dumps(private).encode(), uid=33, gid=33)
    reports = {}
    for phase in ("install", "bootstrap", "verify"):
        command = ["php", "/opt/custom-glpi/" + phase + ".php", "--output", "/tmp/glpi-" + phase + ".json"]
        if phase != "verify":
            command.extend(["--private", "/run/custom-osworld/private.json"])
        builder.execute(app, command, user="www-data")
        reports[phase] = json.loads(builder.execute(app, ["cat", "/tmp/glpi-" + phase + ".json"], user="www-data"))
    base = builder.url(app, 80)
    wait_http(base + "/index.php")
    builder.private["glpi"] = {"api_url": base}
    builder.save()
    return {"origin": "http://glpi.test", "api_url": base, "initial_url": "http://glpi.test/front/central.php", "reports": reports}


def initialize_backends(builder, *, seed: dict | None) -> None:
    from .odoo_backend import initialize as initialize_odoo

    builder.receipt["applications"] = {}
    for name, initialize in (("planka", planka), ("odoo", initialize_odoo), ("glpi", glpi)):
        builder.receipt["applications"][name] = initialize(builder)
        builder.save()
    if seed is not None:
        from .seed import apply_seed
        builder.receipt["task_seed"] = apply_seed(builder, seed)
        builder.save()

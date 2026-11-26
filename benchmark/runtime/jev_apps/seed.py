from __future__ import annotations

import hashlib
import json
import xmlrpc.client
from datetime import datetime
from pathlib import Path

import jsonschema

from applications.planka.bootstrap import api
from .bundle import PROJECT, owned

ODOO_MODELS = {
    "res.partner", "crm.lead", "project.project", "project.task",
    "product.template", "product.product", "sale.order", "sale.order.line", "stock.quant",
}
class SeedError(ValueError):
    pass


def validate_seed(seed: dict, *, directory: Path = PROJECT) -> dict:
    schema = json.loads((PROJECT / "seed.schema.json").read_text())
    try:
        jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker()).validate(seed)
    except jsonschema.ValidationError as error:
        path = "/".join(str(part) for part in error.absolute_path) or "root"
        raise SeedError("Invalid task seed at " + path + ": " + error.validator) from None
    objects: dict[str, set[str]] = {}
    for app, data in seed["applications"].items():
        entries = data.get("cards", []) if app == "planka" else data.get("records", []) if app == "odoo" else data.get("tickets", []) + data.get("validations", [])
        keys = [entry["key"] for entry in entries]
        if len(keys) != len(set(keys)):
            raise SeedError("Duplicate logical object key in " + app)
        objects[app] = set(keys)
        if app == "glpi":
            tickets = {entry["key"] for entry in data.get("tickets", [])}
            for validation in data.get("validations", []):
                if validation["ticket"] not in tickets:
                    raise SeedError("GLPI approval references an undeclared ticket")
        if app == "odoo":
            seen: set[str] = set()
            for record in entries:
                if record["model"] not in ODOO_MODELS:
                    raise SeedError("Unsupported Odoo task model")
                for value in record["values"].values():
                    for reference in value if isinstance(value, list) else [value]:
                        if isinstance(reference, dict) and "ref" in reference and reference["ref"] not in seen:
                            raise SeedError("Odoo references must name an earlier declared object")
                seen.add(record["key"])
    for predicate in seed["initial"] + seed["goals"]:
        if predicate["app"] not in objects or predicate["ref"] not in objects[predicate["app"]]:
            raise SeedError("Predicate references an undeclared application/object")
        value = predicate["value"]
        if predicate["app"] != "odoo" and (isinstance(value, dict) or isinstance(value, list) and any(isinstance(v, dict) for v in value)):
            raise SeedError("Planka/GLPI predicates use logical names or scalar values")
        if predicate["op"] in {"contains", "not_contains"} and isinstance(value, list):
            raise SeedError("Contains predicates take one declared value")
    if seed.get("mail"):
        raise SeedError("Only the bundled, offline business seeds are supported")
    return seed


class _Odoo:
    def __init__(self, builder):
        self.app = builder.receipt["applications"]["odoo"]
        self.accounts = builder.private["accounts"]
        self.database = self.app["database"]
        base = self.app["api_url"]
        self.common = xmlrpc.client.ServerProxy(base + "/xmlrpc/2/common", allow_none=True)
        self.models = xmlrpc.client.ServerProxy(base + "/xmlrpc/2/object", allow_none=True)
        self.uids = {}
        try:
            for role in ("alex", "blake"):
                account = self.accounts[role]
                uid = self.common.authenticate(self.database, account["email"], account["password"], {})
                if uid != self.app["users"][role]["id"]:
                    raise SeedError("Odoo task initializer has the wrong user identity")
                self.uids[role] = uid
        except SeedError:
            raise
        except Exception:
            raise SeedError("Odoo task initialization authentication failed") from None

    def call(self, model, method, args, *, role="alex", kwargs=None):
        try:
            return self.models.execute_kw(self.database, self.uids[role], self.accounts[role]["password"], model, method, args, kwargs or {})
        except Exception:
            raise SeedError("Odoo task operation failed: " + model + "." + method) from None

    def reference(self, value, objects, *, relation=None):
        if not isinstance(value, dict):
            return value
        if "user" in value:
            if relation not in {None, "res.users", "res.partner"}:
                raise SeedError("Odoo user reference has the wrong field relation")
            user = self.app["users"][value["user"]]
            return user["partner_id" if relation == "res.partner" else "id"]
        if "ref" in value:
            record = objects[value["ref"]]
            if relation is not None and record["model"] != relation:
                raise SeedError("Odoo object reference has the wrong field relation")
            return record["id"]
        module, name = value["xmlid"].split(".", 1)
        if module not in {"cua_osworld", "crm", "stock", "uom", "base"}:
            raise SeedError("Odoo external ID is outside the public baseline namespaces")
        rows = self.call("ir.model.data", "search_read", [[("module", "=", module), ("name", "=", name)]], kwargs={"fields": ["model", "res_id"], "limit": 2})
        if len(rows) != 1 or (relation is not None and rows[0]["model"] != relation):
            raise SeedError("Odoo external ID does not identify the requested baseline relation")
        return rows[0]["res_id"]

    def create(self, data):
        objects = {}
        for item in data.get("records", []):
            model = item["model"]
            fields = self.call(model, "fields_get", [], kwargs={"attributes": ["type", "relation", "readonly"]})
            values = {}
            for field, value in item["values"].items():
                if field not in fields or field in {"id", "create_uid", "create_date", "write_uid", "write_date"} or field.startswith("message_"):
                    raise SeedError("Unsupported Odoo task field: " + model + "." + field)
                info = fields[field]
                if info["type"] in {"many2many", "one2many"}:
                    if not isinstance(value, list) or any(not isinstance(v, dict) for v in value):
                        raise SeedError("Odoo collection fields require declared logical references")
                    values[field] = [[6, 0, [self.reference(v, objects, relation=info["relation"]) for v in value]]]
                elif info["type"] == "many2one":
                    if value is not False and value is not None and not isinstance(value, dict):
                        raise SeedError("Odoo relation fields require a declared logical reference")
                    values[field] = self.reference(value, objects, relation=info["relation"]) or False
                else:
                    if isinstance(value, (dict, list)):
                        raise SeedError("Odoo scalar field received a relational value")
                    values[field] = False if value is None else value
            context = {"tracking_disable": True, "mail_create_nolog": True, "mail_create_nosubscribe": True}
            if model == "stock.quant":
                if set(values) - {"product_id", "location_id", "inventory_quantity"} or not {"product_id", "location_id", "inventory_quantity"} <= set(values):
                    raise SeedError("Stock quantities require product, location and native inventory quantity")
                context["inventory_mode"] = True
            created = self.call(model, "create", [values], kwargs={"context": context})
            if model == "stock.quant":
                if "inventory_quantity_auto_apply" not in fields:
                    raise SeedError("Odoo lacks its native inventory auto-apply field")
                self.call(model, "write", [[created], {"inventory_quantity_auto_apply": values["inventory_quantity"]}], kwargs={"context": context})
            self.call(model, "check_access_rights", ["read"], role="blake")
            actual = self.call(model, "read", [[created]], role="blake", kwargs={"fields": ["id"]})
            if len(actual) != 1 or actual[0]["id"] != created:
                raise SeedError("Odoo task operator cannot read the initialized record")
            objects[item["key"]] = {"id": created, "model": model}
        if data.get("rules"):
            channel = self.app["verification"]["rules_channel"]["id"]
            self.call("discuss.channel", "read", [[channel]], role="blake", kwargs={"fields": ["id"]})
            self.call("discuss.channel", "message_post", [[channel]], kwargs={"body": data["rules"], "message_type": "comment", "subtype_xmlid": "mail.mt_comment"})
        return objects


def _planka_create(builder, data):
    app = builder.receipt["applications"]["planka"]
    token = builder.private["planka"]["admin_token"]
    base = app["api_url"]
    objects = {}
    for index, item in enumerate(data.get("cards", []), 1):
        if item["list"] not in app["lists"] or any(name not in app["labels"] for name in item.get("labels", [])):
            raise SeedError("Planka task references a missing public list/label")
        values = {"name": item["name"], "position": index * 65535}
        if "description" in item:
            values["description"] = item["description"]
        if "due_date" in item:
            values["dueDate"] = item["due_date"]
        created = api(base, "POST", "/api/lists/" + app["lists"][item["list"]] + "/cards", values, token)["item"]
        card_id = created["id"]
        for user in item.get("members", []):
            api(base, "POST", "/api/cards/" + card_id + "/memberships", {"userId": app["users"][user]["id"]}, token)
        for label in item.get("labels", []):
            api(base, "POST", "/api/cards/" + card_id + "/labels", {"labelId": app["labels"][label]}, token)
        objects[item["key"]] = {"id": card_id, "url": app["origin"] + "/cards/" + card_id}
    return objects


def _glpi_command(builder, mode, payload):
    resource = next(r for r in builder.receipt["resources"] if r["role"] == "glpi" and r["kind"] == "container")
    container = owned(builder.client, resource, builder.receipt["labels"])
    if container is None:
        raise SeedError("Owned GLPI component is missing")
    builder.upload(container, "/run/custom-osworld/task_seed.php", (PROJECT / "applications/glpi/task_seed.php").read_bytes(), uid=33, gid=33, mode=0o600)
    payload = dict(payload, users=builder.receipt["applications"]["glpi"]["reports"]["verify"]["users"])
    builder.upload(container, "/run/custom-osworld/task-seed-input.json", json.dumps(payload).encode(), uid=33, gid=33)
    builder.upload(container, "/run/custom-osworld/task-seed-output.json", b"{}\n", uid=33, gid=33)
    builder.execute(container, ["php", "/run/custom-osworld/task_seed.php", "--mode", mode, "--input", "/run/custom-osworld/task-seed-input.json", "--output", "/run/custom-osworld/task-seed-output.json"], user="www-data")
    return json.loads(builder.execute(container, ["cat", "/run/custom-osworld/task-seed-output.json"], user="www-data"))


def _predicate(builder, predicate, objects, odoo):
    app_name, key, field = predicate["app"], predicate["ref"], predicate["field"]
    record = objects[app_name][key]
    expected = predicate["value"]
    if app_name == "planka":
        app = builder.receipt["applications"]["planka"]
        data = api(app["api_url"], "GET", "/api/cards/" + record["id"], token=builder.private["planka"]["operator_token"])
        card, included = data["item"], data["included"]
        user_keys = {user["id"]: name for name, user in app["users"].items()}
        label_keys = {value: name for name, value in app["labels"].items()}
        values = {
            "name": card["name"], "list": next(name for name, value in app["lists"].items() if value == card["listId"]),
            "members": [user_keys[value["userId"]] for value in included.get("cardMemberships", []) if value["cardId"] == record["id"]],
            "labels": [label_keys[value["labelId"]] for value in included.get("cardLabels", []) if value["cardId"] == record["id"]],
            "due_date": card.get("dueDate"),
        }
        if field not in values:
            raise SeedError("Unsupported Planka predicate field")
        actual = values[field]
        if field == "due_date" and actual is not None and expected is not None:
            try:
                if not isinstance(expected, str):
                    raise TypeError
                actual = datetime.fromisoformat(actual.replace("Z", "+00:00"))
                expected = datetime.fromisoformat(expected.replace("Z", "+00:00"))
            except (TypeError, ValueError):
                raise SeedError("Planka due-date predicates require an ISO date-time") from None
    elif app_name == "odoo":
        fields = odoo.call(record["model"], "fields_get", [], kwargs={"attributes": ["type", "relation"]})
        if field not in fields:
            raise SeedError("Unknown Odoo predicate field")
        info = fields[field]
        row = odoo.call(record["model"], "read", [[record["id"]]], role="blake", kwargs={"fields": [field]})[0]
        actual = row[field]
        if info["type"] == "many2one":
            actual = actual[0] if actual else False
            if expected not in (None, False) and not isinstance(expected, dict):
                raise SeedError("Odoo relation predicates require a stable logical reference")
            if expected is None:
                expected = False
        if info["type"] in {"many2many", "one2many"} and isinstance(expected, list) and any(not isinstance(v, dict) for v in expected):
            raise SeedError("Odoo collection predicates require stable logical references")
        if isinstance(expected, dict):
            expected = odoo.reference(expected, objects["odoo"], relation=info.get("relation"))
        elif isinstance(expected, list):
            expected = [odoo.reference(v, objects["odoo"], relation=info.get("relation")) for v in expected]
    else:
        state = _glpi_command(builder, "read", {"purpose": builder.receipt["task_seed_purpose"], "objects": objects["glpi"]})["states"][key]
        if field not in state:
            raise SeedError("Unsupported GLPI predicate field")
        actual = state[field]
    operation = predicate["op"]
    if operation in {"eq", "ne"}:
        equal = sorted(actual) == sorted(expected) if isinstance(actual, list) and isinstance(expected, list) else actual == expected
        return equal if operation == "eq" else not equal
    if not isinstance(actual, (list, str)):
        raise SeedError("Predicate contains requires a list/string field")
    contained = expected in actual
    return contained if operation == "contains" else not contained


def apply_seed(builder, seed: dict) -> dict:
    validate_seed(seed)
    if not builder.receipt["business"]:
        raise SeedError("Business task data requires a business-enabled bundle")
    builder.receipt["task_seed_purpose"] = seed["purpose"]
    objects = {}
    odoo = None
    for app, data in seed["applications"].items():
        if app == "planka":
            objects[app] = _planka_create(builder, data)
        elif app == "odoo":
            odoo = _Odoo(builder)
            objects[app] = odoo.create(data)
        else:
            objects[app] = _glpi_command(builder, "apply", dict(data, purpose=seed["purpose"]))["objects"]
    for index, predicate in enumerate(seed["initial"]):
        if not _predicate(builder, predicate, objects, odoo):
            raise SeedError("Task initial predicate failed at index " + str(index))
    initial_goal_checks = [_predicate(builder, predicate, objects, odoo) for predicate in seed["goals"]]
    if all(initial_goal_checks):
        raise SeedError("The complete task goal is already satisfied in its initial state")
    mail = seed.get("mail")
    return {
        "purpose": seed["purpose"], "operator": seed["operator"], "objects": objects,
        "seed_sha256": hashlib.sha256(json.dumps(seed, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
        "initial_predicate_count": len(seed["initial"]), "goal_predicate_count": len(seed["goals"]),
        "initial_predicates_verified": True, "goal_initially_satisfied": False,
        "mail": None if mail is None else {"path": mail["path"], "sha256": mail["sha256"]},
        "business_writes_phase": "initialization", "gui_actions_performed": False,
    }


def check_goals(builder, seed: dict, predicate_fn=_predicate) -> dict:
    report = builder.receipt.get("task_seed")
    identity = hashlib.sha256(json.dumps(seed, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    if report is None or report["purpose"] != seed["purpose"] or report["seed_sha256"] != identity:
        raise SeedError("The bundle has no matching initialized task-seed receipt")
    odoo = _Odoo(builder) if any(p["app"] == "odoo" for p in seed["goals"]) else None
    checks = []
    for index, predicate in enumerate(seed["goals"]):
        checks.append({"index": index, "app": predicate["app"], "ref": predicate["ref"], "field": predicate["field"], "passed": predicate_fn(builder, predicate, report["objects"], odoo)})
    return {"satisfied": all(check["passed"] for check in checks), "checks": checks, "read_only": True}


def evaluate_seed(builder, seed: dict) -> float:
    return float(check_goals(builder, seed)["satisfied"])

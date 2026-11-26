from __future__ import annotations

import hashlib
import json
import os
import stat
import traceback
from datetime import datetime, timezone
from pathlib import Path

from odoo import Command, release
from odoo.tools import config

NAMES = ("Alex", "Blake", "Casey", "Drew", "Erin", "Fran", "Gray", "Harper")
MODULES = ("crm", "sale_management", "project", "contacts", "mail", "stock")
GROUPS = (
    "base.group_user",
    "base.group_partner_manager",
    "sales_team.group_sale_salesman_all_leads",
    "project.group_project_user",
    "stock.group_stock_user",
)
BUSINESS_MODELS = ("crm.lead", "sale.order", "project.project", "project.task", "stock.picking")
PREFIX = "cua_osworld"


class BaselineError(RuntimeError):
    pass


def baseline_record(xmlid: str, model: str, values: dict):
    record = env.ref(PREFIX + "." + xmlid, raise_if_not_found=False)
    if record:
        record.write(values)
    else:
        record = env[model].with_context(
            mail_create_nolog=True, mail_create_nosubscribe=True, tracking_disable=True
        ).create(values)
        env["ir.model.data"].create({
            "module": PREFIX, "name": xmlid, "model": model,
            "res_id": record.id, "noupdate": True,
        })
    return record


def bootstrap(private: dict) -> None:
    if any(env[model].search_count([]) for model in BUSINESS_MODELS):
        raise BaselineError("Task-specific business data exists; bootstrap refused")
    company = env["res.company"].search([])
    company.ensure_one()
    company.write({"name": "CUA Evaluation"})
    company.partner_id.write({"lang": "en_US", "tz": "Asia/Hong_Kong"})
    groups = [env.ref(xmlid).id for xmlid in GROUPS]
    users = env["res.users"].with_context(
        no_reset_password=True, mail_create_nolog=True,
        mail_create_nosubscribe=True, tracking_disable=True,
    )
    assigned = users.browse()
    for name in NAMES:
        key = name.lower()
        credentials = private["users"][key]
        values = {
            "name": name, "login": credentials["login"], "email": credentials["login"],
            "password": credentials["password"], "lang": "en_US", "tz": "Asia/Hong_Kong",
            "active": True, "company_id": company.id,
            "company_ids": [Command.set(company.ids)], "notification_type": "inbox",
        }
        if "odoobot_state" in users._fields:
            values["odoobot_state"] = "disabled"
        if key == "alex":
            user = env.ref("base.user_admin")
            user.with_context(no_reset_password=True, tracking_disable=True).write(
                values | {"groups_id": [Command.link(group) for group in groups]}
            )
            if not env.ref(PREFIX + ".user_alex", raise_if_not_found=False):
                env["ir.model.data"].create({
                    "module": PREFIX, "name": "user_alex", "model": "res.users",
                    "res_id": user.id, "noupdate": True,
                })
        else:
            user = env.ref(PREFIX + ".user_" + key, raise_if_not_found=False)
            values["groups_id"] = [Command.set(groups)]
            if user:
                user.with_context(no_reset_password=True, tracking_disable=True).write(values)
            else:
                user = users.create(values)
                env["ir.model.data"].create({
                    "module": PREFIX, "name": "user_" + key, "model": "res.users",
                    "res_id": user.id, "noupdate": True,
                })
        assigned |= user
    users.search([("share", "=", False), ("id", "not in", assigned.ids)]).write({"active": False})
    assigned.write({"groups_id": [Command.unlink(env.ref("base.group_multi_company").id)]})
    admin = env.ref(PREFIX + ".user_alex")
    parameters = env["ir.config_parameter"].sudo()
    for key, value in {
        "web.base.url": "http://odoo.test:8069", "web.base.url.freeze": "True",
        "crm.lead.auto.assignment": False, "mail.catchall.domain": "trial.test",
        "auth_signup.allow_uninvited": False, "auth_signup.reset_password": False,
    }.items():
        parameters.set_param(key, value)

    team = baseline_record("sales_team", "crm.team", {
        "name": "Evaluation Sales", "company_id": company.id, "user_id": admin.id,
        "member_ids": [Command.set(assigned.ids)], "assignment_optout": True,
        "use_leads": True, "use_opportunities": True, "alias_name": False,
    })
    env["crm.team"].search([("id", "!=", team.id)]).write({"active": False})
    for index, name in enumerate(("New", "Qualified", "Proposition", "Won"), 1):
        stage = env.ref("crm.stage_lead" + str(index))
        stage.write({"name": name, "sequence": index * 10, "team_id": False, "is_won": index == 4})
    for key, name in (("price", "Price"), ("timing", "Timing"), ("qualification", "Not Qualified")):
        baseline_record("lost_reason_" + key, "crm.lost.reason", {"name": name, "active": True})
    for index, name in enumerate(("New", "In Progress", "Review", "Done"), 1):
        baseline_record("task_stage_" + str(index), "project.task.type", {
            "name": name, "sequence": index * 10, "user_id": False,
            "project_ids": [Command.clear()], "fold": index == 4,
            "mail_template_id": False, "rating_template_id": False, "auto_validation_state": False,
        })
    baseline_record("product_category", "product.category", {"name": "Evaluation Products"})
    channel = env.ref(PREFIX + ".rules_channel", raise_if_not_found=False)
    channel_values = {
        "name": "Task Rules", "channel_type": "channel",
        "group_public_id": env.ref("base.group_user").id,
        "channel_partner_ids": [Command.link(partner.id) for partner in assigned.partner_id],
        "description": "Task-specific rules are supplied by each task seed.",
    }
    if channel:
        channel.with_user(admin).write(channel_values)
    else:
        channel = env["discuss.channel"].with_user(admin).create(channel_values)
        env["ir.model.data"].create({
            "module": PREFIX, "name": "rules_channel", "model": "discuss.channel",
            "res_id": channel.id, "noupdate": True,
        })
    env["digest.digest"].search([]).action_deactivate()
    env["ir.mail_server"].search([]).write({"active": False})
    for cron in env["ir.cron"].with_context(active_test=False).search([]):
        cron.active = cron.model_id.model == "ir.autovacuum"


def verify(private: dict) -> dict:
    installed = env["ir.module.module"].search([("state", "=", "installed")])
    if not set(MODULES) <= set(installed.mapped("name")):
        raise BaselineError("Required modules are not installed")
    if installed.filtered("demo"):
        raise BaselineError("Installed module reports demo data")
    if set(installed.mapped("name")) & {"web_enterprise", "helpdesk", "approvals"}:
        raise BaselineError("An excluded module is installed")
    company = env["res.company"].search([])
    company.ensure_one()
    users = {name.lower(): env.ref(PREFIX + ".user_" + name.lower()) for name in NAMES}
    active_users = env["res.users"].search([("share", "=", False)])
    if set(active_users.ids) != {user.id for user in users.values()}:
        raise BaselineError("Active internal user inventory is not exactly the eight baseline users")
    for key, user in users.items():
        if user.login != private["users"][key]["login"] or user.lang != "en_US" or user.tz != "Asia/Hong_Kong":
            raise BaselineError("Baseline user identity, language or timezone differs")
        if user.company_ids != company or user.company_id != company:
            raise BaselineError("Baseline user has a different company scope")
    operator = users["blake"]
    if operator.has_group("base.group_system") or operator.has_group("base.group_erp_manager"):
        raise BaselineError("Blake unexpectedly has administrative permissions")
    if not all(operator.has_group(xmlid) for xmlid in GROUPS):
        raise BaselineError("Blake lacks a required business access group")
    visible_users = env["res.users"].with_user(operator).search([("share", "=", False)])
    if set(visible_users.ids) != set(active_users.ids):
        raise BaselineError("Operator cannot see exactly eight internal users")
    crons = env["ir.cron"].with_context(active_test=False).search([])
    if any(cron.active and cron.model_id.model != "ir.autovacuum" for cron in crons):
        raise BaselineError("A business cron remains active")
    if env["ir.config_parameter"].sudo().get_param("crm.lead.auto.assignment", False):
        raise BaselineError("Automatic CRM assignment remains enabled")
    if env["digest.digest"].search_count([("state", "=", "activated")]):
        raise BaselineError("An automatic digest remains activated")
    channel = env.ref(PREFIX + ".rules_channel")
    if set(channel.channel_partner_ids.ids) != {user.partner_id.id for user in users.values()}:
        raise BaselineError("Rule channel does not contain exactly the eight baseline partners")
    channel.with_user(operator).check_access_rights("read")
    channel.with_user(operator).check_access_rule("read")
    if config["db_name"] != "osworld_odoo" or config["dbfilter"] != "^osworld_odoo$" or config["list_db"]:
        raise BaselineError("Database name/filter/management configuration differs")
    state_fields = {
        "res.partner": ["id", "name", "active", "email", "phone", "mobile", "street", "city", "comment", "parent_id", "is_company", "company_id", "customer_rank", "supplier_rank"],
        "product.template": ["id", "name", "active", "type", "list_price", "default_code", "categ_id", "uom_id", "uom_po_id", "sale_ok", "purchase_ok", "description_sale", "description_purchase"],
        "product.product": ["id", "product_tmpl_id", "active", "default_code"],
        "stock.quant": ["id", "product_id", "location_id", "quantity", "reserved_quantity", "inventory_quantity"],
        "stock.move": ["id", "state", "product_id", "product_uom_qty", "location_id", "location_dest_id"],
        "sale.order.line": ["id", "order_id", "product_id", "product_uom_qty", "price_unit"],
        "mail.message": ["id", "body", "author_id", "message_type", "subtype_id", "model", "res_id"],
    }
    state_fingerprints = {}
    for model, fields in state_fields.items():
        domain = [("model", "=", "discuss.channel"), ("res_id", "=", channel.id)] if model == "mail.message" else []
        rows = env[model].sudo().with_context(active_test=False).search_read(domain, fields, order="id")
        digest = hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
        state_fingerprints[model] = {"fields": fields, "domain": domain, "count": len(rows), "sha256": digest}
    return {
        "status": "baseline_configuration_verified", "database": env.cr.dbname,
        "odoo_version": release.version, "company": {"id": company.id, "name": company.name},
        "operator": "blake", "users": {key: {"id": user.id, "partner_id": user.partner_id.id, "name": user.name, "login": user.login, "lang": user.lang, "tz": user.tz} for key, user in users.items()},
        "modules": [{"name": module.name, "version": module.installed_version, "demo": module.demo} for module in installed],
        "explicit_modules": list(MODULES), "business_counts": {model: env[model].search_count([]) for model in BUSINESS_MODELS},
        "public_state_fingerprints": state_fingerprints,
        "sales_team": {"id": env.ref(PREFIX + ".sales_team").id, "user_ids": env.ref(PREFIX + ".sales_team").member_ids.ids},
        "project_stage_ids": [env.ref(PREFIX + ".task_stage_" + str(index)).id for index in range(1, 5)],
        "rules_channel": {"id": channel.id, "member_count": len(channel.channel_partner_ids), "task_rule_text_provided": False},
        "cron_inventory": [{"id": cron.id, "name": cron.name, "model": cron.model_id.model, "active": cron.active} for cron in crons],
        "shell_configuration": {"db_name": config["db_name"], "dbfilter": config["dbfilter"], "list_db": config["list_db"], "max_cron_threads": config["max_cron_threads"]},
        "intrinsic_behavior_retained": ["ORM computed/related fields", "module constraints", "normal save-triggered business transitions", "ir.autovacuum maintenance cron when the service scheduler is enabled"],
        "not_yet_verified": ["browser login/profile restore", "mouse-only many2one first/last user", "date controls", "task-specific rule message reading", "business task evaluator", "full instance reset and concurrency"],
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }


phase = "read_private_input"
try:
    private_path = Path(os.environ["CUA_ODOO_PRIVATE"])
    if stat.S_IMODE(private_path.stat().st_mode) & 0o077:
        raise BaselineError("Private input must be mode 0600 or stricter")
    private = json.loads(private_path.read_text())
    if private["database"] != "osworld_odoo" or env.cr.dbname != private["database"]:
        raise BaselineError("Wrong database for the baseline operation")
    if set(private["users"]) != {name.lower() for name in NAMES}:
        raise BaselineError("Private input must contain exactly eight baseline users")
    mode = os.environ["CUA_ODOO_MODE"]
    if mode not in {"bootstrap", "verify"}:
        raise BaselineError("Unknown baseline operation")
    phase = mode
    if mode == "bootstrap":
        bootstrap(private)
    phase = "verify"
    result = verify(private)
    if mode == "bootstrap":
        env.cr.commit()
    output = Path(os.environ["CUA_ODOO_REPORT"])
    with os.fdopen(os.open(output, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644), "w") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    print(json.dumps({"status": result["status"], "database": result["database"], "operator": result["operator"], "users": len(result["users"]), "report": str(output)}))
except Exception as error:
    env.cr.rollback()
    reason = str(error)
    for credentials in locals().get("private", {}).get("users", {}).values():
        reason = reason.replace(credentials["password"], "[redacted]")
    frames = [{"file": Path(frame.filename).name, "line": frame.lineno, "function": frame.name}
              for frame in traceback.extract_tb(error.__traceback__)[-12:]]
    print(json.dumps({"status": "failed", "phase": phase, "error_type": type(error).__name__,
                      "reason": reason if isinstance(error, (BaselineError, TypeError)) else None,
                      "frames": frames}))
    raise SystemExit(1) from None

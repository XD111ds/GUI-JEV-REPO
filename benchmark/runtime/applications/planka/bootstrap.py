from __future__ import annotations

import argparse
import json
import urllib.error
import urllib.request
from pathlib import Path

NAMES = ("Alex", "Blake", "Casey", "Drew", "Erin", "Fran", "Gray", "Harper")


def api(base: str, method: str, path: str, data: dict | None = None, token: str | None = None) -> dict:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    body = None
    if data is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(data).encode()
    request = urllib.request.Request(base + path, data=body, headers=headers, method=method)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"Planka API failed with status {error.code}") from None
    except (OSError, ValueError):
        raise RuntimeError("Planka API connection or response failed") from None


def initialize(base: str, accounts: dict) -> tuple[dict, dict]:
    admin = accounts["alex"]
    admin_token = api(base, "POST", "/api/access-tokens", {"emailOrUsername": admin["email"], "password": admin["password"], "withHttpOnlyToken": False})["item"]
    existing = api(base, "GET", "/api/users", token=admin_token)["items"]
    if len(existing) != 1 or existing[0]["email"] != admin["email"]:
        raise RuntimeError("Planka baseline must initialize a new database containing only its bootstrap administrator")
    users = {"alex": {"id": existing[0]["id"], "name": "Alex"}}
    api(base, "PATCH", "/api/users/" + users["alex"]["id"], {"language": "en-US"}, admin_token)
    for name in NAMES[1:]:
        account = accounts[name.lower()]
        item = api(base, "POST", "/api/users", {key: account[key] for key in ("email", "password", "name", "username")} | {"language": "en-US"}, admin_token)["item"]
        users[name.lower()] = {"id": item["id"], "name": name}
    project = api(base, "POST", "/api/projects", {"name": "Operations"}, admin_token)["item"]
    board = api(base, "POST", "/api/projects/" + project["id"] + "/boards", {"name": "Work Queue", "position": 65535}, admin_token)["item"]
    for name in NAMES[1:]:
        api(base, "POST", "/api/boards/" + board["id"] + "/memberships", {"userId": users[name.lower()]["id"], "role": "editor", "canComment": None}, admin_token)
    lists = {}
    for index, name in enumerate(("Inbox", "Ready", "In Progress", "Done"), 1):
        item = api(base, "POST", "/api/boards/" + board["id"] + "/lists", {"name": name, "position": index * 65535}, admin_token)["item"]
        lists[name] = item["id"]
    labels = {}
    for index, (name, color) in enumerate((("Priority", "berry-red"), ("Review", "morning-sky"), ("Approved", "coral-green")), 1):
        item = api(base, "POST", "/api/boards/" + board["id"] + "/labels", {"name": name, "color": color, "position": index * 65535}, admin_token)["item"]
        labels[name] = item["id"]
    operator = accounts["blake"]
    operator_token = api(base, "POST", "/api/access-tokens", {"emailOrUsername": operator["email"], "password": operator["password"], "withHttpOnlyToken": False})["item"]
    actual = api(base, "GET", "/api/boards/" + board["id"], token=operator_token)
    if len(actual["included"]["boardMemberships"]) != 8 or actual["included"]["cards"]:
        raise RuntimeError("Planka public baseline must have eight members and no task cards")
    public = {"version": "1.26.3", "project_id": project["id"], "board_id": board["id"], "operator_id": users["blake"]["id"], "users": users, "lists": lists, "labels": labels, "initial_task_card_count": 0, "service_timezone": "UTC", "selectable_users": 8, "business_automation": "No task automation configured; native activity/audit updates remain enabled"}
    return public, {"admin_token": admin_token, "operator_token": operator_token}

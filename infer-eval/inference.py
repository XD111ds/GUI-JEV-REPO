import argparse
import base64
import http.client
import json
import math
from collections import deque
from pathlib import Path
from urllib.parse import urlsplit


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def post(endpoint, route, payload, timeout):
    url = urlsplit(endpoint)
    if url.scheme not in {"http", "https"} or not url.hostname or url.username is not None or url.query or url.fragment:
        raise ValueError("Invalid service URL")
    if not math.isfinite(timeout) or timeout <= 0:
        raise TimeoutError("Request deadline exceeded")
    transport = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
    connection = transport(url.hostname, url.port, timeout=timeout)
    try:
        connection.request("POST", url.path.rstrip("/") + route, compact(payload).encode(),
                           {"Content-Type": "application/json", "Connection": "close"})
        response = connection.getresponse()
        if not 200 <= response.status < 300:
            raise RuntimeError(f"{route}: HTTP {response.status}")
        return json.load(response)
    finally:
        connection.close()


class History:
    def __init__(self):
        self.recent = deque()
        self.earlier = []

    def payload(self, instruction, screen):
        if not isinstance(instruction, str) or not instruction.strip():
            raise ValueError("Missing task instruction")
        return {
            "task": instruction,
            "previous_actions": "".join(self.earlier) or "\nNone",
            "history": [event for _, event in self.recent],
            "images": [image for image, _ in self.recent] + [screen],
        }

    def record(self, screen, calls):
        if len(self.recent) == 4:
            _, event = self.recent.popleft()
            facts = {"ordered_calls": event["calls"], "observed_result": event["result"]}
            self.earlier.append(f"\nStep {len(self.earlier) + 1}: {compact(facts)}")
        result = {"block_observation_returned": True, "per_call_result": [{"status": "ok"} for _ in calls]}
        self.recent.append((screen, {"calls": calls, "result": result}))


def action_block(response):
    if response.get("decode_error"):
        raise ValueError("Policy could not decode an action block")
    if response.get("coordinate_units") != "rel1000" or response.get("disabled_actions") != ["type"]:
        raise ValueError("Expected a type-free policy with rel1000 coordinates")
    calls = response.get("calls")
    if response.get("requires_writer") != [] or not isinstance(calls, list) or not 1 <= len(calls) <= 4:
        raise ValueError("Invalid type-free action block")
    if any(not isinstance(call, dict) or not isinstance(call.get("action"), str) or call["action"] == "type" for call in calls):
        raise ValueError("Invalid type-free action")
    return calls


def policy_options(parser):
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--policy-url", default="http://127.0.0.1:8000")
    group.add_argument("--model-dir", type=Path, help="Load local weights with the GUI-JEV vLLM plugin")


def policy_from(args):
    if args.model_dir is not None:
        from local_policy import LocalPolicy
        return LocalPolicy(args.model_dir)
    return lambda payload, timeout: action_block(post(args.policy_url, "/predict", payload, timeout))


def image_url(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "image/png"
    elif data.startswith(b"\xff\xd8\xff"):
        mime = "image/jpeg"
    else:
        raise ValueError("Expected a PNG or JPEG screenshot")
    return f"data:{mime};base64," + base64.b64encode(data).decode("ascii")


def ground(endpoint, model, instruction, image, timeout):
    if not instruction.strip():
        raise ValueError("Missing element description")
    items = [{"type": "image_url", "image_url": {"url": image}},
             {"type": "text", "text": "Element description:\n" + instruction}]
    reply = post(endpoint, "/v1/chat/completions", {"model": model, "messages": [{"role": "user", "content": items}]}, timeout)
    action = json.loads(reply["choices"][0]["message"]["content"])["action"]
    point = [action["x"], action["y"]]
    if action["name"] != "click" or any(type(v) is not int or not 0 <= v <= 999 for v in point):
        raise ValueError("Invalid grounding point")
    return point


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="mode", required=True)
    policy = commands.add_parser("policy")
    policy_options(policy)
    grounding = commands.add_parser("ground")
    grounding.add_argument("--endpoint", required=True)
    grounding.add_argument("--model", required=True)
    for command in (policy, grounding):
        command.add_argument("--screen", required=True, type=Path)
        command.add_argument("--instruction", required=True)
        command.add_argument("--timeout", type=float, default=180)
    args = parser.parse_args()
    data = args.screen.read_bytes()
    if args.mode == "policy":
        image = base64.b64encode(data).decode("ascii")
        output = {"calls": policy_from(args)(History().payload(args.instruction, image), args.timeout)}
    else:
        point = ground(args.endpoint, args.model, args.instruction, image_url(data), args.timeout)
        output = {"point": point, "coordinate_units": "rel1000"}
    print(compact(output))


if __name__ == "__main__":
    main()

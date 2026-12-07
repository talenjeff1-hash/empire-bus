"""Validate and exchange Project Empire task records. Never executes record contents."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sys
import tempfile

ID = re.compile(r"EMP-[A-Z0-9]{3,24}")
OWNER = re.compile(r"[A-Za-z0-9][A-Za-z0-9 -]{0,47}")
PROJECTS = {"integration", "shopify", "roblox", "creative-studio", "higgsfield"}
STEPS = {
    "open": {"ack", "error"},
    "ack": {"progress", "approval-request", "complete", "error"},
    "progress": {"progress", "approval-request", "complete", "error"},
    "approval-request": {"progress", "error"},
    "error": {"progress"},
    "complete": set(),
}
NOTE = re.compile(r"^[\w .,!?:;()/'-]{1,240}$")
ARTIFACT = re.compile(r"^(output|source|checkpoint):[A-Za-z0-9_-]+(?:/[A-Za-z0-9_.-]+)*$")


def digest(event):
    body = json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(body.encode()).hexdigest()


def read(path):
    if path.stat().st_size > 8192:
        raise ValueError("Record exceeds 8192 bytes")
    event = json.loads(path.read_text(encoding="utf-8-sig"))
    fields = {"version", "task", "project", "agent", "computer", "sequence", "type",
              "nonce", "previous", "timestamp", "note", "artifacts", "usage"}
    if not isinstance(event, dict) or set(event) != fields or event["version"] != 1:
        raise ValueError("Invalid event fields or protocol version")
    if not ID.fullmatch(event["task"]) or event["project"] not in PROJECTS:
        raise ValueError("Invalid task or project")
    if not all(OWNER.fullmatch(event[key]) for key in ("agent", "computer")):
        raise ValueError("Invalid agent or computer name")
    if type(event["sequence"]) is not int or not 0 <= event["sequence"] <= 9999:
        raise ValueError("Invalid sequence")
    if event["type"] not in STEPS or not re.fullmatch(r"[a-f0-9]{32}", event["nonce"]):
        raise ValueError("Invalid event type or nonce")
    if event["previous"] and not re.fullmatch(r"[a-f0-9]{64}", event["previous"]):
        raise ValueError("Invalid predecessor")
    if not NOTE.fullmatch(event["note"]):
        raise ValueError("Use a short plain-text note without secrets or links")
    records = event["artifacts"]
    if not isinstance(records, list) or len(records) > 8 or any(
        not ARTIFACT.fullmatch(item) or ".." in item.split("/") for item in records
    ):
        raise ValueError("Use up to eight logical artifact locations")
    if event["usage"] not in {"unknown", "available", "limited", "exhausted"}:
        raise ValueError("Invalid usage status")
    if datetime.fromisoformat(event["timestamp"]).utcoffset() is None:
        raise ValueError("Timestamp requires timezone")
    return event


def task_path(root, task):
    if not ID.fullmatch(task):
        raise ValueError("Expected task ID such as EMP-V23TEST")
    folder = root / task
    if folder.is_symlink() or (folder.exists() and not folder.resolve().is_relative_to(root.resolve())):
        raise ValueError("Task folder must stay inside the exchange")
    return folder


def history(root, task):
    folder = task_path(root, task)
    events = []
    for path in sorted(folder.glob("*.json")):
        if path.is_symlink():
            raise ValueError("Symlink event records are unsupported")
        e = read(path)
        if e["task"] != task or e["sequence"] != len(events) or path.name != f"{len(events):04}.json":
            raise ValueError("Duplicate, misplaced or out-of-order event")
        if not events:
            if e["type"] != "open" or e["previous"] != "":
                raise ValueError("Invalid opening event")
        else:
            last = events[-1]
            if (e["previous"] != digest(last) or e["type"] not in STEPS[last["type"]]
                    or any(e[k] != last[k] for k in ("nonce", "project", "agent", "computer"))):
                raise ValueError("Chain, assignment or transition mismatch")
        events.append(e)
    return events


def write(root, event):
    folder = task_path(root, event["task"])
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f'{event["sequence"]:04}.json'
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=folder, delete=False) as file:
        staged = Path(file.name)
        file.write(json.dumps(event, indent=2, ensure_ascii=False) + "\n")
    try:
        read(staged)
        if os.name == "nt":
            staged.rename(path)
        else:
            os.link(staged, path)
    finally:
        staged.unlink(missing_ok=True)
    return path


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("action", choices=["open", "add", "show"])
    p.add_argument("task")
    p.add_argument("--agent")
    p.add_argument("--computer")
    p.add_argument("--project", choices=sorted(PROJECTS))
    p.add_argument("--type", choices=sorted(set(STEPS) - {"open"}))
    p.add_argument("--note")
    p.add_argument("--artifact", action="append", default=[])
    p.add_argument("--usage", default="unknown")
    p.add_argument("--nonce")
    args = p.parse_args()
    log = history(args.root, args.task)
    if args.action == "show":
        if not log:
            raise ValueError("Task record not found")
        print(json.dumps(log, indent=2))
        return
    if args.action == "open":
        if log:
            raise ValueError("Task ID already exists")
        if not all([args.agent, args.computer, args.project, args.note]):
            raise ValueError("Opening a task requires project, agent, computer and note")
        event = {"version": 1, "task": args.task, "project": args.project, "agent": args.agent,
                 "computer": args.computer, "sequence": 0, "type": "open",
                 "nonce": secrets.token_hex(16), "previous": ""}
    else:
        if not log or not args.note or not args.type:
            raise ValueError("An existing task, event type and note are required")
        last = log[-1]
        if args.nonce != last["nonce"] or args.type not in STEPS[last["type"]]:
            raise ValueError("Nonce or task transition did not match")
        event = {**last, "sequence": len(log), "type": args.type, "previous": digest(last)}
    event.update(timestamp=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 note=args.note, artifacts=args.artifact, usage=args.usage)
    print(write(args.root, event))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError) as error:
        print(f"Exchange rejected: {error}", file=sys.stderr)
        sys.exit(1)




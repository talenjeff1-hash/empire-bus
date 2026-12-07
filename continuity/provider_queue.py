"""Provider-local queue and durable outbox. Records are never executed."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile

PROVIDERS = ("codex", "claude", "grok", "cursor")
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}")
CHECKPOINT = re.compile(r"checkpoint:[A-Za-z0-9][A-Za-z0-9_./-]{0,159}")


def database(root, provider):
    root.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(root / (provider + ".sqlite3"))
    db.executescript("""
        CREATE TABLE IF NOT EXISTS tasks (
            id TEXT PRIMARY KEY, capability TEXT NOT NULL, state TEXT NOT NULL,
            checkpoint TEXT, revision INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS outbox (
            id TEXT PRIMARY KEY, body BLOB NOT NULL, delivered TEXT
        );
        CREATE TABLE IF NOT EXISTS capability (
            name TEXT PRIMARY KEY, available INTEGER NOT NULL
        );
    """)
    return db


def identifier(value):
    if not TOKEN.fullmatch(value):
        raise ValueError("Expected a short identifier")
    return value


def encode(event):
    return (json.dumps(event, sort_keys=True, separators=(",", ":")) + "\n").encode()


def event_key(body):
    return hashlib.sha256(body).hexdigest()


def advance(db, provider, task, state, checkpoint):
    if not CHECKPOINT.fullmatch(checkpoint) or ".." in checkpoint.split("/"):
        raise ValueError("Use a logical checkpoint label, without a machine path")
    db.execute("BEGIN IMMEDIATE")
    row = db.execute("SELECT capability,state,revision FROM tasks WHERE id=?", (task,)).fetchone()
    if not row or row[1] == "complete":
        raise ValueError("Task missing or complete")
    available = db.execute("SELECT available FROM capability WHERE name=?", (row[0],)).fetchone()
    if row[0] != "local" and (not available or not available[0]):
        raise ValueError("Task capability unavailable; other tasks can continue")
    rev = row[2] + 1
    body = encode(dict(version=1, provider=provider, task=task, state=state,
                       revision=rev, checkpoint=checkpoint, timestamp=datetime.now(timezone.utc).isoformat()))
    db.execute("UPDATE tasks SET state=?,checkpoint=?,revision=? WHERE id=?", (state, checkpoint, rev, task))
    db.execute("INSERT INTO outbox(id,body) VALUES (?,?)", (event_key(body), body))


def stage(folder, key, body):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (key + ".json")
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as temp:
        temp.write(body)
    tmp = Path(temp.name)
    try:
        try:
            if os.name == "nt":
                tmp.rename(path)
            else:
                os.link(tmp, path)
        except FileExistsError:
            if path.read_bytes().replace(b"\r\n", b"\n") != body:
                raise ValueError("Existing transport file differs")
    finally:
        tmp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("provider", choices=PROVIDERS)
    commands = parser.add_subparsers(dest="action", required=True)
    enqueue = commands.add_parser("enqueue")
    enqueue.add_argument("task", type=identifier)
    enqueue.add_argument("--requires", type=identifier, default="local")
    cap = commands.add_parser("capability")
    cap.add_argument("name", type=identifier)
    cap.add_argument("status", choices=["up", "down"])
    update = commands.add_parser("checkpoint")
    update.add_argument("task", type=identifier)
    update.add_argument("location")
    update.add_argument("--complete", action="store_true")
    commands.add_parser("status")
    export = commands.add_parser("stage")
    export.add_argument("transport", type=Path)
    receipt = commands.add_parser("receipt")
    receipt.add_argument("readback", type=Path, help="Exact file independently read back from the approved transport")
    args = parser.parse_args()

    with database(args.root, args.provider) as db:
        if args.action == "enqueue":
            db.execute("INSERT INTO tasks(id,capability,state) VALUES (?,?,'queued')", (args.task, args.requires))
        elif args.action == "capability":
            db.execute("INSERT OR REPLACE INTO capability VALUES (?,?)", (args.name, int(args.status == "up")))
        elif args.action == "checkpoint":
            advance(db, args.provider, args.task, "complete" if args.complete else "checkpointed", args.location)
        elif args.action == "stage":
            for key, body in db.execute("SELECT id,body FROM outbox WHERE delivered IS NULL"):
                stage(args.transport, key, body)
        elif args.action == "receipt":
            with args.readback.open("rb") as source:
                body = source.read(8193)
            if len(body) > 8192:
                raise ValueError("Invalid receipt size")
            body = body.replace(b"\r\n", b"\n")
            key = event_key(body)
            if args.readback.name != key + ".json":
                raise ValueError("Receipt filename and payload differ")
            row = db.execute("SELECT body FROM outbox WHERE id=?", (key,)).fetchone()
            if not row or row[0] != body:
                raise ValueError("Readback has no matching local outbox record")
            db.execute("UPDATE outbox SET delivered=COALESCE(delivered,?) WHERE id=?",
                       (datetime.now(timezone.utc).isoformat(), key))
        else:
            tasks = db.execute("""
                SELECT t.id,t.capability,t.state,t.checkpoint,t.revision,
                       t.capability='local' OR COALESCE(c.available,0) AS can_run
                FROM tasks t LEFT JOIN capability c ON t.capability=c.name ORDER BY t.id
            """).fetchall()
            pending = db.execute("SELECT COUNT(*) FROM outbox WHERE delivered IS NULL").fetchone()[0]
            print(json.dumps(dict(provider=args.provider, pending=pending, tasks=[
                dict(id=row[0], requires=row[1], state=row[2], checkpoint=row[3], revision=row[4],
                     can_run=bool(row[5]) and row[2] != "complete") for row in tasks
            ]), indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, sqlite3.Error) as exc:
        raise SystemExit(str(exc))



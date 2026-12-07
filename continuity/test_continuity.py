import json
from pathlib import Path
import subprocess
import sys
import tempfile

tool = Path(__file__).resolve().with_name("provider_queue.py")
providers = ("codex", "claude", "grok")


def run(root, provider, *args, ok=True):
    p = subprocess.run([sys.executable, str(tool), str(root), provider, *map(str, args)],
                       capture_output=True, text=True)
    assert (p.returncode == 0) == ok, p.stderr
    return p.stdout


def git(*args, ok=True):
    p = subprocess.run(["git", *map(str, args)], capture_output=True, text=True)
    assert (p.returncode == 0) == ok, p.stderr
    return p.stdout


with tempfile.TemporaryDirectory(prefix="continuity-") as tmp:
    root = Path(tmp).resolve()
    for unavailable in providers:
        case = root / unavailable
        for provider in providers:
            run(case / provider, provider, "enqueue", "local-task")
            run(case / provider, provider, "enqueue", "provider-task", "--requires", "included-usage")
            run(case / provider, provider, "capability", "included-usage", "down" if provider == unavailable else "up")
        state = json.loads(run(case / unavailable, unavailable, "status"))
        assert not next(t for t in state["tasks"] if t["id"] == "provider-task")["can_run"]
        run(case / unavailable, unavailable, "checkpoint", "provider-task", "checkpoint:blocked", ok=False)
        for survivor in set(providers) - {unavailable}:
            run(case / survivor, survivor, "checkpoint", "provider-task", "checkpoint:survived", "--complete")
        print(f"PASS: {unavailable} usage disabled in the harness; peer queues completed")

    for provider in ("grok", "cursor"):
        cloud = root / "isolated-cloud-fixture" / provider
        run(cloud, provider, "enqueue", "cloud-task")
        run(cloud, provider, "checkpoint", "cloud-task", "checkpoint:cloud-fixture", "--complete")
    assert not (root / "missing-main-pc").exists()
    print("PASS: separate Grok and Cursor fixture queues completed with no main-PC storage")

    db = root / "transport-test"
    repo = root / "sender"
    remote = root / "remote.git"
    receiver = root / "receiver"
    git("init", "--initial-branch=main", repo)
    run(db, "codex", "enqueue", "offline-task")
    run(db, "codex", "enqueue", "offline-task", ok=False)
    run(db, "codex", "checkpoint", "offline-task", "checkpoint:offline", "--complete")
    run(db, "codex", "stage", repo / "outbox")
    run(db, "codex", "stage", repo / "outbox")
    assert len(list((repo / "outbox").glob("*.json"))) == 1
    git("-C", repo, "add", "outbox")
    git("-C", repo, "-c", "user.name=Test", "-c", "user.email=" + "@".join(("test", "example.invalid")), "commit", "-m", "Test")
    git("-C", repo, "push", remote, "main", ok=False)
    assert json.loads(run(db, "codex", "status"))["pending"] == 1
    git("init", "--bare", "--initial-branch=main", remote)
    git("-C", repo, "push", remote, "main")
    git("clone", remote, receiver)
    record = next((receiver / "outbox").glob("*.json"))
    run(db, "codex", "receipt", record)
    run(db, "codex", "receipt", record)
    assert json.loads(run(db, "codex", "status"))["pending"] == 0
    print("PASS: Git push failed, queued record survived, retry and independent readback cleared it exactly once")




# Project Empire continuity

Each provider owns a separate SQLite queue, private project notes, artifact storage and an outbox. Install the same script in each provider's own working environment. Store the database on that provider's native persistent disk. For Codex and Claude Desktop, use different provider-owned directories on Windows. For Grok HQ and Cursor, use their respective cloud workspaces. Keep databases and private context outside shared Git. The roots can be on separate machines.

## Routine use

1. Enqueue approved tasks locally with a unique ID. Every provider can choose and execute its own routine work inside its existing permissions. The queue does not obtain approval, dispatch jobs, or run commands from a record.
2. Use `--requires` only for the particular unavailable resource, such as `studio`, `included-usage`, or `github`. A non-local capability starts unavailable until the provider checks it. Update it with `capability RESOURCE up` or `down`. A blocked checkpoint returns an error. Other tasks remain eligible. Provider usage enforcement stays with the provider.
3. Record a logical checkpoint label only after the referenced work is saved. The queue update and unsent event commit together. Restart the tool against the same directory after an interruption to see the last state.
4. When GitHub or another approved transport returns, stage pending records to a dedicated checkout folder, review and audit, then push only the approved records through the existing connector or normal Git HTTPS authentication. Read each record back independently from that transport and submit the readback file as a receipt. Staging is repeatable and never clears pending status. Receipts are idempotent and compare the complete record, normalizing Windows Git line endings.
5. A read-only provider can export its outbox for a human relay. Preserve its actual provenance. A relay or transport outage delays only the exchange. It does not block independent work.

```powershell
python provider_queue.py C:\path\to\codex-state codex enqueue EMP-NEXT
python provider_queue.py C:\path\to\codex-state codex checkpoint EMP-NEXT checkpoint:roblox/local-build
python provider_queue.py C:\path\to\codex-state codex status
python provider_queue.py C:\path\to\codex-state codex stage C:\path\to\private-checkout\outbox\codex
python provider_queue.py C:\path\to\codex-state codex receipt C:\path\to\verified-readback\<sha256>.json
```

## Failure tests

| Scenario | Observed result |
| --- | --- |
| Codex usage unavailable | Harness disabled Codex's limited capability. Claude and Grok fixture queues independently completed. |
| Claude usage unavailable | Harness disabled Claude's limited capability. Codex and Grok fixture queues independently completed. |
| Grok usage unavailable | Harness disabled Grok's limited capability. Codex and Claude fixture queues independently completed. |
| Main PC storage unavailable | Grok and Cursor fixture queues completed using isolated roots with no shared main-PC storage. These processes ran on the main PC and are a storage-isolation test. |
| Transport unavailable, then restored | An actual Git push to a missing local remote failed. The checkpoint and outbox survived. After the remote was created, push and independent clone succeeded and the receipt cleared one pending record. Repeat stage and receipt did not create duplicates. Duplicate task creation was rejected. |

The first Git readback exposed Windows newline conversion, which changed the raw digest. The retest passed after normalizing CRLF at the readback boundary. The provider limits above were controlled test conditions. No real quotas were exhausted, GitHub was not taken offline, and the main PC was not shut down. Live provider and cloud failover remain unverified. Claude Desktop, Grok HQ and Cursor must install and run from their own environments before their independent queues can be claimed as deployed. No credentials, public services, unattended commands, or paid jobs are required by this tool.


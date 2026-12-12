# Preserve Hilltop shifts during an upgrade

A first-time judge can start with [Hilltop](../README.md#start-with-hilltop). This guide is for the person running an existing practice warehouse. A prediction belongs to the judge’s inspection and order. IRIS records it separately from the warehouse pick. A judge who has only saved the count still gets a choice.

## One practice shift in Docker Compose

For a fresh warehouse, use the README launch command. For an existing RC30 Compose shift, keep its container. The original database and temporary label file live inside that container. First save a stopped-container backup using your Docker host’s backup facility and retain the original extracted files. With the container stopped, update the existing folder’s `compose`, `packages` and `demo/Hilltop-judge.html` from the verified ZIP. Run `docker compose start warehouse` in the same project. Recreating or removing the container discards the local shift.

At startup the launcher compares the module checksum and required methods. It loads the new module if needed. The browser service checks for the old label file belonging to the current inspection. After IRIS confirms the saved choice and unchanged report history, the old file gains a `.rc30` suffix. Check the original ticket and use **View saved B02 decision** to compare its two reports and inspection ID. To restore a local shift, keep the upgraded container stopped and restore the original stopped-container backup with its original files.

## One persistent database per invitation

Under **Who changed the hold?**, two saves on the same invitation show the same practice desk label. A different inspection gets its own label. Existing history keeps its original labels. A desk label cannot identify an employee or grant access to the warehouse.

Build the image from the root of a newly extracted ZIP. Docker uses the pinned SCO base and downloads the checksum-verified contest data while building. Keep all invitation material outside the extracted folder and build context.

```console
docker build -f hosting/Dockerfile -t hilltop-1.0.3:private .
```

Serve the private entrance on container port 52773. Attach a persistent volume at `/data`. Use a dedicated HTTPS origin, or bind the host port to `127.0.0.1` for local rehearsal. Configure these settings privately.

| Setting | Value |
| --- | --- |
| HILLTOP_ORIGIN | Exact lowercase origin without a trailing slash. Local HTTP is permitted only on 127.0.0.1. |
| HILLTOP_INVITE_DIGESTS | Comma-separated SHA-256 digests, one per private invitation, in their original order. |
| HILLTOP_ACCESS_UNTIL | Expiration in UTC epoch seconds. Existing browser sessions retain their original expiration. |

The original cookie identifier and `/data/crunchco-rc30` path stay in use across the upgrade. Never put invitation codes, cookies or deployment settings into the ZIP. A new volume starts with a clean template in every warehouse.

## Rehearse with writes paused

Before changing versions, record the old image digest, volume, private settings, inspection IDs and saved choices. Close access to new submissions, stop the old service cleanly and keep it stopped. Retain the old image and all settings. Each source volume must be idle and mounted read-only. Each destination must be a separate, new empty volume.

These examples assume the stopped source is named `hilltop-original`. Substitute your actual volume names. For a managed host use its corresponding cold snapshot and restore controls.

```console
docker volume create hilltop-backup
docker run --rm --network none --user root --mount type=volume,source=hilltop-original,target=/source,readonly,volume-nocopy --mount type=volume,source=hilltop-backup,target=/data,volume-nocopy --entrypoint python3 hilltop-1.0.3:private -B /opt/crunchco-cloud/snapshot.py copy
```

Record the returned SHA-256 value. Replace `SNAPSHOT_SHA256` in each following command. Keep the backup offline. Run the upgrade on its verified copy.

```console
docker volume create hilltop-candidate
docker run --rm --network none --user root --mount type=volume,source=hilltop-backup,target=/source,readonly,volume-nocopy --mount type=volume,source=hilltop-candidate,target=/data,volume-nocopy --entrypoint python3 hilltop-1.0.3:private -B /opt/crunchco-cloud/snapshot.py copy --expected SNAPSHOT_SHA256
```

Start the new image with `hilltop-candidate` mounted at `/data` and the same private settings. Before the invitation gateway opens, the upgrade verifies the judge, inspection, order and saved count. It updates existing warehouse classes, imports each first choice into IRIS and checks the result against the original ticket. It archives the original label files after all checks pass. Unknown or conflicting records stop the upgrade. Keep the backup and investigate any mismatch before resuming.

Reopen each existing session. Check **Pack choice saved in IRIS** for prior choices and both labels for unanswered tickets. Open **View saved B02 decision** and compare both report times, quantities and the full inspection ID. Restart the service and repeat. The second entry in `/data/crunchco-rc30/choice-import.jsonl` should show zero new imports.

## Roll back before reopening submissions

Stop the candidate cleanly. Restore a fresh copy of the offline backup and start the original RC30 image against that copy with the original private settings. Keep both the backup and upgraded copy intact.

```console
docker volume create hilltop-restored
docker run --rm --network none --user root --mount type=volume,source=hilltop-backup,target=/source,readonly,volume-nocopy --mount type=volume,source=hilltop-restored,target=/data,volume-nocopy --entrypoint python3 hilltop-1.0.3:private -B /opt/crunchco-cloud/snapshot.py copy --expected SNAPSHOT_SHA256
```

Check each original ticket and follow the dispatch record to the dashboard and A3 inspection. Confirm the original IDs, predictions, reports and counts. This restores the snapshot point. If any judge saved new work after that point, preserve the newer volume and reconcile those changes before switching back.

#!/usr/bin/env python3
"""Record a made-up storage lab's history: hardware generations, nodes, protocols and fio numbers.

Shows the hardware views (``qasight hardware``, ``qasight matrix``, ``qasight perf``)
on data with something to find. Everything goes into ``--dir`` (its own SQLite file
and report copies), never the user's real history::

    python scripts/demo_storage_lab.py --dir /tmp/lab
    cd /tmp/lab && DATABASE_URL=sqlite:///$PWD/qasight.db TESTO_HOME=$PWD qasight hardware --by node

The story:

* three hardware generations (``gen3``, ``gen4``, ``gen5``), each run on one of them,
  its tests spread over that generation's nodes (``node`` property per test);
* ``node-07`` (gen4) has a failing NVMe drive: tests that land on it fail about half
  the time with an I/O timeout, so it shows as **suspect**;
* ``test_rdma_large_io`` always fails on ``gen3`` (old NIC firmware) and passes on the
  others: a **hardware-specific failure**, not a flaky test;
* ``test_nfs4_lock_recovery`` is **flaky** everywhere;
* release ``5.2.0-rc2`` made 4k random writes **slower** (IOPS down about 25%, p99
  latency up about 40%) on every generation, and it hasn't run on ``gen3`` yet, so the
  matrix shows a **missing** cell.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import subprocess  # nosec B404 - runs qasight itself with an argv list
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from xml.sax.saxutils import quoteattr  # nosec B406 - escaping output only

SYSTEM_CYCLE = "storage-system"
PERF_CYCLE = "storage-perf"
NODES = {
    "gen3": ("node-01", "node-02"),
    "gen4": ("node-03", "node-04", "node-05", "node-07"),
    "gen5": ("node-06", "node-08"),
}
BAD_NODE = "node-07"
# (release, days ago it was tested, hardware it ran on)
SCHEDULE: tuple[tuple[str, int, tuple[str, ...]], ...] = (
    ("5.1.0", 13, ("gen3", "gen4", "gen5")),
    ("5.1.0", 12, ("gen3", "gen4", "gen5")),
    ("5.1.1", 10, ("gen3", "gen4", "gen5")),
    ("5.1.1", 9, ("gen3", "gen4", "gen5")),
    ("5.2.0-rc1", 7, ("gen3", "gen4", "gen5")),
    ("5.2.0-rc1", 6, ("gen3", "gen4", "gen5")),
    ("5.2.0-rc1", 5, ("gen3", "gen4", "gen5")),
    ("5.2.0-rc2", 3, ("gen4", "gen5")),
    ("5.2.0-rc2", 2, ("gen4", "gen5")),
    ("5.2.0-rc2", 1, ("gen4", "gen5")),
)
# (suite, test, protocol, seconds)
TESTS: tuple[tuple[str, str, str, float], ...] = (
    ("system.nfs", "test_nfs3_read_write", "nfs3", 41.0),
    ("system.nfs", "test_nfs4_lock_recovery", "nfs4", 63.0),
    ("system.nfs", "test_nfs4_large_dir_listing", "nfs4", 88.0),
    ("system.smb", "test_smb_acl_inheritance", "smb", 37.0),
    ("system.smb", "test_smb_multichannel", "smb", 52.0),
    ("system.s3", "test_s3_multipart_upload", "s3", 29.0),
    ("system.s3", "test_s3_versioning", "s3", 24.0),
    ("system.s3", "test_s3_bucket_policy", "s3", 12.0),
    ("system.block", "test_nvmeof_attach_detach", "nvmeof", 47.0),
    ("system.block", "test_rdma_large_io", "nvmeof", 95.0),
    ("system.data", "test_snapshot_restore", "nfs3", 140.0),
    ("system.data", "test_rebuild_after_drive_pull", "nfs3", 610.0),
    ("system.data", "test_cnode_failover", "nfs4", 320.0),
    ("system.data", "test_quota_enforcement", "nfs3", 33.0),
    ("system.data", "test_replication_lag", "s3", 180.0),
    ("system.data", "test_upgrade_rolling", "nfs4", 900.0),
)
# fio jobs: (name, rw, bs, base read MB/s, base write MB/s, base IOPS, base p99 ms)
FIO_JOBS = (
    ("seq-read-1m", "read", "1m", 9200.0, 0.0, 8800.0, 1.9),
    ("seq-write-1m", "write", "1m", 0.0, 6100.0, 5800.0, 2.6),
    ("rand-read-4k", "randread", "4k", 0.0, 0.0, 410000.0, 0.42),
    ("rand-write-4k", "randwrite", "4k", 0.0, 0.0, 265000.0, 0.61),
)
SPEED = {"gen3": 0.55, "gen4": 0.8, "gen5": 1.0}


def junit(release: str, hardware: str, run_no: int, rng: random.Random) -> str:
    nodes = NODES[hardware]
    cases: list[str] = []
    failures = 0
    for index, (suite, name, protocol, seconds) in enumerate(TESTS):
        node = nodes[(index + run_no) % len(nodes)]
        failure = ""
        if node == BAD_NODE and rng.random() < 0.55:
            failure = "OSError: [Errno 5] I/O error: NVMe command timeout on /dev/nvme3n1"
        elif name == "test_rdma_large_io" and hardware == "gen3":
            failure = "RDMA write of 64 MiB failed: IBV_WC_REM_ACCESS_ERR (NIC firmware 14.2)"
        elif name == "test_nfs4_lock_recovery" and rng.random() < 0.3:
            failure = "AssertionError: lock not reclaimed within grace period (91 s > 90 s)"
        props = [("node", node), ("env.protocol", protocol)]
        body = "".join(f"<property name={quoteattr(k)} value={quoteattr(v)}/>" for k, v in props)
        took = seconds * rng.uniform(0.9, 1.15)
        fail_xml = ""
        if failure:
            failures += 1
            fail_xml = f"<failure message={quoteattr(failure)}>{failure}</failure>"
        cases.append(
            f'<testcase classname="{suite}" name="{name}" time="{took:.1f}">'
            f"<properties>{body}</properties>{fail_xml}</testcase>"
        )
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f'<testsuite name="system" tests="{len(TESTS)}" failures="{failures}">'
        + "".join(cases)
        + "</testsuite>\n"
    )


def fio(release: str, hardware: str, rng: random.Random) -> str:
    slow = release == "5.2.0-rc2"
    jobs = []
    for name, rw, bs, read_mb, write_mb, iops, p99 in FIO_JOBS:
        speed = SPEED[hardware] * rng.uniform(0.97, 1.03)
        job_iops, job_p99 = iops * speed, p99 / speed
        if slow and name == "rand-write-4k":
            job_iops *= 0.75
            job_p99 *= 1.4
        reading = rw in ("read", "randread")
        mb = (read_mb if reading else write_mb) * speed or job_iops * 4096 / 1e6
        stats = {
            "io_bytes": 10**10,
            "bw": mb * 1e6 / 1024,
            "iops": job_iops,
            "lat_ns": {"mean": job_p99 * 0.45 * 1e6},
            "clat_ns": {"percentile": {"99.000000": job_p99 * 1e6, "99.900000": job_p99 * 2.1e6}},
        }
        empty = {"io_bytes": 0, "bw": 0, "iops": 0}
        jobs.append(
            {
                "jobname": name,
                "error": 0,
                "job_runtime": 60000,
                "job options": {"rw": rw, "bs": bs, "iodepth": "32", "numjobs": "8"},
                "read": stats if reading else empty,
                "write": empty if reading else stats,
            }
        )
    return json.dumps({"fio version": "fio-3.36", "jobs": jobs}, indent=1)


def backdate(env: dict[str, str], cycle: str, when: datetime) -> None:
    """Date the cycle's newest run at ``when`` (the demo spreads its runs over two weeks)."""
    code = (
        "import sys; from datetime import datetime, timedelta;"
        "from qasight.repository.db import get_repository;"
        "repo = get_repository(); r = repo.list_runs(cycle=sys.argv[1], limit=1)[0];"
        "s = datetime.fromisoformat(sys.argv[2]); e = s + timedelta(minutes=40);"
        "r.start_time, r.end_time = s, e; m = dict(r.metadata_ or {});"
        "m.update(started_at=s.timestamp(), finished_at=e.timestamp(), created_at=s.timestamp(),"
        " started_at_iso=s.isoformat()); r.metadata_ = m; repo.bulk_update([r])"
    )
    subprocess.run(  # nosec B603 - our own interpreter and code
        [sys.executable, "-c", code, cycle, when.isoformat()], env=env, check=True
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dir", type=Path, required=True, help="Folder for the demo history.")
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    root: Path = args.dir.resolve()
    (root / "reports").mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "DATABASE_URL": f"sqlite:///{root / 'qasight.db'}",
        "TESTO_HOME": str(root),
        "TESTO_NO_UPDATE_CHECK": "1",
        "TESTO_AUTO_METADATA": "0",
    }
    rng = random.Random(args.seed)
    now = datetime.now(tz=UTC).replace(minute=0, second=0, microsecond=0)
    qasight = [sys.executable, "-c", "from qasight.cli.app import main; main()"]
    run_no = 0
    for release, days_ago, hardware_list in SCHEDULE:
        for slot, hardware in enumerate(hardware_list):
            run_no += 1
            when = now - timedelta(days=days_ago, hours=6 - 2 * slot)
            for cycle, name, text in (
                (SYSTEM_CYCLE, f"system-{run_no:02d}.xml", junit(release, hardware, run_no, rng)),
                (PERF_CYCLE, f"fio-{run_no:02d}.json", fio(release, hardware, rng)),
            ):
                path = root / "reports" / name
                path.write_text(text, encoding="utf-8")
                subprocess.run(  # nosec B603 - qasight with an argv list
                    [
                        *qasight,
                        "ingest",
                        str(path),
                        "--cycle",
                        cycle,
                        "--repo",
                        str(root),
                        "--release",
                        release,
                        "--env",
                        f"hardware={hardware}",
                    ],
                    env=env,
                    check=False,
                    stdout=subprocess.DEVNULL,
                )
                backdate(env, cycle, when)
    print(f"Recorded {run_no} runs of {SYSTEM_CYCLE} and {PERF_CYCLE} in {root}")
    print(
        f"Try: cd {root} && DATABASE_URL=sqlite:///{root}/qasight.db TESTO_HOME={root} "
        "qasight hardware --by node"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

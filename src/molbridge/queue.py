"""One SQLite owner, atomic FIFO claims and a configurable pool of killable workers."""

import asyncio
import fcntl
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import time
from contextlib import suppress
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from uuid import uuid4

from .engines import ENGINES
from .models import CifReference, Frame, Reference, Resume


def available():
    engines = {}
    for name in ENGINES:
        with suppress(PackageNotFoundError):
            engines[name] = version(name)
    return engines


class Conflict(ValueError):
    """A reference or retry conflicts with a stored job."""


class Worker:
    def __init__(self, device, recycle):
        self.device = device
        self.recycle = recycle
        self.process = None
        self.jobs = 0
        self.current = None

    def kill(self):
        if self.process and self.process.returncode is None:
            with suppress(ProcessLookupError):
                self.process.kill()

    async def stop(self):
        self.kill()
        if self.process:
            await self.process.wait()
            self.process = None

    async def start(self):
        env = os.environ.copy()
        env.pop("MOLBRIDGE_TOKEN", None)
        env.setdefault("OPENMM_CPU_THREADS", "2")
        env.setdefault("OMP_NUM_THREADS", "2")
        if self.device is not None:
            env["CUDA_VISIBLE_DEVICES"] = self.device
        self.jobs = 0
        self.process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "molbridge.worker",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            # Summaries can include hundreds of requested atom labels.
            limit=4_000_000,
            env=env,
        )

    async def execute(self, command, queue):
        if not self.process or self.process.returncode is not None:
            await self.start()
        if queue.get(self.current)["status"] != "running":
            await self.stop()
            return {"error": "Cancelled"}
        proc = self.process
        proc.stdin.write(json.dumps(command).encode() + b"\n")
        await proc.stdin.drain()
        self.jobs += 1
        while True:
            line = await proc.stdout.readline()
            if not line:
                raise RuntimeError(f"Worker exited with code {await proc.wait()}")
            event = json.loads(line)
            if "progress" not in event:
                return event
            queue.progress(self.current, event["progress"])


class Queue:
    def __init__(
        self, path, limit, timeout, retention, workers=1, recycle=24, artifact_mib=4096
    ):
        devices = os.getenv("MOLBRIDGE_CUDA_DEVICES", "")
        ids = devices.split(",") if devices else [None] * workers
        if devices and (
            len(ids) != workers
            or len(set(ids)) != workers
            or not all(i.isdecimal() for i in ids)
        ):
            raise ValueError("Configure one unique CUDA device index per worker")
        self.workers = [Worker(device, recycle) for device in ids]
        self.lock = open(path + ".lock", "a")
        fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.root = Path(path + ".artifacts").absolute()
        self.root.mkdir(mode=0o700, exist_ok=True)
        self.db = sqlite3.connect(path, autocommit=True)
        self.db.row_factory = sqlite3.Row
        self.db.execute("""CREATE TABLE IF NOT EXISTS jobs(
          id TEXT PRIMARY KEY, status TEXT, operation TEXT, options TEXT, input_sha256 TEXT,
          created REAL, started REAL, finished REAL, engine_version TEXT,
          payload TEXT, result TEXT, error TEXT)""")
        columns = {r["name"] for r in self.db.execute("PRAGMA table_info(jobs)")}
        for column in (
            "summary",
            "artifacts",
            "parent_id",
            "retry_key",
            "request_hash",
        ):
            if column not in columns:
                self.db.execute(f"ALTER TABLE jobs ADD COLUMN {column} TEXT")
        if "artifact_bytes" not in columns:
            self.db.execute(
                "ALTER TABLE jobs ADD COLUMN artifact_bytes INTEGER DEFAULT 0"
            )
        self.budget = artifact_mib * 1024**2
        self.db.execute(
            "CREATE INDEX IF NOT EXISTS queue_status ON jobs(status,created)"
        )
        self.db.execute("CREATE UNIQUE INDEX IF NOT EXISTS retries ON jobs(retry_key)")
        self.db.execute(
            """UPDATE jobs SET status='failed',error='Service interrupted',
                        finished=?,payload=NULL WHERE status='running'""",
            (time.time(),),
        )
        for folder in self.root.iterdir():
            if (
                re.fullmatch("[a-f0-9]{32}", folder.name)
                and not self.db.execute(
                    "SELECT 1 FROM jobs WHERE id=? AND status='succeeded'",
                    (folder.name,),
                ).fetchone()
            ):
                shutil.rmtree(folder, ignore_errors=True)
        self.limit, self.timeout, self.retention = limit, timeout, retention
        self.wakeup = asyncio.Event()
        self.engines = available()
        self.progress_by_job = {}
        self.events = {}

    def resolve(self, task):
        if not isinstance(task.pdb, (Reference, CifReference)):
            return task
        key = task.pdb.job_id
        name = task.pdb.artifact
        path = self.artifact(key, name)
        if path.stat().st_size > (5242880 if name.endswith(".cif") else 1000000):
            raise Conflict("Structure exceeds inline structure limit")
        raw = path.read_bytes()
        if (
            hashlib.sha256(raw).hexdigest()
            != self.get(key)["artifacts"][name]["sha256"]
        ):
            raise Conflict("Structure integrity failure")
        return type(task).model_validate(
            task.model_dump() | {"pdb": raw.decode("ascii")}
        )

    def submit(self, task, retry_key=None):
        request_hash = hashlib.sha256(task.model_dump_json().encode()).hexdigest()
        if retry_key:
            row = self.db.execute(
                "SELECT id,request_hash FROM jobs WHERE retry_key=?", (retry_key,)
            ).fetchone()
            if row:
                if request_hash != row["request_hash"]:
                    raise Conflict("Idempotency key already used with a different task")
                return self.get(row["id"])
        if self.depth() >= self.limit:
            raise OverflowError
        options = task.model_dump(exclude={"pdb", "operation"})
        parent = None
        if isinstance(task, (Resume, Frame)):
            parent = task.parent_job_id
            meta = self.get(parent)
            name = "trajectory.dcd" if isinstance(task, Frame) else "restart.chk"
            if name not in meta["artifacts"]:
                raise Conflict("Expected completed MD segment")
            if (
                isinstance(task, Frame)
                and task.frame_index >= meta["summary"]["frames"]
            ):
                raise Conflict("Frame index exceeds trajectory length")
            digest = meta["artifacts"][name]["sha256"]
        else:
            if isinstance(task.pdb, (Reference, CifReference)):
                parent = task.pdb.job_id
                options["source_artifact"] = task.pdb.artifact
                task = self.resolve(task)
            raw = task.pdb if isinstance(task.pdb, str) else chr(0).join(task.pdb)
            digest = hashlib.sha256(raw.encode()).hexdigest()
        key = uuid4().hex
        self.db.execute(
            """INSERT INTO jobs(id,status,operation,options,input_sha256,created,payload,parent_id,retry_key,request_hash)
                          VALUES(?,'queued',?,?,?,?,?,?,?,?)""",
            (
                key,
                task.operation,
                json.dumps(options),
                digest,
                time.time(),
                task.model_dump_json(),
                parent,
                retry_key,
                request_hash,
            ),
        )
        self.wakeup.set()
        return self.get(key)

    def stored_bytes(self):
        return self.db.execute(
            "SELECT COALESCE(SUM(artifact_bytes),0) FROM jobs"
        ).fetchone()[0]

    def depth(self):
        return self.db.execute(
            "SELECT count(*) FROM jobs WHERE status IN ('queued','running')"
        ).fetchone()[0]

    def recent(self, limit):
        return [
            dict(row)
            for row in self.db.execute(
                "SELECT id,status,operation,created,started,finished,parent_id FROM jobs ORDER BY created DESC LIMIT ?",
                (limit,),
            )
        ]

    def get(self, key, include=False):
        fields = "id,status,operation,options,input_sha256,created,started,finished,engine_version,error,parent_id,artifacts,summary"
        if include:
            fields += ",result"
        row = self.db.execute(
            f"SELECT {fields} FROM jobs WHERE id=?", (key,)
        ).fetchone()
        if row is None:
            raise KeyError
        item = dict(row)
        for name in ("options", "summary", "artifacts"):
            item[name] = json.loads(item[name] or "{}")
        item["progress"] = self.progress_by_job.get(key)
        if include:
            if item["result"]:
                item["result"] = json.loads(item["result"])
            elif "result.json" in item["artifacts"]:
                item["result"] = json.loads(
                    (self.root / key / "result.json").read_text()
                )
        return item

    def artifact(self, key, name):
        if name not in self.get(key)["artifacts"]:
            raise KeyError
        path = self.root / key / name
        if not path.is_file():
            raise KeyError
        return path

    async def wait(self, key, seconds):
        if seconds and self.get(key)["status"] in ("queued", "running"):
            event = self.events.setdefault(key, asyncio.Event())
            with suppress(TimeoutError):
                await asyncio.wait_for(event.wait(), seconds)

    def notify(self, key):
        if event := self.events.pop(key, None):
            event.set()

    def progress(self, key, info):
        self.progress_by_job[key] = info
        self.notify(key)

    def cancel(self, key):
        changed = self.db.execute(
            """UPDATE jobs SET status='cancelled',finished=?,payload=NULL
                               WHERE id=? AND status IN ('queued','running')""",
            (time.time(), key),
        )
        if changed.rowcount:
            for worker in self.workers:
                if worker.current == key:
                    worker.kill()
            self.notify(key)
        return self.get(key)

    def expire(self):
        rows = self.db.execute(
            """DELETE FROM jobs WHERE finished < ? AND id NOT IN
          (SELECT parent_id FROM jobs WHERE parent_id IS NOT NULL AND status IN ('queued','running'))
          RETURNING id""",
            (time.time() - self.retention,),
        ).fetchall()
        for row in rows:
            shutil.rmtree(self.root / row["id"], ignore_errors=True)

    async def consume(self, worker):
        try:
            while True:
                self.expire()
                row = self.db.execute(
                    "SELECT * FROM jobs WHERE status='queued' ORDER BY created,rowid LIMIT 1"
                ).fetchone()
                if not row:
                    self.wakeup.clear()
                    with suppress(TimeoutError):
                        await asyncio.wait_for(self.wakeup.wait(), 60)
                    continue
                key = worker.current = row["id"]
                engine = row["operation"].split(".")[0]
                self.db.execute(
                    "UPDATE jobs SET status='running',started=?,engine_version=? WHERE id=?",
                    (time.time(), self.engines.get(engine), key),
                )
                self.progress(key, {"stage": "starting"})
                out = self.root / key
                try:
                    if self.stored_bytes() >= self.budget:
                        raise ValueError("Artifact quota exceeded")
                    out.mkdir(mode=0o700)
                    command = {"payload": row["payload"], "out": str(out)}
                    if row["operation"] in ("openmm.resume", "openmm.frame"):
                        command["manifest"] = self.get(row["parent_id"])["artifacts"]
                    async with asyncio.timeout(self.timeout):
                        event = await worker.execute(command, self)
                except TimeoutError:
                    event = {"error": "Execution timeout"}
                except Exception as exc:
                    event = {"error": f"Worker failure: {exc}"[:600]}
                error = event.get("error")
                if error or worker.jobs >= worker.recycle:
                    await worker.stop()
                # No await between budget check and publication, even with many workers.
                size = sum(
                    info["bytes"] for info in event.get("artifacts", {}).values()
                )
                if size and self.stored_bytes() + size > self.budget:
                    error = "Artifact quota exceeded"
                    event = {}
                    size = 0
                changed = self.db.execute(
                    """UPDATE jobs SET artifact_bytes=?,status=?,summary=?,artifacts=?,error=?,finished=?,payload=NULL
                            WHERE id=? AND status='running'""",
                    (
                        size,
                        "failed" if error else "succeeded",
                        json.dumps(event.get("summary", {})),
                        json.dumps(event.get("artifacts", {})),
                        error,
                        time.time(),
                        key,
                    ),
                )
                if error or not changed.rowcount:
                    shutil.rmtree(out, ignore_errors=True)
                worker.current = None
                self.progress_by_job.pop(key, None)
                self.notify(key)
        finally:
            await worker.stop()

    async def run(self):
        async with asyncio.TaskGroup() as group:
            for worker in self.workers:
                group.create_task(self.consume(worker))

    def close(self):
        self.db.close()
        self.lock.close()

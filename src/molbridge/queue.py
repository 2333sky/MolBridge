"""Single event-loop owner. Only committed queued jobs are replayed."""

import asyncio
import fcntl
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import time
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from uuid import uuid4

from .engines import ENGINES


def available():
    engines = {}
    for name in ENGINES:
        try:
            engines[name] = version(name)
        except PackageNotFoundError:
            continue
    return engines


class Queue:
    def __init__(self, path, limit, timeout, retention):
        self.lock = open(path + ".lock", "a")
        fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.db = sqlite3.connect(path, autocommit=True)
        self.db.row_factory = sqlite3.Row
        self.db.execute("""CREATE TABLE IF NOT EXISTS jobs(
          id TEXT PRIMARY KEY, status TEXT, operation TEXT, options TEXT, input_sha256 TEXT,
          created REAL, started REAL, finished REAL, engine_version TEXT,
          payload TEXT, result TEXT, error TEXT)""")
        self.db.execute(
            "CREATE INDEX IF NOT EXISTS queue_status ON jobs(status,created)"
        )
        self.db.execute(
            """UPDATE jobs SET status='failed',error='Service interrupted',
                        finished=?,payload=NULL WHERE status='running'""",
            (time.time(),),
        )
        self.limit, self.timeout, self.retention = limit, timeout, retention
        self.process = None
        self.current = None
        self.wakeup = asyncio.Event()
        self.engines = available()

    def submit(self, task):
        count = self.db.execute(
            "SELECT count(*) FROM jobs WHERE status IN ('queued','running')"
        ).fetchone()[0]
        if count >= self.limit:
            raise OverflowError
        key = uuid4().hex
        self.db.execute(
            """INSERT INTO jobs(id,status,operation,options,input_sha256,created,payload)
                          VALUES(?,'queued',?,?,?,?,?)""",
            (
                key,
                task.operation,
                task.model_dump_json(exclude={"pdb", "operation"}),
                hashlib.sha256(
                    (
                        task.pdb if isinstance(task.pdb, str) else chr(0).join(task.pdb)
                    ).encode()
                ).hexdigest(),
                time.time(),
                task.model_dump_json(),
            ),
        )
        self.wakeup.set()
        return self.get(key)

    def get(self, key, include=False):
        fields = "id,status,operation,options,input_sha256,created,started,finished,engine_version,error"
        if include:
            fields += ",result"
        row = self.db.execute(
            f"SELECT {fields} FROM jobs WHERE id=?", (key,)
        ).fetchone()
        if row is None:
            raise KeyError
        item = dict(row)
        item["options"] = json.loads(item["options"])
        if item.get("result"):
            item["result"] = json.loads(item["result"])
        return item

    def cancel(self, key):
        changed = self.db.execute(
            """UPDATE jobs SET status='cancelled',finished=?,payload=NULL
                               WHERE id=? AND status IN ('queued','running')""",
            (time.time(), key),
        )
        if changed.rowcount and self.current == key:
            self.kill()
        return self.get(key)

    def kill(self):
        if self.process and self.process.returncode is None:
            try:
                self.process.kill()
            except ProcessLookupError:
                pass

    async def execute(self, row):
        env = os.environ.copy()
        env.pop("MOLBRIDGE_TOKEN", None)
        env.setdefault("OPENMM_CPU_THREADS", "2")
        env.setdefault("OMP_NUM_THREADS", "2")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "output.json"
            self.process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "molbridge.worker",
                str(out),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.DEVNULL,
                env=env,
            )
            try:
                if self.get(row["id"])["status"] == "cancelled":
                    return None, "Cancelled"
                await asyncio.wait_for(
                    self.process.communicate(row["payload"].encode()), self.timeout
                )
                if self.process.returncode:
                    return None, f"Worker exited with code {self.process.returncode}"
                data = json.loads(out.read_text())
                if "error" in data:
                    return None, data["error"]
                return json.dumps(data["result"]), None
            finally:
                self.kill()
                await self.process.wait()
                self.process = None

    async def run(self):
        while True:
            self.db.execute(
                "DELETE FROM jobs WHERE finished < ?", (time.time() - self.retention,)
            )
            row = self.db.execute(
                "SELECT * FROM jobs WHERE status='queued' ORDER BY created,rowid LIMIT 1"
            ).fetchone()
            if not row:
                self.wakeup.clear()
                try:
                    await asyncio.wait_for(self.wakeup.wait(), 60)
                except TimeoutError:
                    pass
                continue
            self.current = row["id"]
            engine = row["operation"].split(".")[0]
            self.db.execute(
                "UPDATE jobs SET status='running',started=?,engine_version=? WHERE id=?",
                (time.time(), self.engines.get(engine), self.current),
            )
            try:
                result, error = await self.execute(row)
            except TimeoutError:
                result, error = None, "Execution timeout"
            except Exception as exc:
                result, error = None, f"Worker failure: {type(exc).__name__}"
            self.db.execute(
                """UPDATE jobs SET status=?,result=?,error=?,finished=?,payload=NULL
                            WHERE id=? AND status='running'""",
                (
                    "failed" if error else "succeeded",
                    result,
                    error,
                    time.time(),
                    self.current,
                ),
            )
            self.current = None

    def close(self):
        self.db.close()
        self.lock.close()

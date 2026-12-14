"""One process per job. Keep native logs separate from the JSON result."""

import json
import sys
from pathlib import Path

from .engines import ENGINES
from .models import schema


def main():
    job = schema.validate_json(sys.stdin.buffer.read())
    engine = job.operation.split(".")[0]
    try:
        result = ENGINES[engine](job)
        data = json.dumps({"result": result}, allow_nan=False)
    except Exception as exc:
        data = json.dumps({"error": f"{type(exc).__name__}: {exc}"[:600]})
    Path(sys.argv[1]).write_text(data)


if __name__ == "__main__":
    main()

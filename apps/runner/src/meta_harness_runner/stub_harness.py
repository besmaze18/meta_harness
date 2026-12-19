"""The stub harness: scripted edits from a fixture, no model.

Runs inside the sandbox with the standard library only. It reads
`stub_script.json` from the inputs and applies its steps to the workspace:

    {"steps": [{"write": {"path": "a/b.py", "content": "..."}},
               {"delete": "old.py"}, {"sleep": 2}, {"fail": "message"}]}

It writes one transcript line per step. Being deterministic, it is the harness
every test drives (invariant 8) and the baseline other adapters conform to.
"""

import json
import os
import sys
import time
from pathlib import Path


def main() -> int:
    workspace = Path(os.environ.get("MH_WORKSPACE", "/workspace")).resolve()
    inputs = Path(os.environ.get("MH_INPUTS", "/inputs"))
    output = Path(os.environ.get("MH_OUTPUT", "/output"))
    script = json.loads((inputs / "stub_script.json").read_text())
    with (output / "transcript.jsonl").open("a") as transcript:

        def say(event: dict[str, object]) -> None:
            transcript.write(json.dumps({"harness": "stub", "model": None, **event}) + "\n")
            transcript.flush()

        for number, step in enumerate(script.get("steps", []), start=1):
            if "write" in step:
                target = (workspace / step["write"]["path"]).resolve()
                if workspace not in target.parents:
                    say({"turn": number, "error": "path leaves the workspace"})
                    return 2
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(step["write"]["content"])
                say({"turn": number, "action": "write", "path": step["write"]["path"]})
            elif "delete" in step:
                (workspace / step["delete"]).unlink(missing_ok=True)
                say({"turn": number, "action": "delete", "path": step["delete"]})
            elif "sleep" in step:
                say({"turn": number, "action": "sleep", "seconds": step["sleep"]})
                time.sleep(float(step["sleep"]))
            elif "fail" in step:
                say({"turn": number, "error": step["fail"]})
                return 1
        say({"turn": "end", "action": "done"})
    return 0


if __name__ == "__main__":
    sys.exit(main())

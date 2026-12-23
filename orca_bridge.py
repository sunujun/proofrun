"""Only collect Orca's local worktree metadata; never send prompts or run agents."""

import json
import os
import shutil
import subprocess
from pathlib import Path


def discover():
    exe = shutil.which("orca") or "/Applications/Orca.app/Contents/Resources/bin/orca"
    if not os.path.isabs(exe) or not os.path.isfile(exe):
        return False, []
    try:
        proc = subprocess.run(
            [
                exe,
                "worktree",
                "ps",
                "--environment",
                "local",
                "--json",
                "--limit",
                "250",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={
                k: v
                for k, v in os.environ.items()
                if k in ("HOME", "PATH", "USER", "TMPDIR", "LANG", "LOGNAME")
            },
            timeout=4,
            check=True,
        )
        payload = json.loads(proc.stdout)
        if payload.get("ok") is not True:
            return False, []
        trees = []
        for item in payload["result"]["worktrees"]:
            folder = item.get("path")
            if (
                item.get("hostId") != "local"
                or item.get("isArchived")
                or not isinstance(folder, str)
                or not Path(folder).is_absolute()
            ):
                continue
            agents = dict.fromkeys(
                a.get("agentType")
                for a in item.get("agents", [])
                if isinstance(a, dict) and isinstance(a.get("agentType"), str)
            )
            trees.append(
                {
                    "path": folder,
                    "name": item.get("displayName") or Path(folder).name,
                    "branch": str(item.get("branch") or "").removeprefix("refs/heads/"),
                    "agent": " · ".join(agents)[:100],
                    "repo": str(item.get("repo") or ""),
                }
            )
        return True, trees
    except (
        OSError,
        subprocess.SubprocessError,
        KeyError,
        AttributeError,
        ValueError,
        TypeError,
    ):
        return False, []

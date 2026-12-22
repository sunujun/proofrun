"""One-time local Apple Silicon model setup. No model Python files are downloaded."""
import hashlib
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REVISION = "73e3e38d981303bc594367cd910ea6eb48349da8"
MODEL = "mlx-community/Qwen3-0.6B-4bit"
FOLDER = ROOT / "weights"

def valid(path, info):
    if not path.is_file() or path.stat().st_size != info["size"]:
        return False
    if "lfs" in info:
        with path.open("rb") as source:
            return hashlib.file_digest(source, "sha256").hexdigest() == info["lfs"]["oid"]
    header = f"blob {info['size']}\x00".encode()
    return hashlib.sha1(header + path.read_bytes()).hexdigest() == info["oid"]

def download(info):
    name = info["path"]
    if Path(name).name != name or not name.endswith((".json", ".txt", ".safetensors")):
        return
    path = FOLDER / name
    if valid(path, info):
        return
    tmp = path.with_suffix(".part-" + path.suffix)
    subprocess.run(["curl","--proto","=https","-fsSL","--max-time","180","--retry","2","-o",str(tmp),f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{name}"],check=True)
    if not valid(tmp,info):
        raise RuntimeError("Unexpected file content for " + name)
    tmp.replace(path)
    print("Verified",name,flush=True)

if __name__ == "__main__":
    FOLDER.mkdir(exist_ok=True)
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(download, json.loads((ROOT / "files.json").read_text())))

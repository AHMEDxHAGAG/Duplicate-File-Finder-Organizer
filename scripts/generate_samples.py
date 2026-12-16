"""Create 640 deterministic files (160 contents, four copies each) by default."""
import argparse
import json
import random
from pathlib import Path
from common import ROOT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--groups", type=int, default=160)
    parser.add_argument("--copies", type=int, default=4)
    parser.add_argument("--kib", type=int, default=128)
    parser.add_argument("--output", type=Path, default=ROOT / "samples/input")
    args = parser.parse_args()
    if min(args.groups, args.copies, args.kib) < 1:
        parser.error("groups, copies, and kib must be positive")
    output = args.output.resolve()
    if output.exists() and any(output.iterdir()):
        raise SystemExit(f"Folder is not empty; samples were not overwritten: {output}")
    output.mkdir(parents=True, exist_ok=True)
    extensions = ["txt", "csv", "bin", "log", "md", ""]
    rng = random.Random(42)
    for group in range(args.groups):
        ext = extensions[group % len(extensions)]
        if ext == "bin":
            data = rng.randbytes(args.kib * 1024)
        else:
            line = f"Sample content group {group:04d}, operating systems multithreading demo.\n".encode()
            data = (line * (args.kib * 1024 // len(line) + 1))[:args.kib * 1024]
        for copy in range(args.copies):
            folder = output / f"batch_{copy:02d}" / f"set_{group % 8:02d}"
            folder.mkdir(parents=True, exist_ok=True)
            name = f"file_{group:04d}" + (f".{ext}" if ext else "")
            (folder / name).write_bytes(data)
    manifest = {
        "seed": 42, "files": args.groups * args.copies,
        "distinct_contents": args.groups,
        "duplicate_files": args.groups * (args.copies - 1),
        "bytes_per_file": args.kib * 1024,
        "duplicate_bytes": args.groups * (args.copies - 1) * args.kib * 1024,
        "total_bytes": args.groups * args.copies * args.kib * 1024,
    }
    # Keep the manifest outside the scanned folder.
    (output.parent / f"{output.name}-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Created {manifest['files']} files ({manifest['total_bytes'] / 2**20:.1f} MiB) in {output}")
    print(f"Expected: {manifest['distinct_contents']} distinct contents, {manifest['duplicate_files']} duplicates.")


if __name__ == "__main__":
    main()

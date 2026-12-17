"""Small shared helpers for the demo and verification scripts (Python stdlib only)."""
from pathlib import Path
import hashlib
import os
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def commands():
    c = ROOT / "build" / ("file_organizer.exe" if os.name == "nt" else "file_organizer")
    java_path = ROOT / "build/java-path.txt"
    java = java_path.read_text().strip() if os.name == "nt" and java_path.exists() else shutil.which("java")
    if not c.exists() or not java or not (ROOT / "build/java/FileOrganizer.class").exists():
        raise SystemExit("Build first: .\\build.ps1 on Windows, or make on Linux.")
    programs = {"C": [str(c)], "Java": [java, "-cp", str(ROOT / "build/java"), "FileOrganizer"]}
    suffix = ".exe" if os.name == "nt" else ""
    for language, binary in (("Go", f"file_organizer_go{suffix}"),
                             ("Rust", f"file_organizer_rust{suffix}"),
                             ("CGO", f"file_organizer_cgo{suffix}")):
        path = ROOT / "build" / binary
        if path.exists():
            programs[language] = [str(path)]
    return programs


def run(command, *args, check=True, input_text=None):
    result = subprocess.run(command + [str(x) for x in args], cwd=ROOT,
                            text=True, capture_output=True, input=input_text, timeout=180)
    if check and result.returncode:
        raise AssertionError(f"Command failed: {command + list(map(str, args))}\n{result.stdout}\n{result.stderr}")
    return result


def records(output):
    return [line for line in output.splitlines() if line.startswith(("DUPLICATE\t", "SUMMARY\t"))]


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def snapshot(folder):
    return {p.relative_to(folder).as_posix(): digest(p) for p in folder.rglob("*") if p.is_file()}


def category(relative):
    name = Path(relative).name
    dot = name.rfind(".")
    ext = name[dot + 1:] if dot > 0 else ""
    return ext.lower() if 1 <= len(ext) <= 16 and ext.isascii() and ext.isalnum() else "other"


def expected_records(folder):
    """Independent SHA-256 oracle, rather than either program's FNV algorithm."""
    originals = {}
    result = []
    duplicate_bytes = 0
    count = 0
    for p in sorted((p for p in folder.rglob("*") if p.is_file() and not p.is_symlink()),
                    key=lambda p: p.relative_to(folder).as_posix().encode("utf-8")):
        relative = p.relative_to(folder).as_posix()
        key = (p.stat().st_size, digest(p))
        count += 1
        if key in originals:
            result.append(f"DUPLICATE\t{originals[key]}\t{relative}\t{key[0]}")
            duplicate_bytes += key[0]
        else:
            originals[key] = relative
    result.append(f"SUMMARY\t{count}\t{count - len(originals)}\t{duplicate_bytes}\t0")
    return result


def verify_copy(source_snapshot, output):
    expected = {f"{category(name)}/{name}": value for name, value in source_snapshot.items()}
    actual = snapshot(output)
    if actual != expected:
        raise AssertionError("Organized file paths or SHA-256 contents differ from the source.")

"""Integration tests for correctness and copying safety, across all languages (C/Java/Go/Rust/CGO when built)."""
import tempfile
from pathlib import Path
from common import ROOT, commands, run, records, snapshot, expected_records, verify_copy


def main():
    programs = commands()
    assertions = 0
    link_tested = False
    (ROOT / "tmp").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="tests-", dir=ROOT / "tmp") as temp:
        base = Path(temp)
        source = base / "source with spaces"
        (source / "nested").mkdir(parents=True)
        # Empty files, same-size different content, binary data, nested duplicates,
        # uppercase extensions, dotfiles, and filenames containing spaces.
        fixtures = {
            "a.txt": b"same data\n", "nested/b.TXT": b"same data\n",
            "empty": b"", "nested/empty.dat": b"", ".hidden": b"hidden",
            "x.bin": bytes(range(256)) * 300, "nested/x copy.bin": bytes(range(256)) * 300,
            "same-size-a.csv": b"123456", "same-size-b.csv": b"654321",
            "nested/notes.md": b"unique notes", "odd.a-b": b"odd extension",
        }
        for name, data in fixtures.items():
            (source / name).write_bytes(data)
        outside = base / "outside.txt"
        outside.write_text("Do not follow this link")
        try:
            (source / "link.txt").symlink_to(outside)
            link_tested = True
        except OSError:
            pass
        expected = expected_records(source)
        before = {name: __import__("hashlib").sha256(data).hexdigest() for name, data in fixtures.items()}
        for language, command in programs.items():
            for threads in (0, 1, 2, 4):
                result = run(command, "scan", source, "--threads", threads)
                assert records(result.stdout) == expected, (language, threads, result.stdout)
                if threads:
                    counts = [int(line.split()[-2]) for line in result.stdout.splitlines() if line.startswith("Worker ")]
                    assert len(counts) == threads and sum(counts) == len(fixtures)
                assertions += 1
                output = base / f"{language}-{threads}"
                output.mkdir()
                preview = run(command, "organize", source, output, "--threads", threads)
                assert "PREVIEW\t11" in preview.stdout and not list(output.iterdir())
                assertions += 1
                run(command, "organize", source, output, "--threads", threads, "--apply")
                verify_copy(before, output)
                assertions += 1
                protected = snapshot(output)
                collision = run(command, "organize", source, output, "--apply", check=False)
                assert collision.returncode != 0 and snapshot(output) == protected
                assertions += 1
            for bad_threads in ("-1", "33", "abc", "2x"):
                assert run(command, "scan", source, "--threads", bad_threads, check=False).returncode != 0
                assertions += 1
            for bad_output in (source, source / "nested", base):
                result = run(command, "organize", source, bad_output, "--apply", check=False)
                assert result.returncode != 0
                assertions += 1
            if link_tested:
                link_output = base / f"{language}-link-output"
                (link_output / "txt").mkdir(parents=True)
                dangling = link_output / "txt/a.txt"
                missing = base / "missing-link-target.txt"
                dangling.symlink_to(missing)
                collision = run(command, "organize", source, link_output, "--apply", check=False)
                assert collision.returncode != 0 and dangling.is_symlink() and not missing.exists()
                assertions += 1
            empty = base / f"empty-{language}"
            empty.mkdir()
            assert records(run(command, "scan", empty, "--threads", 4).stdout) == ["SUMMARY\t0\t0\t0\t0"]
            assertions += 1
            assert run(command, "scan", base / "missing", check=False).returncode != 0
            assertions += 1
            menu = run(command, input_text=f"1\n{source}\n2\n0\n")
            assert "Worker 1 processed" in menu.stdout and "SUMMARY\t11\t3\t" in menu.stdout
            assertions += 1
            # Originals remain byte-for-byte unchanged after every copy and failure.
            for name, data in fixtures.items():
                assert (source / name).read_bytes() == data
            assertions += 1
            print(f"PASS {language}: scans, workers, previews, copying, collisions, validation, menu, originals")
        sample = ROOT / "samples/input"
        if sample.exists():
            expected = expected_records(sample)
            count = len(snapshot(sample))
            assert count > 500, f"Expected more than 500 samples, found {count}"
            for language, command in programs.items():
                for threads in (0, 2, 4):
                    assert records(run(command, "scan", sample, "--threads", threads, "--quiet").stdout) == expected
                    assertions += 1
            print(f"PASS sample dataset: {count} files; {'/'.join(programs)} sequential/2/4 match independent SHA-256 oracle")
    print(f"PASS: {assertions} integration checks. Link check: {'tested' if link_tested else 'skipped (OS permission)'}. ")


if __name__ == "__main__":
    main()

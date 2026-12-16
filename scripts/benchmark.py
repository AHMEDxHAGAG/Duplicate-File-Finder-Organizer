"""Measure both tasks in C/Java/Go/Rust/CGO at sequential, 2 and 4 threads; write CSV/MD/SVG."""
import argparse
import csv
from datetime import datetime, timezone
import html
import os
from pathlib import Path
import platform
import random
import statistics
import subprocess
import tempfile
import time
from common import (ROOT, commands, run, records, snapshot, expected_records, verify_copy)


def graph(path, results, metric, title):
    """A dependency-free SVG line plot with a panel for each task."""
    colors = {"C": "#1664c0", "Java": "#c94726", "Go": "#1a9850", "Rust": "#762a83", "CGO": "#008080"}
    label_dy = {"C": -10, "Java": 18, "Go": -24, "Rust": 32, "CGO": -38}
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="960" height="390" viewBox="0 0 960 390">',
           '<rect width="960" height="390" fill="white"/>',
           '<g font-family="sans-serif" font-size="13" fill="#172b43">',
           f'<text x="480" y="28" text-anchor="middle" font-size="19">{html.escape(title)}</text>']
    for panel, task in enumerate(("scan", "organize")):
        left, top, width, height = 65 + panel * 480, 75, 345, 235
        values = [r[metric] for r in results if r["task"] == task]
        maximum = max(values) * 1.15 or 1
        svg.append(f'<text x="{left}" y="55" font-size="16">{task.capitalize()}</text>')
        for step in range(6):
            y = top + height - height * step / 5
            svg.append(f'<line x1="{left}" y1="{y}" x2="{left + width}" y2="{y}" stroke="#dce3eb"/>')
            svg.append(f'<text x="{left - 8}" y="{y + 4}" text-anchor="end">{maximum * step / 5:.1f}</text>')
        for index, label in enumerate(("Sequential", "2 threads", "4 threads")):
            x = left + width * index / 2
            svg.append(f'<text x="{x}" y="{top + height + 24}" text-anchor="middle">{label}</text>')
        for language, color in colors.items():
            rows = [r for r in results if r["task"] == task and r["language"] == language]
            points = [(left + width * i / 2, top + height * (1 - r[metric] / maximum)) for i, r in enumerate(rows)]
            svg.append(f'<polyline points="{" ".join(f"{x},{y}" for x, y in points)}" fill="none" stroke="{color}" stroke-width="2"/>')
            for (x, y), row in zip(points, rows):
                svg.append(f'<circle cx="{x}" cy="{y}" r="4" fill="{color}"/>')
                svg.append(f'<text x="{x}" y="{y + label_dy.get(language, 18)}" text-anchor="middle" fill="{color}">{row[metric]:.2f}</text>')
    legend_x = 340
    for language, color in colors.items():
        svg.append(f'<text x="{legend_x}" y="375" fill="{color}">{language}</text>')
        legend_x += 120
    svg.append('</g></svg>')
    path.write_text("\n".join(svg), encoding="utf-8")


def version(command):
    try:
        result = subprocess.run(command, text=True, capture_output=True, timeout=15)
        return (result.stdout + result.stderr).strip().splitlines()[0]
    except (OSError, IndexError, subprocess.TimeoutExpired):
        return "not available"


def measure(command, task, source, threads, before, expected):
    with tempfile.TemporaryDirectory(prefix="benchmark-", dir=ROOT / "tmp") as temp:
        arguments = [task, source]
        if task == "organize":
            arguments.extend((temp, "--apply"))
        arguments.extend(("--threads", threads, "--quiet"))
        started = time.perf_counter()
        result = run(command, *arguments)
        wall_ms = (time.perf_counter() - started) * 1000
        if task == "scan":
            assert records(result.stdout) == expected, "Duplicate output is incorrect"
        else:
            verify_copy(before, Path(temp))
            assert records(result.stdout) == [f"SUMMARY\t{len(before)}\t0\t0\t{len(before)}"]
        timing = next(line for line in result.stdout.splitlines() if line.startswith("TIME\t"))
        total, prepare, work, finish = map(float, timing.split("\t")[1:])
        return dict(total_ms=total, prepare_ms=prepare, work_ms=work, finish_ms=finish,
                    process_wall_ms=round(wall_ms, 3))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=ROOT / "samples/input")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--seed", type=int, default=8904, help="Seed for the order of trials")
    parser.add_argument("--output", type=Path, default=ROOT / "results/latest",
                        help="Output folder for the new report, CSVs, and graphs")
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("repeats must be positive")
    source = args.input.resolve()
    if not source.is_dir():
        raise SystemExit("Generate samples first: python scripts/generate_samples.py")
    programs = commands()
    before = snapshot(source)
    expected = expected_records(source)
    output = args.output.resolve()
    if output.is_relative_to(source):
        parser.error("the output folder must be outside the benchmark input folder")
    output.mkdir(parents=True, exist_ok=True)
    (ROOT / "tmp").mkdir(exist_ok=True)
    raw = []
    results = []

    tasks = ("scan", "organize")
    # Warm the read and copy workloads. Each measured Java invocation still has a fresh JVM.
    for task in tasks:
        for command in programs.values():
            measure(command, task, source, 0, before, expected)
    print("Verified warm-up scans and copies for all languages.", flush=True)

    configurations = [(task, language, threads) for task in tasks for language in programs
                      for threads in (0, 2, 4)]
    measurements = {configuration: [] for configuration in configurations}
    rng = random.Random(args.seed)
    for repeat in range(1, args.repeats + 1):
        order = configurations.copy()
        rng.shuffle(order)
        for position, configuration in enumerate(order, 1):
            task, language, threads = configuration
            timings = measure(programs[language], task, source, threads, before, expected)
            measurements[configuration].append(timings)
            raw.append(dict(task=task, language=language, threads=threads, repeat=repeat,
                            order_in_round=position, **timings))
        print(f"Verified round {repeat}/{args.repeats}.", flush=True)

    for (task, language, threads), trials in measurements.items():
        medians = {name: statistics.median(trial[name] for trial in trials) for name in trials[0]}
        results.append(dict(task=task, language=language, threads=threads, **medians))
    assert snapshot(source) == before, "Source files changed"
    for row in results:
        baseline = next(r for r in results if r["task"] == row["task"] and r["language"] == row["language"] and r["threads"] == 0)
        row["speedup"] = baseline["total_ms"] / row["total_ms"]
        row["efficiency_pct"] = row["speedup"] / (row["threads"] or 1) * 100
    for filename, rows in (("raw.csv", raw), ("summary.csv", results)):
        with (output / filename).open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    graph(output / "execution-time.svg", results, "total_ms", "Median execution time (milliseconds; lower is faster)")
    graph(output / "speedup.svg", results, "speedup", "Speedup over each language's sequential baseline (higher is faster)")

    compiler = ["gcc", "--version"]
    if os.name == "nt" and Path("C:/Program Files/CodeBlocks/MinGW/bin/gcc.exe").exists():
        compiler[0] = "C:/Program Files/CodeBlocks/MinGW/bin/gcc.exe"
    lines = ["# Measured performance report", "",
             f"Generated: {datetime.now(timezone.utc).isoformat(timespec='seconds')}", "",
             "## Project and environment", "",
             "Find exact duplicate files, then batch-copy files into extension folders. "
             "All implementations use recursive traversal, FNV-1a filtering, byte verification, "
             "a shared work queue (Pthreads mutex / synchronized method / sync.Mutex), and "
             "deterministic output ordering. Windows C delegates each copy to the operating "
             "system. POSIX C, Java, Go and Rust copy file contents in 64 KiB blocks; CGO "
             "delegates hashing and copying to C helpers called from Go.", "",
             f"- OS: {platform.platform()}", f"- CPU: {platform.processor() or 'not reported'}",
             f"- Logical CPUs: {os.cpu_count()}", f"- C compiler: {version(compiler)}",
             f"- Java runtime: {version([programs['Java'][0], '-version'])}",
             f"- Go runtime: {version(['go', 'version'])}",
             f"- Rust compiler: {version(['rustc', '--version'])}",
             f"- CGO helper compiler: {version(compiler)} (Go calling C via cgo)",
             f"- Python: {platform.python_version()}",
             f"- Input: {len(before)} files, {sum(p.stat().st_size for p in source.rglob('*') if p.is_file()) / 2**20:.1f} MiB",
             f"- Verified scan summary: `{expected[-1].replace(chr(9), ' | ')}`", "",
             "## Methodology", "",
             f"Each task/language/configuration ran {args.repeats} times and the tables show medians. "
             f"Each round shuffled all configurations using a random generator seeded with {args.seed}. "
             "The raw CSV records the actual trial order. Thread count 0 runs on the main thread. "
             "The 2- and 4-thread modes run the same work. Scans identify and byte-verify duplicate files. "
             "organization copies every file into a fresh, separate destination. SHA-256 validation happens "
             "outside the measured program time, for every scan and every copied file. Cleanup is also outside timing.", "",
             "The monotonic program clock includes collection/sorting, worker creation, file processing, "
             "joins, and duplicate verification (or output-directory preparation for copying). Root-path "
             "validation and result printing are excluded. The raw CSV also records process wall time, "
             "which includes process/JVM startup and output capture. Java uses a new JVM for each run, "
             "so JIT compilation during the operation is included; C and Go are native binaries "
             "with minimal startup. All languages perform an untimed "
             "scan and copy before the shuffled rounds. Disk caching, background load, garbage collection "
             "and short run durations can affect the measurements. Timed copies use normal cached writes.", "",
             "## Measurements", "",
             "| Task | Language | Workers | Median ms | Speedup | Efficiency | Process wall ms |",
             "|---|---|---:|---:|---:|---:|---:|"]
    for row in results:
        label = "Sequential" if row["threads"] == 0 else str(row["threads"])
        efficiency = "baseline" if not row["threads"] else f"{row['efficiency_pct']:.1f}%"
        lines.append(f"| {row['task']} | {row['language']} | {label} | {row['total_ms']:.3f} | "
                     f"{row['speedup']:.3f}x | {efficiency} | {row['process_wall_ms']:.3f} |")
    lines += ["", "Speedup = sequential time / parallel time. Efficiency = speedup / workers * 100%.", "",
              "![Execution time against thread configuration](execution-time.svg)", "",
              "![Speedup against thread configuration](speedup.svg)", "",
              "## Amdahl's Law", "",
              "Estimate the serial fraction from each language's sequential phases: "
              "s = (prepare + finish) / total. The work phase is the file hashing or copying phase "
              "that workers can share. The ideal speedup is 1 / (s + (1-s)/p), with an infinite-worker "
              "limit of 1/s. Phase medians are measured independently, so their sum may differ "
              "slightly from the median total. This is an estimate, not a fitted prediction; it "
              "ignores thread overhead, I/O contention, cache effects and memory bandwidth.", "",
              "| Task | Language | Serial fraction s | Ideal 2 workers | Ideal 4 workers | Infinite-worker limit |",
              "|---|---|---:|---:|---:|---:|"]
    for row in results:
        if row["threads"]:
            continue
        s = min(1, max(0.000001, (row["prepare_ms"] + row["finish_ms"]) / row["total_ms"]))
        lines.append(f"| {row['task']} | {row['language']} | {s:.4f} | {1/(s+(1-s)/2):.3f}x | "
                     f"{1/(s+(1-s)/4):.3f}x | {1/s:.3f}x |")
    lines += ["", "For example, a serial fraction of 0.25 gives an ideal 4-worker speedup "
              "of 1 / (0.25 + 0.75/4) = 2.286x, and an infinite-worker limit of 4x.", "",
              "## Correctness and conclusions", "",
              "Every measured scan matched an independent SHA-256 oracle, including keeper paths, "
              "duplicate paths, counts and duplicate bytes. Every measured organization matched "
              "the expected relative paths and SHA-256 contents. The input snapshot was unchanged.", ""]
    for task in ("scan", "organize"):
        for language in programs:
            options = [r for r in results if r["task"] == task and r["language"] == language]
            best = min(options, key=lambda r: r["total_ms"])
            label = "sequential mode" if best["threads"] == 0 else f"{best['threads']} workers"
            lines.append(f"- {language} {task}: fastest measured configuration was {label} "
                         f"({best['total_ms']:.3f} ms, {best['speedup']:.3f}x baseline).")
        bests = {language: min(r["total_ms"] for r in results
                               if r["task"] == task and r["language"] == language)
                 for language in programs}
        overall = min(bests, key=bests.get)
        detail = "; ".join(f"best {language} time {value:.3f} ms" for language, value in bests.items())
        lines.append(f"- {task.capitalize()} comparison: {detail}; fastest overall is {overall} "
                     f"({bests[overall]:.3f} ms).")
    lines += ["", "More workers need not be faster: preparation and duplicate verification remain "
              "serial, while copying shares one storage device. These measurements describe this "
              "machine and dataset; they do not establish that one language is universally faster. "
              "The simple duplicate-group search is O(n^2) in metadata comparisons, which is suitable "
              "for this teaching dataset but can limit very large scans.", "",
              "The source PDF asks for lecturer approval of the proposed idea. This project supplies "
              "the proposal and evidence; lecturer approval is an external submission step.", ""]
    (output / "REPORT.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"Saved measured report, CSVs and graphs to {output}")


if __name__ == "__main__":
    main()

# Measured performance report

Generated: 2026-12-16T21:46:32+00:00

## Project and environment

Find exact duplicate files, then batch-copy files into extension folders. Both implementations use recursive traversal, FNV-1a filtering, byte verification, a shared work queue, and deterministic output ordering. Windows C delegates each copy to the operating system. POSIX C and Java copy file contents in 64 KiB blocks.

- OS: Windows-10-10.0.26300-SP0
- CPU: Intel64 Family 6 Model 154 Stepping 3, GenuineIntel
- Logical CPUs: 12
- C compiler: gcc.exe (x86_64-posix-seh-rev0, Built by MinGW-W64 project) 8.1.0
- Java runtime: openjdk version "17.0.17" 2025-10-21 LTS
- Python: 3.11.0
- Input: 640 files, 80.0 MiB
- Verified scan summary: `SUMMARY | 640 | 480 | 62914560 | 0`

## Methodology

Each task/language/configuration ran 3 times and the tables show medians. Each round shuffled all configurations using a random generator seeded with 8904. The raw CSV records the actual trial order. Thread count 0 runs on the main thread. The 2- and 4-thread modes run the same work. Scans identify and byte-verify duplicate files. organization copies every file into a fresh, separate destination. SHA-256 validation happens outside the measured program time, for every scan and every copied file. Cleanup is also outside timing.

The monotonic program clock includes collection/sorting, worker creation, file processing, joins, and duplicate verification (or output-directory preparation for copying). Root-path validation and result printing are excluded. The raw CSV also records process wall time, which includes process/JVM startup and output capture. Java uses a new JVM for each run, so JIT compilation during the operation is included. Both languages perform an untimed scan and copy before the shuffled rounds. Disk caching, background load, garbage collection and short run durations can affect the measurements. Timed copies use normal cached writes.

## Measurements

| Task | Language | Workers | Median ms | Speedup | Efficiency | Process wall ms |
|---|---|---:|---:|---:|---:|---:|
| scan | C | Sequential | 182.408 | 1.000x | baseline | 197.906 |
| scan | C | 2 | 118.793 | 1.536x | 76.8% | 133.475 |
| scan | C | 4 | 86.993 | 2.097x | 52.4% | 102.468 |
| scan | Java | Sequential | 311.773 | 1.000x | baseline | 442.252 |
| scan | Java | 2 | 227.814 | 1.369x | 68.4% | 360.320 |
| scan | Java | 4 | 193.981 | 1.607x | 40.2% | 323.466 |
| organize | C | Sequential | 458.037 | 1.000x | baseline | 479.330 |
| organize | C | 2 | 371.392 | 1.233x | 61.7% | 388.224 |
| organize | C | 4 | 403.042 | 1.136x | 28.4% | 419.587 |
| organize | Java | Sequential | 722.667 | 1.000x | baseline | 870.364 |
| organize | Java | 2 | 484.925 | 1.490x | 74.5% | 593.136 |
| organize | Java | 4 | 478.775 | 1.509x | 37.7% | 602.723 |

Speedup = sequential time / parallel time. Efficiency = speedup / workers * 100%.

![Execution time against thread configuration](execution-time.svg)

![Speedup against thread configuration](speedup.svg)

## Amdahl's Law

Estimate the serial fraction from each language's sequential phases: s = (prepare + finish) / total. The work phase is the file hashing or copying phase that workers can share. The ideal speedup is 1 / (s + (1-s)/p), with an infinite-worker limit of 1/s. Phase medians are measured independently, so their sum may differ slightly from the median total. This is an estimate, not a fitted prediction; it ignores thread overhead, I/O contention, cache effects and memory bandwidth.

| Task | Language | Serial fraction s | Ideal 2 workers | Ideal 4 workers | Infinite-worker limit |
|---|---|---:|---:|---:|---:|
| scan | C | 0.3386 | 1.494x | 1.984x | 2.953x |
| scan | Java | 0.4190 | 1.409x | 1.772x | 2.387x |
| organize | C | 0.0862 | 1.841x | 3.178x | 11.596x |
| organize | Java | 0.4972 | 1.336x | 1.605x | 2.011x |

For example, a serial fraction of 0.25 gives an ideal 4-worker speedup of 1 / (0.25 + 0.75/4) = 2.286x, and an infinite-worker limit of 4x.

## Correctness and conclusions

Every measured scan matched an independent SHA-256 oracle, including keeper paths, duplicate paths, counts and duplicate bytes. Every measured organization matched the expected relative paths and SHA-256 contents. The input snapshot was unchanged.

- C scan: fastest measured configuration was 4 workers (86.993 ms, 2.097x baseline).
- Java scan: fastest measured configuration was 4 workers (193.981 ms, 1.607x baseline).
- Scan comparison: best C time 86.993 ms; best Java time 193.981 ms.
- C organize: fastest measured configuration was 2 workers (371.392 ms, 1.233x baseline).
- Java organize: fastest measured configuration was 4 workers (478.775 ms, 1.509x baseline).
- Organize comparison: best C time 371.392 ms; best Java time 478.775 ms.

More workers need not be faster: preparation and duplicate verification remain serial, while copying shares one storage device. These measurements describe this machine and dataset; they do not establish that one language is universally faster. The simple duplicate-group search is O(n^2) in metadata comparisons, which is suitable for this teaching dataset but can limit very large scans.

The source PDF asks for lecturer approval of the proposed idea. This project supplies the proposal and evidence; lecturer approval is an external submission step.

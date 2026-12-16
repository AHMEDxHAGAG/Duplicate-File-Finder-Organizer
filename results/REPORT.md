# Measured performance report

Generated: 2026-12-16T20:12:47+00:00

## Project and environment

Find exact duplicate files, then batch-copy files into extension folders. Both implementations use the same traversal, FNV-1a filtering, byte verification, shared work queue, 64 KiB buffers, and deterministic output ordering.

- OS: Windows-10-10.0.26300-SP0
- CPU: Intel64 Family 6 Model 154 Stepping 3, GenuineIntel
- Logical CPUs: 12
- C compiler: gcc.exe (x86_64-posix-seh-rev0, Built by MinGW-W64 project) 8.1.0
- Java runtime: openjdk version "17.0.17" 2025-10-21 LTS
- Python: 3.11.0
- Input: 640 files, 80.0 MiB
- Verified scan summary: `SUMMARY | 640 | 480 | 62914560 | 0`

## Methodology

Each task/language/configuration was run 3 times; the table uses the median. Thread count 0 is a genuine sequential baseline, without worker creation or queue locking. The 2- and 4-thread modes run the same work. Scans identify and byte-verify duplicate files; organization copies every file into a fresh, separate destination. SHA-256 validation happens outside the measured program time, for every scan and every copied file. Cleanup is also outside timing.

The monotonic program clock includes collection/sorting, worker creation, file processing, joins, and duplicate verification (or output-directory preparation for copying). Root-path validation and result printing are excluded. The raw CSV also records process wall time, which includes process/JVM startup and output capture. Java uses a new JVM for each run, so JIT compilation during the operation is included; these are short-lived command runs, not a steady-state JVM benchmark. A preliminary scan warms filesystem caches. Runs use fixed order and cached input; disk caching, background load, garbage collection and short run durations can affect the measurements. Copies are not fsynced to durable storage.

## Measurements

| Task | Language | Workers | Median ms | Speedup | Efficiency | Process wall ms |
|---|---|---:|---:|---:|---:|---:|
| scan | C | Sequential | 162.774 | 1.000x | baseline | 171.367 |
| scan | C | 2 | 108.690 | 1.498x | 74.9% | 117.818 |
| scan | C | 4 | 77.545 | 2.099x | 52.5% | 86.901 |
| scan | Java | Sequential | 269.122 | 1.000x | baseline | 388.762 |
| scan | Java | 2 | 208.421 | 1.291x | 64.6% | 326.779 |
| scan | Java | 4 | 187.029 | 1.439x | 36.0% | 297.326 |
| organize | C | Sequential | 684.503 | 1.000x | baseline | 712.310 |
| organize | C | 2 | 602.505 | 1.136x | 56.8% | 696.097 |
| organize | C | 4 | 544.164 | 1.258x | 31.4% | 613.084 |
| organize | Java | Sequential | 537.452 | 1.000x | baseline | 637.817 |
| organize | Java | 2 | 489.577 | 1.098x | 54.9% | 596.047 |
| organize | Java | 4 | 411.373 | 1.306x | 32.7% | 512.617 |

Speedup = sequential time / parallel time. Efficiency = speedup / workers * 100%.

![Execution time against thread configuration](execution-time.svg)

![Speedup against thread configuration](speedup.svg)

## Amdahl's Law

Estimate the serial fraction from each language's sequential phases: s = (prepare + finish) / total. The work phase is the file hashing or copying phase that workers can share. The ideal speedup is 1 / (s + (1-s)/p), with an infinite-worker limit of 1/s. Phase medians are measured independently, so their sum may differ slightly from the median total. This is an estimate, not a fitted prediction; it ignores thread overhead, I/O contention, cache effects and memory bandwidth.

| Task | Language | Serial fraction s | Ideal 2 workers | Ideal 4 workers | Infinite-worker limit |
|---|---|---:|---:|---:|---:|
| scan | C | 0.3198 | 1.515x | 2.041x | 3.127x |
| scan | Java | 0.4227 | 1.406x | 1.763x | 2.365x |
| organize | C | 0.0605 | 1.886x | 3.386x | 16.535x |
| organize | Java | 0.5576 | 1.284x | 1.497x | 1.793x |

For example, a serial fraction of 0.25 gives an ideal 4-worker speedup of 1 / (0.25 + 0.75/4) = 2.286x, and an infinite-worker limit of 4x.

## Correctness and conclusions

Every measured scan matched an independent SHA-256 oracle, including keeper paths, duplicate paths, counts and duplicate bytes. Every measured organization matched the expected relative paths and SHA-256 contents. The input snapshot was unchanged.

- C scan: fastest measured configuration was 4 workers (77.545 ms, 2.099x baseline).
- Java scan: fastest measured configuration was 4 workers (187.029 ms, 1.439x baseline).
- Scan comparison: best C time 77.545 ms; best Java time 187.029 ms.
- C organize: fastest measured configuration was 4 workers (544.164 ms, 1.258x baseline).
- Java organize: fastest measured configuration was 4 workers (411.373 ms, 1.306x baseline).
- Organize comparison: best C time 544.164 ms; best Java time 411.373 ms.

More workers need not be faster: preparation and duplicate verification remain serial, while copying shares one storage device. These measurements describe this machine and dataset; they do not establish that one language is universally faster. The simple duplicate-group search is O(n^2) in metadata comparisons, which is suitable for this teaching dataset but can limit very large scans.

The source PDF asks for lecturer approval of the proposed idea. This project supplies the proposal and evidence; lecturer approval is an external submission step.

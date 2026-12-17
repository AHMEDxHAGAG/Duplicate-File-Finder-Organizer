# Duplicate File Finder and Batch Organizer

A simple Operating Systems multithreading project, implemented **independently in C, Java, Go, and Rust, plus a Go+C hybrid via cgo**. Everything runs in the terminal; no GUI or application framework is needed.

- Find duplicate files by **contents**, including copies with different names.
- Preview and batch-copy files into folders by extension (`txt`, `bin`, etc.).
- Choose sequential execution, 2 workers, or 4 workers.
- See how many files each worker processed.
- Compare measured runtime, speedup, efficiency, and Amdahl's Law estimates.

## Start on this Windows computer

Open a terminal in this project folder:

```powershell
.\build.cmd
.\run.cmd c
```

For the independent Java, Go, and Rust versions, and the cgo hybrid:

```powershell
.\run.cmd java
.\run.cmd go
.\run.cmd rust
.\run.cmd cgo
```

The Go build needs the [Go toolchain](https://go.dev/dl/) (`go build`, with a C compiler for cgo), and the Rust build needs [Cargo](https://www.rust-lang.org/tools/install). `build.ps1` skips each of those builds with a warning when its toolchain is not installed, and the Python test/benchmark scripts then include only the languages whose binaries were built.

The `.cmd` launchers handle this computer's PowerShell script policy for that process. They do not change the system policy. The build script detects the installed CodeBlocks GCC/Pthreads compiler and JDK. Elsewhere, install GCC with POSIX Pthreads and a JDK 8 or newer; set `JAVA_HOME` if necessary.

The menu is deliberately small:

```text
+--------------------------------------+
| FILE FINDER + ORGANIZER  /  C         |  (`/  JAVA`, `/  GO`, `/  RUST`, `/  CGO` in the other versions)
+--------------------------------------+
  1  Find duplicates
  2  Preview / copy files by extension
  0  Exit

Choice: 1
Source folder: samples/input
Workers (0 = sequential, 2 or 4 recommended): 4
```

Use `0` workers for the **sequential baseline**. This mode processes files directly on the main thread. Positive counts create that number of actual worker threads.

For organization, first create a separate output folder:

```powershell
New-Item -ItemType Directory -Force samples/organized
.\run.cmd c
```

Choose `2`, enter `samples/input`, a worker count, and `samples/organized`. The program prints the plan, then asks you to type `COPY`. Originals are preserved. Use a new/empty output folder for each copy run.

## The 640 sample files

`samples/input/` already contains **640 files**, spread across four batches and nested subfolders:

| Property | Expected value |
|---|---:|
| Files | 640 |
| Distinct contents | 160 |
| Copies of each content | 4 |
| Extra duplicate files | 480 |
| Size of each file | 128 KiB |
| Total input | 80 MiB |
| Bytes in extra copies | 62,914,560 (60 MiB) |

The generator includes text, CSV-style data, binary data, logs, Markdown, and files without extensions. Each `batch_00` file has identical copies in the other three batches. The manifest is outside the scanned input directory.

To create another dataset without replacing this one:

```powershell
py -3 scripts/generate_samples.py --output samples/another-input
```

Python scripts require **Python 3.11 or newer**, with no extra packages. On this computer, if `py` is unavailable, use:

```powershell
& 'C:\Program Files\Python311\python.exe' scripts/test_project.py
```

The generator refuses to overwrite a nonempty folder. Its defaults are 160 groups times 4 copies. You can adjust `--groups`, `--copies`, and `--kib`.

## Direct terminal commands

These use the same code as the interactive menu, and make repeatable comparisons easy:

```powershell
.\run.cmd c scan samples/input --threads 0
.\run.cmd c scan samples/input --threads 2
.\run.cmd c scan samples/input --threads 4
.\run.cmd java scan samples/input --threads 0
.\run.cmd java scan samples/input --threads 2
.\run.cmd java scan samples/input --threads 4
.\run.cmd go scan samples/input --threads 0
.\run.cmd go scan samples/input --threads 2
.\run.cmd go scan samples/input --threads 4
.\run.cmd rust scan samples/input --threads 4
.\run.cmd cgo scan samples/input --threads 4

# Preview only:
.\run.cmd java organize samples/input samples/organized --threads 4

# Apply the copy plan:
.\run.cmd java organize samples/input samples/organized --threads 4 --apply
.\run.cmd go organize samples/input samples/organized --threads 4 --apply
```

For example, `batch_01/set_00/file_0000.txt` is copied to `txt/batch_01/set_00/file_0000.txt` under the output folder. Keeping the relative subfolders avoids collisions between files with the same name. Extension matching ignores ASCII case; hidden files and missing/unusual extensions go to `other`.

## Tests and performance report

```powershell
py -3 scripts/test_project.py
py -3 scripts/benchmark.py
```

The benchmark runs **both tasks** in every built language (C, Java, Go, Rust, and CGO) with sequential, 2-worker, and 4-worker execution. It warms up scans and copies, then verifies every trial across three shuffled rounds. Use `--seed` to reproduce the trial order. New measurements go to `results/latest/` by default, and `--output` selects a different folder.

- [Windows C copy optimization and before/after measurements](results/WINDOWS_COPY.md)
- [Windows rerun with shuffled scan and copy trials](results/interleaved-windows/REPORT.md)
- [Original benchmark report, calculations and conclusions](results/REPORT.md)
- [Raw trials](results/raw.csv) and [median results](results/summary.csv)
- [Execution-time graph](results/execution-time.svg) and [speedup graph](results/speedup.svg)
- [How the code and threads work](docs/HOW_IT_WORKS.md)
- [Short project proposal](docs/PROPOSAL.md)

The formatted submission report follows the supplied AAST template and includes the six team members, methodology, recorded results, calculations, graphs and conclusions: [Updated PDF with CachyOS and Windows results](output/pdf/Duplicate-File-Finder-Cross-Device-Report.pdf). The editable source is in [report/](report/README.md). All 640 sample files are included in the repository. To generate the report-source ZIP and complete submission ZIP in `output/`, run `py -3 scripts/package_submission.py`.

Output lines are tab-separated. `DUPLICATE` contains keeper path, duplicate path and byte size. `SUMMARY` contains file count, extra duplicate count, duplicate bytes and copied file count. `TIME` contains total, preparation, worker processing and finishing times in milliseconds. `--quiet` hides worker descriptions and copy plans while retaining results and timings.

## Linux / WSL

Install GCC, Pthreads development support, a JDK, Go, Rust (Cargo), Make, and Python 3.11+. Then:

```bash
make
./build/file_organizer
java -cp build/java FileOrganizer
./build/file_organizer_go
./build/file_organizer_rust
./build/file_organizer_cgo
make samples     # Only if samples/input is absent or empty.
make test
make benchmark
```

## Project files

```text
c/file_organizer.c          Complete C version (POSIX Pthreads)
java/FileOrganizer.java    Complete independent Java version (Thread)
go/file_organizer.go       Complete independent Go version (goroutines, sync.Mutex/WaitGroup)
rust/src/main.rs           Complete independent Rust version (std::thread::scope, Mutex queue)
cgo/file_organizer.go      Go+cgo hybrid: Go orchestration, C helpers in cgo/hash.c do hashing/copying
scripts/generate_samples.py
scripts/test_project.py
scripts/benchmark.py
docs/HOW_IT_WORKS.md       Code explanation and thread concepts
docs/PROPOSAL.md           Submission proposal
results/                  Actual measurements and graphs
samples/input/             640 generated files
```

Both sequential and parallel modes live in each language's single source file so the file-processing algorithm stays identical. Python is only used for dataset generation, testing and performance reporting.

## Scope

This is a teaching project: a lock-protected queue and a simple duplicate search, with no database, JNI, thread framework or dependencies. Work on an unchanged source folder during a run. Filesystem permissions are respected; errors return a nonzero exit status.

The organizer copies files and never removes duplicates or overwrites an existing output file. Completed copies remain if a later file fails. Source/output folders must already exist and must be separate, with neither inside the other. Symbolic links and Windows reparse points are skipped by the C collector; Java uses a walk without following symbolic links, Go's `WalkDir` likewise never follows them, and the Rust collector skips symlinked entries explicitly. Do not modify directory links while a run is in progress.

For reliable Windows cross-language comparisons, use ASCII paths as in the supplied dataset. C uses the Windows narrow-character filesystem API. Windows paths must fit the platform's supported path length, and C caps path buffers at 4096 bytes. Names containing tabs or newlines are rejected to preserve the result format. The Windows C copy API can retain file attributes and timestamps. POSIX C, Java, Go, and Rust copy the file contents; the cgo version delegates hashing and copying to its C helpers, which copy the file contents the same way. The duplicate metadata search is O(n²), intentionally simple for this dataset.

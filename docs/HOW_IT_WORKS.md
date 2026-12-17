# How the project works

## The idea in one minute

Imagine 640 files waiting on a desk. In sequential mode, one person handles every file. In parallel mode, two or four people share the work. They briefly lock the job list to take the next file, then release it while working.

The C, Java, Go, and Rust programs do the same work independently. C uses POSIX Pthreads; Java uses ordinary `Thread` objects; Go uses goroutines guarded by a `sync.Mutex` queue and joined with a `sync.WaitGroup`; Rust uses scoped threads (`std::thread::scope`) with a `Mutex<usize>` queue. The cgo program is a hybrid: it reuses the Go orchestration but delegates hashing and copying to C helpers called through cgo. No program calls another (except cgo calling its own C helpers).

## 1. Collect the files

The main thread walks the source folder, records regular files and their sizes, and sorts their relative paths. Sorting gives every implementation the same result order and the same keeper file for each duplicate group.

This preparation happens once, before workers start. The file list is then fixed for the duration of the task.

## 2. Choose sequential or parallel execution

`--threads 0` runs an ordinary loop on the main thread:

```text
for every file:
    process that file
```

It creates no worker threads and does not lock the job queue. This is the sequential baseline required by the assignment. `--threads 1` creates one worker and is a different configuration.

`--threads 2` or `--threads 4` creates that many worker threads. Each worker repeats:

```text
lock the queue
take the next file index
advance the shared index
unlock the queue

if there is no file left: stop
process the claimed file
increase this worker's own completed count
```

The worker loop is `worker_main()` in C, `Worker.run()` in Java, and the goroutine closure in Go's `file_organizer.go`. This is dynamic work sharing: faster workers can take more jobs instead of waiting for a fixed chunk to finish.

## 3. Why the lock matters

The shared `next_file` / `next` variable identifies the next job. Without a lock, two workers could read the same index before either increments it. Both could process the same file, leaving another file unprocessed.

The C critical section is:

```c
pthread_mutex_lock(&queue_lock);
size_t index = next_file++;
pthread_mutex_unlock(&queue_lock);
```

The Java equivalent is:

```java
synchronized int take() { return next++; }
```

The Go equivalent is:

```go
func (q *workQueue) take() int {
	q.mu.Lock()
	index := q.nextFile
	q.nextFile++
	q.mu.Unlock()
	return index
}
```

Only one thread at a time can execute either critical section. The lock protects the entire read-and-increment operation.

The lock is released **before hashing or copying**. Holding it throughout file processing would make workers wait for one another and largely serialize the work.

Each worker owns the result for the file it claimed. Workers never modify the same file result, and each has its own byte buffer and completed counter. These values need no shared counter lock.

## 4. How duplicate detection works

Each worker reads its file in 64 KiB blocks and calculates a 64-bit **FNV-1a fingerprint**:

```text
start with a fixed 64-bit value
for each byte:
    hash = hash XOR byte
    hash = hash * fixed prime, keeping the low 64 bits
```

C uses unsigned `uint64_t` and Go uses unsigned `uint64`; Java's `long` multiplication wraps to the same 64 bits, and `byte & 255` treats each byte as unsigned. Thus all of them compute the same fingerprint (Rust uses wrapping `u64` arithmetic, and cgo computes it in its C helper).

The hash is a filter, not proof of equality. After the workers finish, the main thread checks earlier files with the same size and fingerprint and compares their bytes. Only equal contents are reported as duplicates. An empty file can be a duplicate of another empty file. Same-size files with different bytes remain distinct.

The first equal file in sorted order becomes the keeper. For example:

```text
notes.txt:             hello
backup/copy.txt:       hello
different.txt:         world
```

There are three files, two distinct contents, and **one extra duplicate copy**. The actual keeper depends on sorted relative paths, rather than creation time. The program reports the paths; it does not delete either copy.

The grouping loop is intentionally a simple O(n²) search over metadata. It is easy to explain and sufficient for the supplied 640-file project. A large production finder would index candidates by size and hash instead.

## 5. How batch organization works

The program first prints a plan. In the menu, type `COPY` to execute it; in direct commands, pass `--apply`.

```text
Source:       batch_02/set_03/file_0011.md
Destination:  md/batch_02/set_03/file_0011.md
```

The main thread creates the necessary output subfolders. Workers then use the same queue to copy different files. Output files are created exclusively, so existing files cannot be overwritten. Keeping the original relative paths prevents same-name files in different subfolders from colliding. Files without a suitable extension go into `other`.

On Windows, the C worker copies each file to a temporary path using `CopyFileExA`, checks its size, and renames it into place without replacing an existing destination. This also protects dangling links. The Windows API can preserve file attributes, timestamps, and alternate streams. The POSIX C, Java, Go, and Rust implementations copy file contents using 64 KiB blocks; so does the cgo version's C helper.

The source and output folders must be separate. Every source file, including duplicate copies, is preserved and copied. Organization is a separate operation from duplicate detection; this keeps both tasks easy to understand and measure.

## 6. Why join is necessary

Creating a worker lets it run concurrently; it does not wait for completion.

The main thread waits with:

```c
pthread_join(handles[i], NULL);
```

or:

```java
worker.join();
```

or, in Go:

```go
wg.Wait()
```

Only after every join does the main thread inspect results, verify duplicates, and display completed counts. Joining also establishes the required visibility of worker writes, including Java's happens-before relationship between a completed thread and its successful join, Go's guarantee that `Wait` returns after the grouped goroutines finish, and Rust's scoped threads, which are joined automatically when the scope ends.

There is no busy-wait loop. Only the short job-claim critical section can block workers on one another. File I/O happens outside it.

## 7. Concepts demonstrated

| Concept | Where to see it |
|---|---|
| Sequential baseline | `threads == 0` / `threadCount == 0` branch (all three languages) |
| Thread creation | `pthread_create()` / `Worker.start()` / `go func` (goroutine) / `thread::scope` spawn |
| Concurrent tasks | Hashing or copying separate files |
| Shared data | Fixed file list and next-job index |
| Race condition prevention | Queue mutex / synchronized `take()` / `sync.Mutex` in `take()` / `Mutex` queue in Rust |
| Critical section | Claiming and advancing the next-job index |
| Per-thread data | Read buffer and completed counter |
| Work distribution | Workers repeatedly claim available jobs |
| Waiting for completion | `pthread_join()` / `join()` / `sync.WaitGroup.Wait()` / end of `thread::scope` |
| Serial portion | Folder collection, preparation and duplicate verification |
| Performance limits | Speedup, efficiency and Amdahl's Law |

Thread execution order and individual job counts can change between runs. The total number processed and duplicate/copy results must stay the same. A very small input may leave some workers with zero jobs.

## 8. Timing and calculations

All programs use monotonic clocks: `clock_gettime(CLOCK_MONOTONIC)` on POSIX / `QueryPerformanceCounter` on Windows, Java `System.nanoTime()`, Go's `time.Now()` (which carries a monotonic reading), and Rust's `std::time::Instant`.

They measure:

1. **Prepare:** collect and sort files; for copying, resolve the output path and create subfolders.
2. **Work:** run the sequential loop or create, run and join workers.
3. **Finish:** check worker results and, for scans, group and byte-verify duplicates.

Total program time covers those phases. Root validation happens before timing. Duplicate results, worker counts and timing lines are printed afterward. Run benchmarks with `--quiet` to suppress the copy-plan output during preparation.

Process wall time is measured separately by the benchmark, including executable/JVM startup and captured output. Compare like-for-like metrics: program time with program time, or process wall time with process wall time.

If sequential time is 100 ms and 4-worker time is 50 ms:

```text
Speedup    = 100 / 50 = 2x
Efficiency = 2 / 4 * 100% = 50%
```

More threads can be slower. Thread startup costs time, directory preparation stays serial, and workers share disk and memory bandwidth. Duplicate verification also remains serial.

## 9. Amdahl's Law

If fraction `s` of the sequential work must stay serial, ideal speedup with `p` workers is:

```text
S(p) = 1 / (s + (1 - s) / p)
```

For `s = 0.25` and `p = 4`:

```text
S(4) = 1 / (0.25 + 0.75 / 4) = 2.286x
S(infinite) = 1 / 0.25 = 4x
```

The benchmark estimates `s` from the sequential preparation and finishing phases. The measured speedup can differ because that ideal formula excludes worker overhead and resource contention. See [the actual report](../results/REPORT.md) for calculations using the measured phases.

## 10. How correctness is checked

The tests build a small dataset with known duplicates, empty files, same-size different contents, binary bytes, spaces and nested folders. They check every built language (C, Java, Go, Rust, and CGO) in sequential, 1-worker, 2-worker and 4-worker modes. They also test previews, copying, existing output protection, bad inputs, source/output overlap, the interactive menu and unchanged originals.

For the 640-file dataset, an independent Python **SHA-256 oracle** determines expected duplicate paths and counts. Every measured scan must match it. Every measured copy must have exactly the expected paths and SHA-256 contents. Validation and temporary-output cleanup are outside the measured program time.

The default dataset should report:

```text
SUMMARY  640  480  62914560  0
         files extra-copies duplicate-bytes copied-files
```

The sample files are generated deterministically. The recorded measurements, raw trials, graphs and environment are in `results/`.

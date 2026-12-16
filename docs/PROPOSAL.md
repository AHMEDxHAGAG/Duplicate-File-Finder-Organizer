# Project proposal

**Title:** Duplicate File Finder and Batch Organizer: C/Pthreads and Java Threads

**Problem:** Download folders and project folders can contain repeated content and mixed file types. A terminal application can find duplicate copies and organize files into folders by extension.

**Application:** Recursively list regular files. For duplicate detection, calculate each file's FNV-1a fingerprint and size, then verify potential duplicates byte for byte. For organization, preview a plan and copy files into extension folders while retaining their relative subfolders. Preserve all source files.

**Why multithreading may help:** Fingerprinting and copying different files are independent tasks. Several workers can process separate files concurrently. Hashing may use several CPU cores, and file access can overlap. Disk bandwidth, serial directory traversal, result verification, and thread overhead limit the benefit. Speedup must be measured rather than assumed.

**Implementations:** Two independent programs with the same behavior, one using POSIX Pthreads in C and one using Java `Thread`. Each has a true sequential mode and selectable worker counts, including 2 and 4.

**Work division and synchronization:** All workers share a sorted list of files and an index for the next unclaimed job. A mutex in C, or a synchronized method in Java, protects the index. Each worker processes its own file outside the lock. The main thread joins workers before reading their results.

**Experiment:** Use the same 640-file, 80 MiB dataset in both languages. Run sequential, 2-worker and 4-worker configurations three times for both scanning and organizing. Verify duplicate results against independent SHA-256 results and verify copied paths and contents. Record raw trials, median times, speedup, efficiency, graphs, and an Amdahl's Law estimate.

**Deliverables:** Source code, terminal menus, sample files and generator, correctness tests, explanation, recorded measurements, graphs, and the report in `results/REPORT.md`.

The assignment states that the chosen idea is subject to lecturer approval. This proposal is ready for that submission.

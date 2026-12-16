# Windows C copy performance follow-up

The C organizer now delegates each Windows copy to [`CopyFileExA`](https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-copyfileexa). It copies into a temporary directory on the destination volume, verifies the resulting file size, and renames the file into place without replacing an existing destination. The C scanner, worker queue, POSIX copy path, and Java code still use their original implementations.

The original [benchmark report](REPORT.md) and PDF record the original C implementation. This follow-up compares builds on the same Windows machine using 640 files of 128 KiB (80 MiB total). Both C builds used MinGW-w64 GCC 8.1.0 with the same build flags. Java used OpenJDK 17.0.17. Five rounds each shuffled nine configurations using seed 8904. Each configuration used a fresh output directory. The internal total includes preparation, file copying, and completion. The copy phase also includes worker creation and joins in parallel mode. The test verified every destination path and SHA-256 digest outside the timing interval and checked that the source files were unchanged.

A separate experiment tested a manual `ReadFile`/`WriteFile` loop. At four workers its median was 671.797 ms compared with 590.450 ms for the original C build in the same experiment, so that change was discarded. The measurements compare copy implementations on this system and cannot isolate filesystem filters or establish an antivirus cause.

| Workers | Original C total | Updated C total | Java total | Original C copy phase | Updated C copy phase | Java copy phase |
|---|---:|---:|---:|---:|---:|---:|
| Sequential | 697.565 ms | 407.776 ms | 615.367 ms | 655.036 ms | 361.430 ms | 252.514 ms |
| 2 | 538.908 ms | 351.876 ms | 520.989 ms | 499.670 ms | 312.363 ms | 165.307 ms |
| 4 | 473.151 ms | 414.425 ms | 498.685 ms | 428.244 ms | 374.182 ms | 153.400 ms |

The updated C build had a lower median total at every tested worker count. Two workers performed best for the updated build. They reduced the total by 34.7% from the original C build's two-worker median and finished 1.42 times as fast as Java's best configuration. Java had a shorter copy phase at each worker count. Faster preparation gave the updated C build lower overall times on this dataset.

All 62 integration checks passed on Windows, including the test that leaves an existing dangling destination link and its target untouched. All 45 measured trials passed file content and path verification. [Raw timing data](windows-copy-trials.csv)

#define _POSIX_C_SOURCE 200809L

#include "hash.h"

#include <stdio.h>
#include <stdint.h>
#include <fcntl.h>
#include <unistd.h>

#define BUFFER_SIZE 65536

int fnv1a_hash_file(const char *path, uint64_t *out_hash, uint64_t *out_bytes) {
    unsigned char buffer[BUFFER_SIZE];
    FILE *in = fopen(path, "rb");
    if (!in) return 0;
    /* FNV-1a is only a candidate filter. Callers byte-verify duplicates. */
    uint64_t hash = UINT64_C(14695981039346656037), bytes = 0;
    size_t n;
    while ((n = fread(buffer, 1, sizeof(buffer), in)) > 0) {
        bytes += n;
        for (size_t i = 0; i < n; i++) {
            hash ^= buffer[i];
            hash *= UINT64_C(1099511628211);
        }
    }
    int ok = !ferror(in);
    if (fclose(in) != 0) ok = 0;
    if (out_hash) *out_hash = hash;
    if (out_bytes) *out_bytes = bytes;
    return ok ? 1 : 0;
}

int copy_file_exclusive(const char *src, const char *dst, uint64_t expected_bytes) {
    unsigned char buffer[BUFFER_SIZE];
    FILE *in = fopen(src, "rb");
    if (!in) return 0;
    /* O_EXCL: never overwrite, and never follow an existing (even dangling)
     * symbolic link at the destination. */
    int fd = open(dst, O_WRONLY | O_CREAT | O_EXCL, 0666);
    if (fd < 0) { fclose(in); return 0; }
    FILE *out = fdopen(fd, "wb");
    if (!out) { close(fd); fclose(in); remove(dst); return 0; }
    size_t n;
    uint64_t bytes = 0;
    int ok = 1;
    while ((n = fread(buffer, 1, sizeof(buffer), in)) > 0) {
        if (fwrite(buffer, 1, n, out) != n) { ok = 0; break; }
        bytes += n;
    }
    if (ferror(in)) ok = 0;
    if (fclose(in) != 0) ok = 0;
    if (fclose(out) != 0) ok = 0;
    ok = ok && bytes == expected_bytes;
    if (!ok) remove(dst); /* Remove only the incomplete file this call created. */
    return ok ? 1 : 0;
}

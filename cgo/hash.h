#ifndef FILEFINDER_HASH_H
#define FILEFINDER_HASH_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Compute the 64-bit FNV-1a hash of the whole file at path.
 * Returns 1 on success, 0 on any open/read error.
 * On success *out_hash and *out_bytes hold the hash and the byte count read.
 * Stateless and thread-safe: no shared mutable state. */
int fnv1a_hash_file(const char *path, uint64_t *out_hash, uint64_t *out_bytes);

/* Copy src to dst exclusively (never overwrite, never follow an existing
 * path at dst, including a dangling symlink), verifying that the number
 * of bytes copied equals expected_bytes.
 * Returns 1 on success, 0 on any failure. On failure after dst was created
 * by this call, the incomplete dst is removed.
 * Stateless and thread-safe: no shared mutable state. */
int copy_file_exclusive(const char *src, const char *dst, uint64_t expected_bytes);

#ifdef __cplusplus
}
#endif

#endif /* FILEFINDER_HASH_H */

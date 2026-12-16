/* A small C/Pthreads file finder and organizer. No external libraries. */
#define _POSIX_C_SOURCE 200809L
#define _XOPEN_SOURCE 700
#ifdef _WIN32
#define _WIN32_WINNT 0x0600
#endif
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <errno.h>
#include <ctype.h>
#include <dirent.h>
#include <sys/stat.h>
#include <pthread.h>
#ifdef _WIN32
#include <windows.h>
#include <direct.h>
#define mkdir_one(p) _mkdir(p)
#else
#include <fcntl.h>
#include <unistd.h>
#include <time.h>
#define mkdir_one(p) mkdir(p, 0777)
#endif

#define PATH_CAP 4096
#define BUFFER_SIZE 65536
#define MAX_THREADS 32

typedef struct {
    char *relative;
    uint64_t size, hash;
    const char *duplicate_of;
    int ok;
} File;

typedef struct {
    int id;
    size_t completed;
} Worker;

/* Only next_file is shared and modified by multiple workers. */
static File *files;
static size_t file_count, capacity, next_file;
static char source[PATH_CAP], destination[PATH_CAP];
#ifdef _WIN32
static char copy_staging[PATH_CAP];
#endif
static int copying;
static pthread_mutex_t queue_lock = PTHREAD_MUTEX_INITIALIZER;

static void fail(const char *message) {
    fprintf(stderr, "Error: %s\n", message);
    exit(1);
}

static double now_ms(void) {
#ifdef _WIN32
    LARGE_INTEGER ticks, frequency;
    QueryPerformanceCounter(&ticks);
    QueryPerformanceFrequency(&frequency);
    return (double)ticks.QuadPart * 1000.0 / frequency.QuadPart;
#else
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000.0 + t.tv_nsec / 1000000.0;
#endif
}

static void join_path(char *out, const char *base, const char *name) {
    if (snprintf(out, PATH_CAP, "%s/%s", base, name) >= PATH_CAP)
        fail("Path is too long.");
}

/* Resolve existing folders so aliases cannot bypass the overlap check. */
static void canonical_dir(const char *input, char *output) {
#ifdef _WIN32
    HANDLE h = CreateFileA(input, 0, FILE_SHARE_READ | FILE_SHARE_WRITE |
                          FILE_SHARE_DELETE, NULL, OPEN_EXISTING,
                          FILE_FLAG_BACKUP_SEMANTICS, NULL);
    if (h == INVALID_HANDLE_VALUE) fail("Folder does not exist.");
    char resolved[PATH_CAP];
    DWORD n = GetFinalPathNameByHandleA(h, resolved, PATH_CAP, FILE_NAME_NORMALIZED);
    CloseHandle(h);
    if (!n || n >= PATH_CAP) fail("Cannot resolve folder.");
    const char *p = resolved;
    if (!strncmp(p, "\\\\?\\UNC\\", 8)) fail("Use a local drive folder.");
    if (!strncmp(p, "\\\\?\\", 4)) p += 4;
    strcpy(output, p);
    for (char *q = output; *q; q++) if (*q == '\\') *q = '/';
#else
    if (!realpath(input, output)) fail("Folder does not exist.");
#endif
    struct stat st;
    if (stat(output, &st) || !S_ISDIR(st.st_mode)) fail("Expected a folder.");
    size_t nlen = strlen(output);
    while (nlen > 1 && output[nlen - 1] == '/') output[--nlen] = 0;
}

static int contains_path(const char *parent, const char *child) {
    size_t n = strlen(parent);
#ifdef _WIN32
    if (_strnicmp(parent, child, n)) return 0;
#else
    if (strncmp(parent, child, n)) return 0;
#endif
    return child[n] == 0 || child[n] == '/' || parent[n - 1] == '/';
}

static void collect(const char *relative) {
    char folder[PATH_CAP];
    join_path(folder, source, relative);
    DIR *dir = opendir(folder);
    if (!dir) fail("Cannot read a source folder.");
    struct dirent *entry;
    while ((entry = readdir(dir))) {
        if (!strcmp(entry->d_name, ".") || !strcmp(entry->d_name, "..")) continue;
        if (strchr(entry->d_name, '\t') || strchr(entry->d_name, '\n') ||
            strchr(entry->d_name, '\r')) fail("Names with tabs/newlines are unsupported.");
        char rel[PATH_CAP], full[PATH_CAP];
        if (*relative) join_path(rel, relative, entry->d_name);
        else {
            if (strlen(entry->d_name) >= PATH_CAP) fail("Name too long.");
            strcpy(rel, entry->d_name);
        }
        join_path(full, source, rel);
        struct stat st;
#ifdef _WIN32
        DWORD attributes = GetFileAttributesA(full);
        if (attributes == INVALID_FILE_ATTRIBUTES) fail("Cannot inspect source entry.");
        if (attributes & FILE_ATTRIBUTE_REPARSE_POINT) continue; /* No links/junctions. */
        if (stat(full, &st)) fail("Cannot inspect source entry.");
#else
        if (lstat(full, &st)) fail("Cannot inspect source entry.");
        if (S_ISLNK(st.st_mode)) continue;
#endif
        if (S_ISDIR(st.st_mode)) collect(rel);
        else if (S_ISREG(st.st_mode)) {
            if (file_count == capacity) {
                capacity = capacity ? capacity * 2 : 128;
                File *grown = realloc(files, capacity * sizeof(File));
                if (!grown) fail("Out of memory.");
                files = grown;
            }
            files[file_count].relative = strdup(rel);
            if (!files[file_count].relative) fail("Out of memory.");
            files[file_count].size = (uint64_t)st.st_size;
            files[file_count].ok = 0;
            files[file_count].duplicate_of = NULL;
            file_count++;
        }
    }
    closedir(dir);
}

static int compare_names(const void *a, const void *b) {
    return strcmp(((const File *)a)->relative, ((const File *)b)->relative);
}

static void category(const char *relative, char *out) {
    const char *name = strrchr(relative, '/');
    name = name ? name + 1 : relative;
    const char *ext = strrchr(name, '.');
    strcpy(out, "other");
    if (!ext || ext == name || !ext[1] || strlen(ext + 1) > 16) return;
    for (const char *p = ext + 1; *p; p++)
        if (!( (*p >= 'a' && *p <= 'z') || (*p >= 'A' && *p <= 'Z') ||
               (*p >= '0' && *p <= '9'))) return;
    size_t i = 0;
    for (ext++; *ext; ext++) out[i++] = (char)tolower((unsigned char)*ext);
    out[i] = 0;
}

static void target_path(const File *file, char *out) {
    char cat[32], base[PATH_CAP];
    category(file->relative, cat);
    join_path(base, destination, cat);
    join_path(out, base, file->relative);
}

static void make_parents(const char *filename) {
    char path[PATH_CAP];
    strcpy(path, filename);
    for (char *p = path + strlen(destination) + 1; *p; p++) {
        if (*p != '/') continue;
        *p = 0;
        if (mkdir_one(path) && errno != EEXIST) fail("Cannot create output folder.");
#ifdef _WIN32
        DWORD attr = GetFileAttributesA(path);
        if (attr == INVALID_FILE_ATTRIBUTES || (attr & FILE_ATTRIBUTE_REPARSE_POINT))
            fail("Output paths must not contain links or junctions.");
#else
        struct stat st;
        if (lstat(path, &st) || !S_ISDIR(st.st_mode))
            fail("Output paths must be regular folders, not links.");
#endif
        *p = '/';
    }
}

static void hash_file(File *file) {
    char full[PATH_CAP];
    unsigned char buffer[BUFFER_SIZE];
    join_path(full, source, file->relative);
    FILE *in = fopen(full, "rb");
    if (!in) return;
    /* FNV-1a is only a candidate filter. Duplicates are byte-verified below. */
    uint64_t hash = UINT64_C(14695981039346656037), bytes = 0;
    size_t n;
    while ((n = fread(buffer, 1, sizeof(buffer), in))) {
        bytes += n;
        for (size_t i = 0; i < n; i++) {
            hash ^= buffer[i];
            hash *= UINT64_C(1099511628211);
        }
    }
    int ok = !ferror(in) && bytes == file->size;
    if (fclose(in)) ok = 0;
    file->hash = hash;
    file->ok = ok;
}

#ifdef _WIN32
static void create_copy_staging(void) {
    char name[64];
    for (unsigned attempt = 0; attempt < 32; attempt++) {
        snprintf(name, sizeof(name), ".organizer-%lu-%u", (unsigned long)GetCurrentProcessId(), attempt);
        join_path(copy_staging, destination, name);
        if (CreateDirectoryA(copy_staging, NULL)) return;
        if (GetLastError() != ERROR_ALREADY_EXISTS) break;
    }
    fail("Cannot create temporary copy folder.");
}

static void discard_staged_copy(const char *path) {
    if (DeleteFileA(path)) return;
    DWORD attributes = GetFileAttributesA(path);
    if (attributes != INVALID_FILE_ATTRIBUTES && (attributes & FILE_ATTRIBUTE_READONLY)) {
        if (SetFileAttributesA(path, attributes & ~FILE_ATTRIBUTE_READONLY)) DeleteFileA(path);
    }
}
#endif

static void copy_file(File *file) {
    char from[PATH_CAP], to[PATH_CAP];
    join_path(from, source, file->relative);
    target_path(file, to);
#ifdef _WIN32
    char staged[PATH_CAP], name[32];
    snprintf(name, sizeof(name), "%zu.tmp", (size_t)(file - files));
    join_path(staged, copy_staging, name);
    /* Copy to a private path so the final rename can reject files and dangling links. */
    WIN32_FILE_ATTRIBUTE_DATA info;
    file->ok = CopyFileExA(from, staged, NULL, NULL, NULL,
                          COPY_FILE_FAIL_IF_EXISTS | COPY_FILE_COPY_SYMLINK) &&
               GetFileAttributesExA(staged, GetFileExInfoStandard, &info) &&
               !(info.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) &&
               (((uint64_t)info.nFileSizeHigh << 32) | info.nFileSizeLow) == file->size &&
               MoveFileExA(staged, to, 0);
    if (!file->ok) discard_staged_copy(staged);
#else
    unsigned char buffer[BUFFER_SIZE];
    FILE *in = fopen(from, "rb");
    if (!in) return;
    int fd = open(to, O_WRONLY | O_CREAT | O_EXCL, 0666);
    if (fd < 0) { fclose(in); return; }
    FILE *out = fdopen(fd, "wb");
    if (!out) { close(fd); fclose(in); remove(to); return; }
    size_t n;
    uint64_t bytes = 0;
    int ok = 1;
    while ((n = fread(buffer, 1, sizeof(buffer), in))) {
        if (fwrite(buffer, 1, n, out) != n) { ok = 0; break; }
        bytes += n;
    }
    if (ferror(in)) ok = 0;
    if (fclose(in)) ok = 0;
    if (fclose(out)) ok = 0;
    file->ok = ok && bytes == file->size;
    if (!file->ok) remove(to); /* Remove only the incomplete file this worker created. */
#endif
}

static void process_file(size_t index) {
    if (copying) copy_file(&files[index]);
    else hash_file(&files[index]);
}

static void *worker_main(void *argument) {
    Worker *worker = argument;
    for (;;) {
        /* Critical section: claim one job, then release the lock before I/O. */
        pthread_mutex_lock(&queue_lock);
        size_t index = next_file++;
        pthread_mutex_unlock(&queue_lock);
        if (index >= file_count) break;
        process_file(index); /* Each worker writes a different File result. */
        worker->completed++;
    }
    return NULL;
}

static int equal_files(const File *a, const File *b) {
    char left[PATH_CAP], right[PATH_CAP];
    unsigned char x[BUFFER_SIZE], y[BUFFER_SIZE];
    join_path(left, source, a->relative);
    join_path(right, source, b->relative);
    FILE *f = fopen(left, "rb"), *g = fopen(right, "rb");
    if (!f || !g) { if (f) fclose(f); if (g) fclose(g); fail("Cannot verify duplicates."); }
    int equal = 1;
    uint64_t total = 0;
    for (;;) {
        size_t n = fread(x, 1, sizeof(x), f), m = fread(y, 1, sizeof(y), g);
        if (ferror(f) || ferror(g)) fail("Read error during verification.");
        if (n != m || memcmp(x, y, n)) { equal = 0; break; }
        total += n;
        if (!n) break;
    }
    fclose(f); fclose(g);
    return equal && total == a->size;
}

static void input_line(const char *prompt, char *out, size_t size) {
    printf("%s", prompt); fflush(stdout);
    if (!fgets(out, (int)size, stdin)) exit(0);
    if (!strchr(out, '\n') && !feof(stdin)) fail("Input line too long.");
    out[strcspn(out, "\r\n")] = 0;
}

static int run(const char *command, const char *root, const char *dest,
               int threads, int apply, int quiet) {
    if (threads < 0 || threads > MAX_THREADS) fail("Threads must be 0..32 (0 = sequential).");
    copying = !strcmp(command, "organize") && apply;
    canonical_dir(root, source);
    double start = now_ms();
    collect("");
    if (file_count > 1) qsort(files, file_count, sizeof(File), compare_names);
    if (!strcmp(command, "organize")) {
        canonical_dir(dest, destination);
        if (contains_path(source, destination) || contains_path(destination, source))
            fail("Source and output folders must be separate, with neither inside the other.");
        for (size_t i = 0; i < file_count; i++) {
            char target[PATH_CAP], cat[32];
            target_path(&files[i], target);
            category(files[i].relative, cat);
            if (!quiet) printf("PLAN\t%s\t%s/%s\n", files[i].relative, cat, files[i].relative);
            if (apply) make_parents(target);
        }
        if (!apply) {
            printf("PREVIEW\t%zu\tNo files copied. Use --apply or confirm in the menu.\n", file_count);
            goto cleanup;
        }
    }
#ifdef _WIN32
    if (copying && file_count) create_copy_staging();
#endif
    double prepared = now_ms();
    Worker workers[MAX_THREADS] = {{0}};
    pthread_t handles[MAX_THREADS];
    int created = 0;
    if (!threads) {
        /* Genuine sequential baseline: no worker threads or queue locking. */
        for (size_t i = 0; i < file_count; i++) process_file(i);
    } else {
        for (int i = 0; i < threads; i++) {
            workers[i].id = i + 1;
            if (pthread_create(&handles[i], NULL, worker_main, &workers[i])) break;
            created++;
        }
        for (int i = 0; i < created; i++) pthread_join(handles[i], NULL);
    }
    double worked = now_ms();
#ifdef _WIN32
    if (copying && file_count && !RemoveDirectoryA(copy_staging))
        fail("Cannot remove temporary copy folder.");
#endif
    if (created != threads) fail("Could not start all requested threads.");
    for (size_t i = 0; i < file_count; i++)
        if (!files[i].ok) { fprintf(stderr, "Failed: %s\n", files[i].relative); fail("Operation incomplete."); }
    size_t duplicates = 0;
    uint64_t duplicate_bytes = 0;
    /* Deterministic grouping; the lexicographically first equal file is kept. */
    if (!copying) {
        for (size_t i = 0; i < file_count; i++) {
            for (size_t j = 0; j < i; j++) {
                if (files[i].size == files[j].size && files[i].hash == files[j].hash &&
                    equal_files(&files[i], &files[j])) {
                    files[i].duplicate_of = files[j].relative;
                    duplicates++; duplicate_bytes += files[i].size; break;
                }
            }
        }
    }
    double finished = now_ms();
    for (size_t i = 0; i < file_count; i++)
        if (files[i].duplicate_of)
            printf("DUPLICATE\t%s\t%s\t%llu\n", files[i].duplicate_of, files[i].relative,
                   (unsigned long long)files[i].size);
    if (!quiet) {
        if (!threads) printf("Main thread processed %zu files sequentially.\n", file_count);
        for (int i = 0; i < threads; i++)
            printf("Worker %d processed %zu files.\n", workers[i].id, workers[i].completed);
    }
    printf("SUMMARY\t%zu\t%zu\t%llu\t%zu\n", file_count, duplicates,
           (unsigned long long)duplicate_bytes, copying ? file_count : 0);
    printf("TIME\t%.3f\t%.3f\t%.3f\t%.3f\n", finished - start,
           prepared - start, worked - prepared, finished - worked);
cleanup:
    for (size_t i = 0; i < file_count; i++) free(files[i].relative);
    free(files); files = NULL; file_count = capacity = next_file = 0;
    return 0;
}

int main(int argc, char **argv) {
    if (argc == 1) {
        for (;;) {
            char choice[32], root[PATH_CAP], dest[PATH_CAP], count[32], answer[32];
            puts("\n+--------------------------------------+\n| FILE FINDER + ORGANIZER  /  C         |\n+--------------------------------------+\n  1  Find duplicates\n  2  Preview / copy files by extension\n  0  Exit");
            input_line("Choice: ", choice, sizeof(choice));
            if (!strcmp(choice, "0")) return 0;
            if (strcmp(choice, "1") && strcmp(choice, "2")) continue;
            input_line("Source folder: ", root, sizeof(root));
            input_line("Workers (0 = sequential, 2 or 4 recommended): ", count, sizeof(count));
            char *end; long n = strtol(count, &end, 10);
            if (!*count || *end || n < 0 || n > MAX_THREADS) { puts("Enter 0..32."); continue; }
            if (!strcmp(choice, "1")) run("scan", root, NULL, (int)n, 0, 0);
            else {
                input_line("Existing output folder (separate from source): ", dest, sizeof(dest));
                run("organize", root, dest, (int)n, 0, 0);
                input_line("Type COPY to apply this plan: ", answer, sizeof(answer));
                if (!strcmp(answer, "COPY")) run("organize", root, dest, (int)n, 1, 0);
            }
        }
    }
    if (argc < 3 || (strcmp(argv[1], "scan") && strcmp(argv[1], "organize"))) {
        puts("Usage: file_organizer scan SOURCE [--threads 0|2|4] [--quiet]\n"
             "       file_organizer organize SOURCE EXISTING_OUTPUT [--threads N] [--apply] [--quiet]");
        return 1;
    }
    const char *dest = NULL;
    int pos = 3, threads = 2, apply = 0, quiet = 0;
    if (!strcmp(argv[1], "organize")) {
        if (argc < 4) fail("Output folder is required.");
        dest = argv[pos++];
    }
    while (pos < argc) {
        if (!strcmp(argv[pos], "--quiet")) quiet = 1;
        else if (!strcmp(argv[pos], "--apply")) apply = 1;
        else if (!strcmp(argv[pos], "--threads") && pos + 1 < argc) {
            char *end; long n = strtol(argv[++pos], &end, 10);
            if (!*argv[pos] || *end || n < 0 || n > MAX_THREADS) fail("Invalid thread count.");
            threads = (int)n;
        } else fail("Unknown or incomplete option.");
        pos++;
    }
    if (apply && strcmp(argv[1], "organize")) fail("--apply is only for organize.");
    return run(argv[1], argv[2], dest, threads, apply, quiet);
}

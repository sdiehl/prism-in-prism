/* POSIX operations missing from the predecessor's Filesystem capability.
 * Policy, journal validation and recovery live in Prism. */
#if defined(__linux__)
#define _XOPEN_SOURCE 700
#endif
#include <errno.h>
#include <fcntl.h>
#include <ftw.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/file.h>
#include <unistd.h>
#include <time.h>

static void fail(const char *name) {
    perror(name);
    exit(1);
}

static int flush(const char *name, const struct stat *st, int kind, struct FTW *walk) {
    (void)walk;
    if (kind != FTW_DP && (kind != FTW_F || !S_ISREG(st->st_mode))) {
        errno = EINVAL;
        fail(name);
    }
    int fd = open(name, O_RDONLY | O_NOFOLLOW);
    if (fd < 0 || fsync(fd) || close(fd)) fail(name);
    return 0;
}

static void parent(char *file) {
    char *slash = strrchr(file, '/');
    if (slash) *slash = 0;
    flush(!slash ? "." : *file ? file : "/", NULL, FTW_DP, NULL);
}

/* Open relative to a pinned directory. Never follow a sidecar's links. */
static int beneath(const char *base, char *path, int *parent_fd, char **leaf) {
    int dir = open(base, O_RDONLY | O_DIRECTORY | O_NOFOLLOW);
    if (dir < 0) fail(base);
    for (;;) {
        char *sep = strchr(path, '/');
        if (sep) *sep = '\0';
        if (!*path || !strcmp(path, "..") || !strcmp(path, ".")) {
            errno = EINVAL;
            fail("unsafe relative path");
        }
        if (!sep) break;
        int next = openat(dir, path, O_RDONLY | O_DIRECTORY | O_NOFOLLOW);
        if (next < 0) fail(path);
        close(dir);
        dir = next;
        path = sep + 1;
    }
    int fd = openat(dir, path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK);
    struct stat st;
    if (fd < 0 || fstat(fd, &st) || !S_ISREG(st.st_mode)) fail(path);
    *parent_fd = dir;
    *leaf = path;
    return fd;
}

/* Report file identity alongside age. A replacement made between the
 * inventory and a sweep must survive even a zero-day collection. */
static size_t base_length;
static time_t cutoff;

static void stamp(char *out, const struct stat *st) {
    snprintf(out, 128, "%llu:%llu:%lld:%lld", (unsigned long long)st->st_dev,
             (unsigned long long)st->st_ino, (long long)st->st_mtime,
             (long long)st->st_size);
}

static int inventory(const char *file, const struct stat *st, int kind, struct FTW *walk) {
    (void)walk;
    if (kind == FTW_D) return 0;
    const char *path = file + base_length;
    if (kind != FTW_F || !S_ISREG(st->st_mode) || strpbrk(path, "\n\r\t")) {
        errno = EINVAL;
        fail(file);
    }
    char id[128];
    stamp(id, st);
    printf("%s\t%s\t%lld\t%s\n", path, id, (long long)st->st_size,
           st->st_mtime < cutoff ? "old" : "fresh");
    return 0;
}

static void census(const char *root, const char *days) {
    long n = strtol(days, NULL, 10);
    if (n < 0 || n > 365000) exit(2);
    cutoff = time(NULL) - n * 86400L;
    base_length = strlen(root) + 1;
    const char *layers[] = {"queries", "objects", "meta", "index"};
    for (size_t i = 0; i < sizeof layers / sizeof layers[0]; ++i) {
        char path[4096];
        if (snprintf(path, sizeof path, "%s/%s", root, layers[i]) >= (int)sizeof path) exit(2);
        struct stat st;
        if (lstat(path, &st)) {
            if (errno == ENOENT) continue;
            fail(path);
        }
        if (!S_ISDIR(st.st_mode) || nftw(path, inventory, 16, FTW_PHYS)) fail(path);
    }
}

int main(int argc, char **argv) {
    if (argc == 4 && !strcmp(argv[1], "inventory")) {
        census(argv[2], argv[3]);
        return fflush(stdout) != 0;
    }
    if (argc >= 5 && argc % 2 && !strcmp(argv[1], "sweep")) {
        for (int i = 3; i < argc; i += 2) {
            int dir;
            char *leaf, id[128];
            if (strncmp(argv[i], "objects/", 8) && strncmp(argv[i], "meta/", 5)
                && strncmp(argv[i], "queries/", 8)) return 2;
            int fd = beneath(argv[2], argv[i], &dir, &leaf);
            struct stat st;
            if (fstat(fd, &st)) fail(leaf);
            stamp(id, &st);
            if (strcmp(id, argv[i+1])) return 1;
            if (unlinkat(dir, leaf, 0)) fail(leaf);
            close(fd);
            close(dir);
        }
        return 0;
    }
    if (argc == 4 && !strcmp(argv[1], "regular")) {
        int dir;
        char *leaf;
        int fd = beneath(argv[2], argv[3], &dir, &leaf);
        char buf[16384];
        ssize_t n;
        while ((n = read(fd, buf, sizeof buf)) > 0)
            if (fwrite(buf, 1, n, stdout) != (size_t)n) fail(leaf);
        if (n < 0 || fflush(stdout)) fail(leaf);
        return 0;
    }
    if (argc == 4 && !strcmp(argv[1], "replace")) {
        struct stat st;
        if (lstat(argv[3], &st) == 0) {
            if (!S_ISREG(st.st_mode) || chmod(argv[2], st.st_mode & 0777)) fail(argv[3]);
        } else if (errno != ENOENT) fail(argv[3]);
        if (lstat(argv[2], &st)) fail(argv[2]);
        flush(argv[2], &st, FTW_F, NULL);
        if (rename(argv[2], argv[3])) fail(argv[3]);
        parent(argv[3]);
        return 0;
    }
    if (argc == 3 && !strcmp(argv[1], "forget")) {
        if (unlink(argv[2])) fail(argv[2]);
        parent(argv[2]);
        return 0;
    }
    if (argc >= 3 && !strcmp(argv[1], "sync")) {
        for (int i = 2; i < argc; ++i) {
            struct stat st;
            if (lstat(argv[i], &st)) fail(argv[i]);
            if (S_ISDIR(st.st_mode)) {
                if (nftw(argv[i], flush, 16, FTW_DEPTH | FTW_PHYS)) fail(argv[i]);
            } else {
                flush(argv[i], &st, FTW_F, NULL);
            }
            parent(argv[i]);
        }
        return 0;
    }
    if (argc < 4 || strcmp(argv[1], "lock")) return 2;
    /* Rust writers use flock on this same inode. Inherit the descriptor
     * through exec so even SIGKILL releases the lock without unlinking it. */
    int dir = open(argv[2], O_RDONLY | O_DIRECTORY | O_NOFOLLOW);
    if (dir < 0) fail(argv[2]);
    int lock = openat(dir, "lock", O_WRONLY | O_CREAT | O_NOFOLLOW, 0600);
    if (lock < 0 || flock(lock, LOCK_EX | LOCK_NB)) fail("store writer lock");
    close(dir);
    umask(077);
    if (setenv("PRISM_LOCKED_INDEX", argv[2], 1)) fail("store writer");
    execv(argv[3], argv + 3);
    fail(argv[3]);
}

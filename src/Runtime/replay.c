/* Linked only into recorded programs. The same worker runs guest code on both
 * backends. Its cursor belongs to the process, never to a captured stack. */
#ifdef __APPLE__
#define _DARWIN_C_SOURCE
#endif
#include "prism_internal.h"
#include <fcntl.h>
#include <stdint.h>
#include <sys/stat.h>
#include <unistd.h>

static FILE *diagnostic;
static FILE *error_stream(void) { return diagnostic ? diagnostic : stderr; }
static _Noreturn void host_exit(int code);

/* Keep the seed's argument convention, parsers, UTF-8 checks, result tags
 * and rendering. Unsupported host entries deliberately have no public symbol. */
#undef stderr
#define stderr error_stream()
#define main live_main
#define exit host_exit
#define prism_exit live_exit
#define prism_system live_system
#define prism_probe_enabled live_probe
#define prism_prim_read_int live_read_int
#define prism_prim_read_line live_read_line
#define prism_print_int live_print
#define prism_print_nl live_newline
#define prism_prim_args_count live_count
#define prism_prim_arg live_arg
#define prism_prim_getenv live_env
#define prism_prim_read_file live_read
#define prism_prim_read_bytes live_bytes
#define prism_prim_file_exists live_exists
#define prism_prim_write_bytes live_write_bytes
#define prism_write_file live_write
#define prism_append_file live_append
#define prism_remove_file live_remove
#define prism_eprint live_eprint
#define prism_prim_wall_now live_wall
#define prism_prim_mono_now live_mono
#define prism_prim_entropy live_entropy
#define prism_prim_rand live_rand
#define prism_srand live_seed
#include "prism_io.c"
#undef main
#undef exit
#undef prism_exit
#undef prism_prim_read_int
#undef prism_prim_read_line
#undef prism_print_int
#undef prism_print_nl
#undef prism_prim_args_count
#undef prism_prim_arg
#undef prism_prim_getenv
#undef prism_prim_read_file
#undef prism_prim_read_bytes
#undef prism_prim_file_exists
#undef prism_prim_write_bytes
#undef prism_write_file
#undef prism_append_file
#undef prism_remove_file
#undef prism_eprint
#undef prism_prim_wall_now
#undef prism_prim_mono_now
#undef prism_prim_entropy
#undef prism_prim_rand
#undef prism_srand

#undef prism_print_float
extern void live_print_float(long);
enum operation {
    COUNT = 1,
    ARG,
    ENV,
    EXISTS,
    READ,
    BYTES,
    WRITE,
    APPEND,
    WRITE_BYTES,
    REMOVE,
    LINE,
    INTEGER,
    PRINT,
    FLOAT,
    NEWLINE,
    STDERR_TEXT,
    EXIT,
    RETURN,
    WALL,
    MONO,
    ENTROPY,
    RANDOM,
    SEED
};
static const char *const names[] = {
    "end",        "argc",       "arg",         "getenv",      "file_exists", "read_file",
    "read_bytes", "write_file", "append_file", "write_bytes", "remove_file", "read_line",
    "read_int",   "print",      "print_float", "newline",     "eprint",      "exit",
    "return",     "wall",       "monotonic",   "entropy",     "random",      "seed"};
enum { DIGEST = 64, LIMIT = 128 * 1024 * 1024, REFUSAL = 125 };
static const char magic[] = "prism.native.trace/1\n";
typedef struct {
    const void *data;
    size_t len;
} span;
static const span empty = {"", 0};
static struct {
    unsigned char *data;
    size_t size, capacity, cursor, event;
    int fd, replay;
    enum operation current;
} tape;

static _Noreturn void refuse(const char *reason) {
    fprintf(stderr, "E7501: event %zu (%s): %s\n", tape.event,
            tape.event ? names[tape.current] : "trace", reason);
    exit(REFUSAL);
}

static span text(long s) { return (span){prism_str_data(s), (size_t)prism_str_len_bytes(s)}; }
static span buffer(long b) { return (span){prism_buf_ptr(b), (size_t)prism_buf_len(b)}; }
static span number(unsigned char bytes[8], long n) {
    for (unsigned i = 0; i < 8; i++)
        bytes[i] = (uint64_t)n >> (i * 8);
    return (span){bytes, 8};
}
static long integer(span s) {
    if (s.len != 8)
        refuse("invalid integer result");
    uint64_t n = 0;
    for (unsigned i = 0; i < 8; i++)
        n |= (uint64_t)((const unsigned char *)s.data)[i] << (8 * i);
    return (long)n;
}
static void put(span s) {
    if (s.len > LIMIT - tape.size)
        refuse("recording too large");
    if (s.len > tape.capacity - tape.size) {
        size_t cap = tape.capacity ? tape.capacity : 4096;
        while (cap < tape.size + s.len)
            cap *= 2;
        tape.data = realloc(tape.data, cap);
        if (!tape.data)
            refuse("allocation failed");
        tape.capacity = cap;
    }
    if (s.len)
        memcpy(tape.data + tape.size, s.data, s.len);
    tape.size += s.len;
}
static span take(size_t n) {
    if (n > tape.size - tape.cursor)
        refuse("truncated observation");
    span part = {tape.data + tape.cursor, n};
    tape.cursor += n;
    return part;
}
static void expect(span s, const char *why) {
    span got = take(s.len);
    if (s.len && memcmp(s.data, got.data, s.len))
        refuse(why);
}
static void field(span s) {
    unsigned char b[8];
    span length = number(b, (long)s.len);
    if (tape.replay) {
        expect(length, "argument length mismatch");
        expect(s, "argument mismatch");
    } else {
        put(length);
        put(s);
    }
}
static void request(enum operation op, span a, span b) {
    ++tape.event;
    tape.current = op;
    unsigned char tag = op;
    if (tape.replay) {
        unsigned char got = *(const unsigned char *)take(1).data;
        if (tag != got) {
            fprintf(stderr, "E7501: event %zu: expected %s, observed %s\n", tape.event,
                    got <= SEED ? names[got] : "unknown", names[op]);
            exit(REFUSAL);
        }
    } else
        put((span){&tag, 1});
    field(a);
    field(b);
}
enum outcome { OK, ERROR_RESULT, HALT };
static void answer(unsigned char kind, span s) {
    put((span){&kind, 1});
    field(s);
}

/* The digest covers the domain/version, fixed-width program pin, and all
 * frames. A partial recording has no valid footer and is never resumed. */
static void seal(void) {
    if (tape.replay) {
        if (tape.cursor != tape.size)
            refuse("unused observations");
    } else {
        long hash = prism_blake3_bytes(tape.data, (long)tape.size);
        put(text(hash));
        prism_rc_dec(hash);
        size_t off = 0;
        while (off < tape.size) {
            ssize_t n = write(tape.fd, tape.data + off, tape.size - off);
            if (n < 0 && errno == EINTR)
                continue;
            if (n <= 0)
                refuse("trace write failed");
            off += n;
        }
        if (fsync(tape.fd) || close(tape.fd))
            refuse("trace commit failed");
    }
    free(tape.data);
}
static span response(int *error) {
    unsigned char kind = *(const unsigned char *)take(1).data;
    span data = take((size_t)integer(take(8)));
    if (kind == HALT) {
        if (tape.cursor != tape.size)
            refuse("extra observations after failure");
        fwrite(data.data, 1, data.len, stderr);
        seal();
        exit(1);
    }
    if (kind != OK && !(kind == ERROR_RESULT && error))
        refuse("invalid result tag");
    if (error)
        *error = kind == ERROR_RESULT;
    return data;
}
static void unit(enum operation op, span a, span b) {
    request(op, a, b);
    if (!tape.replay)
        answer(OK, empty);
    else if (response(NULL).len)
        refuse("invalid unit result");
}

static void load_trace(const char *file) {
    int fd = open(file, O_RDONLY | O_NOFOLLOW | O_NONBLOCK);
    struct stat st;
    if (fd < 0 || fstat(fd, &st) || !S_ISREG(st.st_mode) || st.st_size > LIMIT ||
        st.st_size < DIGEST || st.st_uid != geteuid() || (st.st_mode & 077))
        refuse("expected a private native trace");
    FILE *in = fdopen(fd, "rb");
    tape.size = (size_t)st.st_size - DIGEST;
    tape.data = malloc(tape.size + DIGEST);
    if (!in || !tape.data || fread(tape.data, 1, tape.size + DIGEST, in) != tape.size + DIGEST ||
        fgetc(in) != EOF || ferror(in))
        refuse("trace read failed");
    fclose(in);
    long hash = prism_blake3_bytes(tape.data, (long)tape.size);
    if (memcmp(prism_str_data(hash), tape.data + tape.size, DIGEST))
        refuse("trace checksum mismatch");
    prism_rc_dec(hash);
}
int main(int argc, char **argv) {
    if (argc < 4 || strlen(argv[3]) != DIGEST)
        refuse("missing program pin");
    span header = {magic, sizeof magic - 1}, program = {argv[3], DIGEST};
    if (!strcmp(argv[1], "replay")) {
        tape.replay = 1;
        load_trace(argv[2]);
        expect(header, "unsupported trace version");
        expect(program, "program or library mismatch");
    } else if (!strcmp(argv[1], "record")) {
        tape.fd = open(argv[2], O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
        if (tape.fd < 0)
            refuse("cannot create new trace");
        put(header);
        put(program);
    } else
        refuse("invalid trace mode");
    int rc = live_main(argc - 3, argv + 3);
    if (rc != 0)
        refuse("guest failed to start");
    unit(RETURN, empty, empty);
    seal();
    return rc;
}

/* Capture a failing native read's diagnostic as its final result. The live
 * parser exits on malformed integers, missing files and invalid UTF-8. */
static char *message;
static size_t message_size;
static void start_read(void) {
    diagnostic = open_memstream(&message, &message_size);
    if (!diagnostic)
        refuse("cannot capture input diagnostics");
}
static void end_read(void) {
    FILE *stream = diagnostic;
    diagnostic = NULL;
    if (fclose(stream))
        refuse("cannot capture input diagnostics");
}
static _Noreturn void host_exit(int code) {
    if (diagnostic) {
        end_read();
        answer(HALT, (span){message, message_size});
        fwrite(message, 1, message_size, stderr);
        free(message);
        seal();
    }
    exit(code);
}
static long input(enum operation op, span key, long arg) {
    request(op, key, empty);
    if (tape.replay) {
        if (op == LINE)
            fflush(stdout);
        span result = response(NULL);
        if (op == COUNT || op == EXISTS || op == WALL || op == MONO || op == RANDOM)
            return integer(result);
        if (op == INTEGER || op == ENTROPY)
            return prism_int_of_long(integer(result));
        if (op != BYTES && !prism_utf8_valid(result.data, (long)result.len))
            refuse("invalid UTF-8 result");
        long s = prism_str_lit(result.data, (long)result.len);
        if (op != BYTES)
            return s;
        long b = prism_buf_of_string(s);
        prism_rc_dec(s);
        return b;
    }
    long value;
    int can_fail = op == READ || op == BYTES || op == INTEGER || op == ENTROPY;
    if (can_fail)
        start_read();
    switch (op) {
    case COUNT:
        value = live_count();
        break;
    case ARG:
        value = live_arg(arg);
        break;
    case ENV:
        value = live_env(arg);
        break;
    case EXISTS:
        value = live_exists(arg);
        break;
    case READ:
        value = live_read(arg);
        break;
    case BYTES:
        value = live_bytes(arg);
        break;
    case INTEGER:
        value = live_read_int();
        break;
    case LINE:
        value = live_read_line();
        break;
    case WALL:
        value = live_wall();
        break;
    case MONO:
        value = live_mono();
        break;
    case RANDOM:
        value = live_rand();
        break;
    case ENTROPY:
        value = live_entropy();
        break;
    default:
        refuse("unknown input");
    }
    if (can_fail) {
        end_read();
        free(message);
        message = NULL;
        message_size = 0;
    }
    unsigned char b[8];
    if (op == COUNT || op == EXISTS || op == WALL || op == MONO || op == RANDOM)
        answer(OK, number(b, value));
    else if (op == INTEGER || op == ENTROPY) {
        long s = prism_show_int(value);
        char *digits = prism_str_cstr(s);
        answer(OK, number(b, strtol(digits, NULL, 10)));
        free(digits);
        prism_rc_dec(s);
    } else
        answer(OK, op == BYTES ? buffer(value) : text(value));
    return value;
}
long prism_prim_args_count(void) { return input(COUNT, empty, 0); }
long prism_prim_arg(long i) {
    unsigned char b[8];
    return input(ARG, number(b, i), i);
}
long prism_prim_getenv(long name) { return input(ENV, text(name), name); }
long prism_prim_file_exists(long path) { return input(EXISTS, text(path), path); }
long prism_prim_read_file(long path) { return input(READ, text(path), path); }
long prism_prim_read_bytes(long path) { return input(BYTES, text(path), path); }
long prism_prim_read_line(void) { return input(LINE, empty, 0); }
long prism_prim_read_int(void) { return input(INTEGER, empty, 0); }
long prism_prim_wall_now(void) { return input(WALL, empty, 0); }
long prism_prim_mono_now(void) { return input(MONO, empty, 0); }
long prism_prim_rand(void) { return input(RANDOM, empty, 0); }
long prism_prim_entropy(void) { return input(ENTROPY, empty, 0); }
void prism_srand(long seed) {
    unsigned char b[8];
    unit(SEED, number(b, seed), empty);
    if (!tape.replay)
        live_seed(seed);
}

static long mutation(enum operation op, long path, long body) {
    request(op, text(path), op == WRITE_BYTES ? buffer(body) : text(body));
    if (tape.replay) {
        int error;
        span result = response(&error);
        if (error) {
            long msg = prism_str_lit(result.data, (long)result.len);
            return prism_ctor(1, 1, &msg);
        }
        if (result.len)
            refuse("invalid write result");
        return prism_file_ok();
    }
    long r = op == WRITE    ? live_write(path, body)
             : op == APPEND ? live_append(path, body)
                            : live_write_bytes(path, body);
    long *cell = (long *)r;
    if (cell[PRISM_TAG_W])
        answer(ERROR_RESULT, text(cell[PRISM_HDR_WORDS]));
    else
        answer(OK, empty);
    return r;
}
long prism_write_file(long path, long s) { return mutation(WRITE, path, s); }
long prism_append_file(long path, long s) { return mutation(APPEND, path, s); }
long prism_prim_write_bytes(long path, long b) { return mutation(WRITE_BYTES, path, b); }
long prism_remove_file(long path) {
    unit(REMOVE, text(path), empty);
    return tape.replay ? 0 : live_remove(path);
}
void prism_print_int(long w) {
    if (!w)
        unit(PRINT, (span){"()", 2}, empty);
    else if (!(w & 1) && prism_tag_is_str(((long *)w)[PRISM_TAG_W]))
        unit(PRINT, text(w), empty);
    else {
        long s = prism_show_int(w);
        unit(PRINT, text(s), empty);
        prism_rc_dec(s);
    }
    live_print(w);
}
void prism_print_float(long w) {
    unsigned char b[8];
    unit(FLOAT, number(b, w), empty);
    live_print_float(w);
}
void prism_print_nl(void) {
    unit(NEWLINE, empty, empty);
    live_newline();
}
long prism_eprint(long w) {
    unit(STDERR_TEXT, text(w), empty);
    return live_eprint(w);
}
long prism_exit(long code) {
    unsigned char b[8];
    unit(EXIT, number(b, code), empty);
    seal();
    exit((int)code);
}

/* Terminal editing is opt-in. Keep this unit and linenoise in separate
 * archive members so a plain read_line never pulls in an editor. */
#include "prism_array.h"
#include "prism_int.h"
#include "prism_mem.h"
#include "prism_string.h"
#include "linenoise.h"
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/ioctl.h>
#include <unistd.h>

enum { END_INPUT = 0, INTERRUPTED = 1, INPUT_ERROR = 2 };

static long failure(int reason) {
    long code = prism_int_of_long(reason);
    return prism_ctor(1, 1, &code);
}

static long entered(const char *line, size_t len, int remember) {
    if (!prism_utf8_valid((const unsigned char *)line, len))
        return failure(INPUT_ERROR);
    if (remember && len) linenoiseHistoryAdd(line);
    long text = prism_str_lit(line, len);
    return prism_ctor(0, 1, &text);
}

/* A guest may inherit stdin immediately afterwards. Even one byte of
 * stdio read-ahead here could steal the start of its input. */
static void cancel_read(int sig) { (void)sig; }

static long plain(void) {
    size_t used = 0, cap = 256;
    char *line = malloc(cap);
    if (!line) return failure(INPUT_ERROR);
    struct sigaction old, action = {0};
    action.sa_handler = cancel_read;
    sigemptyset(&action.sa_mask);
    int restore = isatty(STDIN_FILENO) && sigaction(SIGINT, &action, &old) == 0;
    long answer;
    for (;;) {
        char c;
        ssize_t n = read(STDIN_FILENO, &c, 1);
        if (n < 0) {
            answer = failure(errno == EINTR ? INTERRUPTED : INPUT_ERROR);
            break;
        }
        if (!n || c == '\n') {
            if (!n && !used) answer = failure(END_INPUT);
            else {
                if (used && line[used-1] == '\r') used--;
                answer = entered(line, used, 0);
            }
            break;
        }
        if (used == cap) {
            char *more = cap <= SIZE_MAX / 2 ? realloc(line, cap * 2) : NULL;
            if (!more) {
                answer = failure(INPUT_ERROR);
                break;
            }
            line = more;
            cap *= 2;
        }
        line[used++] = c;
    }
    if (restore) sigaction(SIGINT, &old, NULL);
    free(line);
    return answer;
}

/* linenoise invokes its synchronous callbacks during the read only. */
static char *choices;

static void complete(const char *line, linenoiseCompletions *out) {
    size_t n = strlen(line);
    char *next;
    for (char *s = choices; s && *s; s = next) {
        next = strchr(s, '\n');
        if (next) *next = 0;
        if (!strncmp(s, line, n)) linenoiseAddCompletion(out, s);
        if (next) *next++ = '\n';
    }
}

static char *hint(const char *line, int *color, int *bold) {
    size_t n = strlen(line);
    if (!n) return NULL;
    for (const char *s = choices; *s;) {
        size_t len = strcspn(s, "\n");
        if (len > n && !memcmp(s, line, n)) {
            *color = 90; /* muted foreground */
            *bold = 0;
            return strndup(s + n, len - n);
        }
        s += len;
        if (*s) s++;
    }
    return NULL;
}

long prism_terminal_read(long prompt, long candidates) {
    const char *term = getenv("TERM");
    struct winsize size;
    if (!isatty(STDIN_FILENO) || !isatty(STDOUT_FILENO) ||
        (term && (!strcasecmp(term, "dumb") || !strcasecmp(term, "cons25") ||
                  !strcasecmp(term, "emacs"))) ||
        ioctl(STDOUT_FILENO, TIOCGWINSZ, &size) || !size.ws_col) {
        size_t n = prism_str_len_bytes(prompt);
        if (fwrite(prism_str_data(prompt), 1, n, stdout) != n || fflush(stdout))
            return failure(INPUT_ERROR);
        return plain();
    }
    if (fflush(stdout)) return failure(INPUT_ERROR);
    char *label = prism_str_cstr(prompt);
    choices = prism_str_cstr(candidates);
    linenoiseSetCompletionCallback(complete);
    linenoiseSetHintsCallback(hint);
    linenoiseSetFreeHintsCallback(free);
    linenoiseSetMultiLine(1);
    errno = 0;
    char *line = linenoise(label);
    int reason = errno;
    free(label);
    free(choices);
    choices = NULL;
    if (!line) return failure(reason == EAGAIN ? INTERRUPTED :
                              reason == ENOENT ? END_INPUT : INPUT_ERROR);
    long answer = entered(line, strlen(line), 1);
    linenoiseFree(line);
    return answer;
}

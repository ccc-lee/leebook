/* leebook: the system calls under the Lee program.
 *
 * Lee's `@[extern_c]` passes numbers as uint64_t and strings as
 * `const char *`; Lee copies a string result at once, so results live in one
 * reused buffer. What to do with sockets and processes is decided in src/.
 * POSIX only: Linux and macOS share every line.
 */
#define _GNU_SOURCE
#define _DARWIN_C_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <netdb.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#include "web.h"

typedef uint64_t u64;
extern char **environ;

/* ---- results and errors ---- */

static char *g_text;
static size_t g_cap;
static char g_err[512];

static char *text_room(size_t n) {
    if (n + 1 > g_cap) {
        g_cap = n + 1 > 2 * g_cap ? n + 1 : 2 * g_cap;
        g_text = realloc(g_text, g_cap);
        if (!g_text) { fprintf(stderr, "leebook: out of memory\n"); abort(); }
    }
    return g_text;
}

static u64 failed(const char *why) {
    snprintf(g_err, sizeof g_err, "%s", why);
    return 0;
}

/* Why the last call failed. */
const char *lb_err(void) { return g_err; }

/* Milliseconds of a clock that never goes back. */
u64 lb_now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (u64)t.tv_sec * 1000 + (u64)t.tv_nsec / 1000000;
}

static void on_exec_close(int fd) { fcntl(fd, F_SETFD, FD_CLOEXEC); }
static void no_wait(int fd) { fcntl(fd, F_SETFL, fcntl(fd, F_GETFL) | O_NONBLOCK); }

/* ---- UTF-8: what a program prints may be anything ---- */

/* The first bytes of a character whose rest has not arrived, per descriptor. */
#define FDS 4096
static struct { unsigned char b[4]; int n; } g_tail[FDS];

/* The length of the character at s (0: invalid, -1: cut off at the end). */
static int utf8_len(const unsigned char *s, size_t n) {
    unsigned c = s[0];
    int k = c < 0x80 ? 1 : c >= 0xc2 && c < 0xe0 ? 2 : c >= 0xe0 && c < 0xf0 ? 3 : c >= 0xf0 && c < 0xf5 ? 4 : 0;
    if (k == 0) return 0;
    for (int i = 1; i < k; i++) {
        if ((size_t)i >= n) return -1;
        if ((s[i] & 0xc0) != 0x80) return 0;
        if (i == 1 && ((c == 0xe0 && s[1] < 0xa0) || (c == 0xed && s[1] >= 0xa0) ||
                       (c == 0xf0 && s[1] < 0x90) || (c == 0xf4 && s[1] >= 0x90))) return 0;
    }
    return k;
}

/* s as valid UTF-8 without NUL; a character cut off at the end goes to
 * *keep (when keep is given), anything invalid becomes U+FFFD. */
static const char *clean(const unsigned char *s, size_t n, int fd) {
    char *o = text_room(3 * n);
    size_t j = 0;
    for (size_t i = 0; i < n;) {
        int k = utf8_len(s + i, n - i);
        if (k == -1 && fd >= 0) {
            g_tail[fd].n = (int)(n - i);
            memcpy(g_tail[fd].b, s + i, n - i);
            break;
        }
        if (k <= 0 || s[i] == 0) {
            memcpy(o + j, "\xef\xbf\xbd", 3);
            j += 3;
            i++;
        } else {
            memcpy(o + j, s + i, (size_t)k);
            j += (size_t)k;
            i += (size_t)k;
        }
    }
    o[j] = 0;
    return o;
}

/* ---- waiting: descriptors and timers that tasks asked about ---- */

static struct pollfd g_wait[FDS + 1];
static nfds_t g_waits;
static u64 g_deadline; /* 0: none */
static int g_wake[2] = {-1, -1};
static volatile sig_atomic_t g_quit;

static void on_signal(int sig) {
    int e = errno;
    if (sig != SIGCHLD) {
        if (g_quit) _exit(130);
        g_quit = 1;
    }
    if (write(g_wake[1], "x", 1) < 0) { /* full: it wakes anyway */ }
    errno = e;
}

/* Once, before anything else. */
void lb_init(void) {
    struct sigaction a;
    if (pipe(g_wake) != 0) abort();
    for (int i = 0; i < 2; i++) { on_exec_close(g_wake[i]); no_wait(g_wake[i]); }
    memset(&a, 0, sizeof a);
    a.sa_handler = on_signal;
    a.sa_flags = SA_RESTART;
    sigaction(SIGCHLD, &a, NULL);
    sigaction(SIGINT, &a, NULL);
    sigaction(SIGTERM, &a, NULL);
    sigaction(SIGHUP, &a, NULL);
    signal(SIGPIPE, SIG_IGN);
}

/* Whether fd can be read now; if not, lb_idle wakes when it can. */
u64 lb_ready(u64 fd) {
    struct pollfd p = {(int)fd, POLLIN, 0};
    int k;
    do k = poll(&p, 1, 0); while (k < 0 && errno == EINTR);
    if (k != 0) return 1;
    for (nfds_t i = 0; i < g_waits; i++) if (g_wait[i].fd == (int)fd) return 0;
    if (g_waits < FDS) g_wait[g_waits++] = p;
    return 0;
}

/* Whether the time t has come; if not, lb_idle wakes then. */
u64 lb_timer(u64 t) {
    if (lb_now() >= t) return 1;
    if (g_deadline == 0 || t < g_deadline) g_deadline = t;
    return 0;
}

/* Sleeps until something that lb_ready or lb_timer said no to can happen, a
 * child ends or the user stops the program (then 1). */
u64 lb_idle(void) {
    char junk[64];
    int ms = -1;
    fflush(stdout);
    if (g_deadline) {
        u64 now = lb_now();
        ms = g_deadline <= now ? 0 : g_deadline - now > 60000 ? 60000 : (int)(g_deadline - now);
    }
    g_wait[g_waits].fd = g_wake[0];
    g_wait[g_waits].events = POLLIN;
    if (!g_quit) poll(g_wait, g_waits + 1, ms);
    while (read(g_wake[0], junk, sizeof junk) > 0) {}
    g_waits = 0;
    g_deadline = 0;
    return g_quit ? 1 : 0;
}

/* ---- sockets ---- */

/* Results that are descriptors come back plus one; 0 is a failure. */
u64 lb_listen(const char *host, u64 port) {
    struct addrinfo hints, *res = NULL, *r;
    char ps[8];
    int fd = -1, one = 1, e = 0;
    memset(&hints, 0, sizeof hints);
    hints.ai_socktype = SOCK_STREAM;
    hints.ai_flags = AI_PASSIVE;
    snprintf(ps, sizeof ps, "%u", (unsigned)(port & 0xffff));
    e = getaddrinfo(host, ps, &hints, &res);
    if (e) return failed(gai_strerror(e));
    e = EADDRNOTAVAIL;
    for (r = res; r; r = r->ai_next) {
        fd = socket(r->ai_family, r->ai_socktype, r->ai_protocol);
        if (fd < 0) { e = errno; continue; }
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
        if (bind(fd, r->ai_addr, r->ai_addrlen) == 0 && listen(fd, 64) == 0) break;
        e = errno;
        close(fd);
        fd = -1;
    }
    freeaddrinfo(res);
    if (fd < 0) return failed(strerror(e));
    on_exec_close(fd);
    no_wait(fd);
    return (u64)fd + 1;
}

u64 lb_port(u64 fd) {
    struct sockaddr_storage a;
    socklen_t n = sizeof a;
    char ps[16];
    if (getsockname((int)fd, (struct sockaddr *)&a, &n) != 0) return 0;
    if (getnameinfo((struct sockaddr *)&a, n, NULL, 0, ps, sizeof ps, NI_NUMERICSERV) != 0) return 0;
    return (u64)atoi(ps);
}

u64 lb_accept(u64 l) {
    struct timeval t = {5, 0};
    int fd = accept((int)l, NULL, NULL), one = 1;
    if (fd < 0) return failed(strerror(errno));
    if (fd >= FDS) { close(fd); return failed("too many connections"); }
    on_exec_close(fd);
    /* macOS hands the listener's O_NONBLOCK on; sends must block, but not for ever. */
    fcntl(fd, F_SETFL, fcntl(fd, F_GETFL) & ~O_NONBLOCK);
    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &t, sizeof t);
    /* Small frames go out at once instead of waiting for an acknowledgement. */
    setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one);
    g_tail[fd].n = 0;
    return (u64)fd + 1;
}

static u64 g_got;

/* What the last read met: 0 the end, 1 nothing yet, 2 data. */
u64 lb_got(void) { return g_got; }

static ssize_t read_some(int fd, unsigned char *b, size_t n) {
    ssize_t k;
    if (g_got = 1, !lb_ready((u64)fd)) return 0;
    do k = read(fd, b, n); while (k < 0 && errno == EINTR);
    g_got = k > 0 ? 2 : k < 0 && (errno == EAGAIN || errno == EWOULDBLOCK) ? 1 : 0;
    return k > 0 ? k : 0;
}

/* The text that has arrived on fd (see lb_got). */
const char *lb_read(u64 fd) {
    static unsigned char b[65536 + 4];
    int t = g_tail[fd].n;
    memcpy(b, g_tail[fd].b, (size_t)t);
    g_tail[fd].n = 0;
    ssize_t k = read_some((int)fd, b + t, sizeof b - 4);
    return clean(b, (size_t)(t + k), g_got == 0 ? -1 : (int)fd);
}

/* The same as bytes. */
uint8_t *lb_read_bytes(u64 fd, u64 *len) {
    uint8_t *b = malloc(65536);
    if (!b) abort();
    *len = (u64)read_some((int)fd, b, 65536);
    return b;
}

static u64 write_all(int fd, const void *p, size_t n) {
    const char *s = p;
    while (n > 0) {
        ssize_t k = write(fd, s, n);
        if (k < 0) {
            if (errno == EINTR) continue;
            return failed(strerror(errno));
        }
        s += k;
        n -= (size_t)k;
    }
    return 1;
}

/* Writes all of s; 0 when the other side has gone. */
u64 lb_write(u64 fd, const char *s) { return write_all((int)fd, s, strlen(s)); }

/* One unmasked WebSocket frame. */
u64 lb_ws_send(u64 fd, u64 op, const char *s) {
    u64 n = strlen(s);
    unsigned char h[10] = {(unsigned char)(0x80 | op)};
    int k = 2;
    if (n < 126) h[1] = (unsigned char)n;
    else if (n < 65536) { h[1] = 126; h[2] = (unsigned char)(n >> 8); h[3] = (unsigned char)n; k = 4; }
    else { h[1] = 127; for (int i = 0; i < 8; i++) h[2 + i] = (unsigned char)(n >> (56 - 8 * i)); k = 10; }
    return write_all((int)fd, h, (size_t)k) && write_all((int)fd, s, n);
}

/* The length of s in bytes. */
u64 lb_bytes(const char *s) { return strlen(s); }

void lb_close(u64 fd) { close((int)fd); }

/* ---- child processes ---- */

#define PROCS 256
static struct proc { int used; pid_t pid; int done; int fd[4]; } g_proc[PROCS];

/* Splits s at \x01 in place into v (at most max, NULL at the end). */
static void split(char *s, char **v, int max) {
    int n = 0;
    while (s && *s && n < max - 1) {
        v[n++] = s;
        s = strchr(s, 1);
        if (s) *s++ = 0;
    }
    v[n] = NULL;
}

/* Starts a program in a process group of its own. argv and the extra
 * environment (K=V) are separated by \x01. With talk = 1 it gets a pipe as
 * standard input and one to write to as descriptor 3; otherwise its input is
 * empty. */
u64 lb_spawn(const char *argv, const char *env, const char *cwd, u64 talk) {
    int h = 0, p[5][2], n = talk ? 4 : 3, e = 0;
    char *av[256], *ev[64], *a, *b;
    pid_t pid;
    while (h < PROCS && g_proc[h].used) h++;
    if (h == PROCS) return failed("too many processes");
    for (int i = 0; i < 5; i++) p[i][0] = p[i][1] = -1;
    /* 0 to 3: the child's descriptors; 4: how exec failed. */
    for (int i = 0; i < 5; i++) {
        if ((i == 0 && !talk) || (i == 3 && n < 4)) continue;
        if (pipe(p[i]) != 0) {
            e = errno;
            for (int j = 0; j < i; j++) { if (p[j][0] >= 0) { close(p[j][0]); close(p[j][1]); } }
            return failed(strerror(e));
        }
        for (int j = 0; j < 2; j++) {
            /* Out of the way of 0 to 3, which dup2 fills below. */
            int up = fcntl(p[i][j], F_DUPFD, 10);
            close(p[i][j]);
            p[i][j] = up;
            on_exec_close(up);
        }
    }
    a = strdup(argv);
    b = strdup(env);
    split(a, av, 256);
    split(b, ev, 64);
    pid = fork();
    if (pid == 0) {
        setpgid(0, 0);
        for (int s = 1; s < 32; s++) if (s != SIGKILL && s != SIGSTOP) signal(s, SIG_DFL);
        if (talk) dup2(p[0][0], 0);
        else { int z = open("/dev/null", O_RDONLY); dup2(z, 0); if (z > 0) close(z); }
        dup2(p[1][1], 1);
        dup2(p[2][1], 2);
        if (n == 4) dup2(p[3][1], 3);
        for (int i = 0; ev[i]; i++) putenv(ev[i]);
        if (!*cwd || chdir(cwd) == 0) execvp(av[0], av);
        e = errno;
        if (write(p[4][1], &e, sizeof e) < 0) {}
        _exit(127);
    }
    if (pid < 0) e = errno;
    if (talk) close(p[0][0]);
    close(p[1][1]);
    close(p[2][1]);
    if (n == 4) close(p[3][1]);
    close(p[4][1]);
    if (pid > 0) {
        ssize_t k;
        setpgid(pid, pid);
        do k = read(p[4][0], &e, sizeof e); while (k < 0 && errno == EINTR);
        if (k <= 0) e = 0;
        if (e) waitpid(pid, NULL, 0);
    }
    close(p[4][0]);
    free(a);
    free(b);
    g_proc[h].fd[0] = p[0][1];
    for (int i = 1; i < 4; i++) g_proc[h].fd[i] = p[i][0];
    if (e) {
        for (int i = 0; i < 4; i++) if (g_proc[h].fd[i] >= 0) close(g_proc[h].fd[i]);
        return failed(e == ENOENT ? "ENOENT" : strerror(e));
    }
    for (int i = 1; i < 4; i++) {
        int fd = g_proc[h].fd[i];
        if (fd >= 0) { no_wait(fd); if (fd < FDS) g_tail[fd].n = 0; }
    }
    g_proc[h].used = 1;
    g_proc[h].pid = pid;
    g_proc[h].done = 0;
    return (u64)h + 1;
}

/* Our end of the child's descriptor k. */
u64 lb_proc_fd(u64 h, u64 k) { return (u64)g_proc[h].fd[k]; }

/* 0 while it runs, then 1 plus the exit status (128 + n after signal n). */
u64 lb_proc_status(u64 h) {
    struct proc *p = &g_proc[h];
    int s;
    if (!p->done && waitpid(p->pid, &s, WNOHANG) == p->pid)
        p->done = 1 + (WIFEXITED(s) ? WEXITSTATUS(s) : 128 + WTERMSIG(s));
    return (u64)p->done;
}

/* Sends a signal to it and everything it started. */
void lb_proc_signal(u64 h, u64 sig) { if (g_proc[h].used) kill(-g_proc[h].pid, (int)sig); }

/* Ends it, if it still runs, and forgets it. */
void lb_proc_free(u64 h) {
    struct proc *p = &g_proc[h];
    if (!p->used) return;
    kill(-p->pid, SIGKILL);
    if (!p->done) while (waitpid(p->pid, NULL, 0) < 0 && errno == EINTR) {}
    for (int i = 0; i < 4; i++) if (p->fd[i] >= 0) close(p->fd[i]);
    p->used = 0;
}

void lb_proc_free_all(void) { for (int i = 0; i < PROCS; i++) lb_proc_free((u64)i); }

/* ---- files ---- */

/* A new directory that only this user can read. */
const char *lb_temp_dir(void) {
    const char *t = getenv("TMPDIR");
    char *o = text_room(PATH_MAX), *r;
    snprintf(o, PATH_MAX, "%s/leebook-XXXXXX", t && *t ? t : "/tmp");
    if (!mkdtemp(o)) { failed(strerror(errno)); return ""; }
    r = realpath(o, NULL);
    if (r) { snprintf(o, PATH_MAX, "%s", r); free(r); }
    return o;
}

/* The absolute path of p without links; "" when it is not there. */
const char *lb_real_path(const char *p) {
    char *r = realpath(p, NULL), *o;
    size_t n;
    if (!r) return "";
    n = strlen(r);
    o = (char *)clean((unsigned char *)r, n, -1);
    free(r);
    return o;
}

/* A file of web/, which the executable carries. */
const char *lb_asset(const char *name) {
    for (size_t i = 0; i < sizeof web_files / sizeof web_files[0]; i++)
        if (strcmp(name, web_files[i].name) == 0) return (const char *)web_files[i].data;
    return "";
}

/*
 * spotsup - minimal supervisor for the three SpotOn processes.
 *
 * The intended way to start and restart SpotOn is SLM (qnx/slm/spoton-slm.xml).
 * spotsup does the same job with posix_spawn() and waitpid() for set-ups where SLM
 * is not available to us (for example a stock image whose SLM instance we do not
 * want to reconfigure): start boom, wait for /dev/boom/ctl, start spraysched, wait
 * for its name, start bridge, and restart whatever exits.
 *
 * Usage: spotsup [-d bin_dir] [-c spoton.conf] [-b backoff_ms] [-B boom_args]
 *                [-S spraysched_args] [-R bridge_args]
 *   The *_args strings are split at spaces and appended to "-c <conf>".
 *   SIGTERM or SIGINT stops the children (bridge, spraysched, boom) and exits.
 */
#include <errno.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/stat.h>
#include <sys/wait.h>

#include "../common/boom_api.h"
#include "../common/conf.h"
#include "../common/qutil.h"

#define PROG       "spotsup"
#define N_CHILDREN 3
#define MAX_ARGS   16

extern char **environ;

typedef struct {
    const char *name;
    const char *wait_path;      /* must exist before the next child is started */
    char        path[128];
    char        extra[128];     /* extra arguments, split at spaces */
    pid_t       pid;
    int64_t     restart_at_ns;
    unsigned    starts;
} child_t;

static child_t children[N_CHILDREN] = {
    { .name = "boom", .wait_path = BOOM_PATH_CTL },
    { .name = "spraysched", .wait_path = "/dev/name/local/spoton/sched" },
    { .name = "bridge", .wait_path = NULL },
};
static volatile sig_atomic_t stopping;
static const char *conf_path = SPOTON_CONF_DEFAULT;

static void on_signal(int sig)
{
    (void)sig;
    stopping = 1;
}

static void sleep_ms(long ms)
{
    struct timespec ts = { ms / 1000, (ms % 1000) * 1000000L };

    nanosleep(&ts, NULL);
}

static int start_child(child_t *c)
{
    static char extra[128];
    char *argv[MAX_ARGS];
    int argc = 0, rc;
    char *tok;

    argv[argc++] = c->path;
    argv[argc++] = "-c";
    argv[argc++] = (char *)conf_path;
    snprintf(extra, sizeof(extra), "%s", c->extra);   /* strtok() modifies its input */
    for (tok = strtok(extra, " "); tok != NULL && argc < MAX_ARGS - 1; tok = strtok(NULL, " "))
        argv[argc++] = tok;
    argv[argc] = NULL;

    rc = posix_spawn(&c->pid, c->path, NULL, NULL, argv, environ);
    if (rc != 0) {
        logmsg(PROG, "cannot start %s: %s", c->path, strerror(rc));
        c->pid = 0;
        return -1;
    }
    c->starts++;
    logmsg(PROG, "started %s (pid %d, start #%u)", c->name, (int)c->pid, c->starts);
    return 0;
}

static int wait_for_path(const char *path, long timeout_ms)
{
    struct stat st;
    long waited = 0;

    while (stat(path, &st) != 0) {
        if (stopping || waited >= timeout_ms) return -1;
        sleep_ms(10);
        waited += 10;
    }
    return 0;
}

int main(int argc, char *argv[])
{
    const char *bin_dir = "/data/spoton/bin";
    struct sigaction sa;
    long backoff_ms = 100;
    int opt, i;

    while ((opt = getopt(argc, argv, "d:c:b:B:S:R:")) != -1) {
        switch (opt) {
        case 'd':
            bin_dir = optarg;
            break;
        case 'c':
            conf_path = optarg;
            break;
        case 'b':
            backoff_ms = atol(optarg);
            break;
        case 'B':
            strncpy(children[0].extra, optarg, sizeof(children[0].extra) - 1);
            break;
        case 'S':
            strncpy(children[1].extra, optarg, sizeof(children[1].extra) - 1);
            break;
        case 'R':
            strncpy(children[2].extra, optarg, sizeof(children[2].extra) - 1);
            break;
        default:
            fprintf(stderr, "usage: spotsup [-d bin_dir] [-c spoton.conf] [-b backoff_ms] "
                            "[-B boom_args] [-S spraysched_args] [-R bridge_args]\n");
            return EXIT_FAILURE;
        }
    }
    if (backoff_ms < 10) backoff_ms = 10;

    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = on_signal;
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGINT, &sa, NULL);

    for (i = 0; i < N_CHILDREN; i++) {
        child_t *c = &children[i];

        snprintf(c->path, sizeof(c->path), "%s/%s", bin_dir, c->name);
        if (start_child(c) != 0) return EXIT_FAILURE;
        if (c->wait_path != NULL && wait_for_path(c->wait_path, 5000) != 0) {
            logmsg(PROG, "%s did not create %s", c->name, c->wait_path);
            stopping = 1;
            break;
        }
    }

    while (!stopping) {
        int status;
        pid_t pid = waitpid(-1, &status, WNOHANG);
        int64_t now = mono_ns();

        if (pid > 0) {
            for (i = 0; i < N_CHILDREN; i++) {
                if (children[i].pid != pid) continue;
                if (WIFSIGNALED(status))
                    logmsg(PROG, "%s was killed by signal %d", children[i].name, WTERMSIG(status));
                else
                    logmsg(PROG, "%s exited with status %d", children[i].name, WEXITSTATUS(status));
                children[i].pid = 0;
                children[i].restart_at_ns = now + backoff_ms * 1000000LL;
            }
            continue;
        }
        for (i = 0; i < N_CHILDREN; i++)
            if (children[i].pid == 0 && now >= children[i].restart_at_ns) {
                if (start_child(&children[i]) != 0)
                    children[i].restart_at_ns = now + 1000000000LL;
            }
        sleep_ms(5);
    }

    for (i = N_CHILDREN - 1; i >= 0; i--) {
        if (children[i].pid > 0) {
            kill(children[i].pid, SIGTERM);
            waitpid(children[i].pid, NULL, 0);
        }
        /* with spraysched gone, give the driver's watchdog time to close the valves */
        if (i == 1) sleep_ms(150);
    }
    return EXIT_SUCCESS;
}

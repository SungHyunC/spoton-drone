/* Host test of qnx/common/lockfree.h with real threads. */
#include <pthread.h>
#include <stdio.h>

#include "../qnx/common/lockfree.h"

#define N_ITEMS 2000000u

typedef struct { uint32_t a, b, c, d; } snap_t;
typedef struct { uint32_t seq, inv; } item_t;

static seqlock_t lock;
static snap_t shared;
static spsc_t ring;
static item_t ring_buf[1024];
static atomic_int stop;
static int failures;

#define CHECK(cond, ...) do { if (!(cond)) { failures++; printf("  FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static void *writer(void *arg)
{
    (void)arg;
    for (uint32_t i = 1; !atomic_load(&stop); i++) {
        snap_t s = { i, ~i, i * 3u, i ^ 0x5a5a5a5au };
        seqlock_write(&lock, &shared, &s, sizeof(s));
    }
    return NULL;
}

static void *producer(void *arg)
{
    (void)arg;
    for (uint32_t i = 0; i < N_ITEMS;) {
        item_t it = { i, ~i };
        if (spsc_push(&ring, &it)) i++;
    }
    return NULL;
}

int main(void)
{
    pthread_t th;
    snap_t got = { 0, ~0u, 0, 0x5a5a5a5au }, tmp;
    unsigned ok = 0, gave_up = 0, torn = 0;
    uint32_t last = 0;

    printf("test_lockfree\n");
    seqlock_init(&lock);
    shared = got;
    pthread_create(&th, NULL, writer, NULL);
    for (int i = 0; i < 3000000; i++) {
        if (seqlock_read(&lock, &shared, &got, &tmp, sizeof(got), 4)) ok++; else gave_up++;
        if (got.b != ~got.a || got.c != got.a * 3u || got.d != (got.a ^ 0x5a5a5a5au)) torn++;
        if (got.a < last) torn++;
        last = got.a;
    }
    atomic_store(&stop, 1);
    pthread_join(th, NULL);
    printf("  seqlock: %u consistent reads, %u gave up, %u torn\n", ok, gave_up, torn);
    CHECK(torn == 0, "torn snapshot");
    CHECK(ok > 0, "no successful read");

    spsc_init(&ring, ring_buf, 1024, sizeof(item_t));
    pthread_create(&th, NULL, producer, NULL);
    uint32_t expect = 0, bad = 0;
    while (expect < N_ITEMS) {
        item_t it;
        if (!spsc_pop(&ring, &it)) continue;
        if (it.seq != expect || it.inv != ~expect) bad++;
        expect++;
    }
    pthread_join(th, NULL);
    item_t it;
    CHECK(bad == 0, "%u items out of order or corrupt", bad);
    CHECK(!spsc_pop(&ring, &it), "ring should be empty");
    /* full ring refuses, then accepts again after one pop */
    for (uint32_t i = 0; i < 1024; i++) CHECK(spsc_push(&ring, &it), "push %u", i);
    CHECK(!spsc_push(&ring, &it), "push into a full ring");
    CHECK(spsc_pop(&ring, &it) && spsc_push(&ring, &it), "pop then push");
    printf("  spsc: %u items in order\n", expect);

    printf(failures ? "test_lockfree: %d FAILED\n" : "test_lockfree: all passed\n", failures);
    return failures ? 1 : 0;
}

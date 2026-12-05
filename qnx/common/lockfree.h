/*
 * lockfree.h - the two lock-free structures spraysched uses between its threads.
 *
 *   seqlock: one writer publishes a small snapshot, readers copy it without ever
 *            blocking the writer. Reads are bounded: a reader that keeps colliding
 *            gives up and keeps its previous copy, so a high-priority reader can
 *            never spin on a preempted low-priority writer.
 *   spsc:    single-producer single-consumer ring of fixed-size items.
 *
 * C11 atomics only, no OS calls: tested on the host by tests/test_lockfree.c.
 */
#ifndef SPOTON_LOCKFREE_H
#define SPOTON_LOCKFREE_H

#include <stdatomic.h>
#include <stdint.h>
#include <string.h>

/* ---- seqlock ------------------------------------------------------------ */

typedef struct {
    atomic_uint seq; /* odd while the writer is inside */
} seqlock_t;

static inline void seqlock_init(seqlock_t *l)
{
    atomic_init(&l->seq, 0);
}

/* Writer side: copy src into the shared snapshot. One writer only. */
static inline void seqlock_write(seqlock_t *l, void *shared, const void *src, size_t size)
{
    unsigned s = atomic_load_explicit(&l->seq, memory_order_relaxed);

    atomic_store_explicit(&l->seq, s + 1, memory_order_release);
    atomic_thread_fence(memory_order_seq_cst);
    memcpy(shared, src, size);
    atomic_store_explicit(&l->seq, s + 2, memory_order_release);
}

/*
 * Reader side: copy the shared snapshot into dst. Returns 1 on a consistent copy,
 * 0 if every one of `tries` attempts collided with the writer (dst is then left
 * untouched, because the copy goes through tmp).
 */
static inline int seqlock_read(seqlock_t *l, const void *shared, void *dst, void *tmp, size_t size,
                               int tries)
{
    while (tries-- > 0) {
        unsigned s1 = atomic_load_explicit(&l->seq, memory_order_acquire);

        if (s1 & 1u) continue;
        memcpy(tmp, shared, size);
        atomic_thread_fence(memory_order_seq_cst);
        if (atomic_load_explicit(&l->seq, memory_order_acquire) == s1) {
            memcpy(dst, tmp, size);
            return 1;
        }
    }
    return 0;
}

/* ---- single-producer single-consumer ring -------------------------------- */

typedef struct {
    atomic_uint head;   /* next slot to write, owned by the producer */
    atomic_uint tail;   /* next slot to read, owned by the consumer */
    uint32_t    mask;   /* capacity - 1, capacity is a power of two */
    uint32_t    item;   /* item size in bytes */
    uint8_t    *buf;    /* capacity * item bytes, provided by the caller */
} spsc_t;

static inline void spsc_init(spsc_t *q, void *buf, uint32_t capacity_pow2, uint32_t item_size)
{
    atomic_init(&q->head, 0);
    atomic_init(&q->tail, 0);
    q->mask = capacity_pow2 - 1;
    q->item = item_size;
    q->buf = (uint8_t *)buf;
}

/* Producer: returns 1 if stored, 0 if the ring is full. */
static inline int spsc_push(spsc_t *q, const void *item)
{
    unsigned head = atomic_load_explicit(&q->head, memory_order_relaxed);
    unsigned tail = atomic_load_explicit(&q->tail, memory_order_acquire);

    if (head - tail > q->mask) return 0;
    memcpy(q->buf + (size_t)(head & q->mask) * q->item, item, q->item);
    atomic_store_explicit(&q->head, head + 1, memory_order_release);
    return 1;
}

/* Consumer: returns 1 if an item was copied out, 0 if the ring is empty. */
static inline int spsc_pop(spsc_t *q, void *item)
{
    unsigned tail = atomic_load_explicit(&q->tail, memory_order_relaxed);
    unsigned head = atomic_load_explicit(&q->head, memory_order_acquire);

    if (tail == head) return 0;
    memcpy(item, q->buf + (size_t)(tail & q->mask) * q->item, q->item);
    atomic_store_explicit(&q->tail, tail + 1, memory_order_release);
    return 1;
}

#endif /* SPOTON_LOCKFREE_H */

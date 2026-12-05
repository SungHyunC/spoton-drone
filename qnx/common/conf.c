/* conf.c - see conf.h. Pure C11. */
#include "conf.h"

#include <ctype.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static char *trim(char *s)
{
    char *end;

    while (*s && isspace((unsigned char)*s)) s++;
    end = s + strlen(s);
    while (end > s && isspace((unsigned char)end[-1])) end--;
    *end = '\0';
    return s;
}

static int add_line(conf_t *c, char *line)
{
    char *eq, *key, *value;

    line = trim(line);
    if (*line == '\0' || *line == '#') return 0;
    eq = strchr(line, '=');
    if (eq == NULL) return -1;
    *eq = '\0';
    key = trim(line);
    value = trim(eq + 1);
    if (*key == '\0' || strlen(key) >= CONF_MAX_KEY || strlen(value) >= CONF_MAX_VALUE) return -1;
    if (c->n >= CONF_MAX_ENTRIES) return -1;
    strcpy(c->e[c->n].key, key);
    strcpy(c->e[c->n].value, value);
    c->n++;
    return 0;
}

int conf_load_text(conf_t *c, const char *text)
{
    char line[CONF_MAX_KEY + CONF_MAX_VALUE + 8];
    int rc = 0;

    memset(c, 0, sizeof(*c));
    while (*text) {
        const char *nl = strchr(text, '\n');
        size_t len = nl ? (size_t)(nl - text) : strlen(text);

        if (len >= sizeof(line)) {
            rc = -1;
        } else {
            memcpy(line, text, len);
            line[len] = '\0';
            if (add_line(c, line) != 0) rc = -1;
        }
        text += len;
        if (*text == '\n') text++;
    }
    return rc;
}

int conf_load_file(conf_t *c, const char *path)
{
    char line[CONF_MAX_KEY + CONF_MAX_VALUE + 8];
    FILE *f = fopen(path, "r");
    int rc = 0;

    memset(c, 0, sizeof(*c));
    if (f == NULL) return -1;
    while (fgets(line, sizeof(line), f) != NULL) {
        if (strchr(line, '\n') == NULL && !feof(f)) {
            rc = -1; /* line too long */
            break;
        }
        if (add_line(c, line) != 0) rc = -1;
    }
    fclose(f);
    return rc;
}

static const char *find(const conf_t *c, const char *key)
{
    int i;

    for (i = 0; i < c->n; i++)
        if (strcmp(c->e[i].key, key) == 0) return c->e[i].value;
    return NULL;
}

const char *conf_str(const conf_t *c, const char *key, const char *fallback)
{
    const char *v = find(c, key);

    return v ? v : fallback;
}

static int parse_double(const char *v, double *out)
{
    char *end;

    if (v == NULL || *v == '\0') return -1;
    errno = 0;
    *out = strtod(v, &end);
    return (errno != 0 || *end != '\0') ? -1 : 0;
}

static int parse_long(const char *v, long *out)
{
    char *end;

    if (v == NULL || *v == '\0') return -1;
    errno = 0;
    *out = strtol(v, &end, 0);
    return (errno != 0 || *end != '\0') ? -1 : 0;
}

double conf_double(const conf_t *c, const char *key, double fallback)
{
    double d;

    return parse_double(find(c, key), &d) == 0 ? d : fallback;
}

long conf_long(const conf_t *c, const char *key, long fallback)
{
    long l;
    double d;
    const char *v = find(c, key);

    if (parse_long(v, &l) == 0) return l;
    if (parse_double(v, &d) == 0) return (long)d; /* "100.0" */
    return fallback;
}

static void note_missing(conf_t *c, const char *key)
{
    if (c->missing == 0) {
        strncpy(c->first_missing, key, CONF_MAX_KEY - 1);
        c->first_missing[CONF_MAX_KEY - 1] = '\0';
    }
    c->missing++;
}

double conf_need_double(conf_t *c, const char *key)
{
    double d = 0.0;

    if (parse_double(find(c, key), &d) != 0) note_missing(c, key);
    return d;
}

long conf_need_long(conf_t *c, const char *key)
{
    long l = 0;
    double d;
    const char *v = find(c, key);

    if (parse_long(v, &l) == 0) return l;
    if (parse_double(v, &d) == 0) return (long)d;
    note_missing(c, key);
    return 0;
}

int conf_list_item(const conf_t *c, const char *key, int index, char *out, size_t out_size)
{
    const char *v = find(c, key);
    int i = 0;

    if (v == NULL || out_size == 0) return -1;
    while (*v) {
        const char *comma = strchr(v, ',');
        size_t len = comma ? (size_t)(comma - v) : strlen(v);

        if (i == index) {
            while (len > 0 && isspace((unsigned char)*v)) { v++; len--; }
            while (len > 0 && isspace((unsigned char)v[len - 1])) len--;
            if (len >= out_size) return -1;
            memcpy(out, v, len);
            out[len] = '\0';
            return 0;
        }
        i++;
        v += len;
        if (*v == ',') v++;
    }
    return -1;
}

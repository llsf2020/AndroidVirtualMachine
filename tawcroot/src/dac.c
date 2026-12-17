/* Emulated Unix DAC. See include/dac.h. */

#include <stddef.h>
#include <stdint.h>

#include <sys/stat.h>

#include "dac.h"
#include "errno_neg.h"
#include "identity.h"
#include "io.h"
#include "namespace.h"
#include "owners.h"
#include "path_scratch.h"
#include "raw_sys.h"
#include "sysnr.h"
#include "tawc_uapi.h"

void tawcroot_dac_setup(void)
{
	tawcroot_namespace.session |= TAWC_NS_DAC;
}

int tawcroot_dac_on(void)
{
	return (tawcroot_namespace.session & (TAWC_NS_DAC | TAWC_NS_OWNERS)) ==
	       (TAWC_NS_DAC | TAWC_NS_OWNERS);
}

struct who {
	uint32_t uid, gid;
	const tawc_identity *id;
};

static int in_group(const struct who *w, uint32_t gid)
{
	if (w->gid == gid) return 1;
	for (uint32_t i = 0; i < w->id->ngroups && i < TAWC_IDENTITY_NGROUPS; i++)
		if (w->id->groups[i] == gid) return 1;
	return 0;
}

/* generic_permission() without ACLs. `st` already carries the virtual
 * owner. Root: read/write/search always, execute if any x bit is set. */
static int permitted(const struct who *w, const struct stat *st, int want)
{
	if (!want) return 1;
	unsigned m = (unsigned)st->st_mode;
	if (w->uid == 0) {
		if (!(want & TAWC_DAC_MAY_EXEC) || S_ISDIR(m)) return 1;
		return (m & 0111) != 0;
	}
	unsigned bits;
	if (st->st_uid == w->uid) bits = (m >> 6) & 7;
	else if (in_group(w, st->st_gid)) bits = (m >> 3) & 7;
	else bits = m & 7;
	return (bits & (unsigned)want) == (unsigned)want;
}

/* stat + virtual owner. Nonzero on a lookup error. */
static int vstat(int dirfd, const char *path, int follow, struct stat *st)
{
	if (TAWC_RAW(TAWC_SYS_fstatat, dirfd, (long)path, (long)st,
		     follow ? 0 : AT_SYMLINK_NOFOLLOW, 0, 0))
		return 1;
	tawcroot_owners_stat(st);
	return 0;
}

long tawcroot_dac_check(int dirfd, const char *path, int want, int flags)
{
	if (!tawcroot_dac_on() || !path) return 0;

	tawc_identity id;
	tawcroot_identity_get(&id);
	struct who w = { id.fsuid, id.fsgid, &id };
	if (flags & TAWC_DAC_REAL_IDS) { w.uid = id.ruid; w.gid = id.rgid; }
	/* Root needs no search or read/write permission anywhere. */
	if (w.uid == 0 && !(want & TAWC_DAC_MAY_EXEC)) return 0;

	TAWCROOT_PATH_SCRATCH_AUTO(scratch);
	char *buf = scratch->buf[0];
	size_t n = 0;
	while (path[n] && n + 1 < TAWCROOT_PATH_SCRATCH_SIZE) { buf[n] = path[n]; n++; }
	if (path[n]) return 0;  /* too long for us; the kernel decides */
	buf[n] = '\0';
	/* A trailing slash names the same object. */
	while (n > 1 && buf[n - 1] == '/') buf[--n] = '\0';

	struct stat st;
	if (!n || (n == 1 && buf[0] == '.')) {
		/* The dirfd itself (translated "/" or a bind root). */
		if (vstat(dirfd, ".", 1, &st)) return 0;
		return permitted(&w, &st, want) ? 0 : TAWC_EACCES;
	}

	/* Search permission on every directory below dirfd. Non-leaf
	 * symlinks were folded by the translator, so these are real dirs. */
	size_t last_slash = (size_t)-1;
	for (size_t i = 0; i < n; i++) {
		if (buf[i] != '/') continue;
		if (i == 0) { last_slash = 0; continue; }  /* absolute: from the host root */
		buf[i] = '\0';
		int err = vstat(dirfd, buf, 1, &st);
		buf[i] = '/';
		if (err || !S_ISDIR(st.st_mode)) return 0;  /* ENOENT/ENOTDIR are the kernel's */
		if (w.uid != 0 && !permitted(&w, &st, TAWC_DAC_MAY_EXEC)) return TAWC_EACCES;
		last_slash = i;
	}

	if (vstat(dirfd, buf, (flags & TAWC_DAC_FOLLOW) != 0, &st)) {
		if (!(flags & TAWC_DAC_CREATE)) return 0;
		/* Creating: write + search on the parent. */
		int err;
		if (last_slash == (size_t)-1) {
			err = vstat(dirfd, ".", 1, &st);
		} else if (last_slash == 0) {
			err = vstat(dirfd, "/", 1, &st);
		} else {
			buf[last_slash] = '\0';
			err = vstat(dirfd, buf, 1, &st);
			buf[last_slash] = '/';
		}
		if (err) return 0;
		return permitted(&w, &st, TAWC_DAC_MAY_WRITE | TAWC_DAC_MAY_EXEC) ? 0 : TAWC_EACCES;
	}
	/* Symlink permission bits mean nothing (O_PATH|O_NOFOLLOW, lstat-like). */
	if (S_ISLNK(st.st_mode)) return 0;
	return permitted(&w, &st, want) ? 0 : TAWC_EACCES;
}

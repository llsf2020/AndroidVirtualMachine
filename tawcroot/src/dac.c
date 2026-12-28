/* Emulated Unix DAC. See include/dac.h. */

#include <stddef.h>
#include <stdint.h>

#include <sys/stat.h>

#include "dac.h"
#include "errno_neg.h"
#include "identity.h"
#include "io.h"
#include "linkstore.h"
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

/* ---- rules ---------------------------------------------------------------- */

struct who {
	uint32_t uid, gid;
	tawc_identity id;
};

static void who_init(struct who *w, int real_ids)
{
	tawcroot_identity_get(&w->id);
	w->uid = real_ids ? w->id.ruid : w->id.fsuid;
	w->gid = real_ids ? w->id.rgid : w->id.fsgid;
}

static int in_group(const struct who *w, uint32_t gid)
{
	if (w->gid == gid) return 1;
	for (uint32_t i = 0; i < w->id.ngroups && i < TAWC_IDENTITY_NGROUPS; i++)
		if (w->id.groups[i] == gid) return 1;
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

/* ---- path walk ------------------------------------------------------------ */

#define WALK_DECIDED_ALLOW 1  /* nothing for us to decide: let the kernel answer */

struct walk {
	int dirfd;
	char *buf;          /* the path, trailing slashes stripped */
	size_t n;
	size_t last_slash;  /* (size_t)-1: leaf sits directly in dirfd */
	int is_dirfd;       /* the path names dirfd itself */
};

/* Copy the path and check search permission on every directory below
 * dirfd (non-leaf symlinks were folded by the translator, so these are
 * real directories). 0 = continue, WALK_DECIDED_ALLOW, or TAWC_EACCES. */
static long walk_begin(struct walk *wk, const struct who *w, int dirfd,
		       const char *path, char *buf)
{
	size_t n = 0;
	while (path[n] && n + 1 < TAWCROOT_PATH_SCRATCH_SIZE) { buf[n] = path[n]; n++; }
	if (path[n]) return WALK_DECIDED_ALLOW;  /* too long for us; the kernel decides */
	buf[n] = '\0';
	while (n > 1 && buf[n - 1] == '/') buf[--n] = '\0';

	wk->dirfd = dirfd;
	wk->buf = buf;
	wk->n = n;
	wk->last_slash = (size_t)-1;
	wk->is_dirfd = !n || (n == 1 && buf[0] == '.');
	if (wk->is_dirfd) return 0;

	struct stat st;
	for (size_t i = 0; i < n; i++) {
		if (buf[i] != '/') continue;
		if (i == 0) { wk->last_slash = 0; continue; }  /* absolute: from the host root */
		buf[i] = '\0';
		int err = vstat(dirfd, buf, 1, &st);
		buf[i] = '/';
		if (err || !S_ISDIR(st.st_mode)) return WALK_DECIDED_ALLOW;  /* ENOENT/ENOTDIR are the kernel's */
		if (!permitted(w, &st, TAWC_DAC_MAY_EXEC)) return TAWC_EACCES;
		wk->last_slash = i;
	}
	return 0;
}

static int leaf_stat(const struct walk *wk, int follow, struct stat *st)
{
	return vstat(wk->dirfd, wk->is_dirfd ? "." : wk->buf, follow, st);
}

static int parent_stat(struct walk *wk, struct stat *st)
{
	if (wk->last_slash == (size_t)-1) return vstat(wk->dirfd, ".", 1, st);
	if (wk->last_slash == 0) return vstat(wk->dirfd, "/", 1, st);
	wk->buf[wk->last_slash] = '\0';
	int err = vstat(wk->dirfd, wk->buf, 1, st);
	wk->buf[wk->last_slash] = '/';
	return err;
}

/* ---- checks --------------------------------------------------------------- */

long tawcroot_dac_check(int dirfd, const char *path, int want, int flags)
{
	if (!tawcroot_dac_on() || !path) return 0;
	struct who w;
	who_init(&w, (flags & TAWC_DAC_REAL_IDS) != 0);
	/* Root needs no search or read/write permission anywhere. */
	if (w.uid == 0 && !(want & TAWC_DAC_MAY_EXEC)) return 0;

	TAWCROOT_PATH_SCRATCH_AUTO(scratch);
	struct walk wk;
	long r = walk_begin(&wk, &w, dirfd, path, scratch->buf[0]);
	if (r) return r == WALK_DECIDED_ALLOW ? 0 : r;

	struct stat st;
	if (leaf_stat(&wk, (flags & TAWC_DAC_FOLLOW) != 0, &st)) {
		if (!(flags & TAWC_DAC_CREATE) || wk.is_dirfd) return 0;
		/* Creating: write + search on the parent. */
		if (parent_stat(&wk, &st)) return 0;
		return permitted(&w, &st, TAWC_DAC_MAY_WRITE | TAWC_DAC_MAY_EXEC) ? 0 : TAWC_EACCES;
	}
	/* Symlink permission bits mean nothing (O_PATH|O_NOFOLLOW, lstat-like). */
	if (S_ISLNK(st.st_mode)) return 0;
	return permitted(&w, &st, want) ? 0 : TAWC_EACCES;
}

static long fd_stat(int fd, struct stat *st)
{
	long rc = TAWC_RAW(TAWC_SYS_fstat, fd, (long)st, 0, 0, 0, 0);
	if (!rc) tawcroot_owners_stat(st);
	return rc;
}

long tawcroot_dac_check_exec_fd(int fd)
{
	if (!tawcroot_dac_on()) return 0;
	struct stat st;
	long rc = fd_stat(fd, &st);
	if (rc) return rc;
	struct who w;
	who_init(&w, 0);
	return permitted(&w, &st, TAWC_DAC_MAY_EXEC) ? 0 : TAWC_EACCES;
}

long tawcroot_dac_check_link(int fd, const char *path, int follow)
{
	if (!tawcroot_dac_on()) return 0;
	struct who w;
	who_init(&w, 0);
	if (!w.uid) return 0;

	struct stat st;
	if (!path) {
		long rc = fd_stat(fd, &st);
		if (rc) return rc;
	} else {
		TAWCROOT_PATH_SCRATCH_AUTO(scratch);
		struct walk wk;
		long rc = walk_begin(&wk, &w, fd, path, scratch->buf[0]);
		if (rc) return rc == WALK_DECIDED_ALLOW ? 0 : rc;
		/* An emulated name is a symlink on the host. Check the
		 * stored inode, preserving nofollow for genuine symlinks. */
		char tok[TAWCROOT_LINK_TOKEN_MAX];
		if (!follow && tawcroot_store_link_fd >= 0 &&
		    tawcroot_link_leaf_token(fd, path, tok, sizeof tok) == 1) {
			if (vstat(tawcroot_store_link_fd, tok, 0, &st)) return 0;
		} else if (leaf_stat(&wk, follow, &st)) return 0;
	}
	if (w.uid == st.st_uid) return 0;
	if (!S_ISREG(st.st_mode) || (st.st_mode & S_ISUID) ||
	    ((st.st_mode & S_ISGID) && (st.st_mode & S_IXGRP))) return TAWC_EPERM;
	return permitted(&w, &st, TAWC_DAC_MAY_READ | TAWC_DAC_MAY_WRITE) ? 0 : TAWC_EPERM;
}

/* Changing a directory's .. entry requires write permission on it.
 * Compare parent inodes, since different dirfds can name the same parent. */
long tawcroot_dac_check_move(int oldfd, const char *oldpath,
                             int newfd, const char *newpath, int exchange)
{
	if (!tawcroot_dac_on()) return 0;
	struct who w;
	who_init(&w, 0);
	if (!w.uid) return 0;
	TAWCROOT_PATH_SCRATCH_AUTO(scratch);
	struct walk wk;
	struct stat a, b, leaf;
	long rc = walk_begin(&wk, &w, oldfd, oldpath, scratch->buf[0]);
	if (rc) return rc == WALK_DECIDED_ALLOW ? 0 : rc;
	if (parent_stat(&wk, &a) || leaf_stat(&wk, 0, &leaf)) return 0;
	int denied = S_ISDIR(leaf.st_mode) && !permitted(&w, &leaf, TAWC_DAC_MAY_WRITE);
	if (!denied && !exchange) return 0;
	rc = walk_begin(&wk, &w, newfd, newpath, scratch->buf[0]);
	if (rc) return rc == WALK_DECIDED_ALLOW ? 0 : rc;
	if (parent_stat(&wk, &b) || (a.st_dev == b.st_dev && a.st_ino == b.st_ino)) return 0;
	if (denied) return TAWC_EACCES;
	if (!leaf_stat(&wk, 0, &leaf) && S_ISDIR(leaf.st_mode) &&
	    !permitted(&w, &leaf, TAWC_DAC_MAY_WRITE)) return TAWC_EACCES;
	return 0;
}

long tawcroot_dac_check_create(int dirfd, const char *path)
{
	if (!tawcroot_dac_on() || !path) return 0;
	struct who w;
	who_init(&w, 0);
	if (w.uid == 0) return 0;

	TAWCROOT_PATH_SCRATCH_AUTO(scratch);
	struct walk wk;
	long r = walk_begin(&wk, &w, dirfd, path, scratch->buf[0]);
	if (r) return r == WALK_DECIDED_ALLOW ? 0 : r;
	if (wk.is_dirfd) return 0;

	struct stat st;
	/* An existing name: the kernel's EEXIST comes before permission. */
	if (!leaf_stat(&wk, 0, &st)) return 0;
	if (parent_stat(&wk, &st)) return 0;
	return permitted(&w, &st, TAWC_DAC_MAY_WRITE | TAWC_DAC_MAY_EXEC) ? 0 : TAWC_EACCES;
}

long tawcroot_dac_check_delete(int dirfd, const char *path)
{
	if (!tawcroot_dac_on() || !path) return 0;
	struct who w;
	who_init(&w, 0);
	if (w.uid == 0) return 0;

	TAWCROOT_PATH_SCRATCH_AUTO(scratch);
	struct walk wk;
	long r = walk_begin(&wk, &w, dirfd, path, scratch->buf[0]);
	if (r) return r == WALK_DECIDED_ALLOW ? 0 : r;
	if (wk.is_dirfd) return 0;

	struct stat dir, leaf;
	if (parent_stat(&wk, &dir)) return 0;
	if (!permitted(&w, &dir, TAWC_DAC_MAY_WRITE | TAWC_DAC_MAY_EXEC)) return TAWC_EACCES;
	/* Sticky directory (/tmp, /data/local/tmp): only the file's or the
	 * directory's owner may remove an entry. The kernel answers EPERM. */
	if ((dir.st_mode & S_ISVTX) && dir.st_uid != w.uid &&
	    !leaf_stat(&wk, 0, &leaf) && leaf.st_uid != w.uid)
		return TAWC_EPERM;
	return 0;
}

long tawcroot_dac_check_times(int dirfd, const char *path, int follow, int to_now)
{
	if (!tawcroot_dac_on() || !path) return 0;
	struct who w;
	who_init(&w, 0);
	if (w.uid == 0) return 0;

	TAWCROOT_PATH_SCRATCH_AUTO(scratch);
	struct walk wk;
	long r = walk_begin(&wk, &w, dirfd, path, scratch->buf[0]);
	if (r) return r == WALK_DECIDED_ALLOW ? 0 : r;

	struct stat st;
	if (leaf_stat(&wk, follow, &st)) return 0;
	if (st.st_uid == w.uid) return 0;
	/* "Now" may be set by anyone who can write; explicit times only by the owner. */
	if (to_now) return permitted(&w, &st, TAWC_DAC_MAY_WRITE) ? 0 : TAWC_EACCES;
	return TAWC_EPERM;
}

long tawcroot_dac_check_owner(int dirfd, const char *path, int follow)
{
	if (!tawcroot_dac_on() || !path) return 0;
	struct who w;
	who_init(&w, 0);
	if (w.uid == 0) return 0;

	TAWCROOT_PATH_SCRATCH_AUTO(scratch);
	struct walk wk;
	long r = walk_begin(&wk, &w, dirfd, path, scratch->buf[0]);
	if (r) return r == WALK_DECIDED_ALLOW ? 0 : r;

	struct stat st;
	if (leaf_stat(&wk, follow, &st)) return 0;
	return st.st_uid == w.uid ? 0 : TAWC_EPERM;
}

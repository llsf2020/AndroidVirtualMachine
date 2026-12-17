/* Emulated Unix DAC (`--dac`, needs `--owners`).
 *
 * The host kernel sees one uid (the app's) on every guest file, so on
 * its own it never denies one guest uid access to another's files. With
 * --dac, path syscalls first run Linux's generic_permission() rules
 * (owner / group / other mode bits, no ACLs) against the virtual
 * identity (identity.h) and the virtual owner (owners.h); the real mode
 * bits are the file's own, since chmod passes through to the kernel.
 *
 * Best effort, NOT a security boundary: guest native code can bypass
 * tawcroot (see docs/tawcroot/overview.md "What it explicitly is not"
 * and docs/avm/DESIGN.md §5). It reproduces a real device's behaviour
 * for well-behaved software, e.g. app A cannot open app B's 0700 data
 * directory.
 *
 * Covered: openat/open (leaf r/w, O_CREAT on the parent, search on every
 * directory component below the translated dirfd), faccessat/access
 * (real ids, as the kernel does). Root (fsuid 0) bypasses read/write and
 * search; execute needs any x bit on a non-directory.
 */

#pragma once

#define TAWC_DAC_MAY_EXEC  1
#define TAWC_DAC_MAY_WRITE 2
#define TAWC_DAC_MAY_READ  4

/* tawcroot_dac_check flags */
#define TAWC_DAC_FOLLOW   1  /* follow a leaf symlink */
#define TAWC_DAC_REAL_IDS 2  /* access(2): real uid/gid instead of fs ids */
#define TAWC_DAC_CREATE   4  /* O_CREAT: a missing leaf needs w+x on its parent */

/* --dac: turn the session on (inherited across fork/exec). Call after
 * tawcroot_owners_setup succeeded. */
void tawcroot_dac_setup(void);
int  tawcroot_dac_on(void);

/* Check `want` (TAWC_DAC_MAY_*) on `path` relative to the host dirfd a
 * path translation produced. 0 = allowed (or nothing to decide: lookup
 * errors are left for the real syscall to report), TAWC_EACCES = denied. */
long tawcroot_dac_check(int dirfd, const char *path, int want, int flags);

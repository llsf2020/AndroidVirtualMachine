/* static_dac_check: `--owners --dac` emulated permission checks.
 *
 *   static_dac_check DIR   as root, lay out files owned by two app uids
 *       and root, then check from children running as each uid that
 *       open/openat and access follow the owner/group/other bits, search
 *       permission on directories and O_CREAT's parent rule; that
 *       mkdir/mknod/symlink/unlink/rmdir/rename need w+x on the parent
 *       (and the sticky-bit owner rule), truncate needs w, chmod needs
 *       ownership; and that root bypasses all of it.
 *
 * Exit 42 on success, otherwise the failing step.
 */

#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <grp.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>

#define APP_A 10001
#define APP_B 10002
#define GROUP_G 5000

#define FAIL(n) do { fprintf(stderr, "static_dac_check: step %d (line %d) errno=%d\n", n, __LINE__, errno); _exit(n); } while (0)

static char path_buf[4][512];
static const char *g_dir;

static const char *at(int slot, const char *name)
{
	snprintf(path_buf[slot], sizeof path_buf[slot], "%s/%s", g_dir, name);
	return path_buf[slot];
}

static void make_dir(const char *name, mode_t mode, uid_t uid, gid_t gid, int step)
{
	if (mkdir(at(0, name), mode) && errno != EEXIST) FAIL(step);
	if (chmod(at(0, name), mode) || chown(at(0, name), uid, gid)) FAIL(step);
}

static void make_file(const char *name, mode_t mode, uid_t uid, gid_t gid, int step)
{
	int fd = open(at(0, name), O_CREAT | O_WRONLY | O_CLOEXEC, mode);
	if (fd < 0) FAIL(step);
	close(fd);
	if (chmod(at(0, name), mode) || chown(at(0, name), uid, gid)) FAIL(step);
}

/* open must succeed */
static void can_open(const char *name, int flags, int step)
{
	int fd = open(at(1, name), flags | O_CLOEXEC, 0644);
	if (fd < 0) FAIL(step);
	close(fd);
}

/* open must fail with EACCES */
static void no_open(const char *name, int flags, int step)
{
	errno = 0;
	int fd = open(at(1, name), flags | O_CLOEXEC, 0644);
	if (fd >= 0 || errno != EACCES) {
		fprintf(stderr, "static_dac_check: open %s got fd=%d errno=%d, want EACCES\n", name, fd, errno);
		FAIL(step);
	}
}

static void access_is(const char *name, int mode, int want_errno, int step)
{
	errno = 0;
	int rc = access(at(1, name), mode);
	if (want_errno ? (rc == 0 || errno != want_errno) : rc != 0) {
		fprintf(stderr, "static_dac_check: access %s %d got rc=%d errno=%d\n", name, mode, rc, errno);
		FAIL(step);
	}
}

/* rc must be -1 with `want` errno */
static void fails(int rc, int want, const char *what, int step)
{
	if (rc != -1 || errno != want) {
		fprintf(stderr, "static_dac_check: %s got rc=%d errno=%d, want errno %d\n", what, rc, errno, want);
		FAIL(step);
	}
}

static void become(uid_t uid, gid_t gid, const gid_t *groups, size_t ngroups, int step)
{
	if (setgroups(ngroups, groups) || setresgid(gid, gid, gid) || setresuid(uid, uid, uid)) FAIL(step);
}

static int as_app_b(void)
{
	gid_t groups[] = { APP_B, GROUP_G };
	become(APP_B, APP_B, groups, 2, 20);
	/* App A's private dir: no search, no listing. */
	no_open("a/secret", O_RDONLY, 21);
	no_open("a", O_RDONLY | O_DIRECTORY, 22);
	access_is("a/secret", R_OK, EACCES, 23);
	access_is("a", F_OK, 0, 24);
	/* Root's public dir: read yes, write and create no. */
	can_open("pub/ro", O_RDONLY, 25);
	no_open("pub/ro", O_WRONLY, 26);
	no_open("pub/ro", O_RDONLY | O_TRUNC, 27);
	can_open("pub/wr", O_RDWR, 28);
	no_open("pub/new", O_CREAT | O_WRONLY, 29);
	access_is("pub/ro", R_OK, 0, 30);
	access_is("pub/ro", W_OK, EACCES, 31);
	/* Group bits through a supplementary group. */
	can_open("g", O_RDONLY | O_DIRECTORY, 32);
	can_open("g/f", O_RDONLY, 33);
	/* 0711: search without listing. */
	can_open("b/visible", O_RDONLY, 34);
	no_open("b", O_RDONLY | O_DIRECTORY, 35);
	/* O_PATH needs only search. */
	can_open("pub/ro", O_PATH, 36);

	/* Changing root's directory: no. */
	errno = 0; fails(mkdir(at(1, "pub/x"), 0755), EACCES, "mkdir pub/x", 50);
	errno = 0; fails(mknod(at(1, "pub/fifo"), S_IFIFO | 0644, 0), EACCES, "mknod pub/fifo", 51);
	errno = 0; fails(symlink("ro", at(1, "pub/l")), EACCES, "symlink pub/l", 52);
	errno = 0; fails(unlink(at(1, "pub/ro")), EACCES, "unlink pub/ro", 53);
	errno = 0; fails(rename(at(1, "pub/ro"), at(2, "pub/ro2")), EACCES, "rename pub/ro", 54);
	errno = 0; fails(truncate(at(1, "pub/ro"), 0), EACCES, "truncate pub/ro", 55);
	errno = 0; fails(chmod(at(1, "pub/ro"), 0666), EPERM, "chmod pub/ro", 56);
	/* An existing name: EEXIST before permission, as the kernel does. */
	errno = 0; fails(mkdir(at(1, "pub"), 0755), EEXIST, "mkdir pub", 57);
	/* Sticky dir: not app A's file, yes our own. */
	errno = 0; fails(unlink(at(1, "t/fa")), EPERM, "unlink t/fa", 58);
	if (mkdir(at(1, "t/mine"), 0755) || rmdir(at(1, "t/mine"))) FAIL(59);
	/* Plain world-writable dir: anyone may remove entries. */
	if (unlink(at(1, "s/fa"))) FAIL(60);
	/* Into our own dir (rename target created) from a writable one. */
	if (rename(at(1, "s/fb"), at(2, "b2/fb"))) FAIL(61);
	/* link: the new name is a create in root's dir. */
	errno = 0; fails(link(at(1, "pub/ro"), at(2, "pub/hl")), EACCES, "link pub/hl", 62);
	/* The destination is writable. Source ownership or safe read/write
	 * access is still required, including for an open descriptor. */
	errno = 0; fails(link(at(1, "pub/ro"), at(2, "b2/ro")), EPERM, "link foreign ro", 78);
	int fd = open(at(1, "pub/ro"), O_PATH);
	if (fd < 0) FAIL(79);
	errno = 0; fails(linkat(fd, "", AT_FDCWD, at(2, "b2/fd"), AT_EMPTY_PATH), EPERM, "link fd", 80);
	errno = 0; fails(linkat(fd, "", AT_FDCWD, at(2, "pub/fd"), AT_EMPTY_PATH), EACCES, "link fd parent", 81);
	close(fd);
	if (link(at(1, "pub/wr"), at(2, "b2/shared"))) FAIL(82);
	if (link(at(1, "b2/fb"), at(2, "b2/owned"))) FAIL(83);
	/* Same parent does not change .., even for a non-writable directory. */
	if (rename(at(1, "s/dir"), at(2, "s/moved"))) FAIL(84);
	errno = 0; fails(rename(at(1, "s/moved"), at(2, "b2/moved")), EACCES, "move foreign dir", 85);
	if (mkdir(at(1, "b2/mine"), 0700)) FAIL(86);
	errno = 0; fails(syscall(SYS_renameat2, AT_FDCWD, at(1, "b2/mine"), AT_FDCWD,
	                         at(2, "s/moved"), 2 /* RENAME_EXCHANGE */), EACCES, "exchange dirs", 87);
	if (rename(at(1, "b2/mine"), at(2, "s/mine"))) FAIL(88);
	/* utimensat: "now" with write permission yes, explicit times no. */
	if (utimensat(AT_FDCWD, at(1, "pub/wr"), NULL, 0)) FAIL(63);
	struct timespec ts[2] = { { 1, 0 }, { 1, 0 } };
	errno = 0; fails(utimensat(AT_FDCWD, at(1, "pub/wr"), ts, 0), EPERM, "utimensat pub/wr times", 64);
	errno = 0; fails(utimensat(AT_FDCWD, at(1, "pub/ro"), NULL, 0), EACCES, "utimensat pub/ro now", 65);
	struct timespec omit[2] = { { 0, UTIME_OMIT }, { 0, UTIME_OMIT } };
	if (utimensat(AT_FDCWD, at(1, "pub/ro"), omit, 0)) FAIL(66);
	/* execve: root's 0700 file. The host kernel would run it (the app
	 * uid owns every file); the emulated rules must not. */
	char *const no_args[] = { "x", NULL };
	errno = 0; fails(execv(at(1, "pub/rootonly"), no_args), EACCES, "execv pub/rootonly", 67);
	fd = open(at(1, "pub/rootonly"), O_PATH);
	if (fd < 0) FAIL(89);
	errno = 0; fails(syscall(SYS_execveat, fd, "", no_args, no_args, AT_EMPTY_PATH), EACCES, "exec fd", 90);
	close(fd);
	return 0;
}

static int as_app_a(void)
{
	gid_t groups[] = { APP_A };
	become(APP_A, APP_A, groups, 1, 40);
	can_open("a/secret", O_RDWR, 41);
	can_open("a", O_RDONLY | O_DIRECTORY, 42);
	can_open("a/new", O_CREAT | O_WRONLY, 43);
	/* Not in GROUP_G: 0750 dir is closed. */
	no_open("g/f", O_RDONLY, 44);
	/* Our own tree: everything goes. */
	if (chmod(at(1, "a/secret"), 0640) || mkdir(at(1, "a/sub"), 0700)) FAIL(45);
	if (rename(at(1, "a/secret"), at(2, "a/secret2")) || rename(at(1, "a/secret2"), at(2, "a/secret"))) FAIL(46);
	if (truncate(at(1, "a/secret"), 0) || rmdir(at(1, "a/sub"))) FAIL(47);
	return 0;
}

static int run_child(int (*fn)(void), int step)
{
	pid_t pid = fork();
	if (pid < 0) FAIL(step);
	if (pid == 0) _exit(fn());
	int status;
	if (waitpid(pid, &status, 0) != pid || !WIFEXITED(status) || WEXITSTATUS(status)) {
		fprintf(stderr, "static_dac_check: child exited %d\n", WEXITSTATUS(status));
		FAIL(step);
	}
	return 0;
}

int main(int argc, char **argv)
{
	if (argc != 2) return 2;
	g_dir = argv[1];
	if (mkdir(g_dir, 0755) && errno != EEXIST) FAIL(1);

	make_dir("a", 0700, APP_A, APP_A, 2);
	make_file("a/secret", 0600, APP_A, APP_A, 3);
	make_dir("pub", 0755, 0, 0, 4);
	make_file("pub/ro", 0644, 0, 0, 5);
	make_file("pub/wr", 0666, 0, 0, 6);
	make_dir("g", 0750, 0, GROUP_G, 7);
	make_file("g/f", 0640, 0, GROUP_G, 8);
	/* App A's 0711 dir: others (app B) may search it, not list it. */
	make_dir("b", 0711, APP_A, APP_A, 9);
	make_file("b/visible", 0644, APP_A, APP_A, 10);
	make_dir("t", 01777, 0, 0, 70);
	make_file("t/fa", 0644, APP_A, APP_A, 71);
	make_dir("s", 0777, 0, 0, 72);
	make_dir("s/dir", 0755, APP_A, APP_A, 91);
	make_file("s/fa", 0644, APP_A, APP_A, 73);
	make_file("s/fb", 0644, APP_B, APP_B, 74);
	make_dir("b2", 0700, APP_B, APP_B, 75);
	make_file("pub/rootonly", 0700, 0, 0, 77);

	run_child(as_app_b, 11);
	run_child(as_app_a, 12);

	/* Root bypasses read/write and search. */
	can_open("a/secret", O_RDWR, 13);
	can_open("g/f", O_RDONLY, 14);
	access_is("a/secret", W_OK, 0, 15);
	if (chmod(at(1, "pub/ro"), 0600) || unlink(at(1, "t/fa")) || mkdir(at(1, "pub/rootdir"), 0755)) FAIL(76);
	return 42;
}

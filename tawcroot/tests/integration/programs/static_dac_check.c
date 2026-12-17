/* static_dac_check: `--owners --dac` emulated permission checks.
 *
 *   static_dac_check DIR   as root, lay out files owned by two app uids
 *       and root, then check from children running as each uid that
 *       open/openat and access follow the owner/group/other bits, search
 *       permission on directories and O_CREAT's parent rule, and that
 *       root bypasses read/write/search.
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

	run_child(as_app_b, 11);
	run_child(as_app_a, 12);

	/* Root bypasses read/write and search. */
	can_open("a/secret", O_RDWR, 13);
	can_open("g/f", O_RDONLY, 14);
	access_is("a/secret", W_OK, 0, 15);
	return 42;
}

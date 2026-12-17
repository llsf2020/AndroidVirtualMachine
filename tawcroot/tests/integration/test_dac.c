/* `--owners --dac`: emulated permission checks under production
 * tawcroot. The rootfs gets its own parent dir so the store
 * (<rootfs>/../tawcroot) and its owners table are this test's alone. */

#include <cleat/test.h>
#include <cleat/subproc.h>
#include <stc/cstr.h>

#include <limits.h>
#include <stdio.h>
#include <sys/stat.h>

#include "rootfs_helpers.h"

#ifndef PATH_MAX
# define PATH_MAX 4096
#endif

#ifndef TAWCROOT_TEST_TMPDIR
# define TAWCROOT_TEST_TMPDIR "/tmp"
#endif

#define DAC_BASE   TAWCROOT_TEST_TMPDIR "/tawcroot-test-dac"
#define DAC_ROOTFS DAC_BASE "/rootfs"

/* cleat's assertions need the test body's context, so this only reports. */
static bool dac_rootfs(void)
{
	rh_rmrf(DAC_BASE);
	char p[PATH_MAX];
	snprintf(p, sizeof p, "%s/bin", DAC_ROOTFS);
	if (!rh_mkdir_p(p, 0755)) return false;
	snprintf(p, sizeof p, "%s/bin/static_dac_check", DAC_ROOTFS);
	return rh_copy_file(TAWCROOT_STATIC_DAC_CHECK_BIN, p, 0755);
}

static int run_tawcroot(const char *const *argv)
{
	VecStr cmd = c_init(vec_str, {argv[0]});
	for (const char *const *p = argv + 1; *p; p++) vec_str_push(&cmd, *p);
	int rc = -1;
	FailableResult res = run_subproc((SubprocArgs){ .vec_cmd = cmd, .exit_code = &rc });
	failable_result_drop(&res);
	return rc;
}

test(prod_dac_checks)
{
	test_true(dac_rootfs());
	const char *argv[] = {
		TAWCROOT_PROD_BIN, "-r", DAC_ROOTFS, "--owners", "--dac", "--",
		"/bin/static_dac_check", "/work", NULL,
	};
	test_int_eq(run_tawcroot(argv), 42);
	rh_rmrf(DAC_BASE);
}

/* --dac decides from virtual owners; without --owners it is a usage error. */
test(prod_dac_needs_owners)
{
	test_true(dac_rootfs());
	const char *argv[] = {
		TAWCROOT_PROD_BIN, "-r", DAC_ROOTFS, "--dac", "--",
		"/bin/static_dac_check", "/work", NULL,
	};
	test_int_eq(run_tawcroot(argv), 2);
	rh_rmrf(DAC_BASE);
}

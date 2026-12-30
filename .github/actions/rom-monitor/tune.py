"""Apply resource limits to a disposable Android 13 source checkout."""
import os
import re
from pathlib import Path

POOL = 'Pool: blueprint.NewBuiltinPool("highmem_pool"),'
JAVA_POOL = 'Pool: avmJavaCompilePool,'
CONTEXT = 'pctx = android.NewPackageContext("android/soong/java")'
DECL = 'avmJavaCompilePool = pctx.StaticPool("avmJavaCompile", blueprint.PoolParams{Depth: 1})'
JVM_RULES = {
    "builder.go": ("javac", "turbine"),
    "dex.go": ("d8", "r8"),
    "kotlin.go": ("kotlinc", "kaptStubs"),
}


def limit_jvm(text, rules, guard=False):
    # Allow one frontend and one dexer concurrently. D8/R8 also compete
    # with Rust and link tasks for the existing high-memory slot.
    if "javac" in rules:
        if text.count(CONTEXT) != 1 or DECL in text:
            raise ValueError("Unexpected Java package context")
        text = text.replace(CONTEXT, CONTEXT + "\n\t" + DECL)
    # Match the declaration and the immediately following parameter block.
    # Never attach the pool to an unrelated rule if upstream changes layout.
    for rule in rules:
        pattern = (
            rf'pctx\.(?:MultiCommandRemoteStaticRules|RemoteStaticRules|AndroidRemoteStaticRule)\("{rule}",[^\n]*\n'
            r'[ \t]+blueprint\.RuleParams\{\n([ \t]+)(?=Command:)'
        )
        pool = POOL if rule in ("d8", "r8") else JAVA_POOL
        pattern += r"(Command:[ \t]*)"
        gate = '". /aosp/java-guard.sh && " + ' if guard else ""

        def inject(match):
            head = match[0][:-len(match[2])]
            return head + pool + "\n" + match[1] + match[2] + gate

        text, count = re.subn(pattern, inject, text)
        if count != 1:
            raise ValueError(f"Unexpected Android 13 rule for {rule}")
    return text


def tune(src, settings):
    patches = {
        "blueprint/bootstrap/bootstrap.go": (
            'env -i $env "$$BUILDER"', 'env -i $env ' + settings + ' "$$BUILDER"'),
        "soong/rust/builder.go": ('Command: "$envVars $rustcCmd ', None),
        "soong/cc/builder.go": ('Command: "$reTemplate$ldCmd ${crtBegin}', None),
    }
    changes = {}
    for name, (old, replacement) in patches.items():
        path = src / "build" / name
        text = path.read_text()
        if text.count(old) != 1 or POOL in text:
            raise ValueError(f"Unexpected Android 13 rule in {name}")
        if replacement is None:
            if os.environ.get("AVM_GUARD") == "1":
                command = old.replace('Command: "', 'Command: ". /aosp/java-guard.sh && ', 1)
            else:
                command = old
            replacement = POOL + '\n\t\t\t' + command
        changes[path] = text.replace(old, replacement)
    for name, rules in JVM_RULES.items():
        path = src / "build/soong/java" / name
        changes[path] = limit_jvm(path.read_text(), rules, os.environ.get("AVM_GUARD") == "1")
    for path, text in changes.items():
        path.write_text(text)


if __name__ == "__main__":
    settings = "GOGC=20 GOMAXPROCS={GOMAXPROCS} GOMEMLIMIT={GOMEMLIMIT}".format(**os.environ)
    tune(Path(os.environ["SRC"]), settings)
    print("Soong launcher:", settings, "Java/Kotlin frontend pool=1, D8/R8 share highmem_pool with Rust and links")

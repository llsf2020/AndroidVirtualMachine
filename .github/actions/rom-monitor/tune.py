"""Apply resource limits to a disposable Android 13 source checkout."""
import os
from pathlib import Path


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
        if text.count(old) != 1 or 'Pool: blueprint.NewBuiltinPool("highmem_pool")' in text:
            raise ValueError(f"Unexpected Android 13 rule in {name}")
        if replacement is None:
            replacement = 'Pool: blueprint.NewBuiltinPool("highmem_pool"),\n\t\t\t' + old
        changes[path] = text.replace(old, replacement)
    for path, text in changes.items():
        path.write_text(text)


if __name__ == "__main__":
    settings = "GOGC=20 GOMAXPROCS={GOMAXPROCS} GOMEMLIMIT={GOMEMLIMIT}".format(**os.environ)
    tune(Path(os.environ["SRC"]), settings)
    print("Soong launcher:", settings, "Rust and C++ links share highmem_pool")

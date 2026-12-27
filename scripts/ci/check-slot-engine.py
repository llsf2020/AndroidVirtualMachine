"""Verify that the slot contains the rootless runtime for each supported ABI."""
import sys
from zipfile import ZipFile

TOOLS = ("tawcroot", "binderd", "vine_helper", "vine_wl", "vine_pulse",
         "vine_lmkd", "vine_hal_service", "vine_gralloc", "vine_vold_shim")


def check(apk):
    with ZipFile(apk) as archive:
        for abi in ("arm64-v8a", "x86_64"):
            for tool in TOOLS:
                path = f"lib/{abi}/lib{tool}.so"
                if path not in archive.namelist() or not archive.getinfo(path).file_size:
                    raise SystemExit(f"{apk}: missing or empty {path}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Expected one slot APK")
    check(sys.argv[1])

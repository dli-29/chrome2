#!/usr/bin/env python3
"""relocate_qt.py PREFIX DEPS_LIB_DIR  - make unpacked Homebrew Qt bottles usable outside Homebrew.
Rewrites the '@@HOMEBREW_PREFIX@@/opt/<formula>/lib/...' names in every Mach-O under PREFIX:
  Qt's own libraries  -> @rpath/<Framework>.framework/Versions/A/<Framework>   (ids and references)
  other libraries     -> DEPS_LIB_DIR/<name>.dylib                             (the engine bundle's lib folder)
then signs each changed file ad hoc, and checks that every reference resolves to a file on disk."""
import os, shutil, struct, subprocess, sys

PLACE = "@@HOMEBREW_PREFIX@@/opt/"
INT = shutil.which("install_name_tool") or shutil.which("llvm-install-name-tool-18")

def load_commands(path):
    with open(path, "rb") as fh:
        data = fh.read(1 << 20)
    if data[:4] != b"\xcf\xfa\xed\xfe":
        return None
    ncmds, kind = struct.unpack("<I", data[16:20])[0], struct.unpack("<I", data[12:16])[0]
    out, p = {"kind": kind, "id": None, "libs": [], "rpaths": []}, 32
    for _ in range(ncmds):
        cmd, size = struct.unpack("<II", data[p:p + 8])
        text = lambda: data[p + struct.unpack("<I", data[p + 8:p + 12])[0]:p + size].split(b"\0")[0].decode()
        if cmd == 0xd: out["id"] = text()
        elif cmd & 0x7fffffff in (0xc, 0x18, 0x1f, 0x23): out["libs"].append(text())
        elif cmd & 0x7fffffff == 0x1c: out["rpaths"].append(text())
        p += size
    return out

def new_name(old, deps):
    if not old.startswith(PLACE):
        return old
    formula, _, rest = old[len(PLACE):].partition("/lib/")
    return "@rpath/" + rest if formula.startswith("qt") else os.path.join(deps, rest)

def main(prefix, deps):
    prefix, deps, changed, bad = os.path.realpath(prefix), os.path.realpath(deps), 0, []
    for folder, _, names in os.walk(prefix):
        for name in names:
            path = os.path.join(folder, name)
            if os.path.islink(path) or not os.path.isfile(path): continue
            lc = load_commands(path)
            if lc is None: continue
            args = []
            if lc["id"] and lc["id"].startswith(PLACE): args += ["-id", new_name(lc["id"], deps)]
            for lib in lc["libs"]:
                if lib.startswith(PLACE): args += ["-change", lib, new_name(lib, deps)]
            if args:
                os.chmod(path, os.stat(path).st_mode | 0o200)
                subprocess.run([INT, *args, path], check=True, stderr=subprocess.DEVNULL)
                if sys.platform == "darwin":  # same command as tools/engine/build_bundle.py sign_all()
                    sign = ["codesign", "--force", "--sign", "-", "--timestamp=none"]
                    if subprocess.run([*sign, path], stderr=subprocess.DEVNULL).returncode:
                        if ".framework/" not in path: sys.exit("codesign failed: " + path)
                        subprocess.run([*sign, path.split(".framework/")[0] + ".framework/Versions/A"], check=True)
                changed += 1
            here = os.path.dirname(path)
            for lib in load_commands(path)["libs"]:
                if lib.startswith(("/usr/lib/", "/System/")): continue
                if lib.startswith("@rpath/"):
                    roots = [r.replace("@loader_path", here).replace("@executable_path", here) for r in lc["rpaths"]]
                    ok = any(os.path.exists(os.path.join(r, lib[7:])) for r in roots)
                else:
                    ok = os.path.exists(lib)
                if not ok: bad.append((os.path.relpath(path, prefix), lib))
    print(f"relocated {changed} Mach-O files under {prefix}")
    for item in bad: print("UNRESOLVED", *item)
    return bad

if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])

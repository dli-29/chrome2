#!/usr/bin/env python3
"""repack.py CORE_PREFIX BASE_TARBALL OUT VERSION [CHECK_SCRIPT]

The published engine 6.11.2-b6 with the QtWebEngineCore.framework of the WebGPU build (CORE_PREFIX/lib holds it):
OUT gets the tarball, its .sha256 and the release manifest (the three files that install-engine.sh reads), the
installer of the release engine-webgpu-arm64 and the text of that release.

Each new Mach-O file gets the install id, the dependency names and the LC_RPATHs of the published file at the
same place, so the layout rules stay those of tools/engine/build_bundle.py. That module is imported, never
changed: a push under tools/ starts engine.yml, which publishes the normal engine.

The repack stops when the new framework lacks a file of the published one, has a Mach-O file with no published
counterpart, needs a library that the published file does not load, needs a later macOS, or has no Dawn in it.
CHECK_SCRIPT (webgpu_check.py) goes into the bundle as the module chrome2_webgpu_check.

The installer is tools/install-engine.sh with other defaults: the release engine-webgpu-arm64, the engine folder
"Chrome2 Engine WebGPU" and the environment ~/chrome2-webgpu-env. The one-line command then leaves the normal
engine and ~/chrome2-env as they are, and --uninstall removes only the WebGPU engine. Each edit names how many
times its text is in the installer: another count stops the repack.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "engine"))
import build_bundle as bb

FRAMEWORK = "QtWebEngineCore.framework"
BASE_VERSION = "6.11.2-b6"
BASE_SHA = "e7a34d476a45a0ec55733ce9133336221568d0f1926028590dfc02d561a8f399"
TAG = "engine-webgpu-arm64"
DAWN_MARK = b"lazy_clear_resource_on_first_use"
NOTE = ("QtWebEngineCore.framework is built from qtwebengine-everywhere-src-6.11.2 with use_dawn=true (WebGPU) and "
        "the patches in ci/dawn/patches of github.com/dli-29/chrome2. Every other file is the engine " + BASE_VERSION
        + ". Qt does not support WebGPU in Qt WebEngine, and this Chromium lacks later Dawn security fixes.")

INSTALLER = Path(__file__).resolve().parents[2] / "tools" / "install-engine.sh"
INSTALLER_EDITS = (
    ('"engine-arm64"', f'"{TAG}"', 2),
    ("download/engine-arm64/", f"download/{TAG}/", 1),
    ("chrome2-env", "chrome2-webgpu-env", 3),
    ("foxglove-env", "chrome2-env", 7),
    ("Chrome2 Engine", "Chrome2 Engine WebGPU", 2),
    ("Back to the old engine", "Back to the normal engine", 1),
    ('with H.264 and AAC."', 'with H.264, AAC and WebGPU (an experiment)."', 1),
    ("Dock app: run once   $start --install-app   so it uses the new engine too.",
     "The Dock app stays on the normal engine. Use this engine for the sites that need the graphics card.", 1),
    ("a specific release, e.g. engine-qt6.11.2-arm64;\n# the default, engine-arm64, is always the newest",
     f"another release;\n# the default is {TAG}", 1),
)
COMMAND = f'/bin/bash -c "$(curl -fsSL https://github.com/dli-29/chrome2/releases/download/{TAG}/install-engine.sh)"'
RELEASE_NOTES = f"""An experiment: the Chrome 2 engine {BASE_VERSION} with WebGPU, for sites that need the graphics card.

{NOTE} Use it for the sites that need it. The normal engine is the release `engine-arm64`.

Install (no admin password; the normal engine and `~/chrome2-env` stay as they are):

    {COMMAND}

Start Chrome 2 with it:

    ~/chrome2-webgpu-env/bin/python3 ~/Desktop/temp/foxglove.py

Start Chrome 2 with the normal engine:

    ~/chrome2-env/bin/python3 ~/Desktop/temp/foxglove.py

Remove the WebGPU engine:

    {COMMAND} install-engine --uninstall
"""


def write_installer(target: Path) -> None:
    text = INSTALLER.read_text(encoding="utf-8")
    for old, new, count in INSTALLER_EDITS:
        if text.count(old) != count:
            raise SystemExit(f"error: {INSTALLER} has {old!r} {text.count(old)} times, the edit expects {count}")
        text = text.replace(old, new)
    target.write_text(text, encoding="utf-8")
    os.chmod(target, 0o755)


def tree(root: Path) -> set[str]:
    found = set()
    for folder, dirs, names in os.walk(root):
        links = [d for d in dirs if os.path.islink(os.path.join(folder, d))]
        dirs[:] = [d for d in dirs if d != "_CodeSignature"]
        found.update(os.path.relpath(os.path.join(folder, name), root) for name in names + links)
    return found


def skip(_folder: str, names: list[str]) -> set[str]:
    return {n for n in names if n in bb.FRAMEWORK_IGNORE or n == "_CodeSignature" or n.endswith((".prl", ".dSYM"))}


def relocate(path: str, old: bb.MachO) -> None:
    new = bb.parse_macho_uncached(path)
    if new.filetype != old.filetype:
        raise SystemExit(f"error: {path} has Mach-O type {new.filetype}, the published file has {old.filetype}")
    wanted = {os.path.basename(dep): dep for _kind, dep in old.deps if not bb.is_system(dep)}
    args = ["-id", old.install_id] if old.install_id and new.install_id != old.install_id else []
    for _kind, dep in new.deps:
        if bb.is_system(dep):
            continue
        target = wanted.get(os.path.basename(dep))
        if not target:
            raise SystemExit(f"error: {path} needs {dep}: the published file loads no such library")
        if target != dep:
            args += ["-change", dep, target]
    if args:
        bb.run(["install_name_tool", *args, path], quiet=True)
    for _ in range(8):
        extra = [r for r in dict.fromkeys(bb.parse_macho_uncached(path).rpaths) if r not in old.rpaths]
        if not extra:
            break
        bb.run(["install_name_tool", *[a for r in extra for a in ("-delete_rpath", r)], path], quiet=True)
    missing = [r for r in old.rpaths if r not in bb.parse_macho_uncached(path).rpaths]
    if missing:
        bb.run(["install_name_tool", *[a for r in missing for a in ("-add_rpath", r)], path], quiet=True)
    done = bb.parse_macho_uncached(path)
    if set(done.rpaths) != set(old.rpaths) or done.install_id != old.install_id:
        raise SystemExit(f"error: {path} kept id {done.install_id} and rpaths {done.rpaths}")


def main() -> int:
    prefix, tarball, out = (Path(a).resolve() for a in sys.argv[1:4])
    version = sys.argv[4]
    check_script = sys.argv[5] if len(sys.argv) > 5 else None
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", version):
        raise SystemExit(f"error: bad version {version!r}")
    if bb.sha256_of(tarball) != BASE_SHA:
        raise SystemExit(f"error: {tarball} is not the engine {BASE_VERSION}")
    work = out / "work"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    bb.run(["tar", "-xzf", str(tarball), "-C", str(work)])
    root = work / bb.BUNDLE_NAME
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    if manifest["version"] != BASE_VERSION:
        raise SystemExit(f"error: the tarball holds the engine {manifest['version']}")
    old, new = root / manifest["layout"]["qt_lib"] / FRAMEWORK, prefix / "lib" / FRAMEWORK
    if not (new / "Versions" / "A" / "QtWebEngineCore").is_file():
        raise SystemExit(f"error: no {FRAMEWORK} in {prefix / 'lib'}")

    before = tree(old)
    published = {os.path.relpath(p, old): bb.parse_macho_uncached(p) for p in bb.all_machos(old)}
    old_mark = (old / "Versions" / "A" / "QtWebEngineCore").read_bytes().count(DAWN_MARK)
    shutil.rmtree(old)
    shutil.copytree(new, old, symlinks=True, ignore=skip)
    after = tree(old)
    if before - after:
        raise SystemExit(f"error: the new {FRAMEWORK} lacks {sorted(before - after)}")
    bb.log(f"files: {len(after)} (the published framework has {len(before)}); new: {sorted(after - before)}")

    machos = bb.all_machos(old)
    unknown = sorted(set(os.path.relpath(p, old) for p in machos) ^ set(published))
    if unknown:
        raise SystemExit(f"error: the Mach-O files differ from the published framework: {unknown}")
    for path in machos:
        relocate(path, published[os.path.relpath(path, old)])
        minos = bb.parse_macho_uncached(path).minos or "0"
        if bb.version_key(minos) > bb.version_key(manifest["min_macos"]):
            raise SystemExit(f"error: {path} needs macOS {minos}, the engine promises {manifest['min_macos']}")
    new_mark = (old / "Versions" / "A" / "QtWebEngineCore").read_bytes().count(DAWN_MARK)
    bb.log(f"Dawn toggle names in the binary: {new_mark} (the published binary: {old_mark})")
    if not new_mark:
        raise SystemExit("error: the new QtWebEngineCore has no Dawn in it")

    saved = bb.strip_binaries(machos)
    bb.log(f"strip -x saved {saved / 1e6:.1f} MB")
    helper = root / manifest["layout"]["webengine_helper"]
    bb.sign_all(root, machos, {}, manifest["layout"]["webengine_helper"])
    notes = []
    for path in machos:
        result = bb.run(["codesign", "--verify", "--strict", path], check=False, quiet=True)
        if result.returncode != 0:
            notes.append(f"{os.path.relpath(path, root)}: {result.stdout.strip()[:200]}")
    bb.run(["codesign", "--verify", "--deep", "--strict", str(helper)])
    for line in notes:
        bb.log(f"note: codesign --verify: {line}")
    problems = bb.verify(root, bb.all_machos(root))
    if problems:
        raise SystemExit("error: load commands leave the bundle:\n  " + "\n  ".join(problems))

    if check_script:
        shutil.copyfile(check_script, root / manifest["layout"]["site"] / "chrome2_webgpu_check.py")
    for text in (root / "licenses" / "SOURCES.txt", root / "README.txt"):
        text.write_text("NOTE: " + NOTE + "\n\n" + text.read_text(encoding="utf-8"), encoding="utf-8")
    size, count = bb.dir_size(root)
    manifest.update(version=version, release_tag=TAG, newest_tag=TAG, webgpu=True, based_on=BASE_VERSION,
                    built_at=datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    codesign_verify_notes=notes, notes=[NOTE], size_bytes=size, file_count=count)
    (root / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    bb.log(f"files.sha256: {bb.write_file_list(root)} files")

    name = f"chrome2-engine-arm64-{version}.tar.gz"
    bb.make_tarball(root, out / name)
    digest = bb.sha256_of(out / name)
    (out / f"{name}.sha256").write_text(f"{digest}  {name}\n", encoding="utf-8")
    release = dict(manifest, tarball=name, tarball_sha256=digest, tarball_bytes=(out / name).stat().st_size)
    release.pop("tarball_alias", None)
    (out / bb.RELEASE_MANIFEST).write_text(json.dumps(release, indent=2) + "\n", encoding="utf-8")
    write_installer(out / "install-engine.sh")
    (out / "release-notes.md").write_text(RELEASE_NOTES, encoding="utf-8")
    shutil.rmtree(work)
    bb.log(f"{name}: {(out / name).stat().st_size / 1e6:.1f} MB, sha256 {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

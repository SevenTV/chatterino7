#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Contributors to Chatterino 7TV <https://7tv.app>
# SPDX-License-Identifier: MIT

import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import shlex


EXECUTABLE_REL_PATH = Path("Contents/MacOS/chatterino")
FRAMEWORKS_REL_PATH = Path("Contents/Frameworks")
COMPAT_SUFFIX_RE = re.compile(r"\s+\(compatibility version .*$")
OFFSET_SUFFIX_RE = re.compile(r"\s+\(offset \d+\)$")


def run(cmd: list[str]) -> str:
    try:
        print(f"+ {shlex.join(cmd)}")
        proc = subprocess.run(cmd, check=True, text=True, capture_output=True)
    except subprocess.CalledProcessError as exc:
        print(f"Command failed ({exc.returncode}): {' '.join(cmd)}", file=sys.stderr)
        if exc.stdout:
            print(exc.stdout, file=sys.stderr)
        if exc.stderr:
            print(exc.stderr, file=sys.stderr)
        raise
    return proc.stdout


def parse_otool_id(output: str) -> str | None:
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    if len(lines) >= 2:
        return lines[1]
    return None


def parse_otool_libs(output: str, skip_id: str | None = None) -> list[str]:
    libs: list[str] = []
    seen: set[str] = set()
    skipped_self = False

    for raw_line in output.splitlines():
        if not raw_line or not raw_line[0].isspace():
            continue
        dep = COMPAT_SUFFIX_RE.sub("", raw_line.strip())
        if not skipped_self and skip_id is not None and dep == skip_id:
            skipped_self = True
            continue
        if dep and dep not in seen:
            seen.add(dep)
            libs.append(dep)

    return libs


def parse_otool_rpaths(output: str) -> list[str]:
    rpaths: list[str] = []
    seen: set[str] = set()
    in_rpath = False

    for raw_line in output.splitlines():
        line = raw_line.strip()
        if line.startswith("Load command "):
            in_rpath = False
        elif line.startswith("cmd "):
            in_rpath = line == "cmd LC_RPATH"
        elif in_rpath and line.startswith("path "):
            rp = OFFSET_SUFFIX_RE.sub("", line[len("path ") :].strip())
            if rp and rp not in seen:
                seen.add(rp)
                rpaths.append(rp)
            in_rpath = False

    return rpaths


def get_id(binary: Path) -> str | None:
    return parse_otool_id(run(["otool", "-D", str(binary)]))


def get_libs(binary: Path, skip_id: str | None = None) -> list[str]:
    return parse_otool_libs(run(["otool", "-L", str(binary)]), skip_id=skip_id)


def get_rpaths(binary: Path) -> list[str]:
    return parse_otool_rpaths(run(["otool", "-l", str(binary)]))


def get_archs(binary: Path) -> list[str]:
    return run(["lipo", "-archs", str(binary)]).strip().split()


def is_system_lib(dep: str) -> bool:
    return dep.startswith("/System/") or dep.startswith("/usr/lib/")


def is_in_dir(file_path: Path, directory: Path | None) -> bool:
    if directory is None:
        return False
    try:
        file_path.resolve().relative_to(directory.resolve())
        return True
    except ValueError:
        return False


def expand_rpath(rpath: str, binary_dir: Path, executable_dir: Path) -> Path:
    if rpath.startswith("@loader_path"):
        suffix = rpath[len("@loader_path") :].lstrip("/")
        return binary_dir / suffix
    if rpath.startswith("@executable_path"):
        suffix = rpath[len("@executable_path") :].lstrip("/")
        return executable_dir / suffix
    return Path(rpath)


def resolve_dep(
    dep: str,
    binary_path: Path,
    rpaths: list[str],
    executable_dir: Path,
) -> Path | None:
    if dep.startswith("@rpath/"):
        rel = dep[len("@rpath/") :]
        for rp in rpaths:
            candidate = expand_rpath(rp, binary_path.parent, executable_dir) / rel
            if candidate.exists():
                return candidate
        return None
    if dep.startswith("@loader_path/"):
        candidate = binary_path.parent / dep[len("@loader_path/") :]
        return candidate if candidate.exists() else None
    if dep.startswith("@executable_path/"):
        candidate = executable_dir / dep[len("@executable_path/") :]
        return candidate if candidate.exists() else None
    if Path(dep).is_absolute():
        candidate = Path(dep)
        return candidate if candidate.exists() else None
    return None


def is_third_party_dylib(
    dep: str,
    resolved: Path | None,
    qt_dir: Path | None,
) -> bool:
    if is_system_lib(dep) or ".framework/" in dep:
        return False
    if not dep.endswith(".dylib"):
        return False
    if resolved is None:
        return False
    if is_in_dir(resolved, qt_dir):
        return False
    return True


def make_writable(path: Path) -> None:
    mode = path.stat().st_mode
    os.chmod(path, mode | 0o200)


def assert_no_conan_refs(binary: Path) -> None:
    for flag in ("-L", "-l"):
        output = run(["otool", flag, str(binary)])
        if ".conan2" in output:
            raise RuntimeError(
                f"Leftover .conan2 reference found in {binary} (otool {flag}):\n{output}"
            )


def cmd_stage(args: argparse.Namespace) -> None:
    app_path = Path(args.app).resolve()
    orig_exec = app_path / EXECUTABLE_REL_PATH
    if not orig_exec.is_file():
        raise FileNotFoundError(f"Executable not found: {orig_exec}")

    exec_archs = get_archs(orig_exec)
    if exec_archs != [args.arch]:
        raise RuntimeError(
            f"Expected {orig_exec} to have arch [{args.arch}], got {exec_archs}"
        )

    qt_dir = Path(args.qt_dir).resolve() if args.qt_dir else None
    output_dir = Path(args.output).resolve()
    if output_dir.exists():
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True)

    staged_app = output_dir / "chatterino.app"
    shutil.copytree(app_path, staged_app, symlinks=True)
    staged_exec = staged_app / EXECUTABLE_REL_PATH
    make_writable(staged_exec)

    dylibs_dir = output_dir / "dylibs"
    dylibs_dir.mkdir()

    exec_rpaths = get_rpaths(orig_exec)
    staged_dylibs: dict[str, Path] = {}
    rewrites: dict[Path, list[tuple[str, str]]] = {staged_exec: []}
    rpaths_to_delete: dict[Path, list[str]] = {}

    queue: list[tuple[Path, Path, bool]] = [(orig_exec, staged_exec, True)]
    visited: set[Path] = set()

    while queue:
        orig_bin, staged_bin, is_exec = queue.pop(0)
        if staged_bin in visited:
            continue
        visited.add(staged_bin)

        skip_id = None if is_exec else get_id(orig_bin)
        deps = get_libs(orig_bin, skip_id=skip_id)
        bin_rpaths = get_rpaths(orig_bin)
        search_rpaths = (
            bin_rpaths if is_exec else bin_rpaths + exec_rpaths + [str(orig_bin.parent)]
        )

        # Remove absolute non-Qt rpaths (e.g. runner-specific .conan2 paths)
        rpaths_to_delete[staged_bin] = [
            rp
            for rp in bin_rpaths
            if not rp.startswith("@") and not is_in_dir(Path(rp), qt_dir)
        ]

        bin_rewrites = rewrites.setdefault(staged_bin, [])
        for dep in deps:
            if is_system_lib(dep) or ".framework/" in dep:
                continue
            resolved = resolve_dep(dep, orig_bin, search_rpaths, orig_exec.parent)
            if not is_third_party_dylib(dep, resolved, qt_dir):
                continue

            assert resolved is not None
            dylib_name = Path(dep).name
            if dylib_name not in staged_dylibs:
                dst = dylibs_dir / dylib_name
                shutil.copy2(resolved.resolve(), dst)
                make_writable(dst)
                dylib_archs = get_archs(dst)
                if dylib_archs != [args.arch]:
                    raise RuntimeError(
                        f"Expected {dst} to have arch [{args.arch}], got {dylib_archs}"
                    )
                staged_dylibs[dylib_name] = dst
                rewrites[dst] = []
                queue.append((resolved.resolve(), dst, False))

            target_ref = (
                f"@executable_path/../Frameworks/{dylib_name}"
                if is_exec
                else f"@loader_path/{dylib_name}"
            )
            if dep != target_ref:
                bin_rewrites.append((dep, target_ref))

    # Delete stale rpaths first to maximize available Mach-O header space.
    for binary, rps in rpaths_to_delete.items():
        for rp in rps:
            run(["install_name_tool", "-delete_rpath", rp, str(binary)])

    # Normalize install IDs on staged dylibs.
    for dylib_name, staged_dylib in sorted(staged_dylibs.items()):
        run(["install_name_tool", "-id", f"@rpath/{dylib_name}", str(staged_dylib)])

    # Rewrite dependency references to bundle-relative paths.
    for binary, changes in rewrites.items():
        for old_ref, new_ref in changes:
            run(["install_name_tool", "-change", old_ref, new_ref, str(binary)])

    # Validate required dylibs and absence of .conan2 references.
    for required in args.require_dylib:
        if required not in staged_dylibs:
            raise RuntimeError(
                f"Required dylib '{required}' was not staged. Found: {sorted(staged_dylibs)}"
            )

    assert_no_conan_refs(staged_exec)
    for staged_dylib in staged_dylibs.values():
        assert_no_conan_refs(staged_dylib)

    print(f"Staged {args.arch} slice into {output_dir}")
    print(run(["otool", "-L", str(staged_exec)]))
    for name, path in sorted(staged_dylibs.items()):
        print(f"Staged dylib: {name}")
        print(run(["otool", "-L", str(path)]))


def cmd_merge(args: argparse.Namespace) -> None:
    slices = [Path(s).resolve() for s in args.slice]
    if len(slices) < 2:
        raise ValueError("Need at least two slices to merge")

    output_app = Path(args.output).resolve()
    if output_app.exists():
        shutil.rmtree(output_app)
    output_app.parent.mkdir(parents=True, exist_ok=True)

    shutil.copytree(slices[0] / "chatterino.app", output_app, symlinks=True)

    exec_inputs = [str(s / "chatterino.app" / EXECUTABLE_REL_PATH) for s in slices]
    output_exec = output_app / EXECUTABLE_REL_PATH
    run(["lipo", "-create", *exec_inputs, "-output", str(output_exec)])
    print(run(["lipo", "-info", str(output_exec)]).strip())

    dylib_sets = [
        sorted(p.name for p in (s / "dylibs").glob("*.dylib")) for s in slices
    ]
    for idx, names in enumerate(dylib_sets[1:], start=1):
        if names != dylib_sets[0]:
            raise RuntimeError(
                f"Dylib mismatch between slices[0] ({dylib_sets[0]}) "
                f"and slices[{idx}] ({names})"
            )

    frameworks_dir = output_app / FRAMEWORKS_REL_PATH
    frameworks_dir.mkdir(parents=True, exist_ok=True)

    for name in dylib_sets[0]:
        dylib_inputs = [str(s / "dylibs" / name) for s in slices]
        output_dylib = frameworks_dir / name
        run(["lipo", "-create", *dylib_inputs, "-output", str(output_dylib)])
        print(run(["lipo", "-info", str(output_dylib)]).strip())
        if args.codesign:
            run(["codesign", "-s", args.codesign, "--force", str(output_dylib)])


def cmd_verify(args: argparse.Namespace) -> None:
    app_path = Path(args.app).resolve()
    expected_archs = set(args.arch)

    exec_path = app_path / EXECUTABLE_REL_PATH
    if not exec_path.is_file():
        raise FileNotFoundError(f"Executable not found: {exec_path}")

    exec_archs = set(get_archs(exec_path))
    if not expected_archs.issubset(exec_archs):
        raise RuntimeError(
            f"Expected {exec_path} to contain archs {sorted(expected_archs)}, "
            f"got {sorted(exec_archs)}"
        )
    assert_no_conan_refs(exec_path)

    exec_libs = get_libs(exec_path)
    print(f"Verified executable {exec_path} ({sorted(exec_archs)}):")
    for lib in exec_libs:
        print(f"  {lib}")
        if lib.startswith("@executable_path/../Frameworks/"):
            rel_name = lib[len("@executable_path/../Frameworks/") :]
            target = app_path / FRAMEWORKS_REL_PATH / rel_name
            if not target.exists():
                raise FileNotFoundError(
                    f"Executable references {lib}, but {target} does not exist"
                )

    for name in args.require_dylib:
        dylib_path = app_path / FRAMEWORKS_REL_PATH / name
        if not dylib_path.is_file():
            raise FileNotFoundError(f"Required framework dylib missing: {dylib_path}")
        dylib_archs = set(get_archs(dylib_path))
        if not expected_archs.issubset(dylib_archs):
            raise RuntimeError(
                f"Expected {dylib_path} to contain archs {sorted(expected_archs)}, "
                f"got {sorted(dylib_archs)}"
            )
        assert_no_conan_refs(dylib_path)
        print(f"Verified dylib {dylib_path} ({sorted(dylib_archs)}):")
        print(run(["otool", "-L", str(dylib_path)]))


def main() -> None:
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)

    stage_p = subparsers.add_parser("stage", help="Stage a single-arch build slice")
    stage_p.add_argument("--app", required=True, help="Path to built chatterino.app")
    stage_p.add_argument(
        "--arch", required=True, help="Expected architecture (arm64/x86_64)"
    )
    stage_p.add_argument("--output", required=True, help="Output staging directory")
    stage_p.add_argument("--qt-dir", default=None, help="Path to Qt installation root")
    stage_p.add_argument(
        "--require-dylib",
        action="append",
        default=[],
        help="Dylib filename that must be discovered and staged",
    )
    stage_p.set_defaults(func=cmd_stage)

    merge_p = subparsers.add_parser(
        "merge", help="Merge staged slices into universal .app"
    )
    merge_p.add_argument(
        "--slice",
        action="append",
        required=True,
        help="Path to a staged slice directory (pass once per architecture)",
    )
    merge_p.add_argument("--output", required=True, help="Output chatterino.app path")
    merge_p.add_argument(
        "--codesign",
        default=None,
        help="Optional codesign identity to sign merged dylibs",
    )
    merge_p.set_defaults(func=cmd_merge)

    verify_p = subparsers.add_parser("verify", help="Verify deployed universal .app")
    verify_p.add_argument(
        "--app", required=True, help="Path to deployed chatterino.app"
    )
    verify_p.add_argument(
        "--arch",
        action="append",
        required=True,
        help="Architecture that must be present (pass once per architecture)",
    )
    verify_p.add_argument(
        "--require-dylib",
        action="append",
        default=[],
        help="Dylib filename that must exist in Contents/Frameworks as universal",
    )
    verify_p.set_defaults(func=cmd_verify)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()

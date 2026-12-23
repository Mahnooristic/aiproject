"""Writes .dart_tool/package_config.json for a Flutter/Dart package from locally cloned sources, so the plain
Dart SDK analyzer can analyse Flutter code offline (pub.dev and Flutter's storage are not reachable here).

    python3 make_config.py <package dir>

Resolution: dependencies (and the root's dev_dependencies) are followed transitively by name through
index.txt (name -> directory, built from the clones). `sdk: flutter` packages map to the Flutter checkout,
`path:` dependencies are honoured. Prints anything it could not resolve.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(os.environ.get("FLUTTER_SRC", "/opt/flutter-src"))
PREFER = {"vector_math": "deps/core-packages/packages/vector_math", "sky_engine": "sky_engine",
          "flutter": "flutter/packages/flutter", "flutter_test": "flutter/packages/flutter_test",
          "flutter_web_plugins": "flutter/packages/flutter_web_plugins"}


def index() -> dict[str, Path]:
    out: dict[str, Path] = {}
    for line in (ROOT / "index.txt").read_text().splitlines():
        name, path = line.split(maxsplit=1)
        out.setdefault(name, ROOT / path)
    for name, rel in PREFER.items():
        out[name] = ROOT / rel
    return out


def lang(pubspec: dict) -> str:
    sdk = str((pubspec.get("environment") or {}).get("sdk", ">=3.0.0"))
    m = re.search(r"(\d+)\.(\d+)", sdk)
    return f"{m.group(1)}.{m.group(2)}" if m else "3.0"


def main(pkg: Path) -> None:
    idx = index()
    root_spec = yaml.safe_load((pkg / "pubspec.yaml").read_text())
    resolved: dict[str, Path] = {root_spec["name"]: pkg}
    missing: set[str] = set()
    todo = [(pkg, root_spec, True)]
    while todo:
        where, spec, is_root = todo.pop()
        deps = dict(spec.get("dependencies") or {})
        if is_root:
            deps.update(spec.get("dev_dependencies") or {})
        for name, how in deps.items():
            if name in resolved:
                continue
            if isinstance(how, dict) and "path" in how:
                path = (where / how["path"]).resolve()
            elif name in idx:
                path = idx[name]
            else:
                missing.add(name)
                continue
            resolved[name] = path
            todo.append((path, yaml.safe_load((path / "pubspec.yaml").read_text()), False))
    if "flutter" in resolved:  # the framework imports dart:ui through sky_engine
        resolved.setdefault("sky_engine", idx["sky_engine"])
    packages = []
    for name, path in sorted(resolved.items()):
        spec = yaml.safe_load((path / "pubspec.yaml").read_text())
        packages.append({"name": name, "rootUri": path.as_uri(), "packageUri": "lib/", "languageVersion": lang(spec)})
    (pkg / ".dart_tool").mkdir(exist_ok=True)
    (pkg / ".dart_tool" / "package_config.json").write_text(json.dumps(
        {"configVersion": 2, "packages": packages, "generator": "make_config.py (offline, analysis only)"}, indent=1))
    print(f"{len(packages)} packages resolved" + (f"; MISSING: {sorted(missing)}" if missing else ""))


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())

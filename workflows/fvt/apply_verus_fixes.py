#!/usr/bin/env python3
"""
为 Verus 打补丁以支持 rustc_has_incoherent_inherent_impls 等属性。
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path


PATCH = r"""diff --git a/source/rust_verify/src/attributes.rs b/source/rust_verify/src/attributes.rs
index 39b488cb..a0fadb3b 100644
--- a/source/rust_verify/src/attributes.rs
+++ b/source/rust_verify/src/attributes.rs
@@ -1184,4 +1184,7 @@ pub const RUSTC_ATTRS_OK_TO_IGNORE: &[&str] = &[
     "rustc_insignificant_dtor",
     // Boxes
     "rustc_box",
+    // Support for separate definition of struct type and member methods
+    "rustc_has_incoherent_inherent_impls",
+    "rustc_allow_incoherent_impl",
 ];
diff --git a/tools/vargo/src/main.rs b/tools/vargo/src/main.rs
index 05ef0d3c..5f070bc2 100644
--- a/tools/vargo/src/main.rs
+++ b/tools/vargo/src/main.rs
@@ -496,7 +496,7 @@ fn run() -> Result<(), String> {
             return Err(format!("rustup failed"));
         }
         let active_toolchain_re =
-            Regex::new(r"^(([A-Za-z0-9.-]+)-(?:aarch64|x86_64)-[A-Za-z0-9]+-[A-Za-z0-9-]+)")
+            Regex::new(r"^(([A-Za-z0-9.-]+)-(?:aarch64|x86_64)-[A-Za-z0-9]+-[A-Za-z0-9-]+) \((?:overridden|environment override) by '?(.*)'?\)")
                 .unwrap();
         let stdout = std::str::from_utf8(&output.stdout)
             .map_err(|_| format!("rustup output is invalid utf8"))?;
"""


def find_verus_root(verus_path: Path) -> Path | None:
    current = verus_path.resolve()
    for _ in range(6):
        if current.is_dir() and (current / "source" / "rust_verify" / "src" / "attributes.rs").is_file():
            return current
        current = current.parent
    return None


def read_config_verus_path(root: Path) -> str | None:
    config_path = root / "config.yaml"
    if not config_path.is_file():
        return None
    try:
        import yaml  # type: ignore
    except Exception:
        return None
    try:
        data = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    except Exception:
        return None
    verus_cfg = data.get("verus", {}) if isinstance(data, dict) else {}
    if isinstance(verus_cfg, dict):
        verus_path = verus_cfg.get("verus_path")
        return verus_path if isinstance(verus_path, str) and verus_path.strip() else None
    return None


def run_git_apply(verus_root: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "apply", *args],
        input=PATCH,
        text=True,
        cwd=str(verus_root),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply Verus patch for vostd compatibility")
    parser.add_argument("--verus-root", help="Verus repo root path")
    parser.add_argument("--verus-path", help="Verus binary path")
    args = parser.parse_args()

    root = Path(__file__).resolve().parent

    verus_root = None
    if args.verus_root:
        verus_root = Path(args.verus_root)
    else:
        verus_path = args.verus_path or os.environ.get("VERUS_PATH") or read_config_verus_path(root)
        if verus_path:
            verus_root = find_verus_root(Path(verus_path))

    if not verus_root or not verus_root.is_dir():
        print("无法定位 Verus 源码根目录。请使用 --verus-root 指定。", file=sys.stderr)
        return 2

    check = run_git_apply(verus_root, ["--check"])
    if check.returncode == 0:
        apply = run_git_apply(verus_root, [])
        if apply.returncode != 0:
            print(apply.stderr.strip(), file=sys.stderr)
            return apply.returncode
        print("补丁已应用。请重新编译 Verus。")
        return 0

    reverse_check = run_git_apply(verus_root, ["--reverse", "--check"])
    if reverse_check.returncode == 0:
        print("补丁已存在，无需重复应用。")
        return 0

    print(check.stderr.strip(), file=sys.stderr)
    return check.returncode or 1


if __name__ == "__main__":
    raise SystemExit(main())

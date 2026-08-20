"""
xtask 风格的 Verus 执行器

负责解析 Cargo.toml 依赖、编译本地依赖并注入 --import/--extern。
"""

import os
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import tomli

from utils.runtime_config import get_config, get_root_dir


# 内置默认配置（即使 config.yaml 缺失也可运行）
DEFAULT_VERUS_CFG = {
    "verus_path": "verus",
    "z3_path": None,
    "timeout_duration": 120,
    "max_errors": 100,
    "triggers_mode": "silent",
    "expand_errors": True,
    "compile_deps": True,
    "recompile_deps": False,
    "target_dir": None,
    # Only vstd is provided by Verus as a system crate.
    "system_crates": ["vstd"],
    "dep_roots": [
        "aster/vstd_extra",
        "aster/aster_common",
    ],
}


def _load_runtime_verus_cfg() -> Dict:
    config = get_config()
    verus_cfg = config.get("verus", {}) if isinstance(config, dict) else {}
    if not isinstance(verus_cfg, dict):
        verus_cfg = {}
    merged = DEFAULT_VERUS_CFG.copy()
    merged.update(verus_cfg)
    return merged


def _normalize_dep_roots(roots: List[str], repo_root: Path) -> List[str]:
    if not isinstance(roots, list):
        return []
    normalized: List[str] = []
    for root in roots:
        if not isinstance(root, str) or not root.strip():
            continue
        path = Path(root).expanduser()
        if not path.is_absolute():
            path = (repo_root / path).resolve()
        normalized.append(str(path))
    return normalized


def _get_runtime_state() -> Dict[str, object]:
    repo_root = Path(get_root_dir(str(Path(__file__).resolve().parents[2]))).expanduser().resolve()
    verus_cfg = _load_runtime_verus_cfg()
    dep_roots = _normalize_dep_roots(verus_cfg.get("dep_roots", []), repo_root)
    return {
        "repo_root": repo_root,
        "verus_path": verus_cfg["verus_path"],
        "verus_z3_path": verus_cfg["z3_path"],
        "timeout_duration": int(verus_cfg["timeout_duration"]),
        "max_errors": int(verus_cfg["max_errors"]),
        "triggers_mode": verus_cfg["triggers_mode"],
        "expand_errors": bool(verus_cfg["expand_errors"]),
        "compile_deps": bool(verus_cfg["compile_deps"]),
        "recompile_deps": bool(verus_cfg["recompile_deps"]),
        "target_dir_config": verus_cfg["target_dir"],
        "system_crates": set(verus_cfg.get("system_crates", [])),
        "dep_roots": dep_roots,
    }


def _build_verus_env(verus_path: str, verus_z3_path: Optional[str]) -> Dict[str, str]:
    env = os.environ.copy()
    if verus_path:
        env["VERUS_PATH"] = verus_path
    if verus_z3_path:
        env["VERUS_Z3_PATH"] = verus_z3_path
    return env


def _load_manifest(project_path: Path) -> Dict:
    manifest_path = project_path / "Cargo.toml"
    if not manifest_path.is_file():
        return {}
    with manifest_path.open("rb") as f:
        return tomli.load(f)


def _crate_entry(project_path: Path) -> Tuple[Path, str]:
    src_dir = project_path / "src"
    lib_path = src_dir / "lib.rs"
    if lib_path.is_file():
        return lib_path, "lib"
    main_path = src_dir / "main.rs"
    if main_path.is_file():
        return main_path, "bin"
    return lib_path, "lib"


def _resolve_dep_path(
    project_path: Path,
    dep_name: str,
    dep_spec,
    dep_roots: List[str],
) -> Optional[Path]:
    if isinstance(dep_spec, dict):
        dep_path = dep_spec.get("path")
        if isinstance(dep_path, str) and dep_path.strip():
            path_obj = Path(dep_path)
            if path_obj.is_absolute():
                if path_obj.is_dir():
                    return path_obj
                if dep_roots:
                    for root in dep_roots:
                        root_path = Path(root)
                        if not root_path.is_dir():
                            continue
                        candidate = (root_path / dep_name).resolve()
                        if candidate.is_dir():
                            return candidate
                return None
            primary = (project_path / path_obj).resolve()
            if primary.is_dir():
                return primary
            if dep_roots:
                project_name = project_path.name
                for root in dep_roots:
                    root_path = Path(root)
                    if not root_path.is_dir():
                        continue
                    candidate_base = root_path / project_name
                    candidate = (candidate_base / path_obj).resolve()
                    if candidate.is_dir():
                        return candidate
    candidates = [
        project_path / dep_name,
        project_path.parent / dep_name,
        Path(dep_name),
    ]
    for candidate in candidates:
        if candidate.is_dir():
            return candidate.resolve()
    if dep_roots:
        for root in dep_roots:
            root_path = Path(root)
            if not root_path.is_dir():
                continue
            candidate = (root_path / dep_name).resolve()
            if candidate.is_dir():
                return candidate
    return None


def _collect_local_deps(
    project_path: Path,
    visited: Dict[str, Path],
    ordered: List[Tuple[str, Path]],
    system_crates: set,
    dep_roots: List[str],
) -> None:
    manifest = _load_manifest(project_path)
    deps = manifest.get("dependencies", {}) if isinstance(manifest, dict) else {}
    if not isinstance(deps, dict):
        return
    for dep_name, dep_spec in deps.items():
        if dep_name in system_crates:
            continue
        dep_path = _resolve_dep_path(project_path, dep_name, dep_spec, dep_roots)
        if not dep_path or not dep_path.is_dir():
            continue
        if dep_name in visited:
            continue
        visited[dep_name] = dep_path
        _collect_local_deps(dep_path, visited, ordered, system_crates, dep_roots)
        ordered.append((dep_name, dep_path))


def _target_dir_for(project_path: Path, target_dir_config: Optional[str]) -> Path:
    if isinstance(target_dir_config, str) and target_dir_config.strip():
        path_obj = Path(target_dir_config)
        return path_obj if path_obj.is_absolute() else (project_path / path_obj).resolve()
    return (project_path / "target").resolve()


def _compile_dependency(
    dep_name: str,
    dep_path: Path,
    target_dir: Path,
    imports: List[str],
    verus_path: str,
    verus_z3_path: Optional[str],
    timeout_duration: int,
    rustc_flags: Optional[List[str]] = None,
) -> Tuple[bool, str, str]:
    dep_file, dep_crate_type = _crate_entry(dep_path)
    if not dep_file.is_file():
        return False, "", f"Error: {dep_name} missing entry file at {dep_file}"
    os.makedirs(target_dir, exist_ok=True)
    verusdata_path = target_dir / f"{dep_name}.verusdata"
    output_name = f"{dep_name}" if dep_crate_type == "bin" else f"lib{dep_name}.rlib"
    output_path = target_dir / output_name
    cmd = [
        verus_path,
        str(dep_file),
        "--compile",
        "--export",
        str(verusdata_path),
        f"--crate-type={dep_crate_type}",
        "-o",
        str(output_path),
        "-C",
        "opt-level=2",
        "-V",
        "use-crate-name",
    ]
    for import_name in imports:
        import_verusdata = target_dir / f"{import_name}.verusdata"
        import_rlib = target_dir / f"lib{import_name}.rlib"
        cmd.extend(
            [
                "--import",
                f"{import_name}={import_verusdata}",
                "--extern",
                f"{import_name}={import_rlib}",
            ]
        )
    cmd.extend(["--", "-C", f"metadata={dep_name}"])
    if rustc_flags:
        cmd.extend(rustc_flags)
    try:
        result = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout_duration,
            env=_build_verus_env(verus_path, verus_z3_path),
            cwd=str(dep_path),
        )
        stdout = result.stdout.decode("utf-8", errors="replace")
        stderr = result.stderr.decode("utf-8", errors="replace")
        return result.returncode == 0, stdout, stderr
    except subprocess.TimeoutExpired:
        return False, "", f"Process timed out after {timeout_duration} seconds"
    except Exception as e:
        return False, "", f"Error running verus: {str(e)}"


def run_project_verus_xtask(
    project_path: str,
    rustc_flags: Optional[List[str]] = None,
    include_compile_logs: bool = True,
) -> Tuple[str, str]:
    """
    使用 xtask 风格的依赖导入方式运行 verus。
    会解析 Cargo.toml 中的本地依赖并生成 --import/--extern。
    """
    runtime = _get_runtime_state()
    verus_path = str(runtime["verus_path"])
    verus_z3_path = runtime["verus_z3_path"]
    timeout_duration = int(runtime["timeout_duration"])
    max_errors = int(runtime["max_errors"])
    triggers_mode = runtime["triggers_mode"]
    expand_errors = bool(runtime["expand_errors"])
    compile_deps = bool(runtime["compile_deps"])
    recompile_deps = bool(runtime["recompile_deps"])
    target_dir_config = runtime["target_dir_config"]
    system_crates = runtime["system_crates"]
    dep_roots = runtime["dep_roots"]

    # rustc 以 cwd 解析源文件路径。若 project_path 是相对路径，同时
    # cwd=project_root，会变成「相对路径的相对路径」，报
    # "cannot find directory for source file"。评估前先解析成绝对路径。
    project_root = Path(project_path).expanduser().resolve()
    manifest = _load_manifest(project_root)
    crate_name = (
        manifest.get("package", {}).get("name")
        if isinstance(manifest.get("package", {}), dict)
        else None
    ) or project_root.name
    target_file, crate_type = _crate_entry(project_root)
    if not target_file.is_file():
        return "", f"Error: entry file not found under {project_root}/src"

    target_dir = _target_dir_for(project_root, target_dir_config)
    local_deps: List[Tuple[str, Path]] = []
    visited: Dict[str, Path] = {}
    _collect_local_deps(
        project_root,
        visited,
        local_deps,
        system_crates=system_crates,
        dep_roots=dep_roots,
    )

    compile_logs: List[str] = []
    if compile_deps:
        for dep_name, dep_path in local_deps:
            verusdata_path = target_dir / f"{dep_name}.verusdata"
            rlib_path = target_dir / f"lib{dep_name}.rlib"
            if not recompile_deps and verusdata_path.is_file() and rlib_path.is_file():
                continue
            dep_manifest = _load_manifest(dep_path)
            dep_deps = dep_manifest.get("dependencies", {}) if isinstance(dep_manifest, dict) else {}
            dep_imports: List[str] = []
            if isinstance(dep_deps, dict):
                for child_name, child_spec in dep_deps.items():
                    if child_name in system_crates:
                        continue
                    child_path = _resolve_dep_path(dep_path, child_name, child_spec, dep_roots)
                    if child_path and child_name in visited:
                        dep_imports.append(child_name)
            ok, dep_stdout, dep_stderr = _compile_dependency(
                dep_name,
                dep_path,
                target_dir,
                dep_imports,
                verus_path=verus_path,
                verus_z3_path=verus_z3_path,
                timeout_duration=timeout_duration,
                rustc_flags=rustc_flags,
            )
            if dep_stdout.strip():
                compile_logs.append(dep_stdout.strip())
            if dep_stderr.strip():
                compile_logs.append(dep_stderr.strip())
            if not ok:
                if include_compile_logs:
                    log_text = "\n".join(compile_logs).strip()
                    if log_text:
                        log_text = f"[xtask compile]\n{log_text}"
                    return "", log_text or f"Error: failed to compile dependency {dep_name}"
                return "", f"Error: failed to compile dependency {dep_name}"

    cmd = [
        verus_path,
        str(target_file),
        f"--crate-type={crate_type}",
        "--multiple-errors",
        str(max_errors),
    ]
    if triggers_mode:
        cmd.extend(["--triggers-mode", str(triggers_mode)])
    if expand_errors:
        cmd.append("--expand-errors")
    for dep_name, _ in local_deps:
        verusdata_path = target_dir / f"{dep_name}.verusdata"
        rlib_path = target_dir / f"lib{dep_name}.rlib"
        cmd.extend(["--import", f"{dep_name}={verusdata_path}", "--extern", f"{dep_name}={rlib_path}"])
    cmd.extend(["--", "-C", f"metadata={crate_name}"])
    if rustc_flags:
        cmd.extend(rustc_flags)

    try:
        result = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout_duration,
            env=_build_verus_env(verus_path, verus_z3_path),
            cwd=str(project_root),
        )
        stdout = result.stdout.decode("utf-8", errors="replace")
        stderr = result.stderr.decode("utf-8", errors="replace")
        if include_compile_logs and compile_logs:
            prefix = "\n".join(compile_logs).strip()
            if prefix:
                stderr = f"[xtask compile]\n{prefix}\n{stderr}".strip()
        return stdout, stderr
    except subprocess.TimeoutExpired:
        return "", f"Process timed out after {timeout_duration} seconds"
    except Exception as e:
        return "", f"Error running verus: {str(e)}"

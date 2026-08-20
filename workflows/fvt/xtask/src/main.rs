use std::env;
use std::path::{Path, PathBuf};
use std::process::{Command, ExitCode};

fn main() -> ExitCode {
    let mut args = env::args().skip(1);
    let cmd = match args.next() {
        Some(cmd) => cmd,
        None => return usage(2),
    };
    match cmd.as_str() {
        "verify" => run_verify(args),
        "-h" | "--help" => usage(0),
        _ => usage(2),
    }
}

fn usage(code: u8) -> ExitCode {
    eprintln!(
        "Usage:\n  cargo xtask verify --targets <target> [--targets <target> ...]\n\
         \nTargets are resolved under dataset/Y by default."
    );
    ExitCode::from(code)
}

fn run_verify<I>(mut args: I) -> ExitCode
where
    I: Iterator<Item = String>,
{
    let mut targets: Vec<String> = Vec::new();
    while let Some(arg) = args.next() {
        match arg.as_str() {
            "-t" | "--targets" => {
                let Some(val) = args.next() else {
                    eprintln!("Missing value for --targets");
                    return ExitCode::from(2);
                };
                targets.push(val);
            }
            "-h" | "--help" => return usage(0),
            _ => {
                if arg.starts_with('-') {
                    eprintln!("Unknown flag: {}", arg);
                    return ExitCode::from(2);
                }
                targets.push(arg);
            }
        }
    }

    if targets.is_empty() {
        eprintln!("No targets provided.");
        return ExitCode::from(2);
    }

    let root = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .expect("Invalid xtask path")
        .to_path_buf();
    let script = root.join("run_xtask_verify.py");
    if !script.is_file() {
        eprintln!("Missing runner script: {}", script.display());
        return ExitCode::from(2);
    }

    let mut ok = true;
    for target in targets {
        let project = resolve_target(&root, &target);
        if !project.is_dir() {
            eprintln!("Target not found: {}", target);
            ok = false;
            continue;
        }
        let status = Command::new("python")
            .arg(&script)
            .arg(&project)
            .status();
        match status {
            Ok(status) if status.success() => {}
            Ok(status) => {
                eprintln!("Target failed: {} (status={})", target, status);
                ok = false;
            }
            Err(err) => {
                eprintln!("Failed to run verifier for {}: {}", target, err);
                ok = false;
            }
        }
    }

    if ok {
        ExitCode::from(0)
    } else {
        ExitCode::from(1)
    }
}

fn resolve_target(root: &Path, target: &str) -> PathBuf {
    let raw = PathBuf::from(target);
    if raw.is_absolute() {
        return raw;
    }
    let direct = root.join(&raw);
    if direct.is_dir() {
        return direct;
    }
    let cand = root.join("dataset").join("Y").join(target);
    if cand.is_dir() {
        return cand;
    }
    let cand = root.join("dataset").join("X_code").join(target);
    if cand.is_dir() {
        return cand;
    }
    let cand = root.join("dataset").join(target);
    if cand.is_dir() {
        return cand;
    }
    direct
}

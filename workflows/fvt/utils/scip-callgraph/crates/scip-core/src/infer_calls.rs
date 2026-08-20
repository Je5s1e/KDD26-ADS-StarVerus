//! Fallback call inference when SCIP occurrences are incomplete.

use crate::call_graph::{classify_call_location, parse_function_sections, CallGraphOptions};
use crate::types::{CallLocation, CalleeOccurrence, FunctionNode};
use log::debug;
use regex::Regex;
use std::collections::{HashMap, HashSet};
use std::sync::OnceLock;

fn method_call_regex() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(r"\.([A-Za-z_][A-Za-z0-9_]*)\s*(?:::<[^>]*>)?\s*\(").unwrap()
    })
}

fn assoc_call_regex() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(r"\b([A-Za-z_][A-Za-z0-9_]*(?:::[A-Za-z_][A-Za-z0-9_]*)*)::([A-Za-z_][A-Za-z0-9_]*)\s*(?:::<[^>]*>)?\s*\(")
            .unwrap()
    })
}

fn free_call_regex() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*(?:::<[^>]*>)?\s*\(").unwrap()
    })
}

fn is_project_node(node: &FunctionNode) -> bool {
    node.file_path.starts_with("file://")
}

fn build_name_index(
    call_graph: &HashMap<String, FunctionNode>,
    project_only: bool,
) -> HashMap<String, Vec<String>> {
    let mut index: HashMap<String, Vec<String>> = HashMap::new();
    for (symbol, node) in call_graph.iter() {
        if project_only && !is_project_node(node) {
            continue;
        }
        if node.display_name.is_empty() || node.display_name == "unknown" {
            continue;
        }
        index
            .entry(node.display_name.clone())
            .or_default()
            .push(symbol.clone());
    }
    index
}

fn build_external_name_set(call_graph: &HashMap<String, FunctionNode>) -> HashSet<String> {
    let mut names = HashSet::new();
    for node in call_graph.values() {
        if !is_project_node(node)
            && !node.display_name.is_empty()
            && node.display_name != "unknown"
        {
            names.insert(node.display_name.clone());
        }
    }
    names
}

enum CallKind {
    Method,
    Assoc { type_name: String },
    Free,
}

struct CallCandidate {
    name: String,
    kind: CallKind,
    line: usize,
}

fn extract_call_candidates(body: &str, known_names: &HashSet<String>) -> Vec<CallCandidate> {
    let mut results: Vec<CallCandidate> = Vec::new();
    let mut seen: HashSet<(String, String)> = HashSet::new();

    for (line_idx, line) in body.lines().enumerate() {
        let code = line.split("//").next().unwrap_or("");

        for cap in method_call_regex().captures_iter(code) {
            let name = cap.get(1).map(|m| m.as_str()).unwrap_or("");
            if known_names.contains(name) && seen.insert((name.to_string(), "method".to_string())) {
                results.push(CallCandidate {
                    name: name.to_string(),
                    kind: CallKind::Method,
                    line: line_idx,
                });
            }
        }

        for cap in assoc_call_regex().captures_iter(code) {
            let path = cap.get(1).map(|m| m.as_str()).unwrap_or("");
            let name = cap.get(2).map(|m| m.as_str()).unwrap_or("");
            let type_name = path.rsplit("::").next().unwrap_or(path);
            if known_names.contains(name)
                && seen.insert((format!("{type_name}::{name}"), "assoc".to_string()))
            {
                results.push(CallCandidate {
                    name: name.to_string(),
                    kind: CallKind::Assoc {
                        type_name: type_name.to_string(),
                    },
                    line: line_idx,
                });
            }
        }

        for cap in free_call_regex().captures_iter(code) {
            let name = cap.get(1).map(|m| m.as_str()).unwrap_or("");
            let start = cap.get(1).map(|m| m.start()).unwrap_or(0);
            if start >= 1 {
                let prev = code.as_bytes()[start - 1] as char;
                if prev == '.' || prev == ':' {
                    continue;
                }
            }
            if known_names.contains(name) && seen.insert((name.to_string(), "free".to_string())) {
                results.push(CallCandidate {
                    name: name.to_string(),
                    kind: CallKind::Free,
                    line: line_idx,
                });
            }
        }
    }

    results
}

/// Infer missing call edges from function bodies.
pub fn infer_missing_calls_from_body(
    call_graph: &mut HashMap<String, FunctionNode>,
    options: &CallGraphOptions,
) {
    let name_index = build_name_index(call_graph, options.project_only);
    let known_names: HashSet<String> = name_index.keys().cloned().collect();
    let external_names = build_external_name_set(call_graph);

    let mut additions: Vec<(String, String, i32, Option<CallLocation>)> = Vec::new();
    let mut added_pairs: HashSet<(String, String)> = HashSet::new();

    for (caller_symbol, node) in call_graph.iter() {
        if options.project_only && !is_project_node(node) {
            continue;
        }
        let body = match &node.body {
            Some(body) if !body.trim().is_empty() => body,
            _ => continue,
        };

        let call_candidates = extract_call_candidates(body, &known_names);
        if call_candidates.is_empty() {
            continue;
        }

        let caller_start_line = node.range.first().copied().unwrap_or(0);
        let sections = parse_function_sections(body, caller_start_line);

        for candidate in call_candidates {
            let symbols = match name_index.get(&candidate.name) {
                Some(symbols) => symbols,
                None => continue,
            };

            if matches!(candidate.kind, CallKind::Method) && external_names.contains(&candidate.name)
            {
                continue;
            }

            let filtered: Vec<&String> = match candidate.kind {
                CallKind::Method => symbols.iter().filter(|s| s.contains('#')).collect(),
                CallKind::Assoc { ref type_name } => {
                    let marker = format!("{type_name}#");
                    symbols.iter().filter(|s| s.contains(&marker)).collect()
                }
                CallKind::Free => symbols.iter().filter(|s| !s.contains('#')).collect(),
            };

            if filtered.len() != 1 {
                continue;
            }
            let callee_symbol = filtered[0];
            if callee_symbol == caller_symbol {
                continue;
            }
            if node.callees.contains(callee_symbol) {
                continue;
            }
            if !added_pairs.insert((caller_symbol.clone(), callee_symbol.clone())) {
                continue;
            }

            let call_line = caller_start_line + candidate.line as i32;
            let location = Some(classify_call_location(call_line, &sections));
            additions.push((
                caller_symbol.clone(),
                callee_symbol.clone(),
                call_line,
                location,
            ));
        }
    }

    let additions_len = additions.len();
    for (caller, callee, call_line, location) in additions.iter() {
        if let Some(caller_node) = call_graph.get_mut(caller.as_str()) {
            caller_node.callees.insert(callee.clone());
            caller_node.callee_occurrences.push(CalleeOccurrence {
                symbol: callee.clone(),
                line: *call_line,
                location: location.clone(),
            });
        }

        if let Some(callee_node) = call_graph.get_mut(callee.as_str()) {
            callee_node.callers.insert(caller.clone());
        }
    }

    if additions_len > 0 {
        debug!("Inferred {} missing call edges", additions_len);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::types::FunctionNode;
    use std::collections::{HashMap, HashSet};

    fn make_node(symbol: &str, name: &str, file_path: &str, body: &str, start: i32) -> FunctionNode {
        FunctionNode {
            node_id: symbol.to_string(),
            symbol: symbol.to_string(),
            display_name: name.to_string(),
            file_path: file_path.to_string(),
            relative_path: "src/lib.rs".to_string(),
            callers: HashSet::new(),
            callees: HashSet::new(),
            callee_occurrences: Vec::new(),
            range: vec![start, 0, 0],
            body: Some(body.to_string()),
        }
    }

    #[test]
    fn infer_adds_unique_project_call() {
        let mut graph = HashMap::new();
        graph.insert(
            "caller".to_string(),
            make_node("caller", "caller", "file:///proj/src/lib.rs", "fn caller(){ foo(); }", 10),
        );
        graph.insert(
            "foo".to_string(),
            make_node("foo", "foo", "file:///proj/src/lib.rs", "fn foo(){}", 1),
        );

        infer_missing_calls_from_body(
            &mut graph,
            &CallGraphOptions {
                infer_missing_calls: true,
                project_only: true,
            },
        );

        let caller = graph.get("caller").unwrap();
        assert!(caller.callees.contains("foo"));
    }

    #[test]
    fn infer_skips_ambiguous_name() {
        let mut graph = HashMap::new();
        graph.insert(
            "caller".to_string(),
            make_node("caller", "caller", "file:///proj/src/lib.rs", "fn caller(){ dup(); }", 10),
        );
        graph.insert(
            "dup1".to_string(),
            make_node("dup1", "dup", "file:///proj/src/lib.rs", "fn dup(){}", 1),
        );
        graph.insert(
            "dup2".to_string(),
            make_node("dup2", "dup", "file:///proj/src/other.rs", "fn dup(){}", 2),
        );

        infer_missing_calls_from_body(
            &mut graph,
            &CallGraphOptions {
                infer_missing_calls: true,
                project_only: true,
            },
        );

        let caller = graph.get("caller").unwrap();
        assert!(!caller.callees.contains("dup1"));
        assert!(!caller.callees.contains("dup2"));
    }
}

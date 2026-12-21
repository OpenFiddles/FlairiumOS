//! Package details and the read-only install plan for flarium-store.
use crate::{
    command_error, json_escape, json_text, run_aircake, valid_package, Json, Parser,
};
use std::path::PathBuf;

fn kv_fields(text: &str) -> Vec<(String, String)> {
    let mut out = Vec::new();
    for line in text.lines() {
        let line = line.trim_end();
        if line.trim().is_empty() { continue; }
        let trimmed = line.trim_start();
        let (key, value) = match trimmed.find(char::is_whitespace) {
            Some(i) => (&trimmed[..i], trimmed[i..].trim()),
            None => (trimmed, ""),
        };
        out.push((key.to_string(), value.to_string()));
    }
    out
}

fn kv_get<'a>(fields: &'a [(String, String)], key: &str) -> Option<&'a str> {
    fields.iter().find(|(k, _)| k == key).map(|(_, v)| v.as_str())
}

fn json_num(value: &Json) -> Option<i64> {
    match value { Json::Num(n) => n.parse::<i64>().ok(), _ => None }
}

fn py_dict_keys(value: &str) -> Vec<String> {
    // AirCake info prints requires as a Python dict, e.g. {'libfoo': '>=1.0'}.
    let mut out = Vec::new();
    let bytes = value.as_bytes();
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'\'' || bytes[i] == b'"' {
            let quote = bytes[i];
            let start = i + 1;
            let mut j = start;
            while j < bytes.len() && bytes[j] != quote { j += 1; }
            if j < bytes.len() {
                let key = &value[start..j];
                let mut k = j + 1;
                while k < bytes.len() && bytes[k].is_ascii_whitespace() { k += 1; }
                if k < bytes.len() && bytes[k] == b':' {
                    if valid_package(key) { out.push(key.to_string()); }
                }
                i = j + 1;
                continue;
            }
        }
        i += 1;
    }
    out
}

fn json_string_array(items: &[String]) -> String {
    let mut out = String::from("[");
    for (i, item) in items.iter().enumerate() {
        if i > 0 { out.push(','); }
        out.push_str(&json_escape(item));
    }
    out.push(']');
    out
}

fn json_opt_num(value: Option<i64>) -> String {
    match value { Some(n) => n.to_string(), None => "null".into() }
}

fn json_opt_str(value: Option<&str>) -> String {
    match value { Some(s) if !s.is_empty() => json_escape(s), _ => "null".into() }
}

fn clean_error(text: &str) -> String {
    text.trim().trim_start_matches("Error: ").to_string()
}

pub(crate) fn plan_raw_for(arg: &str) -> Result<String, String> {
    // Read-only: AirCake's own dry-run plan. Nothing is written.
    match run_aircake(&["install", arg, "--dry-run", "--json"]) {
        Ok(run) if run.ok => Ok(run.stdout),
        Ok(run) => Err(clean_error(&command_error("aircake install --dry-run --json", &run))),
        Err(e) => Err(e),
    }
}

fn tree_packages(node: &Json, out: &mut Vec<String>) {
    if let Json::Arr(children) = node.get("children").unwrap_or(&Json::Null) {
        for child in children {
            let missing = matches!(child.get("missing"), Some(Json::Bool(true)));
            if !missing {
                let name = child.get("package").and_then(|v| v.as_str())
                    .or_else(|| child.get("name").and_then(|v| v.as_str()));
                if let Some(n) = name {
                    if valid_package(n) { out.push(n.to_string()); }
                }
            }
            tree_packages(child, out);
        }
    }
}

fn string_list(value: Option<&Json>) -> Vec<String> {
    let mut out = Vec::new();
    if let Some(Json::Arr(items)) = value {
        for item in items {
            if let Some(s) = item.as_str() { out.push(s.to_string()); }
        }
    }
    out
}

// One package's details. Every field comes from an AirCake command; missing
// answers stay null/empty so the window can say AirCake has no value.
pub(crate) fn gather_info(name: &str) -> Result<String, String> {
    if !valid_package(name) {
        return Err(format!("invalid package name: {name}"));
    }
    let info_run = run_aircake(&["info", name])?;
    let fields = if info_run.ok {
        kv_fields(&info_run.stdout)
    } else {
        // AirCake info reads the index first. For an installed package with no
        // index cache, the installed commands still answer the real fields.
        let mut fallback = Vec::new();
        let installed_run = run_aircake(&["installed"])?;
        let installed_version = if installed_run.ok {
            installed_run.stdout.lines().find_map(|line| {
                let mut parts = line.split_whitespace();
                if parts.next() == Some(name) { parts.next().map(|v| v.to_string()) } else { None }
            })
        } else { None };
        let Some(installed_version) = installed_version else {
            return Err(clean_error(&command_error(&format!("aircake info {name}"), &info_run)));
        };
        fallback.push(("name".to_string(), name.to_string()));
        fallback.push(("version".to_string(), installed_version.clone()));
        fallback.push(("installed".to_string(), installed_version));
        fallback
    };
    let installed_line = kv_get(&fields, "installed").unwrap_or("no");
    let installed = !installed_line.is_empty() && installed_line != "no";
    let installed_version = if installed { Some(installed_line) } else { None };
    let version = kv_get(&fields, "version")
        .filter(|v| !v.is_empty())
        .or(installed_version)
        .unwrap_or("");
    let description = kv_get(&fields, "description").unwrap_or("");
    let mut license = kv_get(&fields, "license").unwrap_or("").to_string();
    let source = kv_get(&fields, "source").unwrap_or("");
    if installed && license.is_empty() {
        if let Ok(run) = run_aircake(&["licenses", "--json"]) {
            if run.ok {
                if let Some(report) = Parser::parse(run.stdout.trim()) {
                    if let Some(Json::Arr(groups)) = report.get("licenses") {
                        for group in groups {
                            let lic = group.get("license").and_then(|v| v.as_str()).unwrap_or("");
                            let mut has = false;
                            if let Some(Json::Arr(pkgs)) = group.get("packages") {
                                has = pkgs.iter().any(|p| p.as_str() == Some(name));
                            }
                            if has { license = lic.to_string(); break; }
                        }
                    }
                }
            }
        }
    }
    let license = license.as_str();
    let declared_requires = kv_get(&fields, "requires").map(py_dict_keys).unwrap_or_default();

    let (plan_json, plan_error) = match plan_raw_for(name) {
        Ok(raw) => match Parser::parse(raw.trim()) {
            Some(value) => (Some(value), None),
            None => (None, Some("aircake install --dry-run --json did not return JSON".to_string())),
        },
        Err(e) => (None, Some(e)),
    };

    let mut plan_row: Option<&Json> = None;
    let mut pulls_in: Vec<String> = Vec::new();
    if let Some(plan) = &plan_json {
        if let Some(Json::Arr(rows)) = plan.get("packages") {
            for row in rows {
                let row_name = row.get("name").and_then(|v| v.as_str()).unwrap_or("");
                if row_name == name {
                    plan_row = Some(row);
                } else if !row_name.is_empty() && valid_package(row_name) {
                    pulls_in.push(row_name.to_string());
                }
            }
        }
    }
    // Installed packages: the dependency tree is the exact requires walk.
    if installed {
        if let Ok(run) = run_aircake(&["tree", name, "--json"]) {
            if run.ok {
                if let Some(tree) = Parser::parse(run.stdout.trim()) {
                    if let Some(Json::Arr(roots)) = tree.get("roots") {
                        for root_node in roots { tree_packages(root_node, &mut pulls_in); }
                    }
                }
            }
        }
    }
    pulls_in.extend(declared_requires);
    pulls_in.sort();
    pulls_in.dedup();
    pulls_in.retain(|p| p != name);

    // Installed size is the real on-disk size for an installed package; for a
    // package not installed yet, AirCake's dry-run unpacked size is the estimate.
    let mut installed_size: Option<i64> = None;
    if installed {
        if let Ok(run) = run_aircake(&["size", name, "--json"]) {
            if run.ok {
                if let Some(json) = Parser::parse(run.stdout.trim()) {
                    installed_size = json.get("bytes").and_then(json_num);
                }
            }
        }
    }
    if installed_size.is_none() {
        if let Some(row) = plan_row {
            installed_size = row.get("unpacked_bytes").and_then(json_num);
        }
    }
    let mut download_size: Option<i64> = None;
    if let Some(row) = plan_row {
        download_size = row.get("download_bytes").and_then(json_num);
    }
    if download_size.is_none() {
        download_size = kv_get(&fields, "size").and_then(|v| v.parse::<i64>().ok());
    }

    let mut needed_by: Vec<String> = Vec::new();
    let mut needed_by_known = true;
    if installed {
        match run_aircake(&["rdepends", name, "--json"]) {
            Ok(run) if run.ok => {
                if let Some(json) = Parser::parse(run.stdout.trim()) {
                    needed_by.extend(string_list(json.get("direct")));
                    needed_by.extend(string_list(json.get("transitive")));
                } else { needed_by_known = false; }
            }
            _ => { needed_by_known = false; }
        }
    }
    needed_by.sort();
    needed_by.dedup();

    let mut conflicts: Vec<String> = Vec::new();
    if let Some(plan) = &plan_json {
        if let Some(fit) = plan.get("fit") {
            for issue in string_list(fit.get("issues")) {
                if issue.to_lowercase().contains("conflict") { conflicts.push(issue); }
            }
        }
    }
    if installed {
        if let Ok(run) = run_aircake(&["conflicts", name, "--json"]) {
            if run.ok {
                if let Some(report) = Parser::parse(run.stdout.trim()) {
                    if let Some(Json::Arr(rows)) = report.get("active") {
                        for row in rows {
                            let pkg = row.get("package").and_then(|v| v.as_str()).unwrap_or("");
                            let other = row.get("conflicts_with").and_then(|v| v.as_str()).unwrap_or("");
                            if !pkg.is_empty() || !other.is_empty() {
                                conflicts.push(format!("{pkg} conflicts with {other}"));
                            }
                        }
                    }
                }
            }
        }
    }
    conflicts.sort();
    conflicts.dedup();

    let mut files: Option<Vec<String>> = Some(Vec::new());
    if installed {
        match run_aircake(&["files", name, "--json"]) {
            Ok(run) if run.ok => {
                if let Some(json) = Parser::parse(run.stdout.trim()) {
                    let mut list = Vec::new();
                    if let Some(Json::Arr(items)) = json.get("files") {
                        for item in items {
                            if let Some(path) = item.get("path").and_then(|v| v.as_str()) {
                                list.push(path.to_string());
                            }
                        }
                    }
                    list.sort();
                    files = Some(list);
                } else { files = None; }
            }
            _ => { files = None; }
        }
    }

    let plan_text = plan_json.as_ref().map(json_text).unwrap_or_else(|| "null".into());
    let files_text = match &files {
        Some(list) => json_string_array(list),
        None => "null".into(),
    };
    let needed_by_text = if needed_by_known {
        json_string_array(&needed_by)
    } else { "null".into() };
    Ok(format!("{{\"name\":{},\"version\":{},\"description\":{},\"license\":{},\"installed\":{},\"installedVersion\":{},\"installedSize\":{},\"downloadSize\":{},\"pullsIn\":{},\"neededBy\":{},\"conflicts\":{},\"source\":{},\"files\":{},\"plan\":{},\"planError\":{}}}",
        json_escape(name), json_escape(version), json_escape(description), json_escape(license),
        if installed { "true" } else { "false" },
        json_opt_str(installed_version),
        json_opt_num(installed_size), json_opt_num(download_size),
        json_string_array(&pulls_in), needed_by_text, json_string_array(&conflicts),
        json_opt_str(if source.is_empty() { None } else { Some(source) }),
        files_text, plan_text,
        json_opt_str(plan_error.as_deref())))
}

pub(crate) fn info_cli(pkg: &str, as_json: bool) -> i32 {
    let text = match gather_info(pkg) {
        Ok(t) => t,
        Err(e) => { eprintln!("flarium-store: {e}"); return 1; }
    };
    if as_json { println!("{text}"); return 0; }
    let json = match Parser::parse(&text) {
        Some(j) => j,
        None => { eprintln!("flarium-store: internal error: bad info JSON"); return 1; }
    };
    let s = |key: &str| json.get(key).and_then(|v| v.as_str()).unwrap_or("").to_string();
    let list = |key: &str| match json.get(key) {
        Some(Json::Arr(items)) => items.iter().filter_map(|v| v.as_str().map(|s| s.to_string())).collect::<Vec<_>>(),
        _ => Vec::new(),
    };
    let num = |key: &str| json.get(key).and_then(json_num);
    println!("name: {}", s("name"));
    println!("version: {}", { let v = s("version"); if v.is_empty() { "not recorded by AirCake".into() } else { v } });
    println!("description: {}", { let v = s("description"); if v.is_empty() { "no description recorded by AirCake".into() } else { v } });
    println!("license: {}", { let v = s("license"); if v.is_empty() { "no license recorded by AirCake".into() } else { v } });
    if matches!(json.get("installed"), Some(Json::Bool(true))) {
        let iv = s("installedVersion");
        println!("installed: yes{}", if iv.is_empty() { "".into() } else { format!(" ({iv})") });
    } else {
        println!("installed: no");
    }
    match num("installedSize") {
        Some(n) => println!("installed size: {n} bytes"),
        None => println!("installed size: not recorded by AirCake"),
    }
    match num("downloadSize") {
        Some(n) => println!("download size: {n} bytes"),
        None => println!("download size: not recorded by AirCake"),
    }
    let pulls = list("pullsIn");
    println!("pulls in: {}", if pulls.is_empty() { "none".into() } else { pulls.join(", ") });
    match json.get("neededBy") {
        Some(Json::Arr(_)) => {
            let needed = list("neededBy");
            let msg = if !matches!(json.get("installed"), Some(Json::Bool(true))) {
                "none (not installed)".to_string()
            } else if needed.is_empty() { "no installed package needs it".into() } else { needed.join(", ") };
            println!("needed by: {msg}");
        }
        _ => println!("needed by: AirCake could not answer"),
    }
    let conf = list("conflicts");
    println!("conflicts: {}", if conf.is_empty() { "no conflicts with installed packages reported".into() } else { conf.join("; ") });
    println!("source: {}", { let v = s("source"); if v.is_empty() { "not recorded by AirCake".into() } else { v } });
    match json.get("files") {
        Some(Json::Arr(_)) => {
            let files = list("files");
            println!("files: {}", if files.is_empty() { "none recorded".into() } else { format!("{}", files.len()) });
            for f in files { println!("  {f}"); }
        }
        _ => println!("files: AirCake could not list the files"),
    }
    if let Some(err) = json.get("planError").and_then(|v| v.as_str()) {
        println!("install plan: not available ({err})");
    } else {
        println!("install plan: read-only preview available (use --json or the window)");
    }
    0
}

pub(crate) fn plan_cli(arg: &str, as_json: bool) -> i32 {
    let is_airp = arg.ends_with(".airp") && PathBuf::from(arg).is_file();
    if !is_airp && !valid_package(arg) {
        eprintln!("flarium-store: invalid package name: {arg}");
        return 2;
    }
    let raw = match plan_raw_for(arg) {
        Ok(r) => r,
        Err(e) => { eprintln!("flarium-store: {e}"); return 1; }
    };
    if as_json {
        print!("{raw}");
        if !raw.ends_with('\n') { println!(); }
        return 0;
    }
    let plan = match Parser::parse(raw.trim()) {
        Some(p) => p,
        None => { eprintln!("flarium-store: aircake dry-run did not return JSON"); return 1; }
    };
    println!("Install plan (read-only; nothing is installed)");
    let rows = match plan.get("packages") { Some(Json::Arr(items)) => items.as_slice(), _ => &[] };
    if rows.is_empty() {
        println!("  Nothing to add.");
    }
    for row in rows {
        let name = row.get("name").and_then(|v| v.as_str()).unwrap_or("?");
        let version = row.get("version").and_then(|v| v.as_str()).unwrap_or("unknown");
        let reason = row.get("reason").and_then(|v| v.as_str()).unwrap_or("");
        let dl = row.get("download_bytes").and_then(json_num);
        let up = row.get("unpacked_bytes").and_then(json_num);
        println!("  {name} {version} ({reason})  download {}, unpacked {}",
            dl.map(|n| format!("{n} bytes")).unwrap_or_else(|| "not recorded by AirCake".into()),
            up.map(|n| format!("{n} bytes")).unwrap_or_else(|| "not recorded by AirCake".into()));
    }
    let tot_dl = plan.get("total_download_bytes").and_then(json_num);
    let tot_up = plan.get("total_unpacked_bytes").and_then(json_num);
    println!("  Total download: {}", tot_dl.map(|n| format!("{n} bytes")).unwrap_or_else(|| "not recorded by AirCake".into()));
    println!("  Total unpacked: {}", tot_up.map(|n| format!("{n} bytes")).unwrap_or_else(|| "not recorded by AirCake".into()));
    if let Some(Json::Obj(entries)) = plan.get("free_space") {
        for (root, value) in entries {
            match json_num(value) {
                Some(n) => println!("  Free space at {root}: {n} bytes"),
                None => println!("  Free space at {root}: not recorded by AirCake"),
            }
        }
    }
    if let Some(fit) = plan.get("fit") {
        let ok = matches!(fit.get("ok"), Some(Json::Bool(true)));
        if ok {
            println!("  Fit: ok");
        } else {
            let issues = string_list(fit.get("issues"));
            println!("  Fit: would be refused — {}", issues.join("; "));
        }
    }
    0
}


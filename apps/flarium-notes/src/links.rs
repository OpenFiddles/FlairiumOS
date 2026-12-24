//! `links [id|title] [--json]` — [[Title]] links + backlinks, read-only.
//!
//! A link is `[[Title]]` or `[[Title|label]]` in a note body. Links
//! inside fenced code blocks are code, not links. Targets match live
//! note titles case-insensitively; a target with no live note is
//! broken (named, never hidden), and a target matching several live
//! notes is ambiguous (all matches named, none guessed). Trashed
//! notes stay out both ways and are counted as skipped. Nothing is
//! stored — links are read from the bodies every time.

use crate::{find_note, json_escape, load_notes, load_trash, Note};

/// Link targets in one body, as written, first-seen order, deduped
/// case-insensitively.
pub fn note_links(body: &str) -> Vec<String> {
    let mut out: Vec<String> = Vec::new();
    let mut fence: Option<char> = None;
    for raw in body.lines() {
        let line = raw.trim_start_matches([' ', '\t']);
        let fc = if line.starts_with("```") { Some('`') }
            else if line.starts_with("~~~") { Some('~') } else { None };
        if let Some(c) = fc {
            match fence { None => fence = Some(c),
                Some(o) if o == c => fence = None, Some(_) => {} }
            continue;
        }
        if fence.is_some() { continue; }
        let mut rest = raw;
        while let Some(s) = rest.find("[[") {
            let after = &rest[s + 2..];
            let Some(e) = after.find("]]") else { break };
            let inner = &after[..e];
            let target = inner.split('|').next().unwrap_or("").trim();
            if !target.is_empty() && !target.contains(['[', ']'])
                && !out.iter().any(|t| t.eq_ignore_ascii_case(target)) {
                out.push(target.to_string());
            }
            rest = &after[e + 2..];
        }
    }
    out
}

fn matches<'a>(notes: &'a [Note], target: &str) -> Vec<&'a Note> {
    notes.iter().filter(|n| n.title.eq_ignore_ascii_case(target)).collect()
}

fn note_json(n: &Note) -> String {
    format!("{{\"id\":{},\"title\":{}}}", json_escape(&n.id), json_escape(&n.title))
}

/// Outgoing links of one note as JSON array entries.
fn outgoing_json(notes: &[Note], n: &Note) -> String {
    let mut s = String::from("[");
    for (i, t) in note_links(&n.body).iter().enumerate() {
        if i > 0 { s.push(','); }
        let m = matches(notes, t);
        let status = match m.len() { 0 => "broken", 1 => "ok", _ => "ambiguous" };
        s.push_str(&format!("{{\"target\":{},\"status\":\"{status}\",\"notes\":[",
            json_escape(t)));
        for (k, hit) in m.iter().enumerate() {
            if k > 0 { s.push(','); }
            s.push_str(&note_json(hit));
        }
        s.push_str("]}");
    }
    s.push(']');
    s
}

/// Window rows for one note: same outgoing JSON as the CLI.
pub fn window_links_json(notes: &[Note], n: &Note) -> String {
    outgoing_json(notes, n)
}

/// Window backlinks for one note: same rows as the CLI.
pub fn window_backlinks_json(notes: &[Note], n: &Note) -> String {
    let mut s = String::from("[");
    for (i, b) in backlinks(notes, n).iter().enumerate() {
        if i > 0 { s.push(','); }
        s.push_str(&note_json(b));
    }
    s.push(']');
    s
}

fn backlinks<'a>(notes: &'a [Note], n: &Note) -> Vec<&'a Note> {
    notes.iter().filter(|src| src.id != n.id
        && note_links(&src.body).iter().any(|t| t.eq_ignore_ascii_case(&n.title)))
        .collect()
}

/// Run `links [id|title] [--json]`. Returns the process exit code.
pub fn run_links(key: Option<&str>, json: bool) -> i32 {
    let notes = load_notes();
    let skipped = load_trash().len();
    if let Some(k) = key {
        let Some(n) = find_note(&notes, k) else {
            eprintln!("flarium-notes: note not found: {k}");
            return 1;
        };
        let back = backlinks(&notes, &n);
        if json {
            print!("{{\"id\":{},\"title\":{},\"links\":{},\"backlinks\":[",
                json_escape(&n.id), json_escape(&n.title),
                outgoing_json(&notes, &n));
            for (i, b) in back.iter().enumerate() {
                if i > 0 { print!(","); }
                print!("{}", note_json(b));
            }
            println!("],\"skippedTrash\":{skipped}}}");
        } else {
            let links = note_links(&n.body);
            if links.is_empty() {
                println!("{} links nowhere yet (write [[Title]] to link a note)", n.title);
            }
            for t in &links {
                let m = matches(&notes, t);
                match m.len() {
                    0 => println!("[[{t}]]\tbroken (no live note with that title)"),
                    1 => println!("[[{t}]]\t-> {}", m[0].title),
                    _ => println!("[[{t}]]\tambiguous ({} notes share that title)",
                        m.len()),
                }
            }
            if back.is_empty() {
                println!("linked from: nobody yet");
            } else {
                let titles: Vec<&str> = back.iter().map(|b| b.title.as_str()).collect();
                println!("linked from: {}", titles.join(", "));
            }
        }
        return 0;
    }
    // Whole notebook: every note with links, broken ones counted.
    let (mut total, mut broken) = (0usize, 0usize);
    if json { print!("{{\"notes\":["); }
    let mut first = true;
    for n in &notes {
        let links = note_links(&n.body);
        if links.is_empty() { continue; }
        total += links.len();
        broken += links.iter().filter(|t| matches(&notes, t).is_empty()).count();
        if json {
            if !first { print!(","); }
            print!("{{\"id\":{},\"title\":{},\"links\":{}}}",
                json_escape(&n.id), json_escape(&n.title),
                outgoing_json(&notes, n));
        } else {
            for t in &links {
                let m = matches(&notes, t);
                let tag = match m.len() { 0 => "broken", 1 => "ok", _ => "ambiguous" };
                println!("{}\t[[{}]]\t{}", n.title, t, tag);
            }
        }
        first = false;
    }
    if json {
        println!("],\"totalLinks\":{total},\"brokenLinks\":{broken},\"skippedTrash\":{skipped}}}");
    } else if total == 0 {
        println!("no links yet (write [[Title]] in a note to link another)");
    } else {
        println!("{total} link{} across {} live note{}, {broken} broken",
            if total == 1 { "" } else { "s" }, notes.len(),
            if notes.len() == 1 { "" } else { "s" });
    }
    0
}

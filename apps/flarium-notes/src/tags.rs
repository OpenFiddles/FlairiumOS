//! `tags [tag] [--json]` — a #tag index over live notes, read-only.
//!
//! A tag is `#word` where `#` starts a word (line start, or after
//! whitespace / `(` / `[`) and the word holds at least one letter, so
//! headings (`# Title`), issue numbers (`#123`) and mid-word hashes
//! (`C#`, `a#b`) never count. Tags inside fenced code blocks are code,
//! not tags. Names fold to lowercase; a note counts once per tag no
//! matter how often it repeats it. Trashed notes stay out and are
//! counted as skipped. Nothing is stored — the index is read from the
//! note bodies every time, so it can never drift from the notebook.

use std::collections::BTreeMap;

use crate::{json_escape, load_notes, load_trash, Note};

/// Tags in one note body, lowercased, in first-seen order, deduped.
pub fn note_tags(body: &str) -> Vec<String> {
    let mut tags: Vec<String> = Vec::new();
    let mut fence: Option<char> = None;
    for raw in body.lines() {
        let line = raw.trim_start_matches([' ', '\t']);
        let fence_char = if line.starts_with("```") {
            Some('`')
        } else if line.starts_with("~~~") {
            Some('~')
        } else {
            None
        };
        if let Some(c) = fence_char {
            match fence {
                None => fence = Some(c),
                Some(open) if open == c => fence = None,
                Some(_) => {}
            }
            continue;
        }
        if fence.is_some() {
            continue;
        }
        let chars: Vec<char> = raw.chars().collect();
        let mut i = 0;
        while i < chars.len() {
            let starts_word = i == 0
                || chars[i - 1].is_whitespace()
                || matches!(chars[i - 1], '(' | '[');
            if chars[i] == '#' && starts_word {
                let mut j = i + 1;
                while j < chars.len()
                    && (chars[j].is_alphanumeric() || matches!(chars[j], '_' | '-'))
                {
                    j += 1;
                }
                let word: String = chars[i + 1..j].iter().collect();
                // Trim trailing separators: "#trip-" is the tag "trip".
                let word = word.trim_end_matches(['_', '-']);
                if word.chars().any(|c| c.is_alphabetic()) {
                    let tag = word.to_lowercase();
                    if !tags.contains(&tag) {
                        tags.push(tag);
                    }
                }
                i = j.max(i + 1);
            } else {
                i += 1;
            }
        }
    }
    tags
}

struct TagRow {
    tag: String,
    notes: Vec<(String, String)>, // (id, title)
}

/// Tag index as window JSON: `[{"tag":..,"count":n,"ids":[..]}]`,
/// most-used first — the same rows the CLI prints, so the window
/// filter and `tags` can never disagree.
pub fn window_tags_json(notes: &[Note]) -> String {
    let mut out = String::from("[");
    for (i, r) in tag_index(notes).iter().enumerate() {
        if i > 0 { out.push(','); }
        out.push_str(&format!("{{\"tag\":{},\"count\":{},\"ids\":[",
            json_escape(&r.tag), r.notes.len()));
        for (k, (id, _)) in r.notes.iter().enumerate() {
            if k > 0 { out.push(','); }
            out.push_str(&json_escape(id));
        }
        out.push_str("]}");
    }
    out.push(']');
    out
}

fn tag_index(notes: &[Note]) -> Vec<TagRow> {
    let mut map: BTreeMap<String, Vec<(String, String)>> = BTreeMap::new();
    for n in notes {
        for tag in note_tags(&n.body) {
            map.entry(tag).or_default().push((n.id.clone(), n.title.clone()));
        }
    }
    let mut rows: Vec<TagRow> = map
        .into_iter()
        .map(|(tag, notes)| TagRow { tag, notes })
        .collect();
    // Most-used first; alphabetical inside a count so output is stable.
    rows.sort_by(|a, b| b.notes.len().cmp(&a.notes.len()).then(a.tag.cmp(&b.tag)));
    rows
}

/// Run `tags [tag] [--json]`. Returns the process exit code.
pub fn run_tags(want: Option<&str>, json: bool) -> i32 {
    let notes = load_notes();
    let skipped_trash = load_trash().len();
    let rows = tag_index(&notes);
    let want = want.map(|w| w.trim_start_matches('#').to_lowercase());
    if let Some(w) = &want {
        if w.is_empty() || !w.chars().any(|c| c.is_alphabetic()) {
            eprintln!("flarium-notes: tags needs a tag name with a letter in it");
            return 2;
        }
    }
    let picked: Vec<&TagRow> = match &want {
        Some(w) => rows.iter().filter(|r| &r.tag == w).collect(),
        None => rows.iter().collect(),
    };
    if json {
        print!("{{\"tags\":[");
        for (i, r) in picked.iter().enumerate() {
            if i > 0 {
                print!(",");
            }
            print!("{{\"tag\":{},\"notes\":[", json_escape(&r.tag));
            for (k, (id, title)) in r.notes.iter().enumerate() {
                if k > 0 {
                    print!(",");
                }
                print!("{{\"id\":{},\"title\":{}}}", json_escape(id), json_escape(title));
            }
            print!("]}}");
        }
        println!("],\"skippedTrash\":{skipped_trash}}}");
    } else if picked.is_empty() {
        match &want {
            Some(w) => println!("no live note is tagged #{w}"),
            None => println!("no tags yet (write #word in a note to start one)"),
        }
    } else {
        for r in &picked {
            let titles: Vec<&str> = r.notes.iter().map(|(_, t)| t.as_str()).collect();
            println!("#{}\t{} note{}\t{}", r.tag, r.notes.len(),
                if r.notes.len() == 1 { "" } else { "s" }, titles.join(", "));
        }
        if want.is_none() {
            println!("{} tag{} across {} live note{}",
                picked.len(), if picked.len() == 1 { "" } else { "s" },
                notes.len(), if notes.len() == 1 { "" } else { "s" });
        }
    }
    0
}

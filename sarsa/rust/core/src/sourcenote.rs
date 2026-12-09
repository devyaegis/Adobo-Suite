//! The parts of sourcenote.py Sarsa uses: finding notes and the note for a PDF.

use crate::{frontmatter as fm, py};

pub use crate::frontmatter::find_notes;

/// The note's PDF path, as meta_from_frontmatter resolves it (relative to the note's folder).
fn pdf_of(v: &fm::Val, note_path: &str) -> String {
    let p = v.py_str();
    let p = p.trim_matches(|c| c == '[' || c == ']').to_string();
    if !std::path::Path::new(&p).is_absolute() {
        return py::path_str(py::normpath(
            &std::path::Path::new(&py::dirname(note_path)).join(&p),
        ));
    }
    p
}

pub fn find_note_for_pdf(folder: &str, pdf: &str) -> Option<String> {
    let pdf_key = py::path_key(pdf);
    let stem = py::splitext(&py::basename(&py::path_str(py::abspath(pdf))))
        .0
        .to_lowercase();
    for p in find_notes(folder) {
        let Ok(text) = py::read_text(&p) else {
            continue;
        };
        let head: String = text.chars().take(4000).collect();
        let d = fm::read(&head);
        if let Some(v) = fm::get(&d, "pdf").filter(|v| v.truthy()) {
            if py::path_key(pdf_of(v, &p)) == pdf_key {
                return Some(p);
            }
        }
        if py::splitext(&py::basename(&p)).0.to_lowercase() == stem
            && fm::get(&d, "type") == Some(&fm::Val::S("source".into()))
        {
            return Some(p);
        }
    }
    None
}

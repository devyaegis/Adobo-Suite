//! Markdown to HTML laid out the way Python-Markdown ("extra", "sane_lists", xhtml) writes it: one block per line,
//! blocks joined by "\n", no trailing newline, `<hr />`, table cells on their own lines.

use pulldown_cmark::{Alignment, CodeBlockKind, Event, HeadingLevel, Options, Parser, Tag, TagEnd};

fn esc_text(s: &str, out: &mut String) {
    for c in s.chars() {
        match c {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            c => out.push(c),
        }
    }
}

fn esc_attr(s: &str, out: &mut String) {
    for c in s.chars() {
        match c {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            '"' => out.push_str("&quot;"),
            c => out.push(c),
        }
    }
}

fn level(l: HeadingLevel) -> u8 {
    match l {
        HeadingLevel::H1 => 1,
        HeadingLevel::H2 => 2,
        HeadingLevel::H3 => 3,
        HeadingLevel::H4 => 4,
        HeadingLevel::H5 => 5,
        HeadingLevel::H6 => 6,
    }
}

pub fn render(text: &str) -> String {
    let mut opts = Options::empty();
    opts.insert(Options::ENABLE_TABLES);
    opts.insert(Options::ENABLE_FOOTNOTES);
    let mut out = String::new();
    // tight lists: paragraphs inside items are not wrapped in <p>
    let mut tight: Vec<bool> = Vec::new();
    let mut aligns: Vec<Alignment> = Vec::new();
    let mut cell = 0usize;
    let mut in_head = false;
    let nl = |out: &mut String| {
        if !out.is_empty() && !out.ends_with('\n') {
            out.push('\n');
        }
    };
    for ev in Parser::new_ext(text, opts) {
        match ev {
            Event::Start(tag) => match tag {
                Tag::Paragraph => {
                    if tight.last() != Some(&true) {
                        nl(&mut out);
                        out.push_str("<p>");
                    }
                }
                Tag::Heading { level: l, .. } => {
                    nl(&mut out);
                    out.push_str(&format!("<h{}>", level(l)));
                }
                Tag::BlockQuote(_) => {
                    nl(&mut out);
                    out.push_str("<blockquote>");
                }
                Tag::CodeBlock(kind) => {
                    nl(&mut out);
                    match kind {
                        CodeBlockKind::Fenced(lang) if !lang.is_empty() => {
                            out.push_str("<pre><code class=\"language-");
                            esc_attr(lang.split_whitespace().next().unwrap_or(""), &mut out);
                            out.push_str("\">");
                        }
                        _ => out.push_str("<pre><code>"),
                    }
                }
                Tag::List(start) => {
                    nl(&mut out);
                    match start {
                        None => out.push_str("<ul>"),
                        Some(1) => out.push_str("<ol>"),
                        Some(n) => out.push_str(&format!("<ol start=\"{n}\">")),
                    }
                    // pulldown-cmark already drops <p> events inside tight items
                    tight.push(false);
                }
                Tag::Item => {
                    nl(&mut out);
                    out.push_str("<li>");
                }
                Tag::Table(a) => {
                    nl(&mut out);
                    aligns = a;
                    out.push_str("<table>");
                }
                Tag::TableHead => {
                    nl(&mut out);
                    out.push_str("<thead>\n<tr>");
                    in_head = true;
                    cell = 0;
                }
                Tag::TableRow => {
                    nl(&mut out);
                    out.push_str("<tr>");
                    cell = 0;
                }
                Tag::TableCell => {
                    nl(&mut out);
                    let t = if in_head { "th" } else { "td" };
                    let style = match aligns.get(cell) {
                        Some(Alignment::Left) => " style=\"text-align: left;\"",
                        Some(Alignment::Right) => " style=\"text-align: right;\"",
                        Some(Alignment::Center) => " style=\"text-align: center;\"",
                        _ => "",
                    };
                    out.push_str(&format!("<{t}{style}>"));
                }
                Tag::Emphasis => out.push_str("<em>"),
                Tag::Strong => out.push_str("<strong>"),
                Tag::Strikethrough => out.push_str("<del>"),
                Tag::Link {
                    dest_url, title, ..
                } => {
                    out.push_str("<a href=\"");
                    esc_attr(&dest_url, &mut out);
                    out.push('"');
                    if !title.is_empty() {
                        out.push_str(" title=\"");
                        esc_attr(&title, &mut out);
                        out.push('"');
                    }
                    out.push('>');
                }
                Tag::Image {
                    dest_url, title, ..
                } => {
                    out.push_str("<img alt=\"");
                    // alt text follows as Text events; collected below
                    out.push_str("\u{0}IMG\u{0}");
                    out.push_str("\" src=\"");
                    esc_attr(&dest_url, &mut out);
                    out.push('"');
                    if !title.is_empty() {
                        out.push_str(" title=\"");
                        esc_attr(&title, &mut out);
                        out.push('"');
                    }
                    out.push_str(" />");
                }
                _ => {}
            },
            Event::End(tag) => match tag {
                TagEnd::Paragraph => {
                    if tight.last() != Some(&true) {
                        out.push_str("</p>");
                    }
                }
                TagEnd::Heading(l) => out.push_str(&format!("</h{}>", level(l))),
                TagEnd::BlockQuote(_) => {
                    nl(&mut out);
                    out.push_str("</blockquote>");
                }
                TagEnd::CodeBlock => {
                    out.push_str("</code></pre>");
                }
                TagEnd::List(ordered) => {
                    tight.pop();
                    nl(&mut out);
                    out.push_str(if ordered { "</ol>" } else { "</ul>" });
                }
                TagEnd::Item => {
                    if out.ends_with("</p>") || out.ends_with("</ul>") || out.ends_with("</ol>") {
                        nl(&mut out);
                    }
                    out.push_str("</li>");
                }
                TagEnd::Table => {
                    nl(&mut out);
                    out.push_str("</tbody>\n</table>");
                }
                TagEnd::TableHead => {
                    nl(&mut out);
                    out.push_str("</tr>\n</thead>\n<tbody>");
                    in_head = false;
                }
                TagEnd::TableRow => {
                    nl(&mut out);
                    out.push_str("</tr>");
                }
                TagEnd::TableCell => {
                    out.push_str(if in_head { "</th>" } else { "</td>" });
                    cell += 1;
                }
                TagEnd::Emphasis => out.push_str("</em>"),
                TagEnd::Strong => out.push_str("</strong>"),
                TagEnd::Strikethrough => out.push_str("</del>"),
                TagEnd::Link => out.push_str("</a>"),
                _ => {}
            },
            Event::Text(t) => {
                if let Some(i) = out.rfind("\u{0}IMG\u{0}") {
                    let mut alt = String::new();
                    esc_attr(&t, &mut alt);
                    out.replace_range(i..i + 5, &alt);
                } else {
                    esc_text(&t, &mut out);
                }
            }
            Event::Code(t) => {
                out.push_str("<code>");
                esc_text(&t, &mut out);
                out.push_str("</code>");
            }
            Event::Html(h) | Event::InlineHtml(h) => out.push_str(&h),
            Event::SoftBreak => out.push('\n'),
            Event::HardBreak => out.push_str("<br />\n"),
            Event::Rule => {
                nl(&mut out);
                out.push_str("<hr />");
            }
            _ => {}
        }
    }
    out.replace("\u{0}IMG\u{0}", "")
        .trim_end_matches('\n')
        .to_string()
}

#[cfg(test)]
mod tests {
    use super::render;
    #[test]
    fn python_markdown_layout() {
        let t = "Read papers\n\n## Why\n\nI want to **understand** the numbers in *papers*.\n\n- hypothesis tests\n- regression\n\n| Topic | Done |\n|---|---|\n| Means | yes |\n\nSee [Khan Academy](https://www.khanacademy.org).";
        assert_eq!(render(t), "<p>Read papers</p>\n<h2>Why</h2>\n<p>I want to <strong>understand</strong> the numbers in <em>papers</em>.</p>\n<ul>\n<li>hypothesis tests</li>\n<li>regression</li>\n</ul>\n<table>\n<thead>\n<tr>\n<th>Topic</th>\n<th>Done</th>\n</tr>\n</thead>\n<tbody>\n<tr>\n<td>Means</td>\n<td>yes</td>\n</tr>\n</tbody>\n</table>\n<p>See <a href=\"https://www.khanacademy.org\">Khan Academy</a>.</p>");
        assert_eq!(
            render("# Not found\n\nThat page doesn't exist."),
            "<h1>Not found</h1>\n<p>That page doesn't exist.</p>"
        );
    }
}

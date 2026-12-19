"""The graph: your skills and Obsidian pages as nodes, [[wikilinks]] and skill membership as connections.

  - skill nodes: one per skill (its README and CURRICULUM fold into it);
  - page nodes: Markdown pages in the vault(s) Sarsa and your skills live in (Templates and .obsidian left out);
  - links: a page's [[wikilinks]] to other pages, plus page <-> skill when the page belongs to the skill
    (its writing/ and notes/, pages linked with it, lesson topics, a page named like the skill).
"""
from __future__ import annotations

import os
from collections import defaultdict, deque
from urllib.parse import quote

from . import store, vault


def _k(p: str) -> str:
    return os.path.normcase(os.path.abspath(p))


def build(st, linked_fn, scope: str | None = None, mode: str = "skills", depth: int = 2) -> dict:
    """{"nodes": [...], "links": [...]} for the graph page. `linked_fn(st, skill)` lists a skill's linked pages."""
    home = store.home()
    skill_of_folder = {_k(s.folder): s for s in st.skills}
    nodes: dict[str, dict] = {}
    edges: set[tuple[str, str]] = set()

    for s in st.skills:
        nodes["skill:" + s.slug] = {"id": "skill:" + s.slug, "label": s.title, "kind": "skill", "color": s.color,
                                    "url": f"/s/{s.slug}", "skill": s.slug}

    def page_id(path: str) -> str | None:
        """Pages inside a skill's own folder (not writing/ or notes/) are the skill itself; other Sarsa files are hidden."""
        k = _k(path)
        if k.startswith(_k(home) + os.sep):
            for folder, s in skill_of_folder.items():
                if k.startswith(folder + os.sep):
                    rel = os.path.relpath(k, folder).split(os.sep)[0]
                    return "skill:" + s.slug if rel not in ("writing", "notes", "files") else "page:" + k
            return None                                           # reviews, activity, …
        return "page:" + k

    roots = []
    for start in [home] + [s.home_dir for s in st.skills]:
        r = vault.vault_of(start)
        if r and r not in roots:
            roots.append(r)
    for root in roots:
        idx = vault.index(root)
        for path, targets in idx["links"].items():
            pid = page_id(path)
            if pid is None:
                continue
            if pid not in nodes:
                nodes[pid] = {"id": pid, "label": os.path.splitext(os.path.basename(path))[0], "kind": "page",
                              "url": "obsidian://open?path=" + quote(os.path.abspath(path)), "path": os.path.abspath(path),
                              "root": root}
            for t in targets:
                tp = idx["pages"].get(t)
                tid = page_id(tp) if tp else None
                if tid and tid != pid:
                    edges.add(tuple(sorted((pid, tid))))
        titles = {vault._key(s.title): s for s in st.skills} | {vault._key(s.slug): s for s in st.skills}
        for name, path in idx["pages"].items():                  # a page named like a skill ([[CS 101]] category)
            s = titles.get(name)
            pid = page_id(path)
            if s and pid and pid.startswith("page:"):
                edges.add(tuple(sorted((pid, "skill:" + s.slug))))

    for s in st.skills:                                          # pages that belong to each skill
        sid = "skill:" + s.slug
        for path, _why in linked_fn(st, s):
            pid = page_id(path)
            if pid and pid in nodes and pid != sid:
                edges.add(tuple(sorted((pid, sid))))
        for d in (s.writing_dir, s.notes_dir):
            for pid, n in list(nodes.items()):
                if n["kind"] == "page" and _k(n["path"]).startswith(_k(d) + os.sep):
                    n["kind"] = "note" if d == s.notes_dir else "writing"
                    edges.add(tuple(sorted((pid, sid))))

    # same name in two places (a README in each vault): say where each one is
    by_label = defaultdict(list)
    for n in nodes.values():
        if n["kind"] != "skill":
            by_label[n["label"].lower()].append(n)
    for group in by_label.values():
        if len(group) > 1:
            for n in group:
                where = (os.path.basename(n["root"]) if len({g["root"] for g in group}) > 1
                         else os.path.basename(os.path.dirname(n["path"])) or os.path.basename(n["root"]))
                n["label"] = f'{n["label"]} · {where}'

    adj = defaultdict(set)
    for a, b in edges:
        adj[a].add(b)
        adj[b].add(a)

    keep = set(nodes)
    if scope and "skill:" + scope in nodes:                      # local graph: within `depth` steps of the skill
        start, seen, q = "skill:" + scope, {"skill:" + scope: 0}, deque(["skill:" + scope])
        while q:
            cur = q.popleft()
            if seen[cur] >= depth:
                continue
            for nb in adj[cur]:
                if nb not in seen:
                    seen[nb] = seen[cur] + 1
                    q.append(nb)
        keep = set(seen)
    elif mode == "skills":                                       # skills and everything one step from them
        skills = {n for n in nodes if n.startswith("skill:")}
        keep = skills | {nb for s in skills for nb in adj[s]}

    color = {}
    for nid in keep:                                             # a page takes the colour of the skill it belongs to
        if nid.startswith("page:"):
            sk = [nodes[nb]["color"] for nb in adj[nid] if nb.startswith("skill:")]
            if len(sk) == 1:
                color[nid] = sk[0]
    out_nodes = []
    for nid in keep:
        n = dict(nodes[nid])
        n.pop("path", None)
        n.pop("root", None)
        n["degree"] = len(adj[nid] & keep)
        if nid in color:
            n["color"] = color[nid]
        out_nodes.append(n)
    out_links = [{"source": a, "target": b} for a, b in edges if a in keep and b in keep]
    return {"nodes": sorted(out_nodes, key=lambda n: n["id"]), "links": sorted(out_links, key=lambda e: (e["source"], e["target"])),
            "scope": scope or "", "mode": mode}

#!/usr/bin/env python3
"""projects.yaml 의 어휘(aliases·keywords·tags·tasks.lexical)를 instances/projects.ttl 로 옮긴다.

사용:
  python3 scripts/projects_to_ttl.py --denotes denotes.yaml [--out PATH] [--dry-run]
  python3 scripts/projects_to_ttl.py --check            # 저장된 TTL 의 denotes 가 저장소 워크플로에서 해석되는지 검사

denotes.yaml 형식:  {프로젝트: {task-id: <워크플로 노드 IRI>}}  (없는 task 는 denotes 없이 두고 procedure 를 scopeNote 로 보존)
경로·실행 설정(anchor, rel, intent_registry, dispatch)은 옮기지 않는다 — YAML 에 남는다.
"""
import argparse
import sys
from pathlib import Path

import yaml

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "src"))
import project_lexicals as pl  # noqa: E402

HEADER = """@prefix uug:  <https://uug.dev/ontology/> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .

# 비공개 인스턴스 — projects.yaml 에서 생성(scripts/projects_to_ttl.py). gitignore.
# 라벨이 어휘다: prefLabel=id, altLabel=별칭(확정), hiddenLabel=키워드(추정). task 는 uug:denotes 로 저장소 워크플로를 가리킨다.
"""


def lit(s):
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"@ko'


def build(projects, denotes):
    out = [HEADER]
    for name, p in projects.items():
        p = p or {}
        has_lex = p.get("aliases") or p.get("keywords") or p.get("tags") or p.get("tasks")
        if not has_lex:
            continue
        lines = [f"<{pl.project_iri(name)}> skos:broader uug:Project ;", f"    skos:prefLabel {lit(name)}"]
        if p.get("aliases"):
            lines.append("    ; skos:altLabel " + ", ".join(lit(a) for a in p["aliases"]))
        if p.get("keywords"):
            lines.append("    ; skos:hiddenLabel " + ", ".join(lit(k) for k in p["keywords"]))
        if p.get("tags"):
            lines.append("    ; uug:tag " + ", ".join(lit(t) for t in p["tags"]))
        out.append("\n".join(lines) + " .\n")
        for t in p.get("tasks") or []:
            lexical = t.get("lexical") or []
            if not lexical:
                continue
            tl = [f"<{pl.task_iri(name, t['id'])}> skos:broader uug:RepositoryTask ;",
                  f"    skos:prefLabel {lit(lexical[0])} ;"]
            if len(lexical) > 1:
                tl.append("    skos:altLabel " + ", ".join(lit(x) for x in lexical[1:]) + " ;")
            tl.append(f"    skos:notation \"{t['id']}\" ;")
            tl.append(f"    uug:inRepository <{pl.project_iri(name)}>")
            iri = (denotes.get(name) or {}).get(t["id"])
            if iri:
                tl.append(f"    ; uug:denotes <{iri}>")
            elif t.get("procedure"):
                note = t["procedure"] + (f" ({t['note']})" if t.get("note") else "")
                tl.append(f"    ; skos:scopeNote {lit(note)}")
            out.append("\n".join(tl) + " .\n")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--denotes", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    projects = yaml.safe_load((SKILL / "projects.yaml").read_text(encoding="utf-8")) or {}
    if a.check:
        errors, warnings = pl.check_denotes(pl.load_lexicals(), projects)
        for w in warnings:
            print("[warn]", w)
        for e in errors:
            print("[error]", e)
        print("denotes 검사:", "실패" if errors else "통과")
        return 1 if errors else 0
    denotes = yaml.safe_load(a.denotes.read_text(encoding="utf-8")) if a.denotes else {}
    text = build(projects, denotes or {})
    target = a.out or pl.ttl_path()
    if a.dry_run:
        print(text)
        return 0
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    print(f"wrote {target} ({len(text.splitlines())} lines)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

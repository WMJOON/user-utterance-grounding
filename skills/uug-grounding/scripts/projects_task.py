#!/usr/bin/env python3
"""instances/projects.ttl 에 repository task 를 추가·조회·검증한다 (TTL 이 어휘의 정본이다).

  python3 scripts/projects_task.py add PROJECT TASK_ID --lexical "표현" [--lexical ...] --denotes IRI [--denotes ...]
  python3 scripts/projects_task.py add-project PROJECT [--alias A ...] [--keyword K ...] [--tag T ...]
  python3 scripts/projects_task.py list [PROJECT]
  python3 scripts/projects_task.py find "워크플로 라벨 일부" PROJECT     # 저장소 워크플로에서 denotes 후보 IRI 찾기

add 는 다른 task 와 겹치는 표현을 경고하고, denotes 가 저장소 워크플로에서 해석되지 않으면 거부한다.
"""
import argparse
import sys
from pathlib import Path

import yaml

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "src"))
import project_lexicals as pl  # noqa: E402


def lit(s):
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"@ko'


def _projects():
    return yaml.safe_load((SKILL / "projects.yaml").read_text(encoding="utf-8")) or {}


def _norm(s):
    return "".join(str(s).split()).lower()


def cmd_add(a):
    lex = pl.load_lexicals()
    if a.project not in lex:
        raise SystemExit(f"프로젝트 어휘가 TTL 에 없음: {a.project} (먼저 projects_to_ttl.py)")
    if any(t["id"] == a.task_id for t in lex[a.project]["tasks"]):
        raise SystemExit(f"이미 있는 task: {a.project}/{a.task_id}")
    repo = pl.repo_path(_projects().get(a.project))
    cache = {}
    for iri in a.denotes:
        d = pl.describe(repo, iri, cache) if repo and Path(repo).is_dir() else None
        if d == pl.UNAVAILABLE:
            raise SystemExit("MSO 리졸버(wf_resolve.py)를 찾지 못함: mso-workflow-design 스킬을 설치하거나 MSO_WF_RESOLVE 를 지정")
        if d is None:
            raise SystemExit(f"denotes 가 {a.project} 워크플로에서 해석되지 않음: {iri}")
    for name, v in lex.items():
        for t in v["tasks"]:
            for w in t["lexical"]:
                for mine in a.lexical:
                    if _norm(w) in _norm(mine) or _norm(mine) in _norm(w):
                        print(f"[warn] 표현 겹침: {mine!r} ~ {w!r} ({name}/{t['id']})", file=sys.stderr)
    block = [f"\n<{pl.task_iri(a.project, a.task_id)}> skos:broader uug:RepositoryTask ;",
             f"    skos:prefLabel {lit(a.lexical[0])} ;"]
    if len(a.lexical) > 1:
        block.append("    skos:altLabel " + ", ".join(lit(x) for x in a.lexical[1:]) + " ;")
    block.append(f'    skos:notation "{a.task_id}" ;')
    block.append(f"    uug:inRepository <{pl.project_iri(a.project)}>")
    for iri in a.denotes:
        block.append(f"    ; uug:denotes <{iri}>")
    block[-1] += " ."
    path = pl.ttl_path()
    path.write_text(path.read_text(encoding="utf-8").rstrip("\n") + "\n" + "\n".join(block) + "\n", encoding="utf-8")
    print(f"added {a.project}/{a.task_id} ({len(a.lexical)} 표현, {len(a.denotes)} denotes)")


def cmd_add_project(a):
    lex = pl.load_lexicals()
    if a.project in lex:
        raise SystemExit(f"이미 있는 프로젝트: {a.project}")
    if a.project not in _projects():
        raise SystemExit(f"projects.yaml 에 경로 설정이 없음: {a.project} (anchor·rel 을 먼저 등록)")
    lines = [f"\n<{pl.project_iri(a.project)}> skos:broader uug:Project ;", f"    skos:prefLabel \"{a.project}\""]
    if a.alias:
        lines.append("    ; skos:altLabel " + ", ".join(lit(x) for x in a.alias))
    if a.keyword:
        lines.append("    ; skos:hiddenLabel " + ", ".join(lit(x) for x in a.keyword))
    if a.tag:
        lines.append("    ; uug:tag " + ", ".join(lit(x) for x in a.tag))
    lines[-1] += " ."
    path = pl.ttl_path()
    path.write_text(path.read_text(encoding="utf-8").rstrip("\n") + "\n" + "\n".join(lines) + "\n", encoding="utf-8")
    print(f"added project {a.project} ({len(a.alias)} 별칭, {len(a.keyword)} 키워드)")


def cmd_list(a):
    for name, v in pl.load_lexicals().items():
        if a.project and name != a.project:
            continue
        for t in v["tasks"]:
            print(f"{name}/{t['id']}: {t['lexical']} -> {len(t['denotes'])} denotes")


def cmd_find(a):
    """워크플로 후보 IRI 검색은 MSO 리졸버(wf_resolve.py find)에 맡긴다."""
    path = pl.resolver_path()
    repo = pl.repo_path(_projects().get(a.project))
    if path is None:
        raise SystemExit("MSO 리졸버(wf_resolve.py)를 찾지 못함")
    import subprocess
    sys.exit(subprocess.run([sys.executable, str(path), "find", "--repo", str(repo), a.text]).returncode)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("add"); p.add_argument("project"); p.add_argument("task_id")
    p.add_argument("--lexical", action="append", required=True); p.add_argument("--denotes", action="append", required=True)
    p.set_defaults(fn=cmd_add)
    p = sub.add_parser("add-project"); p.add_argument("project")
    p.add_argument("--alias", action="append", default=[]); p.add_argument("--keyword", action="append", default=[])
    p.add_argument("--tag", action="append", default=[]); p.set_defaults(fn=cmd_add_project)
    p = sub.add_parser("list"); p.add_argument("project", nargs="?"); p.set_defaults(fn=cmd_list)
    p = sub.add_parser("find"); p.add_argument("text"); p.add_argument("project"); p.set_defaults(fn=cmd_find)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()

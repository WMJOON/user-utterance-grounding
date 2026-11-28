"""프로젝트 어휘(RepositoryLexical·Keyword·task lexical)를 TTL 에서 읽는다.

정본은 instances/projects.ttl (비공개, gitignore). 형식은 SKOS 라벨이다.
  프로젝트   skos:prefLabel = 프로젝트 id, skos:altLabel = 별칭(RepositoryLexical, 확정),
             skos:hiddenLabel = 키워드(Keyword, 추정), uug:tag = 분류 태그
  repository task  skos:prefLabel·altLabel = 작업어(TaskLexical), skos:notation = task id,
             uug:inRepository = 프로젝트, uug:denotes = 그 저장소 MSO 워크플로 ABox 의 노드/워크플로 IRI
경로·실행 설정(anchor, rel, intent_registry, dispatch)은 머신에 따라 달라 YAML(projects.yaml)에 남는다.

UUG 는 '가리키는' 역할만 한다. 절차 설명·하네스·기억은 저장소의 워크플로(wf:instruction)에 있고,
여기서는 denotes 대상을 저장소 ABox 에서 읽어 올 뿐이다(읽기 전용).
"""
from __future__ import annotations

import os
import socket
from pathlib import Path
from urllib.parse import quote

from rdflib import Graph, Namespace, URIRef
from rdflib.namespace import SKOS

UUG = Namespace("https://uug.dev/ontology/")
PROJECT_NS = "https://uug.dev/instance/project/"
TASK_NS = "https://uug.dev/instance/task/"

SKILL_DIR = Path(__file__).resolve().parent.parent


def ttl_path(skill_dir: Path | None = None) -> Path:
    override = os.environ.get("UUG_PROJECTS_TTL")
    if override:
        return Path(override)
    return (skill_dir or SKILL_DIR) / "instances" / "projects.ttl"


def project_iri(name: str) -> URIRef:
    return URIRef(PROJECT_NS + quote(name, safe=""))


def task_iri(project: str, task_id: str) -> URIRef:
    return URIRef(TASK_NS + quote(project, safe="") + "/" + quote(task_id, safe=""))


def _labels(g: Graph, s, p) -> list[str]:
    return sorted({str(o) for o in g.objects(s, p)})


def load_lexicals(path: Path | None = None) -> dict[str, dict]:
    """{프로젝트: {aliases, keywords, tags, tasks:[{id, lexical, denotes}]}}. 파일이 없으면 {}."""
    path = path or ttl_path()
    if not path.is_file():
        return {}
    g = Graph().parse(path, format="turtle")
    out: dict[str, dict] = {}
    for proj in g.subjects(SKOS.broader, UUG.Project):
        pref = g.value(proj, SKOS.prefLabel)
        if pref is None:
            continue
        out[str(pref)] = {
            "aliases": _labels(g, proj, SKOS.altLabel),
            "keywords": _labels(g, proj, SKOS.hiddenLabel),
            "tags": _labels(g, proj, UUG.tag),
            "tasks": [],
            "_iri": str(proj),
        }
    by_iri = {v["_iri"]: k for k, v in out.items()}
    for task in g.subjects(SKOS.broader, UUG.RepositoryTask):
        repo = g.value(task, UUG.inRepository)
        name = by_iri.get(str(repo))
        pref = g.value(task, SKOS.prefLabel)
        if name is None or pref is None:
            continue
        lexical = [str(pref)] + [l for l in _labels(g, task, SKOS.altLabel) if l != str(pref)]
        out[name]["tasks"].append({
            "id": str(g.value(task, SKOS.notation) or task),
            "lexical": lexical,
            "denotes": sorted(str(o) for o in g.objects(task, UUG.denotes)),
            **({"procedure": str(note)} if (note := g.value(task, SKOS.scopeNote)) else {}),
        })
    for v in out.values():
        v["tasks"].sort(key=lambda t: t["id"])
    return out


def overlay(projects: dict, lexicals: dict) -> dict:
    """YAML 프로젝트 dict 위에 TTL 어휘를 덮는다. TTL 에 없는 프로젝트·필드는 YAML 그대로."""
    merged = {k: dict(v or {}) for k, v in (projects or {}).items()}
    for name, lex in lexicals.items():
        entry = merged.setdefault(name, {})
        for field in ("aliases", "keywords", "tags"):
            if lex[field]:
                entry[field] = list(lex[field])
        if lex["tasks"]:
            entry["tasks"] = [dict(t) for t in lex["tasks"]]
    return merged


# ── 저장소 경로 ──────────────────────────────────────────────────────────

def _host() -> str:
    return os.environ.get("UG_HOST") or socket.gethostname().split(".")[0]


def anchors(skill_dir: Path | None = None) -> dict[str, str]:
    """machine.yaml 의 앵커(공통 + 이 머신 섹션). vault 는 .obsidian 마커로 보정."""
    import yaml
    skill_dir = skill_dir or SKILL_DIR
    try:
        m = yaml.safe_load((skill_dir / "machine.yaml").read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        m = {}
    a = dict(m.get("anchors") or {})
    a.update(((m.get("hosts") or {}).get(_host()) or {}).get("anchors") or {})
    a = {k: v for k, v in a.items() if v is not None}
    if not a.get("vault") or not Path(a["vault"]).is_dir():
        for cand in [skill_dir, *skill_dir.parents]:
            if (cand / ".obsidian").is_dir():
                a["vault"] = str(cand)
                break
    return a


def repo_path(entry: dict | None, skill_dir: Path | None = None) -> Path | None:
    entry = entry or {}
    base = anchors(skill_dir).get(entry.get("anchor"))
    if not base:
        return None
    return Path(base) / entry.get("rel", "")


# ── MSO 리졸버 호출 (읽기 전용) ──────────────────────────────────────────
# UUG 는 '라벨 → IRI' 까지만 안다. 그 IRI 가 무엇인지(종류, label, 절차 문구, 소속 워크플로, 흐름 순서 단계)는
# MSO 스킬 팩의 wf_resolve.py 가 답한다. ABox 형식·레이아웃 지식은 MSO 에만 둔다.
# 계약: 모듈이 load_graph(repo), resolve(graph, iri, step=None), brief(resolved, repo) 를 제공한다.
RESOLVER_CANDIDATES = (
    Path.home() / ".claude" / "skills" / "mso-workflow-design" / "scripts" / "wf_resolve.py",
    Path.home() / ".skill-repos" / "mso" / "skills" / "mso-workflow-design" / "scripts" / "wf_resolve.py",
)
_resolver_cache: dict = {}


def resolver_path() -> Path | None:
    env = os.environ.get("MSO_WF_RESOLVE")
    for cand in ([Path(env)] if env else []) + list(RESOLVER_CANDIDATES):
        if cand.is_file():
            return cand
    return None


def mso_resolver():
    """wf_resolve 모듈. MSO 스킬 팩이 없으면 None."""
    path = resolver_path()
    if path is None:
        return None
    key = str(path)
    if key not in _resolver_cache:
        import importlib.util
        spec = importlib.util.spec_from_file_location("mso_wf_resolve", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _resolver_cache[key] = mod
    return _resolver_cache[key]


UNAVAILABLE = "unavailable"


def describe(repo: Path, iri: str, graph_cache: dict | None = None):
    """denotes 대상을 MSO 리졸버로 해석해 주입용 한 줄 요약을 돌려준다.
    None = 저장소 워크플로에 대상이 없음, UNAVAILABLE = MSO 리졸버가 없음."""
    mod = mso_resolver()
    if mod is None:
        return UNAVAILABLE
    cache = graph_cache if graph_cache is not None else {}
    key = str(repo)
    if key not in cache:
        cache[key] = mod.load_graph(repo)
    r = mod.resolve(cache[key], iri)
    return None if r is None else mod.brief(r, key)


def check_denotes(lexicals: dict, projects: dict, skill_dir: Path | None = None) -> tuple[list[str], list[str]]:
    """모든 uug:denotes 가 저장소 워크플로에서 해석되는지 MSO 리졸버로 검사한다. (errors, warnings).

    errors: 경로를 못 풀거나 denotes IRI 가 워크플로에 없음(끊긴 포인터), MSO 리졸버 없음.
    warnings: denotes 가 아직 없는 task(저장소 워크플로에 대응 노드가 없는 경우. scopeNote 의 procedure 로 폴백 중)."""
    errors: list[str] = []
    warnings: list[str] = []
    if mso_resolver() is None and any(v["tasks"] for v in lexicals.values()):
        return [f"MSO 리졸버(wf_resolve.py)를 찾지 못함: {[str(c) for c in RESOLVER_CANDIDATES]} 또는 MSO_WF_RESOLVE"], warnings
    cache: dict = {}
    for name, lex in lexicals.items():
        if not lex["tasks"]:
            continue
        repo = repo_path((projects or {}).get(name), skill_dir)
        if repo is None or not Path(repo).is_dir():
            errors.append(f"{name}: 저장소 경로를 해석할 수 없음(앵커/rel 확인)")
            continue
        for t in lex["tasks"]:
            if not t["denotes"]:
                warnings.append(f"{name}/{t['id']}: uug:denotes 없음(저장소 워크플로에 대응 노드 필요)")
            for iri in t["denotes"]:
                if describe(repo, iri, cache) is None:
                    errors.append(f"{name}/{t['id']}: denotes 대상이 {repo} 워크플로에 없음 → {iri}")
    return errors, warnings

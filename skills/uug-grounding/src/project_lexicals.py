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
from rdflib.namespace import RDF, SKOS

UUG = Namespace("https://uug.dev/ontology/")
WF = Namespace("https://mso.dev/ontology/workflow#")
PROJECT_NS = "https://uug.dev/instance/project/"
TASK_NS = "https://uug.dev/instance/task/"

SKILL_DIR = Path(__file__).resolve().parent.parent
WORKFLOW_GLOBS = ("agent-context/workflow/**/*.abox.ttl",)  # 하위 폴더(evidence/, research/ 등)의 워크플로도 읽는다

# 구분은 클래스 이름이 아니라 존재하는 타입으로 한다(v0.6 Step/Task, v0.7 Execution 모두 받는다).
_KINDS = (
    (WF.Workflow, "workflow"),
    (WF.Task, "execution-task"),
    (WF.Decision, "decision"),
    (WF.Eval, "eval"),
    (WF.Execution, "execution-task"),
    (WF.Event, "event"),
)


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


# ── denotes 대상 읽기 (저장소 워크플로 ABox, 읽기 전용) ──────────────────────

def workflow_graph(repo: Path) -> Graph:
    g = Graph()
    for pattern in WORKFLOW_GLOBS:
        for f in sorted(Path(repo).glob(pattern)):  # ** 는 0개 이상의 디렉토리라 최상위 파일도 잡힌다
            try:
                g.parse(f, format="turtle")
            except Exception:
                continue
    return g


def _flow_order(g: Graph, members: set) -> list:
    """멤버 노드를 흐름 순서로 정렬한다: wf:next, 분기(wf:hasBranch→wf:gotoNode), 엣지(wf:from→wf:to)를 따라 시작점부터 BFS.
    연결이 없거나 닿지 않는 노드는 IRI 순으로 뒤에 붙인다."""
    succ: dict = {m: [] for m in members}
    indeg = {m: 0 for m in members}

    def link(a, b):
        if a in succ and b in succ and b not in succ[a]:
            succ[a].append(b)
            indeg[b] += 1

    for m in members:
        for b in g.objects(m, WF.next):
            link(m, b)
        for br in g.objects(m, WF.hasBranch):
            for b in g.objects(br, WF.gotoNode):
                link(m, b)
    for e in g.subjects(RDF.type, WF.Edge):
        for a in g.objects(e, WF["from"]):
            for b in g.objects(e, WF.to):
                link(a, b)
    # Start/End 같은 터미널이 멤버 밖이어도 엣지로 이어지므로, 멤버 간 연결만 쓰고 시작점은 진입 차수 0 인 노드로 잡는다.
    order, seen = [], set()
    queue = sorted((m for m in members if indeg[m] == 0), key=str)
    while queue:
        n = queue.pop(0)
        if n in seen:
            continue
        seen.add(n)
        order.append(n)
        queue.extend(b for b in sorted(succ[n], key=str) if b not in seen)
    order.extend(sorted((m for m in members if m not in seen), key=str))
    return order


def resolve_denotes(g: Graph, iri: str) -> dict | None:
    """워크플로 ABox 그래프에서 denotes 대상을 찾는다. 없으면 None."""
    node = URIRef(iri)
    if (node, None, None) not in g:
        return None
    kind = "unknown"
    for cls, name in _KINDS:
        if (node, RDF.type, cls) in g:
            kind = name
            break
    label = g.value(node, WF.label)
    instruction = (g.value(node, WF.instruction) or g.value(node, WF.description)
                   or g.value(node, WF.decisionCriteria))  # 판단 노드는 기준 문장을 갖는다
    # 소속 워크플로: v0.6 은 workflow→node(wf:hasNode), v0.7 은 node→workflow(wf:inWorkflow). 둘 다 본다.
    workflow = None
    for wf in list(g.subjects(WF.hasNode, node)) + list(g.objects(node, WF.inWorkflow)):
        workflow = str(g.value(wf, WF.label) or wf)
        break
    steps = []
    if kind == "workflow":
        members = set(g.objects(node, WF.hasNode)) | set(g.subjects(WF.inWorkflow, node))
        for m in _flow_order(g, members):
            if any((m, RDF.type, c) in g for c in (WF.Task, WF.Decision, WF.Eval, WF.Execution)):
                steps.append({"label": str(g.value(m, WF.label) or m),
                              "instruction": str(g.value(m, WF.instruction)) if g.value(m, WF.instruction) else None})
    return {"iri": iri, "kind": kind, "label": str(label) if label else None,
            "instruction": str(instruction) if instruction else None, "workflow": workflow, "steps": steps}


def check_denotes(lexicals: dict, projects: dict, skill_dir: Path | None = None) -> tuple[list[str], list[str]]:
    """모든 uug:denotes 가 저장소 워크플로 ABox 에서 해석되는지 검사한다. (errors, warnings).

    errors: 경로를 못 풀거나 denotes IRI 가 워크플로에 없음(끊긴 포인터). warnings: denotes 가 아직 없는 task
    (저장소 워크플로에 대응 노드가 없는 경우. scopeNote 의 procedure 로 폴백 중)."""
    errors: list[str] = []
    warnings: list[str] = []
    for name, lex in lexicals.items():
        tasks = lex["tasks"]
        if not tasks:
            continue
        repo = repo_path((projects or {}).get(name), skill_dir)
        if repo is None or not Path(repo).is_dir():
            errors.append(f"{name}: 저장소 경로를 해석할 수 없음(앵커/rel 확인)")
            continue
        g = workflow_graph(repo)
        for t in tasks:
            if not t["denotes"]:
                warnings.append(f"{name}/{t['id']}: uug:denotes 없음(저장소 워크플로에 대응 노드 필요)")
            for iri in t["denotes"]:
                if resolve_denotes(g, iri) is None:
                    errors.append(f"{name}/{t['id']}: denotes 대상이 {repo} 워크플로에 없음 → {iri}")
    return errors, warnings

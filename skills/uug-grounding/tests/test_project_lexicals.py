"""프로젝트 어휘 TTL(SKOS 라벨)과 uug:denotes → 저장소 워크플로 노드 해석."""
import importlib.util
import sys
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "src"))
import project_lexicals as pl  # noqa: E402

NODE = "https://mso.dev/ontology/workflow#node/d/s-030"
WFLOW = "https://mso.dev/ontology/workflow#workflow/d"
MISSING = "https://mso.dev/ontology/workflow#node/d/none"


def _write(tmp_path):
    repo = tmp_path / "hub"
    (repo / "agent-context" / "workflow").mkdir(parents=True)
    (repo / "agent-context" / "workflow" / "w.abox.ttl").write_text(f"""
@prefix wf: <https://mso.dev/ontology/workflow#> .
<{WFLOW}> a wf:Workflow ; wf:label "배달 rail" ; wf:hasNode <{NODE}> .
<{NODE}> a wf:Node, wf:Step, wf:Task ; wf:label "Notion 글 업로드" ; wf:instruction "하네스로 등록한다" .
""", encoding="utf-8")
    ttl = tmp_path / "projects.ttl"
    pj, tk = pl.project_iri("hub"), pl.task_iri("hub", "reg")
    tk2, tk3 = pl.task_iri("hub", "broken"), pl.task_iri("hub", "legacy")
    ttl.write_text(f"""
@prefix uug: <https://uug.dev/ontology/> . @prefix skos: <http://www.w3.org/2004/02/skos/core#> .
<{pj}> skos:broader uug:Project ; skos:prefLabel "hub" ; skos:altLabel "콘텐츠 허브"@ko ; skos:hiddenLabel "콘텐츠"@ko ; uug:tag "t" .
<{tk}> skos:broader uug:RepositoryTask ; skos:prefLabel "노션에 올려"@ko ; skos:altLabel "노션 업로드"@ko ;
    skos:notation "reg" ; uug:inRepository <{pj}> ; uug:denotes <{NODE}> .
<{tk2}> skos:broader uug:RepositoryTask ; skos:prefLabel "깨진 작업"@ko ; skos:notation "broken" ;
    uug:inRepository <{pj}> ; uug:denotes <{MISSING}> .
<{tk3}> skos:broader uug:RepositoryTask ; skos:prefLabel "예전 작업"@ko ; skos:notation "legacy" ;
    uug:inRepository <{pj}> ; skos:scopeNote "옛 절차 문구" .
""", encoding="utf-8")
    (tmp_path / "machine.yaml").write_text(f"anchors:\n  t: {tmp_path}\n", encoding="utf-8")
    return ttl, {"hub": {"anchor": "t", "rel": "hub"}}


def test_labels_become_lexicals_and_tasks_keep_denotes(tmp_path):
    ttl, _ = _write(tmp_path)
    lex = pl.load_lexicals(ttl)["hub"]
    assert lex["aliases"] == ["콘텐츠 허브"] and lex["keywords"] == ["콘텐츠"] and lex["tags"] == ["t"]
    reg = next(t for t in lex["tasks"] if t["id"] == "reg")
    assert reg["lexical"] == ["노션에 올려", "노션 업로드"] and reg["denotes"] == [NODE]
    assert next(t for t in lex["tasks"] if t["id"] == "legacy")["procedure"] == "옛 절차 문구"


def test_overlay_replaces_vocabulary_but_keeps_location(tmp_path):
    ttl, projects = _write(tmp_path)
    projects["hub"]["aliases"] = ["옛 별칭"]
    merged = pl.overlay(projects, pl.load_lexicals(ttl))
    assert merged["hub"]["aliases"] == ["콘텐츠 허브"] and merged["hub"]["anchor"] == "t"


def test_resolve_denotes_distinguishes_workflow_task_and_missing(tmp_path):
    _write(tmp_path)
    g = pl.workflow_graph(tmp_path / "hub")
    assert pl.resolve_denotes(g, NODE)["kind"] == "execution-task"
    assert pl.resolve_denotes(g, NODE)["workflow"] == "배달 rail"
    assert pl.resolve_denotes(g, WFLOW)["kind"] == "workflow"
    assert pl.resolve_denotes(g, MISSING) is None


def test_check_flags_broken_pointer_as_error_and_missing_denotes_as_warning(tmp_path):
    ttl, projects = _write(tmp_path)
    errors, warnings = pl.check_denotes(pl.load_lexicals(ttl), projects, tmp_path)
    assert len(errors) == 1 and MISSING in errors[0]
    assert len(warnings) == 1 and "legacy" in warnings[0]


def _contract(tmp_path, monkeypatch, ttl):
    monkeypatch.setenv("UUG_PROJECTS_TTL", str(ttl))
    monkeypatch.setenv("UUG_CONTEXT_REPOSITORY_STATE", str(tmp_path / "env.json"))
    monkeypatch.setenv("UUG_TARGET_RULES_STATE", str(tmp_path / "rules.json"))
    spec = importlib.util.spec_from_file_location("cc", SKILL / "hooks" / "context_contract.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_task_message_comes_from_repository_workflow(tmp_path, monkeypatch):
    ttl, projects = _write(tmp_path)
    cc = _contract(tmp_path, monkeypatch, ttl)
    env = {"repo": "hub", "path": str(tmp_path / "hub")}
    msg = cc.format_task(cc.ground_task("노션에 올려줘", env, projects), env)
    assert "[execution-task] Notion 글 업로드" in msg and "하네스로 등록한다" in msg
    assert "워크플로: 배달 rail" in msg


def test_broken_pointer_tells_agent_to_check_the_workflow(tmp_path, monkeypatch):
    ttl, projects = _write(tmp_path)
    cc = _contract(tmp_path, monkeypatch, ttl)
    env = {"repo": "hub", "path": str(tmp_path / "hub")}
    msg = cc.format_task(cc.ground_task("깨진 작업 해줘", env, projects), env)
    assert "워크플로 노드를 찾지 못함" in msg


def test_without_ttl_yaml_tasks_still_work(tmp_path, monkeypatch):
    cc = _contract(tmp_path, monkeypatch, tmp_path / "none.ttl")
    projects = {"hub": {"tasks": [{"id": "x", "lexical": ["노션에 올려"], "procedure": "complete_content.py"}]}}
    env = {"repo": "hub", "path": str(tmp_path)}
    assert "complete_content.py" in cc.format_task(cc.ground_task("노션에 올려줘", env, projects), env)


def test_v07_node_points_to_its_workflow_with_in_workflow(tmp_path):
    repo = tmp_path / "r"
    (repo / "agent-context" / "workflow").mkdir(parents=True)
    wf, n = "https://example.org/r/workflow/research#workflow", "https://example.org/r/node/q"
    (repo / "agent-context" / "workflow" / "w.abox.ttl").write_text(f"""
@prefix wf: <https://mso.dev/ontology/workflow#> .
<{wf}> a wf:Workflow ; wf:label "리서치" .
<{n}> a wf:Node, wf:Execution, wf:Task ; wf:label "범위 확정" ; wf:instruction "질문을 좁힌다" ; wf:inWorkflow <{wf}> .
""", encoding="utf-8")
    r = pl.resolve_denotes(pl.workflow_graph(repo), n)
    assert r["kind"] == "execution-task" and r["workflow"] == "리서치"


def test_workflow_target_lists_its_steps_in_guidance(tmp_path, monkeypatch):
    ttl, projects = _write(tmp_path)
    repo = tmp_path / "hub"
    n2 = "https://mso.dev/ontology/workflow#node/d/s-040"
    (repo / "agent-context" / "workflow" / "sub").mkdir()
    (repo / "agent-context" / "workflow" / "sub" / "x.abox.ttl").write_text(f"""
@prefix wf: <https://mso.dev/ontology/workflow#> .
<{WFLOW}> wf:hasNode <{n2}> .
<{n2}> a wf:Node, wf:Execution ; wf:label "VIO 요청" ; wf:inWorkflow <{WFLOW}> .
""", encoding="utf-8")  # 하위 폴더의 ABox 도 읽고, Execution 도 단계로 센다
    from rdflib import URIRef
    ttl.write_text(ttl.read_text(encoding="utf-8") + f"""
<{pl.task_iri('hub', 'flow')}> <http://www.w3.org/2004/02/skos/core#broader> <https://uug.dev/ontology/RepositoryTask> ;
    <http://www.w3.org/2004/02/skos/core#prefLabel> "전체 흐름"@ko ; <http://www.w3.org/2004/02/skos/core#notation> "flow" ;
    <https://uug.dev/ontology/inRepository> <{pl.project_iri('hub')}> ;
    <https://uug.dev/ontology/denotes> <{WFLOW}> .
""", encoding="utf-8")
    cc = _contract(tmp_path, monkeypatch, ttl)
    env = {"repo": "hub", "path": str(tmp_path / "hub")}
    msg = cc.format_task(cc.ground_task("전체 흐름 보여줘", env, projects), env)
    assert "[workflow] 배달 rail" in msg and "단계:" in msg and "VIO 요청" in msg and "Notion 글 업로드" in msg


def test_steps_follow_flow_order_not_iri_order(tmp_path):
    repo = tmp_path / "r"
    (repo / "agent-context" / "workflow").mkdir(parents=True)
    wf = "https://example.org/r/workflow/f#workflow"
    a, b, c = (f"https://example.org/r/node/{x}" for x in ("z-first", "m-second", "a-third"))
    (repo / "agent-context" / "workflow" / "w.abox.ttl").write_text(f"""
@prefix wf: <https://mso.dev/ontology/workflow#> .
<{wf}> a wf:Workflow ; wf:label "흐름" .
<{a}> a wf:Node, wf:Task ; wf:label "첫째" ; wf:inWorkflow <{wf}> ; wf:next <{b}> .
<{b}> a wf:Node, wf:Task ; wf:label "둘째" ; wf:inWorkflow <{wf}> .
<{c}> a wf:Node, wf:Task ; wf:label "셋째" ; wf:inWorkflow <{wf}> .
<https://example.org/r/e1> a wf:Edge, wf:Rail ; wf:from <{b}> ; wf:to <{c}> .
""", encoding="utf-8")
    r = pl.resolve_denotes(pl.workflow_graph(repo), wf)
    assert [s["label"] for s in r["steps"]] == ["첫째", "둘째", "셋째"]  # IRI 순서(a-third, m-second, z-first)와 다르다


def test_long_workflow_description_is_truncated_in_guidance(tmp_path, monkeypatch):
    ttl, projects = _write(tmp_path)
    wf_file = tmp_path / "hub" / "agent-context" / "workflow" / "w.abox.ttl"
    wf_file.write_text(wf_file.read_text(encoding="utf-8").replace(
        'wf:label "배달 rail"', 'wf:label "배달 rail" ; wf:description "' + "긴 설명 " * 200 + '"'), encoding="utf-8")
    ttl.write_text(ttl.read_text(encoding="utf-8") + f"""
<{pl.task_iri('hub', 'flow')}> <http://www.w3.org/2004/02/skos/core#broader> <https://uug.dev/ontology/RepositoryTask> ;
    <http://www.w3.org/2004/02/skos/core#prefLabel> "전체 흐름"@ko ; <http://www.w3.org/2004/02/skos/core#notation> "flow" ;
    <https://uug.dev/ontology/inRepository> <{pl.project_iri('hub')}> ; <https://uug.dev/ontology/denotes> <{WFLOW}> .
""", encoding="utf-8")
    cc = _contract(tmp_path, monkeypatch, ttl)
    env = {"repo": "hub", "path": str(tmp_path / "hub")}
    msg = cc.format_task(cc.ground_task("전체 흐름 보여줘", env, projects), env)
    assert "전문은 저장소 워크플로" in msg and len(msg) < 1200


def test_decision_node_without_instruction_falls_back_to_criteria(tmp_path):
    repo = tmp_path / "r"
    (repo / "agent-context" / "workflow").mkdir(parents=True)
    n = "https://example.org/r/node/d"
    (repo / "agent-context" / "workflow" / "w.abox.ttl").write_text(f"""
@prefix wf: <https://mso.dev/ontology/workflow#> .
<{n}> a wf:Node, wf:Decision ; wf:label "게시 전 검증" ; wf:decisionCriteria "주소와 본문이 유효하다" .
""", encoding="utf-8")
    assert pl.resolve_denotes(pl.workflow_graph(repo), n)["instruction"] == "주소와 본문이 유효하다"

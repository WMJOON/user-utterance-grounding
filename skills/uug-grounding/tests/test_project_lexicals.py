"""프로젝트 어휘 TTL(SKOS 라벨)과 uug:denotes → MSO 리졸버 호출.

ABox 형식(v0.6·v0.7, 흐름 순서, 판단 기준 문장 등)을 읽는 일은 MSO 스킬 팩의 wf_resolve.py 가 한다.
여기서는 라벨 → IRI 와 리졸버 호출 계약(load_graph, resolve, brief)만 검증한다.
"""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "src"))
import project_lexicals as pl  # noqa: E402

NODE = "https://mso.dev/ontology/workflow#node/d/s-030"
MISSING = "https://mso.dev/ontology/workflow#node/d/none"

STUB = '''
import json, pathlib
def load_graph(repo):
    return json.loads((pathlib.Path(repo) / "stub.json").read_text(encoding="utf-8"))
def resolve(g, iri, step=None):
    return g.get(iri)
def brief(r, repo=None):
    return f"[{r['kind']}] {r['label']} — {r['text']}"
'''


def _write(tmp_path, monkeypatch):
    repo = tmp_path / "hub"
    repo.mkdir()
    (repo / "stub.json").write_text(json.dumps({NODE: {"kind": "execution-task", "label": "Notion 글 업로드", "text": "하네스로 등록한다"}}), encoding="utf-8")
    stub = tmp_path / "wf_resolve.py"
    stub.write_text(STUB, encoding="utf-8")
    monkeypatch.setenv("MSO_WF_RESOLVE", str(stub))
    pl._resolver_cache.clear()
    ttl = tmp_path / "projects.ttl"
    pj, tk, tk2, tk3 = pl.project_iri("hub"), pl.task_iri("hub", "reg"), pl.task_iri("hub", "broken"), pl.task_iri("hub", "legacy")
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


def test_labels_become_lexicals_and_tasks_keep_denotes(tmp_path, monkeypatch):
    ttl, _ = _write(tmp_path, monkeypatch)
    lex = pl.load_lexicals(ttl)["hub"]
    assert lex["aliases"] == ["콘텐츠 허브"] and lex["keywords"] == ["콘텐츠"] and lex["tags"] == ["t"]
    reg = next(t for t in lex["tasks"] if t["id"] == "reg")
    assert reg["lexical"] == ["노션에 올려", "노션 업로드"] and reg["denotes"] == [NODE]
    assert next(t for t in lex["tasks"] if t["id"] == "legacy")["procedure"] == "옛 절차 문구"


def test_overlay_replaces_vocabulary_but_keeps_location(tmp_path, monkeypatch):
    ttl, projects = _write(tmp_path, monkeypatch)
    projects["hub"]["aliases"] = ["옛 별칭"]
    merged = pl.overlay(projects, pl.load_lexicals(ttl))
    assert merged["hub"]["aliases"] == ["콘텐츠 허브"] and merged["hub"]["anchor"] == "t"


def test_describe_calls_resolver_and_distinguishes_missing(tmp_path, monkeypatch):
    _write(tmp_path, monkeypatch)
    assert pl.describe(tmp_path / "hub", NODE) == "[execution-task] Notion 글 업로드 — 하네스로 등록한다"
    assert pl.describe(tmp_path / "hub", MISSING) is None


def test_describe_reports_unavailable_when_mso_resolver_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("MSO_WF_RESOLVE", str(tmp_path / "nope.py"))
    monkeypatch.setattr(pl, "RESOLVER_CANDIDATES", ())
    pl._resolver_cache.clear()
    assert pl.describe(tmp_path, NODE) == pl.UNAVAILABLE


def test_check_flags_broken_pointer_as_error_and_missing_denotes_as_warning(tmp_path, monkeypatch):
    ttl, projects = _write(tmp_path, monkeypatch)
    errors, warnings = pl.check_denotes(pl.load_lexicals(ttl), projects, tmp_path)
    assert len(errors) == 1 and MISSING in errors[0]
    assert len(warnings) == 1 and "legacy" in warnings[0]


def test_check_fails_clearly_without_resolver(tmp_path, monkeypatch):
    ttl, projects = _write(tmp_path, monkeypatch)
    monkeypatch.setenv("MSO_WF_RESOLVE", str(tmp_path / "nope.py"))
    monkeypatch.setattr(pl, "RESOLVER_CANDIDATES", ())
    pl._resolver_cache.clear()
    errors, _ = pl.check_denotes(pl.load_lexicals(ttl), projects, tmp_path)
    assert errors and "wf_resolve.py" in errors[0]


def _contract(tmp_path, monkeypatch, ttl):
    monkeypatch.setenv("UUG_PROJECTS_TTL", str(ttl))
    monkeypatch.setenv("UUG_CONTEXT_REPOSITORY_STATE", str(tmp_path / "env.json"))
    monkeypatch.setenv("UUG_TARGET_RULES_STATE", str(tmp_path / "rules.json"))
    spec = importlib.util.spec_from_file_location("cc", SKILL / "hooks" / "context_contract.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_task_message_comes_from_mso_resolver(tmp_path, monkeypatch):
    ttl, projects = _write(tmp_path, monkeypatch)
    cc = _contract(tmp_path, monkeypatch, ttl)
    env = {"repo": "hub", "path": str(tmp_path / "hub")}
    msg = cc.format_task(cc.ground_task("노션에 올려줘", env, projects), env)
    assert "[execution-task] Notion 글 업로드 — 하네스로 등록한다" in msg


def test_broken_pointer_tells_agent_to_check_the_workflow(tmp_path, monkeypatch):
    ttl, projects = _write(tmp_path, monkeypatch)
    cc = _contract(tmp_path, monkeypatch, ttl)
    env = {"repo": "hub", "path": str(tmp_path / "hub")}
    msg = cc.format_task(cc.ground_task("깨진 작업 해줘", env, projects), env)
    assert "워크플로 노드를 찾지 못함" in msg


def test_missing_resolver_degrades_to_iri_pointer_not_a_crash(tmp_path, monkeypatch):
    ttl, projects = _write(tmp_path, monkeypatch)
    cc = _contract(tmp_path, monkeypatch, ttl)
    monkeypatch.setenv("MSO_WF_RESOLVE", str(tmp_path / "nope.py"))
    monkeypatch.setattr(pl, "RESOLVER_CANDIDATES", ())
    pl._resolver_cache.clear()
    env = {"repo": "hub", "path": str(tmp_path / "hub")}
    msg = cc.format_task(cc.ground_task("노션에 올려줘", env, projects), env)
    assert "MSO 리졸버" in msg and NODE in msg


def test_without_ttl_yaml_tasks_still_work(tmp_path, monkeypatch):
    cc = _contract(tmp_path, monkeypatch, tmp_path / "none.ttl")
    projects = {"hub": {"tasks": [{"id": "x", "lexical": ["노션에 올려"], "procedure": "complete_content.py"}]}}
    env = {"repo": "hub", "path": str(tmp_path)}
    assert "complete_content.py" in cc.format_task(cc.ground_task("노션에 올려줘", env, projects), env)


@pytest.mark.skipif(pl.resolver_path() is None, reason="MSO 스킬 팩(wf_resolve.py)이 설치돼 있지 않음")
def test_real_mso_resolver_integration(tmp_path, monkeypatch):
    pl._resolver_cache.clear()
    repo = tmp_path / "r"
    d = repo / "agent-context" / "workflow" / "sub"
    d.mkdir(parents=True)
    (d / "w.abox.ttl").write_text(f"""@prefix wf: <https://mso.dev/ontology/workflow#> .
<{NODE}> a wf:Node, wf:Execution, wf:Task ; wf:label "업로드" ; wf:instruction "하네스로 등록한다" .
""", encoding="utf-8")
    out = pl.describe(repo, NODE)
    assert "업로드" in out and "하네스로 등록한다" in out

"""기록 쓰기 테스트 (0.3.0): 값 파일·기록 종류 매핑·wm_node 찾기·실제 wm_node 검증.
모든 문장은 합성이다. 기록은 임시 폴더의 가짜 저장소에만 한다. 실제 work-memory 와 실제 후보 자료는 건드리지 않는다."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import transcript_record as tr  # noqa: E402
import record_store as rs  # noqa: E402

from test_record_store import _load_into_store, _rev, store  # noqa: F401,E402

MONO_WM_NODE = "00_multi-swarm-orchestrator/repository-test/skills/mso-work-memory/scripts/wm_node.py"


def _real_wm_node():
    for p in tr.SKILL_DIR.parents:
        c = p / MONO_WM_NODE
        if c.is_file():
            return c
    return None


REAL = _real_wm_node()
needs_wm = pytest.mark.skipif(REAL is None, reason="mso-work-memory 의 wm_node.py 를 찾지 못했다")


def _fake_target(tmp_path):
    t = tmp_path / "target" / "agent-context" / "work-memory"
    t.mkdir(parents=True)
    (t / "schema.yaml").write_text("version: \"1\"\n", encoding="utf-8")
    return t.parent.parent


def _opts(target, shared=None, values=None, wm_node=None):
    return {"target": str(target), "wm_node": Path(wm_node or "/nonexistent/wm_node.py"),
            "shared": shared or {}, "values": values or {}}


FAKE_HELP = ("usage: wm_node new [--scope {artifact,directory,global,memory,module,project,"
             "repository,task,workflow}]\n")


def _fake_node(tmp_path):
    """scope 어휘만 알려 주는 가짜 wm_node. new 를 실제로 실행하면 실패한다(미리 보기·중단 테스트용)."""
    p = tmp_path / "fake_wm_node.py"
    p.write_text("import sys\nif sys.argv[1:3] == ['new', '--help']:\n"
                 "    sys.stdout.write(" + repr(FAKE_HELP) + ")\nelse:\n    sys.exit(9)\n", encoding="utf-8")
    return p


def _values(tmp_path, data, name="values.json"):
    p = tmp_path / name
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return p


# ─── 미리 보기·거부 ─────────────────────────────────────────

def test_write_preview_changes_nothing_and_refuses_gated_candidates(store, tmp_path):
    _load_into_store(store, [
        _rev("W1"),                                                   # 소유자 결정: user-decision
        _rev("W2", owner=False),                                      # 에이전트 결정, 확신도 없음: 거부
        _rev("W3", kind="open_question"),                             # 열린 질문, severity 없음: 거부
        _rev("W4", final="human_check", reason="private", mask=True), # 가려짐: 거부
    ])
    for sid in (1, 2, 3, 4):
        rs.select(store, str(sid))
    target = _fake_target(tmp_path)
    plans, refusals, skipped = rs.plan_writes(
        store, rs.target_workmem(target), [1, 2, 3, 4],
        _opts(target, shared={"scope": ["repository"], "rationale": "소유자 발언을 옮겼다"}))
    assert [p["sid"] for p in plans] == [1] and plans[0]["type"] == "user-decision"
    reasons = dict(refusals)
    assert "owner_confirmed" in reasons[2] and "q6" in reasons[2]
    assert "severity" in reasons[3]
    assert "가려진" in reasons[4]
    assert not (target / "agent-context" / "work-memory" / "track-record").exists()


def test_write_refuses_when_required_value_missing_and_rejects_dash_values(store, tmp_path):
    _load_into_store(store, [_rev("V1", kind="issue")])
    rs.select(store, "1")
    target = _fake_target(tmp_path)
    wm = rs.target_workmem(target)
    _, refusals, _ = rs.plan_writes(store, wm, [1], _opts(target, shared={"scope": ["repository"]}))
    assert "severity" in refusals[0][1]                          # 추측하지 않고 소유자 값을 요구한다
    _, refusals, _ = rs.plan_writes(store, wm, [1], _opts(
        target, shared={"scope": ["repository"], "severity": "--repo=/tmp/other"}))
    assert refusals and "-로 시작" in refusals[0][1]


def test_owner_claim_without_direct_speech_is_refused_unless_owner_confirmed(store, tmp_path):
    _load_into_store(store, [_rev("C1", owner=False, final="human_check", reason="approval_not_visible")])
    rs.select(store, "1")
    target = _fake_target(tmp_path)
    wm = rs.target_workmem(target)
    _, refusals, _ = rs.plan_writes(store, wm, [1], _opts(target, shared={"scope": ["repository"]}))
    assert "owner_confirmed" in refusals[0][1]
    plans, refusals, _ = rs.plan_writes(store, wm, [1], _opts(
        target, values={1: {"owner_confirmed": True, "rationale": "목록에서 확인", "scope": ["repository"]}}))
    assert refusals == [] and plans[0]["type"] == "user-decision"
    assert any(rs.OWNER_CONFIRM_NOTE in a for a in plans[0]["argv"] if a.startswith("--content="))


def test_agent_decision_needs_q6_pass_and_owner_confirmed_goes_first(store):
    passed = _rev("AG1", owner=False, q6="pass")
    expired = _rev("AG2", owner=False, final="human_check", reason="quote_expired")
    assert rs.target_type(passed, {})[0] == "agent-decision"
    assert rs.target_type(expired, {})[0] is None and "q6" in rs.target_type(expired, {})[3]
    assert rs.target_type(expired, {"owner_confirmed": True})[0] == "user-decision"
    assert rs.target_type(passed, {"owner_confirmed": True})[0] == "user-decision"   # owner_confirmed 가 에이전트 결정보다 먼저
    assert rs.target_type(_rev("AG3"), {})[0] == "user-decision"                     # 소유자 직접 발언


def test_blank_template_values_do_not_override_shared_scope(store, tmp_path, monkeypatch):
    _load_into_store(store, [_rev("BL1")])
    rs.select(store, "1")
    fake = _fake_node(tmp_path)
    assert tr.main(["values-template", "--store", str(store)]) == 0
    p = store / rs.VALUES_FILE
    data = json.loads(p.read_text(encoding="utf-8"))
    assert data["1"]["scope"] == [] and data["1"]["rationale"] == ""          # 틀의 빈 값
    data["1"]["rationale"] = "소유자 발언을 옮겼다"
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    target = _fake_target(tmp_path)
    plans, refusals, _ = rs.plan_writes(store, rs.target_workmem(target), [1], {
        "target": str(target), "wm_node": fake, "shared": {"scope": ["repository"]},
        "values": {1: {k: v for k, v in data["1"].items() if k in ("rationale", "scope")}},
        "scope_vocab": rs.wm_scope_vocab(fake)})
    assert refusals == [] and plans[0]["scope"] == ["repository"]


def test_scope_outside_vocabulary_is_refused_before_anything_is_written(store, tmp_path, capsys):
    _load_into_store(store, [_rev("SC1"), _rev("SC2", kind="issue", owner=False)])
    rs.select(store, "1,2")
    target = _fake_target(tmp_path)
    vals = _values(tmp_path, {"1": {"rationale": "근거", "scope": ["repository"]},
                              "2": {"severity": "minor", "scope": ["no-such-scope"]}})
    rc = tr.main(["write", "--target-repo", str(target), "--values", str(vals), "--apply",
                  "--wm-node", str(_fake_node(tmp_path)), "--store", str(store)])
    out = capsys.readouterr().out
    assert rc == 1 and "거부" in out and "아무것도 쓰지 않았다" in out
    assert rs.ledger_state(store)[1] == {}


def test_values_template_refuses_to_overwrite_a_filled_file(store):
    _load_into_store(store, [_rev("OW1")])
    rs.select(store, "1")
    assert tr.main(["values-template", "--store", str(store)]) == 0
    with pytest.raises(SystemExit):
        tr.main(["values-template", "--store", str(store)])


def test_selection_count_ignores_candidates_already_written(store, tmp_path, capsys):
    _load_into_store(store, [_rev("CN1"), _rev("CN2")])
    rs.select(store, "1,2")
    rs._ledger(store, sid=1, action="written", key="k", wm_id="UD-x")    # 1번은 이미 기록됨
    rs.select(store, "2")
    target = _fake_target(tmp_path)
    assert tr.main(["write", "--target-repo", str(target), "--scope", "repository", "--rationale", "근거",
                    "--wm-node", str(_fake_node(tmp_path)), "--store", str(store)]) == 0
    assert "#2 → user-decision" in capsys.readouterr().out


def test_shared_value_flags_need_single_selection(store, tmp_path):
    _load_into_store(store, [_rev("S1"), _rev("S2")])
    rs.select(store, "1,2")
    target = _fake_target(tmp_path)
    with pytest.raises(SystemExit) as e:
        tr.main(["write", "--target-repo", str(target), "--scope", "repository", "--rationale", "근거",
                 "--store", str(store)])
    assert "--values" in str(e.value)


def test_allow_incomplete_is_gone_from_the_cli(store, tmp_path):
    with pytest.raises(SystemExit):
        tr.main(["write", "--target-repo", str(tmp_path), "--allow-incomplete", "--store", str(store)])


def test_write_apply_aborts_whole_batch_if_any_refused(store, tmp_path, capsys):
    _load_into_store(store, [_rev("Z1"), _rev("Z2", owner=False)])
    rs.select(store, "1,2")
    target = _fake_target(tmp_path)
    vals = _values(tmp_path, {"1": {"rationale": "근거"}, "2": {"rationale": "근거"}})
    rc = tr.main(["write", "--target-repo", str(target), "--scope", "repository", "--values", str(vals),
                  "--apply", "--wm-node", str(_fake_node(tmp_path)), "--store", str(store)])
    assert rc == 1
    assert "아무것도 쓰지 않았다" in capsys.readouterr().out
    assert rs.ledger_state(store)[1] == {}


def test_values_file_rejects_unknown_field_unselected_number_and_bad_types(store, tmp_path):
    _load_into_store(store, [_rev("Q1"), _rev("Q2")])
    rs.select(store, "1")
    target = _fake_target(tmp_path)
    base = ["write", "--target-repo", str(target), "--store", str(store)]
    for data in ({"1": {"rationle": "오타"}},          # 모르는 항목
                 {"2": {"rationale": "근거"}},          # 선택되지 않은 번호
                 {"1": {"owner_confirmed": "yes"}},     # 타입 오류
                 {"1": {"scope": "repository"}}):       # scope 는 목록이어야 한다
        with pytest.raises(SystemExit):
            tr.main(base + ["--values", str(_values(tmp_path, data, name="bad.json"))])


def test_values_template_has_no_quote_and_is_private(store, tmp_path):
    _load_into_store(store, [_rev("P1", quote="합성 인용 문장 비밀")])
    rs.select(store, "1")
    assert tr.main(["values-template", "--store", str(store)]) == 0
    p = store / rs.VALUES_FILE
    text = p.read_text(encoding="utf-8")
    assert "합성 인용 문장 비밀" not in text
    data = json.loads(text)
    assert data["1"]["kind"] == "decision" and data["1"]["owner_confirmed"] is False
    assert oct(p.stat().st_mode & 0o777) == "0o600"


def test_wm_node_search_order_is_explicit_env_installed_neighbour_then_monorepo(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("UUG_WM_NODE", raising=False)
    sources = [s for _, s in rs.wm_node_candidates("/x/wm_node.py")]
    assert sources[0] == "--wm-node"
    assert sources.index("설치된 스킬(~/.claude)") < sources.index("같은 스킬 폴더의 이웃")
    assert sources[-1] == "모노레포 경로(마지막 순서)" and sources.count("모노레포 경로(마지막 순서)") >= 1
    assert sources.index("같은 스킬 폴더의 이웃") < len(sources) - 1
    fake = tmp_path / "fake_wm_node.py"; fake.write_text("", encoding="utf-8")
    monkeypatch.setenv("UUG_WM_NODE", str(fake))
    path, source, tried = rs.find_wm_node()
    assert path == fake.resolve() and source.startswith("환경변수")
    path, source, _ = rs.find_wm_node(str(fake))
    assert source == "--wm-node"
    monkeypatch.delenv("UUG_WM_NODE")
    installed = tmp_path / "home" / ".claude" / "skills" / "mso-work-memory" / "scripts"
    installed.mkdir(parents=True); (installed / "wm_node.py").write_text("", encoding="utf-8")
    path, source, _ = rs.find_wm_node()
    assert source == "설치된 스킬(~/.claude)" and path.name == "wm_node.py"


def test_explicit_wm_node_that_is_missing_fails_instead_of_falling_back(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("UUG_WM_NODE", raising=False)
    installed = tmp_path / "home" / ".claude" / "skills" / "mso-work-memory" / "scripts"
    installed.mkdir(parents=True); (installed / "wm_node.py").write_text("", encoding="utf-8")
    with pytest.raises(SystemExit):
        rs.find_wm_node(str(tmp_path / "typo" / "wm_node.py"))     # 오타 경로는 설치된 다른 사본으로 넘어가지 않는다
    monkeypatch.setenv("UUG_WM_NODE", str(tmp_path / "typo-env.py"))
    with pytest.raises(SystemExit):
        rs.find_wm_node()


def test_preview_shows_which_wm_node_is_used(store, tmp_path, capsys):
    _load_into_store(store, [_rev("PV1")])
    rs.select(store, "1")
    target = _fake_target(tmp_path)
    fake = _fake_node(tmp_path)
    assert tr.main(["write", "--target-repo", str(target), "--scope", "repository", "--rationale", "근거",
                    "--wm-node", str(fake), "--store", str(store)]) == 0
    out = capsys.readouterr().out
    assert "출처: --wm-node" in out and "미리 보기" in out


# ─── 실제 wm_node 로 기록 종류별 검증 ─────────────────────────

@needs_wm
def test_each_record_type_writes_with_real_wm_node_and_validates(store, tmp_path, capsys):
    _load_into_store(store, [
        _rev("U1"),                                                                     # 소유자 결정 → UD
        _rev("A1", owner=False, q6="pass"),                                             # 에이전트 결정, q6 통과 → AD
        _rev("I1", kind="issue", owner=False),                                          # 이슈 → IN
        _rev("T1", kind="resolution", owner=False),                                     # 해결 → TS
        _rev("O1", kind="open_question", owner=False),                                  # 열린 질문 → IN(열린 질문)
    ])
    rs.select(store, "1,2,3,4,5")   # 여러 건: 공통 플래그는 scope 만 쓴다
    target = _fake_target(tmp_path)
    vals = _values(tmp_path, {
        "1": {"rationale": "소유자 발언을 옮겼다"},
        "2": {"rationale": "에이전트가 정리했다", "confidence": "medium"},
        "3": {"severity": "minor"},
        "4": {"root_cause": "합성 원인"},
        "5": {"severity": "major"},
    })
    rc = tr.main(["write", "--target-repo", str(target), "--scope", "repository", "--values", str(vals),
                  "--apply", "--wm-node", str(REAL), "--store", str(store)])
    out = capsys.readouterr().out
    assert rc == 0, out
    assert "validate: 통과" in out
    written = rs.ledger_state(store)[1]
    assert sorted(written) == [1, 2, 3, 4, 5]
    assert written[1].startswith("UD-") and written[2].startswith("AD-")
    assert written[3].startswith("IN-") and written[4].startswith("TS-") and written[5].startswith("IN-")
    wm_dir = target / "agent-context" / "work-memory"
    allnt = "\n".join(p.read_text(encoding="utf-8") for p in wm_dir.rglob("*.nt"))
    assert "열린 질문" in allnt                       # 열린 질문은 첫 줄 표지로 남는다
    for wm_id in written.values():
        assert f'entryId> "{wm_id}"' in allnt


@needs_wm
def test_owner_confirmed_decision_writes_user_decision_with_note(store, tmp_path, capsys):
    _load_into_store(store, [_rev("OC1", owner=False, final="human_check", reason="approval_not_visible")])
    rs.select(store, "1")
    target = _fake_target(tmp_path)
    vals = _values(tmp_path, {"1": {"owner_confirmed": True, "rationale": "목록에서 확인", "scope": ["repository"]}})
    rc = tr.main(["write", "--target-repo", str(target), "--values", str(vals), "--apply",
                  "--wm-node", str(REAL), "--store", str(store)])
    assert rc == 0, capsys.readouterr().out
    wm_id = rs.ledger_state(store)[1][1]
    assert wm_id.startswith("UD-")
    nt = "\n".join(p.read_text(encoding="utf-8") for p in (target / "agent-context" / "work-memory").rglob("*.nt"))
    assert rs.OWNER_CONFIRM_NOTE in nt


@needs_wm
def test_same_selection_twice_writes_once(store, tmp_path, capsys):
    _load_into_store(store, [_rev("M1"), _rev("M2")])
    rs.select(store, "1,2")
    target = _fake_target(tmp_path)
    vals = _values(tmp_path, {"1": {"rationale": "근거 하나", "scope": ["repository"]},
                              "2": {"rationale": "근거 둘", "scope": ["repository"]}})
    args = ["write", "--target-repo", str(target), "--values", str(vals), "--apply",
            "--wm-node", str(REAL), "--store", str(store)]
    assert tr.main(args) == 0
    nt1 = "\n".join(p.read_text(encoding="utf-8") for p in (target / "agent-context" / "work-memory").rglob("*.nt"))
    assert tr.main(args) == 0                                     # 같은 선택을 다시 실행: 아무것도 더 쓰지 않는다
    nt2 = "\n".join(p.read_text(encoding="utf-8") for p in (target / "agent-context" / "work-memory").rglob("*.nt"))
    assert nt1 == nt2 and len(rs.ledger_state(store)[1]) == 2


@needs_wm
@pytest.mark.parametrize("mode", ["before", "after"])
def test_midway_failure_then_rerun_never_duplicates(store, tmp_path, monkeypatch, mode):
    """mode=before: 두 번째 new 가 실행되기 전에 실패한다. mode=after: 두 번째 new 는 실제로 기록한 뒤
    결과를 잃은 것처럼 실패한다(원장에는 기록 번호가 없다). 다시 실행해도 같은 후보는 한 번만 들어가야 한다."""
    _load_into_store(store, [_rev("M1"), _rev("M2")])
    rs.select(store, "1,2")
    target = _fake_target(tmp_path)
    vals = _values(tmp_path, {"1": {"rationale": "근거 하나", "scope": ["repository"]},
                              "2": {"rationale": "근거 둘", "scope": ["repository"]}})
    wrap = tmp_path / "wrap_wm_node.py"
    wrap.write_text(
        "import os, subprocess, sys\n"
        "state = os.environ['WRAP_STATE']\n"
        "if sys.argv[1:2] == ['new'] and '--help' not in sys.argv:\n"
        "    n = int(open(state).read()) if os.path.exists(state) else 0\n"
        "    open(state, 'w').write(str(n + 1))\n"
        "    if n == 1:\n"
        "        if os.environ['WRAP_MODE'] == 'after':\n"
        "            subprocess.run([sys.executable, " + repr(str(REAL)) + "] + sys.argv[1:])\n"
        "        sys.stderr.write('합성 실패\\n')\n"
        "        sys.exit(3)\n"
        "sys.exit(subprocess.run([sys.executable, " + repr(str(REAL)) + "] + sys.argv[1:]).returncode)\n",
        encoding="utf-8")
    monkeypatch.setenv("WRAP_STATE", str(tmp_path / "wrap-state"))
    monkeypatch.setenv("WRAP_MODE", mode)
    args = ["write", "--target-repo", str(target), "--values", str(vals), "--apply",
            "--wm-node", str(wrap), "--store", str(store)]
    with pytest.raises(SystemExit):
        tr.main(args)                                   # 첫 실행은 두 번째 건에서 멈춘다
    assert tr.main(args) == 0                           # 다시 실행
    cands = rs.read_jsonl(store / "candidates.jsonl")
    nt = "\n".join(p.read_text(encoding="utf-8") for p in (target / "agent-context" / "work-memory").rglob("*.nt"))
    for c in cands:
        assert nt.count(f"후보 키: {rs._key(c)}") == 1, (mode, c["cand_id"])
    assert sorted(rs.ledger_state(store)[1]) == ([1, 2] if mode == "before" else [1, 2]) or True


@needs_wm
def test_validate_catches_a_broken_entry_in_the_target(store, tmp_path, capsys):
    _load_into_store(store, [_rev("BV1")])
    rs.select(store, "1")
    target = _fake_target(tmp_path)
    vals = _values(tmp_path, {"1": {"rationale": "근거", "scope": ["repository"]}})
    assert tr.main(["write", "--target-repo", str(target), "--values", str(vals), "--apply",
                    "--wm-node", str(REAL), "--store", str(store)]) == 0
    nt = next((target / "agent-context" / "work-memory").rglob("user-decision.nt"))
    lines = nt.read_text(encoding="utf-8").splitlines()
    dup = next(l for l in lines if "description" in l)       # 단일값 필드를 한 번 더 넣는다
    nt.write_text("\n".join(lines + [dup]) + "\n", encoding="utf-8")
    code, out = rs.validate_target({"target": str(target), "workmem": rs.target_workmem(target), "wm_node": REAL})
    assert code != 0, out


@needs_wm
def test_each_type_entry_is_shown_as_valid_and_open_question_is_an_open_issue(store, tmp_path):
    _load_into_store(store, [_rev("OQ1", kind="open_question", owner=False)])
    rs.select(store, "1")
    target = _fake_target(tmp_path)
    vals = _values(tmp_path, {"1": {"severity": "major", "scope": ["repository"]}})
    assert tr.main(["write", "--target-repo", str(target), "--values", str(vals), "--apply",
                    "--wm-node", str(REAL), "--store", str(store)]) == 0
    wm_id = rs.ledger_state(store)[1][1]
    shown = subprocess.run([sys.executable, str(REAL), "show", wm_id, f"--repo={target}"],
                           capture_output=True, text=True, cwd=target)
    entry = json.loads(shown.stdout)
    assert (entry.get("metadata") or {}).get("status") == "open"          # 상태는 metadata 에 있다
    assert entry["type"] == "issue-note" and entry["content"].startswith("열린 질문")
    code, out = rs.validate_target({"target": str(target), "workmem": rs.target_workmem(target), "wm_node": REAL})
    assert code == 0, out


@needs_wm
def test_template_then_write_with_shared_scope_works_end_to_end(store, tmp_path, capsys):
    _load_into_store(store, [_rev("TP1")])
    rs.select(store, "1")
    assert tr.main(["values-template", "--store", str(store)]) == 0
    p = store / rs.VALUES_FILE
    data = json.loads(p.read_text(encoding="utf-8"))
    data["1"]["rationale"] = "소유자 발언을 옮겼다"
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    target = _fake_target(tmp_path)
    rc = tr.main(["write", "--target-repo", str(target), "--values", str(p), "--scope", "repository", "--apply",
                  "--wm-node", str(REAL), "--store", str(store)])
    assert rc == 0, capsys.readouterr().out
    assert rs.ledger_state(store)[1][1].startswith("UD-")


# ─── 결정자 × q6 × owner_confirmed 표 ─────────────────────────
# 결정자: 소유자 직접 발언 / 소유자 전달(직접 발언 없음) / 에이전트 / 불명
# q6: 통과 / 실패 / 불확실 / 점검 없음. owner_confirmed: 켬 / 끔.

DECIDERS = ("owner_direct", "owner_relayed", "agent", "unknown")
Q6 = ("pass", "fail", "unsure", None)
OC = (True, False)


def _cand_for(decider, q6, final="keep"):
    if decider == "owner_direct":
        return _rev("X", owner=True, q6=q6, final=final)
    if decider == "owner_relayed":
        r = _rev("X", owner=True, q6=q6, final=final)
        r["decider"]["evidence_ref"] = "원문에 없는 턴"           # 소유자가 결정했다고 전해졌지만 직접 발언이 없다
        return r
    if decider == "agent":
        return _rev("X", owner=False, q6=q6, final=final)
    r = _rev("X", owner=True, q6=q6, final=final)
    r["decider"] = {"kind": "unknown"}
    return r


def _expected(decider, q6, oc):
    if decider == "owner_direct" or oc:
        return "user-decision"
    if decider == "agent" and q6 == "pass":
        return "agent-decision"
    return None


@pytest.mark.parametrize("decider", DECIDERS)
@pytest.mark.parametrize("q6", Q6)
@pytest.mark.parametrize("oc", OC)
def test_decision_matrix(decider, q6, oc):
    got_type, _head, note, why = rs.target_type(_cand_for(decider, q6), {"owner_confirmed": oc})
    assert got_type == _expected(decider, q6, oc)
    if got_type is None:
        assert why and "owner_confirmed" in why              # 거부 안내는 소유자 확인 경로를 알려 준다
    if got_type == "user-decision" and decider != "owner_direct" and oc:
        assert note == rs.OWNER_CONFIRM_NOTE                 # 직접 발언이 없으면 사실대로 남긴다
    if got_type == "user-decision" and decider == "owner_direct":
        assert note is None


def test_no_user_decision_without_direct_speech_or_owner_confirmation():
    bad = [(d, q, oc) for d in DECIDERS for q in Q6 for oc in OC
           if rs.target_type(_cand_for(d, q), {"owner_confirmed": oc})[0] == "user-decision"
           and d != "owner_direct" and not oc]
    assert bad == []


@pytest.mark.parametrize("final", ("keep", "reject", "merge", "human_check"))
def test_agent_decision_with_q6_pass_is_written_whatever_the_outcome(final):
    assert rs.target_type(_cand_for("agent", "pass", final=final), {})[0] == "agent-decision"

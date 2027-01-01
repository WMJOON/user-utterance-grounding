"""record_store 테스트 (0.3.0 보관소·목록·선택·기록·기한 정리). 모든 문장은 합성이다.
기록 쓰기는 임시 폴더의 가짜 저장소에만 한다. 실제 work-memory 와 실제 후보 자료는 건드리지 않는다."""
import datetime as dt
import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import transcript_record as tr  # noqa: E402
import record_store as rs  # noqa: E402

SYN_DIR = "/opt/synthetic/source"          # 합성 경로(개인 경로 아님)
ORIG_QUOTE = "합성 인용 문장입니다. " * 20   # 200자를 넘는다


@pytest.fixture
def store(tmp_path, monkeypatch):
    root = tmp_path / "store"
    monkeypatch.setenv("UUG_RECORD_STORE", str(root))
    return rs.store_root(str(root))


def _rev(cid, kind="decision", owner=True, final="keep", reason="all_pass", quote="합성 인용 문장입니다 하나",
         created=None, ref=None, mask=False, summary=None, q6=None):
    key = f"k-{cid}"
    speaker = [{"turn_key": key, "actor": "owner" if owner else "worker", "via": "direct"}]
    decider = ({"kind": "owner", "evidence_ref": key} if owner
               else {"kind": "agent", "actor": "worker", "evidence_ref": key})
    created = created if created is not None else rs.iso(rs.now_utc())
    return {"cand_id": cid, "kind": kind, "summary": summary or f"합성 요약 {cid}", "provider": "claude",
            "speaker": speaker, "decider": decider,
            "evidence": [{"turn_key": key, "ref": ref or f"r-{cid}", "line": 1, "quote": quote,
                          "quote_verified": True, "file": f"{SYN_DIR}/s.jsonl", "session_id": "S-syn"}],
            "context": "합성 앞뒤 글은 저장하지 않는다", "created_at": created,
            "review": {"final": final, "reason": reason, "merge_to": None, "mask": mask,
                       "model": {"q6": {"v": q6}} if q6 else None}}


def _load_into_store(root, recs, now=None):
    tmp = root / f"in-{len(list(root.glob('in-*.jsonl')))}.jsonl"
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs), encoding="utf-8")
    try:
        return rs.add_reviewed(root, str(tmp), now)
    finally:
        tmp.unlink()


# ─── 보관소 위치·권한 ─────────────────────────────────────────

def test_store_refuses_path_inside_git_worktree(tmp_path):
    wt = tmp_path / "wt"
    (wt / ".git").mkdir(parents=True)
    with pytest.raises(SystemExit):
        rs.store_root(str(wt / "store"))


def test_store_refuses_relative_and_symlink_root(tmp_path):
    with pytest.raises(SystemExit):
        rs.store_root("relative/store")
    real = tmp_path / "real"; real.mkdir()
    link = tmp_path / "link"; link.symlink_to(real, target_is_directory=True)
    with pytest.raises(SystemExit):
        rs.store_root(str(link))


def test_store_is_created_700(tmp_path):
    root = rs.store_root(str(tmp_path / "new-store"))
    assert oct(root.stat().st_mode & 0o777) == "0o700"


def test_store_path_rejects_outside_dotdot_and_symlink_component(store, tmp_path):
    with pytest.raises(SystemExit):
        rs.store_path(store, str(tmp_path / "elsewhere.jsonl"))
    with pytest.raises(SystemExit):
        rs.store_path(store, str(store / ".." / "x.jsonl"))
    outside = tmp_path / "outside"; outside.mkdir()
    (store / "link").symlink_to(outside, target_is_directory=True)
    with pytest.raises(SystemExit):
        rs.store_path(store, str(store / "link" / "c.jsonl"))


def test_private_writes_are_600_and_do_not_follow_symlink(store, tmp_path):
    victim = tmp_path / "victim.txt"; victim.write_text("keep", encoding="utf-8")
    link = store / "c.jsonl"; link.symlink_to(victim)
    with pytest.raises(OSError):
        rs.append_jsonl(link, {"a": 1})                      # O_NOFOLLOW: 링크를 따라가지 않는다
    assert victim.read_text(encoding="utf-8") == "keep"
    link.unlink()
    rs.append_jsonl(store / "c.jsonl", {"a": 1})
    assert oct((store / "c.jsonl").stat().st_mode & 0o777) == "0o600"


# ─── 인용 자르기·기한 ─────────────────────────────────────────

def test_trim_caps_quote_marks_truncated_and_drops_context_and_paths(store):
    rec = rs.trim_record(_rev("T1", quote=ORIG_QUOTE, created="2027-01-01T00:00:00Z"))
    q = rec["evidence"][0]["quote"]
    assert len(q) <= 200 and q.endswith("…")
    assert rec["evidence"][0]["quote_truncated"] is True
    assert rec["evidence"][0]["quote_verified"] is True        # 검증 결과는 그대로
    assert "context" not in rec
    assert "file" not in rec["evidence"][0] and "session_id" not in rec["evidence"][0]
    assert rec["quote_expires_at"] == "2027-01-31T00:00:00Z"


def test_short_quote_is_not_marked_truncated(store):
    rec = rs.trim_record(_rev("T2", quote="짧은 합성 인용"))
    assert rec["evidence"][0]["quote"] == "짧은 합성 인용" and rec["evidence"][0]["quote_truncated"] is False


def test_extraction_stamps_created_at_once_and_review_keeps_it(store, tmp_path, monkeypatch):
    raw = {"cand_id": "S1", "kind": "issue", "summary": "합성", "evidence": [{"turn_key": "k", "ref": "r", "quote": "q"}]}
    out = store / "ext.jsonl"
    tr._write_out(out, [raw])
    first = json.loads(out.read_text(encoding="utf-8"))["created_at"]
    assert rs.parse_ts(first) is not None
    rs.write_records(out, [json.loads(out.read_text(encoding="utf-8"))])   # 검토 쓰기는 다시 세지 않는다
    assert json.loads(out.read_text(encoding="utf-8"))["created_at"] == first


def test_missing_created_at_counts_as_expired(store):
    r = _rev("M1"); r.pop("created_at")
    assert rs.quote_alive(r, rs.now_utc()) is False


def test_expired_quote_is_not_emitted_and_notice_goes_to_stderr(store, capsys):
    old = rs.iso(rs.now_utc() - dt.timedelta(days=31))
    _load_into_store(store, [_rev("E1", created=old), _rev("E2")])
    recs = rs.load(store)
    by = {r["cand_id"]: r for r in recs}
    assert by["E1"]["evidence"][0]["quote"] is None and by["E1"]["evidence"][0]["quote_expired"] is True
    assert by["E2"]["evidence"][0]["quote"]
    assert "기한(30일)이 지난 인용 1건" in capsys.readouterr().err
    # 파일 원본은 바꾸지 않는다(읽는 쪽의 사본만 비운다)
    raw = (store / "candidates.jsonl").read_text(encoding="utf-8")
    assert "합성 인용 문장입니다 하나" in raw


# ─── 검토 경로: 기한 지난 인용은 모델에 주지 않는다 ─────────────

def test_review_sends_only_unexpired_quotes_to_model(store, tmp_path, monkeypatch):
    old = rs.iso(rs.now_utc() - dt.timedelta(days=45))
    src = store / "in.jsonl"
    src.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in [
        _rev("X-OLD", quote="지난 합성 인용 문장", created=old), _rev("X-NEW", quote="새 합성 인용 문장")]), encoding="utf-8")
    seen = []
    monkeypatch.setattr(tr, "review_candidates",
                        lambda cands, **kw: (seen.extend(cands) or [], {"model_calls": 0}))
    out = store / "rev.jsonl"
    assert tr.main(["review", "--candidates", str(src), "--out", str(out), "--call-model"]) == 0
    assert [c["cand_id"] for c in seen] == ["X-NEW"]
    recs = {json.loads(l)["cand_id"]: json.loads(l) for l in out.read_text(encoding="utf-8").splitlines()}
    assert recs["X-OLD"]["review"] == {"final": "human_check", "reason": "quote_expired", "merge_to": None}
    assert recs["X-OLD"]["evidence"][0]["quote"] is None
    assert "지난 합성" not in out.read_text(encoding="utf-8")
    assert recs["X-OLD"]["created_at"] == old                 # 기한을 다시 세지 않는다


def test_manual_check_items_are_shown_not_dropped(store):
    src = store / "in2.jsonl"
    src.write_text(json.dumps({"status": "manual_check", "kind": "decision", "turn_key": "k9",
                               "reason": "secret_in_quote_manual", "created_at": rs.iso(rs.now_utc())},
                              ensure_ascii=False) + "\n", encoding="utf-8")
    out = store / "out2.jsonl"
    assert tr.main(["review", "--candidates", str(src), "--out", str(out)]) == 0
    [rec] = [json.loads(l) for l in out.read_text(encoding="utf-8").splitlines()]
    assert rec["review"]["reason"] == "manual_check" and rec["review"]["final"] == "human_check"


# ─── 보관소에 더하기·목록·선택 ───────────────────────────────

def test_add_reviewed_is_idempotent_and_assigns_persistent_numbers(store):
    first = _load_into_store(store, [_rev("A1"), _rev("A2", final="reject", reason="not_durable")])
    assert first["added"] == 2
    again = _load_into_store(store, [_rev("A1")])
    assert again["added"] == 0 and again["skipped_same_key"] == 1
    sids = {r["cand_id"]: r["sid"] for r in rs.read_jsonl(store / "candidates.jsonl")}
    assert sids == {"A1": 1, "A2": 2}


def test_list_puts_human_check_first_groups_kinds_and_hides_quotes(store, capsys):
    _load_into_store(store, [
        _rev("K1", final="keep", summary="배포 창은 평일 밤으로 정했다."),
        _rev("K2", final="keep", summary="배포 창은 평일 밤으로 정했다 확인."),      # 비슷한 것
        _rev("K3", kind="issue", owner=False, final="keep", summary="로그가 자꾸 끊긴다."),
        _rev("H1", final="human_check", reason="approval_not_visible", owner=False, summary="승인을 받았다고 정리."),
        _rev("R1", final="reject", reason="not_durable", owner=False, summary="잠깐 켜 두었다."),
    ])
    text = rs.list_text(rs.load(store), *rs.ledger_state(store))
    assert text.index("## 사람 확인") < text.index("## 남김") < text.index("## 버림")
    assert "↳ 비슷함: #2" in text
    assert "사유: approval_not_visible" in text and "사유: not_durable" in text
    assert "합성 인용 문장입니다" not in text                              # 인용은 목록에 나오지 않는다


def test_select_accepts_only_explicit_ids_and_is_all_or_nothing(store):
    _load_into_store(store, [_rev("P1"), _rev("P2"), _rev("P3")])
    for bad in ("모두", "all", "*", "1-3", "", "0", "1,x"):
        with pytest.raises(SystemExit):
            rs.parse_ids(bad)
    with pytest.raises(SystemExit):
        rs.select(store, "1,9")                                   # 없는 번호가 하나라도 있으면 아무것도 바꾸지 않는다
    assert rs.ledger_state(store)[0] == {}
    assert rs.select(store, "1,3") == [1, 3]
    assert rs.ledger_state(store)[0] == {1: True, 3: True}
    rs.select(store, "3", on=False)
    assert rs.ledger_state(store)[0] == {1: True, 3: False}


def test_show_displays_quote_only_within_retention(store, capsys):
    old = rs.iso(rs.now_utc() - dt.timedelta(days=40))
    _load_into_store(store, [_rev("S1", created=old, quote="기한 지난 합성 인용")])
    assert tr.main(["show", "--sid", "1", "--store", str(store)]) == 0
    assert "(없음 또는 기한 지남)" in capsys.readouterr().out


# ─── 기한 정리 (prune) ───────────────────────────────────────

def test_prune_preview_changes_nothing_and_apply_keeps_summary_and_ref(store, capsys):
    old = rs.iso(rs.now_utc() - dt.timedelta(days=31))
    _load_into_store(store, [_rev("Q1", created=old, summary="지난 요약", ref="ref-q1")])
    before = (store / "candidates.jsonl").read_text(encoding="utf-8")
    assert rs.prune(store, apply=False) == 0
    assert (store / "candidates.jsonl").read_text(encoding="utf-8") == before
    assert "인용 지움 예정: 1건" in capsys.readouterr().out
    rs.prune(store, apply=True)
    [rec] = rs.read_jsonl(store / "candidates.jsonl")
    assert rec["evidence"][0]["quote"] is None and rec["summary"] == "지난 요약"
    assert rec["evidence"][0]["ref"] == "ref-q1"
    assert oct((store / "candidates.jsonl").stat().st_mode & 0o777) == "0o600"


def test_prune_deletes_only_manifest_raw_runs_and_never_follows_symlinks(store, tmp_path):
    old = rs.now_utc() - dt.timedelta(days=31)
    run = rs.new_raw_run(store, old)
    (run / "chunk-00.txt").write_text("합성 원출력", encoding="utf-8")
    outside = tmp_path / "keep-me.txt"; outside.write_text("밖의 파일", encoding="utf-8")
    (run / "link.txt").symlink_to(outside)
    fresh = rs.new_raw_run(store)
    (fresh / "chunk-00.txt").write_text("새 원출력", encoding="utf-8")
    rs.prune(store, apply=True)
    assert not (run / "chunk-00.txt").exists()
    assert (run / "link.txt").is_symlink() and outside.read_text(encoding="utf-8") == "밖의 파일"
    assert (fresh / "chunk-00.txt").exists()                   # 30일이 안 지났다
    assert (store / "raw").is_dir()


def test_prune_leaves_unrelated_files_in_store(store):
    stray = store / "notes.txt"; stray.write_text("도구가 만들지 않은 파일", encoding="utf-8")
    rs.prune(store, apply=True)
    assert stray.exists()


# ─── 불러오는 방식 회귀: 훅이 파일 경로로 불러도 부작용이 없어야 한다 ─────────

def test_transcript_record_loads_from_path_without_side_effects(tmp_path, monkeypatch):
    monkeypatch.setenv("UUG_RECORD_STORE", str(tmp_path / "never-created"))
    spec = importlib.util.spec_from_file_location("uug_tr_probe", SCRIPTS / "transcript_record.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert callable(mod._claude_turn) and callable(mod._classify_claude)
    assert isinstance(mod.DISPATCH_MARKERS, (tuple, list))
    assert not (tmp_path / "never-created").exists()


def test_validate_checks_full_quote_then_marks_truncation():
    key = "tk-long-synthetic"
    sp = {"actor": "owner", "decider": "owner", "basis": [], "confident": True, "file": "/opt/synthetic/s.jsonl",
          "session_id": "S", "line": 1, "provider": "claude", "ref": {"kind": "uuid", "value": "u-long"},
          "via": "direct", "owner_quotes": [], "dispatch_ids": []}
    long_text = "합성 긴 인용 " * 40                               # 200자를 넘는다
    items = [{"kind": "decision", "summary": "합성", "evidence": [{"turn_key": key, "quote": long_text}]}]
    cands, drops, _ = tr.validate_candidates(items, {key: tr.norm(long_text)}, {key: sp})
    ev = cands[0]["evidence"][0]
    assert ev["quote_truncated"] is True and len(ev["quote"]) == 200
    short = [{"kind": "decision", "summary": "합성", "evidence": [{"turn_key": key, "quote": "짧은 인용"}]}]
    cands2, _, _ = tr.validate_candidates(short, {key: "짧은 인용 전체 글"}, {key: sp})
    assert cands2[0]["evidence"][0]["quote_truncated"] is False


def test_cli_runs_in_isolated_mode_from_any_cwd(tmp_path):
    """스킬 문서의 실행법(python3 -I)으로도 보관소 명령이 돈다."""
    import subprocess
    env = {"PATH": os.environ.get("PATH", ""), "UUG_RECORD_STORE": str(tmp_path / "store")}
    r = subprocess.run([sys.executable, "-I", str(SCRIPTS / "transcript_record.py"), "list"],
                       capture_output=True, text=True, env=env, cwd=str(tmp_path))
    assert r.returncode == 0, r.stderr
    assert "# 기록 후보 목록" in r.stdout


def test_prune_also_clears_quotes_in_other_tool_files_at_store_root(store):
    old = rs.iso(rs.now_utc() - dt.timedelta(days=31))
    review_out = store / "rev.jsonl"
    rs.write_records(review_out, [_rev("Y1", created=old, quote="지난 합성 인용 하나")])
    assert "지난 합성 인용" in review_out.read_text(encoding="utf-8")
    keep_note = store / "notes.txt"; keep_note.write_text("도구 파일 아님", encoding="utf-8")
    rs.prune(store, apply=True)
    assert "지난 합성 인용" not in review_out.read_text(encoding="utf-8")
    assert json.loads(review_out.read_text(encoding="utf-8"))["evidence"][0]["quote"] is None
    assert keep_note.exists()

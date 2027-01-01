"""경로·줄 나눔·기한 정리 회귀 테스트 (0.3.0). 모든 문장은 합성이다.
- 인용 파일은 보관소 맨 위의 *.jsonl 만 받는다(하위 폴더·다른 확장자 거부).
- JSONL 은 "\\n" 으로만 나눈다. U+2028·U+2029·U+0085 가 인용에 있어도 한 행이다.
- prune 은 인용 파일 전부와 끊긴 쓰기가 남긴 .tmp 를 본다."""
import datetime as dt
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

OLD = rs.iso(rs.now_utc() - dt.timedelta(days=40))
LS = "합성\u2028줄\u2029나눔\x85끝 인용 문장"       # 줄 나눔으로 읽힐 수 있는 세 글자
SEPS = (b"\xe2\x80\xa8", b"\xe2\x80\xa9", b"\xc2\x85")


# ─── 받는 경로를 좁힌다 ─────────────────────────────────────

@pytest.mark.parametrize("rel", ["sub/x.jsonl", "raw/x.jsonl", "x.txt", "x.json", "ledger.jsonl", "manifest.jsonl"])
def test_record_file_path_refuses_subfolders_other_names_and_bookkeeping(store, rel):
    with pytest.raises(SystemExit):
        rs.record_file_path(store, str(store / rel))


def test_record_file_path_accepts_top_level_jsonl(store):
    assert rs.record_file_path(store, str(store / "ok.jsonl")) == store / "ok.jsonl"


def test_cli_review_and_store_add_refuse_subfolder_and_txt(store, tmp_path):
    sub = store / "out"; sub.mkdir()
    src = store / "in.jsonl"; src.write_text("", encoding="utf-8")
    txt = store / "c.txt"; txt.write_text("", encoding="utf-8")
    with pytest.raises(SystemExit):
        tr.main(["review", "--candidates", str(src), "--out", str(sub / "rev.jsonl")])
    with pytest.raises(SystemExit):
        tr.main(["review", "--candidates", str(txt), "--out", str(store / "rev.jsonl")])
    with pytest.raises(SystemExit):
        tr.main(["store-add", "--reviewed", str(sub / "rev.jsonl")])


def test_cli_extract_segment_refuses_subfolder_candidates(store, tmp_path):
    seg = tmp_path / "seg.json"; seg.write_text("[]", encoding="utf-8")
    with pytest.raises(SystemExit):
        tr.main(["extract-segment", "--segment", str(seg), "--candidates", str(store / "out" / "c.jsonl")])


def test_cli_extract_refuses_subfolder_candidates(store, tmp_path):
    cursor = tmp_path / "cursor.json"
    with pytest.raises(SystemExit):
        tr.main(["extract", "--transcript", str(tmp_path), "--cursor", str(cursor),
                 "--candidates", str(store / "out" / "c.jsonl")])


# ─── JSONL 은 "\n" 으로만 나눈다 ───────────────────────────────

def test_quote_with_line_separators_stays_one_record_and_is_escaped_on_disk(store):
    _load_into_store(store, [_rev("LS1", quote=LS)])
    raw = (store / "candidates.jsonl").read_bytes()
    assert raw.count(b"\n") == 1
    assert not any(s in raw for s in SEPS)
    [r] = rs.load(store)
    assert r["evidence"][0]["quote"] == LS
    assert [x["cand_id"] for x in rs.read_jsonl(store / "candidates.jsonl")] == ["LS1"]


def test_review_reads_unescaped_line_separators_in_input(store, tmp_path):
    src = store / "in.jsonl"
    src.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n"
                           for r in [_rev("IN1", quote=LS), _rev("IN2", quote="보통 합성 인용 문장")]),
                   encoding="utf-8")
    assert any(s.decode("utf-8") in src.read_text(encoding="utf-8") for s in SEPS)   # 입력에는 그대로 있다
    assert tr.main(["review", "--candidates", str(src), "--out", str(store / "rev.jsonl")]) == 0
    assert sorted(r["cand_id"] for r in rs.read_jsonl(store / "rev.jsonl")) == ["IN1", "IN2"]


def test_review_report_reads_unescaped_line_separators(store, tmp_path):
    # 입력은 이스케이프 없이 그대로 적는다(write_records 는 이스케이프하므로 입력으로 쓰면 안 된다)
    (store / "rev.jsonl").write_text(json.dumps(_rev("RP1", quote=LS), ensure_ascii=False) + "\n", encoding="utf-8")
    assert any(b in (store / "rev.jsonl").read_bytes() for b in SEPS)
    rep = tmp_path / "report.md"
    assert tr.main(["review-report", "--reviewed", str(store / "rev.jsonl"), "--out", str(rep)]) == 0
    assert "후보 수: 1" in rep.read_text(encoding="utf-8")


def test_review_report_runs_in_isolated_mode(store, tmp_path):
    (store / "rev.jsonl").write_text(json.dumps(_rev("RP2"), ensure_ascii=False) + "\n", encoding="utf-8")
    rep = tmp_path / "report-isolated.md"
    r = subprocess.run([sys.executable, "-I", str(Path(tr.__file__)), "review-report",
                        "--reviewed", str(store / "rev.jsonl"), "--out", str(rep)],
                       capture_output=True, text=True, cwd=tmp_path, env={"PATH": os.environ.get("PATH", "")})
    assert r.returncode == 0, r.stderr
    assert "후보 수: 1" in rep.read_text(encoding="utf-8")


def test_list_and_store_add_count_lines_by_newline_only(store, capsys):
    src = store / "in.jsonl"
    src.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n"
                           for r in [_rev("L1", quote=LS), _rev("L2")]), encoding="utf-8")
    assert tr.main(["store-add", "--reviewed", str(src)]) == 0
    assert "added" in capsys.readouterr().out
    assert tr.main(["list", "--store", str(store)]) == 0
    text = capsys.readouterr().out
    assert "#1 " in text and "#2 " in text


# ─── 합침 줄은 대상 번호를 보인다 ────────────────────────────────

def test_merge_line_shows_target_number_or_says_not_in_list(store):
    a = _rev("MA")
    b = _rev("MB", final="merge", reason="duplicate"); b["review"]["merge_to"] = "MA"
    c = _rev("MC", final="merge", reason="duplicate"); c["review"]["merge_to"] = "ZZ-없음"
    _load_into_store(store, [a, b, c])
    text = rs.list_text(rs.load(store), *rs.ledger_state(store))
    assert "- #2 → #1 [decision · 결정자: 소유자(직접)]" in text
    assert "- #3 → (목록에 없음: ZZ-없음) [decision · 결정자: 소유자(직접)]" in text
    assert "→ MA" not in text


def test_merge_target_added_in_an_earlier_batch_is_still_numbered(store):
    _load_into_store(store, [_rev("SEQ-A")])                                  # 1번
    b = _rev("SEQ-B", final="merge", reason="duplicate"); b["review"]["merge_to"] = "SEQ-A"
    _load_into_store(store, [_rev("SEQ-A"), b])                               # SEQ-A 는 같은 키로 건너뛴다
    text = rs.list_text(rs.load(store), *rs.ledger_state(store))
    assert "- #2 → #1 [decision · 결정자: 소유자(직접)]" in text and "목록에 없음" not in text


# ─── 기한 정리가 인용 파일 전부와 .tmp 를 본다 ────────────────────

def test_prune_clears_quotes_in_every_top_level_record_file(store):
    rs.write_records(store / "review-a.jsonl", [_rev("P-A", created=OLD, quote="지난 합성 인용 A")])
    rs.write_records(store / "extract-b.jsonl", [_rev("P-B", created=OLD, quote="지난 합성 인용 B")])
    _load_into_store(store, [_rev("P-C", created=OLD, quote="지난 합성 인용 C")])
    assert rs.prune(store, apply=True) == 0
    for f in ("review-a.jsonl", "extract-b.jsonl", "candidates.jsonl"):
        text = (store / f).read_text(encoding="utf-8")
        assert "지난 합성 인용" not in text, f
        assert "합성 요약" in text, f                     # 요약은 남는다


def test_prune_clears_quote_of_a_candidate_written_by_the_cli_path(store, tmp_path):
    # review 가 쓴 파일(review --out)도 인용 파일이다. 기한이 지나면 같은 방식으로 지운다.
    rs.write_records(store / "rev.jsonl", [_rev("CL-1", created=OLD, quote="지난 합성 인용 CLI")])
    rs.prune(store, apply=True)
    assert "지난 합성 인용 CLI" not in (store / "rev.jsonl").read_text(encoding="utf-8")


def test_prune_removes_tmp_left_by_interrupted_replace_and_preview_keeps_it(store):
    rs.write_records(store / "rev.jsonl", [_rev("T-1", created=OLD)])
    leftover = store / "rev.jsonl.0a1b2c3d.tmp"
    leftover.write_text('{"quote": "지난 합성 인용 TMP"}\n', encoding="utf-8")
    other = store / "notes.tmp"; other.write_text("keep", encoding="utf-8")
    assert rs.prune(store, apply=False) == 0
    assert leftover.exists()                               # 미리 보기는 지우지 않는다
    assert rs.prune(store, apply=True) == 0
    assert not leftover.exists() and other.exists()        # 이 도구의 .tmp 만 지운다


def test_prune_leaves_files_it_does_not_own(store):
    rs.write_records(store / "rev.jsonl", [_rev("O-1", created=OLD)])
    stray = store / "readme.txt"; stray.write_text("지난 합성 인용 TXT", encoding="utf-8")
    sub = store / "notes"; sub.mkdir(); inner = sub / "memo.jsonl"; inner.write_text("{}\n", encoding="utf-8")
    rs.prune(store, apply=True)
    assert stray.read_text(encoding="utf-8") == "지난 합성 인용 TXT"      # 다른 확장자는 건드리지 않는다
    assert inner.read_text(encoding="utf-8") == "{}\n"                   # 하위 폴더는 받지 않는 대상이다


def test_list_shows_the_decider_of_each_decision_line(store):
    owner = _rev("DL-O")
    relayed = _rev("DL-R", summary="소유자가 정했다고 전해진 결정")
    relayed["decider"]["evidence_ref"] = "원문에 없는 턴"
    agent = _rev("DL-A", owner=False, summary="에이전트가 정한 결정")
    unknown = _rev("DL-U", summary="누가 정했는지 모르는 결정"); unknown["decider"] = {"kind": "unknown"}
    _load_into_store(store, [owner, relayed, agent, unknown])
    text = rs.list_text(rs.load(store), *rs.ledger_state(store))
    assert "- #1 [결정자: 소유자(직접)] 합성 요약 DL-O" in text
    assert "- #2 [결정자: 소유자(전달)] 소유자가 정했다고 전해진 결정" in text
    assert "- #3 [결정자: 에이전트] 에이전트가 정한 결정" in text
    assert "- #4 [결정자: 불명] 누가 정했는지 모르는 결정" in text

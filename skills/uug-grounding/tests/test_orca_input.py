"""Orca 입력 판정 (설계 A~F) 합성 테스트. 실제 경로·봇 이름·발화를 쓰지 않는다.

임시 디렉토리에 스킬 사본과 합성 projects.yaml·machine.yaml·봇 홈을 만들어 in-process 로 ug.py 를 돌린다.
Orca 밖 입력은 기존 경로(_do_infer_legacy)와 출력이 같아야 한다(라우팅 테스트).
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1]            # uug-grounding
UA = SRC.parent / "uug-pattern-analytics"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def rec_user(text, uuid, origin="sdk", as_list=True):
    content = [{"type": "text", "text": text}] if as_list else text
    return {"type": "user", "uuid": uuid, "timestamp": "2027-01-01T00:00:00Z",
            "turnOrigin": origin, "message": {"role": "user", "content": content}}


def rec_asst(text, uuid):
    return {"type": "assistant", "uuid": uuid,
            "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


def write_jsonl(path, recs):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in recs) + "\n", encoding="utf-8")


SOUL_BASE = "# 역할\n- {alpha} 를 맡는다. 경로: {alpha_path}\n- beta-repo 는 맡지 않는다.\n"


class Env:
    """임시 스킬 트리 + 합성 프로젝트 3개 + 봇 홈. attribute 로 경로를 노출한다."""

    def __init__(self, tmp, monkeypatch):
        self.tmp = tmp
        skills = tmp / "skills"
        self.ug_dir = skills / "uug-grounding"
        for name in ("scripts", "src", "hooks", "instances", "taxonomy"):
            shutil.copytree(SRC / name, self.ug_dir / name, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(UA / "scripts", skills / "uug-pattern-analytics" / "scripts",
                        ignore=shutil.ignore_patterns("__pycache__"))
        self.code = tmp / "code"
        self.alpha = self.code / "alpha-repo"
        self.beta = self.code / "beta-repo"
        self.gamma = self.code / "gamma-repo"
        for p in (self.alpha, self.beta, self.gamma):
            p.mkdir(parents=True)
        (self.ug_dir / "projects.yaml").write_text(
            "alpha-repo: {anchor: code, rel: alpha-repo, aliases: [알파]}\n"
            "beta-repo: {anchor: code, rel: beta-repo, keywords: [전략]}\n"
            "gamma-repo: {anchor: code, rel: gamma-repo, keywords: [지표]}\n", encoding="utf-8")
        (self.ug_dir / "machine.yaml").write_text(f"anchors: {{code: {json.dumps(str(self.code))}}}\n",
                                                  encoding="utf-8")
        self.bots = tmp / "bots"
        self.bots.mkdir()
        self.state = tmp / "state"
        self.state.mkdir()
        for k, v in {"UG_SESSION": str(self.state / "session.json"),
                     "UUG_LOCATE_LOG": str(self.state / "locate.jsonl"),
                     "UUG_INJECT_STATE": str(self.state / "inject.json"),
                     "UUG_CONTEXT_REPOSITORY_STATE": str(self.state / "context-repository.json"),
                     "UUG_TARGET_RULES_STATE": str(self.state / "rules.json"),
                     "UUG_ORCA_BOT_HOME": str(self.bots)}.items():
            monkeypatch.setenv(k, v)
        sys.modules.pop("orca_input", None)
        self.ug = _load("orca_ug_" + tmp.name.replace("-", "_"), self.ug_dir / "scripts" / "ug.py")
        self.ug.UUG_VENV_PY = tmp / "no-venv" / "python"   # 유사 발화(zvec) 끔 → 결정적
        self.oi = self.ug._orca_input()
        assert self.oi is not None
        monkeypatch.setattr(self.oi, "BOT_HOME", self.bots)
        self.contract = _load("orca_contract_" + tmp.name.replace("-", "_"),
                              self.ug_dir / "hooks" / "context_contract.py")

    def soul(self, bot, text):
        d = self.bots / bot
        d.mkdir(parents=True, exist_ok=True)
        (d / "SOUL.md").write_text(text, encoding="utf-8")

    def bot_transcript(self, bot, recs, name="session.jsonl"):
        p = self.tmp / "claude" / "projects" / f"-synthetic-orca-bots-{bot}" / name
        write_jsonl(p, recs)
        return str(p)

    def plain_transcript(self, recs, name="plain.jsonl"):
        p = self.tmp / "claude" / "projects" / "-synthetic-plain-project" / name
        write_jsonl(p, recs)
        return str(p)

    def infer(self, prompt, transcript=None, cwd=None):
        return self.ug.do_infer(prompt, transcript, cwd)


@pytest.fixture
def env(tmp_path, monkeypatch):
    return Env(tmp_path, monkeypatch)


GUIDE = ("[Orca: 항목 목록]\n<<<\n- alpha-repo 관련 알림 1건\n- 지표 점검 항목\n>>>\n\n")


# ───────── A. 입력 정제 ─────────

def test_a_guidance_block_is_not_judged_as_explicit_target(env):
    """안내 블록의 직접 지칭은 판정에 쓰지 않는다. 꼬리의 낱말만으로는 확정하지 않는다(SOUL 없는 봇)."""
    tr = env.bot_transcript("bot-b", [rec_user("안녕", "u0")])
    prompt = GUIDE + "전략 정리해줘"
    r = env.infer(prompt, tr, str(env.tmp / "ws-other"))
    assert r["status"] != "clear" and r["emit"] is False
    assert r["emit_reason"] == "orca_keyword_unconfirmed"
    assert r["orca"]["owner_text"] == "전략 정리해줘"


def test_a_guidance_alpha_mention_does_not_confirm_without_owner_target(env):
    """안내 블록에 alpha 가 있어도, 꼬리에 대상이 없으면 확정 경로(1·2)를 타지 않는다."""
    env.soul("bot-a", SOUL_BASE.format(alpha="alpha-repo", alpha_path=env.alpha))
    tr = env.bot_transcript("bot-a", [rec_user("안녕", "u0")])
    r = env.infer(GUIDE + "다음 단계 해줘", tr, None)
    assert r["emit"] is False and r["orca"]["judgment"] is None          # 봇 소속은 단독으로 안내하지 않는다
    assert r["orca"]["bot_default"] == "alpha-repo"                     # 판정 JSON 에는 남긴다


def test_a_owner_tail_explicit_is_judged(env):
    tr = env.bot_transcript("bot-a", [rec_user("안녕", "u0")])
    r = env.infer(GUIDE + "alpha-repo 에서 이어서 정리해줘", tr, None)
    assert r["status"] == "clear" and r["emit"] is True
    assert r["candidates"][0]["project"] == "alpha-repo"
    assert r["orca"]["judgment"] == "owner"


@pytest.mark.parametrize("prompt", [
    "──── From: ORCA:ITEMS (event e1)\nThe answer:\n<<<\nalpha-repo 검토 완료\n>>>\n",
    "──── From: structworker_x\nalpha-repo 작업이 끝났습니다",
    "──── From: unknown-sender\nalpha-repo 를 봐 주세요",
])
def test_a_mail_and_notice_give_no_judgment(env, prompt):
    tr = env.bot_transcript("bot-a", [rec_user("안녕", "u0")])
    r = env.infer(prompt, tr, None)
    assert r["emit"] is False and r["status"] in ("none",)
    assert r["emit_reason"].startswith("orca_no_judgment")


def test_a_compact_summary_gives_no_judgment(env):
    tr = env.bot_transcript("bot-a", [rec_user("안녕", "u0")])
    prompt = "This session is being continued from a previous conversation. alpha-repo 작업 요약"
    r = env.infer(prompt, tr, None)
    assert r["emit"] is False and r["emit_reason"].startswith("orca_no_judgment")


def test_a_unclosed_block_is_unknown_and_silent(env):
    tr = env.bot_transcript("bot-a", [rec_user("안녕", "u0")])
    r = env.infer("<orca-first-run>\nalpha-repo 를 열어 줘", tr, None)
    assert r["emit"] is False and r["emit_reason"].startswith("orca_no_judgment")


def test_a_falls_back_to_legacy_when_module_missing(env, monkeypatch):
    """분류 모듈을 못 불러온 Orca 입력은 기존 경로로 가지 않고 침묵하며 사유를 남긴다(설계 계약 검사)."""
    tr = env.plain_transcript([rec_user("안녕", "u0", origin="human", as_list=False)])
    monkeypatch.setattr(env.oi, "UA_SCRIPTS", env.tmp / "missing")
    monkeypatch.setattr(env.oi, "_TR", {"loaded": False, "mod": None})
    monkeypatch.setattr(env.oi, "bot_name", lambda *a, **k: "bot-a")   # Orca 로 판정되게 만든다
    r = env.ug.do_infer("alpha-repo 상태", tr, None)
    assert r["emit"] is False and r["emit_reason"].startswith("orca_internal_error")
    assert "transcript_record" in r["orca"]["error"]


# ───────── B. 연속성 (list 형 content, 소유자 마지막 대상) ─────────

def test_b_continuity_skips_mail_and_later_untargeted_owner_turns(env):
    env.soul("bot-a", SOUL_BASE.format(alpha="alpha-repo", alpha_path=env.alpha))
    recs = [
        rec_user("alpha-repo 작업 시작", "u1"),
        rec_asst("네", "a1"),
        rec_user("그거 검토해줘", "u2"),
        rec_asst("검토함", "a2"),
        rec_user("──── From: ORCA:ITEMS (event e2)\nbeta-repo 에 새 알림", "u3"),
        rec_asst("확인", "a3"),
    ]
    tr = env.bot_transcript("bot-a", recs)
    r = env.infer("이어서 진행해줘", tr, None)
    assert r["prev"] == "alpha-repo"
    assert r["status"] == "inferred" and r["emit"] is True
    assert r["orca"]["judgment"] == "owner_continuity"
    assert r["candidates"][0]["project"] == "alpha-repo"


def test_b_later_owner_mention_replaces_older_one(env):
    recs = [rec_user("alpha-repo 작업", "u1"), rec_asst("ok", "a1"),
            rec_user("beta-repo 쪽으로 옮겨", "u2"), rec_asst("ok", "a2")]
    tr = env.bot_transcript("bot-a", recs)
    r = env.infer("이어서 해줘", tr, None)
    assert r["prev"] == "beta-repo"


def test_b_old_owner_target_is_dropped_after_turn_limit(env):
    recs = [rec_user("alpha-repo 작업", "u0")]
    for i in range(1, 25):
        recs += [rec_user(f"그다음 {i}", f"u{i}"), rec_asst("ok", f"a{i}")]
    tr = env.bot_transcript("bot-a", recs)
    r = env.infer("이어서 해줘", tr, None)
    assert r["prev"] is None and r["emit"] is False


def test_b_scan_byte_limit_bounds_the_read(env, monkeypatch):
    recs = [rec_user("alpha-repo 작업", "u0")] + [rec_user("x" * 400, f"f{i}") for i in range(200)]
    tr = env.bot_transcript("bot-a", recs)
    monkeypatch.setattr(env.oi, "SCAN_MAX_BYTES", 4000)
    r = env.infer("이어서 해줘", tr, None)
    assert r["prev"] is None


def test_b_current_prompt_already_in_transcript_is_not_a_source(env):
    recs = [rec_user("alpha-repo 작업", "u1"), rec_asst("ok", "a1"), rec_user("이어서 해줘", "u2")]
    tr = env.bot_transcript("bot-a", recs)
    r = env.infer("이어서 해줘", tr, None)
    assert r["prev"] == "alpha-repo"


# ───────── C. 우선순위 ─────────

def test_c_owner_explicit_beats_continuity(env):
    recs = [rec_user("alpha-repo 작업", "u1"), rec_asst("ok", "a1")]
    tr = env.bot_transcript("bot-a", recs)
    r = env.infer("beta-repo 로 바꿔", tr, None)
    assert r["status"] == "clear" and r["candidates"][0]["project"] == "beta-repo"


def test_c_continuity_beats_bot_default(env):
    env.soul("bot-a", SOUL_BASE.format(alpha="alpha-repo", alpha_path=env.alpha))
    recs = [rec_user("beta-repo 작업", "u1"), rec_asst("ok", "a1")]
    tr = env.bot_transcript("bot-a", recs)
    r = env.infer("다음 단계 해줘", tr, None)
    assert r["candidates"][0]["project"] == "beta-repo"
    assert r["orca"]["judgment"] == "owner_continuity"


def test_c_bot_default_is_likely_not_confirmed(env):
    env.soul("bot-a", SOUL_BASE.format(alpha="alpha-repo", alpha_path=env.alpha))
    tr = env.bot_transcript("bot-a", [rec_user("안녕", "u0")])
    r = env.infer("다음 단계 해줘", tr, None)
    assert r["emit"] is False and r["status"] == "none"                 # 단독 봇 소속은 침묵
    assert r["orca"]["bot_default"] == "alpha-repo"


def test_c_worker_folder_beats_mentioned_project_in_task_text(env):
    """워커 dispatch 지시문의 본문이 다른 프로젝트를 말해도 작업 폴더가 이긴다."""
    prompt = ("You are a dispatched worker. Your task ID is task_x.\n=== TASK ===\n"
              "beta-repo 의 전략 문서를 정리한다.")
    r = env.infer(prompt, None, str(env.alpha))
    assert r["status"] == "clear" and r["candidates"][0]["project"] == "alpha-repo"
    assert r["orca"]["judgment"] == "worker"


# ───────── D. 봇 소속 (SOUL.md) ─────────

def test_d_path_precedence_and_negation(env):
    soul = ("- gamma-repo 를 자주 본다.\n"
            f"- 담당 경로: {env.alpha}\n"
            "- beta-repo 는 맡지 않는다.\n")
    env.soul("bot-d", soul)
    paths = [("alpha-repo", os.path.realpath(env.alpha)), ("beta-repo", os.path.realpath(env.beta)),
             ("gamma-repo", os.path.realpath(env.gamma))]
    assert env.oi.bot_default(soul, paths) == "alpha-repo"


def test_d_negated_project_is_never_chosen(env):
    soul = "- beta-repo 는 맡지 않는다.\n"
    paths = [("beta-repo", os.path.realpath(env.beta))]
    assert env.oi.bot_default(soul, paths) is None


def test_d_two_path_hits_are_ambiguous(env):
    soul = f"- {env.alpha}\n- {env.gamma}\n"
    paths = [("alpha-repo", os.path.realpath(env.alpha)), ("gamma-repo", os.path.realpath(env.gamma))]
    assert env.oi.bot_default(soul, paths) is None


def test_d_single_name_hit_is_used_only_without_paths(env):
    paths = [("alpha-repo", os.path.realpath(env.alpha)), ("gamma-repo", os.path.realpath(env.gamma))]
    assert env.oi.bot_default("- gamma-repo 를 본다.\n", paths) == "gamma-repo"
    assert env.oi.bot_default("- gamma-repo 와 alpha-repo 를 본다.\n", paths) is None


def test_d_no_bot_home_means_no_default(env):
    tr = env.bot_transcript("bot-none", [rec_user("안녕", "u0")])
    r = env.infer("다음 단계 해줘", tr, None)
    assert r["emit"] is False and r["emit_reason"] == "orca_no_signal"


# ───────── E. 워커 (dispatch 세션, git worktree) ─────────

def test_e_worker_cwd_inside_registered_project_uses_innermost(env):
    inner = env.alpha / "sub"
    inner.mkdir()
    prompt = "You are a dispatched worker.\n=== TASK ===\n작업"
    r = env.infer(prompt, None, str(inner))
    assert r["candidates"][0]["project"] == "alpha-repo"
    assert r["orca"]["judgment"] == "worker"


def test_e_no_cwd_means_no_confirmation(env):
    r = env.infer("You are a dispatched worker.\n=== TASK ===\n작업", None, None)
    assert r["emit"] is False and r["emit_reason"] == "orca_worker_unbound"


def test_e_worktree_resolves_to_original_project(env):
    if shutil.which("git") is None:
        pytest.skip("git 없음")
    git = ["git", "-c", "user.name=synthetic", "-c", "user.email=synthetic@localhost"]
    subprocess.run(git + ["init", "-q", str(env.alpha)], check=True)
    subprocess.run(git + ["-C", str(env.alpha), "commit", "-q", "--allow-empty", "-m", "init"], check=True)
    wt = env.tmp / "workspaces" / "alpha-wt"
    subprocess.run(git + ["-C", str(env.alpha), "worktree", "add", "-q", str(wt), "-b", "wt-test"], check=True)
    prompt = "You are a dispatched worker.\n=== TASK ===\n작업"
    r = env.infer(prompt, None, str(wt))
    assert r["candidates"][0]["project"] == "alpha-repo", r
    assert r["orca"]["judgment"] == "worker"


# ───────── F. 저장소 지침·상태 저장·[uug-task] ─────────

def test_f_rules_only_for_confirmed_judgments(env):
    (env.beta / "CLAUDE.md").write_text("# beta 지침\n", encoding="utf-8")
    cwd = str(env.tmp / "elsewhere")
    base = {"status": "inferred", "emit": True, "candidates": [{"project": "beta-repo", "path": str(env.beta)}]}
    confirmed = dict(base, status="clear", orca={"judgment": "owner"})
    likely = dict(base, status="likely", orca={"judgment": "bot_default"})
    cont = dict(base, orca={"judgment": "owner_continuity"})
    worksite = dict(base, status="likely", orca={"judgment": "worksite"})
    legacy = dict(base)                                    # 비-Orca: 기존 동작
    def fresh(loc):
        # target_rules 는 같은 (cwd, 대상, 내용)을 TTL 동안 한 번만 주입한다. 판정마다 상태를 비운다.
        Path(env.contract.STATE).unlink(missing_ok=True)
        return env.contract.format_context(loc, cwd)
    assert "<target-rules" in fresh(confirmed)
    assert "<target-rules" not in fresh(likely)
    assert "<target-rules" not in fresh(cont)              # 연속성은 지침을 주입하지 않는다(설계 F)
    assert "<target-rules" not in fresh(worksite)
    assert "<target-rules" in fresh(legacy)


def test_f_context_repository_slot_only_changes_on_owner_or_worker(env):
    clear_loc = {"status": "clear", "emit": True, "candidates": [{"project": "beta-repo", "path": str(env.beta)}]}
    assert env.contract.update_context_repository(dict(clear_loc, orca={"judgment": "bot_default"}), "k") is None
    assert env.contract.update_context_repository(dict(clear_loc, orca={"judgment": "mail"}), "k") is None
    out = env.contract.update_context_repository(dict(clear_loc, orca={"judgment": "worker"}), "k")
    assert out and out["repo"] == "beta-repo"


def test_f_task_utterance_uses_owner_text_only(env):
    assert env.contract.task_utterance({"orca": {"judgment": "owner", "owner_text": "리서치 해줘"}}, "raw") == "리서치 해줘"
    assert env.contract.task_utterance({"orca": {"judgment": "worker"}}, "dispatch") is None
    assert env.contract.task_utterance({"orca": {"judgment": "bot_default"}}, "raw") is None
    assert env.contract.task_utterance({}, "raw") == "raw"


# ───────── 라우팅: Orca 밖 입력은 기존 경로와 같다 ─────────

@pytest.mark.parametrize("prompt", ["alpha-repo 상태 알려줘", "이어서 해줘", "전략 정리", "지표 확인해줘"])
def test_non_orca_input_takes_legacy_route(env, prompt):
    tr = env.plain_transcript([rec_user("alpha-repo 작업", "u1", origin="human", as_list=False),
                               rec_asst("ok", "a1")])
    r = env.infer(prompt, tr, str(env.tmp / "cwd"))
    assert "orca" not in r
    assert r == env.ug._do_infer_legacy(prompt, tr)


def test_non_orca_list_form_transcript_is_unchanged_by_orca_route(env):
    """Orca 밖에서는 list 형 원문을 읽는 새 연속성을 켜지 않는다(기존 출력 유지)."""
    tr = env.plain_transcript([rec_user("alpha-repo 작업", "u1", origin="human"), rec_asst("ok", "a1")])
    r = env.infer("이어서 해줘", tr, None)
    assert "orca" not in r and r["prev"] is None


def test_cli_infer_passes_session_dir_and_returns_json(env):
    env.soul("bot-a", SOUL_BASE.format(alpha="alpha-repo", alpha_path=env.alpha))
    tr = env.bot_transcript("bot-a", [rec_user("안녕", "u0")])
    cmd = [sys.executable, str(env.ug_dir / "scripts" / "ug.py"), "infer", "다음 단계 해줘",
           "--transcript", tr, "--session-dir", str(env.tmp / "cwd")]
    out = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout
    r = json.loads(out)
    assert r["emit"] is False and r["orca"]["bot_default"] == "alpha-repo"


# ───────── G. 비발화 고정 형식·dispatch 머리·작업 위치·계약 검사 ─────────

def rec_tool(uuid, inp, name="Bash"):
    """봇 assistant 의 도구 호출 레코드(입력만 읽는다)."""
    return {"type": "assistant", "uuid": uuid,
            "message": {"role": "assistant", "content": [{"type": "tool_use", "name": name, "input": inp}]}}


def rec_result(uuid, text):
    """도구 결과 레코드. 작업 위치 근거로 읽지 않는다."""
    return {"type": "user", "uuid": uuid,
            "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": text}]}}


def test_g_card_response_is_not_an_utterance(env):
    env.soul("bot-a", SOUL_BASE.format(alpha="alpha-repo", alpha_path=env.alpha))
    tr = env.bot_transcript("bot-a", [rec_user("안녕", "u0")])
    r = env.infer("Card alpha-repo answered: 확인했다", tr, None)
    assert r["emit"] is False and r["emit_reason"] == "orca_no_judgment:system"


def test_g_scheduled_notice_is_not_an_utterance(env):
    env.soul("bot-a", SOUL_BASE.format(alpha="alpha-repo", alpha_path=env.alpha))
    tr = env.bot_transcript("bot-a", [rec_user("안녕", "u0")])
    r = env.infer("[Orca sent this automation run] alpha-repo 점검", tr, None)
    assert r["emit"] is False and r["emit_reason"] == "orca_no_judgment:system"


def test_g_dispatch_head_is_worker_even_with_mail_header_in_body(env):
    env.soul("bot-a", SOUL_BASE.format(alpha="alpha-repo", alpha_path=env.alpha))
    tr = env.bot_transcript("bot-a", [rec_user("안녕", "u0")])
    prompt = "You are a dispatched worker.\nYour task ID is t1.\n\n=== TASK ===\nbeta 검토\n──── From: someone\n본문"
    r = env.infer(prompt, tr, str(env.alpha))
    assert r["orca"]["judgment"] == "worker" and r["candidates"][0]["project"] == "alpha-repo"


def test_g_worksite_alone_is_candidate_not_confirmed(env):
    env.soul("bot-a", SOUL_BASE.format(alpha="alpha-repo", alpha_path=env.alpha))
    tr = env.bot_transcript("bot-a", [rec_user("안녕", "u0"), rec_tool("a1", {"command": f"cd {env.gamma} && ls"})])
    r = env.infer("다음 단계 해줘", tr, None)
    assert r["emit"] is True and r["status"] == "likely"
    assert r["orca"]["judgment"] == "worksite" and r["candidates"][0]["project"] == "gamma-repo"


def test_g_continuity_and_worksite_agree_is_confirmed(env):
    env.soul("bot-a", SOUL_BASE.format(alpha="alpha-repo", alpha_path=env.alpha))
    tr = env.bot_transcript("bot-a", [rec_user("alpha-repo 작업 시작", "u1"),
                                      rec_tool("a1", {"file_path": str(env.alpha / "x.md")})])
    r = env.infer("이어서 진행해줘", tr, None)
    assert r["status"] == "inferred" and r["orca"]["judgment"] == "owner_continuity"
    assert r["emit_reason"] == "owner_continuity_worksite_agrees"


def test_g_conflict_takes_the_newer_evidence_as_candidate(env):
    env.soul("bot-a", SOUL_BASE.format(alpha="alpha-repo", alpha_path=env.alpha))
    newer_worksite = [rec_user("alpha-repo 작업 시작", "u1"), rec_tool("a1", {"command": f"cd {env.gamma}"})]
    r = env.infer("이어서 진행해줘", env.bot_transcript("bot-a", newer_worksite, "w1.jsonl"), None)
    assert r["status"] == "likely" and r["emit_reason"] == "worksite_newer_than_owner"
    assert r["candidates"][0]["project"] == "gamma-repo"
    newer_owner = [rec_tool("a1", {"command": f"cd {env.gamma}"}), rec_user("alpha-repo 작업 시작", "u1")]
    r = env.infer("이어서 진행해줘", env.bot_transcript("bot-a", newer_owner, "w2.jsonl"), None)
    assert r["status"] == "likely" and r["emit_reason"] == "owner_newer_than_worksite"
    assert r["candidates"][0]["project"] == "alpha-repo"


def test_g_worksite_ignores_tool_results_bot_home_and_state_paths(env):
    env.soul("bot-a", SOUL_BASE.format(alpha="alpha-repo", alpha_path=env.alpha))
    recs = [rec_user("안녕", "u0"), rec_result("r1", str(env.gamma)),
            rec_tool("a1", {"command": f"cat {env.bots}/bot-a/SOUL.md"}),
            rec_tool("a2", {"file_path": str(Path.home() / ".claude" / "x.md")})]
    r = env.infer("다음 단계 해줘", env.bot_transcript("bot-a", recs), None)
    assert r["orca"]["judgment"] is None and r["emit"] is False


def test_g_worksite_tie_is_silent_unless_bot_default_is_in_the_tie(env):
    tied = [rec_user("안녕", "u0"), rec_tool("a1", {"command": f"cd {env.gamma} && cd {env.beta}"})]
    env.soul("bot-a", SOUL_BASE.format(alpha="alpha-repo", alpha_path=env.alpha))
    r = env.infer("다음 단계 해줘", env.bot_transcript("bot-a", tied, "t1.jsonl"), None)
    assert r["emit"] is False and r["orca"]["judgment"] is None
    env.soul("bot-b", "# 역할\n- gamma-repo 를 맡는다. 경로: " + str(env.gamma) + "\n")
    r = env.infer("다음 단계 해줘", env.bot_transcript("bot-b", tied, "t2.jsonl"), None)
    assert r["emit"] is False and r["emit_reason"] == "worksite_bot_default_silent"   # 봇 기본 프로젝트와 같으면 침묵
    assert r["candidates"][0]["project"] == "gamma-repo" and r["orca"]["bot_default"] == "gamma-repo"


def test_h_worksite_different_from_bot_default_is_still_a_candidate(env):
    env.soul("bot-a", SOUL_BASE.format(alpha="alpha-repo", alpha_path=env.alpha))
    tr = env.bot_transcript("bot-a", [rec_user("안녕", "u0"), rec_tool("a1", {"command": f"cd {env.gamma}"})])
    r = env.infer("다음 단계 해줘", tr, None)
    assert r["emit"] is True and r["candidates"][0]["project"] == "gamma-repo"
    assert r["orca"]["bot_default"] == "alpha-repo"


def test_h_worksite_equal_to_bot_default_is_silent_but_owner_named_is_kept(env):
    env.soul("bot-a", SOUL_BASE.format(alpha="alpha-repo", alpha_path=env.alpha))
    tr = env.bot_transcript("bot-a", [rec_user("안녕", "u0"), rec_tool("a1", {"command": f"cd {env.alpha}"})])
    r = env.infer("다음 단계 해줘", tr, None)
    assert r["emit"] is False and r["emit_reason"] == "worksite_bot_default_silent"
    r = env.infer("alpha-repo 다음 단계 해줘", tr, None)          # 소유자가 이번 발화에서 직접 말함
    assert r["emit"] is True and r["orca"]["judgment"] == "owner"


def test_g_contract_break_is_silent_and_logged(env, monkeypatch):
    env.soul("bot-a", SOUL_BASE.format(alpha="alpha-repo", alpha_path=env.alpha))
    tr = env.bot_transcript("bot-a", [rec_user("안녕", "u0")])
    mod = env.oi.transcript_record()
    monkeypatch.setattr(mod, "_claude_turn", lambda *a, **k: {"not": "tuple"})
    r = env.infer("다음 단계 해줘", tr, None)
    assert r["emit"] is False and r["emit_reason"].startswith("orca_internal_error")
    assert "튜플" in r["orca"]["error"]

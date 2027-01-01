"""Orca 입력 판정·정제·연속성·워커 폴더·봇 소속 (UUG 0.7.0 후보).

Orca 가 띄운 봇·워커 세션의 프롬프트에는 안내 블록(Orca 항목 목록·SOUL·메일·알림)이 섞인다.
이 모듈은 그 입력을 transcript_record 의 분류로 나누어, 소유자 꼬리만 대상 판정에 쓰게 한다.
Orca 가 아닌 입력은 ug.py 가 is_orca 로 먼저 걸러 기존 경로로 보낸다(출력 불변).
transcript_record 를 불러오지 못하면 classify_prompt 가 None 을 돌려 ug.py 가 기존 경로로 간다.

판정 우선순위 (UD-0006 과 같은 순서):
  1 소유자가 대상을 직접 말함   2 워커는 작업 폴더   3 직전 소유자 대상(연속성)
  4 봇 소속(SOUL.md, 추정 후보)   5 낱말·유사 발화 — Orca 에서는 확정하지 않고 침묵한다.

공개 단위다. 실제 경로·봇 이름·발화를 넣지 않는다. 경로는 환경변수(UUG_ORCA_BOT_HOME)로 바꿀 수 있다.
"""
import json
import os
import re
import subprocess
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parents[1]
UA_SCRIPTS = SKILL_DIR.parent / "uug-pattern-analytics" / "scripts"
BOT_HOME = Path(os.environ.get("UUG_ORCA_BOT_HOME") or (Path.home() / ".orca" / "bots"))

# 연속성 스캔 한도. 뒤에서부터 읽으며, 이 범위와 횟수를 넘은 소유자 대상은 쓰지 않는다.
# 이유: 오래 떨어진 대상은 지금 작업과 이어진다고 입증할 수 없고, 긴 transcript 에서도 비용을 일정하게 묶기 위해서다.
SCAN_MAX_BYTES = int(os.environ.get("UUG_ORCA_SCAN_MAX_BYTES", str(512 * 1024)))
SCAN_MAX_OWNER_TURNS = int(os.environ.get("UUG_ORCA_SCAN_MAX_OWNER_TURNS", "20"))

# Orca 안내 형식 표식. DISPATCH 표식은 transcript_record.DISPATCH_MARKERS 를 쓴다.
FORMAT_MARKERS = ("[Orca:", "[Orca ", "[Your SOUL.md", "<orca-first-run", "──── From:")
OWNER_VIA = ("direct", "bot_tail", "bot_plain")
# 비발화 고정 형식: 카드 응답("Card <이름> answered: ...")과 자동화 알림 머리글
CARD_HEAD, CARD_TAIL = "Card ", " answered:"
NOTICE_HEAD = "[Orca sent this automation run"
# dispatch 표식은 지시문 맨 앞 몇 줄 안에 있으면 워커 지시문으로 본다
DISPATCH_HEAD_LINES = 4
# 작업 위치: 뒤에서부터 보는 봇 도구 호출 레코드 수 상한, 경로 추출 규칙
WORK_RECORDS = 40
TOOL_PATH_KEYS = ("file_path", "path", "notebook_path", "cwd")
PATH_RE = re.compile(r"(?<![\w~.\-])(/[^\s\"'`;|&<>(){}\[\],]+)")
WORKTREE_RE = re.compile(r"--(?:worktree|repo)[= ]+(\S+)")
# 상태 저장·저장소 지침·[uug-task] 를 허용하는 판정 근거 (설계 F)
CONFIRMED = ("owner", "owner_continuity", "worker")
# SOUL 문장에서 "맡지 않는다" 류를 가려낸다. 이런 줄에 나온 프로젝트는 봇 소속으로 쓰지 않는다.
NEGATION = ("맡지 않", "맡지않", "담당하지 않", "담당하지않", "관여하지", "제외", "아니다", "don't", "do not", "not ")


_TR = {"loaded": False, "mod": None, "checked": False}


class ContractError(RuntimeError):
    """transcript_record 의 비공개 함수 계약이 맞지 않는다. 이 경우 Orca 입력에는 침묵한다."""


def transcript_record():
    """transcript_record 모듈(uug-pattern-analytics). 못 불러오면 None — 호출 쪽이 기존 경로로 돌아간다."""
    if not _TR["loaded"]:
        _TR["loaded"] = True
        try:
            import importlib.util
            spec = importlib.util.spec_from_file_location("uug_transcript_record", UA_SCRIPTS / "transcript_record.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _TR["mod"] = mod
        except Exception:
            _TR["mod"] = None
    return _TR["mod"]


def _check_contract(tr):
    """_claude_turn 은 (턴 목록, 사유, 별칭) 튜플, _classify_claude 는 actor 가 있는 dict 를 돌려줘야 한다.
    계약이 바뀌면 ContractError. 한 번만 확인한다."""
    if _TR["checked"]:
        return
    rec = {"type": "user", "uuid": "contract", "message": {"role": "user", "content": [{"type": "text", "text": "contract"}]}}
    res = tr._claude_turn(rec, 0, "contract.jsonl", {})
    if not (isinstance(res, tuple) and len(res) == 3):
        raise ContractError("transcript_record._claude_turn 이 (턴 목록, 사유, 별칭) 튜플을 돌려주지 않는다")
    if not res[0]:
        raise ContractError("합성 사용자 레코드를 턴으로 읽지 못했다")
    s = tr._classify_claude(res[0][0], None)
    if not isinstance(s, dict) or "actor" not in s:
        raise ContractError("transcript_record._classify_claude 반환에 actor 가 없다")
    _TR["checked"] = True


def _real(p):
    return os.path.realpath(str(p))


def bot_name(transcript=None, cwd=None):
    """봇 세션이면 봇 이름, 아니면 None. transcript 폴더 이름(-orca-bots-<이름>) 또는 cwd 가 봇 홈 아래인지로 본다."""
    if transcript:
        folder = Path(transcript).parent.name
        if "-orca-bots-" in folder:
            return folder.split("-orca-bots-", 1)[1] or None
    if cwd:
        try:
            rel = Path(_real(cwd)).relative_to(_real(BOT_HOME))
            if rel.parts:
                return rel.parts[0]
        except ValueError:
            pass
    return None


def is_orca(prompt, transcript=None, cwd=None):
    """Orca 입력 여부: 입력에 Orca 안내 형식이 있거나, cwd·transcript 경로가 봇 홈이다."""
    if any(m in prompt for m in FORMAT_MARKERS):
        return True
    tr = transcript_record()
    if tr is not None and any(m in prompt for m in tr.DISPATCH_MARKERS):
        return True
    return bot_name(transcript, cwd) is not None


def soul_text(bot):
    if not bot:
        return None
    try:
        return (BOT_HOME / bot / "SOUL.md").read_text(encoding="utf-8")
    except OSError:
        return None


def _hook_turn(prompt, transcript, bot):
    """UserPromptSubmit 입력(훅 payload)을 transcript_record 턴 형식으로 옮긴다. 출처 표식은 sdk 로 둔다(Orca 입력)."""
    return {"provider": "claude", "session_id": "hook", "ref": {"kind": "hook", "value": "prompt"},
            "line": 0, "ts": None, "text": prompt, "turnOrigin": "sdk", "origin_kind": None,
            "origin_from": None, "promptSource": None, "flags": set(), "summarized": [],
            "is_subagent": False, "file": str(transcript or ""), "bot_chat": bot is not None,
            "queued": False, "turn_key": "hook"}


def dispatch_first(prompt, tr):
    """dispatch 표식이 지시문 맨 앞 몇 줄 안에 있으면 워커 지시문이다(메일 머리글이 본문에 있어도 본다)."""
    lines = [x for x in prompt.splitlines() if x.strip()][:DISPATCH_HEAD_LINES]
    return any(m in x for x in lines for m in tr.DISPATCH_MARKERS)


def non_utterance_kind(prompt):
    """Orca 가 만든 비발화 고정 형식: 카드 응답, 자동화 알림. 아니면 None."""
    s = prompt.lstrip()
    first = s.split("\n", 1)[0]
    if s.startswith(CARD_HEAD) and CARD_TAIL in first:
        return "card_response"
    if s.startswith(NOTICE_HEAD):
        return "scheduled_notice"
    return None


def classify_prompt(prompt, transcript=None, cwd=None):
    """Orca 입력을 transcript_record 분류로 나눈다.

    반환 dict: actor, via, basis, owner_text(소유자 꼬리, 아니면 None), dispatch(bool).
    owner_text 는 actor=owner 이고 via 가 직접·봇 꼬리·봇 일반 발화일 때만 채운다.
    메일·알림·예약·카드 응답·압축 요약·경계 불명은 owner_text 를 주지 않는다. 분류 모듈이 없으면 None."""
    tr = transcript_record()
    if tr is None:
        raise ContractError("transcript_record 를 불러오지 못했다")
    _check_contract(tr)
    if dispatch_first(prompt, tr):
        return {"actor": "orchestrator", "via": "dispatch_head", "basis": ["dispatch_marker_head"],
                "owner_text": None, "dispatch": True}
    kind = non_utterance_kind(prompt)
    if kind:
        return {"actor": "system", "via": kind, "basis": [kind], "owner_text": None, "dispatch": False}
    bot = bot_name(transcript, cwd)
    s = tr._classify_claude(_hook_turn(prompt, transcript, bot), soul_text(bot))
    owner = s["actor"] == "owner" and s["via"] in OWNER_VIA and s.get("confident", True)
    return {"actor": s["actor"], "via": s["via"], "basis": s.get("basis", []),
            "owner_text": s.get("candidate") if owner else None,
            "dispatch": s["actor"] == "orchestrator"}


def owner_continuity(transcript, prompt, explicit, bot=None):
    """뒤에서부터 소유자 발화를 훑어, 소유자가 마지막으로 대상을 직접 말한 프로젝트를 찾는다.

    explicit(text) -> 프로젝트 이름 또는 None (직접 지칭만 본다). 메일·알림은 값을 바꾸지 못한다.
    반환: {"project": 이름, "owner_turns_back": n} | {"stop": 사유, ...} | None(transcript 없음).
    "dispatch_boundary": 워커 세션의 시작 지시문에 닿았다(이 세션은 워커다).
    원문 레코드의 list 형 content 도 읽는다(transcript_record._claude_turn)."""
    tr = transcript_record()
    if tr is None or not transcript:
        return None
    path = Path(transcript)
    try:
        size = path.stat().st_size
        start = max(0, size - SCAN_MAX_BYTES)
        with open(path, "rb") as f:
            f.seek(start)
            blob = f.read()
    except OSError:
        return None
    lines = blob.split(b"\n")
    if start > 0:
        lines = lines[1:]          # 잘린 첫 줄은 버린다
    soul = soul_text(bot)
    owner_seen, skipped_current = 0, False
    for back, raw in enumerate(reversed(lines)):
        if not raw.strip():
            continue
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(d, dict):
            continue
        # _claude_turn 은 (턴 목록, 제외 사유, 별칭) 튜플을 돌려준다. 한 레코드가 여러 턴일 수 있다.
        turns, _reason, _aliases = tr._claude_turn(d, 0, str(path), {})
        for turn in reversed(turns or []):
            if not skipped_current and turn["text"].strip() == prompt.strip():
                skipped_current = True   # 현재 발화가 이미 기록에 있으면 건너뛴다
                continue
            cls = tr._classify_claude(turn, soul)
            if cls["actor"] == "orchestrator":
                return {"stop": "dispatch_boundary", "dispatch_boundary": True, "owner_turns": owner_seen}
            if cls["actor"] != "owner" or cls["via"] not in OWNER_VIA:
                continue
            owner_seen += 1
            proj = explicit(cls.get("candidate") or "")
            if proj:
                return {"project": proj, "owner_turns_back": owner_seen, "lines_back": back, "dispatch_boundary": False}
            if owner_seen >= SCAN_MAX_OWNER_TURNS:
                return {"stop": "owner_turn_limit", "dispatch_boundary": False, "owner_turns": owner_seen}
    reason = "scan_limit" if start > 0 else "start_of_transcript"
    return {"stop": reason, "dispatch_boundary": False, "owner_turns": owner_seen}


def _deepest(path, paths):
    """paths: [(이름, 실경로)]. path 를 포함하는 등록 프로젝트 중 가장 안쪽 이름. 없으면 None."""
    best = None
    for name, real in paths:
        if path == real or path.startswith(real.rstrip(os.sep) + os.sep):
            if best is None or len(real) > best[1]:
                best = (name, len(real))
    return best[0] if best else None


def _git_main_root(cwd):
    """worktree 라면 git 공통 저장소의 원래 작업 트리 경로. 아니면 None. orca CLI 는 부르지 않는다."""
    try:
        r = subprocess.run(["git", "-C", str(cwd), "rev-parse", "--git-common-dir"],
                           capture_output=True, text=True, timeout=0.15)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0 or not r.stdout.strip():
        return None
    common = Path(r.stdout.strip())
    if not common.is_absolute():
        common = Path(cwd) / common
    if common.name != ".git":
        return None
    return _real(common.parent)


def worker_project(cwd, paths):
    """워커 작업 폴더의 등록 프로젝트(가장 안쪽). cwd 가 등록 프로젝트 안이 아니면 git 공통 저장소 기준으로 찾는다."""
    if not cwd:
        return None
    hit = _deepest(_real(cwd), paths)
    if hit is None:
        root = _git_main_root(cwd)
        hit = _deepest(root, paths) if root else None
    return hit


def _excluded_roots():
    """작업 대상이 아닌 경로: 봇 홈, 도구 설정·상태 폴더. 여기 든 경로는 작업 위치로 쓰지 않는다."""
    home = Path.home()
    roots = [_real(BOT_HOME)] + [_real(home / d) for d in (".claude", ".codex", ".local", ".orca", ".skill-repos", ".cache")]
    return roots


def _tool_paths(d):
    """assistant 레코드의 도구 호출 입력에서 절대경로 후보를 뽑는다. 도구 결과·사용자 레코드·본문 산문은 읽지 않는다."""
    out = []
    content = (d.get("message") or {}).get("content")
    for b in content if isinstance(content, list) else []:
        if not isinstance(b, dict) or b.get("type") != "tool_use":
            continue
        inp = b.get("input") or {}
        if not isinstance(inp, dict):
            continue
        for k in TOOL_PATH_KEYS:
            v = inp.get(k)
            if isinstance(v, str) and v.startswith("/"):
                out.append(v)
        cmd = inp.get("command")
        if isinstance(cmd, str):
            out += PATH_RE.findall(cmd)
            out += [m for m in WORKTREE_RE.findall(cmd) if m.startswith("/")]
    return out


def worksite(transcript, paths):
    """봇이 최근에 쓴 도구 입력에서 작업 위치의 등록 프로젝트를 찾는다(뒤에서부터, 가장 최근 레코드 우선).

    반환: {"project": 이름|None, "lines_back": n, "ambiguous": [이름..]|None} 또는 None(근거 없음).
    한 레코드 안에서는 가장 안쪽 등록 프로젝트로 센다. 가장 많이 나온 프로젝트가 둘째보다 두 배 이상이어야 정한다.
    두 배가 안 되면 project 는 None 이고 ambiguous 에 후보를 남긴다."""
    if not transcript:
        return None
    try:
        size = Path(transcript).stat().st_size
        start = max(0, size - SCAN_MAX_BYTES)
        with open(transcript, "rb") as f:
            f.seek(start)
            blob = f.read()
    except OSError:
        return None
    lines = blob.split(b"\n")
    if start > 0:
        lines = lines[1:]
    excluded = _excluded_roots()
    seen = 0
    for back, raw in enumerate(reversed(lines)):
        if not raw.strip() or b'"assistant"' not in raw:
            continue
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(d, dict) or d.get("type") != "assistant":
            continue
        tp = _tool_paths(d)
        if not tp:
            continue
        seen += 1
        counts = {}
        for p in tp:
            rp = _real(p)
            if any(rp == x or rp.startswith(x.rstrip(os.sep) + os.sep) for x in excluded):
                continue
            hit = _deepest(rp, paths)
            if hit:
                counts[hit] = counts.get(hit, 0) + 1
        if counts:
            ranked = sorted(counts.items(), key=lambda kv: -kv[1])
            if len(ranked) == 1 or ranked[0][1] >= 2 * ranked[1][1]:
                return {"project": ranked[0][0], "lines_back": back, "ambiguous": None}
            return {"project": None, "lines_back": back, "ambiguous": sorted(counts)}
        if seen >= WORK_RECORDS:
            break
    return None


def _name_re(name):
    return re.compile(r"(?<![A-Za-z0-9_-])" + re.escape(name.lower()) + r"(?![A-Za-z0-9_-])")


def bot_default(soul, paths, home=None):
    """봇 SOUL.md 에서 등록 프로젝트를 하나로 정한다. 기본 후보일 뿐 확정이 아니다.

    paths: [(이름, 실경로)]. 경로가 적힌 프로젝트를 이름만 나온 프로젝트보다 우선한다.
    "맡지 않는다" 류 줄에 나온 프로젝트는 고르지 않는다. 하나로 정해지지 않으면 None."""
    if not soul:
        return None
    home = home or str(Path.home())
    forms = {}
    for name, real in paths:
        forms[name] = {real, real.replace(home, "~", 1)}
    neg, path_hits, name_hits = set(), set(), set()
    for line in soul.splitlines():
        low = line.lower()
        line_path = {n for n, fs in forms.items() if any(f and f in line for f in fs)}
        line_name = {n for n in forms if _name_re(n).search(low)}
        if not (line_path or line_name):
            continue
        if any(m in low for m in NEGATION):
            neg |= line_path | line_name
            continue
        path_hits |= line_path
        name_hits |= line_name
    path_hits -= neg
    name_hits -= neg
    if len(path_hits) == 1:
        return next(iter(path_hits))
    if path_hits:
        return None
    if len(name_hits) == 1:
        return next(iter(name_hits))
    return None

"""record_store.py — 기록 후보 보관소 (0.3.0). 후보 목록 → 소유자 선택 → 기록, 기한 정리.

- 보관소는 git 작업 트리 밖의 로컬 폴더다. 기본 ~/.local/share/uug/record-candidates,
  환경변수 UUG_RECORD_STORE 또는 --store 로 바꾼다. 폴더 700, 파일 600.
- 인용이 담기는 파일은 보관소 맨 위의 *.jsonl 뿐이다(record_file_path 가 받는 경로를 좁힌다).
  인용은 200자 이하로 자르고(잘린 것은 quote_truncated 로 표시) 30일만 둔다.
  요약·원문 위치(ref)·판정은 남는다. 앞뒤 글(context)은 보관하지 않는다.
- JSONL 은 "\\n" 으로만 나눈다(str.splitlines 는 U+2028·U+2029·U+0085 에서도 나눠 줄이 깨진다).
  쓸 때도 이 세 글자를 이스케이프해 어떤 읽는 쪽이든 한 줄로 읽히게 한다.
- 소유자가 고른 후보만(select) mso-work-memory 의 wm_node.py new 로 대상 저장소 하나에 쓴다.
  기본은 미리 보기, --apply 일 때만 쓴다. 같은 후보는 두 번 쓰지 않는다.
  값(rationale·confidence·severity·root_cause·scope·owner_confirmed)은 번호별 --values 파일로 받는다.
- 이 모듈은 transcript_record 를 import 한다. 반대 방향 import 는 하지 않는다
  (transcript_record 의 main 이 store 명령에서만 이 모듈을 지연 import 한다).
"""
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path

import transcript_record as tr

STORE_ENV = "UUG_RECORD_STORE"
WM_NODE_ENV = "UUG_WM_NODE"
DEFAULT_STORE = Path.home() / ".local" / "share" / "uug" / "record-candidates"
QUOTE_DAYS = 30
CANDS, LEDGER, MANIFEST, RAW = "candidates.jsonl", "ledger.jsonl", "manifest.jsonl", "raw"
VALUES_FILE = "values.json"
TMP_RE = re.compile(r"^.+\.jsonl\.[0-9a-f]{8}\.tmp$")
TS_FMT = "%Y-%m-%dT%H:%M:%SZ"
DESC_MAX = 200
MASKED_REASONS = ("secret_redacted", "private")
SECTION_ORDER = ("human_check", "keep", "merge", "reject")
SEVERITY = ("minor", "major", "critical")
CONFIDENCE = ("high", "medium", "low")
OPEN_QUESTION_HEAD = "열린 질문"
OWNER_CONFIRM_NOTE = "원문에서는 소유자의 직접 발언을 확인하지 못했고, 소유자가 목록에서 자신의 결정이라고 확인했다."
VALUE_FIELDS = ("scope", "rationale", "confidence", "severity", "root_cause", "owner_confirmed")
SHARED_FIELDS = ("rationale", "confidence", "severity", "root_cause")
REQUIRED = {"user-decision": ("rationale",), "agent-decision": ("rationale", "confidence"),
            "issue-note": ("severity",), "trouble-shooting": ("root_cause",)}
JSON_LINE_SEPS = {"\u2028": "\\u2028", "\u2029": "\\u2029", "\x85": "\\u0085"}


class StoreError(SystemExit):
    """사용자에게 그대로 보여 줄 오류. 종료 코드 1."""

    def __init__(self, msg):
        super().__init__(f"[ERROR] {msg}")


# ─── 시각 ───────────────────────────────────────────────────

def now_utc():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def iso(t):
    return t.strftime(TS_FMT)


def parse_ts(s):
    if not isinstance(s, str):
        return None
    try:
        return dt.datetime.strptime(s, TS_FMT).replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return None


def quote_alive(rec, now):
    """created_at 이 없거나 잘못되었으면 기한 지난 것으로 본다."""
    created = parse_ts(rec.get("created_at"))
    return created is not None and now < created + dt.timedelta(days=QUOTE_DAYS)


# ─── 경로·권한 ─────────────────────────────────────────────

def _worktree_above(p):
    for q in [p, *p.parents]:
        if (q / ".git").exists():   # worktree 에서는 .git 이 파일이다
            return q
    return None


def store_root(override=None, create=True):
    raw = override or os.environ.get(STORE_ENV) or DEFAULT_STORE
    p = Path(raw).expanduser()
    if not p.is_absolute():
        raise StoreError("보관소 경로는 절대 경로여야 한다")
    if p.is_symlink():
        raise StoreError(f"보관소 경로가 심볼릭 링크다: {p}")
    root = p.resolve()
    wt = _worktree_above(root)
    if wt is not None:
        raise StoreError(f"보관소는 git 작업 트리 밖이어야 한다(작업 트리: {wt})")
    if tr.REPO_ROOT in [root, *root.parents]:
        raise StoreError("보관소는 저장소 안에 둘 수 없다")
    if create:
        root.mkdir(parents=True, exist_ok=True)
        os.chmod(root, 0o700)
    return root


def store_path(root, path):
    """보관소 아래 경로만 받는다. 중간에 심볼릭 링크가 끼면 거부한다."""
    p = Path(path).expanduser()
    if not p.is_absolute():
        raise StoreError(f"보관소 파일 경로는 절대 경로여야 한다: {path}")
    if ".." in p.parts:
        raise StoreError(f"보관소 파일 경로에 .. 를 쓸 수 없다: {path}")
    # 부모 폴더는 풀어서 비교한다(macOS 의 /tmp → /private/tmp 같은 시스템 링크). 마지막 이름은 그대로 둔다.
    p = p.parent.resolve() / p.name
    try:
        rel = p.relative_to(root)
    except ValueError:
        raise StoreError(f"보관소 아래 경로여야 한다(보관소: {root}): {path}")
    cur = root
    for part in rel.parts:
        cur = cur / part
        if cur.is_symlink():
            raise StoreError(f"보관소 안에 심볼릭 링크 경로가 있다: {cur}")
    return cur


def record_file_path(root, path):
    """인용이 담기는 파일의 경로. 보관소 맨 위, 이름이 .jsonl 이고 원장·목록 파일이 아니어야 한다.
    하위 폴더나 다른 확장자는 받지 않는다. 그래야 prune 이 인용 파일을 빠짐없이 본다."""
    p = store_path(root, path)
    if p.parent != root:
        raise StoreError(f"인용 파일은 보관소 맨 위에만 둔다(하위 폴더는 거부): {path}")
    if p.suffix != ".jsonl" or p.name in (LEDGER, MANIFEST):
        raise StoreError(f"인용 파일 이름은 보관소 안의 *.jsonl 이어야 한다: {p.name}")
    return p


def _open_private(path, flags):
    fd = os.open(path, flags | os.O_NOFOLLOW, 0o600)
    return os.fdopen(fd, "a" if flags & os.O_APPEND else "w", encoding="utf-8", newline="")


def dumps_line(obj):
    """한 줄 JSON. 줄 바꿈으로 읽히는 세 글자는 JSON 이스케이프로 바꾼다(문자열 안에서만 나오므로 뜻이 같다)."""
    s = json.dumps(obj, ensure_ascii=False)
    for ch, esc in JSON_LINE_SEPS.items():
        s = s.replace(ch, esc)
    return s + "\n"


def append_jsonl(path, obj):
    with _open_private(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND) as f:
        f.write(dumps_line(obj))


def replace_jsonl(path, objs):
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    with _open_private(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC) as f:
        for o in objs:
            f.write(dumps_line(o))
    os.replace(tmp, path)


def read_jsonl(path):
    """바이트로 읽고 b"\\n" 으로만 나눈다. 인용 안의 U+2028 등에서 줄이 갈라지지 않는다."""
    path = Path(path)
    if not path.exists():
        return []
    if path.is_symlink():
        raise StoreError(f"심볼릭 링크 파일은 읽지 않는다: {path}")
    out = []
    for n, raw in enumerate(path.read_bytes().split(b"\n"), 1):
        if not raw.strip():
            continue
        try:
            out.append(json.loads(raw.decode("utf-8")))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise StoreError(f"{path.name} {n}행을 읽을 수 없다(JSON 아님)")
    return out


# ─── 인용 자르기·저장 형식 ─────────────────────────────────

KEEP_TOP = ("cand_id", "kind", "summary", "provider", "confidence", "status", "created_at", "review", "batch")


def trim_record(rec):
    """보관 형식. 인용은 200자 이하, 앞뒤 글과 파일 경로·세션 ID 는 뺀다. 판정·화자·결정자는 그대로 둔다."""
    out = {k: rec[k] for k in KEEP_TOP if k in rec}
    out["summary"] = str(out.get("summary") or "")[:300]
    out["speaker"] = [{"turn_key": s.get("turn_key"), "actor": s.get("actor"), "via": s.get("via")}
                      for s in rec.get("speaker") or [] if isinstance(s, dict)]
    d = rec.get("decider") or {}
    out["decider"] = {"kind": d.get("kind"), "actor": d.get("actor"), "evidence_ref": d.get("evidence_ref")}
    ev = []
    for e in rec.get("evidence") or []:
        if not isinstance(e, dict):
            continue
        q = e.get("quote")
        truncated = bool(e.get("quote_truncated"))
        if q is not None:
            q = str(q)
            if len(q) > tr.QUOTE_MAX:
                truncated = True
            if truncated and not q.endswith("…"):
                q = q[: tr.QUOTE_MAX - 1] + "…"   # 표시 한 글자를 포함해 200자 이하
        ev.append({"turn_key": e.get("turn_key"), "ref": e.get("ref"), "line": e.get("line"),
                   "provider": rec.get("provider"), "quote": q,
                   "quote_verified": e.get("quote_verified") is True, "quote_truncated": truncated})
    out["evidence"] = ev
    created = parse_ts(out.get("created_at"))
    out["quote_expires_at"] = iso(created + dt.timedelta(days=QUOTE_DAYS)) if created else None
    return out


def stamp_and_trim(rec, now=None):
    """추출 시점에 만든 시각(created_at)을 붙인다. 이미 있으면 그대로 둔다(검토 단계에서 기한을 다시 세지 않는다)."""
    rec = dict(rec)
    if not rec.get("created_at"):
        rec["created_at"] = iso(now or now_utc())
    return trim_record(rec)


def write_records(path, recs):
    """후보 파일을 보관 형식으로 쓴다(600, 심볼릭 링크 거부). path 는 record_file_path 로 받은 경로여야 한다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    if path.exists():
        path.unlink()
    for r in recs:
        append_jsonl(path, trim_record(r))   # 만든 시각은 추출 때 정해진 값을 그대로 둔다(다시 세지 않는다)


def expire_quotes(recs, now):
    """기한이 지난 인용을 뺀 사본을 돌려준다. 읽는 쪽은 이것만 쓴다."""
    out, n = [], 0
    for r in recs:
        r = json.loads(json.dumps(r))
        if not quote_alive(r, now):
            for e in r.get("evidence") or []:
                if e.get("quote"):
                    n += 1
                e["quote"] = None
                e["quote_expired"] = True
        out.append(r)
    return out, n


def _expiry_notice(n):
    if n:
        print(f"[알림] 기한(30일)이 지난 인용 {n}건은 읽지 않았다. prune 미리 보기로 확인하고 --apply 로 지울 수 있다.",
              file=sys.stderr)


# ─── 보관소 읽기·쓰기 ─────────────────────────────────────────

def _key(rec):
    refs = "|".join(str(e.get("ref") or "") for e in rec.get("evidence") or [])
    return hashlib.sha256(f"{rec.get('kind')}|{rec.get('cand_id')}|{refs}".encode("utf-8")).hexdigest()[:12]


def add_reviewed(root, path, now=None):
    """검토가 끝난 파일(review --out 으로 만든 것)을 보관소에 더한다. 같은 키는 한 번만 더한다.
    합침 대상의 번호(merge_to_sid)는 이 파일 안의 후보를 가리키고, 같은 키로 건너뛴 후보는 기존 번호를 쓴다."""
    now = now or now_utc()
    src = record_file_path(root, path)
    if not src.exists():
        raise StoreError(f"검토 결과 파일이 없다: {src.name}")
    batch = "B" + hashlib.sha256(src.read_bytes()).hexdigest()[:8]
    existing = read_jsonl(root / CANDS)
    by_key = {r.get("key"): r["sid"] for r in existing}
    nxt = max([r.get("sid", 0) for r in existing] or [0]) + 1
    plan, no_ref = [], 0
    for rec in read_jsonl(src):
        rec = trim_record(dict(rec, batch=batch))
        if not rec.get("evidence") or any(not e.get("ref") for e in rec["evidence"]):
            no_ref += 1
            continue
        k = _key(rec)
        if k in by_key:
            plan.append((rec, k, by_key[k], False))
            continue
        by_key[k] = nxt
        plan.append((rec, k, nxt, True))
        nxt += 1
    cid_sid = {}
    for rec, _k, sid, _new in plan:
        cid_sid.setdefault(rec["cand_id"], sid)
    added = skipped = 0
    for rec, k, sid, new in plan:
        if not new:
            skipped += 1
            continue
        mt = (rec.get("review") or {}).get("merge_to")
        append_jsonl(root / CANDS, dict(rec, key=k, sid=sid, stored_at=iso(now),
                                        merge_to_sid=cid_sid.get(mt) if mt else None))
        added += 1
    return {"added": added, "skipped_same_key": skipped, "refused_no_ref": no_ref, "batch": batch}


def load(root, now=None):
    now = now or now_utc()
    recs = read_jsonl(root / CANDS)
    recs, n = expire_quotes(recs, now)
    _expiry_notice(n)
    return recs


def ledger_state(root):
    sel, written = {}, {}
    for ev in read_jsonl(root / LEDGER):
        a, sid = ev.get("action"), ev.get("sid")
        if a == "select":
            sel[sid] = True
        elif a == "unselect":
            sel[sid] = False
        elif a == "written":
            written[sid] = ev.get("wm_id")
    return sel, written


def _ledger(root, **ev):
    append_jsonl(root / LEDGER, dict(ev, at=iso(now_utc())))


# ─── 목록 ────────────────────────────────────────────────────

def decider_label(r):
    k = (r.get("decider") or {}).get("kind")
    if k == "owner":
        return "소유자(직접)" if _owner_direct(r) else "소유자(전달)"
    if k == "agent":
        return "에이전트"
    return "불명"


def kind_label(r):
    if r.get("kind") == "decision":
        return f"decision · 결정자: {decider_label(r)}"
    return str(r.get("kind"))


def _final(r):
    return (r.get("review") or {}).get("final")


def _bigrams(s):
    s = re.sub(r"\s+", "", str(s or ""))
    return {s[i:i + 2] for i in range(len(s) - 1)}


def similar_clusters(items, threshold=0.5):
    """같은 종류 안에서 요약 글자 두 글자 조각의 겹침으로 비슷한 것끼리 나란히 묶는다(표시용)."""
    clusters = []
    for r in items:
        bg = _bigrams(r.get("summary"))
        for c in clusters:
            g = _bigrams(c[0].get("summary"))
            if g and bg and len(g & bg) / len(g | bg) >= threshold:
                c.append(r)
                break
        else:
            clusters.append([r])
    return clusters


def list_text(recs, sel, written):
    def tag(r):
        s = r["sid"]
        marks = []
        if sel.get(s):
            marks.append("선택")
        if written.get(s):
            marks.append(f"기록됨 {written[s]}")
        return f" ({', '.join(marks)})" if marks else ""

    def target(r):
        s = r.get("merge_to_sid")        # 저장 시점에 정한 목록 번호(후보 ID 가 아니다)
        if s is not None:
            return f"#{s}"
        return f"(목록에 없음: {(r.get('review') or {}).get('merge_to') or '?'})"

    lines = ["# 기록 후보 목록", ""]
    by = {k: [] for k in SECTION_ORDER}
    for r in sorted(recs, key=lambda r: r["sid"]):
        by.setdefault(_final(r), []).append(r)

    human = by["human_check"]
    lines.append(f"## 사람 확인 ({len(human)})")
    for reason in sorted({(r.get("review") or {}).get("reason") or "" for r in human}):
        lines.append(f"### 사유: {reason or '(없음)'}")
        for r in [x for x in human if ((x.get("review") or {}).get("reason") or "") == reason]:
            lines.append(f"- #{r['sid']} [{kind_label(r)}] {r.get('summary', '')}{tag(r)}")
    if not human:
        lines.append("(없음)")

    keep = by["keep"]
    lines += ["", f"## 남김 ({len(keep)})"]
    for kind in tr.KINDS:
        items = [r for r in keep if r["kind"] == kind]
        if not items:
            continue
        lines.append(f"### {kind}")
        for cl in similar_clusters(items):
            for i, r in enumerate(cl):
                mark = "  ↳ 비슷함: " if i else "- "
                who = f" [결정자: {decider_label(r)}]" if kind == "decision" else ""
                lines.append(f"{mark}#{r['sid']}{who} {r.get('summary', '')}{tag(r)}")

    merged = by["merge"]
    lines += ["", f"## 합침 ({len(merged)})"]
    for r in merged:
        lines.append(f"- #{r['sid']} → {target(r)} [{kind_label(r)}] {r.get('summary', '')}{tag(r)}")

    rej = by["reject"]
    lines += ["", f"## 버림 ({len(rej)})"]
    for reason in sorted({(r.get("review") or {}).get("reason") or "" for r in rej}):
        lines.append(f"### 사유: {reason or '(없음)'}")
        for r in [x for x in rej if ((x.get("review") or {}).get("reason") or "") == reason]:
            lines.append(f"- #{r['sid']} [{kind_label(r)}] {r.get('summary', '')}{tag(r)}")
    return "\n".join(lines) + "\n"


# ─── 선택 ────────────────────────────────────────────────────

def parse_ids(text):
    """쉼표로 적은 정수 ID 만 받는다. 모두·범위·와일드카드·빈 입력은 거부한다."""
    if text is None or not str(text).strip():
        raise StoreError("선택할 ID 를 쉼표로 적는다(예: 3,5)")
    parts = [p.strip() for p in str(text).split(",")]
    for p in parts:
        if not re.fullmatch(r"[1-9][0-9]*", p):
            raise StoreError(f"ID 형식 오류: {p!r} (정수 ID 를 쉼표로만 적는다. 모두·범위·* 는 쓰지 않는다)")
    return sorted({int(p) for p in parts})


def select(root, ids_text, on=True):
    known = {r["sid"] for r in read_jsonl(root / CANDS)}
    ids = parse_ids(ids_text)
    missing = [i for i in ids if i not in known]
    if missing:
        raise StoreError(f"없는 ID 가 있어 아무것도 바꾸지 않았다: {missing}")
    for sid in ids:
        _ledger(root, sid=sid, action="select" if on else "unselect")
    return ids


# ─── 기록 쓰기 ───────────────────────────────────────────────

def wm_node_candidates(explicit=None):
    """wm_node.py 후보 순서: --wm-node → UUG_WM_NODE → 설치된 스킬(~/.claude, ~/.codex) → 같은 스킬 폴더의 이웃 → 모노레포 경로.
    반환: [(경로, 출처)]. 존재 여부는 호출하는 쪽이 본다."""
    rel = Path("scripts") / "wm_node.py"
    out = []
    if explicit:
        out.append((Path(explicit).expanduser(), "--wm-node"))
    if os.environ.get(WM_NODE_ENV):
        out.append((Path(os.environ[WM_NODE_ENV]).expanduser(), f"환경변수 {WM_NODE_ENV}"))
    home = Path.home()
    out.append((home / ".claude" / "skills" / "mso-work-memory" / rel, "설치된 스킬(~/.claude)"))
    out.append((home / ".codex" / "skills" / "mso-work-memory" / rel, "설치된 스킬(~/.codex)"))
    out.append((tr.SKILL_DIR.parent / "mso-work-memory" / rel, "같은 스킬 폴더의 이웃"))
    mono = Path("00_multi-swarm-orchestrator/repository-test/skills/mso-work-memory") / rel
    out += [(p / mono, "모노레포 경로(마지막 순서)") for p in tr.SKILL_DIR.parents]
    return out


def find_wm_node(explicit=None):
    """(경로, 출처, 시도한 경로 목록). 찾지 못하면 오류.
    --wm-node 나 UUG_WM_NODE 로 준 경로가 없으면 다른 것으로 넘어가지 않고 바로 오류를 낸다."""
    if explicit:
        p = Path(explicit).expanduser()
        if not p.is_file():
            raise StoreError(f"--wm-node 경로에 파일이 없다: {p}")
        return p.resolve(), "--wm-node", [f"{p} (--wm-node)"]
    env = os.environ.get(WM_NODE_ENV)
    if env:
        p = Path(env).expanduser()
        if not p.is_file():
            raise StoreError(f"{WM_NODE_ENV} 경로에 파일이 없다: {p}")
        return p.resolve(), f"환경변수 {WM_NODE_ENV}", [f"{p} (환경변수)"]
    tried = []
    for cand, source in wm_node_candidates(None):
        tried.append(f"{cand} ({source})")
        if cand.is_file():
            return cand.resolve(), source, tried
    raise StoreError("wm_node.py 를 찾지 못했다. --wm-node 나 UUG_WM_NODE 로 지정한다. 시도: " + "; ".join(tried))


def wm_scope_vocab(node):
    """대상 wm_node 의 new --help 에서 --scope 어휘를 읽는다. 읽지 못하면 오류(추측하지 않는다)."""
    r = subprocess.run([sys.executable, str(node), "new", "--help"], capture_output=True, text=True)
    m = re.search(r"--scope \{([^}]*)\}", r.stdout + r.stderr)
    if not m:
        raise StoreError("wm_node 의 scope 어휘를 읽지 못해 아무것도 쓰지 않았다")
    return {x.strip() for x in m.group(1).split(",") if x.strip()}


def _pending(root):
    """선택되었고 아직 기록되지 않은 번호."""
    sel, written = ledger_state(root)
    return sorted(sid for sid, on in sel.items() if on and sid not in written)


def target_workmem(target):
    p = Path(target).expanduser().resolve()
    if (p / "schema.yaml").is_file():
        return p
    w = p / "agent-context" / "work-memory"
    if (w / "schema.yaml").is_file():
        return w
    raise StoreError(f"대상 저장소에 work-memory(schema.yaml)가 없다: {target}")


def key_in_target(workmem, key):
    needle = f"후보 키: {key}"
    for f in workmem.rglob("*"):
        if f.is_file() and f.suffix in (".nt", ".jsonl") and not f.is_symlink():
            if needle in f.read_text(encoding="utf-8", errors="ignore"):
                return True
    return False


def _blank(v):
    return v is None or v == "" or v == []


def _has(v):
    return v is not None and str(v).strip() != ""


def _desc(summary):
    s = (summary or "").strip()
    return s if len(s) <= DESC_MAX else s[: DESC_MAX - 1] + "…"


def _owner_direct(r):
    d = r.get("decider") or {}
    owner_keys = {s.get("turn_key") for s in r.get("speaker") or [] if s.get("actor") == "owner"}
    return d.get("kind") == "owner" and d.get("evidence_ref") in owner_keys


def q6_verdict(r):
    """승인 주장 검토(q6)의 판정. 모델을 부르지 않았거나 점검이 없으면 None."""
    m = (r.get("review") or {}).get("model") or {}
    v = (m.get("q6") or {}).get("v")
    return v if v in ("pass", "fail", "unsure") else None


def target_type(r, vals):
    """후보 종류와 소유자 값으로 기록 타입을 정한다.
    반환 (타입, 본문 머리 문구, 본문 추가 문구, 거부 사유). 거부 사유가 있으면 타입은 None.
    순서: 소유자 직접 발언 → owner_confirmed(소유자가 목록에서 자기 결정이라고 확인) → 에이전트 결정은 q6 pass 일 때만.
    owner_confirmed 는 소유자가 그 번호를 직접 확인했을 때만 쓴다. 에이전트의 판단을 소유자 결정으로 옮기지 않는다."""
    kind = r.get("kind")
    d = r.get("decider") or {}
    if kind == "issue":
        return "issue-note", None, None, None
    if kind == "open_question":
        return "issue-note", OPEN_QUESTION_HEAD, None, None
    if kind == "resolution":
        return "trouble-shooting", None, None, None
    if kind != "decision":
        return None, None, None, f"0.3.0 에 기록 종류가 없다: {kind}"
    if _owner_direct(r):
        return "user-decision", None, None, None
    if vals.get("owner_confirmed") is True:
        return "user-decision", None, OWNER_CONFIRM_NOTE, None
    if d.get("kind") == "agent":
        v = q6_verdict(r)
        if v == "pass":
            return "agent-decision", None, None, None
        return None, None, None, (f"에이전트 결정이고 승인 주장 검토(q6)가 통과하지 않았다(q6: {v or '없음'}). "
                                  "소유자 결정이 맞으면 --values 에 owner_confirmed: true 를 쓴다. 아니면 기록하지 않는다.")
    if d.get("kind") == "owner":
        return None, None, None, ("소유자 결정이라고 전해졌지만 원문에서 소유자의 직접 발언을 확인하지 못했다. "
                                  "소유자가 목록에서 자신의 결정이라고 확인했다면 owner_confirmed: true 를 쓴다. 아니면 기록하지 않는다.")
    return None, None, None, ("결정자가 불명이다. 소유자가 목록에서 자신의 결정이라고 확인했다면 owner_confirmed: true 를 쓴다. "
                              "아니면 기록하지 않는다.")


def load_values(path, selected_sids):
    """번호별 값 파일. 최상위 키는 번호 문자열, 값은 VALUE_FIELDS 만 받는다. 하나라도 틀리면 전체를 거부한다."""
    p = Path(path).expanduser()
    if not p.is_absolute() or not p.is_file():
        raise StoreError(f"--values 파일이 없다(절대 경로): {path}")
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        raise StoreError("--values 파일이 JSON 이 아니다")
    if not isinstance(data, dict):
        raise StoreError('--values 최상위는 {"번호": {...}} 형식이어야 한다')
    out = {}
    for k, v in data.items():
        if not re.fullmatch(r"[1-9][0-9]*", str(k)):
            raise StoreError(f"--values 의 키는 후보 번호여야 한다: {k!r}")
        sid = int(k)
        if sid not in selected_sids:
            raise StoreError(f"--values 의 번호 #{sid} 은 선택되지 않았다(select 로 고른 번호만 쓴다)")
        if not isinstance(v, dict):
            raise StoreError(f"--values #{sid} 은 객체여야 한다")
        bad = [f for f in v if f not in VALUE_FIELDS and f not in ("kind", "summary")]
        if bad:
            raise StoreError(f"--values #{sid} 에 모르는 항목: {bad}")
        if "owner_confirmed" in v and not isinstance(v["owner_confirmed"], bool):
            raise StoreError(f"--values #{sid} 의 owner_confirmed 는 true 또는 false 여야 한다")
        if "scope" in v and (not isinstance(v["scope"], list) or not all(isinstance(x, str) for x in v["scope"])):
            raise StoreError(f"--values #{sid} 의 scope 는 문자열 목록이어야 한다")
        for f in ("rationale", "confidence", "severity", "root_cause"):
            if f in v and v[f] is not None and not isinstance(v[f], str):
                raise StoreError(f"--values #{sid} 의 {f} 는 문자열이어야 한다")
        out[sid] = {f: val for f, val in v.items() if f not in ("kind", "summary")}
    return out


def values_template(root, recs, sids):
    """번호별 값 틀(보관소 안 values.json, 600). 인용은 담지 않는다. 비워 둔 값은 소유자가 채운다."""
    out = store_path(root, str(root / VALUES_FILE))
    if out.exists():
        raise StoreError(f"{VALUES_FILE} 이 이미 있다. 소유자가 채운 값을 덮어쓰지 않는다. 옮기거나 지운 뒤 다시 만든다")
    by = {r["sid"]: r for r in recs}
    data = {}
    for sid in sorted(sids):
        r = by.get(sid)
        if r is None:
            raise StoreError(f"없는 번호: {sid}")
        data[str(sid)] = {"kind": r.get("kind"), "summary": _desc(r.get("summary")), "scope": [],
                          "rationale": "", "confidence": "", "severity": "", "root_cause": "",
                          "owner_confirmed": False}
    with _open_private(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC) as f:
        f.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return out


def plan_writes(root, workmem, selected, opts):
    """선택된 후보마다 기록 계획을 만든다. 반환 (계획, 거부, 건너뜀).
    opts: target(str), wm_node(Path), shared(dict), values(dict: sid → dict)."""
    recs = {r["sid"]: r for r in read_jsonl(root / CANDS)}
    _, written = ledger_state(root)
    plans, refusals, skipped = [], [], []
    shared, per = opts.get("shared") or {}, opts.get("values") or {}
    for sid in selected:
        r = recs.get(sid)
        if r is None:
            refusals.append((sid, "보관소에 없는 번호"))
            continue
        if sid in written:
            skipped.append((sid, f"이미 기록됨({written[sid]})"))
            continue
        review = r.get("review") or {}
        if review.get("mask") or review.get("reason") in MASKED_REASONS:
            refusals.append((sid, "가려진(비공개) 후보는 기록하지 않는다"))
            continue
        per_sid = {f: v for f, v in per.get(sid, {}).items() if not _blank(v)}   # 틀의 빈 값은 공통 값을 덮지 않는다
        vals = dict(shared, **per_sid)
        rtype, head, note, why = target_type(r, vals)
        if why:
            refusals.append((sid, why))
            continue
        scope = list(vals.get("scope") or [])
        given = {f: vals.get(f) for f in SHARED_FIELDS}
        vocab = opts.get("scope_vocab")
        if vocab is not None and any(x not in vocab for x in scope):
            refusals.append((sid, f"scope 는 대상 어휘에 있어야 한다: {', '.join(sorted(vocab))}"))
            continue
        texts = [v for v in given.values() if isinstance(v, str)] + scope
        if any(t.startswith("-") for t in texts):
            refusals.append((sid, "값이 -로 시작해 인자로 잘못 읽힐 수 있다. 거부한다"))
            continue
        missing = [f for f in REQUIRED[rtype] if not _has(given[f])]
        if not scope or not all(_has(s) for s in scope):
            missing.insert(0, "scope")
        if missing:
            refusals.append((sid, f"{rtype} 에 필요한 값이 없다: {', '.join(missing)} (소유자가 정한다. 추측하지 않는다)"))
            continue
        if _has(given["severity"]) and given["severity"] not in SEVERITY:
            refusals.append((sid, f"severity 는 {'|'.join(SEVERITY)} 중 하나여야 한다"))
            continue
        if _has(given["confidence"]) and given["confidence"] not in CONFIDENCE:
            refusals.append((sid, f"confidence 는 {'|'.join(CONFIDENCE)} 중 하나여야 한다"))
            continue
        key = _key(r)
        if key_in_target(workmem, key):
            skipped.append((sid, f"대상 저장소에 이미 있음(후보 키 {key})"))
            continue
        d = r.get("decider") or {}
        refs = ", ".join(str(e.get("ref")) for e in r.get("evidence") or [])
        actors = ", ".join(sorted({str(s.get("actor")) for s in r.get("speaker") or []}))
        body = r.get("summary", "") if head is None else f"{head}\n{r.get('summary', '')}"
        if note:
            body += f"\n{note}"
        content = (f"{body}\n\n후보 키: {key}\n원문 위치: {refs}\n"
                   f"화자: {actors}; 결정자: {d.get('kind')}\n(원문 인용은 기록하지 않았다.)")
        argv = [sys.executable, str(opts["wm_node"]), "new", rtype, f"--repo={opts['target']}",
                f"--description={_desc(r.get('summary'))}", f"--content={content}",
                f"--author={'user' if rtype == 'user-decision' else 'agent'}", "--tags=record-candidate"]
        argv += [f"--scope={s}" for s in scope]
        if rtype in ("user-decision", "agent-decision"):
            argv.append(f"--meta=rationale={given['rationale']}")
        if rtype == "agent-decision":
            argv.append(f"--meta=confidence={given['confidence']}")
        if rtype == "issue-note":
            argv.append(f"--meta=severity={given['severity']}")
        if rtype == "trouble-shooting":
            argv += [f"--meta=root_cause={given['root_cause']}", f"--meta=resolution={_desc(r.get('summary'))}"]
        plans.append({"sid": sid, "key": key, "type": rtype, "argv": argv, "scope": scope,
                      "description": _desc(r.get("summary")), "head": head, "note": note})
    return plans, refusals, skipped


def execute_writes(root, plans, opts):
    env = {k: v for k, v in os.environ.items() if k != "WORKMEM_DIR"}
    results = []
    for p in plans:
        _ledger(root, sid=p["sid"], action="write_pending", key=p["key"], type=p["type"])
        r = subprocess.run(p["argv"], capture_output=True, text=True, env=env, cwd=opts["target"])
        m = re.search(r"^\s*id=(\S+)", r.stdout, re.M)
        if r.returncode != 0 or not m:
            _ledger(root, sid=p["sid"], action="write_failed", key=p["key"], stderr=r.stderr[-300:])
            raise StoreError(f"기록 실패(#{p['sid']}): {r.stderr.strip()[-300:] or '출력에 id 없음'}. "
                             "그 앞까지는 기록되었고 나머지는 쓰지 않았다. 다시 실행하면 겹치지 않는다")
        wm_id = m.group(1)
        v = subprocess.run([sys.executable, str(opts["wm_node"]), "show", wm_id, f"--repo={opts['target']}"],
                           capture_output=True, text=True, env=env, cwd=opts["target"])
        if v.returncode != 0 or wm_id not in v.stdout:
            _ledger(root, sid=p["sid"], action="write_failed", key=p["key"], wm_id=wm_id)
            raise StoreError(f"기록 후 확인에 실패했다(#{p['sid']}, {wm_id}). 대상 저장소를 직접 확인한다")
        _ledger(root, sid=p["sid"], action="written", key=p["key"], wm_id=wm_id, type=p["type"])
        results.append((p["sid"], wm_id))
    return results


def validate_target(opts):
    """기록 뒤 대상 work-memory 전체를 wm_node.py validate 로 검사한다(종료 코드와 출력 끝부분)."""
    env = {k: v for k, v in os.environ.items() if k != "WORKMEM_DIR"}
    v = subprocess.run([sys.executable, str(opts["wm_node"]), "validate", str(opts["workmem"])],
                       capture_output=True, text=True, env=env, cwd=opts["target"])
    return v.returncode, (v.stdout + v.stderr).strip()[-400:]


# ─── 기한 정리 ───────────────────────────────────────────────

def new_raw_run(root, now=None):
    """모델 원출력을 둘 새 폴더(700). 생성 시각을 manifest 에 남긴다."""
    now = now or now_utc()
    name = now.strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
    raw_root = root / RAW
    raw_root.mkdir(parents=True, exist_ok=True)
    os.chmod(raw_root, 0o700)
    d = raw_root / name
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    append_jsonl(root / MANIFEST, {"kind": "raw-run", "path": f"{RAW}/{name}", "created_at": iso(now)})
    return d


def record_files(root):
    """인용이 담기는 파일: 보관소 맨 위의 .jsonl 가운데 원장·manifest 를 뺀 것(record_file_path 가 받는 것과 같다)."""
    return [f for f in sorted(root.glob("*.jsonl"))
            if f.name not in (LEDGER, MANIFEST) and not f.is_symlink() and f.is_file()]


def tmp_files(root):
    """replace_jsonl 이 중간에 끊겨 남긴 임시 파일(보관소 맨 위, 일반 파일)."""
    return [f for f in sorted(root.iterdir()) if TMP_RE.match(f.name) and not f.is_symlink() and f.is_file()]


def prune_plan(root, now=None):
    now = now or now_utc()
    files = {f: read_jsonl(f) for f in record_files(root)}
    to_clear = {f: [r for r in recs if not quote_alive(r, now)
                    and any(e.get("quote") for e in r.get("evidence") or [])] for f, recs in files.items()}
    done = {ev.get("path") for ev in read_jsonl(root / LEDGER) if ev.get("action") == "raw_pruned"}
    runs = []
    for m in read_jsonl(root / MANIFEST):
        if m.get("kind") != "raw-run" or m.get("path") in done:
            continue
        created = parse_ts(m.get("created_at"))
        if created is None or now >= created + dt.timedelta(days=QUOTE_DAYS):
            runs.append(m)
    return files, to_clear, runs, tmp_files(root)


def prune(root, now=None, apply=False):
    now = now or now_utc()
    files, to_clear, runs, tmps = prune_plan(root, now)
    n_clear = sum(len(v) for v in to_clear.values())
    run_files = []
    for m in runs:
        d = store_path(root, root / m["path"])
        if d.is_dir() and not d.is_symlink():
            run_files += [f for f in d.iterdir() if f.is_file() and not f.is_symlink()]
    print(f"인용 지움 예정: {n_clear}건 (대상 파일 {sum(1 for v in to_clear.values() if v)}개; 요약·원문 위치·판정은 남긴다)")
    print(f"임시 파일 지움 예정: {len(tmps)}개 (끊긴 쓰기가 남긴 것)")
    print(f"원출력 폴더 지움 예정: {len(runs)}개, 파일 {len(run_files)}개 (보관소 안의 이 도구가 만든 것만)")
    if not apply:
        print("미리 보기다. 실제로 지우려면 --apply 를 붙인다.")
        return 0
    for f, expired in to_clear.items():
        if not expired:
            continue
        ids = {id(r) for r in expired}
        out = []
        for r in files[f]:
            if id(r) in ids:
                r = json.loads(json.dumps(r))
                for e in r.get("evidence") or []:
                    e["quote"] = None
                    e["quote_expired"] = True
                r["quote_cleared_at"] = iso(now)
            out.append(r)
        replace_jsonl(f, out)
    for t in tmps:
        t.unlink()
    for m in runs:
        d = store_path(root, root / m["path"])
        if d.is_dir() and not d.is_symlink():
            for f in d.iterdir():
                if f.is_file() and not f.is_symlink():
                    f.unlink()
            if not any(d.iterdir()):
                d.rmdir()
        _ledger(root, action="raw_pruned", path=m["path"])
    _ledger(root, action="pruned", quotes=n_clear, tmp_files=len(tmps), raw_runs=len(runs))
    print("지웠다.")
    return 0


# ─── 명령 진입점 (transcript_record.main 에서 호출) ─────────────

def _shared_values(args):
    shared = {}
    for f in SHARED_FIELDS:
        v = getattr(args, f, None)
        if v is not None:
            shared[f] = v
    if args.scope:
        shared["scope"] = list(args.scope)
    return shared


def dispatch(args):
    root = store_root(getattr(args, "store", None))
    if args.cmd == "store-add":
        print(json.dumps(add_reviewed(root, args.reviewed), ensure_ascii=False))
        return 0
    if args.cmd == "list":
        recs = load(root)
        sel, written = ledger_state(root)
        print(list_text(recs, sel, written), end="")
        return 0
    if args.cmd == "show":
        recs = load(root)
        r = next((x for x in recs if x.get("sid") == args.sid), None)
        if r is None:
            raise StoreError(f"없는 번호: {args.sid}")
        print(f"#{r['sid']} [{kind_label(r)}] {r.get('summary', '')}")
        print(f"결정자: {(r.get('decider') or {}).get('kind')}, 화자: "
              f"{', '.join(sorted({str(s.get('actor')) for s in r.get('speaker') or []}))}")
        print(f"원문 위치: {', '.join(str(e.get('ref')) for e in r.get('evidence') or [])}")
        quotes = [e.get("quote") for e in r.get("evidence") or [] if e.get("quote")]
        print("인용: " + " / ".join(quotes) if quotes else "인용: (없음 또는 기한 지남)")
        return 0
    if args.cmd == "select":
        ids = select(root, args.ids, on=not args.off)
        print(json.dumps({"changed": ids, "selected": not args.off}, ensure_ascii=False))
        return 0
    if args.cmd == "values-template":
        sids = parse_ids(args.ids) if args.ids else _pending(root)
        if not sids:
            raise StoreError("틀을 만들 번호가 없다(--ids 로 적거나 먼저 select 한다)")
        out = values_template(root, load(root), sids)
        print(f"값 틀을 썼다: {out}")
        print("채울 항목: scope, rationale, confidence, severity, root_cause, owner_confirmed. 비워 둔 값은 기록하지 않는다.")
        return 0
    if args.cmd == "write":
        return _write(root, args)
    if args.cmd == "prune":
        return prune(root, apply=args.apply)
    raise StoreError(f"알 수 없는 명령: {args.cmd}")


def _write(root, args):
    target = Path(args.target_repo).expanduser().resolve()
    wm = target_workmem(target)
    selected = _pending(root)
    if not selected:
        print("기록할 선택이 없다. select 로 고른다(이미 기록된 번호는 세지 않는다).")
        return 0
    shared = _shared_values(args)
    if len(selected) > 1 and any(f in shared for f in SHARED_FIELDS):
        flags = ", ".join("--" + f.replace("_", "-") for f in SHARED_FIELDS if f in shared)
        raise StoreError(f"여러 건을 고를 때는 {flags} 를 공통으로 줄 수 없다. --values 파일로 번호별 값을 준다 "
                         "(scope 만 공통으로 줄 수 있다)")
    chosen = {sid for sid, on in ledger_state(root)[0].items() if on}   # 이미 기록된 번호의 값도 같은 파일에 있을 수 있다
    values = load_values(args.values, chosen) if args.values else {}
    node, source, _tried = find_wm_node(args.wm_node)
    opts = {"target": str(target), "workmem": wm, "wm_node": node, "shared": shared, "values": values,
            "scope_vocab": wm_scope_vocab(node)}
    plans, refusals, skipped = plan_writes(root, wm, selected, opts)
    print(f"대상 저장소: {target}")
    print(f"wm_node: {node} (출처: {source})")
    for p in plans:
        head = f" [{p['head']}]" if p["head"] else ""
        print(f"#{p['sid']} → {p['type']}{head}  {p['description']}  scope={','.join(p['scope'])}")
    for sid, why in skipped:
        print(f"#{sid} 건너뜀: {why}")
    for sid, why in refusals:
        print(f"#{sid} 거부: {why}")
    if not args.apply:
        print(f"미리 보기다({len(plans)}건). 실제로 쓰려면 --apply 를 붙인다.")
        return 1 if refusals else 0
    if refusals:
        print("거부된 후보가 있어 아무것도 쓰지 않았다.")
        return 1
    for sid, wm_id in execute_writes(root, plans, opts):
        print(f"#{sid} 기록: {wm_id}")
    if not plans:
        return 0
    code, out = validate_target(opts)
    print("validate: 통과" if code == 0 else f"validate: 실패\n{out}")
    return 0 if code == 0 else 1

# 기록 후보 보관소 (uug-pattern-analytics 0.3.0)

대화에서 뽑은 기록 후보를 저장소 밖에 두고, 소유자가 고른 것만 대상 저장소의 work-memory 에 쓰는 절차와 보관 규칙.

## 위치

- 기본: `~/.local/share/uug/record-candidates` (폴더 700, 파일 600). 환경변수 `UUG_RECORD_STORE` 또는 명령의 `--store` 로 바꾼다.
- git 작업 트리 안, 심볼릭 링크 경로, 상대 경로, `..` 를 거부한다.
- 인용이 담기는 파일(`--candidates`, `--out`, `store-add --reviewed`)은 **보관소 맨 위의 `*.jsonl`** 만 받는다. 하위 폴더나 다른 확장자는 거부한다. 그래야 기한 정리가 인용 파일을 빠짐없이 본다.
- 보관소 안의 파일 목록
  - `candidates.jsonl`: 후보(보관 형식). 번호(`sid`)와 키(`key`), 배치(`batch`, 검토 파일의 내용 해시)가 붙는다.
  - `ledger.jsonl`: 선택·해제·기록 시도·기록 완료 이벤트 (추가만 한다).
  - `manifest.jsonl`: 이 도구가 만든 원출력 폴더 목록과 만든 시각.
  - `values.json`: `values-template` 으로 만든 값 틀(인용 없음, 600).
  - `raw/<실행 시각>-<임의 값>/`: 모델 원출력(700). 실행마다 새로 만든다.
- JSONL 은 `"\n"` 으로만 나눈다. 인용에 U+2028·U+2029·U+0085 가 있어도 한 행이다. 쓸 때도 이 세 글자는 JSON 이스케이프로 적는다.

## 보관 형식 (무엇을 남기고 무엇을 뺀다)

| 항목 | 보관 |
|---|---|
| 종류, 요약, 판정(final·reason·merge_to 등), 화자·결정자 종류 | 남김 |
| 원문 위치(`ref`), 줄 번호, 제공자 | 남김 |
| 인용 | 200자 이하. 잘리면 `quote_truncated=true` 와 끝의 `…`. 30일 뒤 비운다 |
| 앞뒤 글(context), 파일 경로, 세션 ID | 남기지 않는다 |
| 만든 시각(`created_at`), 기한(`quote_expires_at`) | 추출 때 한 번 정한다. 검토에서 다시 세지 않는다 |

- 인용 검증은 자르기 전에 한다(검증 실패한 인용은 후보가 되지 않는다).
- 만든 시각이 없거나 잘못된 후보는 기한이 지난 것으로 본다.

## 기한 (30일)

- 읽는 명령(`list`·`show`·`write`·`review`)은 기한이 지난 인용을 빼고 읽는다. 뺀 건수는 표준 오류에 알린다.
- 검토(`review`)는 기한이 지난 인용을 모델에 주지 않는다. 그 후보는 사람 확인으로 보내고 사유를 `quote_expired` 로 적는다.
- `prune` 은 기한이 지난 인용을 비우고 원출력 폴더를 지운다. 요약·원문 위치·판정은 남는다.
  - 인용을 비우는 대상: 보관소 맨 위의 `*.jsonl` 전부(후보 목록, 추출·검토 결과 파일). 원장(`ledger.jsonl`)과 manifest 는 뺀다.
  - 끊긴 쓰기가 남긴 `<이름>.jsonl.<8자리 16진수>.tmp` 파일도 지운다.
  - 원출력은 manifest 에 적힌 이 도구의 폴더와 일반 파일만 지운다. 심볼릭 링크는 따라가지 않는다.
  - 기본은 미리 보기이고 `--apply` 일 때만 지운다.
  - 자동 실행(cron·훅)은 등록하지 않는다.

## 절차

1. `extract-segment` 또는 `extract`: 후보를 보관소 맨 위의 파일에 쓴다(`created_at` 이 붙는다).
2. `review --candidates <추출 파일> --out <검토 파일>`: 판정을 덧붙인다(규칙·프롬프트 v3 그대로). 사람 확인 목록에 수동 확인 항목도 든다.
3. `store-add --reviewed <검토 파일>`: 보관소 후보 목록에 더한다. 같은 키(종류·식별자·원문 위치)는 한 번만 더한다. 번호는 한 번 정해지면 바뀌지 않는다.
4. `list`: 사람 확인 → 남김 → 합침 → 버림. 남김은 종류별로 묶고 비슷한 것을 `↳` 로 나란히 보인다(표시만). 결정 줄에는 결정자(소유자(직접)·소유자(전달)·에이전트·불명)를 보인다. 합침은 `#번호 → #대상 번호` 로 보이고, 대상이 목록에 없으면 `(목록에 없음: …)` 이라고 쓴다. 버린 것도 번호로 고를 수 있다.
5. `select --ids 3,5`: 명시한 번호만 선택한다. `모두`·`all`·`*`·범위·빈 입력·없는 번호가 하나라도 있으면 아무것도 바꾸지 않고 실패한다.
6. (선택) `values-template`: 선택한 번호의 값 틀(`values.json`)을 보관소에 쓴다. 인용은 들어가지 않는다. 소유자가 값을 채운다. 이미 있는 파일은 덮어쓰지 않고 거부한다.
7. `write --target-repo <대상> [--values <값 파일>] [--scope …] --apply`: 기본은 미리 보기다. `--apply` 일 때만 쓴다.
   - 대상 저장소는 명시해야 한다. `--repo` 는 항상 넘기고, 상위 환경의 `WORKMEM_DIR` 은 쓰지 않는다.
   - 쓰는 도구는 mso-work-memory 의 `wm_node.py new` 다. 찾는 순서: `--wm-node` → 환경변수 `UUG_WM_NODE` → 설치된 스킬(`~/.claude/skills`, `~/.codex/skills`) → 이 스킬 폴더의 이웃 → 모노레포 경로(마지막). `--wm-node` 나 `UUG_WM_NODE` 로 준 경로에 파일이 없으면 다른 사본으로 넘어가지 않고 오류를 낸다. 미리 보기에 `wm_node: <경로> (출처: …)` 로 고른 것을 보인다.
   - 쓴 뒤 `wm_node.py show <id>` 로 확인하고 원장에 `written` 을 남긴다. 마지막으로 대상 work-memory 전체를 `wm_node.py validate` 로 검사한다.

## 값 파일 (`--values`)

- 최상위는 `{"번호": {...}}` 다. 키는 후보 번호 문자열이고 선택된 번호여야 한다.
- 항목은 `scope`(문자열 목록), `rationale`, `confidence`(high·medium·low), `severity`(minor·major·critical), `root_cause`, `owner_confirmed`(true·false)만 받는다. 모르는 항목·잘못된 형식·선택되지 않은 번호가 하나라도 있으면 명령 전체가 실패한다.
- `owner_confirmed: true` 는 **소유자가 목록에서 그 번호가 자신이 한 결정이라고 직접 확인했을 때만** 쓴다. "기록해도 된다"는 뜻이 아니다. 이 값은 소유자 결정이 맞다는 확인이고, 직접 발언이 없는 결정도 `user-decision` 으로 쓴다. 본문에 "원문에서는 소유자의 직접 발언을 확인하지 못했고, 소유자가 목록에서 자신의 결정이라고 확인했다."를 남긴다. 에이전트가 정한 결정에도 이 값을 쓰면 `user-decision` 이 되므로, 소유자가 실제로 정한 것일 때만 쓴다.
- 에이전트 결정의 `agent-decision` 조건은 결정자가 에이전트이고 승인 주장 검토(q6)가 `pass` 인 것이다. 처리 결과(남김·버림·합침·사람 확인)와 무관하다. q6 가 `fail`·`unsure` 이거나 점검이 없으면(기한 지난 인용, 모델 미호출) 거부한다. 소유자 결정이 맞으면 `owner_confirmed`, 아니면 기록하지 않는다.
- 기록되지 않은 선택이 여러 건이면 `--rationale`·`--confidence`·`--severity`·`--root-cause` 를 공통으로 줄 수 없다. 번호별 값은 `--values` 로 준다. `--scope` 는 공통으로 줄 수 있다. 공통 플래그는 기록되지 않은 선택이 1건일 때만 받는다.
- 틀의 빈 값(``, `[]`, `null`)은 공통 값을 덮지 않는다.
- 추측하지 않는다. 필요한 값이 빠지면 그 번호를 거부하고, 하나라도 거부되면 아무것도 쓰지 않는다. `--allow-incomplete` 는 없다.

## 기록 규칙 (write)

| 후보 종류 | 기록 타입 | 필요한 값 | 거부 조건 |
|---|---|---|---|
| decision, 소유자가 직접 말함 | user-decision (UD) | `scope`, `rationale` | — |
| decision, 결정자가 에이전트이고 q6 가 pass | agent-decision (AD) | `scope`, `rationale`, `confidence` | q6 가 fail·unsure 이거나 점검이 없으면 거부(소유자 결정이 맞으면 `owner_confirmed`) |
| decision, `owner_confirmed: true` (직접 발언 없음, 에이전트, 불명 모두) | user-decision (UD) | `scope`, `rationale`, `owner_confirmed: true` | — (소유자가 확인한 번호만) |
| decision, 소유자 결정이라고 전해졌지만 직접 발언 없음, 결정자 불명 | — | — | `owner_confirmed` 가 없으면 거부 |
| issue | issue-note (IN) | `scope`, `severity` (status 는 `open`) | — |
| open_question | issue-note (IN) | `scope`, `severity`. 본문 첫 줄은 `열린 질문` | 스키마와 맞지 않으면 만들지 않는다 |
| resolution | trouble-shooting (TS) | `scope`, `root_cause` (resolution 은 요약) | — |

- 가려진(비공개) 후보는 쓰지 않는다: `review.mask` 이거나 사유가 `secret_redacted`·`private` 이면 거부.
- 값이 `-` 로 시작하면 인자로 잘못 읽힐 수 있어 거부한다.
- `scope` 는 대상 `wm_node.py new --help` 의 `--scope` 어휘에 있어야 한다. 어휘를 읽지 못하면 아무것도 쓰지 않는다. 어휘 밖의 값은 미리 보기에서 거부되므로 쓰기 도중에 실패하지 않는다.
- `--tags=record-candidate` 를 붙인다(context pack 검색의 태그 교집합용).
- 같은 후보는 두 번 쓰지 않는다: 원장에 `written` 이 있거나, 대상 저장소 안에 `후보 키: <키>` 문자열이 이미 있으면 건너뛴다. 중간에 실패해도 다시 실행하면 이미 쓴 것은 건너뛰고 남은 것만 쓴다.
- 기록 내용에는 요약, 후보 키, 원문 위치, 화자·결정자 종류가 들어간다. 인용은 들어가지 않는다.

## 알려진 한계

- 한 작업 시험에서 정답 34건 가운데 27건만 추출됐다(7건 놓침). 점검은 그중 2건을 더 버렸다. 다른 작업에서는 아직 재지 않았다.
- `issue-note` 의 `severity`, `trouble-shooting` 의 `root_cause`, `agent-decision` 의 `confidence` 는 소유자가 `--values` 로 준다. 추출 결과에서 얻지 않는다.

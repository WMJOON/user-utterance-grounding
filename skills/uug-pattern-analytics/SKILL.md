---
name: uug-pattern-analytics
version: "0.3.0"
description: >
  사용자 발화/turns 패턴 탐지·분석. 발화를 uug-grounding 으로 분류해 intent 빈도·
  반복(워크플로우 패턴/마찰)을 측정하고 user-pattern(UP) 후보를 낸다. UP 는
  uug-user-memory 로 기록, grounding 최적화(trigger 정련) 신호로도 쓰인다.
  크로스-프로젝트 user 스코프. mso-conversation-analytics(turn 분석)·
  14_user-pattern-optimizer(발화 마이닝) 흡수 대상.
  다음 상황에서 사용한다: (1) 발화 모음에서 반복 워크플로우·마찰 탐지,
  (2) intent 사용 빈도 측정, (3) UP 후보 추출 → uug-user-memory 기록,
  (4) 트랜스크립트 발화별 타깃 태깅(원문 미저장)·tacit 키워드 분포(keyword_map)·작업어휘 빈도(vocab_map)·
  유사 발화 색인(zvec + EmbeddingGemma 2) — ug locate/infer 의 학습 산출물, (5) 추론 방식 LOO 평가.
---

# uug-pattern-analytics

발화/turns → 패턴. 크로스-프로젝트 **user 스코프** (MSO intent-레벨 측정·최적화는 `mso-intent-analytics` 별도 — 스코프 다름).

## CLI: `scripts/analyze.py` (MVP)

```bash
python3 scripts/analyze.py <utterances.jsonl>   # 각 줄 {"utterance":"..."} 또는 평문
python3 scripts/analyze.py -                     # stdin
```
- uug-grounding 의 `match_intent`(TTL lookup)로 각 발화 intent 분류 (팩 내 sibling 재사용).
- 산출: intent 빈도 + 반복(≥3) UP 후보. 기록은 uug-user-memory `wm_node new user-pattern`.

## CLI: `scripts/tag_targets.py` — 발화별 타깃 태깅

```bash
python3 scripts/tag_targets.py            # 증분 (Claude Code + Codex 트랜스크립트)
python3 scripts/tag_targets.py --rebuild  # projects.yaml 변경 후 전체 재태깅
python3 scripts/tag_targets.py --summary  # 집계만
```
- 발화 1건 = 1줄 → `workspace/utterance-targets.jsonl` (gitignore). **원문은 저장하지 않고** `ref`(file+id)만 남긴다.
- 신호 두 가지: `utterance_target`(발화 시점 intent·키워드) / `work_target`(그 턴에서 도구가 건드린 경로 → 레지스트리 루트 역해석). 최종 `target` 은 work 우선.
- `disagree=true` = 두 신호 불일치 → 과하게 넓은 키워드·트리거 정련 재료.
- `.gitmodules` 가 있는 엄브렐러 아래의 미등록 서브모듈은 `<umbrella>:<sub>` 로 분리 태깅 → 레지스트리 등록 후보.

## CLI: `scripts/transcript_record.py` — 대화 원문 → 기록 후보 → 소유자 선택 → work-memory (0.3.0)

원문에서 결정·이슈·해결 후보를 뽑아 **보관소**(저장소 밖)에 둔다. 소유자가 번호로 고른 것만 대상 저장소의 work-memory 에 쓴다. 자동 기록은 없다.
절차·보관 규칙은 [references/record-store.md](references/record-store.md).

```bash
# 추출 → 점검 → 보관소 추가 (모두 보관소 안 경로를 받는다; 기본 ~/.local/share/uug/record-candidates 또는 UUG_RECORD_STORE)
python3 scripts/transcript_record.py extract-segment --segment <구간 JSON> --candidates <보관소>/ext.jsonl [--call-model]
python3 scripts/transcript_record.py review --candidates <보관소>/ext.jsonl --out <보관소>/rev.jsonl [--segment <구간 JSON>] [--call-model]
python3 scripts/transcript_record.py store-add --reviewed <보관소>/rev.jsonl

# 고르기 (목록은 사람 확인 → 남김 → 합침 → 버림 순, 번호 고정)
python3 scripts/transcript_record.py list
python3 scripts/transcript_record.py show --sid 3          # 인용은 기한(30일) 안일 때만 보인다
python3 scripts/transcript_record.py select --ids 3,5      # 명시한 번호만. 모두·범위·* 는 거부한다
python3 scripts/transcript_record.py select --ids 5 --off

# 기록 (기본은 미리 보기, --apply 일 때만 쓴다). 번호별 값은 값 파일로 준다
python3 scripts/transcript_record.py values-template --ids 3,5          # 값 틀(<보관소>/values.json). 인용은 없다
python3 scripts/transcript_record.py write --target-repo <대상 저장소> --values <절대 경로 값 파일> [--scope repository]
python3 scripts/transcript_record.py write ... --apply                   # 끝에 대상 work-memory validate 까지 한다

# 기한 정리 (30일 지난 인용과 원출력 폴더. 기본은 미리 보기)
python3 scripts/transcript_record.py prune [--apply]
```
- 인용은 200자 이하로 자르고 잘렸다는 표시(`quote_truncated`)를 남긴다. 인용 검증은 자르기 전에 한다. 앞뒤 글(context)은 보관하지 않는다. 모델 원출력도 보관소 안 실행 폴더에 두고 같은 30일 규칙을 따른다.
- 기한이 지난 인용은 읽지도, 모델에 주지도 않는다(검토에서 사람 확인, 사유 `quote_expired`). 요약·원문 위치(ref)·판정은 남는다. 자동 정리는 등록하지 않는다.
- 판정 규칙과 프롬프트(v3)는 바뀌지 않았다. 목록은 종류별로 묶고 비슷한 남김 후보를 나란히 보여 줄 뿐이다.
- `write` 는 후보 종류별로 타입을 고른다: decision 은 소유자가 직접 말하면 `user-decision`, 결정자가 에이전트이고 승인 주장 검토(q6)가 pass 면 `agent-decision`(근거·확신도 필요; 처리 결과와 무관); issue 는 `issue-note`; resolution 은 `trouble-shooting`; open_question 은 `issue-note`(본문 첫 줄 "열린 질문"). 소유자 결정이라고 전해졌지만 직접 발언이 없으면 값 파일의 `owner_confirmed: true` 가 있을 때만 `user-decision` 으로 쓴다(본문에 그 사실을 남긴다). 소유자 확인 없이는 쓰지 않는다. 자세한 표는 [references/record-store.md](references/record-store.md).
- 값(scope, rationale, confidence, severity, root_cause)은 번호별 `--values` 파일로 준다. 기록되지 않은 선택이 여러 건이면 공통 플래그는 못 쓰고 scope 만 공통으로 쓸 수 있다. scope 는 대상 wm_node 의 어휘에 있어야 한다. 빠진 값은 추측하지 않고 그 번호를 거부한다. `--allow-incomplete` 는 없다.
- `write` 의 wm_node 는 `--wm-node` → `UUG_WM_NODE` → 설치된 스킬 → 이 스킬 폴더의 이웃 → 모노레포 경로 순서로 찾는다. 미리 보기에 고른 경로와 출처가 나온다. 명시한 경로(`--wm-node`, `UUG_WM_NODE`)가 없으면 오류다.
- 같은 후보는 두 번 쓰지 않는다(원장과 대상 저장소의 후보 키로 확인). 중간에 실패해도 다시 실행하면 겹치지 않는다. 기록에는 요약과 원문 위치만 들어가고 인용은 들어가지 않는다.
- 상태 파일(커서·큐·보관소)은 저장소 밖 경로만 받는다. `--call-model` 이 없으면 모델을 부르지 않고 실행 계획(argv)만 낸다.
- 화자 판정: `actor`(누가 말했나) 와 `decider`(누가 정했나) 를 나누고 `basis` 를 남긴다. 불명은 결정자를 비우고 UD 로 올리지 않는다. (판정 규칙 그대로: Orca 안내 블록·메일 머리글·orca:items 답·압축 요약·시스템 태그 처리.)
- 비밀값은 모델에 주기 전에 바꾼다. 인용에 마커가 남으면 후보 대신 `status=manual_check` 항목을 남기고, 검토 목록에는 사람 확인으로 나온다.
- 모델 호출: `claude -p --model claude-haiku-5-5 --tools "" --no-session-persistence --disable-slash-commands --strict-mcp-config --setting-sources ""`, 빈 임시 폴더에서 실행한다. 자식 프로세스에는 `MSO_TRANSCRIPT_RECORD_RUN=1` 을 넣고, 이 변수가 있으면 enqueue·extract 는 아무 일도 하지 않는다.
- 알려진 한계(한 작업 시험): 정답 34건 중 27건만 추출됐다(7건 놓침). 점검은 그중 2건을 더 버렸다. 한 작업만 시험했다. 일반화는 아직 주장하지 않는다.
- 테스트: `tests/test_transcript_record.py`, `tests/test_record_store.py`, `tests/test_record_write.py`, `tests/test_store_paths.py` (합성 데이터만. 기록 쓰기는 임시 저장소와 임시 가짜 대상 저장소에만 한다. 실제 wm_node 로 UD·AD·IN·TS·열린 질문을 쓰고 validate 까지 본다).

## CLI: `scripts/keyword_map.py` — 키워드 → 실제 작업 프로젝트 분포

```bash
python3 scripts/keyword_map.py   # workspace/keyword-map.json 생성 + 요약 (tag_targets.py 뒤에 실행)
```
- 키워드별 `explicit`(프로젝트 이름) / `exclusive`(한쪽으로 모임) / `ambiguous`(갈라짐) / `sparse`(관측 부족) 판정, `drift`=등록 소유자와 실제 top 불일치.
- 소비자: uug-grounding `ug.py locate` — ambiguous 면 clarify(추측 금지), 확정이면 대상 디렉토리 안내.


## CLI: `scripts/vocab_map.py` — 작업어휘 → 레포 적용 빈도 (v0.5.0)
```bash
python3 scripts/vocab_map.py          # workspace/vocab-term-map.json 생성 + 요약 (tag_targets.py 뒤에 실행)
python3 scripts/vocab_map.py --show   # 기존 맵 요약만
```
- `uug-grounding/taxonomy/vocab_terms.ttl` 의 작업어휘(리서치·정리·기록 등)가 어느 레포에서 얼마나 쓰였는지 센다. `share`=어휘가 쓰인 발화 중 그 레포 비율, `rate`=그 레포 발화 중 그 어휘 비율.
- **작업 신호(`target_via` 에 work)로 타깃이 정해진 발화만** 센다. 발화 키워드로만 정해진 타깃은 `projects.yaml` keywords 를 다시 세는 순환이라 제외한다.
- 원장에는 원문이 없으므로 `ref` 로 트랜스크립트를 다시 읽는다. 산출물에도 원문을 남기지 않는다(개념·프로젝트·건수만). 정리된 트랜스크립트는 세지 못한다 — 그때는 `tag_targets.py --rebuild` 로 원장을 다시 만든다.
- `ug.py infer` 의 C3(직전 레포에서 드문 업무면 다른 레포 추천)가 읽는다. 맵이 없으면 C3 는 판정 보류(None)로 기존 동작과 같다.
## CLI: `scripts/similar.py` — 유사 발화(zvec) 기반 후보 재정렬

```bash
# 1회 셋업 (zvec 은 Python ≥3.10, venv 는 iCloud 밖에)
python3.11 -m venv ~/.local/share/uug/venv
~/.local/share/uug/venv/bin/pip install zvec numpy pyyaml rdflib
V=~/.local/share/uug/venv/bin/python
$V scripts/similar.py index              # 타깃 확정 발화 색인 (증분, --rebuild)
$V scripts/similar.py query "<발화>" --candidates a,b
```
- 임베딩 EmbeddingGemma 2(768d, task=similarity). 2026-10-10 bge-m3(1024d)에서 교체했다. `paraphrase-multilingual-MiniLM` 은 한국어 요청문끼리 0.98 로 뭉쳐 부적합.
- 색인: `~/.local/share/uug/zvec-utterances` (머신 로컬). 벡터 + target/ref 만, 원문 없음.
- 실측(LOO, 모호 키워드 발화 62건): 후보 내 top1 69% (무작위 39%), 비중 ≥0.6·이웃 ≥2 이면 80%.
  → **자동 확정에 쓰지 않는다.** `ug.py locate --similar` 가 clarify 후보에 `★추천` 을 붙이는 용도.

## CLI: `scripts/eval_targets.py` — 추론 방식 비교 (LOO)

```bash
$V scripts/eval_targets.py --no-rerank   # knn / 연속성(prev) / 결합 비교
$V scripts/eval_targets.py               # + cross-encoder 리랭커 (bge-reranker-v2-m3, ~5분)
$V scripts/eval_targets.py --gate        # ug.py infer 넛지 규칙 재현 → 상태별 적중·넛지 비율
```
2026-09-27 결과(345건): 최빈값 32%, knn 49%, 리랭커 50%(이득 없음), 연속성 78%, 연속성→knn 폴백 77%(커버 ~100%).
→ 연속성이 주 신호, 유사 발화는 폴백·보강. 리랭커·ColBERT 는 보류.
- 임베딩은 상주 서버(launchd `ai.localagent.embed`, 텍스트 타워만 542MB)의 OpenAI 호환 API를 쓴다. URL은 `UUG_EMBED_URL` → 머신 로컬 `~/.local/share/uug/embedding-url` → 기본 `http://127.0.0.1:1235/v1/embeddings` 순서로 선택한다. 서버가 없는 기기(맥북)는 `embedding-url` 로 다른 기기를 가리키거나 같은 서비스를 설치한다.
- 유사도 임계값 `MIN_SIM`=0.86(환경변수 `UUG_MIN_SIM`). EmbeddingGemma 2 는 코사인이 전반적으로 높아 bge-m3 의 0.55 를 그대로 쓰면 아무것도 거르지 않는다. 347건 LOO 로 보정했고 bge-m3 와 동등한 수준(`prev→knn` 78% vs 77%, 모호 키워드 84% vs 77%, 대신 모호 커버 31/36)이다 — 같은 데이터에서 고른 값이라 개선으로 주장하지 않는다. 임베딩 모델을 바꾸면 색인을 `--rebuild` 하고 임계값을 다시 잰다(차원이 달라 이전 벡터와 섞을 수 없다). GUI 실행에도 적용하려면 로컬 파일을 사용한다.
- 임베딩 서버 장애 시 로컬 모델을 적재하지 않는다. 조회는 `embedding-unavailable`·빈 순위를 반환하며, `ug.py`는 명시·키워드·직전 작업 신호를 계속 사용한다. 색인·평가 작업은 임베딩 오류를 전파해 중단한다.

## 갱신 순서
`tag_targets.py` → `keyword_map.py` → `vocab_map.py` → `similar.py index`

## 흡수 로드맵

- **MVP (현재)**: intent 빈도 + 반복 탐지 → UP 후보.
- **후속**: `mso-conversation-analytics` 흡수 — DuckDB turns 전환행렬·funnel·reprompt율. ⚠ MSO tier-escalation 폐루프 신호는 MSO 로 emit 하거나 MSO 잔류분과 협의.
- **후속**: `14_user-pattern-optimizer` 흡수 — Claude Code 트랜스크립트 직접 마이닝·미사용 스킬 탐지·컨텍스트 최적화 브리핑(PreCompact/Stop 훅).

## 스코프 경계

UP(크로스-프로젝트 user-레벨 행동) ↔ work-memory PT(프로젝트-레벨 패턴). 프로젝트 PT 가 ≥2 프로젝트에서 반복되면 uug-user-memory 로 `derived-from` 승격(planning §2).

## Antigravity 기록 (v0.4.0 bundle)

태깅 파서는 Antigravity app/CLI/IDE의 brain/*/.system_generated/logs/transcript_full.jsonl도 검색한다. USER_EXPLICIT 발화와 PLANNER_RESPONSE 도구 입력을 읽고 사용자 원문은 산출물에 저장하지 않는다.

# 변경 이력

## v0.8.0 (2027-01-01) — 기록 후보 보관소와 소유자 선택 (uug-pattern-analytics 0.3.0)

> 대화에서 뽑은 기록 후보를 저장소 밖 보관소에 두고, 소유자가 번호로 고른 것만 대상 저장소의 work-memory 에 쓴다. 인용은 200자 이하로 30일만 둔다.

- **보관소** (`scripts/record_store.py`): 저장소 밖 로컬 폴더(기본 `~/.local/share/uug/record-candidates`, 폴더 700·파일 600). git 작업 트리 안과 심볼릭 링크 경로를 거부한다.
- **인용 보관 기한**: 인용은 200자 이하로 자르고 잘림 표시(`quote_truncated`)를 남긴다. 30일 뒤 `prune` 이 비운다(미리 보기 기본, `--apply` 일 때만). 앞뒤 글과 파일 경로는 보관하지 않는다. 기한이 지난 인용은 검토에서 모델에 주지 않는다(사람 확인, 사유 `quote_expired`).
- **목록·선택**: `list` 는 사람 확인을 맨 위에 두고 종류별로 묶는다. `select` 는 명시한 번호만 고른다(일괄 선택 없음).
- **기록**: `write` 는 후보 종류별로 타입을 고른다. 소유자가 직접 말한 결정은 `user-decision`, 결정자가 에이전트이고 승인 주장 검토(q6)가 pass 인 결정은 처리 결과와 무관하게 `agent-decision`(근거·확신도 필요), 이슈는 `issue-note`, 해결은 `trouble-shooting`, 열린 질문은 본문 첫 줄 "열린 질문"을 단 `issue-note`(status open). `owner_confirmed: true` 는 소유자가 목록에서 그 번호가 자기 결정이라고 직접 확인했다는 뜻이며, 이때만 직접 발언이 없는 결정을 `user-decision` 으로 쓰고 본문에 그 사실을 남긴다. q6 가 fail·unsure 이거나 점검이 없는 에이전트 결정은 이 값 없이 쓰지 않는다. 목록의 결정 줄에는 결정자를 보인다. 값(scope·rationale·confidence·severity·root_cause)은 번호별 `--values` JSON 으로 준다(`values-template` 으로 틀을 만든다). 공통 플래그는 선택이 1건일 때만 받는다. `--allow-incomplete` 는 뺐다. 미리 보기는 쓰는 wm_node 경로와 출처를 보인다(`--wm-node` → `UUG_WM_NODE` → 설치된 스킬 → 이웃 → 모노레포 순. 명시한 경로가 없으면 오류). 쓴 뒤 대상 work-memory 를 `wm_node.py validate` 로 검사한다. 같은 후보는 두 번 쓰지 않는다.
- **기록 경로 좁힘과 기한 정리 범위**: 인용이 담기는 파일(`--candidates`·`--out`·`--reviewed`)은 보관소 맨 위의 `*.jsonl` 만 받는다. 정리(`prune`)는 그 파일들의 인용을 모두 비우고, 끊긴 쓰기가 남긴 `*.jsonl.<8자리>.tmp` 도 지운다.
- **줄 나눔 수정**: JSONL 은 `"\n"` 으로만 나눈다(보관소 읽기, `review`, `review-report`, `analyze`, `tag_targets`). 쓸 때는 U+2028·U+2029·U+0085 를 JSON 이스케이프로 적는다. 인용에 이 글자가 있어도 한 행이 깨지지 않는다.
- **목록의 합침 줄**: 합침 대상은 후보 ID 가 아니라 목록 번호(`#번호`)로 보인다. 번호는 저장할 때 정한다(같은 키로 건너뛴 대상도 기존 번호를 쓴다). 대상이 목록에 없으면 `(목록에 없음: …)` 이라고 쓴다.
- **판정 규칙·프롬프트(v3)는 바꾸지 않았다.** 목록의 묶음 표시만 더했다.
- **알려진 한계**: 한 작업 시험에서 정답 34건 중 27건만 추출됐다(7건 놓침). 점검은 그중 2건을 더 버렸다. 한 작업만 시험했다.
- 테스트: uug-pattern-analytics 219 passed (결정자×q6×owner_confirmed 표 테스트 포함) (`test_record_store.py`, `test_record_write.py`(값 파일·타입 매핑·wm_node 찾기·실제 wm_node 로 UD·AD·IN·TS·열린 질문 기록과 validate·중간 실패 뒤 재실행), `test_store_paths.py`(받는 경로 좁힘·U+2028 회귀·합침 줄·경로별 정리) 신규, 나머지는 기존 테스트 갱신). uug-grounding 의 `tests/test_orca_input.py` 는 그대로 통과한다.

## v0.7.0 (2027-01-01) — Orca 입력 판정과 기본 프로젝트 침묵

> Orca 가 보내는 입력(작업자 지시, 소유자 발화, 카드 응답, 예약 알림)을 발화자별로 나눠 판정한다. 소유자 발화가 아닌 입력에 저장소 지침을 넣지 않는다. 작업 위치가 봇 기본 프로젝트와 같으면 침묵한다.

- **Orca 입력 분류** (`src/orca_input.py`): 카드 응답·예약 알림은 시스템 입력으로, 작업 지시 머리말(DISPATCH 표식)이 있으면 워커 입력으로 나눈다. 소유자 발화는 그 꼬리만 대상 판정에 쓴다.
- **판정 순서**: 소유자가 직접 말한 프로젝트 → 워커 폴더 → 소유자 연속성 → 최근 도구 호출의 작업 위치 → 봇 기본 프로젝트(동률 깨기용). 판정 JSON 에 근거(`orca.worksite`, `orca.bot_default`, 후보, `emit_reason`)를 남긴다.
- **기본 프로젝트 침묵**: 작업 위치 후보가 봇 기본 프로젝트와 같으면 훅은 침묵한다. 소유자가 이번 발화에서 그 프로젝트를 직접 말하면 그대로 낸다. 특정 저장소 이름은 코드에 넣지 않고 SOUL 에서 얻은 기본 프로젝트와 비교한다.
- **F 규칙** (`hooks/context_contract.py`): 저장소 지침 주입과 컨텍스트 슬롯 갱신은 Orca 에서 소유자·워커 판정일 때만 한다. 연속성 판정과 넛지(`likely`)는 지침을 넣지 않는다.
- **계약 위반 시 침묵**: `transcript_record` 의 함수 형태가 맞지 않으면 Orca 입력에는 침묵한다. 비-Orca 입력은 기존 경로를 그대로 쓴다.
- **내부 모듈**: `uug-pattern-analytics/scripts/transcript_record.py` 는 Orca 입력 판정에 쓰는 내부 모듈이다. 기록 추출 명령은 시험 중이며 이 버전에서 공개 기능으로 내지 않는다. 그 스크립트가 읽는 `references/record-review-*.md` 두 파일을 함께 넣었다.
- **전역 훅**: `~/.claude/hooks/uug-context-hook.py` 는 이 저장소 밖에 있어 이 커밋에 없다. 같은 버전에서 Orca 입력이면 원문 dispatch 낱말 폴백을 끄는 패치를 따로 적용했다.

**검증 (2027-01-01)**
- 정답이 있는 봇 소유자 발화 60행 (dev 35, holdout 25). 판정기 v4 → v5 (기본 프로젝트 침묵 추가): 틀림 확정 0 → 0, 틀림 후보 11 → 2, 맞음 후보 35 → 24.
- 고치기 전(v0.6.6)과 v0.7.0 비교 (정답이 있는 60행): 맞음 6 → 32, 틀림 16 → 2, 모호 4 → 0, 침묵 34 → 26. v0.7.0 의 침묵 26건 중 13건은 정답이 봇 기본 프로젝트라 안내가 필요 없는 경우이고, 13건은 안내를 놓친 것이다.
- 한계: 이 수치는 판정 규칙을 정할 때 본 것과 같은 자료(labels.v2, 봇 소유자 발화 75행 중 정답 60행)로 잰 것이다. 규칙을 그 자료를 보며 고쳤으므로 새 자료에서 같은 효과가 나온다고 보장하지 않는다.
- 정답없음 15행 중 냄 14 → 2, 비발화·Orca 항목 31행의 오발화 0 (legacy 는 17).
- 지침 주입 5건 모두 맞음. 틀림 0.
- 비-Orca 입력 불변: infer 156/156, hook 104/104 동일.
- 지연 median 18 ms (v4 17.8 ms 와 같음).
- 테스트: uug-grounding 167 passed, 2 failed. 실패 2건은 `test_bridge::test_fixture_accuracy_mso_intents`(0.7 ≥ 0.8 기준)와 `test_bridge::test_commit_policy_domain_intent_no_hitl` 으로, 모노레포 MSO 레지스트리가 있는 환경에서 v0.6.6 HEAD 코드로도 같은 2건이 실패한다(HEAD 121 passed, 2 failed). Orca 판정 단위 테스트는 `test_orca_input.py` 46개. uug-pattern-analytics 113 passed.

**한계 (알려진 회귀)**
- 기본 프로젝트 침묵 규칙은 틀린 후보를 줄이는 대신 맞는 후보도 일부 침묵시킨다. 작업 위치가 기본 프로젝트로 읽히지만 정답이 그 하위 저장소이면 안내하지 않는다. 이 대가를 알고 유지했다.
- 새로 쌓인 소유자 발화 12행 중 채점은 1행뿐이다 (나머지 11행은 앞 문맥이 있어야 정답이 정해져 채점하지 않았다). 새 자료로 규칙 효과를 검증하지 못했다.
- 정답지는 봇 발화 중심이다. 하위 저장소 정답이 많고 정답이 맥락에 따라 다른 행은 제외했다.
- 평가는 워커 1개로 실행했다. 병렬 실행에서는 Orca 밖 행(outside)이 실행마다 2~4건 흔들린다.

## v0.6.6 (2026-11-29) — 유사 발화 임베딩을 EmbeddingGemma 2 로 교체

> `uug-pattern-analytics` 의 유사 발화 색인이 쓰는 임베딩을 bge-m3(1024d)에서 상주 서버의 EmbeddingGemma 2(768d)로 바꾼다(2026-10-10 결정). 판정 규칙과 `[uug-task]` 안내는 바뀌지 않는다.

- **임베딩**: 상주 서버(OpenAI 호환 API)의 `embeddinggemma-2` 를 `task=similarity` 접두어로 쓴다(색인과 질의 양쪽에 같은 접두어). 기본 URL 은 `http://127.0.0.1:1235/v1/embeddings` 이고 `UUG_EMBED_URL` → `~/.local/share/uug/embedding-url` → 기본값 순으로 고른다. 이 프로세스에서 모델 가중치를 올리지 않는다.
- **임계값**: EmbeddingGemma 2 는 코사인이 전반적으로 높아 `MIN_SIM` 을 0.55 에서 0.86 으로 올렸고 환경변수 `UUG_MIN_SIM` 으로 바꿀 수 있다. 347건 LOO 로 보정했고 bge-m3 와 비슷한 수준이다(`prev→knn` 78% 대 77%, 모호 키워드 84% 대 77%).
- **색인**: zvec 한 번 쓰기 상한(1024건)을 넘지 않도록 1000건씩 나눠 쓴다.
- **재색인 필요**: 벡터 차원이 1024 에서 768 로 바뀌어 기존 유사 발화 색인(`~/.local/share/uug/zvec-utterances`)과 호환되지 않는다. 업그레이드 뒤 `similar.py index` 로 다시 만들어야 한다. 임베딩 서버가 없으면 `locate --similar` 는 유사 발화 신호 없이 동작한다(`EmbeddingUnavailable`).

## v0.6.5 (2026-11-29) — 워크플로 해석은 MSO 리졸버가 맡고 UUG 는 호출만 한다

> 작업어가 가리키는 워크플로 노드를 UUG 가 직접 읽으면 MSO ABox 형식(v0.6·v0.7, 하위 폴더, 흐름 순서, 판단 기준 문장)을 UUG 가 따로 알아야 해서 MSO 어휘가 바뀔 때마다 깨졌다. 해석을 MSO 스킬 팩으로 옮기고 UUG 는 `라벨 → IRI` 와 호출만 갖는다.

- **MSO 리졸버 호출**: `[uug-task]` 안내의 절차 문구는 MSO 스킬 팩 `mso-workflow-design/scripts/wf_resolve.py` 가 만든다. 찾는 순서는 `MSO_WF_RESOLVE` 환경변수, `~/.claude/skills/mso-workflow-design/scripts/`, `~/.skill-repos/mso/skills/mso-workflow-design/scripts/` 이다. 호출은 프로세스 안에서 모듈로 하고 호출당 수십 ms 이다.
- **점진적 주입**: 단일 실행 노드를 가리키면 그 노드의 절차까지, 워크플로를 가리키면 설명·흐름 순서의 단계 목록·첫 단계 절차만 주입하고 나머지 단계는 `wf_resolve.py resolve --repo <repo> --iri <워크플로 IRI> --step N` 으로 펼친다(MSO 의 요약 우선 원칙).
- **MSO 가 없을 때**: 오류를 내지 않고 "MSO 리졸버를 찾지 못해 절차를 읽지 못함. 대상 IRI=…" 로 안내한다. `projects.yaml` 의 옛 `procedure` 폴백과 `projects.ttl` 이 없는 환경은 그대로 동작한다.
- **`scripts/projects_to_ttl.py --check`**, **`projects_task.py add·find`** 도 같은 리졸버로 포인터를 검사·검색한다. `projects_task.py add-project` 를 추가했다.
- **제거**: UUG 안의 ABox 읽기 코드(`workflow_graph`, `resolve_denotes`, 흐름 정렬)와 그 테스트. 같은 동작은 MSO 리졸버와 그 테스트가 갖는다.
- 필요한 MSO: `wf_resolve.py` 를 포함한 `mso-workflow-design` 스킬.

## v0.6.4 (2026-11-29) — 다른 저장소 세팅을 위한 워크플로 해석 보강

> 여러 저장소의 작업어를 저장소 워크플로에 연결하면서 드러난 해석 문제를 고친다. 전역 훅과 판정 동작은 바뀌지 않는다.

- **v0.7 워크플로의 소속 해석**: 노드가 `wf:inWorkflow` 로 워크플로를 가리키는 저장소에서도 소속 워크플로를 안내한다(v0.6 의 `wf:hasNode` 도 계속 읽는다).
- **하위 폴더 워크플로 로딩**: `agent-context/workflow/` 아래 `evidence/`, `research/` 등 하위 폴더의 ABox 도 읽는다.
- **워크플로 대상의 단계 안내**: `uug:denotes` 가 워크플로를 가리키면 `[uug-task]` 안내에 단계 목록을 붙인다. 순서는 IRI 순서가 아니라 흐름(`wf:next`, 분기, `wf:Edge`) 순서다. `wf:Execution` 도 단계로 센다.
- **`scripts/projects_task.py`**: `instances/projects.ttl` 에 작업을 추가(`add`), 조회(`list`), 워크플로 후보 IRI 검색(`find`). denotes 가 저장소 워크플로에서 해석되지 않으면 거부하고, 표현이 겹치면 경고한다.

## v0.6.3 (2026-11-28) — 프로젝트 어휘를 TTL(SKOS 라벨)로, 작업어는 저장소 워크플로 노드를 가리킨다

> RepositoryLexical·Keyword 가 `projects.yaml` 에 있고 TaskLexical 만 TTL 에 있어 어휘를 한 번에 질의할 수 없었다. 어휘를 SKOS 라벨로 모으고, 작업어가 저장소의 MSO 워크플로 노드를 가리키게 해서 절차·하네스·기억은 저장소에 두고 UUG 는 가져오는 역할만 한다.

- **프로젝트 어휘 TTL**: `instances/projects.ttl`(비공개). 프로젝트는 `skos:prefLabel`=id, `skos:altLabel`=별칭(RepositoryLexical, 확정), `skos:hiddenLabel`=키워드(Keyword, 추정). 템플릿 `instances/projects.example.ttl`, 생성기 `scripts/projects_to_ttl.py`.
- **repository task**: `skos:broader uug:RepositoryTask`, 작업어는 prefLabel·altLabel, `uug:inRepository`, `uug:denotes`. `uug:denotes` 는 그 저장소 `agent-context/workflow/*.abox.ttl` 의 워크플로·노드 IRI 다.
- **절차는 저장소에서 읽는다**: `[uug-task]` 안내의 절차 문구가 `projects.yaml` 의 `procedure`·`note` 문자열이 아니라 denotes 대상의 `wf:label`·`wf:instruction` 이다. 대상의 종류(`workflow`/`execution-task`/`decision`/`eval`)는 타입으로 판별한다. 대상이 저장소에 없으면 그 사실을 안내한다.
- **검증**: `python3 scripts/projects_to_ttl.py --check` 가 모든 denotes 를 저장소 워크플로에서 해석한다(끊긴 포인터는 오류, denotes 없는 task 는 경고).
- **호환**: `instances/projects.ttl` 이 없으면 `projects.yaml` 만으로 v0.6.2 와 같이 동작한다. 경로·실행 설정(`anchor`, `rel`, `intent_registry`, `dispatch`)은 YAML 에 남는다. 전역 훅은 바뀌지 않았다.

## v0.6.2 (2026-11-28) — 어휘 유형 이름 정리 (동작 변경 없음)

- v0.5.0 설계의 `:ProjectName` 을 `:RepositoryLexical`, `:WorkTerm` 을 `:TaskLexical` 로 부른다. v0.6.0 글·릴리스 노트의 repository lexical / task lexical 과 맞추기 위함이다.
- README·SKILL·`ug.py` 주석·테스트 주석의 이름을 바꿨다.
- `skills/uug-grounding/taxonomy/lexical_types.ttl` 을 추가해 `uug:RepositoryLexical`·`uug:TaskLexical` 을 선언하고 옛 이름(ProjectName·WorkTerm)을 altLabel 로 남겼다. 기존 IRI(`uug:WorkTermScheme` 등), `kind: workterm` 값, 판정 결과는 그대로다. 새 개념은 `skos:inScheme` 를 쓰지 않는다(SHACL 이 작업어휘 facet 을 요구하므로).

## v0.6.0 (2026-11-28) — context-repository 슬롯과 repository task grounding

> 작업 중인 저장소(context-repository)의 repository task 맥락을 놓치는 문제를 잡는다. 콘텐츠 허브 밖 맥락에서 "노션에 올려줘"가 일반 Notion 쓰기로 처리되어, 그 저장소의 등록 하네스(`complete_content.py`)를 우회한 사례가 계기다. 당시 유사 발화는 콘텐츠 허브를 0.93으로 가리켰지만 직전 작업(family-wealth)과 어긋나 `insufficient_agreement`로 넛지가 나가지 않았고, "콘텐츠 작성"·"노션 업로드"는 어떤 저장소의 신호로도 등록돼 있지 않았다.

- **두 단계 해석으로 분리**: (1) repository lexical 과 task lexical 의 빈도로 저장소를 찾는다(기존 locate/infer). (2) context-repository 와 task lexical 로 task context(그 저장소에서 그 작업어가 뜻하는 절차)를 찾는다(신규).
- **context-repository 슬롯**: 세션별 상태. repository lexical 로 대상이 확정(`status: clear`)되면 그 저장소로 전환한다. 추정(`likely`)·모호(`clarify`)·추론(`inferred`)은 전환하지 않는다. 저장 `~/.local/share/uug/context-repository.json`(`UUG_CONTEXT_REPOSITORY_STATE`, 원문 없음).
- **repository task**: `projects.yaml` 의 `tasks[]`(`id`·`lexical`·`procedure`·`note`). 매 프롬프트 context-repository 의 작업어가 발화에 있으면 `[uug-task] context-repository=<repo>` 로 절차를 주입한다. 작업어가 다른 저장소 한 곳에만 있으면 전환을 되묻는다. 스키마 예시는 `projects.example.yaml`.
- **대상 지침 주입**: 작업 대상이 확정되고 현재 세션 디렉토리와 다르면 대상의 `CLAUDE.md`(없으면 `AGENTS.md`)를 `[uug-target-rules]` 로 붙인다. 같은 (세션 디렉토리, 대상, 지침 내용)은 2시간에 한 번(`UUG_TARGET_RULES_TTL`), 8,000자 상한(`UUG_TARGET_RULES_MAX_CHARS`), 끄기 `UUG_TARGET_RULES_DISABLED=1`.
- 테스트 13건 추가(`test_target_rules_injection.py` 7, `test_context_repository_task_grounding.py` 6). 전체 22 passed.
- 알려진 한계: 작업어 등록은 content-broadcast-hub 만 했다. 전역 훅 정본(MSO `mso-work-memory/hooks/uug-context-hook.py`)은 이번 변경 전부터 전역 복사본과 달랐고, 정본 동기화는 이 릴리즈에 포함하지 않았다. 슬롯이 비어 있으면 task grounding 은 전환 제안만 한다.

## v0.5.1 (2026-11-25) — 작업어휘를 레포 지칭 신호로 복원, 우선순위 명시

> v0.5.0 의 C1 이 작업어휘 label 을 locate 의 확정 지칭어뿐 아니라 주제어(tacit)에서도 지워, "리서치 해줘"처럼 자주 쓰는 업무 발화가 레포를 전혀 가리키지 못했다(v0.4.0 은 추정). 레포 판정 규칙의 회귀 수정이라 patch 로 낸다.

- **우선순위** `:ProjectName > :WorkTerm > :Keyword > :Directive`. `:WorkTerm` 은 `vocab-term-map.json`(어휘→레포 빈도)에서 한 레포가 과반이면 그 레포로 추정한다(`kind: workterm`). `:Keyword` 와 갈리면 되묻되 작업어휘 쪽을 추천(`recommended_by: 작업어휘`). `:Directive` 는 레포 신호가 없다.
- **C1 범위 축소**: 작업어휘는 확정 지칭어(alias·서브모듈명)로만 쓰지 않는다. 'repository' 서브모듈명 오인 방지는 유지. 빈도 맵이 없거나 관측 10건 미만이면 `projects.yaml` 키워드 판정으로 폴백.
- **집중 기준을 과반(50% 초과)으로**: `≥ 50%` 경계에서 점유 정확히 50%인 '릴리즈'가 LOO 신호 8건 모두 오답. C3 추천도 같은 기준을 쓴다. 작성자 환경 '리서치' 신호는 27건 중 16건 적중(59%).
- `ug locate` 출력이 작업어휘 근거를 "작업어휘 N%"로 표시한다.
- 테스트 8건 추가(작업어휘 → 레포, 우선순위 세 쌍, 분산 어휘·지시문 무신호, 맵 부재 폴백, 확정 지칭어 제외).

## v0.5.0 (2026-11-25) — 작업어휘 SKOS와 Binary Condition, 같은 대상 주입 생략

- **작업어휘·지시문 SKOS 스킴** `taxonomy/vocab_terms.ttl` + `references/shapes/vocab_shapes.ttl`. 작업어휘는 `isWorkflow`/`isRepository`/`isExecution`/`isArtifact` 를 xsd:boolean 으로 정확히 하나씩 갖는다(SHACL). 어휘가 가리키는 MSO 클래스는 `uug:denotesType wf:Workflow` 로 가리키기만 한다. 소비 API `src/vocab.py`.
- **동음이의어 분리**: '정리' → 치우기(`Tidy`, 저장소) / 구조화(`Structure`, "~로 정리", 산출물). 더 긴 label 이 맞으면 짧은 label 만 맞은 개념은 버린다. 작성자 발화 1,709턴 분석 근거. `tidy-organize` intent 는 `Tidy` 에 연결.
- **지시문 어미**: 이 사용자의 "~해볼까?"·"~할까"는 제안(명령)으로, "~거지"·"~말이지"·"~같은데"는 의견(비명령)으로, "1번"·"A로"는 선택 승인으로 판정. 판정 불가 발화 75% → 61%.
- **C1** `ug locate`: 작업어휘 label 은 explicit 지칭어가 아니다. 서브모듈 디렉토리명 'repository' 가 발화의 영어 단어에 맞아 엉뚱한 프로젝트로 `clear` 확정되던 오류 수정(프로젝트 id 자체는 예외).
- **동점 해소** `match_intent`: margin 0 일 때만 facet·지시문 호환 점수로 순서를 정한다(`tiebreak`). 그 intent 가 이미 키워드로 센 어휘는 근거에서 뺀다(순환 근거 차단). `margin` 은 관측값 그대로 둔다. intent 에 `vocab_concept` 를 달면 개념 label 이 trigger 와 합집합된다(기존 키워드 보존).
- **C3** `ug infer`: 발화의 작업어휘가 직전 레포에서 드물고 다른 레포에 몰려 있으면 그 레포를 `recommended_by: 작업어휘 빈도` 로 추천하고 clarify 한다(likely·clarify·키워드 없음 분기). 빈도는 `uug-pattern-analytics/scripts/vocab_map.py`(신규)가 작업 신호로 확정된 발화만으로 학습한다. 맵이 없으면 판정 보류로 기존 동작과 같다. 로그에 `vocab_c3`·`vocab_term` 추가.
- **같은 대상 주입 생략** `apply_same_target_policy`: 대상이 직전 작업 레포와 같고 이 대화에서 이미 안내했다면 주입하지 않는다(`same_as_prev`). 세션 첫 안내·대상 전환·연속성이 아닌 추천·컨텍스트 압축 이후는 유지. v0.4.0 의 "같은 디렉토리도 계약을 전달한다"를 대체한다. 주입 이력은 `~/.local/share/uug/inject-state.json`(`UUG_INJECT_STATE`, 원문 없음). 작성자 locate-log 재생: 넛지 1,482 → 734(추천 근거가 없는 옛 로그라 추정치).
- 테스트: `test_vocab.py`, `test_inject_policy.py` 추가. 픽스처 grounding 테스트가 `taxonomy/` 도 복사한다.
- 알려진 한계: Claude Code 의 압축 기록 형식(`compact_boundary`·`isCompactSummary`)은 로컬 실기록이 없어 미검증(Codex `compacted` 는 확인). C3 효과는 표본 4건으로 미입증. 로컬 MSO registry fixture 정확도 70% 는 v0.4.0 과 동일(MSO 키워드 축소 영향, 이번 릴리즈에서 수정하지 않음).

## v0.4.0 (2026-10-11) — Antigravity 연결과 작업 시작 계약

- Antigravity app/CLI/IDE 전역 `PreInvocation` 어댑터와 `install.sh --antigravity` 추가. `--all`은 Claude·Codex·Antigravity를 포함한다. 다른 훅을 보존하고 재설치는 멱등이다.
- 실제 Antigravity USER_INPUT/PLANNER_RESPONSE 기록을 파싱하고 camelCase payload → ephemeral context로 전달한다. 새 사용자 발화당 한 번 안내하며 도구 루프에는 반복하지 않는다.
- 공통 `context_contract.py`: 대상 지침·work-memory 조회와 참조 ID/경로 보고. 같은 디렉토리도 새 작업 조회를 안내하고 기존 같은 작업의 근거는 재사용한다.
- Codex 사용자 기록 두 형식 지원, 이중 기록 제거, 기존 event 참조 ID 보존.
- 명시적 짧은 연속 제어는 직전 작업을 안내한다. 실행 상태·승인 권한은 프로젝트에 남는다. 판정 로그에 `emit_reason` 추가.
- grounding subprocess 테스트는 개인 레지스트리와 분리된 샘플을 사용한다. 오래된 Codex installer 기대값을 현재 locate 훅 계약에 맞췄다.
- `check-private.sh` 기본 검사 범위를 전체 배포 저장소로 확장하고 추적된 중첩 사용자 데이터도 차단한다.
- 알려진 외부 통합 한계: 로컬 MSO registry를 이용하는 기존 fixture 정확도 70%(80% 기준 미달), 동점 기대값과 현재 단일 후보의 margin 불일치. 변경 전 코드에서도 재현된다. MSO 어휘나 canonical 스키마는 이번 릴리즈에서 수정하지 않았다.
- 훅 전달/CLI 응답은 검증하지만 모델의 모든 후속 행동 준수를 자동 강제하지 않는다.

## v0.3.1 (2026-09-27) — `ug-locate-hook` 을 설치 기본값으로, 문서 정합성

> **`install.sh` 가 기본으로 `hooks/ug-locate-hook.py` 를 등록한다.** v0.3.0 에서 새 훅을 추가했지만 설치 스크립트는 여전히 legacy `ug-prompt-hook` 을 등록했고, README 는 locate 훅을 따로 등록하라고 해 두 훅이 함께 돌 수 있었다. patch 로 낸 이유: CLI·스키마 계약 변경 없이 설치 기본값과 문서를 v0.3.0 기능에 맞춘 정정이다. legacy 훅은 `--prompt-hook` 으로 그대로 쓸 수 있다.

### Changed

| 변경 | 내용 |
|------|------|
| `install.sh` 기본 훅 | `ug-prompt-hook.py` → `ug-locate-hook.py` (Codex 는 `--codex` 인자 포함). `--prompt-hook` 으로 legacy 선택. |
| 기존 등록 교체 | 재실행 시 이전에 등록된 UUG 훅(두 종류 모두)을 지우고 하나만 남긴다. 다른 훅은 보존. 멱등. |
| Codex 안내 | 설치 후 대화형 `codex` 의 `/hooks` 에서 신뢰 승인이 필요하다고 출력. |
| hook side effect 원칙 | "기록 금지" → "user-memory·dispatch·worklog 금지, `ug infer --log` 판정 로그(원문 없음)만 예외"로 명시 (README·uug-orchestration). |

### Docs

| 변경 | 내용 |
|------|------|
| README 빠른 시작 | 두 훅의 차이 표, `ug` 가 `python3 skills/uug-grounding/scripts/ug.py` 의 줄임이라는 안내, `ug list` 추가, 수동 등록 예시는 install.sh 대안으로 정리. |
| README 다이어그램 | 기본 locate/infer 경로(clear·likely·clarify·inferred·침묵)와 학습 산출물 흐름 추가. |
| 의존성 | 핵심은 Python 3.9+, 유사 발화(zvec)만 3.10+ 로 정정. |
| SKILL 설명문 | uug-grounding·uug-pattern-analytics·uug-orchestration(0.0.6) 설명과 라우팅에 locate/infer·태깅 반영. |

## v0.3.0 (2026-09-27) — 발화별 타깃 태깅 + `locate`/`infer` (explicit·tacit, 연속성, 유사 발화)

> **발화마다 "어느 프로젝트를 지칭했는가"를 태깅하고, 그 이력으로 매 프롬프트 지칭 대상을 추론하는 경로를 추가했다.** minor bump 사유: 새 CLI 계약 표면(`locate`, `infer`), 레지스트리 새 필드(`aliases`), 새 훅, pattern-analytics 신규 스크립트 4종. 기존 `ground`/`dispatch`/`resolve` 동작은 그대로다(하위호환).

### Added

| 변경 | 내용 |
|------|------|
| `aliases` (explicit) / `keywords` (tacit) | `projects.yaml` 키워드를 두 종류로 구분. explicit(프로젝트 id·별칭)은 항상 확정, tacit(주제 암시)은 학습 분포로 판정. |
| `ug locate "<발화>"` | 지칭 프로젝트 디렉토리 추론. `clear`(explicit) / `likely`(tacit 단일) / `clarify`(tacit 모호·충돌) / `none`. `--similar` 로 clarify 후보에 유사 발화 기준 추천. |
| `ug infer "<발화>" --transcript <jsonl>` | 키워드 + **연속성**(transcript 직전 턴에서 도구가 건드린 경로) + **유사 발화** 폴백 → `emit` 판정 JSON. `--log` 로 판정을 원문 없이 `~/.local/share/uug/locate-log.jsonl` 에 기록. |
| `hooks/ug-locate-hook.py` | `infer` 를 매 프롬프트 호출(~0.2s)해 신뢰도가 높을 때만 1줄 주입. Claude Code(plain stdout) / Codex(`--codex`, `additionalContext` JSON) 공용. 현재 세션 디렉토리와 같은 대상이면 침묵. |
| `machine.yaml hosts.<hostname>.anchors` | 머신별 앵커 오버레이. 동기화되는 `machine.yaml` 에 여러 머신 경로가 섞여도 hostname 섹션이 공통 `anchors` 위에 덮어쓴다. `null` = 이 머신에 없는 루트(doctor `−`). |
| `ug doctor` | 실행 python 경로와 `rdflib` 설치 여부를 점검. |
| pattern-analytics `tag_targets.py` | Claude Code·Codex 트랜스크립트의 발화마다 `utterance_target`(발화 키워드) / `work_target`(그 턴의 도구 경로 역해석) / `disagree` 를 태깅. **원문은 저장하지 않고** ref(file+id)만. 엄브렐러의 미등록 서브모듈은 `<umbrella>:<sub>` 로 분리. |
| pattern-analytics `keyword_map.py` | 키워드 → 실제 작업 프로젝트 분포 학습(`explicit`/`exclusive`/`ambiguous`/`sparse` + `drift`). `locate` 가 소비. |
| pattern-analytics `similar.py` | 타깃 확정 발화를 zvec 에 색인(벡터 + target/ref, 원문 없음). 임베딩 `BAAI/bge-m3` — OpenAI 호환 로컬 임베딩 서버(`UUG_EMBED_URL`) 우선, 실패 시 sentence-transformers 로컬 로드. |
| pattern-analytics `eval_targets.py` | 추론 방식 leave-one-out 비교 + `--gate` 로 `infer` 넛지 규칙 재현. |

### Fixed

| 변경 | 내용 |
|------|------|
| 영문 키워드 경계 | 영숫자 키워드는 더 긴 토큰의 일부면 불일치(`UUG` ⊄ `uug-locate`). 뒤에 한글 조사가 붙는 경우는 일치. |
| 중첩 서브모듈 귀속 | 등록 프로젝트 안쪽의 서브모듈을 별도 프로젝트로 떼어내지 않는다. |

### 실측 (작성자 환경, 작업 경로로 정답이 확인된 발화 345건, leave-one-out)

| 방식 | 정확도 |
|------|--------|
| 최빈값 기준선 | 32% |
| 유사 발화 kNN (bge-m3) | 49% |
| cross-encoder 리랭커 (bge-reranker-v2-m3) | 50% — 이득 없음, 채택 안 함 |
| 연속성 (직전 턴 타깃) | 78% (커버 90%) |
| 연속성 → kNN 폴백 | 77% (커버 ~100%) |

`infer` 넛지 규칙 재현: 키워드 없이 추론해 넛지한 경우 87%, clarify 후보에 정답 포함 94%, 연속성 추천 94% 적중. 짧은 한국어 요청문("~해줘")끼리 내용과 무관하게 0.98 로 뭉치는 `paraphrase-multilingual-MiniLM` 대신 `bge-m3` 를 쓴다.

### Known issues

- `tests/test_bridge.py` 2건 실패(29 통과) — 이번 변경과 무관. 도메인 레지스트리(MSO `intents.ttl`) 트리거가 좁아져 브리지 fixture(예: "wf-abc 중단해")가 미매칭된다. 트리거와 fixture 중 어느 쪽을 맞출지는 도메인 레지스트리 쪽 결정이 필요하다.

## v0.2.0 (2026-07-22) — `ground --json` 추가 (dispatch 미경유 값전달)

> **`ug.py ground`에 `--json` 출력 모드를 추가했다.** minor bump 사유: 새 CLI 계약 표면(플래그) 추가(하위호환, 비파괴) — 기존 `ground`/`--for-hook` 동작은 그대로다. `intent_id`/`target_project`/`target_path`만 필요한 소비자(예: 프로젝트별 uug-context-hook)가 `dispatch`(도메인 프로젝트 뒷단 위임, nested subprocess)를 거치지 않고 `_do_ground()` 결과를 그대로 받을 수 있다.

### Added

| 변경 | 내용 |
|------|------|
| `ground --json` | `_do_ground()` 결과 dict를 한 줄 JSON으로 출력. `dispatch_to_project()`를 전혀 거치지 않는다(그건 `dispatch` 전용 경로). status가 `no-intent`/`ambiguous`면 rc=2, 그 외 rc=0 — `dispatch --json`과 동일한 관례. |

### 배경

프로젝트별 `uug-context-hook.py`(work-on-project 넛지)는 지금까지 `dispatch --json` + `resolve` 두 단계를 썼다. 이 훅이 필터링하는 intent(기본 `work-on-project`)는 항상 user-scope(도메인 아님)라 `dispatch_to_project()`의 도메인 위임 결과는 매번 버려지는데도, 엉뚱한 도메인 intent가 매칭될 때마다 nested subprocess(v0.1.1로 8s 상한)를 대가로 치렀다. `ground --json` 한 번으로 필요한 값을 모두 얻어 이 비용을 없앤다.

## v0.1.1 (2026-07-22) — dispatch 내부 subprocess 타임아웃 정합성 수정

> **`ug dispatch`가 도메인 프로젝트 뒷단(예: MSO pipeline.py)에 위임할 때 쓰던 inner subprocess timeout을 30s → 8s로 낮췄다.** patch bump 사유: 계약·스키마 변경 없는 안정성 수정. 호출측(uug-context-hook.py 등 UserPromptSubmit 훅)이 `ug.py dispatch`를 outer timeout=10s로 감싸는 것을 전제로 하는데, inner가 30s였던 탓에 도메인 dispatch가 오래 걸리는 발화에서 훅이 outer가 강제 종료할 때까지 불필요하게 붙잡혀 매 프롬프트 지연(최대 관측치 30s)을 유발했다.

### Fixed

| 변경 | 내용 |
|------|------|
| dispatch inner timeout | `ug.py`의 `dispatch_to_project()` subprocess timeout을 `30 → 8`로 조정 — outer 훅 예산(10s) 안에서 항상 자체적으로 종료되도록 정렬. |

## v0.1.0 (2026-07-04) — candidate-bound grounding 1단계 (margin fallback + intent scope)

> **grounding 판정에 top-2 margin 기반 ambiguous fallback 을 배선하고, intent taxonomy 에 후보 공간 위계(scope) 축을 도입했다.** minor bump 사유: grounding 결과 계약에 새 status(`ambiguous`)와 관측 필드가 추가되고, intent SoT 에 새 축(`uug:scope`)이 생겼다. 기본값은 전부 비회귀(기존 동작 동일) — 이번 릴리스는 측정·노출 레이어이며 후보 바인딩 정책은 2단계.

### Added

| 변경 | 내용 |
|------|------|
| top-2 margin 산출 | `lookup.match_intent` 가 `top2_score`/`margin`(top-1 − top-2, 후보 1개면 None)을 반환. `ambiguous` 는 `margin == 0` 의 파생값(하위호환). |
| ambiguous fallback | `margin < 임계` 면 commit 대신 `status=ambiguous`(HITL, rc 2, 임계 창 내 후보 나열). 임계는 스코프별 env — `UG_AMBIGUOUS_MARGIN_USER`(기본 1: 동점만 HITL, 구 ambiguous 동일) / `UG_AMBIGUOUS_MARGIN_DOMAIN`(기본 0: 동점도 top-1 commit, MSO first-match-wins 비회귀, fixture 84% ≥ 80% 유지). |
| margin 관측 | 동점 commit 은 `committed_low_margin`(구 `committed_ambiguous` 대체), `ug dispatch --json` 에 `uug_margin`/`uug_committed_low_margin` — uug-pattern-analytics 임계 튜닝 재료. |
| intent scope 축 | `user_intents.ttl` 전 intent 에 `uug:scope` 선언(meta / repository / workflow / workflow.executionRail). `nlu_intent.yaml` 에 `ScopeEnum`. lookup 은 scope 노출만 — scope 미선언 레지스트리(도메인 등)는 `None`(비파괴). |

### Design decisions (모노레포 working-memory/user-decision)

| 결정 | 내용 |
|------|------|
| topicChange = scope 전이 | 별도 감지기가 아니라 rail 활성 중 발화가 repository/workflow scope 로 ground 되는 것 자체가 신호. repository/workflow intent 는 rail 활성 중에도 후보 공간에서 제거하지 않는다(escape 경로). (UD-0001) |
| meta.dialog_feedback | "중단해"·"네" 류 짧은 제어 발화는 meta scope 이며 rail 이탈이 아니다 — referent 는 활성 컨텍스트가 해소. (UD-0002) |
| excursion | rail 진행 중 read-only 조회는 taxonomy 이동 없이 전이 정책 `f(scope, verb_class, rail 활성)` 로 처리 — QueryVerb=excursion(복귀), 변경 verb=topic change(HITL). (UD-0002) |

### 실측 근거

fixture 50발화: 오답은 margin 0(동점)에 집중(4/12), margin ≥ 1 은 전건 정답(2/2) → 기본 임계 상향은 무익. margin 해상도 확보(키워드 가중/edge count)가 2단계 선행 과제.

## v0.0.5 (2026-06-30) — MSO v0.6.3 user-scope 정렬

> **MSO v0.6.3의 Stop reminder throttle을 UUG 경계에 맞춰 해석하고, user-memory projection을 JSONL-first로 정리했다.** UUG는 UserPromptSubmit 값전달과 user-scope preference/proposal을 담당하며, MSO workflow/task rail/slot spec은 수정하지 않는다.

### Changed

| 변경 | 내용 |
|------|------|
| Stop reminder 경계 | UUG의 자동 hook은 `UserPromptSubmit` 값전달 레이어이며 Stop reminder가 아니다. 따라서 `stop-check.sh` 같은 Stop throttle은 UUG 기본 설치 대상이 아니다. |
| hook side effect | `UserPromptSubmit` hook은 계속 기록, dispatch, worklog 생성 side effect를 수행하지 않는다. |
| on/off switch | 다른 repository 테스트에서 UUG 개입을 끌 수 있도록 `UUG_HOOKS_DISABLED=1`, `UUG_DISABLED=1`, `UUG_ENABLED=0` 환경변수를 지원한다. |
| Codex hook 표면 | Codex hook 등록 표면은 계속 `.codex/config.toml`을 canonical로 두고, legacy `.codex/hooks.json` UUG 등록만 제거한다. |
| hand-off 기준 | hook side effect는 hand-off 보장이 아니며, 영속 인계는 UC/UP/UF entry 또는 tracked file에 명시적으로 남긴다. |
| task rail preference projection | `task_rail_projection.py`가 발화/UC/UP/UF metadata에서 `graph/task-rail-preferences.jsonl`을 만든다. UUG는 MSO workflow의 task rail/slot 명세를 수정하지 않고, 반복 이벤트·패턴에서 user preference entity를 기억해 adjusted entity-filling proposal을 낸다. |
| drift/bias signal | workflow/node drift와 별도로 user decision drift, bias correction 상태를 추적한다. |
| projection schema | user-memory projection schema는 `repository -> task_rail_preference -> slot_adjustments[]`를 1차 spine으로 둔다. `context/repositories/`에는 mso-enabled repository context를, `pattern/episodic/`에는 향후 반복 이벤트/episode 기반 drift·bias 보정 근거를 쌓는다. |

## v0.0.4 (2026-06-30) — MSO v0.6.2 user-scope 정렬

> **MSO v0.6.2의 work-memory/hook/cloud hand-off 원칙을 UUG의 user-scope에 맞게 번역했다.**

### Changed

| 변경 | 내용 |
|------|------|
| user-memory 타입 | UUG의 기본 영속 기록 단위는 `user-context`(UC), `user-pattern`(UP), `user-preference`(UF)다. project-scope `worklog`는 UUG user-memory의 기본 타입이 아니다. |
| prompt hook 의미 | `UserPromptSubmit` hook은 grounding context를 stdout으로 주입하는 값전달 레이어다. 기록, dispatch, worklog 생성 side effect를 수행하지 않는다. |
| Codex canonical config | Codex hook 등록 표면은 `.codex/config.toml`을 canonical로 둔다. `.codex/hooks.json`의 구 UUG UserPromptSubmit 등록은 중복 실행 방지를 위해 제거한다. |
| cloud hand-off | cloud/ephemeral runtime에서는 hook side effect를 다음 에이전트 기억 보장으로 보지 않는다. 인계가 필요하면 최종 답변, diff, 커밋 가능한 tracked file에 남긴다. |
| project workflow 경계 | project workflow 실행 기록은 각 프로젝트(MSO/MSM 등)의 work-memory가 소유한다. UUG는 utterance→intent 앞단과 user-scope 기억만 담당한다. |

## v0.0.3 (2026-06-30) — Codex UserPromptSubmit 적용

> **Codex 공식 Hooks 문서에서 `UserPromptSubmit` 이벤트와 stdout context 주입 지원을 확인하고, Codex에서도 UUG 자동 grounding 훅을 등록하도록 정정했다.**

### Changed

| 변경 | 내용 |
|------|------|
| Codex install | `bash install.sh --codex`는 `~/.codex/skills/uug-grounding` 링크와 `~/.codex/config.toml`의 `UserPromptSubmit` 훅을 함께 등록한다. |
| matcher | Codex의 `UserPromptSubmit`은 현재 `matcher`를 사용하지 않으므로 matcher 없이 등록한다. |
| provider path | 같은 `hooks/ug-prompt-hook.py`를 사용하되, Claude는 `~/.claude/skills/...`, Codex는 `~/.codex/skills/...` 경로로 호출한다. |
| hook side effect | hook은 context 주입만 수행하며 기록·dispatch·worklog 생성을 하지 않는다. |
| legacy hooks.json | v0.0.3에서 쓰던 `~/.codex/hooks.json` UUG 등록은 installer가 제거한다. Codex가 두 설정 표면을 모두 읽는 런타임에서 같은 prompt hook이 두 번 실행되는 것을 막기 위한 v0.6.2 정렬이다. |

참고:
- [OpenAI Codex Hooks — UserPromptSubmit](https://developers.openai.com/codex/hooks#userpromptsubmit)
- [OpenAI Codex Hooks — Matcher patterns](https://developers.openai.com/codex/hooks#matcher-patterns)

## v0.0.2 (2026-06-30) — Provider-Free 적용

> **Claude Code의 기존 `UserPromptSubmit` 기반 자동 grounding 성능을 유지하면서 Codex에서도 UUG 스킬셋을 사용할 수 있도록 설치/라우팅 경계를 정리했다.**

### Changed

| 변경 | 내용 |
|------|------|
| Claude 기본 설치 | 기본 `install.sh` 동작은 기존과 동일하게 Claude Code 대상이다. `~/.claude/skills/uug-grounding` 링크와 `~/.claude/settings.json`의 `UserPromptSubmit` 훅을 유지한다. |
| Codex 링크 설치 | Codex에서는 `bash install.sh --codex` 또는 글로벌 sync를 통해 `~/.codex/skills/uug-*` 링크를 설치한다. |
| Codex prompt hook | v0.0.2 시점에는 Codex `UserPromptSubmit` 훅을 보수적으로 제외했으나, v0.0.3에서 공식 문서 기준으로 등록 경로를 추가했다. |
| all mode | `--all`은 Claude Code + Codex 링크와 자동 발화 훅을 함께 구성한다. |
| MSO 경계 | MSO와의 경계는 유지한다. UUG는 utterance→intent 앞단을 담당하고, intent→action 뒷단은 MSO 또는 각 프로젝트 dispatch가 담당한다. |

# 구조와 설계 메모

이 문서는 "왜 이렇게 나눴는가"를 설명합니다. 코드를 읽기 전에 이 그림 하나면 충분합니다.

```
                       ┌───────────────────────── LangGraph StateGraph (pipeline.py) ─────────────────────────┐
이벤트(JSON)  ────────► │ dedupe ──┬─(중복)─────────────────────────────────────────────┐                      │
                       │          └─ investigate ─────► judge ──┬─(silence)───────────┤                      │
                       │                ▲                       └─ prepare ─► gate ─┬─(승인)─► execute ─┐      │
                       │                │                                        └─(거절)─► record    │      │
                       │                │                                        └─(일정 거절)─► revise ─┐    │
                       │                │                                                              ▼    ▼    │
                       │             Deep Agents                                                     record ──► record.json
                       └───────────────┼──────────────────────────────────────────────────────────────┘        trace.jsonl
                                       │
                ┌──────────────────────┴───────────────────────┐
                │ create_deep_agent(miri)                      │
                │  · 가상 FS: /plan/*.md, /drafts/*.md         │
                │  · subagent: evidence-scout (읽기 도구 7개)  │
                └──────────────────────┬───────────────────────┘
                                       │  read-only tools
                          world.json (메일·운송장·계약·일정·구독)
```

## 1. 왜 판단을 모델 밖으로 뺐나

퍼스널 에이전트에서 사고가 나는 지점은 "모델이 틀렸다"보다 **"모델이 결정했다"** 입니다.
그래서 역할을 이렇게 나눴습니다.

| 주체 | 책임 | 실패했을 때 |
|---|---|---|
| Deep Agents | 근거 수집, 요약, 초안 문장 | 근거가 비면 `missing`에 적고 판정 단계에서 보류로 떨어짐 |
| guard (순수 함수) | 개입 여부, 심각도, 승인 필요 여부 | 규칙이 곧 정책이므로 테스트로 고정 |
| pipeline | 승인 게이트, 효과 실행, 기록 | 승인 없으면 실행 불가(구조적으로) |

모델의 `recommendation`은 `record.agent_recommendation`에 **참고값으로만** 남습니다. 가드가 다른
판단을 내리면 `guard_notes`에 이유가 남고, 그 불일치 자체가 나중에 모델을 개선할 데이터가 됩니다.

## 2. 상태(PipelineState)

```python
event        # 정규화된 이벤트(JSON)
run_id
duplicate    # 중복이면 이전 실행 요약, 아니면 None
agent_output # recommendation / summary / raw / missing
files        # Deep Agents 가상 FS에 쓴 파일
tool_calls   # 도구 호출 기록(actor: main | evidence-scout)
evidence     # refs(인용) / facts(사실) / flags(기계 판독) / raw(원문)
decision     # action / reason_codes / severity / requires_approval / effects
draft        # 렌더된 초안(제목·본문·수신자)
artifacts    # 저장된 산출물 목록
approval     # required / approved·rejected / by / at / note
result       # executed / effect / message_id
revised      # 거절 후 수정안(해당 시)
```

`raw`는 **도구가 돌려준 원문 그대로**입니다. 가드는 `raw`에서 다시 숫자를 뽑아 flags를 재계산합니다
(`evidence.build`). 모델이 flags를 조작해도 판정이 흔들리지 않게 하려는 장치입니다.

## 3. 가드 규칙 (평가 순서대로)

| 순서 | 조건 | 판정 | reason_code |
|---|---|---|---|
| 1 | 스레드에 이미 우리 회신이 있음 | silence | `ALREADY_ANSWERED` |
| 2 | 대상 운송장이 모두 배송 완료(셀러 메일·배송 예외) | silence | `ALREADY_RESOLVED` |
| 3 | 같은 `dedupe_key` 처리 이력 있음(파이프라인 단계) | silence | `DUPLICATE_EVENT` |
| 4 | 심각도 < `triage.min_severity` | silence | `BELOW_IMPACT_THRESHOLD` |
| 5 | 요구 보상 > `autonomy.compensation_limit_krw` | hold | `OVER_AUTONOMY_LIMIT` (+`CONTRACT_CAP_EXCEEDED`) |
| 6 | 일정 충돌 | act(승인) | `SCHEDULE_CONFLICT` |
| 7 | 구독 갱신 임박 | act(자동·로컬) | `SUBSCRIPTION_DECISION_DUE` |
| 8 | 하루 자동 행동 한도 초과 | hold | `DAILY_ACTION_LIMIT` |
| 9 | 그 외 열린 이슈 | act(외부 발송은 승인) | `SLA_BREACH` / `OPEN_SHIPMENT` / `VIP_SELLER` |

심각도 점수: VIP +2 · SLA 초과 지연 +2(절반 초과 +1) · 요구 금액 50만↑ +2(5만↑ +1) · 일정 충돌 +2 ·
미완료 2건↑ +1 · 갱신 D-2 이내 +1 → 4점↑ high, 2점↑ medium.

## 4. 승인 게이트

`node_gate`는 승인 필요 시 `interrupt()`로 그래프를 멈춥니다. 페이로드에는 사람이 판단할 재료가 전부 들어갑니다.

```json
{
  "run_id": "e1-2610-12100605",
  "effects": ["send_email"],
  "reason_codes": ["SLA_BREACH", "VIP_SELLER"],
  "title": "리빙몰 지연 회신 초안",
  "to": "seoyeon.kim@livingmall.example",
  "subject": "[O-NE] 리빙몰 12/10 지연 건 확인 및 조치 안내",
  "body": "…"
}
```

재개는 `Command(resume={"decision": "approved" | "rejected", "by": "…", "note": "…"})`.
승인자가 없으면(자동 실행 환경) 기본값은 **거절**입니다. 안전한 쪽으로 실패합니다.

## 5. 산출물

| kind | 언제 | 파일 |
|---|---|---|
| `email_draft` | 셀러 회신(지연·문의) | `artifacts/email_draft.md` |
| `schedule_proposal` | 일정 변경/충돌 | `artifacts/schedule_proposal.md` |
| `schedule_proposal_revised` | 승인 거절 후 재작성 | `artifacts/schedule_proposal_revised.md` |
| `escalation_note` | 한도 초과로 보류 | `artifacts/escalation_note.md` |
| `decision_memo` | 구독 갱신 판단 | `artifacts/decision_memo.md` |

문장은 `profile.preferences.tone`을 따릅니다(`concise_formal` / `warm_polite`). 사실·숫자는 템플릿이
`evidence`에서 직접 채우므로, 말투를 바꿔도 계약 조건이 달라지지 않습니다(테스트로 고정).

## 6. 기록 포맷

`trace.jsonl` — 한 줄에 한 스팬:

```json
{"ts":"...","run_id":"e1-...","stage":"tool_call","tool":"get_contract","args":{"account_id":"ACC-LIVING"},"actor":"evidence-scout","digest":"{"account_id":…}"}
```

스팬 순서: `event_in → dedupe → tool_call* → agent_done → decision → artifact → approval → executed → record_written`
(거절 시 `revised`가 추가).

`record.json` — 사람이 읽는 최종 기록: `action`, `reason_codes`, `severity`, `evidence`(인용),
`facts`, `tool_calls`, `artifacts`, `approval`, `result`, `guard_notes`, `agent_recommendation`.

`index.jsonl` — 중복 판정과 하루 행동 한도 계산용 요약(모든 실행 누적).

## 7. 재현성

- **시계**: 이벤트의 `occurred_at`을 그 실행의 `now`로 사용합니다(시스템 시각 아님).
- **데이터**: `examples/world/*.json`. 실행 중 변경은 메모리 → `world_after.json`.
- **모델**: 기본 `OfflinePolicyModel`(규칙). `--model provider:model`로 교체 가능.
- **산출물 비교**: `diff -r /tmp/miri-runs examples/runs` — 생성 시각 줄만 다릅니다.

## 8. 확장 지점

| 하고 싶은 것 | 건드릴 곳 |
|---|---|
| 실제 Gmail/Outlook 연동 | `tools.read_mail_thread`, `search_mail` 본문 |
| 실제 캘린더 | `tools.get_calendar`, `effects.execute("propose_calendar_change")` |
| 실제 발송 | `effects.execute("send_email")` — 승인 뒤 호출되므로 그대로 교체 |
| 새 이벤트 유형 | `schema.EventType`, `planner.scout_plan`, `guard.judge`에 규칙 하나 |
| 심각도 학습 | `guard.compute_severity` 가중치를 `index.jsonl` 이력으로 보정 |
| 앱 푸시 승인 | `runner`의 approver를 푸시 응답 대기로 교체(그래프는 그대로) |

## 9. 테스트가 고정하는 것

| 파일 | 고정하는 계약 |
|---|---|
| `tests/test_guard.py` | 규칙 9개의 판정과 reason_code, 심각도 계산 |
| `tests/test_pipeline.py` | 6건의 최종 판정, 승인 없으면 실행 0건, 중복 차단, trace 스팬 구성 |
| `tests/test_personalization.py` | 정책 값 변경이 판정·문장을 바꾸는지 |
| `tests/test_evidence.py` | 후보 시간 계산, 배송 완료 건의 지연 미집계, 일정 충돌 플래그 |

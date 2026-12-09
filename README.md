# 미리 (Miri)

> **묻기 전에 알아차리고, 다음 단계까지 준비해 두는 물류 영업 퍼스널 에이전트**
> 2026 LangChain Personal Agent Hackathon 출품작 · LangGraph + Deep Agents

라스트마일 물류 영업 담당자의 아침은 "확인"으로 시작합니다. 밤사이 들어온 셀러 클레임,
약속일을 넘긴 운송장, 갑자기 옮겨진 창고 실사, 내일 자동결제되는 SaaS.
미리는 이 이벤트를 먼저 훑고 **원문으로 근거를 확인한 뒤, 회신 초안·일정 조정안·판단 메모를
미리 만들어 둡니다**. 새 정보가 없으면 조용히 있고, 돈이나 사람에게 나가는 일은
**승인 없이는 절대 실행하지 않습니다**.

```
06:05  셀러 메일 도착 → 근거 확인(스레드·운송장 3건·계약 조항) → 판정 ACT
       → 회신 초안 + 고객 안내 문구 준비 → 승인 대기 → [승인] → 발송 MSG-001
06:12  같은 스레드 후속 메일 → 이미 처리한 건 → SILENCE (로그만)
06:20  지연 알림 이벤트 → 운송장은 이미 배송 완료 → SILENCE
06:02  분실 보상 100만원 요구 → 위임 한도 30만원 초과 → HOLD (사람 판단 + 상신 메모)
06:18  창고 실사가 09:30으로 이동 → 09:00 세일즈 미팅과 충돌 → 대안 4개 준비
       → [거절: "15:30으로 다시"] → 15:30 확정 제안 재작성 (발송 보류)
06:22  WMS Cloud 연 24만원 D-2 → 사용 기록 대조 → 유지/해지 판단 메모 (로컬)
```

## 이 저장소에 대하여

| 항목 | 내용 |
|---|---|
| 작품명 | 미리 (Miri) |
| 팀명 | 팀 미리 (1인) |
| 대회 | 2026 LangChain Personal Agent Hackathon (LangChain KR × AIFactory) |
| 스택 | Python 3.11+, **LangGraph**, **Deep Agents**(`deepagents`), Pydantic, Typer 없는 표준 argparse |
| 실행 | 데모 6건 = 약 10초, API 키 불필요(결정적 오프라인 모델) / `MIRI_MODEL`로 실제 LLM 교체 |
| 테스트 | `pytest` 20건 (가드 규칙, 개인화, 중복·보류·거절, 산출물 생성) |

## 빠른 시작

```bash
pip install -e ".[dev]"     # 또는 pip install -r requirements.txt
export PYTHONPATH=src

python -m miri demo                 # 6개 샘플 이벤트 실행 → var/runs/
python -m miri demo --copy-to examples/runs   # 저장소에 커밋된 기록과 같은 결과 재생성
python -m miri run examples/events/E1-seller-mail-delay.json --approve --note "이대로 발송"
python -m pytest
```

실제 LLM으로 같은 그래프를 돌려보려면:

```bash
export OPENAI_API_KEY=sk-...
python -m miri demo --model openai:gpt-4.1-mini
# LangSmith 추적: export LANGCHAIN_TRACING_V2=true LANGCHAIN_API_KEY=...
```

> 오프라인 모델은 같은 도구·같은 파일시스템·같은 승인 게이트를 타는 **결정적 대체 모델**입니다.
> 심사 재현성을 위해 기본값으로 두었고, `--model`만 바꾸면 판단 게이트는 그대로 둔 채
> 근거 요약과 초안 문장을 LLM이 씁니다. 자세한 이유는 [docs/PROPOSAL_10P.md](docs/PROPOSAL_10P.md) 6장.

## 구조

```
이벤트(JSON/실시간)  →  [dedupe]  →  [Deep Agents 조사]  →  [guard 판정]  →  [prepare]
                                                                              ↓
                                                       [approval gate (interrupt)] ← 승인/거절
                                                                              ↓
                                                        [execute: 메일/일정/메모]  →  [record + trace]
```

| 노드 | 하는 일 | 모델이 개입하나 |
|---|---|---|
| `dedupe` | 같은 `dedupe_key`(=스레드/운송장/구독/변경)를 이미 처리했는지 이력에서 확인 | 아니오 |
| `investigate` | **Deep Agents**: 계획 파일 작성 → `evidence-scout` 서브에이전트에 위임 → 원문 도구 호출 → 초안 파일 작성 | **예** |
| `judge` | guard 규칙으로 act / hold / silence 결정, 심각도·승인 필요 여부 산출 | 아니오(결정적) |
| `prepare` | 회신 초안·일정 조정안·상신 메모·판단 메모를 파일로 렌더 | 아니오(템플릿, tone 반영) |
| `gate` | `interrupt()`로 사람 승인 대기. 거절되면 실행하지 않음 | 아니오 |
| `execute` | 승인된 효과만 실행(모의 발송/일정 변경/로컬 메모) 후 원장 기록 | 아니오 |
| `revise` | 거절 사유를 읽어 수정안 재작성(예: "15:30으로 다시") | 아니오 |
| `record` | `record.json`, `trace.jsonl`, `world_after.json`, `index.jsonl` 기록 | 아니오 |

에이전트는 **읽기 도구 7개 + 가상 파일시스템**만 갖습니다. 외부로 나가는 도구는 애초에
에이전트에게 주지 않고, 승인 뒤 파이프라인이 실행합니다.

## 심사 기준 대응

| 기준(배점) | 어디서 보이나 |
|---|---|
| 실제 유용성 30 | `examples/runs/e1-.../artifacts/email_draft.md`(계약 근거·고객 안내 문구 포함 회신 초안), `schedule_proposal_revised.md`, `escalation_note.md`, `decision_memo.md` — 모두 "바로 보낼 수 있는" 형태 |
| 판단 정확성 25 | 6건 중 2건은 **개입하지 않음**(중복·이미 해결), 1건은 **사람에게 보류**, 1건은 **승인 거절 반영**. `src/miri/guard.py` 규칙 + `tests/test_guard.py` |
| 작업 완수 20 | 이벤트→근거→판정→산출물→기록까지 한 번에. `python -m miri demo`로 6건 재현 |
| 개인화 15 | `config/profile.yaml` 값 하나만 바꿔도 결과가 달라짐 — `tests/test_personalization.py` (말투/보상 한도/심각도 기준) |
| 통제·추적 10 | 승인 게이트(`gate`), 거절 반영(`revise`), `trace.jsonl`(이벤트→도구 호출→판정→승인→실행), `record.json` |

## 폴더

```
src/miri/
  schema.py      이벤트·근거·판정·기록 데이터 계약
  world.py       메일·운송장·계약·일정·구독 (JSON 예제 데이터)
  tools.py       읽기 도구 7개 (전부 부작용 없음)
  agent.py       Deep Agents 구성(오케스트레이터 + evidence-scout) 및 출력 계약
  planner.py     결정적 오프라인 모델(같은 도구 프로토콜) + LLM 모드 진입점
  evidence.py    원문 → 사실/플래그/인용 변환
  guard.py       개입 여부·승인 필요 여부·심각도 (테스트 대상 핵심)
  artifacts.py   초안/일정안/상신 메모/판단 메모 템플릿 (tone 반영)
  effects.py     승인 뒤 실행되는 유일한 부작용 함수
  pipeline.py    LangGraph 그래프(8개 노드) + interrupt 승인 루프
  runner.py      데모/단건 실행, 기록 요약 생성
  cli.py         python -m miri {demo,run}
config/profile.yaml      사용자 목표·선호·자율성 한도
examples/events/*.json   샘플 이벤트 6건
examples/world/*.json    메일·운송장·계약·일정·구독 데이터
examples/runs/*          실행 기록 6건(record/trace/artifacts) + SUMMARY.md
docs/PROPOSAL_10P.md     10쪽 설명서
docs/ARCHITECTURE.md     구조·상태·규칙 상세
DEMO_SCRIPT.md           3분 데모 대본
```

## 설계 원칙

1. **침묵이 기본값.** 새 정보가 없으면 아무 것도 하지 않고, 하지 않은 이유를 로그에 남긴다.
2. **판단과 실행을 분리.** 모델은 근거를 모으고 문장을 쓰고, 가드가 결정하고, 파이프라인이 실행한다.
3. **돈과 사람에게 가는 일은 위임 범위를 넘으면 멈춘다.** 초과분은 사유와 선택지로 상신한다.
4. **거절은 실패가 아니라 입력.** 거절 사유를 다음 초안에 반영한다.
5. **재현 가능해야 믿을 수 있다.** 시계·데이터·모델을 고정해 같은 입력이면 같은 기록이 나온다.

## 알려진 한계

- 도구는 예제 데이터(`examples/world/*.json`)를 읽는다. 실제 메일·캘린더·택배 API 어댑터는
  `src/miri/tools.py`의 함수 본문만 교체하면 되지만, 이 제출물에는 포함하지 않았다(자격 증명 없이 재현 가능하게 두기 위해).
- 효과 실행도 모의다. `send_email`은 로컬 원장(`world_after.json`)에 기록되며 실제 발송하지 않는다.
- 승인 UI는 CLI(`--approve/--reject`, 대화형)까지다. 앱 푸시 승인은 다음 단계.
- 한국어 셀러 커뮤니케이션과 한국 물류 용어(SLA·크레딧·상차 지연)에 맞춰져 있다.
- 심각도 가중치(2/2/1점)는 실무 감각으로 정한 초기값이며, 사용자 이력으로 보정하는 것이 다음 과제다.

---

### English summary

**Miri** is a proactive personal agent for a last-mile logistics account manager. It watches
shipment exceptions, seller mail, calendar changes and subscription renewals, verifies each
signal against the original documents (mail thread, tracking events, contract terms), and then
either stays silent, defers to a human, or prepares the next step — a reply draft, a rescheduled
meeting proposal, an escalation note. Anything that leaves the house (mail, calendar, money)
requires explicit approval through a LangGraph `interrupt()` gate; the agent itself only has
read tools and a virtual filesystem. Six sample runs, their traces and artifacts are committed
under `examples/runs/`, reproducible offline in ~3 seconds without an API key.

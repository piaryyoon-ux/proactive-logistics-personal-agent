# 제출 체크리스트 — 2026 LangChain Personal Agent Hackathon

작품: **미리 (Miri)** · 팀: 팀 미리 (1인)
마감: **2026-12-21(월) 20:00 KST** · 결과 발표 2026-12-24

## 1. 참가 신청 (두 곳 모두 필수)

| # | 할 일 | 링크 | 상태 |
|---|---|---|---|
| 1 | AIFactory 대회 페이지에서 **[참가 신청하기]** | https://aifactory.space/ko/competitions/9326 | ☑ 완료 2026-12-10 (계정 yoonhuiwon) |
| 2 | Luma 행사 페이지에서 **등록** | https://luma.com/qh5j0yhv | ☑ 완료 2026-12-10 (이메일 인증까지) |

> Luma 등록까지 마쳐야 참가 신청이 완료됩니다. 팀 병합·팀명 변경은 2026-12-14 20:00까지 가능합니다.

## 2. 제출물 요건

| 요건 | 상세 | 이 저장소의 위치 | 상태 |
|---|---|---|---|
| 10쪽 설명서 | 작품명·팀명·해결하는 문제와 사용 전후 | [`docs/PROPOSAL_10P.md`](docs/PROPOSAL_10P.md) → [`docs/PROPOSAL_10P.pdf`](docs/PROPOSAL_10P.pdf) (**A4 10쪽**) | ☑ PDF 완료 |
| 3분 이내 영상 | 문제 → 정상 작동 → 중복·정정·거절 장면 → 결과 | `miri-demo-3min.mp4` (**2:48**, 1920×1080, 한국어 내레이션·자막) — 제출 ZIP에 포함 · 대본 [`DEMO_SCRIPT.md`](DEMO_SCRIPT.md) · 제작 스크립트 `tools/demo_video/` | ☑ 완료 2026-12-10 |
| 소스 저장소(고정 커밋) 또는 ZIP | README·예제 데이터·실행 방법 포함 | https://github.com/piaryyoon-ux/proactive-logistics-personal-agent | ☑ 공개 완료 (제출 ZIP이 기준 산출물) |
| 핵심 실행 기록 5건 이상 | 행동한 사례, 침묵·보류·승인 거절 사례 포함 | [`examples/runs/`](examples/runs/) 6건 + [`SUMMARY.md`](examples/runs/SUMMARY.md) | ☑ 완료 |
| Deep Agents 수행 단계 / 기존 자산과 새 구현 범위 / 알려진 한계 | 설명서 6장·10장, [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | ☑ 완료 |

## 3. 영상 구성 (최종본 2:48)

1. 0:00–0:34 문제 제시 — 아침 40분이 "확인"으로 사라진다 (profile.yaml + 받은편지함 41건/판단 3건)
2. 0:34–1:10 `python -m miri demo` 실행 출력 + E1 계획·trace 6회 도구 호출 + 운송장 3건
3. 1:10–1:30 `artifacts/email_draft.md` 초안 → 승인 게이트 → `MSG-001` 발송 기록
4. 1:30–1:47 하지 않은 일 — E2 중복, E3 이미 해결(SILENCE), `SUMMARY.md` 표
5. 1:47–2:04 E4 한도 초과(HOLD) — 요구 100만원 vs 위임·계약 상한 30만원, 선택지 3개 + 권고
6. 2:04–2:33 승인 거절("15:30으로 다시 제안해줘") → 시각 파싱 → `schedule_proposal_revised.md`
7. 2:33–2:48 마무리 — 6건 10초, API 키 불필요, pytest 20

대본·자막·나레이션: [`DEMO_SCRIPT.md`](DEMO_SCRIPT.md) · 제작: `tools/demo_video/` (edge-tts 한국어 내레이션 + PIL 렌더러 + ffmpeg)

## 4. 제출 상태

- [x] GitHub 공개 저장소 생성 후 push
- [x] 설명서 PDF 변환 후 제출 폼에 첨부 (`make pdf` → 10쪽)
- [x] 3분 영상 제작 → `miri-demo-3min.mp4` (2:48)
- [x] AIFactory 제출 완료 — `miri-langchain-submission.zip` (PDF 10쪽 + 영상 + 소스/실행기록), 2026-12-10 14:28
- [x] 제출 폼 '나만 보는 메모'에 저장소 URL·커밋 해시·포함 파일 기재

## 5. 재현 확인 (심사용)

```bash
pip install -e ".[dev]"
export PYTHONPATH=src
python -m miri demo --copy-to /tmp/miri-runs   # 6건, 약 10초, API 키 불필요
python -m pytest                                # 20 passed
```

LLM으로 같은 그래프 실행:

```bash
export OPENAI_API_KEY=...
python -m miri demo --model openai:gpt-4.1-mini
```

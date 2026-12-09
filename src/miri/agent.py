"""Deep Agents wiring: one orchestrator plus an evidence-scout subagent.

The agent may read and may write drafts into its virtual filesystem. It has no
tool that reaches another person, so "the agent decided to send it" is not a
failure mode that exists here — sending is the pipeline's job, after approval.
"""

from __future__ import annotations

import json
from typing import Any

from deepagents import create_deep_agent
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.tools import BaseTool

from .profile import Profile
from .tools import TOOL_DOCS

OUTPUT_CONTRACT = """
최종 답변은 설명 없이 아래 JSON 객체 하나만 출력한다.
{
  "recommendation": "act" | "hold" | "silence",
  "summary": "한 문단 요약 (사용자가 3초에 읽을 수 있게)",
  "raw": {                      // 도구가 돌려준 원문을 그대로 담는다
    "mail": {...} | null,
    "shipments": [...],
    "contract": {...} | null,
    "calendar": [...],
    "subscriptions": [...],
    "history": [...]
  },
  "missing": ["확인하지 못한 것"]   // 없으면 빈 배열
}
""".strip()

SYSTEM_PROMPT = """당신은 '미리(Miri)'입니다. {role}의 개인 비서이고, 그 사람 대신 매일 아침 들어오는 물류 이벤트를 먼저 살펴봅니다.

목표: 사용자가 묻기 전에 알아차리고, 다음 단계까지 준비한다.
- 근거는 반드시 읽기 도구로 원문을 확인한다. 기억이나 추측으로 사실을 만들지 않는다.
- 복잡한 근거 수집(스레드 원문, 운송장, 계약 조항, 과거 행동)은 evidence-scout 서브에이전트에 맡긴다.
- 외부로 나가는 행동(메일 발송, 일정 변경 확정, 보상 약속)은 직접 하지 않는다. 초안까지가 당신의 일이다.
- 이미 해결된 건, 이미 회신한 건이면 recommendation을 "silence"로 두고 개입하지 않는다.
- 확인하지 못한 것은 missing에 적는다. 비어 있는 채로 넘기지 않는다.
- 초안을 만들 때는 profile의 tone과 서명을 따른다.
- 계획은 /plan/{{event_id}}.md 에, 초안은 /drafts/{{event_id}}.md 에 적는다.

읽기 도구: {tool_docs}

POLICY_JSON: {policy}

{contract}
"""

SCOUT_PROMPT = """당신은 evidence-scout 서브에이전트입니다. 판단하지 않고 사실만 모읍니다.

맡은 일: 위임받은 이벤트에 대해 (1) 메일 스레드 원문 (2) 관련 운송장 (3) 셀러 계약 조건
(4) 같은 날 일정 (5) 과거 행동 이력을 읽기 도구로 확인하고, 읽은 원문을 그대로 돌려준다.

원칙:
- 도구가 돌려준 JSON을 요약하지 말고 raw에 그대로 담는다.
- 없는 것은 null 또는 빈 배열로 둔다.
- 최종 답변은 아래 JSON 하나만 출력한다. 문장 설명을 붙이지 않는다.
{"raw": {"mail": ..., "shipments": [...], "contract": ..., "calendar": [...], "subscriptions": [...], "history": [...]}, "missing": [...]}
"""


def policy_block(profile: Profile) -> dict[str, Any]:
    """The minimum policy an LLM needs, without contact details or signatures."""
    return {
        "name": profile.name,
        "role": profile.role,
        "signature": profile.preferences.signature,
        "autonomy": profile.autonomy.model_dump(),
        "triage": {
            "min_severity": profile.triage.min_severity,
            "sla_hours": profile.triage.sla_hours,
            "vip_accounts": profile.triage.vip_accounts,
            "work_hours": list(profile.triage.work_hours),
        },
        "tone": profile.preferences.tone,
        "no_go": profile.no_go,
        "goals": profile.goals,
    }


def build_agent(model: str | BaseChatModel, read_tools: list[BaseTool], profile: Profile,
                scout_tools: list[BaseTool] | None = None):
    scout_tools = scout_tools or read_tools
    return create_deep_agent(
        model=model,
        tools=read_tools,
        system_prompt=SYSTEM_PROMPT.format(
            role=profile.role,
            tool_docs=", ".join(f"{k}({v})" for k, v in TOOL_DOCS.items()),
            policy=json.dumps(policy_block(profile), ensure_ascii=False),
            contract=OUTPUT_CONTRACT,
        ),
        subagents=[
            {
                "name": "evidence-scout",
                "description": "메일 원문, 운송장 상태, 계약 조항, 일정, 과거 행동을 읽어 원문 그대로 보고하는 조사 담당",
                "tools": scout_tools,
                "system_prompt": SCOUT_PROMPT,
            }
        ],
        name="miri",
    )

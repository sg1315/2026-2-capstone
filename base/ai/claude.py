"""Claude API 로 회의 정리 + 업무 추출 (structured outputs)"""
from typing import List, Optional

import anthropic
from django.conf import settings
from pydantic import BaseModel, ValidationError

from .prompts import (
    MINUTES_SYSTEM_PROMPT, TASKS_SYSTEM_PROMPT, build_minutes_user_prompt, build_tasks_user_prompt,
)


class AnalysisError(Exception):
    """AI 분석 실패 (화면에 그대로 보여줄 수 있는 메시지)"""


class ExtractedTask(BaseModel):
    content: str
    assignee_id: Optional[int]
    assignee_hint: str
    due_date: Optional[str]  # YYYY-MM-DD


class MinutesAnalysis(BaseModel):
    summary: str
    tasks: List[ExtractedTask]


class TaskExtraction(BaseModel):
    """사용자가 고친 회의 정리로 업무 목록만 다시 만들 때"""
    tasks: List[ExtractedTask]


def _client():
    # 키가 비어 있으면 SDK 가 환경변수(ANTHROPIC_API_KEY 등)에서 찾는다
    workspace_id = getattr(settings, 'ANTHROPIC_WORKSPACE_ID', '')
    return anthropic.Anthropic(
        api_key=settings.ANTHROPIC_API_KEY or None,
        timeout=600.0,  # 긴 회의는 thinking + 정리에 몇 분 걸릴 수 있다
        # 워크스페이스에 묶이지 않은 키는 요청마다 이 헤더가 있어야 한다 (없으면 400)
        default_headers={'anthropic-workspace-id': workspace_id} if workspace_id else None,
    )


def analyze_minutes(**prompt_kwargs) -> MinutesAnalysis:
    """prompt_kwargs: build_minutes_user_prompt() 인자"""
    # Haiku 5.5 의 기본 effort(medium)는 같은 원문에서도 실행마다 업무 수가 크게 흔들렸다 (예: 3~8건).
    # high 로 올리면 거의 일정해진다 (7·7·6건). 대신 정리 시간이 약 10~30초 -> 35~60초로 늘지만,
    # 최초 분석은 백그라운드에서 돌기 때문에 사용자가 기다리는 요청을 붙잡지 않는다.
    # max_tokens 에는 thinking 도 포함된다. 16000 일 때 지난 회의 내용까지 함께 읽는 긴 회의에서
    # thinking 이 한도를 거의 다 써서 정리가 중간에 끊긴 적이 있어 넉넉히 잡는다.
    return _parse(MINUTES_SYSTEM_PROMPT, build_minutes_user_prompt(**prompt_kwargs), MinutesAnalysis, 32000,
                  effort='high')


def extract_tasks(**prompt_kwargs) -> TaskExtraction:
    """prompt_kwargs: build_tasks_user_prompt() 인자. 확정된 회의 정리를 기준으로 업무만 추출"""
    # 사람이 확정한 정리에서 업무만 옮겨 적는 단순한 작업이라 effort 를 낮춘다.
    # (Haiku 5.5 는 기본 effort 가 medium 이라 thinking 에 시간이 걸림. low: 약 6초 -> 3초, 결과는 동일)
    return _parse(TASKS_SYSTEM_PROMPT, build_tasks_user_prompt(**prompt_kwargs), TaskExtraction, 4000,
                  effort='low')


def _parse(system, user_prompt, output_format, max_tokens, effort=None):
    try:
        response = _client().messages.parse(
            model=settings.CLAUDE_MINUTES_MODEL,
            max_tokens=max_tokens,
            system=system,
            messages=[{'role': 'user', 'content': user_prompt}],
            output_format=output_format,
            **({'output_config': {'effort': effort}} if effort else {}),
        )
    except anthropic.AuthenticationError as e:
        raise AnalysisError('Claude API 키가 없거나 올바르지 않습니다.') from e
    except anthropic.PermissionDeniedError as e:
        raise AnalysisError('Claude API 키에 사용 권한이 없습니다. (크레딧 잔액을 확인해 주세요)') from e
    except anthropic.RateLimitError as e:
        raise AnalysisError('Claude API 사용 한도를 넘었습니다. 잠시 후 다시 분석해 주세요.') from e
    except anthropic.BadRequestError as e:
        raise AnalysisError(f'Claude API 요청 오류: {e.message}') from e
    except anthropic.APIStatusError as e:
        raise AnalysisError(f'Claude API 오류 ({e.status_code}). 잠시 후 다시 분석해 주세요.') from e
    except anthropic.APIConnectionError as e:
        raise AnalysisError('Claude API 서버에 연결하지 못했습니다.') from e
    except ValidationError as e:
        # SDK 가 응답을 스키마로 해석하다 실패: 대부분 출력 한도에 걸려 JSON 이 중간에 끊긴 경우
        raise AnalysisError('AI 응답이 중간에 끊겨 해석하지 못했습니다. 다시 분석해 주세요.') from e

    if response.stop_reason == 'refusal':
        raise AnalysisError('AI 가 이 회의 내용의 분석을 거절했습니다.')
    if response.stop_reason == 'max_tokens':
        raise AnalysisError('회의 내용이 너무 길어 정리가 중간에 끊겼습니다.')
    if response.parsed_output is None:
        raise AnalysisError('AI 응답을 해석하지 못했습니다.')
    return response.parsed_output

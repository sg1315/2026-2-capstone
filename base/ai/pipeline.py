"""
회의록 AI 분석 흐름
  음성파일(doc_type '1') -> CLOVA Speech 로 텍스트 변환
  + 작성자 메모(Minutes.content) + 참고 문서(회의 자료 / 프로젝트 첨부파일의 doc_type '0')
  -> Claude 로 회의 정리 + 업무 추출
  -> Minutes.transcript / summary 저장, Task 생성

요청을 붙잡지 않도록 백그라운드 스레드에서 돌린다 (start_minutes_analysis).
진행 상태는 Minutes.ai_status 로 확인한다: W(대기) -> R(분석 중) -> D(완료) / F(실패)
주의: 개발 서버가 코드 변경으로 재시작되면 진행 중이던 분석은 끊긴다 -> 상세 화면에서 '다시 분석'
"""
import datetime
import logging
import re
import threading

from django.conf import settings
from django.db import close_old_connections, connection, transaction
from django.urls import reverse
from django.utils import timezone

from base.models import Minutes, MinutesFile, Notification, ProjectFile, Task, UserProject
from .claude import AnalysisError, analyze_minutes, extract_tasks
from .clova import SpeechError, transcribe
from .documents import collect_documents

logger = logging.getLogger(__name__)

DOC_TYPE_DOCUMENT = '0'
DOC_TYPE_AUDIO = '1'
WEEKDAYS = '월화수목금토일'
PREVIOUS_TASKS_LIMIT = 40  # 지난 회의 미완료 업무를 프롬프트에 넣는 최대 개수
PREVIOUS_SUMMARY_MAX_CHARS = 4000  # 지난 회의 정리본을 프롬프트에 넣는 최대 글자 수


def start_minutes_analysis(minutes):
    """
    분석 대기 상태로 바꾸고, 현재 트랜잭션이 커밋된 뒤 백그라운드에서 분석을 시작한다.
    (커밋 전에 스레드가 돌면 방금 저장한 회의록/음성파일을 못 읽기 때문)
    """
    minutes.ai_status = 'W'
    minutes.ai_message = None
    minutes.save(update_fields=['ai_status', 'ai_message'])
    transaction.on_commit(
        lambda: threading.Thread(target=_run_in_thread, args=(minutes.id,), daemon=True).start()
    )


def _run_in_thread(minutes_id):
    close_old_connections()
    try:
        run_minutes_analysis(minutes_id)
    finally:
        connection.close()  # 스레드마다 DB 연결이 따로 열리므로 직접 닫는다


def _set_status(minutes, status, message=None):
    minutes.ai_status = status
    minutes.ai_message = (message or '')[:1000] or None
    minutes.save(update_fields=['ai_status', 'ai_message'])


_SECTION_HEADER_RE = re.compile(r'[ \t]*\n*[ \t]*(【[^】\n]+】)[ \t]*\n*')
_INLINE_ITEM_RE = re.compile(r'[ \t]+-[ \t]+(?=\S)')
_ITEM_LINE_RE = re.compile(r'^[ \t]*- ', re.MULTILINE)


def format_summary(text):
    """
    회의 정리를 구역 제목(【회의 개요】 ...)은 한 줄에 따로, 구역 사이는 빈 줄 하나로 맞춘다.
    AI 가 줄바꿈 없이 한 덩어리로 돌려준 경우('【회의 개요】 - 항목1 - 항목2 【주요 논의】 ...')는
    ' - ' 마다 줄을 나눈다. (줄 맨 앞 '- ' 항목이 하나라도 있으면 정상 결과로 보고 본문은 건드리지 않는다)
    여러 번 적용해도 결과가 같다. AI 결과·사용자 수정 저장 시, 그리고 화면에 보여줄 때(예전 데이터) 쓴다.
    """
    text = (text or '').replace('\r\n', '\n').strip()
    squashed = not _ITEM_LINE_RE.search(text)  # 줄을 나누기 전에 판단해야 한다
    text = _SECTION_HEADER_RE.sub(lambda m: '\n\n' + m.group(1) + '\n', text).strip()
    if squashed:
        text = _INLINE_ITEM_RE.sub('\n- ', text)
        text = re.sub(r'(】)\n?-[ \t]+', r'\1\n- ', text)
    return text


def parse_due_date(value):
    """'YYYY-MM-DD' -> 그날 23:59 (잘못된 값이면 None)"""
    try:
        day = datetime.date.fromisoformat(value or '')
    except ValueError:
        return None
    due = datetime.datetime.combine(day, datetime.time(23, 59))
    return timezone.make_aware(due) if settings.USE_TZ else due


def _reference_files(minutes):
    """
    프로젝트 개요(계획서 등, 프로젝트 전체의 기반 문서)를 먼저, 그다음 이 회의의 자료.
    분량 상한(documents.MAX_CHARS_TOTAL)을 넘으면 뒤쪽부터 빠지므로 기반 문서가 항상 들어간다.
    """
    project = ProjectFile.objects.filter(project=minutes.project, doc_type=DOC_TYPE_DOCUMENT, use_flag='Y').order_by('id')
    meeting = MinutesFile.objects.filter(minutes=minutes, doc_type=DOC_TYPE_DOCUMENT, use_flag='Y').order_by('id')
    return ([('프로젝트 개요', f.path, f.name) for f in project if f.path]
            + [('회의 자료', f.path, f.name) for f in meeting if f.path])


def _project_members(minutes):
    return [
        {'id': up.user_id, 'name': up.user.name, 'username': up.user.username}
        for up in UserProject.objects.filter(project=minutes.project, use_flag='Y').select_related('user')
    ]


# 지난 회의 정리본 안의 '지난 회의' 구역(그 전 회의 이야기)은 넘기지 않는다. 다음 【 구역 제목 전까지
_PREVIOUS_SECTION_RE = re.compile(r'【지난 (?:회의 요약|업무 점검)】[^【]*')


def _previous_meeting(minutes):
    """
    같은 프로젝트에서 이 회의 바로 전에 만든, 정리본이 있는 회의록.
    새 회의 정리의 【지난 회의 요약】 구역을 만드는 데 쓴다. 없으면 None
    """
    prev = (Minutes.objects
            .filter(project=minutes.project, use_flag='Y', created_at__lt=minutes.created_at)
            .exclude(summary__isnull=True).exclude(summary='')
            .order_by('-created_at', '-id').first())
    if not prev:
        return None
    return {
        'date': f'{timezone.localtime(prev.created_at):%Y-%m-%d}',
        'title': prev.title,
        'summary': _PREVIOUS_SECTION_RE.sub('', format_summary(prev.summary)).strip()[:PREVIOUS_SUMMARY_MAX_CHARS],
    }


def _previous_open_tasks(minutes):
    """
    같은 프로젝트의 이전 회의(이 회의보다 먼저 만든 회의록)에서 나온, 아직 끝나지 않은 업무.
    같은 업무를 새로 또 만들지 않도록 AI 에 참고로 넘긴다. 마감일 빠른 순 (기한 없는 업무는 뒤)
    """
    tasks = (Task.objects
             .filter(minutes__project=minutes.project, minutes__use_flag='Y',
                     minutes__created_at__lt=minutes.created_at,
                     use_flag='Y', complete_flag='N')
             .select_related('user', 'minutes')
             .order_by('minutes__created_at', 'id'))
    rows = []
    for t in tasks:
        due = timezone.localtime(t.due_at).date() if t.due_at else None
        rows.append({
            'content': (t.content or '').strip(),
            'assignee': (t.user.name or t.user.username) if t.user else '',
            'due_date': f'{due:%Y-%m-%d}' if due else '',
            'meeting': f'{timezone.localtime(t.minutes.created_at):%Y-%m-%d} {t.minutes.title}',
            '_sort': (due is None, due or datetime.date.max),
        })
    rows.sort(key=lambda r: r['_sort'])
    for r in rows:
        r.pop('_sort')
    return rows[:PREVIOUS_TASKS_LIMIT]


def _notify_author(minutes, message):
    """분석이 끝나면(완료/실패) 회의록 작성자에게 사이트 안 알림"""
    if not minutes.created_by_id:
        return
    try:
        Notification.objects.create(
            user_id=minutes.created_by_id, kind=Notification.KIND_AI, message=message[:500],
            link=reverse('minutes_detail', args=[minutes.project_id, minutes.id]),
        )
    except Exception:
        logger.exception('AI 분석 알림 생성 실패 (minutes_id=%s)', minutes.id)


def _meeting_date(minutes):
    day = timezone.localtime(minutes.created_at).date()
    return f'{day:%Y-%m-%d} ({WEEKDAYS[day.weekday()]})'


def _replace_tasks(minutes, extracted, members, user):
    """
    이 회의록의 기존 업무를 숨기고 AI 가 뽑은 업무(extracted: ExtractedTask 목록)로 교체한다.
    호출하는 쪽에서 transaction.atomic() 안에서 부른다. -> 만든 업무 수
    """
    member_ids = {m['id'] for m in members}
    Task.objects.filter(minutes=minutes, use_flag='Y').update(
        use_flag='N', updated_by=user, updated_at=timezone.now()
    )
    tasks = []
    for item in extracted:
        content = item.content.strip()
        if not content:
            continue
        assignee_id = item.assignee_id if item.assignee_id in member_ids else None  # 목록 밖 id 는 버린다
        if assignee_id is None and item.assignee_hint.strip():
            content += f' (담당 추정: {item.assignee_hint.strip()})'
        tasks.append(Task(
            minutes=minutes,
            user_id=assignee_id,
            content=content,
            due_at=parse_due_date(item.due_date),
            complete_flag='N',
            created_by=user,
            updated_by=user,
        ))
    Task.objects.bulk_create(tasks)
    return len(tasks)


def regenerate_tasks(minutes, user):
    """
    사용자가 고친 회의 정리(minutes.summary)를 기준으로 업무 목록만 다시 만든다. (요청 안에서 바로 실행)
    회의 정리는 호출 전에 저장되어 있어야 한다. 실패하면 AnalysisError (기존 업무는 그대로 남는다) -> 만든 업무 수
    """
    members = _project_members(minutes)
    # 음성 원문 대신 지금 업무 목록(사람이 고친 담당자·마감일 포함)을 참고로 넘긴다 -> 입력이 훨씬 짧아 빠르다
    current_tasks = [
        {
            'content': t.content or '',
            'assignee_id': t.user_id,
            'assignee_name': (t.user.name or t.user.username) if t.user else '',
            'due_date': f'{timezone.localtime(t.due_at):%Y-%m-%d}' if t.due_at else '',
        }
        for t in Task.objects.filter(minutes=minutes, use_flag='Y').select_related('user').order_by('id')
    ]
    try:
        result = extract_tasks(
            project_title=minutes.project.title,
            meeting_title=minutes.title,
            meeting_date=_meeting_date(minutes),
            members=members,
            summary=minutes.summary or '',
            memo=minutes.content,
            current_tasks=current_tasks,
        )
    except AnalysisError:
        raise
    except Exception as e:
        logger.exception('업무 목록 재생성 실패 (minutes_id=%s)', minutes.id)
        raise AnalysisError('업무 목록을 만드는 중 알 수 없는 오류가 발생했습니다.') from e

    with transaction.atomic():
        return _replace_tasks(minutes, result.tasks, members, user)


def run_minutes_analysis(minutes_id):
    minutes = Minutes.objects.select_related('project', 'created_by').get(pk=minutes_id)
    audio = (MinutesFile.objects
             .filter(minutes=minutes, doc_type=DOC_TYPE_AUDIO, use_flag='Y')
             .order_by('-id').first())
    if not audio or not audio.path:
        _set_status(minutes, 'N')
        return

    _set_status(minutes, 'R')
    try:
        transcript = transcribe(audio.path, audio.name or 'audio')
        minutes.transcript = transcript
        minutes.save(update_fields=['transcript'])

        members = _project_members(minutes)
        documents, skipped = collect_documents(_reference_files(minutes))
        analysis = analyze_minutes(
            project_title=minutes.project.title,
            meeting_title=minutes.title,
            meeting_date=_meeting_date(minutes),
            members=members,
            memo=minutes.content,
            transcript=transcript,
            documents=documents,
            previous_tasks=_previous_open_tasks(minutes),
            previous_meeting=_previous_meeting(minutes),
        )
    except (SpeechError, AnalysisError) as e:
        _set_status(minutes, 'F', str(e))
        _notify_author(minutes, f"'{minutes.title}' 회의록 분석에 실패했습니다. 상세 화면에서 다시 분석해 주세요.")
        return
    except Exception:
        logger.exception('회의록 AI 분석 실패 (minutes_id=%s)', minutes_id)
        _set_status(minutes, 'F', '분석 중 알 수 없는 오류가 발생했습니다.')
        _notify_author(minutes, f"'{minutes.title}' 회의록 분석에 실패했습니다. 상세 화면에서 다시 분석해 주세요.")
        return

    with transaction.atomic():
        # 다시 분석하면 이전에 만든 업무는 숨기고 새 결과로 교체
        task_count = _replace_tasks(minutes, analysis.tasks, members, minutes.created_by)

        minutes.summary = format_summary(analysis.summary)
        minutes.ai_status = 'D'
        # 완료 시에는 참고하지 못한 문서를 안내 문구로 남긴다
        minutes.ai_message = ('참고하지 못한 문서: ' + ', '.join(skipped))[:1000] if skipped else None
        minutes.save(update_fields=['summary', 'ai_status', 'ai_message'])

    _notify_author(minutes, f"'{minutes.title}' 회의록 정리가 끝났습니다. 업무 {task_count}건을 확인하고 배정해 주세요.")

"""
업무 관리: 로그인한 사용자에게 배정된 업무 (회의록 분석 -> 업무 배정으로 만들어진 Task)

보기 (view=)
- list     : 목록. tab=open(진행 중) / done(완료)
- board    : 보드. 진행 중 / 완료 칸, 카드를 끌어 완료 처리·되돌리기
- calendar : 캘린더. 마감일 기준 월간 달력 (month=YYYY-MM), .ics 로 내보내기
"""
import calendar as pycalendar
import datetime

from django.db.models import Prefetch, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from base.models import ProjectHashtag, Task
from .common import is_ajax, json_error, login_required_json, login_required_page
from .project_views import get_user_projects

URGENT_DAYS = 3          # 오늘 ~ 3일 이내 마감이면 '마감 임박'
BOARD_DONE_DAYS = 14     # 보드의 '완료' 칸에는 최근 14일 안에 완료한 업무만
CALENDAR_DAY_LIMIT = 3   # 캘린더 하루 칸에 먼저 보여줄 업무 수 (나머지는 '+N건 더')
VIEWS = ('list', 'board', 'calendar')

# 화면의 상태: 진행 중(끝나지 않음) / 완료  (Task.complete_flag N / Y)
STATE_OPEN, STATE_DONE = 'O', 'D'
STATE_LABELS = {STATE_OPEN: '진행 중', STATE_DONE: '완료'}


def my_tasks(user):
    """
    내 업무: 나에게 배정됐고(삭제 안 됨), 회의록이 살아 있고, 지금도 참여 중인 프로젝트의 업무
    (프로젝트에서 빠지면 그 프로젝트 업무는 더 이상 보이지 않는다)
    """
    return Task.objects.filter(
        user=user, use_flag='Y', minutes__use_flag='Y',
        minutes__project__in=get_user_projects(user),
    )


def task_state(task):
    return STATE_DONE if task.complete_flag == 'Y' else STATE_OPEN


def due_info(task, today):
    """마감일 표시용 값: task.due_date, d_day(남은 일수), due_label, due_badge, state, state_label"""
    task.due_date = timezone.localtime(task.due_at).date() if task.due_at else None
    task.d_day = (task.due_date - today).days if task.due_date else None
    task.state = task_state(task)
    task.state_label = STATE_LABELS[task.state]
    task.is_overdue = task.state != STATE_DONE and task.d_day is not None and task.d_day < 0
    if task.complete_flag == 'Y':
        task.due_label, task.due_badge = '완료', 'badge-success'
    elif task.d_day is None:
        task.due_label, task.due_badge = '기한 없음', 'badge-neutral'
    elif task.d_day < 0:
        task.due_label, task.due_badge = f'{-task.d_day}일 지연', 'badge-danger'
    elif task.d_day == 0:
        task.due_label, task.due_badge = '오늘 마감', 'badge-danger'
    elif task.d_day <= URGENT_DAYS:
        task.due_label, task.due_badge = f'D-{task.d_day}', 'badge-warning'
    else:
        task.due_label, task.due_badge = f'D-{task.d_day}', 'badge-neutral'
    return task


def _day_start(day):
    return timezone.make_aware(datetime.datetime.combine(day, datetime.time.min))


def task_stats(user):
    """상단 요약 카드 / 마감 알림 / 사이드바 숫자"""
    today = timezone.localdate()
    open_tasks = my_tasks(user).filter(complete_flag='N')
    overdue = open_tasks.filter(due_at__lt=_day_start(today)).count()
    due_today = open_tasks.filter(due_at__gte=_day_start(today),
                                  due_at__lt=_day_start(today + datetime.timedelta(days=1))).count()
    due_soon = open_tasks.filter(
        due_at__gte=_day_start(today + datetime.timedelta(days=1)),
        due_at__lt=_day_start(today + datetime.timedelta(days=URGENT_DAYS + 1)),
    ).count()
    return {
        'open': open_tasks.count(),
        'done': my_tasks(user).filter(complete_flag='Y').count(),
        'overdue': overdue,
        'due_today': due_today,
        'due_soon': due_soon,
        'urgent': overdue + due_today + due_soon,
        'urgent_days': URGENT_DAYS,
    }


def _search(tasks, q):
    """업무 내용·프로젝트명·회의록명 검색 ('#'으로 시작하면 프로젝트 해시태그만)"""
    keyword = q.lstrip('#').strip()
    if not keyword:
        return tasks
    tagged_project_ids = ProjectHashtag.objects.filter(name__icontains=keyword, use_flag='Y').values('project_id')
    if q.startswith('#'):
        return tasks.filter(minutes__project_id__in=tagged_project_ids)
    return tasks.filter(
        Q(content__icontains=keyword) | Q(minutes__title__icontains=keyword)
        | Q(minutes__project__title__icontains=keyword) | Q(minutes__project_id__in=tagged_project_ids)
    )


def _with_relations(tasks):
    return tasks.select_related('minutes', 'minutes__project').prefetch_related(
        # 프로젝트 해시태그 (업무 -> 회의록 -> 프로젝트). 템플릿에서 task.minutes.project.active_hashtags
        Prefetch('minutes__project__hashtags',
                 queryset=ProjectHashtag.objects.filter(use_flag='Y').order_by('id'),
                 to_attr='active_hashtags'),
    )


def _by_due(rows, today):
    """지연된 업무부터, 마감일 빠른 순, 기한 없는 업무는 맨 뒤 (DB 마다 NULL 정렬 위치가 달라 파이썬에서 처리)"""
    rows.sort(key=lambda t: (t.due_date is None, t.due_date or today))
    return rows


def _parse_month(value, today):
    try:
        year, month = (int(v) for v in (value or '').split('-'))
        return datetime.date(year, month, 1)
    except (TypeError, ValueError):
        return today.replace(day=1)


def _list_context(tasks, tab, today):
    tasks = tasks.filter(complete_flag='Y' if tab == 'done' else 'N')
    tasks = tasks.order_by('-updated_at', '-id') if tab == 'done' else tasks.order_by('id')
    rows = [due_info(t, today) for t in _with_relations(tasks)]
    return {'tasks': rows if tab == 'done' else _by_due(rows, today)}


def _board_context(tasks, today):
    done_since = timezone.now() - datetime.timedelta(days=BOARD_DONE_DAYS)
    tasks = tasks.filter(Q(complete_flag='N') | Q(complete_flag='Y', updated_at__gte=done_since))
    rows = [due_info(t, today) for t in _with_relations(tasks.order_by('id'))]
    columns = []
    for state in (STATE_OPEN, STATE_DONE):
        items = [t for t in rows if t.state == state]
        if state == STATE_DONE:
            items.sort(key=lambda t: t.updated_at, reverse=True)
        else:
            _by_due(items, today)
        columns.append({'state': state, 'label': STATE_LABELS[state], 'tasks': items})
    return {'columns': columns, 'board_done_days': BOARD_DONE_DAYS}


def _calendar_context(tasks, month_start, today):
    cal = pycalendar.Calendar(firstweekday=6)  # 일요일 시작
    weeks = cal.monthdatescalendar(month_start.year, month_start.month)
    first, last = weeks[0][0], weeks[-1][-1]

    in_range = tasks.filter(due_at__gte=_day_start(first), due_at__lt=_day_start(last + datetime.timedelta(days=1)))
    by_day = {}
    for task in _with_relations(in_range.order_by('due_at', 'id')):
        due_info(task, today)
        by_day.setdefault(task.due_date, []).append(task)
    for items in by_day.values():
        items.sort(key=lambda t: t.state == STATE_DONE)  # 같은 날은 끝나지 않은 업무를 위로

    prev_month = (month_start - datetime.timedelta(days=1)).replace(day=1)
    next_month = (month_start + datetime.timedelta(days=32)).replace(day=1)
    return {
        'month_start': month_start,
        'prev_month': f'{prev_month:%Y-%m}',
        'next_month': f'{next_month:%Y-%m}',
        'this_month': f'{today:%Y-%m}',
        'weekday_names': ['일', '월', '화', '수', '목', '금', '토'],
        'weeks': [[{
            'date': day,
            'in_month': day.month == month_start.month,
            'is_today': day == today,
            'tasks': by_day.get(day, []),
            'extra': max(0, len(by_day.get(day, [])) - CALENDAR_DAY_LIMIT),
        } for day in week] for week in weeks],
        'day_limit': CALENDAR_DAY_LIMIT,
        'no_due_count': tasks.filter(complete_flag='N', due_at__isnull=True).count(),
    }


@login_required_page
def task_list(request):
    """
    업무 관리 (내 업무). view=list|board|calendar, q=검색어
    JS(검색/탭 전환/상태 변경) 요청이면 결과 부분(_task_items / _task_board / _task_calendar)만 돌려준다.
    """
    view = request.GET.get('view', 'list')
    if view not in VIEWS:
        view = 'list'
    tab = request.GET.get('tab', 'open')
    if tab not in ('open', 'done'):
        tab = 'open'
    q = request.GET.get('q', '').strip()
    today = timezone.localdate()

    tasks = _search(my_tasks(request.user), q)
    context = {'view': view, 'tab': tab, 'q': q, 'state_labels': STATE_LABELS}
    if view == 'board':
        context.update(_board_context(tasks, today))
        partial = 'tasks/_task_board.html'
    elif view == 'calendar':
        month_start = _parse_month(request.GET.get('month'), today)
        context.update(_calendar_context(tasks, month_start, today))
        context['month'] = f'{month_start:%Y-%m}'
        partial = 'tasks/_task_calendar.html'
    else:
        context.update(_list_context(tasks, tab, today))
        partial = 'tasks/_task_items.html'

    if is_ajax(request):
        return render(request, partial, context)
    context['stats'] = task_stats(request.user)
    context['partial'] = partial
    return render(request, 'tasks/task_list.html', context)


def _state_response(request, message):
    stats = task_stats(request.user)
    return JsonResponse({
        'message': message,
        'stats': stats,
        'alert_html': render_to_string('tasks/_task_alert.html', {'stats': stats}, request=request),
    })


@require_POST
@login_required_json
def task_complete_action(request, task_id):
    """
    업무 완료 / 완료 취소 (JSON 응답). complete=Y|N  (목록 화면의 체크박스)
    나에게 배정된 업무만 바꿀 수 있다. 응답에 바뀐 요약 숫자와 마감 알림 HTML 을 함께 준다.
    """
    task = my_tasks(request.user).filter(pk=task_id).first()
    if task is None:
        return json_error('업무를 찾을 수 없거나 나에게 배정된 업무가 아닙니다.', status=404)

    complete = request.POST.get('complete') == 'Y'
    task.complete_flag = 'Y' if complete else 'N'
    task.updated_by = request.user
    task.save(update_fields=['complete_flag', 'updated_by', 'updated_at'])
    return _state_response(request, '업무를 완료했습니다.' if complete else '업무를 진행 중으로 되돌렸습니다.')


@require_POST
@login_required_json
def task_status_action(request, task_id):
    """
    업무 상태 변경 (JSON 응답). status=O(진행 중)|D(완료)  (보드에서 카드를 끌어 놓거나 상태 선택)
    """
    task = my_tasks(request.user).filter(pk=task_id).first()
    if task is None:
        return json_error('업무를 찾을 수 없거나 나에게 배정된 업무가 아닙니다.', status=404)
    state = request.POST.get('status')
    if state not in STATE_LABELS:
        return json_error('업무 상태 값이 올바르지 않습니다.')

    task.complete_flag = 'Y' if state == STATE_DONE else 'N'
    task.updated_by = request.user
    task.save(update_fields=['complete_flag', 'updated_by', 'updated_at'])
    return _state_response(request, f"업무를 '{STATE_LABELS[state]}'(으)로 옮겼습니다.")


# ---------- 캘린더 내보내기 (.ics) ----------

def _ics_escape(text):
    return (text or '').replace('\\', '\\\\').replace(';', '\\;').replace(',', '\\,').replace('\r\n', '\\n').replace('\n', '\\n')


def _ics_fold(line):
    """RFC 5545: 한 줄은 75바이트 이하. 넘으면 CRLF + 공백으로 잇는다 (한글이 잘리지 않게 글자 단위로)"""
    out, current = [], ''
    for ch in line:
        limit = 75 if not out else 74  # 이어지는 줄은 앞의 공백 1바이트를 뺀다
        if len((current + ch).encode('utf-8')) > limit:
            out.append(current)
            current = ch
        else:
            current += ch
    out.append(current)
    return '\r\n '.join(out)


@login_required_page
def task_calendar_ics(request):
    """끝나지 않은 내 업무 중 마감일이 있는 것을 하루 종일 일정으로 내보낸다 (Google 캘린더, Outlook 등에서 가져오기)"""
    tasks = (my_tasks(request.user).filter(complete_flag='N', due_at__isnull=False)
             .select_related('minutes__project').order_by('due_at', 'id'))
    stamp = timezone.now().strftime('%Y%m%dT%H%M%SZ')
    host = request.get_host().split(':')[0] or 'modi'
    lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//MODI//Tasks//KO', 'CALSCALE:GREGORIAN',
             'METHOD:PUBLISH', 'X-WR-CALNAME:MODI 내 업무']
    for task in tasks:
        minutes = task.minutes
        due = timezone.localtime(task.due_at).date()
        url = request.build_absolute_uri(reverse('minutes_detail', args=[minutes.project_id, minutes.id]))
        lines += [
            'BEGIN:VEVENT',
            f'UID:task-{task.id}@{host}',
            f'DTSTAMP:{stamp}',
            f'DTSTART;VALUE=DATE:{due:%Y%m%d}',
            f'DTEND;VALUE=DATE:{due + datetime.timedelta(days=1):%Y%m%d}',
            f'SUMMARY:{_ics_escape("[MODI] " + (task.content or ""))}',
            f'DESCRIPTION:{_ics_escape(f"프로젝트: {minutes.project.title}" + chr(10) + f"회의: {minutes.title}" + chr(10) + url)}',
            f'URL:{url}',
            'END:VEVENT',
        ]
    lines.append('END:VCALENDAR')
    body = '\r\n'.join(_ics_fold(line) for line in lines) + '\r\n'
    response = HttpResponse(body, content_type='text/calendar; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="modi-tasks.ics"'
    return response

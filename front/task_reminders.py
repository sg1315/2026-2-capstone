"""
마감 리마인더: 하루 한 번, 담당자별로 '지연 / 오늘 마감 / 내일 마감' 업무를 묶어 메일 + 사이트 알림

실행 방법
- 자동: runserver 로 띄우면 settings.TASK_REMINDER_HOUR 시 이후 서버 안에서 하루 한 번 돈다 (front/apps.py)
- 수동: python manage.py send_task_reminders [--dry-run]  (배포 환경에서는 작업 스케줄러/cron 에 등록)

같은 날 두 번 돌아도 중복 발송하지 않는다: 오늘 이미 마감 알림(Notification.KIND_DUE)을 받은 사용자는 건너뛴다.
"""
import datetime
import logging
import threading
import time
from collections import defaultdict

from django.conf import settings
from django.core.mail import get_connection
from django.db import close_old_connections, connection
from django.urls import reverse
from django.utils import timezone

from base.models import Notification, Task, UserProject
from .task_mail import build_email, format_due

logger = logging.getLogger(__name__)

CHECK_INTERVAL_SECONDS = 300  # 자동 실행: 5분마다 발송 시각이 지났는지 확인


def _day_start(day):
    return timezone.make_aware(datetime.datetime.combine(day, datetime.time.min))


def collect_due_tasks(today):
    """{user: {'overdue': [...], 'today': [...], 'tomorrow': [...]}} 지금도 참여 중인 프로젝트의 미완료 업무만"""
    tasks = (Task.objects
             .filter(use_flag='Y', complete_flag='N', user__isnull=False, user__is_active=True,
                     minutes__use_flag='Y', due_at__lt=_day_start(today + datetime.timedelta(days=2)))
             .exclude(minutes__project__use_flag=False)
             .select_related('user', 'minutes__project')
             .order_by('due_at', 'id'))
    members = set(UserProject.objects.filter(use_flag='Y').values_list('user_id', 'project_id'))

    grouped = defaultdict(lambda: {'overdue': [], 'today': [], 'tomorrow': []})
    for task in tasks:
        if (task.user_id, task.minutes.project_id) not in members:
            continue  # 프로젝트에서 빠진 사람에게는 보내지 않는다
        due = timezone.localtime(task.due_at).date()
        key = 'overdue' if due < today else ('today' if due == today else 'tomorrow')
        grouped[task.user][key].append(task)
    return grouped


def _summary(groups):
    parts = []
    if groups['overdue']:
        parts.append(f"지연 {len(groups['overdue'])}건")
    if groups['today']:
        parts.append(f"오늘 마감 {len(groups['today'])}건")
    if groups['tomorrow']:
        parts.append(f"내일 마감 {len(groups['tomorrow'])}건")
    return ' · '.join(parts)


def _build_body(user, groups, task_list_url):
    total = sum(len(v) for v in groups.values())
    lines = [f'안녕하세요, {user.name or user.username}님.', '',
             f'오늘 확인할 업무가 {total}건 있습니다. ({_summary(groups)})', '']
    for key, title in (('overdue', '마감일이 지난 업무'), ('today', '오늘 마감'), ('tomorrow', '내일 마감')):
        if not groups[key]:
            continue
        lines.append(f'[{title}]')
        for task in groups[key]:
            minutes = task.minutes
            lines.append(f'- {task.content} (마감 {format_due(task.due_at)} · {minutes.project.title} · {minutes.title})')
        lines.append('')
    lines += ['내 업무 보기:', task_list_url, '', '감사합니다.', 'MODI 드림']
    return '\n'.join(lines)


def send_due_reminders(today=None, dry_run=False):
    """-> {'users': 대상 사용자 수, 'skipped': 오늘 이미 받은 사용자 수, 'mails': 보낸 메일 수}"""
    today = today or timezone.localdate()
    grouped = collect_due_tasks(today)
    already = set(Notification.objects.filter(
        kind=Notification.KIND_DUE, created_at__gte=_day_start(today),
        created_at__lt=_day_start(today + datetime.timedelta(days=1)),
    ).values_list('user_id', flat=True))

    targets = [(user, groups) for user, groups in grouped.items() if user.id not in already]
    result = {'users': len(targets), 'skipped': len(grouped) - len(targets), 'mails': 0}
    if dry_run or not targets:
        return result

    task_list_path = reverse('task_list')
    task_list_url = settings.SITE_URL.rstrip('/') + task_list_path
    # 알림을 먼저 남겨 '오늘 보냄' 표시로 쓴다 (메일이 실패해도 같은 날 다시 보내지 않음, 실패는 로그로 남김)
    Notification.objects.bulk_create([
        Notification(
            user_id=user.id, kind=Notification.KIND_DUE, link=task_list_path,
            message=f"오늘 확인할 업무가 {sum(len(v) for v in groups.values())}건 있습니다. ({_summary(groups)})",
        )
        for user, groups in targets
    ])

    mails = [(user, groups) for user, groups in targets if user.email]
    if not mails:
        return result
    try:
        with get_connection() as smtp:
            for user, groups in mails:
                total = sum(len(v) for v in groups.values())
                try:
                    smtp.send_messages([build_email(
                        f'[MODI] 오늘 확인할 업무 {total}건 ({_summary(groups)})',
                        _build_body(user, groups, task_list_url), user.email,
                    )])
                    result['mails'] += 1
                except Exception:
                    logger.exception('마감 리마인더 메일 발송 실패 (user_id=%s)', user.id)
    except Exception:
        logger.exception('마감 리마인더: SMTP 연결 실패')
    return result


# ---------- runserver 안에서 하루 한 번 자동 실행 ----------

_scheduler_started = False


def start_reminder_scheduler():
    """settings.TASK_REMINDER_HOUR 시 이후 하루 한 번 send_due_reminders() 를 부르는 백그라운드 스레드"""
    global _scheduler_started
    hour = getattr(settings, 'TASK_REMINDER_HOUR', None)
    if hour is None or _scheduler_started:
        return
    _scheduler_started = True

    def loop():
        last_run = None
        while True:
            now = timezone.localtime()
            if now.hour >= hour and last_run != now.date():
                close_old_connections()
                try:
                    result = send_due_reminders(now.date())
                    logger.info('마감 리마인더 발송: %s', result)
                    last_run = now.date()
                except Exception:
                    logger.exception('마감 리마인더 자동 실행 실패')  # 다음 확인 때 다시 시도
                finally:
                    connection.close()
            time.sleep(CHECK_INTERVAL_SECONDS)

    threading.Thread(target=loop, name='task-reminder', daemon=True).start()

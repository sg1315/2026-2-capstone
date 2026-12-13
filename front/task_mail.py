"""
업무 배정 알림 메일 (SMTP: settings.EMAIL_*)

- 담당자별로 한 통씩 묶어서 보낸다 (업무 3건을 배정받으면 메일 3통이 아니라 1통)
- SMTP 연결은 한 번만 열어 여러 통을 보낸다
- 요청을 붙잡지 않도록 트랜잭션 커밋 뒤 백그라운드 스레드에서 보낸다 (send_task_assignment_mails_later)
- 발송에 성공한 업무만 send_flag='Y'. 실패한 업무는 'N' 으로 남아 다음 '배정 저장' 때 다시 보낸다
"""
import logging
import threading
from collections import defaultdict
from email.utils import make_msgid

from django.conf import settings
from django.core.mail import EmailMessage, get_connection
from django.db import close_old_connections, connection, transaction
from django.utils import timezone

from base.models import Task

logger = logging.getLogger(__name__)

WEEKDAYS = '월화수목금토일'


def send_task_assignment_mails_later(task_ids, task_list_url):
    """현재 트랜잭션이 커밋된 뒤 백그라운드에서 배정 메일을 보낸다. task_list_url: 메일의 '내 업무 보기' 링크 (절대 주소)"""
    task_ids = tuple(task_ids)
    if not task_ids:
        return
    transaction.on_commit(lambda: threading.Thread(
        target=_run_in_thread, args=(task_ids, task_list_url), daemon=True,
    ).start())


def _run_in_thread(task_ids, task_list_url):
    close_old_connections()
    try:
        send_task_assignment_mails(task_ids, task_list_url)
    except Exception:
        logger.exception('업무 배정 메일 발송 중 오류 (task_ids=%s)', task_ids)
    finally:
        connection.close()  # 스레드마다 DB 연결이 따로 열리므로 직접 닫는다


def format_due(due_at):
    if not due_at:
        return '미정'
    day = timezone.localtime(due_at).date()
    return f'{day:%Y.%m.%d} ({WEEKDAYS[day.weekday()]})'


def _build_message(user, tasks, task_list_url):
    name = user.name or user.username
    lines = [
        f'안녕하세요, {name}님.',
        '',
        f'MODI에서 새로운 업무 {len(tasks)}건이 배정되었습니다.' if len(tasks) > 1
        else 'MODI에서 새로운 업무가 배정되었습니다.',
        '',
    ]
    for no, task in enumerate(tasks, 1):
        minutes = task.minutes
        lines += [
            f'[업무 {no}]' if len(tasks) > 1 else '[업무]',
            f'- 내용: {task.content}',
            f'- 마감일: {format_due(task.due_at)}',
            f'- 프로젝트: {minutes.project.title}',
            f'- 회의: {minutes.title}',
            '',
        ]
    if task_list_url:
        lines += ['내 업무 보기:', task_list_url, '']
    lines += ['업무 내용을 확인하고 마감일까지 완료해 주세요.', '', '감사합니다.', 'MODI 드림']

    subject = (f'[MODI] 새로운 업무 {len(tasks)}건이 배정되었습니다.' if len(tasks) > 1
               else f'[MODI] 새로운 업무가 배정되었습니다: {tasks[0].content[:40]}')
    return build_email(subject, '\n'.join(lines), user.email)


def build_email(subject, body, to_email):
    """MODI 발신 메일 한 통. 업무 배정 / 마감 리마인더 공통"""
    return EmailMessage(
        subject, body, settings.DEFAULT_FROM_EMAIL, [to_email],
        # 기본 Message-ID 는 PC 이름(예: @SG-DESKTOP.kornet)으로 붙어 스팸으로 분류되기 쉽다 -> 발신 주소의 도메인 사용
        headers={'Message-ID': make_msgid(domain=settings.EMAIL_HOST_USER.rpartition('@')[2] or None)},
    )


def send_task_assignment_mails(task_ids, task_list_url=''):
    """배정 메일을 바로 보낸다 -> 발송한 메일 수. 담당자가 없거나 이메일이 없는 업무는 건너뛴다"""
    tasks = (Task.objects
             .filter(pk__in=task_ids, use_flag='Y', user__isnull=False)
             .exclude(send_flag='Y')
             .select_related('user', 'minutes__project')
             .order_by('due_at', 'id'))

    by_user = defaultdict(list)
    for task in tasks:
        if task.user.email:
            by_user[task.user].append(task)
    if not by_user:
        return 0

    sent = 0
    with get_connection() as smtp:  # 연결 한 번으로 여러 통
        for user, user_tasks in by_user.items():
            try:
                if smtp.send_messages([_build_message(user, user_tasks, task_list_url)]) == 1:
                    Task.objects.filter(pk__in=[t.id for t in user_tasks]).update(send_flag='Y')
                    sent += 1
            except Exception:
                logger.exception('업무 배정 메일 발송 실패 (user_id=%s, task_ids=%s)',
                                 user.id, [t.id for t in user_tasks])
    return sent

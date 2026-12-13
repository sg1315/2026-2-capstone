"""
사이트 안 알림 (헤더 종 아이콘)

만드는 곳
- 업무 배정 저장 (minutes_views.minutes_tasks_save_action) -> ASSIGN / CHANGE
- 마감 리마인더 (task_reminders.send_due_reminders)       -> DUE (사용자별 하루 한 건)
- 회의록 AI 분석 끝 (base/ai/pipeline.py)                 -> AI (회의록 작성자에게)
"""
from django.urls import reverse

from base.models import Notification, Task

RECENT_LIMIT = 20  # 헤더 알림 목록에 보여줄 개수


def notify(user_id, kind, message, link='', task_id=None):
    return Notification.objects.create(
        user_id=user_id, kind=kind, message=message[:500], link=link[:500], task_id=task_id,
    )


def notify_task_assignments(changes):
    """
    changes: [(task_id, kind)]  kind = Notification.KIND_ASSIGN | KIND_CHANGE
    담당자에게 업무 배정/변경 알림을 만든다. (트랜잭션 안에서 불러도 된다)
    """
    if not changes:
        return
    kinds = dict(changes)
    tasks = (Task.objects.filter(pk__in=kinds, use_flag='Y', user__isnull=False)
             .select_related('minutes__project'))
    rows = []
    for task in tasks:
        minutes = task.minutes
        content = (task.content or '').strip()
        short = content if len(content) <= 60 else content[:60] + '…'
        if kinds[task.id] == Notification.KIND_CHANGE:
            message = f"배정된 업무가 변경되었습니다: {short}"
        else:
            message = f"새 업무가 배정되었습니다: {short}"
        rows.append(Notification(
            user_id=task.user_id,
            kind=kinds[task.id],
            message=f'{message} ({minutes.project.title} · {minutes.title})'[:500],
            link=reverse('minutes_detail', args=[minutes.project_id, minutes.id]) + '#taskSection',
            task_id=task.id,
        ))
    Notification.objects.bulk_create(rows)


def unread_count(user):
    return Notification.objects.filter(user=user, read_flag='N').count()


def recent_notifications(user, limit=RECENT_LIMIT):
    return list(Notification.objects.filter(user=user).order_by('-created_at', '-id')[:limit])

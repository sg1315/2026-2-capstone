"""사이트 안 알림 (헤더 종 아이콘): 목록 조각, 읽지 않은 수, 열기(읽음 처리 후 이동), 모두 읽음"""
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST

from base.models import Notification
from ..notifications import recent_notifications, unread_count
from .common import home_url, login_required_json, login_required_page


@require_GET
@login_required_page
def notification_list(request):
    """헤더 알림 목록 (HTML 조각). 종 아이콘을 누를 때 받아온다"""
    return render(request, 'includes/_notification_items.html', {
        'notifications': recent_notifications(request.user),
    })


@require_GET
@login_required_json
def notification_count(request):
    """읽지 않은 알림 수 (JSON). 헤더가 주기적으로 확인해 숫자를 갱신한다"""
    return JsonResponse({'unread': unread_count(request.user)})


@require_GET
@login_required_page
def notification_open(request, notification_id):
    """알림을 읽음 처리하고 알림의 주소로 이동 (사이트 안 주소만)"""
    notification = get_object_or_404(Notification, pk=notification_id, user=request.user)
    if notification.read_flag != 'Y':
        notification.read_flag = 'Y'
        notification.save(update_fields=['read_flag'])
    link = notification.link
    if not link or not url_has_allowed_host_and_scheme(link, allowed_hosts={request.get_host()}):
        link = home_url(request.user)
    return redirect(link)


@require_POST
@login_required_json
def notification_read_all_action(request):
    """모두 읽음 (JSON)"""
    Notification.objects.filter(user=request.user, read_flag='N').update(read_flag='Y')
    return JsonResponse({'message': '알림을 모두 읽음으로 표시했습니다.', 'unread': 0})

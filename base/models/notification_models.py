from django.db import models

from base.models.user_models import User
from base.models.task_models import Task


class Notification(models.Model):
    """사이트 안 알림 (헤더 종 아이콘). 업무 배정·변경, 마감 알림, AI 분석 결과"""
    KIND_ASSIGN = 'ASSIGN'   # 새 업무 배정
    KIND_CHANGE = 'CHANGE'   # 배정된 업무의 내용·마감일 변경
    KIND_DUE = 'DUE'         # 마감 리마인더 (하루 한 번, 사용자별 묶음)
    KIND_AI = 'AI'           # 회의록 AI 분석 완료/실패 (회의록 작성자에게)
    KIND_CHOICES = [
        (KIND_ASSIGN, '업무 배정'),
        (KIND_CHANGE, '업무 변경'),
        (KIND_DUE, '마감 알림'),
        (KIND_AI, 'AI 분석'),
    ]

    user = models.ForeignKey(User, on_delete=models.CASCADE, db_constraint=False, related_name='notifications',
                             verbose_name='받는 사람')
    kind = models.CharField('종류', max_length=10, choices=KIND_CHOICES)
    message = models.CharField('내용', max_length=500)
    link = models.CharField('이동 주소', max_length=500, blank=True, default='')
    task = models.ForeignKey(Task, on_delete=models.SET_NULL, db_constraint=False, blank=True, null=True,
                             related_name='+', verbose_name='관련 업무')
    read_flag = models.CharField('읽음 여부', max_length=1, default='N', choices=[('N', 'N'), ('Y', 'Y')])
    created_at = models.DateTimeField('생성일시', auto_now_add=True)

    class Meta:
        db_table = 'notification'
        verbose_name = '알림'
        verbose_name_plural = verbose_name
        indexes = [models.Index(fields=['user', 'read_flag', '-created_at'], name='notification_user_idx')]

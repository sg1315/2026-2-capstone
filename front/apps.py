import os
import sys

from django.apps import AppConfig


class FrontConfig(AppConfig):
    name = 'front'

    def ready(self):
        # runserver 로 띄운 경우에만 마감 리마인더 자동 실행 스레드를 켠다.
        # 자동 재시작(autoreload)을 쓰면 실제 서버는 RUN_MAIN='true' 인 자식 프로세스라 그쪽에서만 켠다.
        # (같은 날 두 번 돌아도 task_reminders 가 중복 발송을 막는다)
        if 'runserver' in sys.argv and (os.environ.get('RUN_MAIN') == 'true' or '--noreload' in sys.argv):
            from .task_reminders import start_reminder_scheduler
            start_reminder_scheduler()

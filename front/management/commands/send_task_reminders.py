from django.core.management.base import BaseCommand

from front.task_reminders import send_due_reminders


class Command(BaseCommand):
    help = "마감 리마인더: 지연 / 오늘 마감 / 내일 마감 업무를 담당자별로 묶어 메일 + 사이트 알림 (하루 한 번, 중복 발송 안 함)"

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='보내지 않고 대상 사용자 수만 출력')

    def handle(self, *args, **options):
        result = send_due_reminders(dry_run=options['dry_run'])
        prefix = '[미리보기] ' if options['dry_run'] else ''
        self.stdout.write(self.style.SUCCESS(
            f"{prefix}대상 {result['users']}명 · 오늘 이미 받음 {result['skipped']}명 · 메일 {result['mails']}통 발송"
        ))

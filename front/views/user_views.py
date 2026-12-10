import re

from django.conf import settings
from django.db.models import Q
from django.contrib import auth, messages
from django.http import HttpRequest, JsonResponse
from django.shortcuts import redirect, render

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.urls import reverse
from django.views.decorators.http import require_POST

from base.models import User

from .common import anonymous_only, json_error, json_success, login_required_json, login_required_page

import secrets
import time
from django.core.mail import send_mail


def main(request):
    return render(request, 'main/main.html')

def user_login(request):
    """
    로그인
    :param request:
    :return:
    """

    if request.user.is_authenticated:
        return redirect(settings.LOGIN_REDIRECT_URL)  # 프로젝트 목록

    if request.method == 'POST':
        username = request.POST.get('username')
        password = request.POST.get('password')
        remember_session = request.POST.get('remember_session')

        user = auth.authenticate(username=username, password=password)

        if user is not None:
            auth.login(request, user)
            if remember_session:
                request.session.set_expiry(60 * 60 * 24 * 14) # 2주
            else:
                request.session.set_expiry(0)

            # 현재 세션 키 저장 (이전에 로그인된 세션은 미들웨어에서 로그아웃 처리)
            request.session.save()
            User.objects.filter(pk=user.pk).update(session_key=request.session.session_key)

            return redirect(settings.LOGIN_REDIRECT_URL)  # 로그인 후 프로젝트 목록

        else:
            messages.error(request, '아이디 또는 비밀번호가 올바르지 않습니다.')
            return redirect('user_login')

    return render(request, 'user/user_login.html')

def user_logout(request):
    """
    로그아웃
    """
    if request.method == 'POST':
        auth.logout(request)

    return redirect(settings.LOGOUT_REDIRECT_URL)  # 메인 페이지

@anonymous_only
def user_signup(request: HttpRequest):
    """
    회원가입
    """
    return render(request, 'user/user_signup.html')

def user_signup_action(request: HttpRequest):
    """
    사용자 등록
    """
    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        name = request.POST.get('name', '').strip()
        email = request.POST.get('email', '').strip()
        password = request.POST.get('password', '').strip()
        confirm_password = request.POST.get('confirm_password', '').strip()

        # 아이디 중복 확인
        username_check = User.objects.filter(username=username)
        if username_check:
            return JsonResponse({'message': '이미 사용 중인 아이디입니다.'}, status=400)

        # 이메일 중복 확인
        email_check = User.objects.filter(email__iexact=email).exists()
        if email_check:
            return JsonResponse({'message': '이미 사용 중인 이메일입니다.'}, status=400)

        if not password or not confirm_password:
            return JsonResponse({'message': '비밀번호를 입력해주세요.'}, status=400)

        if password or confirm_password:
            if password != confirm_password:
                return JsonResponse({'message': '비밀번호와 확인 비밀번호가 일치하지 않습니다.'}, status=400)

        user = User.objects.create_user(username=username, name=name, email=email, password=password, is_superuser=False)
        user.save()

        return JsonResponse({'message': '회원가입이 완료되었습니다.'}, status=200)

    return JsonResponse({'error': '잘못된 요청입니다.'}, status=400)

def user_username_check(request: HttpRequest):
    """
    실시간 아이디 중복 확인
    """
    if request.method == 'GET':
        username = request.GET.get('username', '').strip()

        if not username:
            return JsonResponse({
                'available': False,
                'message': '아이디를 입력해주세요.'
            }, status=400)

        username_check = User.objects.filter(username__iexact=username).exists()

        if username_check:
            return JsonResponse({
                'available': False,
                'message': '이미 사용 중인 아이디입니다.'
            })

        return JsonResponse({
            'available': True,
            'message': '사용 가능한 아이디입니다.'
        })

    return JsonResponse({'error': '잘못된 요청입니다.'}, status=400)

def user_email_check(request: HttpRequest):
    """
    실시간 이메일 중복 확인
    """
    if request.method == 'GET':
        email = request.GET.get('email', '').strip()

        if not email:
            return JsonResponse({
                'available': False,
                'message': '이메일을 입력해주세요.'
            }, status=400)

        email_check = User.objects.filter(email__iexact=email).exists()

        if email_check:
            return JsonResponse({
                'available': False,
                'message': '이미 사용 중인 이메일입니다.'
            })

        return JsonResponse({
            'available': True,
            'message': '사용 가능한 이메일입니다.'
        })

    return JsonResponse({'error': '잘못된 요청입니다.'}, status=400)


USER_SEARCH_LIMIT = 10


@login_required_json
def user_search(request):
    """
    사용자 검색 (프로젝트 참여자 추가용, JSON 응답)
    - 아이디 또는 이름에 검색어가 포함된 사용자, 최대 10명
    - 본인·비활성 계정 제외, 이메일 등 개인정보는 돌려주지 않음
    """
    q = request.GET.get('q', '').strip().lstrip('@')
    if not q:
        return JsonResponse({'users': []})

    users = (
        User.objects.filter(is_active=True)
        .filter(Q(username__icontains=q) | Q(name__icontains=q))
        .exclude(pk=request.user.pk)
        .order_by('username')[:USER_SEARCH_LIMIT]
    )
    return JsonResponse({
        'users': [{'id': u.id, 'username': u.username, 'name': u.name or ''} for u in users],
    })


def user_find_id(request):
    """아이디 찾기"""

    # 인증번호 발송
    if request.method == 'POST' and request.POST.get('action') == 'send_code':
        email = request.POST.get('email', '').strip()

        if not email:
            messages.error(request, '이메일을 입력해 주세요.')
            return render(request, 'user/user_find_id.html')

        # 이메일과 일치하는 회원 확인
        user = User.objects.filter(
            email__iexact=email,
            is_active=True
        ).first()

        if not user:
            messages.error(request, '입력하신 이메일로 가입된 회원을 찾을 수 없습니다.')
            return render(request, 'user/user_find_id.html')

        # 6자리 인증번호 생성
        verification_code = str(secrets.randbelow(900000) + 100000)

        # 인증번호 이메일 발송
        try:
            send_mail(
                '[MODI] 아이디 찾기 인증번호',
                f'인증번호는 [{verification_code}] 입니다.\n\n'
                '인증번호는 발송 시점부터 5분 동안 유효합니다.',
                settings.DEFAULT_FROM_EMAIL,
                [email],
                fail_silently=False,
            )
        except Exception as e:
            messages.error(
                request,
                f'이메일 발송 오류: {type(e).__name__} - {str(e)}'
            )
            return render(request, 'user/user_find_id.html')

        # 세션에 인증정보 저장
        request.session['find_id_code'] = verification_code
        request.session['find_id_user_id'] = user.pk
        request.session['find_id_code_created'] = time.time()
        request.session['find_id_attempts'] = 0

        messages.success(request, '인증번호를 이메일로 발송했습니다.')

        return render(request, 'user/user_find_id.html', {
            'verification_sent': True,
        })

    # 인증번호 확인
    elif request.method == 'POST' and request.POST.get('action') == 'verify_code':
        input_code = request.POST.get('verification_code', '').strip()

        saved_code = request.session.get('find_id_code')
        user_id = request.session.get('find_id_user_id')
        created_at = request.session.get('find_id_code_created')
        attempts = request.session.get('find_id_attempts', 0)

        # 인증정보 확인
        if not saved_code or not user_id or not created_at:
            messages.error(request, '인증번호를 다시 발송해 주세요.')
            return render(request, 'user/user_find_id.html')

        # 인증번호 유효시간 확인 (5분)
        if time.time() - created_at > 300:
            request.session.pop('find_id_code', None)
            request.session.pop('find_id_user_id', None)
            request.session.pop('find_id_code_created', None)
            request.session.pop('find_id_attempts', None)

            messages.error(request, '인증번호가 만료되었습니다. 다시 발송해 주세요.')
            return render(request, 'user/user_find_id.html')

        # 인증 시도 횟수 제한
        if attempts >= 5:
            request.session.pop('find_id_code', None)
            request.session.pop('find_id_user_id', None)
            request.session.pop('find_id_code_created', None)
            request.session.pop('find_id_attempts', None)

            messages.error(request, '인증번호 입력 횟수를 초과했습니다. 다시 발송해 주세요.')
            return render(request, 'user/user_find_id.html')

        request.session['find_id_attempts'] = attempts + 1

        # 인증번호 비교
        if not secrets.compare_digest(input_code, saved_code):
            messages.error(request, '인증번호가 올바르지 않습니다.')
            return render(request, 'user/user_find_id.html', {
                'verification_sent': True,
            })

        # 사용자 조회
        user = User.objects.filter(
            pk=user_id,
            is_active=True
        ).first()

        if not user:
            messages.error(request, '회원 정보를 확인할 수 없습니다.')
            return render(request, 'user/user_find_id.html')

        # 인증 성공
        request.session.pop('find_id_code', None)
        request.session.pop('find_id_user_id', None)
        request.session.pop('find_id_code_created', None)
        request.session.pop('find_id_attempts', None)

        return render(request, 'user/user_find_id.html', {
            'verified': True,
            'found_username': user.username,
        })

    return render(request, 'user/user_find_id.html')


def user_find_password(request):
    """비밀번호 찾기"""

    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        email = request.POST.get('email', '').strip()

        if not username or not email:
            messages.error(request, '아이디와 이메일을 모두 입력해 주세요.')
            return render(request, 'user/user_find_password.html')

        user = User.objects.filter(
            username__iexact=username,
            email__iexact=email,
            is_active=True
        ).first()

        if not user:
            messages.error(request, '입력하신 정보와 일치하는 회원을 찾을 수 없습니다.')
            return render(request, 'user/user_find_password.html')

        password_chars = [
            secrets.choice('abcdefghijklmnopqrstuvwxyz'),
            secrets.choice('ABCDEFGHIJKLMNOPQRSTUVWXYZ'),
            secrets.choice('0123456789'),
            secrets.choice('!@#$%^&*()_+-='),
        ]

        password_pool = (
            'abcdefghijklmnopqrstuvwxyz'
            'ABCDEFGHIJKLMNOPQRSTUVWXYZ'
            '0123456789'
            '!@#$%^&*()_+-='
        )

        password_chars.extend(
            secrets.choice(password_pool) for _ in range(8)
        )

        secrets.SystemRandom().shuffle(password_chars)
        temporary_password = ''.join(password_chars)

        print('===== 이메일 설정 확인 =====')
        print('EMAIL_HOST_USER:', repr(settings.EMAIL_HOST_USER))
        print('DEFAULT_FROM_EMAIL:', repr(settings.DEFAULT_FROM_EMAIL))
        print('수신 주소:', repr(user.email))

        try:
            send_count = send_mail(
                '[MODI] 임시 비밀번호 안내',
                f'{user.username} 회원님, 안녕하세요.\n\n'
                f'요청하신 임시 비밀번호를 안내해 드립니다.\n\n'
                f'임시 비밀번호: {temporary_password}\n\n'
                '로그인 후 개인정보 설정에서 비밀번호를 변경해 주세요.',
                settings.DEFAULT_FROM_EMAIL,
                [user.email],
                fail_silently=False,
            )

            if send_count != 1:
                raise Exception('이메일 발송에 실패했습니다.')

        except Exception as e:
            print('===== 임시 비밀번호 발송 오류 =====')
            print(type(e).__name__)
            print(str(e))

            messages.error(request, '임시 비밀번호 발송에 실패했습니다. 잠시 후 다시 시도해 주세요.')
            return render(request, 'user/user_find_password.html')

        user.set_password(temporary_password)
        user.save(update_fields=['password'])

        messages.success(request, '임시 비밀번호를 이메일로 발송했습니다. 이메일을 확인해 주세요.')

        return render(request, 'user/user_find_password.html')

    return render(request, 'user/user_find_password.html')



# 비밀번호 규칙: 회원가입 화면(user_signup.html)과 동일 - 영문·숫자·특수문자 조합 8자 이상
PASSWORD_PATTERN = re.compile(r"""^(?=.*[a-zA-Z])(?=.*\d)(?=.*[!@#$%^&*()_+~`\-={}\[\]:;"'<>,.?/]).{8,}$""")
PASSWORD_RULE_MESSAGE = '비밀번호는 영문, 숫자, 특수문자 조합 8자 이상이어야 합니다.'


@login_required_page
def user_profile(request):
    """
    개인정보 설정 화면 (이름·이메일 수정, 비밀번호 변경)
    """
    return render(request, 'user/user_profile.html')


@require_POST
@login_required_json
def user_profile_update_action(request):
    """
    개인정보 수정 (JSON 응답)
    - 이름·이메일 수정
    - 새 비밀번호를 입력한 경우에만 현재 비밀번호 확인 후 변경
    """
    user = request.user
    name = request.POST.get('name', '').strip()
    email = request.POST.get('email', '').strip()
    current_password = request.POST.get('current_password', '')
    new_password = request.POST.get('new_password', '')
    confirm_password = request.POST.get('confirm_password', '')

    errors = {}
    if len(name) > User._meta.get_field('name').max_length:
        errors['name'] = '이름은 50자 이하로 입력해 주세요.'
    if not email:
        errors['email'] = '이메일은 필수 입력값입니다.'
    else:
        try:
            validate_email(email)
        except ValidationError:
            errors['email'] = '올바른 이메일 주소를 입력해 주세요.'

    # 새 비밀번호·확인 중 하나라도 입력하면 비밀번호 변경 (회원가입과 같은 규칙)
    change_password = bool(new_password or confirm_password)
    if change_password:
        if not current_password:
            errors['current_password'] = '현재 비밀번호를 입력해 주세요.'
        elif not user.check_password(current_password):
            errors['current_password'] = '현재 비밀번호가 올바르지 않습니다.'

        if not new_password:
            errors['new_password'] = '비밀번호를 입력해주세요.'
        elif not PASSWORD_PATTERN.match(new_password):
            errors['new_password'] = PASSWORD_RULE_MESSAGE

        if not confirm_password:
            errors['confirm_password'] = '비밀번호 확인을 입력해주세요.'
        elif new_password and new_password != confirm_password:
            errors['confirm_password'] = '비밀번호가 일치하지 않습니다.'

    if errors:
        return json_error('입력값을 확인해 주세요.', errors)

    user.name = name or None
    user.email = email
    if change_password:
        user.set_password(new_password)
    user.save()

    if change_password:
        # 비밀번호 변경 완료 -> 로그아웃 후 새 비밀번호로 다시 로그인
        auth.logout(request)
        messages.success(request, '비밀번호가 변경되었습니다. 새 비밀번호로 다시 로그인해 주세요.')
        return json_success('비밀번호가 변경되었습니다.', reverse('user_login'))

    messages.success(request, '개인정보가 저장되었습니다.')
    return json_success('개인정보가 저장되었습니다.', reverse('user_profile'))

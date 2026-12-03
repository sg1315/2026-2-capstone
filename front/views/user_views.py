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

        username_check = User.objects.filter(username=username)
        if username_check:
            return JsonResponse({'message': '현재 사용중인 아이디입니다.'}, status=400)

        if not password or not confirm_password:
            return JsonResponse({'message': '비밀번호를 입력해주세요.'}, status=400)

        if password or confirm_password:
            if password != confirm_password:
                return JsonResponse({'message': '비밀번호와 확인 비밀번호가 일치하지 않습니다.'}, status=400)

        user = User.objects.create_user(username=username, name=name, email=email, password=password, is_superuser=False)
        user.save()

        return JsonResponse({'message': '회원가입이 완료되었습니다.'}, status=200)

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

# MODI

AI를 기반으로 자동화된 회의록과 업무리스트 생성을 지원하는 앱입니다.

## 프로젝트 소개

팀 프로젝트 회의는 녹음은 해 두어도 정리하는 데 시간이 오래 걸리고, 회의에서 정한 "누가 무엇을 언제까지"가 흐지부지되기 쉽습니다.
MODI 는 회의 녹음 파일만 올리면 다음 과정을 자동으로 처리합니다.

1. **음성 → 텍스트**: Naver CLOVA Speech 로 화자를 구분해 회의 음성을 텍스트로 변환
2. **회의 정리**: Claude 가 변환 원문, 작성자 메모, 프로젝트 계획서·회의 자료, 바로 이전 회의의 정리본을 함께 읽고 회의 개요 / 지난 회의 요약 / 주요 논의 / 결정 사항 / 추후 논의로 정리
3. **업무 추출**: 회의에서 누군가 맡기로 한 일, 결정 사항을 실행하는 데 필요한 일, 추후 논의 안건을 다음 회의 전에 준비하는 일을 업무 목록(내용, 담당자, 마감일)으로 추출
4. **검토 · 배정**: 사람이 AI 정리와 업무를 확인·수정하고 프로젝트 참여자에게 배정하면 담당자에게 알림 메일 발송 (담당자별로 한 통에 묶음)
5. **업무 관리**: 각자 자신에게 배정된 업무를 목록 · 보드(진행 중 / 완료) · 캘린더로 보고 완료 처리하며, 마감이 다가오면 매일 리마인더 메일과 사이트 알림을 받음

- 개발 기간: 2026-09-03 ~ 2026-12-12
- 서비스 링크: (배포 시 추가)

## 기술 스택

`Front-End`  
<img src="https://img.shields.io/badge/HTML5-E34F26?style=flat-square&logo=html5&logoColor=white"/>
<img src="https://img.shields.io/badge/CSS3-1572B6?style=flat-square&logo=css3&logoColor=white"/>
<img src="https://img.shields.io/badge/JavaScript-F7DF1E?style=flat-square&logo=javascript&logoColor=black"/>

`Back-End`  
<img src="https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white"/>
<img src="https://img.shields.io/badge/Django-092E20?style=flat-square&logo=django&logoColor=white"/>
<img src="https://img.shields.io/badge/MySQL-4479A1?style=flat-square&logo=mysql&logoColor=white"/>

`AI`  
<img src="https://img.shields.io/badge/Claude_API-D97757?style=flat-square&logo=anthropic&logoColor=white"/>
<img src="https://img.shields.io/badge/CLOVA_Speech-03C75A?style=flat-square&logo=naver&logoColor=white"/>

`Communication`  
<img src="https://img.shields.io/badge/github-181717?style=flat-square&logo=github&logoColor=white">

## 사용 라이브러리 및 API

| 구분 | 이름 | 용도 |
| --- | --- | --- |
| 프레임워크 | Django 6.1 | 웹 서버, ORM, 템플릿, 인증 |
| DB | MySQL (`mysqlclient`) | 사용자 / 프로젝트 / 회의록 / 업무 저장 |
| AI | Claude API (`anthropic`) | 회의 정리 + 업무 추출 (structured outputs) |
| AI | Naver CLOVA Speech (`requests`) | 회의 음성 → 텍스트 변환 (화자 구분) |
| 문서 파싱 | `python-docx`, `python-pptx`, `openpyxl`, `pypdf` | 계획서·회의 자료(docx/pptx/xlsx/pdf/hwpx 등)에서 텍스트 추출 |
| 메일 | Gmail SMTP (`django.core.mail`) | 업무 배정 알림, 마감 리마인더, 아이디 찾기 인증번호, 임시 비밀번호 메일 발송 |

## 전체 아키텍처

```mermaid
flowchart LR
    subgraph Client["브라우저"]
        UI["Django Template<br/>HTML · CSS · JS<br/>(static/js/common.js)"]
    end

    subgraph Server["Django 서버"]
        direction TB
        Views["front/views<br/>화면 · Action(JSON) 뷰"]
        Models["base/models<br/>User · Project · Minutes · Task · Notification"]
        AI["base/ai<br/>pipeline · clova · claude · documents · prompts"]
        Thread["백그라운드 스레드<br/>(회의록 분석)"]
        Mail["front/task_mail.py<br/>백그라운드 스레드<br/>(업무 배정 메일)"]
        Reminder["front/task_reminders.py<br/>매일 1회 (runserver 자동 / 명령어)<br/>(마감 리마인더)"]
        Views --> Models
        Views -- "분석 시작" --> Thread
        Thread --> AI
        Views -- "업무 재생성" --> AI
        Views -- "배정 저장" --> Mail
        AI --> Models
    end

    DB[("MySQL")]
    Media[("media/<br/>업로드 파일")]
    Clova["Naver CLOVA Speech"]
    Claude["Anthropic Claude API"]
    SMTP["Gmail SMTP"]

    UI -- "페이지 요청 / fetch(JSON)" --> Views
    Models --> DB
    Views --> Media
    AI -- "음성 파일" --> Clova
    AI -- "원문 + 메모 + 참고 문서 + 지난 회의 정리본" --> Claude
    Mail -- "업무 배정 메일" --> SMTP
    Reminder -- "마감 리마인더" --> SMTP
    Reminder --> Models
    Views -- "인증번호 · 임시 비밀번호" --> SMTP
```

- **화면 / Action 분리**: 화면 뷰는 HTML 을 렌더링하고, 저장·삭제 같은 `...Action` 뷰는 JSON(`{message, redirect_url}` / `{message, errors}`)으로 응답합니다. `common.js` 의 `submitForm` 이 이를 받아 오류 표시나 페이지 이동을 처리합니다.
- **비동기 분석**: 음성 변환과 AI 정리는 수 분이 걸릴 수 있어 요청을 붙잡지 않도록 트랜잭션 커밋 후 백그라운드 스레드에서 실행하고, 진행 상태는 `Minutes.ai_status` 로 관리합니다.
- **비동기 메일**: 업무 배정 메일도 저장 응답을 기다리게 하지 않도록 커밋 후 백그라운드 스레드에서 보냅니다. SMTP 연결 한 번으로 담당자별 메일을 보내고, 발송에 성공한 업무만 `Task.send_flag='Y'` 로 표시합니다.
- **공통 화면 값**: `front/context_processors.py` 가 모든 화면에 홈 링크, 사이드바 숫자(참여 프로젝트 수 · 진행 중인 내 업무 수), 최근 프로젝트 목록, 읽지 않은 알림 수를 넣어 줍니다.
- **사이트 안 알림**: 업무 배정 · 변경, 마감 리마인더, AI 분석 완료 · 실패를 `Notification` 에 남기고 헤더 종 아이콘에서 보여줍니다. 읽지 않은 수는 60초마다 확인합니다.
- **권한**: 모든 화면은 로그인한 사용자가 참여 중인 프로젝트의 데이터만 조회합니다. 회의록 수정·삭제·업무 배정은 회의록 작성자 또는 프로젝트 생성자만 할 수 있습니다. 업로드 파일은 `/media/` 를 직접 공개하지 않고 권한을 확인한 뒤 내려줍니다.
- **중복 로그인 방지**: `DuplicationLoginMiddleware` 가 다른 기기에서 로그인하면 기존 세션을 로그아웃시킵니다.

### 디렉터리 구조

```
2026-2-capstone/
├── config/                 # Django 설정 (settings.py, urls.py, local_settings.py ← 직접 생성, 저장소에 올리지 않음)
├── base/                   # 도메인 계층
│   ├── models/             #   user / project / minutes / task / notification 모델
│   ├── ai/                 #   AI 분석 파이프라인
│   │   ├── pipeline.py     #     분석 흐름 제어 (상태 관리, 업무 생성/교체)
│   │   ├── clova.py        #     CLOVA Speech 음성 인식
│   │   ├── claude.py       #     Claude API 호출 (Pydantic 스키마로 출력 형식 고정)
│   │   ├── prompts.py      #     회의 정리(지난 회의 요약 포함) / 업무 재생성 프롬프트
│   │   └── documents.py    #     첨부 문서 텍스트 추출
│   └── middleware/         #   중복 로그인 방지
├── front/                  # 화면 계층
│   ├── views/              #   user / project / minutes / task / notification / main 뷰
│   ├── templates/          #   Django 템플릿 (layouts / includes(header·sidebar·footer) / 화면별)
│   ├── context_processors.py #   모든 화면 공통 값 (사이드바 숫자, 최근 프로젝트, 읽지 않은 알림 수)
│   ├── task_mail.py        #   업무 배정 알림 메일 (SMTP, 백그라운드 발송)
│   ├── task_reminders.py   #   마감 리마인더 (메일 + 사이트 알림, 하루 한 번)
│   ├── notifications.py    #   사이트 안 알림 생성 · 조회
│   ├── management/commands/send_task_reminders.py  # 마감 리마인더 수동 실행 명령어
│   └── urls.py
├── static/                 # css, js, 이미지, 소개 영상
├── media/                  # 업로드 파일 (git 제외)
└── requirements.txt
```

### 데이터 모델

```mermaid
erDiagram
    User ||--o{ UserProject : "참여"
    Project ||--o{ UserProject : "참여자"
    Project ||--o{ ProjectFile : "첨부 (계획서 등)"
    Project ||--o{ ProjectHashtag : "해시태그"
    Project ||--o{ Minutes : "회의록"
    Minutes ||--o{ MinutesFile : "음성 · 회의 자료"
    Minutes ||--o{ Task : "업무"
    User ||--o{ Task : "담당"
    User ||--o{ Notification : "알림"
    Task |o--o{ Notification : "관련 업무"
```

삭제는 실제로 지우지 않고 `use_flag='N'` 으로 숨김 처리합니다.

- **업무 상태**: `Task.complete_flag` 하나로 진행 중(`N`) / 완료(`Y`)를 나타냅니다. 목록의 체크박스, 보드의 칸 이동이 모두 이 값을 바꿉니다.
- **알림 종류** (`Notification.kind`)

| 값 | 의미 | 받는 사람 |
| --- | --- | --- |
| `ASSIGN` | 새 업무 배정 | 담당자 |
| `CHANGE` | 배정된 업무의 내용 · 마감일 변경 | 담당자 |
| `DUE` | 마감 리마인더 (하루 한 번, 묶음) | 담당자 |
| `AI` | 회의록 AI 분석 완료 · 실패 | 회의록 작성자 |

## 전체 프로세스

### 사용자 흐름

```mermaid
flowchart TD
    A["회원가입 / 로그인"] --> B["프로젝트 생성<br/>참여자 초대 · 계획서 첨부 · 해시태그"]
    B --> C["회의록 작성<br/>제목 · 메모 · 회의 자료 · 녹음 파일 업로드"]
    C --> D{{"AI 분석 (백그라운드)<br/>대기 → 분석 중 → 완료 / 실패"}}
    D -- 실패 --> D2["오류 메시지 확인 후 '다시 분석'"] --> D
    D -- 완료 --> E["회의록 상세<br/>AI 회의 정리 + 업무 목록"]
    E --> F["회의 정리 검토 · 수정"]
    F -- "저장" --> E
    F -- "저장 후 업무 재생성" --> G["고친 정리 기준으로<br/>업무 목록 다시 추출"] --> E
    E --> H["업무 행 클릭 → 내용 · 담당자 · 마감일 수정<br/>업무 추가 / 삭제 → '배정 저장'"]
    H --> I["담당자에게 업무 배정 메일 발송<br/>(담당자별 1통 · 백그라운드)"]
    I --> J["업무 관리 (내 업무)<br/>목록 · 보드(끌어서 완료 처리) · 캘린더(.ics 내보내기)"]
    J --> K["매일 마감 리마인더<br/>(지연 · 오늘 · 내일 마감, 메일 + 알림)"]
```

### AI 분석 파이프라인

```mermaid
sequenceDiagram
    actor U as 사용자
    participant V as Django View
    participant T as 백그라운드 스레드<br/>(base/ai/pipeline.py)
    participant S as CLOVA Speech
    participant C as Claude API
    participant DB as MySQL

    U->>V: 회의록 저장 (녹음 파일 포함)
    V->>DB: Minutes, MinutesFile 저장 · ai_status = W(대기)
    V-->>U: 회의록 상세로 이동 (10초마다 새로고침)
    Note over V,T: 트랜잭션 커밋 후 스레드 시작
    T->>DB: ai_status = R(분석 중)
    T->>S: 음성 파일 업로드 (화자 구분)
    S-->>T: "[00:12] A: ..." 형식의 원문
    T->>DB: transcript 저장
    T->>T: 계획서 · 회의 자료에서 텍스트 추출 (documents.py)
    T->>DB: 같은 프로젝트 바로 이전 회의 정리본 · 미완료 업무 조회
    T->>C: 원문 + 메모 + 참고 문서 + 지난 회의 정리본 · 미완료 업무 + 참여자 목록 + 회의 날짜
    C-->>T: { summary, tasks[content, assignee_id, assignee_hint, due_date] }
    T->>DB: 기존 업무 숨김 → 새 업무 생성 · summary 저장 · ai_status = D(완료)
    T->>DB: 작성자에게 분석 완료 알림
    U->>V: 상세 화면에서 결과 확인
```

- 같은 프로젝트의 **바로 이전 회의 정리본**을 함께 넘겨, 정리 맨 위(회의 개요 다음)에 【지난 회의 요약】 구역(어느 회의인지 + 핵심 결정 · 넘긴 안건 2~4줄)을 만듭니다. 이전 회의들의 미완료 업무 목록도 함께 넘겨, 이미 있는 업무를 새 업무로 중복해서 만들지 않게 합니다.
- **용어 표기**: 영어 용어 · 약어 · 부품명은 한글 발음으로 옮기지 않고 참고 문서 → 메모에 적힌 표기를 그대로 씁니다. (예: 음성 인식이 '엔스핀' 으로 받아 적어도 계획서에 'MEMS pin' 이 있으면 'MEMS pin') 같은 대상은 정리와 업무 전체에서 한 표기로 통일합니다.
- 회의 정리는 1~2분 안에 읽을 분량(항목당 한 문장, 주요 논의는 안건당 한 항목, 1,500자 이내 목표)으로 만듭니다.
- 분석이 끝나거나 실패하면 회의록 작성자에게 사이트 알림을 보냅니다.
- 회의 정리는 정확도를 위해 effort `high` 로 실행합니다. 출력 한도(`max_tokens`)에는 Claude 의 thinking 도 포함되므로 긴 회의를 고려해 32,000 토큰으로 잡았고, 그래도 응답이 중간에 끊기면 "AI 응답이 중간에 끊겨 해석하지 못했습니다" 로 실패 처리합니다.
- 업무는 ① 맡기로 한 일 ② 【결정 사항】을 실행하는 일 ③ 【추후 논의】 안건을 결정하기 위한 준비(자료 조사 · 방안 비교 등)에서 만듭니다. 같은 일은 하나로 합치고, 실행할 일이 없는 합의(예: 정기 회의 요일)는 업무로 만들지 않습니다. 업무 재생성도 같은 규칙을 씁니다.
- 담당자는 참여자 목록에 있고 대화에서 근거가 분명할 때만 지정되며, 불확실하면 `미지정` + `(담당 추정: 화자 B)` 형태로 남겨 사람이 배정합니다.
- "다음 주 금요일" 같은 상대 기한은 회의 날짜를 기준으로 실제 날짜로 바꿉니다.
- 사용자가 회의 정리를 고친 뒤 **저장 후 업무 재생성**을 누르면, 고친 정리를 기준으로 Claude 가 업무만 다시 추출합니다. 긴 음성 원문 대신 지금 업무 목록(사람이 고친 담당자 · 마감일 포함)을 참고로 넘기고 effort 를 낮춰 몇 초 안에 끝납니다.
- 재생성하는 동안에는 회의 정리와 업무 목록을 모두 잠가 수정할 수 없고, 끝나면 페이지가 자동으로 새로고침됩니다. 기존 업무와 배정 내용은 새 목록으로 교체됩니다.

| `ai_status` | 의미 |
| --- | --- |
| `N` | 분석 안 함 (녹음 파일 없음) |
| `W` | 분석 대기 |
| `R` | 분석 중 |
| `D` | 분석 완료 |
| `F` | 분석 실패 (`ai_message` 에 원인) |

## 설치 및 실행 방법

### 1. 사전 준비

- Python 3.12 이상 (Django 6.1 요구사항)
- MySQL 8.x 서버와 사용할 데이터베이스 (문자셋 `utf8mb4` 권장)
- AI 분석을 쓰려면
  - Anthropic Console 에서 발급한 Claude API 키
  - Naver Cloud Platform CLOVA Speech 도메인의 Invoke URL, Secret Key
- 메일(업무 배정 알림 · 아이디/비밀번호 찾기)을 보내려면 2단계 인증을 켠 Gmail 계정의 앱 비밀번호

### 2. 저장소 받기 및 패키지 설치

```bash
git clone https://github.com/sg1315/2026-2-capstone.git
cd 2026-2-capstone

# 가상환경
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```

> `mysqlclient` 설치가 실패하면 OS 별 MySQL 클라이언트 개발 라이브러리를 먼저 설치하세요. (macOS: `brew install mysql-client pkg-config`, Ubuntu: `sudo apt install default-libmysqlclient-dev pkg-config`)

### 3. 설정 파일 작성

DB 접속 정보와 API 키는 저장소에 올리지 않는 `config/local_settings.py` 에 둡니다. (`.gitignore` 에 포함되어 있음)
`settings.py` 가 마지막에 이 파일을 불러와 값을 덮어씁니다.

```python
# config/local_settings.py
SECRET_KEY = 'django-secret-key'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.mysql',
        'NAME': 'capstone',
        'USER': 'db_user',
        'PASSWORD': 'db_password',
        'HOST': '127.0.0.1',
        'PORT': '3306',
        'OPTIONS': {'charset': 'utf8mb4'},
    }
}

# Claude API
ANTHROPIC_API_KEY = 'sk-ant-...'
ANTHROPIC_WORKSPACE_ID = ''              # 키가 워크스페이스에 묶여 있지 않을 때만 ('wrkspc_...')
# CLAUDE_MINUTES_MODEL = 'claude-sonnet-5-5'  # 기본값 claude-haiku-5-5

# Naver CLOVA Speech (콘솔 > 빌더 > 설정 > 연동 정보)
CLOVA_SPEECH_INVOKE_URL = 'https://clovaspeech-gw.ncloud.com/external/v1/...'
CLOVA_SPEECH_SECRET_KEY = '...'

# 메일 (Gmail SMTP, 앱 비밀번호)
EMAIL_HOST_USER = 'your-account@gmail.com'
EMAIL_HOST_PASSWORD = 'app-password'
DEFAULT_FROM_EMAIL = f'MODI <{EMAIL_HOST_USER}>'   # 받는 사람에게 'MODI' 로 표시
```

같은 이름의 환경변수(`SECRET_KEY`, `ANTHROPIC_API_KEY`, `CLOVA_SPEECH_INVOKE_URL`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` 등)로 설정해도 됩니다.

> **메일이 안 보이면 스팸함을 확인하세요.** 새로 만든 Gmail 계정은 보낸 기록이 없어 처음 몇 통이 스팸으로 분류되기 쉽습니다. 받은 메일을 '스팸 아님'으로 표시하고 발신 주소를 연락처에 추가하면 이후에는 받은편지함으로 들어옵니다.

### 4. DB 마이그레이션 및 실행

마이그레이션 파일은 저장소에 포함하지 않으므로 처음 한 번 생성해야 합니다.

```bash
python manage.py makemigrations base
python manage.py migrate

# (선택) 관리자 계정
python manage.py createsuperuser

# 서버 구동
python manage.py runserver
```

브라우저에서 http://127.0.0.1:8000 에 접속합니다. 관리자 페이지는 `/admin/` 입니다.

> 개발 서버가 코드 변경으로 재시작되면 진행 중이던 AI 분석이 끊깁니다. 이 경우 회의록 상세 화면에서 **다시 분석**을 누르세요.

> 모델이 바뀌면(예: 알림 추가) `python manage.py makemigrations base` → `python manage.py migrate` 를 다시 실행하세요.

### 5. 마감 리마인더

지연 · 오늘 마감 · 내일 마감 업무를 담당자별로 묶어 하루 한 번 메일과 사이트 알림을 보냅니다. 같은 날 여러 번 실행돼도 한 번만 보냅니다.

- **개발 서버**: `runserver` 로 띄우면 `settings.TASK_REMINDER_HOUR`(기본 9시) 이후 서버 안에서 자동으로 한 번 실행됩니다. 끄려면 `TASK_REMINDER_HOUR = None`.
- **배포 환경**: 작업 스케줄러(Windows) 나 cron 에 아래 명령을 매일 등록합니다. 메일 속 링크 주소는 `SITE_URL` 로 정합니다.

```bash
python manage.py send_task_reminders            # 발송
python manage.py send_task_reminders --dry-run  # 대상 수만 확인
```

## 주요 기능

- **AI 회의록**: 녹음 파일 업로드 → 음성 인식 → 회의 정리(개요 / 지난 회의 요약 / 주요 논의 / 결정 사항 / 추후 논의) 자동 생성, 음성 변환 원문 보기
- **회의 정리 수정 · 업무 재생성**: AI 정리를 직접 고쳐 저장하거나, 고친 내용을 기준으로 업무 목록 재생성
- **업무 추출 · 배정**: 회의에서 정해진 업무를 담당자·마감일과 함께 추출하고, 회의록 상세에서 업무 행을 클릭해 바로 수정·추가·삭제 후 배정
- **지난 회의 연계**: 새 회의를 분석할 때 바로 이전 회의 정리본을 간단히 요약해 정리 맨 위에 보여줌
- **업무 관리**: 목록(진행 중 / 완료) · 보드(진행 중 / 완료, 카드를 끌어 완료 처리 · 되돌리기) · 캘린더(마감일 기준 월간 달력, `.ics` 로 Google 캘린더 · Outlook 에 가져오기), 지연·마감 임박 알림, 업무·프로젝트·해시태그 검색
- **프로젝트 대시보드**: 프로젝트 상세의 업무 현황(전체 · 완료율 · 진행 중 · 지연), 참여자별 완료 / 진행 중 막대와 지연 건수, 마감일이 지난 업무 목록
- **프로젝트 관리**: 프로젝트 생성·수정·삭제, 참여자 검색·초대, 계획서 등 첨부파일, 해시태그

## 부가 기능

- 업무 배정 시 담당자에게 메일 알림
  - 새로 배정됐거나 내용 · 담당자 · 마감일이 바뀐 업무, 아직 메일을 받지 않은 업무(AI 가 담당자를 정한 업무 포함)만 발송
  - 담당자별로 한 통에 묶어 업무 내용 · 마감일 · 프로젝트 · 회의 이름과 '내 업무 보기' 링크를 보냄
  - 발송에 실패한 업무는 다음 '배정 저장' 때 다시 보냄
- 프로젝트 계획서·회의 자료를 AI 분석의 참고 자료로 활용 (용어 교정, 담당자·일정 판단)
- 마감 리마인더: 매일 지연 · 오늘 · 내일 마감 업무를 담당자별로 묶어 메일 + 사이트 알림
- 사이트 안 알림(헤더 종 아이콘): 업무 배정 · 변경, 마감 리마인더, AI 분석 완료 · 실패. 누르면 관련 화면으로 이동하며 읽음 처리
- 사이드바: 참여 프로젝트 수 · 진행 중인 내 업무 수, 최근 수정한 프로젝트 5개 바로가기 (보고 있는 프로젝트 강조)
- 회원가입(아이디·이메일 중복 확인), 개인정보 변경
- 아이디 찾기(가입 이메일로 인증번호 확인), 비밀번호 찾기(아이디 + 이메일 확인 후 임시 비밀번호 메일 발송)
- 다른 기기 로그인 시 기존 세션 자동 로그아웃
- 첨부파일 권한 확인 후 다운로드 / 음성 재생

## 팀원 소개

| 이름   | 포지션   | Contact                  |
| ------ | -------- | ------------------------ |
| 이성민 | 팀장     |  orxuiw1103@gmail.com|
| 전명준 | 팀원     |  mjun3793@naver.com|
| 김승기 | 팀원     |  tropicana1235@gmail.com|

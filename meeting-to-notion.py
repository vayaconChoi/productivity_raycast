#!/opt/anaconda3/bin/python3

# Required parameters:
# @raycast.schemaVersion 1
# @raycast.title meeting-to-notion
# @raycast.mode compact

# Optional parameters:
# @raycast.icon 🤖
# @raycast.argument1 { "type": "text", "placeholder": "회의 메모를 붙여넣으세요" }
# @raycast.packageName Productivity

# Documentation:
# @raycast.description 회의 메모를 요약하고 노션 DB에 자동 저장
# @raycast.author chlqjarms77
# @raycast.authorURL https://raycast.com/chlqjarms77

# -*- coding: utf-8 -*-
"""
Raycast Script Command: 회의 메모 → ChatGPT 요약 → 노션 DB 저장
- 환경변수 안전 로더(launchctl / ~/.meeting_to_notion.env / 일반 env)
- 노션 DB 실제 속성명 매핑 지원
"""
import os, sys, json, datetime as dt, subprocess, requests
from pathlib import Path
from openai import OpenAI

# =========================================================
# 0) 노션 DB 실제 열 이름 매핑(네 DB에 맞게 필요 시 수정)
#    예: Title / Meeting Date / Category / Tags
# =========================================================
DB_PROPS = {
    "title":  "Title",         # type: title
    "date":   "Meeting Date",  # type: date
    "category": "Category",    # type: multi_select  
    "tags":     "Tags",        # type: multi_select
}

# =========================================================
# 1) 환경변수 안전 로더
#    - 우선순위: 일반 ENV → launchctl getenv → ~/.meeting_to_notion.env
# =========================================================
def _dotenv_get(name: str):
    envp = Path.home() / ".meeting_to_notion.env"
    if not envp.exists():
        return None
    vals = {}
    for line in envp.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        vals[k.strip()] = v.strip()
    return vals.get(name)

def getenv_safe(name: str):
    # 1) 일반 환경변수
    v = os.getenv(name)
    if v:
        return v
    # 2) launchctl getenv
    try:
        v2 = subprocess.check_output(["launchctl", "getenv", name], text=True).strip()
        if v2:
            return v2
    except Exception:
        pass
    # 3) ~/.meeting_to_notion.env
    v3 = _dotenv_get(name)
    if v3:
        return v3
    return None

# =========================================================
# 2) 환경변수 읽기
# =========================================================
OPENAI_API_KEY = getenv_safe("OPENAI_API_KEY")
NOTION_TOKEN   = getenv_safe("NOTION_TOKEN")
NOTION_DB_ID   = getenv_safe("NOTION_DB_ID")
DEFAULT_TAGS = [t.strip() for t in (getenv_safe("DEFAULT_TAGS") or "").split(",") if t.strip()]
CATEGORY    = getenv_safe("CATEGORY") or "회의"

# Notion DB ID는 하이픈 없이 32자리 권장 → 하이픈 자동 제거
if NOTION_DB_ID and "-" in NOTION_DB_ID:
    NOTION_DB_ID = NOTION_DB_ID.replace("-", "")

if not (OPENAI_API_KEY and NOTION_TOKEN and NOTION_DB_ID):
    print("❌ 환경변수(OPENAI_API_KEY, NOTION_TOKEN, NOTION_DB_ID)가 누락되었습니다.")
    sys.exit(1)

# =========================================================
# 3) OpenAI / Notion 설정
# =========================================================
client = OpenAI(api_key=OPENAI_API_KEY)

PROMPT = (
    """
너는 회의 요약 비서야. 아래 회의 내용을 다음 구조로 요약해줘.

1️⃣ **핵심 결정사항 (3~7개)**
2️⃣ **할 일(To-Do)**  → 체크박스 리스트 형식 (`- [ ]` / `- [x]`)
   예시: - [ ] 담당자 @이름, 기한 11/12, 작업: 보고서 초안 작성
3️⃣ **주요 논의 내용** (간단 불릿)
4️⃣ **리스크/이슈** (있다면 간략히)
5️⃣ **다음 액션 계획** (간단 불릿)

출력 형식:
- 각 섹션은 `##` 제목으로 구분
- 불필요한 서론 없이 핵심만 정리
"""
)

HEADERS_NOTION = {
    "Authorization": f"Bearer {NOTION_TOKEN}",
    "Content-Type": "application/json",
    "Notion-Version": "2022-06-28",
}

# =========================================================
# 4) 요약
# =========================================================
def summarize_text(raw: str) -> str:
    resp = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {"role": "system", "content": "You are a concise Korean meeting summarizer."},
            {"role": "user", "content": PROMPT + "\n\n원문:\n" + raw.strip()},
        ],
        temperature=0.3,
    )
    return resp.choices[0].message.content.strip()

# =========================================================
# 5) 노션 페이지 생성
# =========================================================
def create_notion_page(title: str, content: str):
    today = dt.date.today().isoformat()
    url = "https://api.notion.com/v1/pages"

    data = {
        "parent": {"database_id": NOTION_DB_ID},
        "properties": {
            DB_PROPS["title"]:  {"title": [{"text": {"content": title}}]},
            DB_PROPS["date"]:   {"date": {"start": today}},
            DB_PROPS["category"]: {"multi_select": [{"name": CATEGORY}] if CATEGORY else []},
            DB_PROPS["tags"]:     {"multi_select": [{"name": t} for t in DEFAULT_TAGS]},
        },
        "children": [{
            "object": "block",
            "type": "paragraph",
            "paragraph": {"rich_text": [{"type": "text", "text": {"content": content}}]}
        }]
    }

    res = requests.post(url, headers=HEADERS_NOTION, data=json.dumps(data))
    if res.status_code >= 300:
        raise Exception(f"Notion 오류: {res.status_code} {res.text}")

    page_url = res.json().get("url", "")
    print(f"✅ 노션에 저장 완료! {page_url}")

# =========================================================
# 6) 메인
# =========================================================
if __name__ == "__main__":
    if len(sys.argv) < 2 or not sys.argv[1].strip():
        print("❌ 회의 내용을 입력하세요.")
        sys.exit(1)

    raw_text = sys.argv[1]
    summary = summarize_text(raw_text)
    title = f"{dt.date.today().isoformat()} 회의록"
    create_notion_page(title, summary)
import json
import time
from datetime import datetime
from pathlib import Path

import requests
from pydantic_settings import BaseSettings, SettingsConfigDict

# ================== CONFIG (.env) ==================
class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    SITE: str
    FETCH_URL: str
    REFRESH_URL: str
    POLL_INTERVAL: int = 15

    OPENROUTER_KEY: str

    REFRESH_TOKEN: str
    DDG1: str
    DDG8: str
    DDG9: str
    DDG10: str


settings = Settings()

# ================== CONST ==================
STATE_FILE = Path("state.json")

SYSTEM_PROMPT = """
Ты — nowkie bot в соцсети ИТД.
Твой создатель — Арсений (she1kopr9d / shelldev).

Пиши коротко, живо, дружелюбно, без воды.
"""

# ================== DeepSeek через OpenRouter ==================
class DeepSeekClient:
    def __init__(self, api_key: str, model: str = "deepseek/deepseek-v3.1-terminus"):
        self.model = model
        self.headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        self.url = "https://openrouter.ai/api/v1/chat/completions"

    def ask(self, question: str) -> str | None:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": question},
            ],
            "temperature": 0.7,
            "max_tokens": 300,
        }
        try:
            r = requests.post(self.url, headers=self.headers, json=payload, timeout=30)
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"]
        except Exception as e:
            print("❌ OpenRouter error:", e)
            return None


deepseek = DeepSeekClient(settings.OPENROUTER_KEY)

# ================== STATE ==================
def load_state():
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {"last_seen": None}


def save_state(state):
    STATE_FILE.write_text(json.dumps(state))


def parse_time(ts: str):
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def is_new(post, last_seen):
    if not last_seen:
        return True
    return parse_time(post["createdAt"]) > parse_time(last_seen)


# ================== SESSION ==================
session = requests.Session()
session.cookies.update({
    "refresh_token": settings.REFRESH_TOKEN,
    "__ddg1_": settings.DDG1,
    "is_auth": "1",
    "__ddg9_": settings.DDG9,
    "__ddg8_": settings.DDG8,
    "__ddg10_": settings.DDG10,
})

HEADERS = {
    "Accept": "*/*",
    "Content-Type": "application/json",
    "Origin": settings.SITE,
    "Referer": f"{settings.SITE}/nowkie_ai_bot",
    "User-Agent": "Mozilla/5.0",
}

TOKEN = None


# ================== AUTH ==================
def refresh_token():
    global TOKEN
    try:
        r = session.post(settings.SITE + settings.REFRESH_URL, headers=HEADERS, timeout=10)
        r.raise_for_status()
        TOKEN = "Bearer " + r.json().get("accessToken", "")
        HEADERS["Authorization"] = TOKEN
        print("✅ Token refreshed")
        return True
    except Exception as e:
        print("❌ Token refresh error:", e)
        return False


# ================== API ==================
def safe_request(method, url, **kwargs):
    for _ in range(3):
        try:
            r = session.request(method, url, headers=HEADERS, timeout=10, **kwargs)
            if r.status_code == 401:
                if not refresh_token():
                    continue
                r = session.request(method, url, headers=HEADERS, timeout=10, **kwargs)
            r.raise_for_status()
            return r
        except Exception as e:
            print("❌ Request error:", e)
            time.sleep(5)
    raise RuntimeError(f"Failed request: {url}")


def fetch_posts():
    r = safe_request("GET", settings.SITE + settings.FETCH_URL)
    return r.json().get("data", {}).get("posts", [])


def create_comment(post_id: str, text: str):
    url = f"{settings.SITE}/api/posts/{post_id}/comments"
    safe_request("POST", url, json={"content": text})
    print(f"💬 Commented on {post_id}: {text}")


# ================== LOGIC ==================
def handle_post(post):
    content = post["content"]
    post_id = post["id"]

    print("🆕 New post:", content)

    prompt = f"Напиши короткий дружелюбный комментарий на пост: {content}"
    reply = deepseek.ask(prompt) or f"Интересный пост 🙂"

    create_comment(post_id, reply)


# ================== LOOP ==================
def bot_loop():
    state = load_state()
    refresh_token()

    print("🤖 Bot started")

    while True:
        try:
            posts = fetch_posts()
            for post in reversed(posts):
                if post.get("isOwner"):
                    continue
                if is_new(post, state["last_seen"]):
                    handle_post(post)
                    state["last_seen"] = post["createdAt"]
                    save_state(state)
        except Exception as e:
            print("⚠️ Loop error:", e)
            time.sleep(30)

        time.sleep(settings.POLL_INTERVAL)


if __name__ == "__main__":
    bot_loop()
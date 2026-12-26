import os, time, uuid
import requests
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field
from typing import Optional, Literal

app = FastAPI(title="CyberHunter AI — Verification Coordinator")
API_TOKEN = os.getenv("API_TOKEN", "dev-only-change-me")
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
ADMIN_CHAT_ID = os.getenv("ADMIN_CHAT_ID", "")

# Demo in-memory store. Replace with PostgreSQL before production.
tasks = {}
accounts = {
    f"account_{i}": {"status": "idle", "active_task": None}
    for i in range(1, 4)
}

def auth(authorization: Optional[str]):
    if not authorization or authorization != f"Bearer {API_TOKEN}":
        raise HTTPException(401, "Unauthorized")

def notify_admin(message: str):
    if not BOT_TOKEN or not ADMIN_CHAT_ID:
        return {"sent": False, "reason": "Telegram bot is not configured"}
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            json={"chat_id": ADMIN_CHAT_ID, "text": message},
            timeout=10,
        )
        r.raise_for_status()
        return {"sent": True}
    except Exception as e:
        return {"sent": False, "reason": str(e)}

class TaskIn(BaseModel):
    account_id: Literal["account_1", "account_2", "account_3"]
    campaign_name: str = Field(min_length=1, max_length=200)
    organizer_automation_allowed: bool
    owner_consent_recorded: bool

class VerificationEvent(BaseModel):
    task_id: str
    screenshot_reference: Optional[str] = None
    note: Optional[str] = "Human verification screen detected"

class OwnerVerified(BaseModel):
    task_id: str
    owner_completed_in_original_app: bool

@app.get("/health")
def health():
    return {"ok": True, "service": "cyberhunter-verification-coordinator"}

@app.post("/api/tasks")
def create_task(body: TaskIn, authorization: Optional[str] = Header(default=None)):
    auth(authorization)
    if not body.organizer_automation_allowed or not body.owner_consent_recorded:
        raise HTTPException(403, "Campaign or owner authorization is missing; task not started")
    if accounts[body.account_id]["status"] not in ("idle", "completed", "failed"):
        raise HTTPException(409, "This account already has an active task")
    task_id = str(uuid.uuid4())
    tasks[task_id] = {
        "task_id": task_id,
        "account_id": body.account_id,
        "campaign_name": body.campaign_name,
        "status": "queued",
        "created_at": int(time.time()),
        "verification": None,
    }
    accounts[body.account_id] = {"status": "queued", "active_task": task_id}
    return tasks[task_id]

@app.post("/api/events/verification-detected")
def verification_detected(body: VerificationEvent, authorization: Optional[str] = Header(default=None)):
    auth(authorization)
    task = tasks.get(body.task_id)
    if not task:
        raise HTTPException(404, "Task not found")
    task["status"] = "waiting_for_owner"
    task["verification"] = {
        "detected_at": int(time.time()),
        "screenshot_reference": body.screenshot_reference,
        "note": body.note,
    }
    accounts[task["account_id"]] = {"status": "waiting_for_owner", "active_task": body.task_id}
    msg = (
        f"⚠️ Проверка человека обнаружена\n"
        f"Аккаунт: {task['account_id']}\n"
        f"Розыгрыш: {task['campaign_name']}\n"
        f"Задача: {body.task_id}\n\n"
        f"Откройте исходный Mini App в сессии владельца и пройдите проверку вручную. "
        f"Бот не принимает и не пересылает CAPTCHA-коды."
    )
    notification = notify_admin(msg)
    return {"task": task, "notification": notification}

@app.post("/api/events/owner-verified")
def owner_verified(body: OwnerVerified, authorization: Optional[str] = Header(default=None)):
    auth(authorization)
    task = tasks.get(body.task_id)
    if not task:
        raise HTTPException(404, "Task not found")
    if not body.owner_completed_in_original_app:
        raise HTTPException(400, "Owner completion in the original app has not been confirmed")
    if task["status"] != "waiting_for_owner":
        raise HTTPException(409, "Task is not waiting for owner verification")
    task["status"] = "resumed"
    task["verification"]["owner_completed_at"] = int(time.time())
    accounts[task["account_id"]] = {"status": "resumed", "active_task": body.task_id}
    notify_admin(f"✅ Проверка подтверждена владельцем\nАккаунт: {task['account_id']}\nЗадача: {body.task_id}\nРазрешённые действия можно продолжить.")
    return task

@app.get("/api/tasks/{task_id}")
def get_task(task_id: str, authorization: Optional[str] = Header(default=None)):
    auth(authorization)
    if task_id not in tasks:
        raise HTTPException(404, "Task not found")
    return tasks[task_id]

@app.get("/api/accounts")
def get_accounts(authorization: Optional[str] = Header(default=None)):
    auth(authorization)
    return accounts

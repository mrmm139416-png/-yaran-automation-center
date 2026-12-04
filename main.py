import os
from datetime import datetime, date
from typing import Optional
from fastapi import FastAPI, Request, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from sqlalchemy import create_engine, Column, Integer, String, Text, DateTime, Date, ForeignKey
from sqlalchemy.orm import declarative_base, sessionmaker, relationship
from passlib.context import CryptContext

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./yaran.db")
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)
connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
Base = declarative_base()
pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    username = Column(String(80), unique=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    full_name = Column(String(160), default="")
    role = Column(String(40), default="member")
    created_at = Column(DateTime, default=datetime.utcnow)

class Record(Base):
    __tablename__ = "records"
    id = Column(Integer, primary_key=True)
    kind = Column(String(40), index=True, nullable=False)
    title = Column(String(240), nullable=False)
    body = Column(Text, default="")
    status = Column(String(40), default="ثبت‌شده")
    assignee = Column(String(120), default="")
    due_date = Column(String(20), default="")
    created_by = Column(String(80), default="")
    created_at = Column(DateTime, default=datetime.utcnow)

Base.metadata.create_all(bind=engine)

def seed_admin():
    db = SessionLocal()
    try:
        username = os.getenv("ADMIN_USERNAME", "admin")
        password = os.getenv("ADMIN_PASSWORD", "ChangeMe-12345")
        if not db.query(User).filter_by(username=username).first():
            db.add(User(username=username, password_hash=pwd.hash(password),
                        full_name="مدیر کل", role="superadmin"))
            db.commit()
    finally:
        db.close()
seed_admin()

app = FastAPI(title="YARAN AUTOMATION CENTER")
app.add_middleware(SessionMiddleware, secret_key=os.getenv("SESSION_SECRET", "replace-this-secret-before-production"))
app.mount("/static", StaticFiles(directory="static"), name="static")

def current_user(request: Request):
    username = request.session.get("username")
    if not username:
        return None
    db = SessionLocal()
    try:
        return db.query(User).filter_by(username=username).first()
    finally:
        db.close()

def require_user(request):
    user = current_user(request)
    if not user:
        raise HTTPException(401, "ابتدا وارد سامانه شوید")
    return user

@app.get("/", response_class=HTMLResponse)
def home():
    with open("static/index.html", encoding="utf-8") as f:
        return f.read()

@app.post("/api/login")
def login(request: Request, username: str = Form(...), password: str = Form(...)):
    db = SessionLocal()
    try:
        user = db.query(User).filter_by(username=username.strip()).first()
        if not user or not pwd.verify(password, user.password_hash):
            raise HTTPException(401, "نام کاربری یا رمز عبور اشتباه است")
        request.session.clear()
        request.session["username"] = user.username
        return {"ok": True, "name": user.full_name, "role": user.role}
    finally:
        db.close()

@app.post("/api/logout")
def logout(request: Request):
    request.session.clear()
    return {"ok": True}

@app.get("/api/me")
def me(request: Request):
    user = current_user(request)
    if not user:
        return JSONResponse({"authenticated": False}, status_code=401)
    return {"authenticated": True, "username": user.username, "name": user.full_name, "role": user.role}

@app.get("/api/dashboard")
def dashboard(request: Request):
    require_user(request)
    db = SessionLocal()
    try:
        rows = db.query(Record).all()
        counts = {k: sum(1 for r in rows if r.kind == k) for k in ["letter", "task", "meeting", "request", "notice"]}
        return {"counts": counts, "recent": [
            {"id": r.id, "kind": r.kind, "title": r.title, "status": r.status,
             "created_at": r.created_at.strftime("%Y-%m-%d %H:%M")} 
            for r in sorted(rows, key=lambda x: x.created_at, reverse=True)[:8]
        ]}
    finally:
        db.close()

@app.get("/api/records")
def list_records(request: Request, kind: Optional[str] = None):
    require_user(request)
    db = SessionLocal()
    try:
        q = db.query(Record)
        if kind:
            q = q.filter_by(kind=kind)
        return [{"id": r.id, "kind": r.kind, "title": r.title, "body": r.body,
                 "status": r.status, "assignee": r.assignee, "due_date": r.due_date,
                 "created_at": r.created_at.strftime("%Y-%m-%d %H:%M")}
                for r in q.order_by(Record.created_at.desc()).all()]
    finally:
        db.close()

@app.post("/api/records")
async def create_record(request: Request):
    user = require_user(request)
    data = await request.json()
    kind = data.get("kind", "")
    title = (data.get("title") or "").strip()
    if kind not in {"letter", "task", "meeting", "request", "notice"} or not title:
        raise HTTPException(400, "نوع یا عنوان معتبر نیست")
    db = SessionLocal()
    try:
        rec = Record(kind=kind, title=title, body=data.get("body", ""),
                     status=data.get("status", "ثبت‌شده"),
                     assignee=data.get("assignee", ""), due_date=data.get("due_date", ""),
                     created_by=user.username)
        db.add(rec); db.commit(); db.refresh(rec)
        return {"ok": True, "id": rec.id}
    finally:
        db.close()

@app.patch("/api/records/{record_id}")
async def update_record(record_id: int, request: Request):
    require_user(request)
    data = await request.json()
    db = SessionLocal()
    try:
        rec = db.query(Record).filter_by(id=record_id).first()
        if not rec:
            raise HTTPException(404, "مورد پیدا نشد")
        for key in ["title", "body", "status", "assignee", "due_date"]:
            if key in data:
                setattr(rec, key, data[key])
        db.commit()
        return {"ok": True}
    finally:
        db.close()

@app.delete("/api/records/{record_id}")
def delete_record(record_id: int, request: Request):
    user = require_user(request)
    if user.role != "superadmin":
        raise HTTPException(403, "فقط مدیر کل می‌تواند حذف کند")
    db = SessionLocal()
    try:
        rec = db.query(Record).filter_by(id=record_id).first()
        if rec:
            db.delete(rec); db.commit()
        return {"ok": True}
    finally:
        db.close()

@app.get("/api/users")
def users(request: Request):
    user = require_user(request)
    if user.role != "superadmin":
        raise HTTPException(403, "دسترسی مدیر کل لازم است")
    db = SessionLocal()
    try:
        return [{"id": u.id, "username": u.username, "name": u.full_name, "role": u.role}
                for u in db.query(User).order_by(User.id).all()]
    finally:
        db.close()

@app.post("/api/users")
async def add_user(request: Request):
    user = require_user(request)
    if user.role != "superadmin":
        raise HTTPException(403, "دسترسی مدیر کل لازم است")
    data = await request.json()
    username, password = (data.get("username") or "").strip(), data.get("password") or ""
    if len(username) < 3 or len(password) < 10:
        raise HTTPException(400, "نام کاربری حداقل ۳ و رمز عبور حداقل ۱۰ نویسه باشد")
    db = SessionLocal()
    try:
        if db.query(User).filter_by(username=username).first():
            raise HTTPException(409, "این نام کاربری وجود دارد")
        role = data.get("role", "member")
        if role not in {"admin", "secretary", "unit_manager", "member", "viewer"}:
            role = "member"
        db.add(User(username=username, password_hash=pwd.hash(password),
                    full_name=data.get("name", ""), role=role))
        db.commit()
        return {"ok": True}
    finally:
        db.close()

import os, sqlite3, secrets, hashlib, hmac, json, subprocess, tempfile, wave, io, re, time
from pathlib import Path
from datetime import datetime, timedelta
from fastapi import FastAPI, HTTPException, Depends, Response, Request, Cookie
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, EmailStr, Field

DATA = Path(os.getenv("DATA_DIR", "/data"))
DATA.mkdir(parents=True, exist_ok=True)
DB = DATA / "rimation.db"
AUDIO = DATA / "audio"
AUDIO.mkdir(exist_ok=True)
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "").strip().lower()
START_CREDITS = int(os.getenv("START_CREDITS", "30"))
SESSION_DAYS = int(os.getenv("SESSION_DAYS", "14"))
MAX_CHARS = int(os.getenv("MAX_CHARS", "1800"))

app = FastAPI(title="RIMATION AI STUDIO", version="1.0.0")
app.mount("/audio", StaticFiles(directory=str(AUDIO)), name="audio")
app.mount("/static", StaticFiles(directory="app/static"), name="static")

def db():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT UNIQUE NOT NULL,
            display_name TEXT NOT NULL, password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user', credits INTEGER NOT NULL DEFAULT 30,
            created_at TEXT NOT NULL)""")
        c.execute("""CREATE TABLE IF NOT EXISTS sessions(
            token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL,
            expires_at TEXT NOT NULL, FOREIGN KEY(user_id) REFERENCES users(id))""")
        c.execute("""CREATE TABLE IF NOT EXISTS generations(
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
            title TEXT NOT NULL, language TEXT NOT NULL, chars INTEGER NOT NULL,
            audio_file TEXT NOT NULL, created_at TEXT NOT NULL)""")
        c.commit()
init_db()

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return salt.hex() + "$" + digest.hex()

def verify_password(password: str, stored: str) -> bool:
    try:
        salt_hex, digest_hex = stored.split("$", 1)
        digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt_hex), n=2**14, r=8, p=1)
        return hmac.compare_digest(digest.hex(), digest_hex)
    except Exception:
        return False

def token_digest(token):
    return hashlib.sha256(token.encode()).hexdigest()

def current_user(rim_session: str | None = Cookie(default=None)):
    if not rim_session:
        raise HTTPException(401, "Please log in")
    with db() as c:
        row = c.execute("""SELECT users.* FROM sessions JOIN users ON users.id=sessions.user_id
            WHERE sessions.token_hash=? AND sessions.expires_at>?""",
            (token_digest(rim_session), datetime.utcnow().isoformat())).fetchone()
    if not row:
        raise HTTPException(401, "Session expired")
    return dict(row)

def admin_user(user=Depends(current_user)):
    if user["role"] != "admin":
        raise HTTPException(403, "Admin access only")
    return user

class Signup(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    email: EmailStr
    password: str = Field(min_length=8, max_length=100)

class Login(BaseModel):
    email: EmailStr
    password: str

class Line(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_CHARS)
    voice: str = "auto"
    language: str = "auto"

class GenerateRequest(BaseModel):
    title: str = Field(default="My voice project", max_length=100)
    text: str | None = None
    language: str = "auto"
    voice: str = "auto"
    lines: list[Line] | None = None

def issue_session(user_id: int, response: Response):
    token = secrets.token_urlsafe(36)
    expiry = datetime.utcnow() + timedelta(days=SESSION_DAYS)
    with db() as c:
        c.execute("INSERT INTO sessions(token_hash,user_id,expires_at) VALUES(?,?,?)",
                  (token_digest(token), user_id, expiry.isoformat()))
        c.commit()
    response.set_cookie("rim_session", token, httponly=True, secure=os.getenv("COOKIE_SECURE","false").lower()=="true",
                        samesite="lax", max_age=SESSION_DAYS*86400, path="/")

def detect_language(text, requested):
    if requested in ("bn", "en"):
        return requested
    return "bn" if re.search(r"[\u0980-\u09FF]", text) else "en"

def choose_voice(text, language, requested):
    lang = detect_language(text, language)
    if requested in ("bn", "en-us", "en-gb"):
        return requested
    return "bn" if lang == "bn" else "en-us"

def tts_bytes(text, voice, language):
    engine = os.getenv("TTS_ENGINE", "espeak-ng")
    exe = "espeak-ng" if engine == "espeak-ng" else engine
    lang = detect_language(text, language)
    selected = choose_voice(text, lang, voice)
    # eSpeak NG ships Bengali and English voices in common Linux packages.
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        out = f.name
    try:
        proc = subprocess.run([exe, "-v", selected, "-s", "155", "-w", out, text],
                              capture_output=True, text=True, timeout=90)
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "TTS engine failed")[-500:]
            raise RuntimeError(detail)
        with open(out, "rb") as f:
            return f.read(), lang, selected
    finally:
        try: os.unlink(out)
        except OSError: pass

def merge_wavs(parts):
    frames, params = [], None
    for p in parts:
        with wave.open(io.BytesIO(p), "rb") as w:
            if params is None:
                params = w.getparams()
            elif (w.getnchannels(), w.getsampwidth(), w.getframerate()) != (params.nchannels, params.sampwidth, params.framerate):
                raise RuntimeError("Audio format mismatch")
            frames.append(w.readframes(w.getnframes()))
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setparams(params)
        for frame in frames:
            w.writeframes(frame)
    return out.getvalue()

@app.get("/", response_class=HTMLResponse)
def home():
    return FileResponse("app/static/index.html")

@app.get("/api/health")
def health():
    return {"ok": True, "app": "RIMATION AI STUDIO", "tts_engine": os.getenv("TTS_ENGINE","espeak-ng")}

@app.post("/api/signup")
def signup(data: Signup, response: Response):
    email = str(data.email).lower().strip()
    role = "admin" if ADMIN_EMAIL and email == ADMIN_EMAIL else "user"
    try:
        with db() as c:
            cur = c.execute("INSERT INTO users(email,display_name,password_hash,role,credits,created_at) VALUES(?,?,?,?,?,?)",
                (email, data.name.strip(), hash_password(data.password), role, START_CREDITS, datetime.utcnow().isoformat()))
            uid = cur.lastrowid
            c.commit()
    except sqlite3.IntegrityError:
        raise HTTPException(409, "This email is already registered")
    issue_session(uid, response)
    return {"ok": True, "name": data.name, "credits": START_CREDITS, "role": role}

@app.post("/api/login")
def login(data: Login, response: Response):
    with db() as c:
        u = c.execute("SELECT * FROM users WHERE email=?", (str(data.email).lower().strip(),)).fetchone()
    if not u or not verify_password(data.password, u["password_hash"]):
        raise HTTPException(401, "Email or password is incorrect")
    issue_session(u["id"], response)
    return {"ok": True}

@app.post("/api/logout")
def logout(response: Response, rim_session: str | None = Cookie(default=None)):
    if rim_session:
        with db() as c:
            c.execute("DELETE FROM sessions WHERE token_hash=?", (token_digest(rim_session),))
            c.commit()
    response.delete_cookie("rim_session", path="/")
    return {"ok": True}

@app.get("/api/me")
def me(user=Depends(current_user)):
    return {"id":user["id"], "name":user["display_name"], "email":user["email"],
            "role":user["role"], "credits":user["credits"]}

@app.post("/api/generate")
def generate(data: GenerateRequest, user=Depends(current_user)):
    lines = data.lines or ([Line(text=data.text or "", voice=data.voice, language=data.language)] if data.text else [])
    if not lines:
        raise HTTPException(400, "Write some text or add dialogue lines")
    total = sum(len(x.text) for x in lines)
    if total > MAX_CHARS:
        raise HTTPException(413, f"Maximum {MAX_CHARS} characters per generation")
    if total < 1:
        raise HTTPException(400, "Text is empty")
    with db() as c:
        u = c.execute("SELECT credits FROM users WHERE id=?", (user["id"],)).fetchone()
        cost = max(1, (total + 299) // 300)
        if u["credits"] < cost:
            raise HTTPException(402, f"Not enough credits. Need {cost}, available {u['credits']}")
    try:
        audio_parts, langs = [], []
        for line in lines:
            part, lang, selected = tts_bytes(line.text, line.voice, line.language)
            audio_parts.append(part)
            langs.append(lang)
        final_audio = audio_parts[0] if len(audio_parts)==1 else merge_wavs(audio_parts)
    except Exception as e:
        raise HTTPException(503, "Voice engine error: " + str(e)[:350])
    filename = f"{user['id']}_{secrets.token_hex(12)}.wav"
    (AUDIO/filename).write_bytes(final_audio)
    now = datetime.utcnow().isoformat()
    with db() as c:
        c.execute("UPDATE users SET credits=credits-? WHERE id=?", (cost,user["id"]))
        c.execute("INSERT INTO generations(user_id,title,language,chars,audio_file,created_at) VALUES(?,?,?,?,?,?)",
                  (user["id"], data.title, "+".join(sorted(set(langs))), total, filename, now))
        c.commit()
    return {"ok":True, "audio_url":"/audio/"+filename, "chars":total, "credits_used":cost, "credits_left":u["credits"]-cost}

@app.get("/api/history")
def history(user=Depends(current_user)):
    with db() as c:
        rows = c.execute("SELECT id,title,language,chars,audio_file,created_at FROM generations WHERE user_id=? ORDER BY id DESC LIMIT 50",
                         (user["id"],)).fetchall()
    return [dict(r, audio_url="/audio/"+r["audio_file"]) for r in rows]

@app.get("/api/admin/summary")
def admin_summary(user=Depends(admin_user)):
    with db() as c:
        users = c.execute("SELECT id,email,display_name,role,credits,created_at FROM users ORDER BY id DESC LIMIT 200").fetchall()
        gens = c.execute("SELECT COUNT(*) n, COALESCE(SUM(chars),0) chars FROM generations").fetchone()
    return {"users":[dict(x) for x in users], "generations":gens["n"], "characters":gens["chars"]}

@app.post("/api/admin/credits/{user_id}")
def admin_credits(user_id: int, amount: int = 0, user=Depends(admin_user)):
    if amount < -10000 or amount > 10000: raise HTTPException(400,"Invalid amount")
    with db() as c:
        cur = c.execute("UPDATE users SET credits=MAX(0,credits+?) WHERE id=?", (amount,user_id))
        c.commit()
        if cur.rowcount == 0: raise HTTPException(404,"User not found")
        row = c.execute("SELECT credits FROM users WHERE id=?", (user_id,)).fetchone()
    return {"ok":True,"credits":row["credits"]}

import asyncio, collections, hashlib, hmac, json, os, re, secrets, sqlite3, time
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import httpx
from game import ROLES, generate, public_puzzle, result

ROOT=Path(__file__).parent
DB=os.getenv("REALITYGLITCH_DB",str(ROOT/"data"/"game.db"))
COOKIE="rg_session"
TTL=7*86400
LOCK=asyncio.Lock()
SOCKETS=collections.defaultdict(list)
RATE=collections.defaultdict(collections.deque)
DAY_AI_LIMIT=min(50,max(0,int(os.getenv("RG_DAILY_AI_LIMIT","20"))))
ROOM_AI_LIMIT=2
def connect():
    Path(DB).parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(DB,timeout=5);db.row_factory=sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db
def init():
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY,email TEXT UNIQUE NOT NULL,name TEXT NOT NULL,salt TEXT NOT NULL,password TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id),expires INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS rooms(code TEXT PRIMARY KEY,body TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS ai_usage(day TEXT PRIMARY KEY,count INTEGER NOT NULL);
        """)
def hashpw(p,salt):
    return hashlib.scrypt(p.encode(),salt=bytes.fromhex(salt),n=16384,r=8,p=1).hex()
def digest(token):return hashlib.sha256(token.encode()).hexdigest()
def identity(token):
    if not token:return None
    with connect() as db:
        row=db.execute("SELECT users.id,users.name,users.email FROM sessions JOIN users ON users.id=sessions.user_id WHERE token=? AND expires>?",(digest(token),int(time.time()))).fetchone()
        return dict(row) if row else None
def user(request):
    u=identity(request.cookies.get(COOKIE))
    if not u:raise HTTPException(401,"Sign in first.")
    return u
def limit(key,count,seconds):
    now=time.monotonic()
    if len(RATE)>5000 and key not in RATE:raise HTTPException(429,"Server busy. Try again later.")
    q=RATE[key]
    while q and now-q[0]>seconds:q.popleft()
    if len(q)>=count:raise HTTPException(429,"Please wait before trying again.")
    q.append(now)
def set_session(response,u):
    token=secrets.token_urlsafe(32)
    with connect() as db:
        db.execute("DELETE FROM sessions WHERE expires<=?",(int(time.time()),))
        db.execute("INSERT INTO sessions VALUES(?,?,?)",(digest(token),u["id"],int(time.time())+TTL))
    response.set_cookie(COOKIE,token,max_age=TTL,httponly=True,secure=os.getenv("RG_SECURE_COOKIE")=="1",samesite="lax",path="/")
def read_room(code):
    with connect() as db:
        row=db.execute("SELECT body FROM rooms WHERE code=?",(code.upper(),)).fetchone()
    if not row:raise HTTPException(404,"Room not found.")
    return json.loads(row["body"])
def write_room(room):
    with connect() as db:
        db.execute("INSERT INTO rooms VALUES(?,?) ON CONFLICT(code) DO UPDATE SET body=excluded.body",(room["code"],json.dumps(room)))
def require_member(room,u):
    if u["id"] not in room["players"]:raise HTTPException(403,"Join this room first.")
def snapshot(room,uid):
    p=room.get("puzzle");player=room["players"][uid]
    output={"code":room["code"],"host":room["host"],"phase":room["phase"],"players":[{"id":k,"name":v["name"],"roles":v["roles"]} for k,v in room["players"].items()],
            "me":uid,"my_roles":player["roles"],"version":room["version"],"published":room["published"],"chat":room["chat"][-60:],"votes":room["votes"],"ai_remaining":ROOM_AI_LIMIT-room["ai_calls"],"ai_enabled":bool(os.getenv("GROQ_API_KEY")) and DAY_AI_LIMIT>0}
    if p:output.update({"puzzle":public_puzzle(p),"private_clues":[c for c in p["clues"] if c["role"] in player["roles"]],"narration":room.get("narration"),"hints":room.get("hints",[])})
    if room["phase"]=="resolved":output["result"]=room["result"]
    return output
async def broadcast(room):
    for ws,uid in list(SOCKETS[room["code"]]):
        try: await asyncio.wait_for(ws.send_json(snapshot(room,uid)),2)
        except Exception:
            if (ws,uid) in SOCKETS[room["code"]]:SOCKETS[room["code"]].remove((ws,uid))
def bump(room):room["version"]+=1;write_room(room)

@asynccontextmanager
async def lifespan(_):
    init();yield
app=FastAPI(title="RealityGlitch AI",version="0.1.0",lifespan=lifespan)
@app.middleware("http")
async def security(request,call_next):
    if request.method not in {"GET","HEAD","OPTIONS"}:
        origin=request.headers.get("origin")
        if origin and origin.rstrip("/")!=f"{request.url.scheme}://{request.headers.get('host','')}" and origin.rstrip("/")!=os.getenv("RG_PUBLIC_ORIGIN","").rstrip("/") and not (os.getenv("RG_SECURE_COOKIE")=="1" and origin.rstrip("/")==f"https://{request.headers.get('host','')}"):
            return Response(status_code=403)
    resp=await call_next(request)
    resp.headers["X-Content-Type-Options"]="nosniff";resp.headers["Referrer-Policy"]="no-referrer"
    resp.headers["X-Frame-Options"]="DENY"
    resp.headers["Content-Security-Policy"]="default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self' ws: wss:; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
    if request.url.path.startswith("/api/"):resp.headers["Cache-Control"]="no-store"
    return resp
@app.get("/")
def home():return FileResponse(ROOT/"index.html")
@app.get("/static/style.css",include_in_schema=False)
def css():return FileResponse(ROOT/"style.css",media_type="text/css")
@app.get("/static/app.js",include_in_schema=False)
def js():return FileResponse(ROOT/"app.js",media_type="application/javascript")
@app.get("/health")
def health():return {"status":"ok","ai_configured":bool(os.getenv("GROQ_API_KEY"))}

class Auth(BaseModel):
    email:str=Field(max_length=254)
    password:str=Field(min_length=8,max_length=128)
    name:str=Field(default="",max_length=30)
class Join(BaseModel):
    code:str=Field(min_length=8,max_length=8)
class Act(BaseModel):
    type:str=Field(max_length=24)
    text:str=Field(default="",max_length=400)
    repairs:list[str]=Field(default_factory=list,max_length=2)

@app.post("/api/register")
def register(body:Auth,request:Request,response:Response):
    limit("register:"+request.client.host,8,3600)
    email=body.email.strip().lower();name=body.name.strip()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+",email) or not name:
        raise HTTPException(422,"Enter a valid email and display name.")
    u={"id":secrets.token_hex(12),"name":name,"email":email};salt=secrets.token_hex(16)
    try:
        with connect() as db: db.execute("INSERT INTO users VALUES(?,?,?,?,?)",(u["id"],email,name,salt,hashpw(body.password,salt)))
    except sqlite3.IntegrityError:raise HTTPException(409,"Email already registered. Sign in.")
    set_session(response,u);return u
@app.post("/api/login")
def login(body:Auth,request:Request,response:Response):
    limit("login:"+request.client.host,20,300)
    with connect() as db:r=db.execute("SELECT * FROM users WHERE email=?",(body.email.strip().lower(),)).fetchone()
    candidate=hashpw(body.password,r["salt"] if r else "00"*16)
    if not r or not hmac.compare_digest(candidate,r["password"]):raise HTTPException(401,"Invalid email or password.")
    u={k:r[k] for k in ("id","email","name")};set_session(response,u);return u
@app.get("/api/me")
def me(request:Request):return user(request)
@app.post("/api/logout")
def logout(request:Request,response:Response):
    token=request.cookies.get(COOKIE)
    if token:
        with connect() as db:db.execute("DELETE FROM sessions WHERE token=?",(digest(token),))
    response.delete_cookie(COOKIE,path="/");return {"ok":True}

@app.post("/api/rooms")
async def create(request:Request):
    u=user(request);limit("room:"+u["id"],8,3600)
    async with LOCK:
        code="".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(8))
        room={"code":code,"host":u["id"],"players":{u["id"]:{"name":u["name"],"roles":[]}},"phase":"lobby","puzzle":None,"version":1,"published":[],"chat":[],"votes":{},"ai_calls":0,"hints":[]}
        write_room(room)
    return snapshot(room,u["id"])
@app.post("/api/join")
async def join(body:Join,request:Request):
    u=user(request);limit("join:"+u["id"],20,60)
    async with LOCK:
        room=read_room(body.code.strip())
        if u["id"] not in room["players"]:
            if room["phase"]!="lobby":raise HTTPException(409,"Game already started.")
            if len(room["players"])>=4:raise HTTPException(409,"Room is full.")
            room["players"][u["id"]]={"name":u["name"],"roles":[]};bump(room)
        await broadcast(room)
    return snapshot(room,u["id"])
@app.get("/api/rooms/{code}")
async def get_room(code:str,request:Request):
    u=user(request);room=read_room(code);require_member(room,u);return snapshot(room,u["id"])

@app.post("/api/rooms/{code}/act")
async def action(code:str,body:Act,request:Request):
    u=user(request);uid=u["id"];limit("action:"+uid,60,60)
    async with LOCK:
        room=read_room(code);require_member(room,u);t=body.type
        if t=="start":
            if uid!=room["host"] or room["phase"]!="lobby" or len(room["players"])<2:raise HTTPException(409,"Host can start with 2–4 players in the lobby.")
            room["puzzle"]=generate(secrets.randbits(32));room["phase"]="active"
            for i,(role,*_) in enumerate(ROLES):room["players"][list(room["players"])[i%len(room["players"])]]["roles"].append(role)
        elif t=="chat":
            msg=body.text.strip()
            if not msg:raise HTTPException(422,"Empty message.")
            room["chat"]=(room["chat"]+[{"name":u["name"],"text":msg}])[-60:]
        elif t=="publish":
            if room["phase"]!="active":raise HTTPException(409,"Not investigating.")
            clue=next((c for c in room["puzzle"]["clues"] if c["id"]==body.text and c["role"] in room["players"][uid]["roles"]),None)
            if not clue:raise HTTPException(403,"That clue is not yours.")
            if not any(c["id"]==clue["id"] for c in room["published"]):room["published"].append(clue)
        elif t=="vote":
            if room["phase"]!="active":raise HTTPException(409,"Game not active.")
            if len(body.repairs)!=room["puzzle"]["budget"] or len(set(body.repairs))!=len(body.repairs) or not set(body.repairs)<=set(room["puzzle"]["inputs"]):raise HTTPException(422,"Choose two different devices.")
            room["votes"][uid]=sorted(body.repairs)
        elif t=="commit":
            if uid!=room["host"] or room["phase"]!="active":raise HTTPException(403,"Host can resolve the active game.")
            if len(room["votes"])!=len(room["players"]) or len({tuple(v) for v in room["votes"].values()})!=1:raise HTTPException(409,"All players must agree on the same two patches.")
            repairs=next(iter(room["votes"].values()))
            room["result"]=result(room["puzzle"],repairs);room["phase"]="resolved"
        else:raise HTTPException(422,"Unknown action.")
        bump(room);await broadcast(room);return snapshot(room,uid)

def reserve_ai():
    day=time.strftime("%Y-%m-%d",time.gmtime())
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row=db.execute("SELECT count FROM ai_usage WHERE day=?",(day,)).fetchone()
        n=row[0] if row else 0
        if n>=DAY_AI_LIMIT:return False
        db.execute("INSERT INTO ai_usage VALUES(?,1) ON CONFLICT(day) DO UPDATE SET count=count+1",(day,))
    return True
async def groq_hint(public,shared,mode="hint"):
    key=os.getenv("GROQ_API_KEY")
    if not key:raise HTTPException(503,"Live AI is not configured.")
    # No private clues, player messages, identities, credentials or hidden answer sent.
    instruction = ("You are a whimsical co-op puzzle guide. Give one short hint based only on supplied public evidence. Never invent mechanics or reveal a solution; advise sharing role clues if evidence is sparse." if mode=="hint" else "Write a short whimsical opening scene for this surreal cooperative puzzle. Use the supplied world title and theme. Do not describe new clues, rules, devices, causes, or solutions. Narration is cosmetic only.")
    instruction += " Use one short sentence, at most 240 characters."
    payload={"model":"openai/gpt-oss-20b","reasoning_effort":"low","messages":[{"role":"system","content":instruction},{"role":"user","content":json.dumps({"world":public,"shared_clues":shared if mode=="hint" else []})}],"response_format":{"type":"json_schema","json_schema":{"name":"game_text","strict":True,"schema":{"type":"object","properties":{"hint":{"type":"string"}},"required":["hint"],"additionalProperties":False}}},"max_completion_tokens":512,"temperature":0.5}
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r=await client.post("https://api.groq.com/openai/v1/chat/completions",headers={"Authorization":"Bearer "+key},json=payload);r.raise_for_status()
        text=json.loads(r.json()["choices"][0]["message"]["content"])["hint"].strip()
        if not text or len(text)>350: raise ValueError("Malformed hint.")
        return text
    except httpx.HTTPStatusError as exc:
        # Log only the status and a safe provider error code, never headers or response bodies.
        code = "unknown"
        try:
            candidate = exc.response.json().get("error", {}).get("code")
            if isinstance(candidate, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", candidate):
                code = candidate
        except (ValueError, TypeError, AttributeError):
            pass
        print(f"Groq upstream status={exc.response.status_code} code={code}", flush=True)
        raise HTTPException(503,"Live AI unavailable. Use the free case guide.") from None
    except (httpx.HTTPError,ValueError,KeyError,TypeError,IndexError,AttributeError) as exc:
        print(f"Groq request failed: {type(exc).__name__}", flush=True)
        raise HTTPException(503,"Live AI unavailable. Use the free case guide.") from None
@app.post("/api/rooms/{code}/hint")
@app.post("/api/rooms/{code}/remix")
async def hint(code:str,request:Request):
    mode="remix" if request.url.path.endswith("/remix") else "hint"
    u=user(request);limit("hint:"+u["id"],4,60)
    async with LOCK:
        room=read_room(code);require_member(room,u)
        if room["phase"]!="active":raise HTTPException(409,"Start investigating first.")
        if mode=="remix" and (u["id"]!=room["host"] or room.get("narration")):raise HTTPException(403,"Only the host can remix the opening once.")
        if room["ai_calls"]>=ROOM_AI_LIMIT or not os.getenv("GROQ_API_KEY") or not reserve_ai():raise HTTPException(429,"Live AI allowance unavailable. Use your role clues.")
        room["ai_calls"]+=1;bump(room);p=public_puzzle(room["puzzle"]);clues=list(room["published"])
    text=await groq_hint(p,clues,mode)
    async with LOCK:
        room=read_room(code)
        if mode=="remix": room["narration"]=text
        else: room["hints"].append({"text":text,"source":"Groq GPT-OSS 20B"})
        bump(room);await broadcast(room)
    return snapshot(room,u["id"])

@app.websocket("/ws/{code}")
async def socket(ws:WebSocket,code:str):
    origin=ws.headers.get("origin","");host=ws.headers.get("host","")
    if not origin or origin not in (f"http://{host}",f"https://{host}",os.getenv("RG_PUBLIC_ORIGIN","")):
        await ws.close(code=1008);return
    u=identity(ws.cookies.get(COOKIE))
    try:
        room=read_room(code)
        if not u or u["id"] not in room["players"]:raise ValueError()
    except (HTTPException,ValueError):await ws.close(code=1008);return
    uid=u["id"];code=room["code"]
    if sum(i==uid for _,i in SOCKETS[code])>=3:await ws.close(code=1008);return
    await ws.accept();SOCKETS[code].append((ws,uid))
    try:
        await ws.send_json(snapshot(room,uid))
        while True:
            # No user input is used from socket; all state mutation through authenticated POST.
            await asyncio.wait_for(ws.receive_text(),60)
            if not identity(ws.cookies.get(COOKIE)):break
    except (WebSocketDisconnect,asyncio.TimeoutError):pass
    finally:
        if (ws,uid) in SOCKETS[code]:SOCKETS[code].remove((ws,uid))
        try:await ws.close()
        except (RuntimeError,WebSocketDisconnect):pass

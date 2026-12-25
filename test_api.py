import os,tempfile,unittest,json
from unittest.mock import patch,AsyncMock
from fastapi.testclient import TestClient
import app
from game import solve
class Multiplayer(unittest.TestCase):
    def setUp(self):
        self.dir=tempfile.TemporaryDirectory();app.DB=self.dir.name+"/game.db";app.RATE.clear()
        self.a=TestClient(app.app);self.b=TestClient(app.app);self.c=TestClient(app.app)
        app.init()
        for cli,email,name in [(self.a,"a@example.test","Alice"),(self.b,"b@example.test","Bob"),(self.c,"c@example.test","Chris")]:
            r=cli.post("/api/register",json={"email":email,"name":name,"password":"test long password"});self.assertEqual(r.status_code,200,r.text)
        self.room=self.a.post("/api/rooms",json={}).json();self.code=self.room["code"];self.path=f"/api/rooms/{self.code}"
    def tearDown(self):
        for c in (self.a,self.b,self.c):c.close()
        self.dir.cleanup()
    def start(self):
        self.b.post("/api/join",json={"code":self.code})
        r=self.a.post(self.path+"/act",json={"type":"start"})
        self.assertEqual(r.status_code,200,r.text);return r.json()
    def action(self,c,typ,**kw):return c.post(self.path+"/act",json={"type":typ,**kw})
    def test_auth_hash_and_logout(self):
        with app.connect() as db:
            row=db.execute("select * from users limit 1").fetchone()
            self.assertNotEqual(row["password"],"test long password")
        self.a.post("/api/logout",json={});self.assertEqual(self.a.get("/api/me").status_code,401)
        self.assertEqual(self.a.post("/api/login",json={"email":"a@example.test","password":"test long password"}).status_code,200)
    def test_private_clues_membership_and_lock(self):
        self.assertEqual(self.c.get(self.path).status_code,403)
        self.assertEqual(self.action(self.a,"start").status_code,409)
        a=self.start();b=self.b.get(self.path).json()
        self.assertEqual(len(a["private_clues"]),4);self.assertEqual(len(b["private_clues"]),4)
        self.assertFalse({c["id"] for c in a["private_clues"]}&{c["id"] for c in b["private_clues"]})
        self.assertNotIn("solution",json.dumps(a))
        self.assertEqual(self.action(self.b,"publish",text=a["private_clues"][0]["id"]).status_code,403)
        self.assertEqual(self.action(self.a,"publish",text=a["private_clues"][0]["id"]).status_code,200)
        self.assertEqual(len(self.b.get(self.path).json()["published"]),1)
        self.assertEqual(self.c.post("/api/join",json={"code":self.code}).status_code,409)
    def test_consensus_and_result(self):
        self.start();sol=solve(app.read_room(self.code)["puzzle"])[0]
        self.assertEqual(self.action(self.a,"vote",repairs=sol).status_code,200)
        self.assertEqual(self.action(self.a,"commit").status_code,409)
        self.assertEqual(self.action(self.b,"vote",repairs=sol).status_code,200)
        self.assertEqual(self.action(self.b,"commit").status_code,403)
        end=self.action(self.a,"commit").json()
        self.assertTrue(end["result"]["success"]);self.assertEqual(end["phase"],"resolved")
        self.assertEqual(self.action(self.a,"commit").status_code,403)
    def test_ai_mock_and_budget(self):
        self.start()
        with patch.dict(os.environ,{"GROQ_API_KEY":"test-fixture"}),patch("app.groq_hint",new=AsyncMock(return_value="Share clues before choosing patches.")) as mock:
            remix=self.a.post(self.path+"/remix",json={});self.assertEqual(remix.status_code,200,remix.text)
            self.assertEqual(remix.json()["narration"],"Share clues before choosing patches.")
            self.assertEqual(self.b.post(self.path+"/remix",json={}).status_code,403)
            hint=self.b.post(self.path+"/hint",json={});self.assertEqual(hint.status_code,200,hint.text)
            self.assertEqual(self.b.post(self.path+"/hint",json={}).status_code,429)
            self.assertEqual(mock.await_count,2)
            self.assertNotIn("initial",mock.await_args.args[0])
    def test_csrf(self):
        self.assertEqual(self.a.post(self.path+"/act",json={"type":"chat","text":"x"},headers={"origin":"https://untrusted.invalid"}).status_code,403)
    def test_websocket_initial(self):
        self.start()
        with self.a.websocket_connect("/ws/"+self.code,headers={"origin":"http://testserver"}) as ws:
            msg=ws.receive_json();self.assertEqual(msg["phase"],"active");self.assertEqual(len(msg["private_clues"]),4)

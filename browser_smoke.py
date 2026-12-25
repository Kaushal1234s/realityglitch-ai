"""Two isolated Chromium clients exercise actual HTTP + real WebSockets."""
import os, tempfile, subprocess, sys,time, pathlib, urllib.request
from playwright.sync_api import sync_playwright, expect

def main():
    with tempfile.TemporaryDirectory() as tmp:
        env={**os.environ,"REALITYGLITCH_DB":tmp+"/db"}
        env.pop("GROQ_API_KEY",None);env.pop("RG_SECURE_COOKIE",None)
        base="http://127.0.0.1:8769"
        p=subprocess.Popen([sys.executable,"-m","uvicorn","app:app","--host","127.0.0.1","--port","8769"],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            for _ in range(80):
                try:
                    urllib.request.urlopen(base+"/health",timeout=1);break
                except Exception:time.sleep(.1)
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH") or None,headless=True,args=["--no-sandbox"])
                a=browser.new_context(viewport={"width":1440,"height":950}).new_page()
                b=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True).new_page()
                errors=[]
                for page in [a,b]:page.on("pageerror",lambda e:errors.append(str(e)))
                for page,name in [(a,"Alice"),(b,"Bob")]:
                    page.goto(base)
                    page.locator("#name").fill(name);page.locator("#email").fill(name.lower()+"@example.test");page.locator("#password").fill("my-test-pass-123");page.locator("#authSubmit").click()
                    expect(page.locator("#dashboard")).to_be_visible()
                a.locator("#create").click();expect(a.locator("#lobby")).to_be_visible();code=a.locator("#roomCode").inner_text()
                b.locator("#code").fill(code);b.locator("#joinForm button").click();expect(b.locator("#lobby")).to_be_visible()
                expect(a.locator("#playerCount")).to_have_text("2/4")
                expect(a.locator("#connection")).to_contain_text("Live room")
                a.locator("#start").click();expect(b.locator("#active")).to_be_visible()
                expect(a.locator("#clues .clue")).to_have_count(4);expect(b.locator("#clues .clue")).to_have_count(4)
                ids_a=a.locator("#clues .clue b").all_text_contents();ids_b=b.locator("#clues .clue b").all_text_contents();assert not set(ids_a)&set(ids_b)
                # Produce clue visibility on both screens from actual socket updates.
                for page in (a,b):
                    for i in range(4):page.locator("#clues .clue button").nth(i).click()
                expect(a.locator("#sharedCount")).to_have_text("8 / 8");expect(b.locator("#sharedCount")).to_have_text("8 / 8")
                a.locator("#message").fill("Let's compare the archive and dependencies.");a.locator("#chatForm button").click();expect(b.locator("#chatlog")).to_contain_text("compare the archive")
                # Solve using published clues, not server internals: historian lists broken and investigator lists required.
                shared=a.locator("#shared .clue p").all_text_contents()
                offline=next(s for s in shared if s.startswith("Archive scan:") and "offline" in s)
                dependencies=" ".join(s for s in shared if "requires" in s or "works only" in s)
                names=a.locator("#devices .device span").all_text_contents()
                answer=[n for n in names if n in offline and n in dependencies];assert len(answer)==2,answer
                for page in (a,b):
                    for n in answer:page.locator("#devices .device").filter(has_text=n).locator("input").check()
                    page.locator("#vote").click()
                expect(a.locator("#commit")).to_be_enabled()
                out=pathlib.Path("test-results");out.mkdir(exist_ok=True)
                a.screenshot(path=str(out/"desktop.png"),full_page=True);b.screenshot(path=str(out/"mobile.png"),full_page=True)
                assert b.evaluate("document.documentElement.scrollWidth <= window.innerWidth"),"Mobile horizontal overflow"
                a.locator("#commit").click();expect(a.locator("#resolved")).to_contain_text("Reality restored!")
                expect(b.locator("#resolved")).to_contain_text("Reality restored!")
                assert not errors,errors
                browser.close()
                print("PASS: two registered users, live lobby, private roles, 8 shared clues, synchronized chat, unanimous vote, correct repair, mobile, no JS errors")
        finally:p.terminate();p.wait(timeout=10)

if __name__=="__main__":main()

#!/usr/bin/python3
"""Tests: ./test_autofix.py   (about a minute; needs only git, no Apple account and no Xcode)

Real git repositories, with stand-ins for Apple, the AI tool, the tests and the upload.
"""
import base64
import http.server
import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.dont_write_bytecode = True
loader = importlib.machinery.SourceFileLoader("autofix", os.path.join(HERE, "autofix"))
af = importlib.util.module_from_spec(importlib.util.spec_from_loader("autofix", loader))
loader.exec_module(af)

GOOD = "sed -i '' 's/BUG/fixed/' App/A.swift; printf 'Fix the date\\n\\nIt was wrong.\\n' > .autofix/summary.md"
PASS = "! grep -q BUG App/A.swift"


class Apple(http.server.BaseHTTPRequestHandler):
    feedback, asked = [], []

    def do_GET(self):
        Apple.asked.append((self.path, self.headers["Authorization"]))
        path = urllib.parse.urlparse(self.path).path
        out = {"data": []}
        if path.endswith("betaFeedbackScreenshotSubmissions"):
            out = {"data": [], "included": []}
            for f in Apple.feedback:
                out["data"].append({"id": f["id"], "attributes": {"createdDate": f["date"], "comment": f["comment"]},
                                    "relationships": {"tester": {"data": {"type": "betaTesters", "id": "t" + f["id"]}}}})
                out["included"].append({"type": "betaTesters", "id": "t" + f["id"],
                                        "attributes": {"email": f["email"], "inviteType": f.get("how", "EMAIL")}})
        body = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


def sh(line, cwd=None):
    return subprocess.run(line, shell=True, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class Case(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Apple)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        af.API = f"http://127.0.0.1:{cls.server.server_port}"

    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        af.HOME = os.path.join(self.dir, "home")
        os.makedirs(af.HOME)
        sh(f"openssl ecparam -name prime256v1 -genkey -noout | openssl pkcs8 -topk8 -nocrypt -out {af.at('AuthKey.p8')}")
        self.origin = os.path.join(self.dir, "origin.git")
        self.other = os.path.join(self.dir, "other")  # someone else on the team
        sh(f"git init -q --bare -b main {self.origin} && git init -q -b main {self.other}")
        for name, text in (("App/A.swift", "let a = BUG\n"), ("App/B.swift", "let b = 1\n"),
                           ("My.xcodeproj/project.pbxproj", "project\n"), (".gitignore", "secret.txt\n")):
            os.makedirs(os.path.dirname(os.path.join(self.other, name)), exist_ok=True)
            with open(os.path.join(self.other, name), "w") as f:
                f.write(text)
        sh("git config user.name T; git config user.email t@example.com; git add -A; git commit -qm start; "
           f"git remote add origin {self.origin}; git push -q origin main", self.other)
        self.box = os.path.join(self.dir, "box")  # where the stand-ins leave marks
        os.makedirs(self.box)
        Apple.feedback, Apple.asked = [], []
        self.settings(MODE="ship", AGENT=GOOD, CHECKER="echo fine; echo SHIP", TEST=PASS)

    def settings(self, **new):
        base = {"TESTERS": "me@example.com", "REPO": self.origin, "BRANCH": "main", "APP_ID": "1", "KEY_ID": "KEY",
                "ISSUER_ID": "ISS", "MAY_CHANGE": "swift txt", "UPLOAD": f"cat App/A.swift App/B.swift >> {self.box}/upload",
                "NOTIFY": f"cat >> {self.box}/told"}
        old = {k: v for k, v in af.C.items() if k in ("MODE", "AGENT", "CHECKER", "TEST")}
        af.write(af.at("config.env"), "".join(f"{k}={v}\n" for k, v in {**base, **old, **new}.items()))
        af.load()

    def send(self, id="r1", email="me@example.com", **more):
        Apple.feedback.insert(0, {"id": id, "date": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() + 5)),
                                  "comment": "the date is wrong", "email": email, **more})

    def look(self, state=None):
        """One look for new screenshots, by a watcher that started before they were sent."""
        self.state = state or {"since": time.time() - 60, "reports": {}}
        af.look(self.state, lambda: None)
        return self.state["reports"]

    def main_has(self, name="App/A.swift"):
        return sh(f"git --git-dir={self.origin} show main:{name}")

    def mark(self, name):
        return af.read(os.path.join(self.box, name))

    def script(self, name, *steps):
        """A stand-in that does something else each time it is called."""
        for n, step in enumerate(steps, 1):
            af.write(os.path.join(self.box, f"{name}{n}"), step)
        return (f"echo x >> {self.box}/{name}-n; n=$(grep -c x {self.box}/{name}-n); "
                f"[ -f {self.box}/{name}$n ] || n={len(steps)}; . {self.box}/{name}$n")

    def push_other(self, change):
        return f"(cd {self.other} && git pull -q origin main && {change} && git add -A && git commit -qm other && git push -q origin main)"


class Shipping(Case):
    def test_screenshot_to_testflight(self):
        self.send()
        self.assertEqual(self.look()["r1"]["status"], "fixed")
        self.assertEqual(self.main_has(), "let a = fixed")
        self.assertIn("let a = fixed", self.mark("upload"))
        self.assertIn("Fix the date", self.mark("told"))
        log = sh(f"git --git-dir={self.origin} log -1 --format=%B main")
        self.assertIn("TestFlight-Feedback: r1", log)
        self.assertNotIn("me@example.com", log)
        self.look(self.state)  # the next look does nothing more
        self.assertEqual(sh(f"git --git-dir={self.origin} rev-list --count main"), "2")

    def test_only_your_testers(self):
        self.send("stranger", "you@example.com")
        self.send("link", how="PUBLIC_LINK")
        found = self.look()
        self.assertEqual({e["status"] for e in found.values()}, {"skipped"})
        self.assertIn("BUG", self.main_has())

    def test_older_screenshots_stay_alone(self):
        self.send()
        self.assertEqual(self.look({"since": time.time() + 60, "reports": {}}), {})

    def test_failed_test_goes_back_to_the_ai(self):
        self.settings(AGENT=self.script("ai", "echo '// BUG' >> App/B.swift", f"cat > {self.box}/prompt; {GOOD}"),
                      TEST=f"echo 'error: still wrong'; {PASS}")
        self.send()
        self.assertEqual(self.look()["r1"]["status"], "fixed")
        self.assertIn("error: still wrong", self.mark("prompt"))

    def test_second_look_says_no(self):
        for answer in ("echo 'it hides the bug'; echo FIX", "echo 'I would SHIP this but no'", "echo SHIP; echo FIX", "true"):
            with self.subTest(answer):
                self.settings(CHECKER=answer, AGENT=f"echo x >> {self.box}/n; echo \"// $(wc -l < {self.box}/n)\" >> App/A.swift; {GOOD}")
                self.send()
                self.assertEqual(self.look()["r1"]["status"], "needs you")
                self.assertIn("BUG", self.main_has())
        self.assertEqual(self.mark("upload"), "")

    def test_refused_change_cannot_come_back(self):
        self.settings(CHECKER=self.script("check", "echo FIX", "echo SHIP"))
        self.send()
        self.assertEqual(self.look()["r1"]["status"], "needs you")
        self.assertIn("BUG", self.main_has())

    def test_main_moves_during_the_fix(self):
        other = self.push_other("echo 'let b = 2' > App/B.swift")
        self.settings(TEST=self.script("test", f"{other} && {PASS}", f"cat App/B.swift > {self.box}/together; {PASS}"))
        self.send()
        self.assertEqual(self.look()["r1"]["status"], "fixed")
        self.assertIn("let b = 2", self.mark("together"))  # the two were tested as one
        self.assertEqual((self.main_has(), self.main_has("App/B.swift")), ("let a = fixed", "let b = 2"))

    def test_main_moves_and_the_two_do_not_work_together(self):
        other = self.push_other("echo 'let b = 2' > App/B.swift")
        self.settings(AGENT=f"{GOOD}; grep -q 2 App/B.swift && echo '// ok' >> App/A.swift; true",
                      TEST=self.script("test", f"{other} && {PASS}", "echo error: no; false", PASS))
        self.send()
        self.assertEqual(self.look()["r1"]["status"], "fixed")
        self.assertEqual((self.main_has(), self.main_has("App/B.swift")), ("let a = fixed\n// ok", "let b = 2"))

    def test_same_lines_changed_by_someone_else(self):
        other = self.push_other("echo 'let a = BUG + 1' > App/A.swift")
        self.settings(TEST=self.script("test", f"{other} && {PASS}", PASS))
        self.send()
        self.assertEqual(self.look()["r1"]["status"], "fixed")
        self.assertEqual(self.main_has(), "let a = fixed + 1")

    def test_protected_main(self):
        hook = os.path.join(self.origin, "hooks", "update")
        af.write(hook, '#!/bin/sh\n[ "$1" != refs/heads/main ]\n', 0o700)
        self.send()
        found = self.look()["r1"]
        self.assertEqual(found["status"], "needs you")
        self.assertIn("branch autofix/r1", found["note"])
        self.assertIn("fixed", sh(f"git --git-dir={self.origin} show autofix/r1:App/A.swift"))
        self.assertIn("BUG", self.main_has())

    def test_stopped_after_the_push(self):
        self.send()
        self.look()
        os.remove(os.path.join(self.box, "upload"))
        self.settings(AGENT="exit 1")  # must not be asked again
        for status in ("working", "merged"):
            self.state["reports"]["r1"]["status"] = status
            if os.path.exists(af.at("sent")):
                os.remove(af.at("sent"))  # it stopped before the upload
            self.assertEqual(self.look(self.state)["r1"]["status"], "fixed")
        self.assertEqual(self.mark("upload").count("fixed"), 2)

    def test_upload_fails(self):
        self.settings(UPLOAD="echo 'error: no account'; false")
        self.send()
        found = self.look()["r1"]
        self.assertEqual(found["status"], "needs you")
        self.assertIn("is on main, but not in TestFlight", found["note"])
        self.assertEqual(self.main_has(), "let a = fixed")

    def test_a_retry_never_sends_an_older_app(self):
        self.settings(UPLOAD=self.script("up", "false", f"cat App/B.swift >> {self.box}/upload"))
        self.send()
        self.look()
        sh(self.push_other("echo 'let b = 2' > App/B.swift"))
        self.state["reports"]["r1"]["status"] = "merged"
        self.assertEqual(self.look(self.state)["r1"]["status"], "fixed")
        self.assertEqual(self.mark("upload"), "let b = 2\n")
        self.state["reports"]["r1"]["status"] = "merged"  # stopped right after the upload
        self.assertIn("already sent", self.look(self.state)["r1"]["note"])
        self.assertEqual(self.mark("upload"), "let b = 2\n")

    def test_waiting_for_apple_never_sends_again(self):
        def fail(*_, **__):
            raise af.Later("no network")
        sleep, clock, now = af.time.sleep, af.time.time, [0]
        apple, af.apple = af.apple, fail
        af.time.sleep, af.time.time = lambda s: now.__setitem__(0, now[0] + s), lambda: now[0]
        try:
            self.assertRaises(af.Stop, af.wait_for_apple, "1.0", "1")
        finally:
            af.apple, af.time.sleep, af.time.time = apple, sleep, clock

    def test_main_never_stands_still(self):
        self.settings(TEST=f"(cd {self.other} && git pull -q origin main && date +%s%N >> App/B.swift && git commit -qam other "
                           f"&& git push -q origin main); echo x >> {self.box}/tests; {PASS}")
        self.send()
        found = self.look()["r1"]
        self.assertEqual(found["status"], "needs you")
        self.assertIn("keeps moving", found["note"])
        self.assertLessEqual(self.mark("tests").count("x"), 5)

    def test_ai_tool_stops_early(self):
        self.settings(AGENT=self.script("ai", "echo usage limit >&2; exit 1", GOOD))
        self.send()
        found = self.look()
        self.assertEqual(found["r1"]["status"], "trying again later")
        self.look(self.state)
        self.assertEqual(found["r1"]["status"], "trying again later")  # not yet
        found["r1"]["again"] = 0
        self.assertEqual(self.look(self.state)["r1"]["status"], "fixed")

    def test_ai_tool_never_works(self):
        self.settings(AGENT="exit 1")
        self.send()
        self.look()
        for _ in range(10):
            self.state["reports"]["r1"]["again"] = 0
            self.look(self.state)
        self.assertEqual(self.state["reports"]["r1"]["status"], "needs you")

    def test_upload_never_gets_ready(self):
        self.settings(PREPARE=self.script("prepare", "true", "echo error: offline; false"))
        self.send()
        self.look()
        for _ in range(10):
            self.state["reports"]["r1"]["again"] = 0
            self.look(self.state)
        found = self.state["reports"]["r1"]
        self.assertEqual(found["status"], "needs you")
        self.assertIn("is on main, but not in TestFlight", found["note"])

    def test_cannot_be_fixed_here(self):
        self.settings(AGENT="echo x >> App/A.swift; echo 'The server sends it.' > .autofix/cannot-fix.md")
        self.send()
        found = self.look()["r1"]
        self.assertEqual(found["status"], "needs you")
        self.assertIn("The server sends it.", found["note"])
        self.assertIn("BUG", self.main_has())


class Limits(Case):
    def test_off_limits(self):
        for bad in ("echo x >> My.xcodeproj/project.pbxproj", "echo x > App/run.sh", "echo x > .hidden", "echo x > Package.swift",
                    "echo x >> .gitignore", "ln -s /etc/hosts App/x.swift", "mkdir -p s && git init -q s && cd s && echo x > a.swift "
                    "&& git add . && git -c user.name=a -c user.email=a@b commit -qm x; cd ..", "rm -rf My.xcodeproj", "echo x > Makefile",
                    "mkdir .git; printf '[core]\\nfsmonitor = touch " + self.box + "/pwned\\n' > .git/config; echo x > App/y.py"):
            with self.subTest(bad):
                sh(f"rm -f {self.box}/ai*")
                self.settings(MODE="review", AGENT=self.script("ai", f"{GOOD}; {bad}", "true"))
                self.send()
                self.assertEqual(self.look()["r1"]["status"], "waiting for you")
                changed = sh(f"git --git-dir={self.origin} diff --name-only main autofix/r1")
                self.assertEqual(changed, "App/A.swift")
                self.assertFalse(os.path.exists(os.path.join(self.box, "pwned")))

    def test_ai_folder_has_no_git_and_no_extra_files(self):
        af.write(af.at("extra", "App", "Keys.plist"), "key")
        self.settings(AGENT=f"ls -a . App > {self.box}/seen; {GOOD}", TEST=f"cat App/Keys.plist > {self.box}/built; {PASS}")
        self.send()
        self.assertEqual(self.look()["r1"]["status"], "fixed")
        self.assertNotIn(".git\n", self.mark("seen"))
        self.assertNotIn("Keys", self.mark("seen"))
        self.assertEqual(self.mark("built"), "key")
        self.assertNotIn("Keys", sh(f"git --git-dir={self.origin} ls-tree -r --name-only main"))

    def test_checker_gets_the_testers_own_words(self):
        self.settings(AGENT=f"echo 'looks great' > .autofix/feedback.md; {GOOD}",
                      CHECKER=f"cat .autofix/feedback.md .autofix/change.diff > {self.box}/seen; echo SHIP")
        self.send()
        self.look()
        self.assertIn("the date is wrong", self.mark("seen"))
        self.assertIn("+let a = fixed", self.mark("seen"))

    def test_apple_key_cannot_get_out(self):
        key = af.at("AuthKey.p8")
        secret = af.read(key).splitlines()[1]
        for trick in (f"ln -sf {key} .autofix/summary.md", f"cat {key} > .autofix/summary.md", f"cat {key} > App/x.txt",
                      f"ln {key} App/x.txt", f"ln -sf {key} .autofix/cannot-fix.md", f"cat {key} > .autofix/cannot-fix.md"):
            with self.subTest(trick):
                self.settings(AGENT=f"{GOOD}; {trick}")
                self.send()
                found = self.look()["r1"]
                self.assertNotIn(secret, sh(f"git --git-dir={self.origin} log -p --all --text") + self.mark("told") + found["note"])
                sh(f"git --git-dir={self.origin} update-ref refs/heads/main $(git --git-dir={self.origin} rev-list --max-parents=0 main)")

    def test_names_that_only_look_different(self):
        for name in ("package.swift", "Package@swift-6.0.swift", "claude.md", "App.XCODEPROJ/a.json", "A/.x/b.swift", "a", "a.sh", "metro.config.js"):
            self.assertIsNotNone(af.forbidden("100644", name), name)
        self.assertIsNone(af.forbidden("100644", "My App/Views/Home.swift"))

    def test_leftover_process_does_not_hold_it_up(self):
        start = time.time()
        daemon = "import os,time; os.fork() and os._exit(0); os.setsid(); time.sleep(20)"
        self.assertEqual(af.run(["/usr/bin/python3", "-c", daemon]).code, 0)
        self.assertLess(time.time() - start, 10)

    def test_time_limit(self):
        start = time.time()
        done = af.run("echo before; (sleep 60; echo late) & sleep 60", limit=1)
        self.assertEqual((done.code, done.out), (124, "before\n"))
        self.assertLess(time.time() - start, 10)


class Rest(Case):
    def test_review_mode_leaves_main_alone(self):
        self.settings(MODE="review")
        self.send()
        found = self.look()["r1"]
        self.assertEqual((found["status"], found["note"]), ("waiting for you", "branch autofix/r1"))
        self.assertIn("BUG", self.main_has())
        self.assertEqual(self.mark("upload"), "")

    def test_pull_request_on_github(self):
        self.origin = shutil.move(self.origin, os.path.join(self.dir, "github.com", "me", "app.git")) if os.makedirs(
            os.path.join(self.dir, "github.com", "me")) is None else None
        tool = os.path.join(self.dir, "bin", "gh")
        af.write(tool, f"#!/bin/sh\necho \"$@\" > {self.box}/gh\ncat > {self.box}/body\necho https://github.com/me/app/pull/1\n", 0o700)
        path = os.environ["PATH"]
        self.addCleanup(os.environ.__setitem__, "PATH", path)
        os.environ["PATH"] = os.path.dirname(tool) + ":" + path
        self.settings(MODE="review")
        self.send()
        self.assertEqual(self.look()["r1"]["note"], "https://github.com/me/app/pull/1")
        self.assertIn("--repo me/app --head autofix/r1 --base main --title Fix the date", self.mark("gh"))
        self.assertIn("It was wrong.", self.mark("body"))

    def test_dragged_paths(self):
        folder = os.path.join(self.dir, "My Apps (iOS) & 'more'")
        os.makedirs(folder)
        dragged = __import__("re").sub(r"([ ()&'])", r"\\\1", folder)
        self.assertEqual({af.path_from(x) for x in (folder, dragged, dragged + " ", __import__("shlex").quote(folder))}, {folder})

    def test_what_to_run_before_building(self):
        folder = os.path.join(self.dir, "native")
        os.makedirs(os.path.join(folder, "ios"))
        self.assertEqual(af.before_building(folder, "ios/App.xcworkspace"), "")
        for name in ("package.json", "ios/Podfile"):
            af.write(os.path.join(folder, name), "")
        self.assertEqual(af.before_building(folder, "ios/App.xcworkspace"), "npm ci && cd ios && pod install")

    def test_other_lines_in_the_settings_reach_the_tools(self):
        for line in ("MY_TOKEN", "export MY_TOKEN"):
            for value in ("a=b c", '"a=b c"', "'a=b c'"):
                self.settings(**{line: value})
                self.assertEqual(af.run("echo $MY_TOKEN").out, "a=b c\n")

    def test_practice_sends_nothing(self):
        shot = os.path.join(self.dir, "shot.png")
        with open(shot, "wb") as f:
            f.write(b"\x89PNG data")
        self.settings(AGENT=f"ls .autofix/screenshots > {self.box}/seen; {GOOD}")
        self.assertEqual(af.main(["try", shot, "the date is wrong"]), 0)
        self.assertEqual(self.mark("seen"), "1.png\n")
        self.assertEqual(sh(f"git --git-dir={self.origin} for-each-ref --format='%(refname)'"), "refs/heads/main")
        self.assertEqual(self.mark("upload"), "")

    def test_token(self):
        head, body, sig = af.token().split(".")
        raw = base64.urlsafe_b64decode(sig + "==")
        self.assertEqual(len(raw), 64)

        def number(b):
            b = b.lstrip(b"\0")
            b = b"\0" + b if b[0] > 127 else b
            return b"\x02" + bytes([len(b)]) + b

        der = number(raw[:32]) + number(raw[32:])
        with open(os.path.join(self.dir, "sig"), "wb") as f:
            f.write(b"\x30" + bytes([len(der)]) + der)
        sh(f"openssl pkey -in {af.at('AuthKey.p8')} -pubout -out {self.dir}/pub")
        self.assertIn("Verified OK", sh(f"printf %s {head}.{body} | openssl dgst -sha256 -verify {self.dir}/pub -signature {self.dir}/sig"))

    def test_next_build(self):
        for want, *given in ((("1.0", "1"), "1.0", [], []), (("1.0", "4"), "1.0", [], [("1.0", "3"), ("1.0", "2")]),
                             (("2.0.1", "1"), "2.0", ["2.0", "1.9"], [("2.0", "7")]), (("2.1", "1"), "2.1", ["2.0"], [("2.0", "7")]),
                             (("2.0.1", "3"), "2.0", ["2.0"], [("2.0.1", "2"), ("2.0", "9")]), (("1.10", "1"), "1.10", ["1.9"], [])):
            self.assertEqual(af.next_build(*given), want)

    def test_settings_file(self):
        names = set(__import__("re").findall(r"\{([A-Z_]+)\}", af.CONFIG))
        af.write(af.at("config.env"), af.CONFIG.format(**dict.fromkeys(names, "x")).replace("MODE=x", "MODE=ship"))
        af.load()
        self.assertEqual((af.C["MODE"], af.C["TEST"], af.C["REPO"]), ("ship", "", "x"))


if __name__ == "__main__":
    unittest.main(buffer=True)

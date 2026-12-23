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
        old = {k: v for k, v in af.C.items() if k in ("MODE", "AGENT", "CHECKER", "TEST", "PICTURES")}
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


class Review(Case):
    """MODE=review: you get pictures, and nothing reaches main unless you merge it."""

    def setUp(self):
        super().setUp()
        self.settings(MODE="review", PICTURES="cp App/A.swift \"$AUTOFIX_PICTURES/1 Date.png\"")

    def on_github(self):
        """The same repository, now at an address that looks like GitHub's, with a stand-in for gh."""
        there = os.path.join(self.dir, "github.com", "me", "app.git")
        os.makedirs(os.path.dirname(there))
        self.origin = shutil.move(self.origin, there)
        sh(f"git remote set-url origin {self.origin}", self.other)
        af.write(os.path.join(self.dir, "bin", "gh"), f"""#!/bin/sh
echo "$@" >> {self.box}/gh
case "$1 $2" in
  "repo view") cat {self.box}/visibility 2>/dev/null || echo PRIVATE ;;
  "pr view") [ -e {self.box}/pr ] && cat {self.box}/pr || exit 1 ;;
  *) cat > {self.box}/body; echo https://github.com/me/app/pull/1; echo '{{"state": "OPEN", "url": "https://github.com/me/app/pull/1"}}' > {self.box}/pr ;;
esac
""", 0o700)
        path = os.environ["PATH"]
        self.addCleanup(os.environ.__setitem__, "PATH", path)
        os.environ["PATH"] = os.path.join(self.dir, "bin") + ":" + path
        self.settings()

    def github_says(self, *comments, state="OPEN", **more):
        af.write(os.path.join(self.box, "pr"), json.dumps({"state": state, "url": "https://github.com/me/app/pull/1", "comments": [
            {"id": str(n), "body": body, "viewerDidAuthor": mine} for n, (body, mine) in enumerate(comments)], **more}))

    def merge(self, how="git merge -q --no-ff -m merged origin/autofix/r1"):
        sh(f"git fetch -q && git checkout -q main && git pull -q origin main && {how} && git push -q origin main", self.other)

    def test_you_merge_it_and_it_goes_to_testflight(self):
        self.send()
        self.look()
        self.assertEqual(self.look(self.state)["r1"]["status"], "waiting for you")
        self.assertEqual((self.mark("upload"), self.main_has()), ("", "let a = BUG"))
        self.merge()
        Apple.feedback = []  # it waited so long that Apple's list no longer has it
        self.assertEqual(self.look(self.state)["r1"]["status"], "fixed")
        self.assertIn("let a = fixed", self.mark("upload"))
        self.look(self.state)
        self.assertEqual(self.mark("upload").count("fixed"), 1)

    def test_squashed_with_another_message(self):
        self.send()
        self.look()
        self.merge("git merge -q --squash origin/autofix/r1 && git commit -qm 'my own words' && git push -q origin :autofix/r1")
        self.assertEqual(self.look(self.state)["r1"]["status"], "fixed")

    def test_merged_together_with_something_that_breaks_it(self):
        self.send()
        self.look()
        self.merge("git merge -q origin/autofix/r1 && echo 'let a = BUG' > App/A.swift && git commit -qam oops")
        found = self.look(self.state)["r1"]
        self.assertEqual((found["status"], self.mark("upload")), ("needs you", ""))
        self.assertIn("does not pass any more", found["note"])

    def test_upload_fails_after_you_merged(self):
        self.settings(PREPARE=self.script("prepare", "true", "true", "true", "echo error: offline; false", "true"))
        self.send()
        self.look()
        self.merge()
        Apple.feedback = []
        found = self.look(self.state)["r1"]
        self.assertEqual(found["status"], "trying again later")
        found["again"] = 0
        self.assertEqual(self.look(self.state)["r1"]["status"], "fixed")

    def test_you_close_it(self):
        self.send()
        self.look()
        sh(f"git --git-dir={self.origin} update-ref -d refs/heads/autofix/r1")
        self.assertEqual(self.look(self.state)["r1"]["status"], "closed")
        self.look(self.state)
        self.assertEqual((self.mark("upload"), self.main_has()), ("", "let a = BUG"))

    def test_you_want_something_changed(self):
        self.settings(AGENT=self.script("ai", GOOD, f"cat > {self.box}/prompt; cat App/A.swift .autofix/feedback.md > {self.box}/had; "
                                        "echo '// blue' >> App/A.swift; echo 'Blue date' > .autofix/summary.md"),
                      CHECKER=f"cat .autofix/feedback.md > {self.box}/checked; echo SHIP")
        self.send()
        self.look()
        af.write(af.at("state.json"), json.dumps(self.state))
        self.assertEqual(af.main(["again", "make it blue"]), 0)
        Apple.feedback = []
        found = self.look(self.state)["r1"]
        self.assertEqual((found["status"], found["title"]), ("waiting for you", "Blue date"))
        self.assertIn("SAW YOUR EARLIER FIX", self.mark("prompt"))
        for part in ("let a = fixed", "the date is wrong", "make it blue"):
            self.assertIn(part, self.mark("had"))
        self.assertIn("make it blue", self.mark("checked"))
        self.assertEqual(sh(f"git --git-dir={self.origin} show autofix/r1:App/A.swift"), "let a = fixed\n// blue")
        self.assertIn("BUG", self.main_has())
        self.look(self.state)
        self.assertEqual(self.mark("ai-n").count("x"), 2)  # said once, done once
        self.merge()
        self.assertEqual(self.look(self.state)["r1"]["status"], "fixed")

    def test_a_change_that_does_not_work_leaves_the_fix_you_saw(self):
        self.send()
        self.look()
        for agent in ("echo 'Not in this app.' > .autofix/cannot-fix.md", "true"):
            self.settings(AGENT=agent)
            af.write(af.at("again", "r1"), "make it blue")
            found = self.look(self.state)["r1"]
            self.assertEqual(found["status"], "waiting for you")
            self.assertIn("Your change was not made", found["note"])
        self.assertEqual(sh(f"git --git-dir={self.origin} show autofix/r1:App/A.swift"), "let a = fixed")
        self.settings(AGENT="exit 1")
        af.write(af.at("again", "r1"), "make it blue")
        self.assertEqual(self.look(self.state)["r1"]["status"], "trying again later")
        self.merge()  # you took it as it was after all
        self.state["reports"]["r1"]["again"] = 0
        self.assertEqual(self.look(self.state)["r1"]["status"], "fixed")

    def test_ship_puts_it_on_main_as_it_is(self):
        self.settings(AGENT=self.script("ai", GOOD))
        self.send()
        self.look()
        af.write(af.at("state.json"), json.dumps(self.state))
        self.assertEqual(af.main(["ship"]), 0)
        self.assertEqual(self.look(self.state)["r1"]["status"], "fixed")
        self.assertEqual((self.main_has(), self.mark("ai-n").count("x")), ("let a = fixed", 1))
        self.assertIn("let a = fixed", self.mark("upload"))

    def test_ship_after_main_moved(self):
        self.send()
        self.look()
        sh("git checkout -q main && git pull -q origin main && echo new > App/New.swift && git add -A && git commit -qm other && git push -q origin main", self.other)
        af.write(af.at("ship", "r1"), "")
        self.assertEqual(self.look(self.state)["r1"]["status"], "fixed")
        self.assertEqual((self.main_has(), self.main_has("App/New.swift")), ("let a = fixed", "new"))
        main = sh(f"git --git-dir={self.origin} rev-parse main")
        self.assertEqual(sh(f"git --git-dir={self.origin} rev-parse autofix/r1"), main)  # its pull request counts as merged

    def test_ship_with_a_change(self):
        self.settings(AGENT=self.script("ai", GOOD, f"cat .autofix/feedback.md > {self.box}/had; echo '// blue' >> App/A.swift; echo Blue > .autofix/summary.md"))
        self.send()
        self.look()
        af.write(af.at("state.json"), json.dumps(self.state))
        self.assertEqual(af.main(["ship", "make it blue"]), 0)
        self.assertEqual(self.look(self.state)["r1"]["status"], "fixed")
        self.assertIn("make it blue", self.mark("had"))
        self.assertEqual(self.main_has(), "let a = fixed\n// blue")

    def test_ship_does_not_get_past_the_checks(self):
        self.send()
        self.look()
        self.settings(CHECKER="echo FIX")
        for words in ("", "make it blue"):
            af.write(af.at("ship", "r1"), words)
            found = self.look(self.state)["r1"]
            self.assertEqual((found["status"], self.main_has(), self.mark("upload")), ("waiting for you", "let a = BUG", ""))
        self.settings(CHECKER="echo SHIP", AGENT="echo '// red' >> App/A.swift; echo Red > .autofix/summary.md")
        af.write(af.at("again", "r1"), "make it red")  # ship was for that one time
        self.assertEqual((self.look(self.state)["r1"]["status"], self.main_has()), ("waiting for you", "let a = BUG"))

    def test_ship_changes_nothing_you_did_not_see(self):
        self.settings(AGENT=self.script("ai", GOOD))
        self.send()
        self.look()
        self.settings(CHECKER=self.script("check", "echo FIX", "echo SHIP"))
        af.write(af.at("ship", "r1"), "")
        found = self.look(self.state)["r1"]
        self.assertEqual((found["status"], self.main_has(), self.mark("ai-n").count("x")), ("waiting for you", "let a = BUG", 1))
        self.assertIn("It is not on your main branch", found["note"])
        af.write(af.at("ship", "r1"), "")  # the fix you saw is still there to take
        self.assertEqual((self.look(self.state)["r1"]["status"], self.main_has()), ("fixed", "let a = fixed"))

    def test_ship_leaves_your_own_work_on_its_branch(self):
        self.send()
        self.look()
        sh("git fetch -q && git checkout -q autofix/r1 && echo '// mine' >> App/A.swift && git commit -qam mine && git push -q origin autofix/r1", self.other)
        af.write(af.at("ship", "r1"), "")
        found = self.look(self.state)["r1"]
        self.assertEqual((found["status"], self.main_has()), ("waiting for you", "let a = BUG"))
        self.assertIn("has changed since", found["note"])
        self.assertIn("// mine", sh(f"git --git-dir={self.origin} show autofix/r1:App/A.swift"))

    def test_ship_that_main_does_not_accept(self):
        self.settings(AGENT=self.script("ai", GOOD, "echo '// blue' >> App/A.swift; echo Blue > .autofix/summary.md"))
        self.send()
        self.look()
        af.write(os.path.join(self.origin, "hooks", "update"), '#!/bin/sh\n[ "$1" != refs/heads/main ]\n', 0o700)
        af.write(af.at("ship", "r1"), "make it blue")
        found = self.look(self.state)["r1"]
        self.assertEqual((found["status"], self.main_has()), ("waiting for you", "let a = BUG"))
        self.assertIn("did not accept the push", found["note"])
        self.assertEqual(sh(f"git --git-dir={self.origin} show autofix/r1:App/A.swift"), "let a = fixed")  # still the one you saw

    def test_ship_in_a_comment(self):
        self.on_github()
        self.send()
        self.look()
        self.github_says(("/ship", False), ("do not /ship this", True), ("/shipping is slow", True), ("ship it", True))
        self.assertEqual((self.look(self.state)["r1"]["status"], self.main_has()), ("waiting for you", "let a = BUG"))
        self.settings(AGENT="echo '// blue' >> App/A.swift; echo Blue > .autofix/summary.md")
        self.github_says(("/ship", True), ("/again make it blue", True))  # the last one counts
        self.assertEqual((self.look(self.state)["r1"]["status"], self.main_has()), ("waiting for you", "let a = BUG"))
        self.github_says(("/ship", True), ("/again make it blue", True), ("/ship", True))
        self.assertEqual((self.look(self.state)["r1"]["status"], self.main_has()), ("fixed", "let a = fixed\n// blue"))

    def test_one_that_needs_you_goes_on(self):
        self.settings(AGENT="echo 'Which date?' > .autofix/cannot-fix.md")
        self.send()
        self.assertEqual(self.look()["r1"]["status"], "needs you")
        self.assertEqual(self.look(self.state)["r1"]["status"], "needs you")
        self.settings(AGENT=f"cat .autofix/feedback.md > {self.box}/had; " + GOOD)
        af.write(af.at("state.json"), json.dumps(self.state))
        self.assertEqual(af.main(["again", "the one at the top"]), 0)
        Apple.feedback = []  # Apple's links do not work for ever
        self.assertEqual(self.look(self.state)["r1"]["status"], "waiting for you")
        for part in ("the date is wrong", "the one at the top"):
            self.assertIn(part, self.mark("had"))
        self.assertTrue(os.path.isdir(af.at("waiting", "r1", "screenshots")))

    def test_one_lost_fix_does_not_stop_the_others(self):
        self.send()
        self.look()
        shutil.rmtree(af.at("repo.git"))
        self.state["reports"]["old"] = {"date": "2026", "status": "waiting for you", "note": "branch autofix/old"}
        self.send("r2")
        found = self.look(self.state)
        self.assertEqual([found[x]["status"] for x in ("r1", "r2", "old")], ["waiting for you", "waiting for you", "closed"])
        self.assertIn("./autofix upload", found["old"]["note"])

    def test_merged_and_deleted_while_it_looks(self):
        self.send()
        self.look()
        real = af.landed

        def late(*a):  # the branch was still there a moment ago
            af.landed = real
            self.merge("git merge -q --no-ff -m merged origin/autofix/r1 && git push -q origin :autofix/r1")
            return real(*a)
        af.landed = late
        self.addCleanup(setattr, af, "landed", real)
        self.assertEqual(self.look(self.state)["r1"]["status"], "fixed")

    def test_changed_after_main_changed_the_same_lines(self):
        self.settings(AGENT=self.script("ai", GOOD, f"cat > {self.box}/prompt; {GOOD}"))
        self.send()
        self.look()
        sh(self.push_other("echo 'let a = BUG + 1' > App/A.swift"))
        af.write(af.at("again", "r1"), "make it blue")
        self.assertEqual(self.look(self.state)["r1"]["status"], "waiting for you")
        self.assertIn("+let a = fixed", self.mark("prompt"))
        self.assertEqual(sh(f"git --git-dir={self.origin} show autofix/r1:App/A.swift"), "let a = fixed + 1")

    def test_pictures_on_a_page(self):
        self.send()
        found = self.look()["r1"]
        folder = os.path.dirname(found["page"])
        self.assertEqual([af.read(os.path.join(folder, "pictures", x, "1 Date.png")) for x in ("before", "after")],
                         ["let a = BUG\n", "let a = fixed\n"])
        self.assertIn('<th>Date<td><img src="pictures/before/1%20Date.png"><td><img src="pictures/after/1%20Date.png">', af.read(found["page"]))

    def test_no_pictures_and_why(self):
        self.settings(PICTURES="", AGENT=f"{GOOD}; echo 'It only stops a <crash>.' > .autofix/no-pictures.md")
        self.send()
        self.assertIn("There are no pictures. It only stops a &lt;crash&gt;.", af.read(self.look()["r1"]["page"]))
        for broken in ("true", "false", "mkdir $AUTOFIX_PICTURES/x.png; ln -s /etc/hosts $AUTOFIX_PICTURES/y.png"):
            self.settings(PICTURES=broken, AGENT=GOOD)
            self.send("r" + broken[:4])
            found = self.look()["r" + broken[:4]]
            self.assertEqual(found["status"], "waiting for you")
            self.assertIn("Taking them did not work", af.read(found["page"]))

    def test_a_picture_test_goes_only_into_a_test_file(self):
        self.settings(PICTURES="")
        base = af.fetch()
        for first in ("", "// target: T file: /etc/x.swift", "// target: T file: ../x.swift", "// target: T file: App/none.swift"):
            with self.assertRaises(af.Refused):
                af.take_pictures(base, first + "\nimport XCTest\n", os.path.join(self.dir, "to"), os.path.join(self.dir, "log"))

    def test_pull_request_with_pictures(self):
        self.on_github()
        self.send()
        self.assertEqual(self.look()["r1"]["note"], "https://github.com/me/app/pull/1")
        self.assertIn("pr create --repo me/app --title Fix the date --body-file - --head autofix/r1 --base main", self.mark("gh"))
        body = self.mark("body")
        self.assertIn("It was wrong.", body)
        self.assertIn("/again", body)
        shown = __import__("re").findall(r"https://github.com/me/app/blob/(\w+)/(\S+)\?raw=true", body)
        self.assertEqual([sh(f"git --git-dir={self.origin} show {sha}:{name}") for sha, name in shown], ["let a = BUG", "let a = fixed"])
        self.assertNotIn("png", sh(f"git --git-dir={self.origin} ls-tree -r --name-only autofix/r1"))
        self.send("r2")  # the pictures of an earlier fix stay where they are
        self.look(self.state)
        self.assertEqual(sh(f"git --git-dir={self.origin} rev-list --count autofix/pictures"), "2")
        sh(f"git --git-dir={self.origin} update-ref -d refs/heads/autofix/pictures")  # you deleted them: they stay gone
        self.send("r3")
        self.look(self.state)
        self.assertEqual(sh(f"git --git-dir={self.origin} rev-list --count autofix/pictures"), "1")

    def test_no_pictures_in_a_public_repository(self):
        self.on_github()
        for answer in ("PUBLIC", ""):
            af.write(os.path.join(self.box, "visibility"), answer)
            self.send("r" + answer)
            self.assertEqual(self.look()["r" + answer]["status"], "waiting for you")
            self.assertIn("./autofix show", self.mark("body"))
            self.assertNotIn("<img", self.mark("body"))
        self.assertNotIn("pictures", sh(f"git --git-dir={self.origin} for-each-ref"))

    def test_comments_on_the_pull_request(self):
        self.on_github()
        self.send()
        self.look()
        self.github_says(("/again make it red", False), ("looks good", True), ("try /again later", True), ("/again", True))
        self.assertEqual(self.look(self.state)["r1"]["status"], "waiting for you")
        self.assertNotIn("pr edit", self.mark("gh"))
        self.settings(AGENT=f"cat .autofix/feedback.md > {self.box}/had; echo '// blue' >> App/A.swift; echo Blue > .autofix/summary.md")
        self.github_says(("/again make it red", False), ("looks good", True), ("/again make it blue", True))
        self.assertEqual(self.look(self.state)["r1"]["status"], "waiting for you")
        self.assertIn("make it blue", self.mark("had"))
        self.assertNotIn("red", self.mark("had"))
        self.assertIn("pr edit autofix/r1 --repo me/app --title Blue", self.mark("gh"))
        self.settings(AGENT="exit 1")  # the same comment does not count twice
        self.github_says(("/again make it red", False), ("looks good", True), ("/again make it blue", True))
        self.assertEqual(self.look(self.state)["r1"]["status"], "waiting for you")
        self.github_says(state="CLOSED")
        self.assertEqual(self.look(self.state)["r1"]["status"], "closed")


class Rest(Case):
    def test_review_mode_leaves_main_alone(self):
        self.settings(MODE="review")
        self.send()
        found = self.look()["r1"]
        self.assertEqual((found["status"], found["note"]), ("waiting for you", "branch autofix/r1"))
        self.assertIn("BUG", self.main_has())
        self.assertEqual(self.mark("upload"), "")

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

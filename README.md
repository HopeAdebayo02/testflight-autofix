# testflight-autofix

Send a screenshot of a bug from TestFlight. Get the fix back.

```
 iPhone    you send a screenshot of the bug
             │
 your Mac    your AI tool finds the cause and fixes it   ◄─┐
             │                                             │ not good enough?
             the app is built and tested                   │ the reason goes back,
             │                                             │ up to 3 tries
             a second AI run checks the fix  ──────────────┘
             │
 you         see pictures of your app, before and after
             │
             ├─ merge it         it goes to TestFlight
             ├─ ask for changes  it is made again
             └─ close it         nothing happens
```

It is one file that runs on your Mac. There is no server, no account to make and nothing to install.

## What you need

- A Mac with [Xcode](https://apps.apple.com/app/xcode/id497799835)
- An app that is already in TestFlight, with you as an internal tester
- Its code in git, on any host (GitHub, GitLab, Bitbucket, your own)
- An AI coding tool that runs in the terminal, such as Claude Code or Codex
- If your code is on GitHub: its [gh](https://cli.github.com) tool, logged in (`gh auth login`). With it you get a pull request for each fix, and in a private repository the pictures are in it

## Set it up

**1. Get this tool.** In Terminal:

```
git clone https://github.com/HopeAdebayo02/testflight-autofix.git
cd testflight-autofix
```

**2. Make a key for your Apple account.** This is how the tool reads your feedback and uploads builds.

1. Open [App Store Connect > Users and Access > Integrations](https://appstoreconnect.apple.com/access/integrations/api).
2. Under **Team Keys**, press **+**. Name it `autofix` and choose **Admin**.
3. Download the key. Apple lets you do this only once.
4. Leave the page open. You need the **Issuer ID** on it in the next step.

**3. Answer six questions.** The tool finds out the rest by itself, then checks that every part works.

```
./autofix setup
```

**4. Practise.** Take any screenshot of a small bug and say what is wrong. You get the fix and its pictures. Nothing is pushed or uploaded.

```
./autofix try screenshot.png "The total is wrong when the cart is empty"
```

To see that uploading works too, send your app to TestFlight as it is now: `./autofix upload`

**5. Switch it on.**

```
./autofix start
```

That's it. On your iPhone, open the TestFlight version of your app and take a screenshot of a bug. Tap the preview, finish it, and choose **Share Beta Feedback**. Write a line about what is wrong and send it.

> Your Mac has to be on, awake and logged in. If it is asleep, the screenshot waits until it wakes up.

## Say yes or no

A finished fix waits on its own branch until you decide. Nothing reaches your main branch without you.

- **Look.** `./autofix show` opens the pictures on your Mac. If your repository on GitHub is private, the pull request shows them too, so you can decide on your phone.
- **Yes:** merge it, the way you always do. It is then built and sent to TestFlight.
- **Almost:** say what to change, and you get new pictures. Use `./autofix again "a bit more space between the lines"`, or on GitHub a comment that starts with `/again`.
- **Yes, without looking again:** `./autofix ship`, or a comment that starts with `/ship`. Alone, the fix goes to your main branch as it is. With words after it (`/ship but make the title bigger`), that change is made first. It still has to pass every check, and it is not shown to you again.
- **No:** close the pull request or delete the branch.

When a fix stops and needs you, say how to go on in the same way: `./autofix again "I mean the date at the top"`.

The tool sees by itself that you merged. If you changed the fix and gave it another message, it may not: then run `./autofix upload`.

The pictures are drawn by your app itself, on a simulator, with the code from before and after the fix. Your AI tool writes a small test for that. It needs a unit test target that runs inside your app (Xcode's **Unit Testing Bundle**). Without one you get the fix without pictures.

## Let it do everything

Once you trust it, open `~/.testflight-autofix/config.env` and change one line:

```
MODE=ship
```

Then run `./autofix check`. From then on, a fix that passes every check goes to your main branch and to TestFlight with nobody in between. Turn on **Automatic Updates** for your app in TestFlight and it installs itself too.

These builds go to your internal testers only and can never reach the App Store. (If you set your own `UPLOAD`, that is up to your command.)

## Use your own tools

Every part can be swapped. The settings are in `~/.testflight-autofix/config.env`.

| Setting | Empty means | Or use any command, for example |
|---|---|---|
| `AGENT` | (asked in setup) | `claude`, `codex`, or your own (see below) |
| `CHECKER` | the same tool as `AGENT` | a different AI, for a second opinion |
| `PREPARE` | nothing (setup fills it in for CocoaPods, npm and Flutter) | `pod install`, `npm ci && cd ios && pod install` |
| `TEST` | Xcode builds and tests (or only builds, if your app has no tests) | `fastlane test`, `make test` |
| `UPLOAD` | Xcode signs and uploads | `fastlane beta`, or `true` if your CI uploads every push |
| `PICTURES` | your AI tool writes a small test that takes them | any command that saves `.png` files in the folder `$AUTOFIX_PICTURES` |
| `NOTIFY` | a notification on your Mac | `curl -s -d @- https://ntfy.sh/a-long-secret-name` to reach your phone |

A command works if it ends with exit code 0. It runs in a fresh copy of your code. `NOTIFY` gets the message on stdin.

**Another AI tool.** Any command works if it reads a prompt from stdin and edits the files in the current folder without asking questions. If yours wants the prompt as an argument, write `"$(cat)"` in its place:

```
AGENT=gemini --approval-mode auto_edit
AGENT=cursor-agent -p --force "$(cat)"
```

If your tool gets its key from your shell profile, add that line to `config.env` too (for example `GEMINI_API_KEY=...`). The watcher does not see your shell.

Used as `CHECKER`, it also has to end its answer with a line that says `SHIP` or `FIX`. The prompt asks for that. `./autofix check` tries your AI tool for real and tells you whether it works.

## Commands

| | |
|---|---|
| `./autofix status` | what it is doing, and how each screenshot went |
| `./autofix show` | opens the pictures of the fixes that wait for you |
| `./autofix again "..."` | has a waiting fix made again, with what you want changed |
| `./autofix check` | tests every part, and says how to repair what is broken |
| `./autofix stop` | stop watching |
| `./autofix start` | start again, also after you update this tool with `git pull` |

To remove it: `./autofix stop`, then `rm -rf ~/.testflight-autofix` and `xcrun simctl delete testflight-autofix`.

## When something goes wrong

Start with `./autofix check`. For one screenshot, `./autofix status` says what happened and where its logs are.

| You see | Do this |
|---|---|
| The scheme is not in git | In Xcode: **Product > Scheme > Manage Schemes**, tick **Shared**, commit and push |
| The app does not build because a file is missing | It is probably a file you keep out of git. Put a copy in `~/.testflight-autofix/extra`, in the same place as in your app's folder |
| Apple refused the key | Check `KEY_ID` and `ISSUER_ID` in the settings, and that the key has **Admin** access |
| Signing failed | Open the app in Xcode, tick **Automatically manage signing**, and archive once by hand |
| Apple asks about encryption | Add `ITSAppUsesNonExemptEncryption` to your Info.plist (`NO` for most apps) |
| Your main branch refuses the push | It is protected. Use `MODE=review`, or let your account push to it |
| "Fix needs you" | The AI could not fix it, or the cause is not in the app. The message says why, and whether anything reached your main branch |

## Is it safe?

Read this before you choose `MODE=ship`.

- **Nothing reaches your main branch unless you merge it**, as long as `MODE` is `review`. That is how it starts.
- **Only people you name can start a fix**, and only if you invited them to TestFlight by email. Everyone else's screenshots are skipped.
- **The AI tool gets a plain copy of your code**: no git history, no keys, and none of the files in `extra`. `claude` can only read and change files in that copy. `codex` can only change files there and in temporary folders, but it can read other files on your Mac, and a command of your own can do whatever you let it. A fix that holds your Apple key is stopped before it is pushed. If your code has Claude Code hooks in `.claude`, those run too.
- **A fix cannot touch** the Xcode project, packages, hidden files, scripts or settings. Only the kinds of file in `MAY_CHANGE` go through (setup adds Dart or JavaScript for Flutter and React Native apps).
- **What is shipped is what was tested.** If your main branch moves in the meantime, the two are tested together before they go to TestFlight.
- **In a private repository on GitHub, the pictures go on a branch** called `autofix/pictures`. In a public one they are not uploaded. The tester's own screenshots never are.
- **Only comments by you count.** Those are the ones from the account that the `gh` tool on your Mac is logged in with.
- **Your tests run code that an AI wrote, on your Mac, as you.** That is the biggest risk here. To put a wall around it, run this tool in a separate macOS user account.
- **Your Apple key stays on your Mac**, in a folder only you can open. Your code and the screenshots go to the company behind your AI tool, as they do when you use it by hand.
- **A checked fix can still be wrong.** Undo one with `git revert`.

## How well tested is this?

`./test_autofix.py` runs the whole path in about a minute with stand-ins for Apple and the AI tool. Reading feedback was also checked against a real App Store Connect account, and in practice runs Claude Code fixed bugs in two apps, one of them a real app with over 1,000 tests, where it also took the pictures from before and after. The built-in upload has not yet sent a build to Apple, and a full fix with Codex has not been run yet. If you try one of those, please [say how it went](https://github.com/HopeAdebayo02/testflight-autofix/issues).

## License

[MIT](LICENSE): use it, change it and share it, also in paid work. This project is not made or endorsed by Apple. TestFlight and Xcode are trademarks of Apple Inc.

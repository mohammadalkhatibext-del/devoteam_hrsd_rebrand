# Git Workflow — AI Executive Office

This document explains how every team member should work with this repository. Follow these steps for every task you work on.

---

## The One Rule

> **Never push directly to `main` or `develop`. Always work on your own branch and open a Pull Request.**

---

## First Time Setup (Do This Once)

### Step 1 — Make sure Git is installed

Open your terminal and run:

```bash
git --version
```

If you see a version number, you're good. If not, download Git from [git-scm.com](https://git-scm.com).

### Step 2 — Configure your Git identity

```bash
git config --global user.name "Your Name"
git config --global user.email "your.email@example.com"
```

### Step 3 — Clone the repository

```bash
git clone https://github.com/mohammadalkhatibext-del/HRSD-AI-Executive-Office.git
cd HRSD-AI-Executive-Office
```

You now have a local copy of the project on your machine.

---

## Every Time You Start a New Task

### Step 1 — Switch to `develop` and pull the latest changes

Always start from the latest version of `develop` before creating your branch.

```bash
git checkout develop
git pull origin develop
```

### Step 2 — Create your branch

Name your branch using your name and a short description of the task:

```
yourname/short-description
```

Examples:
```
sara/chat-panel
ali/rag-pipeline
mohammad/fix-auth-token
```

To create and switch to your branch:

```bash
git checkout -b yourname/short-description
```

---

## While You Work

### Step 3 — Save your changes with commits

After making changes, stage and commit them:

```bash
git add .
git commit -m "short description of what you did"
```

Good commit message examples:
- `feat: build ChatPanel component`
- `fix: correct token expiry logic`
- `style: update button colors for Arabic layout`

Commit as often as makes sense — don't save everything in one giant commit at the end.

### Step 4 — Push your branch to GitHub

```bash
git push origin yourname/short-description
```

If it's your first push on this branch, Git may ask you to set the upstream. Just run the command it suggests, or use:

```bash
git push --set-upstream origin yourname/short-description
```

---

## When Your Task Is Done

### Step 5 — Open a Pull Request on GitHub

1. Go to the repository on GitHub:
   `https://github.com/mohammadalkhatibext-del/HRSD-AI-Executive-Office`

2. You will see a yellow banner at the top saying **"Compare & pull request"** — click it.
   If you don't see the banner, click the **Pull requests** tab → **New pull request**.

3. Make sure the settings are:
   - **base:** `develop`
   - **compare:** your branch (`yourname/short-description`)

4. Fill in the PR form:
   - **Title:** Short description of what this PR does
   - **Description:** Copy the template below, fill it in, and paste it into the description box

### PR Description Template

Copy this exactly, fill in every section, and paste it as your PR description:

```
## What does this PR do?
<!-- One or two sentences. What feature or fix does this introduce? -->


## What issue does it close?
<!-- Write the issue number. Example: Closes #3 -->
Closes #


## Changes made
<!-- List every meaningful change you made. Be specific. -->
-
-
-


## How to test it
<!-- Step by step — what should the reviewer do to verify your work works correctly? -->
1.
2.
3.


## Screenshots (if UI changes)
<!-- If you changed anything visual, paste a screenshot here. Delete this section if not applicable. -->


## Notes for the reviewer
<!-- Anything the reviewer should know — tricky logic, decisions you made, things to watch out for. Delete if nothing to add. -->
```

**Example of a filled PR description:**

```
## What does this PR do?
Builds the ChatPanel and MessageBubble components with Arabic and English support.

## What issue does it close?
Closes #1

## Changes made
- Added ChatPanel component with message list and input box
- Added MessageBubble component with RTL support for Arabic
- Connected send button to placeholder onSend prop

## How to test it
1. Run the frontend with `npm run dev`
2. Navigate to the chat page
3. Type a message and click Send — it should appear as a bubble
4. Switch language to Arabic — text and layout should flip to RTL

## Screenshots (if UI changes)
[paste screenshot here]

## Notes for the reviewer
RTL layout uses the `dir` attribute on the wrapper div. If Arabic text still appears LTR, check that the lang prop is being passed correctly from the parent.
```

5. Click **Create pull request**.

### Step 6 — Wait for review

The lead will review your PR. They may:
- **Approve and merge it** — your work is done
- **Request changes** — make the requested changes on the same branch, commit, and push again. The PR updates automatically.

---

## Keeping Your Branch Up to Date

If `develop` has been updated while you are still working on your branch, sync it to avoid conflicts:

```bash
git checkout develop
git pull origin develop
git checkout yourname/short-description
git merge develop
```

Resolve any conflicts, then commit and push.

---

## Quick Reference

| Action | Command |
|---|---|
| Get latest `develop` | `git checkout develop && git pull origin develop` |
| Create your branch | `git checkout -b yourname/task-name` |
| Stage all changes | `git add .` |
| Commit | `git commit -m "your message"` |
| Push branch | `git push origin yourname/task-name` |
| Sync with develop | `git merge develop` (while on your branch) |

---

## Branch Naming Examples

| Team Member | Task | Branch Name |
|---|---|---|
| Sara | Build chat panel | `sara/chat-panel` |
| Ali | RAG pipeline | `ali/rag-pipeline` |
| Mohammad | Fix auth token | `mohammad/fix-auth-token` |
| Reem | Calendar view | `reem/calendar-view` |

---

## What NOT to Do

- Do not run `git push origin main`
- Do not run `git push origin develop`
- Do not merge your own PR without a review
- Do not work directly on `main` or `develop`

If you accidentally push to the wrong branch, notify the lead immediately.

---

## Questions?

Contact the project lead: **@mohammadalkhatibext-del**

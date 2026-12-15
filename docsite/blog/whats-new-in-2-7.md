---
title: "What's new in 2.7: any ACP agent, and your hands on a stopped item"
description: Kraft runs any Agent Client Protocol agent from one short file, and you can now open a stopped item's session and work in it yourself.
date: 2026-12-15
author: Omid Karami
image: /blog/whats-new-in-2-7/acp.png
tags: [release]
draft: true
---

Kraft 2.7 is out. It runs any agent that speaks the Agent Client Protocol from one short harness file, under the same caps and tool limits as the rest. And when a work item stops, you can now open its session and work in it yourself.

## Run any ACP agent

Before 2.7, every agent needed a harness file mapping Kraft's capabilities onto its command line: which flag sets the model, how a session resumes, where it writes usage. The [Agent Client Protocol](https://agentclientprotocol.com) settles all that between agent and client, so an ACP agent needs no flags mapped. This is the core of OpenCode's entry:

```yaml [config/harnesses/opencode-acp.yaml]
id: opencode-acp
kind: acp
command: [opencode, acp]
reports: [tokens, cost]
asks_everything:
  env: { OPENCODE_CONFIG_CONTENT: '{"permission":{"*":"ask"}}' }
tool_names: { read: Read, write: Write, edit: Edit, shell: Bash,
              glob: Glob, grep: Grep, webfetch: WebFetch }
options:
  model: { config: model }
```

Kraft's own ACP client starts the agent, and the agent says what it offers when the session starts. The other keys are how Kraft keeps control:

- **Tool limits.** `asks_everything` makes the agent ask before every tool call, and Kraft's permission gate answers each one from the task's `allowed_tools` and `deny_tools`. `tool_names` maps the agent's tool names onto Kraft's.
- **Caps.** `reports` says the agent sends tokens and cost, so a token budget and a dollar cap can count them. Under a cap it can't count, Kraft refuses to launch rather than run blind.
- **Where it runs.** Like any other agent, an ACP agent runs in a sandbox or on a remote machine. Only the agent's command goes in the sandbox; Kraft's client stays outside.

::blog-animation
---
name: acp
still: /blog/whats-new-in-2-7/acp.png
alt: "An illustration of an ACP session: Kraft's client opens a session with OpenCode and sends it a task. OpenCode asks before each tool call, and Kraft's permission gate answers each one: it allows reading a file and running the tests, and rejects a web fetch the task's deny_tools forbids. OpenCode ends its turn, Kraft prompts it again, and the cost it reports counts against the item's 10 dollar cap."
---
::

Claude Code itself can run this way, through the `claude-agent-acp` bridge. [Claude over ACP, compared](/reference/harnesses/claude-over-acp) has that entry and OpenCode's to copy, and what the bridge keeps and loses against the shipped `claude` harness, which stays the default.

Before you trust a new entry, run `kraft admin acp-probe` on it. It runs one short session against the real agent and answers every ask. Then it tells you whether the agent asked, reported usage and did what its entry declares. An add-on can also ship an ACP entry, but your harness profile, never the entry, names the command it runs.

**What it costs.** Kraft hands an ACP session no MCP servers, an ACP harness can't be a fallback target, and a deny list holds only for tools Kraft can name, through `tool_names` or the agent's own names. [Add an ACP agent](/guides/harnesses/adding-a-harness#add-an-acp-agent) has the steps, and [How a tool limit is held over ACP](/reference/harnesses/harness-files#how-a-tool-limit-is-held-over-acp) the details.

## Take over a stopped item

When an item is paused, or has stopped because it needs you, you used to steer it from outside, with a note on a resume or a retry. Now you can open its session:

```bash
kraft item takeover ID
```

Your own agent opens in the item's worktree, with the worker's conversation behind it when there is one. Claude Code and Codex fork that conversation and leave the worker's untouched. OpenCode, Amp, Antigravity and Cursor can't fork: you continue the worker's own, and Kraft says so before the agent starts. An item that stopped for you has no paused session to pick up, so there you start a fresh one.

You work as in any session, and permission prompts come to you: you are the policy now. While you hold it, the board, the console, VS Code and Herdr show the item as **taken over since 14:02**, with no buttons, and Kraft refuses every verb that would act on it.

::blog-animation
---
name: takeover
still: /blog/whats-new-in-2-7/takeover.png
alt: "An illustration of a takeover: an item is paused at implementation. kraft item takeover forks the worker's session into your terminal, and the item reads taken over since 14:02. You fix the failing test and commit, then exit; Kraft frees the item and prints the resume command. The item resumes, and implementation, verification and the rest of the chain run on your commit, up to the final review."
---
::

When you exit, Kraft frees the item and prints what to do next. For a paused item that's usually `kraft item resume ID`: the step runs again with your commits and your conversation, and its tests and reviews still check what you did. The agent that picks it up is told a person worked in the session, and it checks `git log` and `git status` first. For an item that stopped for you, it's `skip` if you finished the step, or `retry --steer` to run it again on your commits, without your conversation.

**What it costs.** Kraft doesn't record your session's spend, so dollar caps don't see it. Neither Kraft's tool limits nor the repo's `env:` settings apply: the session runs with your login and environment. You can't take over a sandboxed item or one that runs on a remote machine. [Take over a stopped item](/guides/day-to-day/take-over-an-item) has the full list.

## Also in 2.7

- **Every agent on your machine, set up at once.** `kraft admin init` finds Claude Code, Codex, Gemini CLI, OpenCode and Amp, and sets up Kraft and Kraft Lite in each from a plugin copy matching the server's version. See [Set up every agent at once](/guides/day-to-day/agent-integration#set-up-every-agent-at-once).
- **Kraft answers the review bots.** With `replies: true` it answers their threads, and with `resolve_fixed: true` it resolves a thread once it confirms the fix. See [Let Kraft answer the review bots](/guides/customize/add-review-agents#let-kraft-answer-the-review-bots).
- **The default chain waits for the review bots before CI,** fixes whichever finds a problem first, and skips triage when the bots only approved or said nothing. A wait with [`watch_ci`](/concepts/how-review-and-ci-waits-settle#when-the-wait-also-watches-ci) also ends early on a red pipeline.
- **An update can be undone.** `kraft admin update` copies your configuration and databases before it installs, and keeps the copy until the next update goes through. See [Roll back to an earlier 2.x release](/guides/run/back-up-and-restore#roll-back-to-an-earlier-2x-release).
- **You see which conflicts an agent resolved.** The final review opens by naming the node and the files both sides changed. A conflict handler that drops one of your commits now stops the item instead of carrying on without it.
- **Herdr.** A plugin shows each live work item as a tab in [Herdr](/guides/day-to-day/herdr).

## Before you upgrade

Check these if you have your own scripts or chains:

- Without a terminal, `kraft admin init` now needs `-y`, and Kraft Lite's `/kraft-lite:status` skill is now `/kraft-lite:chain-status`.
- A forge task's `reviewers`, `pipeline` and `wait.grace_period` keys move under `config:`. Old files still load, with a warning, until the next major release. When Kraft first saves one, it keeps the original as `<file>.pre-config`. An earlier release can't read the new form, so restore those copies before downgrading.

Upgrade with `kraft admin update`. [Upgrade Kraft](/guides/run/upgrade-kraft) has the steps, and the [2.7.0 release notes](https://github.com/itsOmidKarami/kraft/releases/tag/v2.7.0) list every change and fix.

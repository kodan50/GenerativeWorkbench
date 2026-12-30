# OpenClaw in the workbench: draft (2026-12-20)

Status: a draft. Nothing is built, installed or started. Where it runs is not decided.

Scope (decided 2026-12-20): OpenClaw is a different program that would call the workbench's model
server. Another tool is responsible for installing and running it later. So the workbench does not
need to install or launch OpenClaw. The section "What the workbench would add" below is the larger
option, kept for reference; the smaller scope is the first part of it (the model address) plus the notes.

## What it is

OpenClaw is an open-source, MIT-licensed personal agent. It browses the web, reads and writes
files, runs shell commands and connects to services, on instructions in plain language.
It runs on your own computer, a server, or a Raspberry Pi.
Official docs: https://docs.openclaw.ai/ (install: /install/node, sandboxing: /gateway/sandboxing,
audit: /gateway/security/running-the-audit). Not yet read in full; the facts here came from search
results and must be checked against the docs before anything is built.

## Why it is dangerous

- Text the agent reads (a web page, a message) can give it orders (prompt injection).
- Third-party skills (plugins) are code. Cisco's scanner found nine problems, two critical, in one tested skill.
- Many copies have been found reachable from the internet, and CVEs up to 8.8 are reported.
- Its own sandbox is off by default. When on, tools run in Docker, but the gateway stays on the host.

Rule for the workbench: it never runs on this PC's own account, and never reachable from the network.

## Where it goes: one decision still open

All real sandboxes need something turned on first. This PC has Windows 10 Pro, WSL (no distribution),
no Node, no Docker; Windows Sandbox, Hyper-V and Virtual Machine Platform are off.

| Choice | For | Against |
|---|---|---|
| WSL2 Ubuntu | keeps state, easy to reset or delete | needs Virtual Machine Platform and a reboot; must turn off access to Windows drives and Windows programs (`automount` and `interop` in `wsl.conf`) |
| Windows Sandbox | thrown away each time; most isolated | needs the feature and a reboot; setup repeats every run |
| Separate machine (Pi, old laptop) | nothing shared with this PC | cannot be tested from here |

Whichever it is, the guest must reach the model server on this PC. On Windows 10 that means
`workbench start text --lan` (no password), so the firewall must allow only the sandbox's address.

## What the workbench would add (only after the choice above)

1. A catalog entry under agents, shown in the menu under "Agentic work" with its own sub-heading,
   named clearly as an agent that acts on its own.
2. First run: a warning that must be confirmed, and a refusal to run outside the chosen sandbox.
3. A command that checks the sandbox and gives the agent the text model's address
   (`http://<host>:8082/v1`, OpenAI style; see API.md).
4. Pin its version and Node version (Node 24 or newer per the docs), with hashes, like the other downloads.
5. Run `openclaw security audit` after setup and show the result.
6. Tests that need no network or VM: the catalog entry, the warning, the refusals.

## Model

Guides say models under about 7B struggle with tools, and 14B or more is safer. This PC (8 GB card)
can run the 9B (`qwen3.5-9b`). Expect weaker results than in demonstrations.

## Open questions

- Which sandbox (above).
- Does it work against a llama.cpp server? Guides cover Ollama; NVIDIA's guide uses a plain
  OpenAI-style address, which is what the workbench provides. To be tried, in the sandbox only.
- Which chat or other connections it may have. Suggest none at first.
- What folder it may see. Suggest one empty folder inside the sandbox.

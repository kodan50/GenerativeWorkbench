# REA support: TO-DO (2026-12-21)

Status: a note, not a plan. Nothing is built or tested. Pick this up after the Muster, workbench
and multi-pool/multi-card rewrites are done.

## Goal

Check whether several OpenCode agents, started by the workbench (and spread over Muster machines),
can use REA (https://github.com/morluto/rea, local fork kodan50/rea) at the same time.

## Decided so far

- REA is an MCP server; agents are its clients. REA does not start agents. The workbench starts them
  and each OpenCode gets its own REA. Changing REA to start agents would need a maintainer scope
  decision (REA CONTRIBUTING.md), so it is not planned.
- OpenCode is already a supported REA client: `npx rea-agents setup --client opencode`.
- Workbench installing Ghidra and a JDK itself is allowed. The "bring your own" rule is in REA's
  AGENTS.md and binds only REA's installers.

## To check, in order

1. One OpenCode on the local text model, REA registered, one small binary. Do tool calls work at
   all with the model that fits the card (9B was the guess; under about 7B is reported to struggle)?
2. N OpenCode agents on one machine against one binary. Open the target once first so the first
   analysis is not repeated. Read-only work only.
3. Ghidra install by the workbench: Ghidra 12.2 or newer in 12.x (12.1 is refused), a 64-bit full
   JDK (25 or newer for 12.2) with `javac`. Set `GHIDRA_INSTALL_DIR` and `JAVA_HOME`, then confirm
   with `npx rea-agents doctor --provider ghidra`. Pin versions with hashes; record which REA
   version it was tested against.
4. Muster worker pool: each worker needs Node, REA, Ghidra, a JDK and a copy of the binary, in the
   app's own cache folder. Workers would need a GPU each for a model server (`need_gpu=True`),
   unless they all use one server. Ask the owner first whether the binary may leave this machine.
5. Findings: checkpoints are local and saves are not merged (a later `close_binary` fails with
   `cleanup_incomplete`). Keep workers read-only and return findings as text or an exported
   snapshot. Whether REA snapshot import/export can combine findings from several machines is
   NOT checked.

## Open questions

- Who splits the work (a script, or one lead agent), and by what: function range, module, question?
- With the multi-pool/multi-card changes, does each agent get its own model server, or share one?
- Windows Ghidra in REA is experimental and read-only; Linux x64 is the better worker.

## Where the facts came from

REA docs read on 2026-12-21: `docs/getting-started/installation.md` (supported agents, Ghidra
requirements, parallel sessions and checkpoints), `docs/reference/mcp-contracts.md` (8 concurrent
requests by default), `AGENTS.md`, `CONTRIBUTING.md`. Muster rules: `~/muster/ADDING_MUSTER.md`.
Licences named in conversation (Ghidra Apache 2.0, OpenJDK GPL with classpath exception) were from
memory; check before pinning.

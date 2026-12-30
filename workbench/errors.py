"""Every error code a program can get from the workbench (`"code"` in the --json answer when "ok" is false).

This is the one list. `workbench errors [--json]` prints it, API.md's table is checked against it by the tests, and `Problem(code=...)`
refuses a code that is not here. To add a code: add it here (with what a program should do about it), add its row to API.md, add a test
that raises it. A failure without a code is a plain "something went wrong": show `error` to the person and let them decide."""

# code: what happened, the extra fields in the answer, and what a program is expected to do.
CODES = {
    "too_small": {
        "meaning": "no model of the job fits the biggest usable graphics card (or the RAM), even if installed",
        "fields": ["needs_mb", "have_mb", "ram_mb", "cards"],
        "program": "say so politely (error is already a sentence); offer a smaller job or another computer",
    },
    "no_addon": {
        "meaning": "the add-on asked for is not installed",
        "fields": ["name"],
        "program": "offer to run `workbench addon add <its description file>`, then try again",
    },
    "not_installed": {
        "meaning": "a model that fits exists but is not installed",
        "fields": ["suggest"],
        "program": "offer to run `workbench install <suggest>`, then try again",
    },
    "no_card": {
        "meaning": "no usable graphics card (a slow run on the processor is possible: `workbench start --cpu`)",
        "fields": ["cards"],
        "program": "tell the person; offer the processor only if a slow run is acceptable",
    },
    "flagged": {
        "meaning": "every card that could do the job is marked as faulty in Muster",
        "fields": ["cards"],
        "program": "tell the person which card; they clear the flag in Muster once it is fixed",
    },
    "bad_file": {
        "meaning": "the checkpoint given with --model-file is cut short (an interrupted download or copy); checked first, before anything is claimed, copied or started",
        "fields": ["file", "have_mb", "needs_mb", "reason"],
        "program": "mark that file as unusable in your own library and ask for a new download; do not retry",
    },
    "no_source": {
        "meaning": "`workbench update`: this copy does not know which repository and branch it came from (no INSTALL.json, not a git checkout)",
        "fields": [],
        "program": "tell the person to install again from a git checkout, or run `workbench update --repo URL --branch NAME`",
    },
    "update_failed": {
        "meaning": "`workbench update` could not finish; nothing of the program was changed unless `step` is installer",
        "fields": ["step", "detail"],
        "program": "show `error` to the person; step is one of git, look, branch, dirty, fetch, merge, clone, installer, platform",
    },
}


def known(code):
    return code in CODES


def table():
    """Plain text, one block per code."""
    out = []
    for code, c in CODES.items():
        out.append(f"{code}\n  {c['meaning']}\n  extra fields: {', '.join(c['fields']) or 'none'}\n  program: {c['program']}")
    return "\n\n".join(out)

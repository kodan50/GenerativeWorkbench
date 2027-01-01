"""Try another build of the image program on this computer's card before trusting it.

  stage    `tune --build cuda` compiles the CUDA build beside the usual program, which stays as it is
  compare  `tune` times every build that is there, with the same task (and any `--try` options), and keeps a picture of each
  switch   `tune --use cuda` makes this computer's image servers that build from then on; `--use usual` goes back
With --on NODE the same happens on another computer, which is claimed through Muster while it does."""
import json
import os
import time

from . import bench, catalog, install, servers
from .common import CACHE, ROOT, Problem, say

FILE = CACHE / "tune.json"
PICTURES = ROOT / "Creations" / "Images" / "tune"
BUILDS = ("usual", "cuda")
ENV = "WORKBENCH_IMAGE_BACKEND"


class _Using:
    """For the length of a `with`, this process takes the named build, whatever the computer is switched to."""
    def __init__(self, build):
        self.value = "cuda" if build == "cuda" else "usual"

    def __enter__(self):
        self.before = os.environ.get(ENV)
        os.environ[ENV] = self.value

    def __exit__(self, *_):
        if self.before is None:
            os.environ.pop(ENV, None)
        else:
            os.environ[ENV] = self.before


def built(cat, build):
    with _Using(build):
        return catalog.program_path(cat, "image").exists()


def stage(cat, build):
    with _Using(build):
        if catalog.program_path(cat, "image").exists():
            say(f"The {build} build is already there.")
        install.install_program(cat, "image")


def use(cat, build):
    if build == "cuda" and not built(cat, build):
        raise Problem("the CUDA build is not there yet. Make it first: workbench tune --build cuda")
    catalog.set_backend("image", build)


def compare(cat, model=None, model_file=None, card=None, options=()):
    """One row per build and set of options: {"build", "options", "score" (steps/s) or "error", "picture"}."""
    if any(s["kind"] == "image" for s in servers.running()):
        raise Problem("an image server is running. Stop it first: workbench stop image")
    rows, stamp = [], time.strftime("%Y%m%d-%H%M%S")
    for build in BUILDS:
        if not built(cat, build):
            continue
        for number, extra in enumerate(["", *options]):
            row = {"build": build, "options": extra}
            with _Using(build):
                try:
                    name = model or servers.pick_model(cat, "image", bool(model_file))
                    say(f"Timing the {build} build" + (f" with {extra}" if extra else "") + " ...")
                    server, already = servers.start(cat, name, card=card, keep_free=0, extra=extra, model_file=model_file)
                    try:
                        picture = PICTURES / f"{stamp}-{build}-{number}.png"
                        row.update(score=round(bench.measure("image", server["url"], keep=picture), 3), picture=str(picture), model=name)
                    finally:
                        servers.stop("image")
                except Problem as problem:
                    row["error"] = str(problem).strip()[-300:]
            rows.append(row)
    if not rows:
        raise Problem("no image program is installed. Run: workbench install image")
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps({"at": stamp, "rows": rows}, indent=2), encoding="utf-8")
    return rows


def lines(rows, current):
    out = [f"{r['build']:6} " + (f"{r['score']:7.2f} steps/s" if "score" in r else "failed: " + r["error"]) + (f"  {r['options']}" if r["options"] else "")
           for r in rows]
    out.append(f"This computer now uses the {current} build. The pictures are in {PICTURES}: look at them before switching.")
    return "\n".join(out)


def on(cat, node, args, remote, cluster, sync):
    """The same command on another computer, claimed for as long as it takes."""
    from pathlib import Path
    if remote.load(node):
        raise Problem(f"{node} has servers from this computer. Stop them first: workbench stop --on {node}")
    claim = cluster.call("claim", node, "-j", "workbench-tune", "-t", "7200", allow_failure=True)
    if not claim.get("ok"):
        held = claim.get("holder") or {}
        raise Problem(f"{node} could not be claimed" + (f": held by {held.get('owner')} for {held.get('job')}" if held else "") + ".")
    try:
        where = remote.target(node)
        remote.deploy(where)
        there = ["tune"]
        for flag, value in (("--build", args.build), ("--use", args.use), ("--model", args.model), ("--card", args.card)):
            if value is not None:
                there += [flag, str(value)]
        there += [f"--try={extra}" for extra in args.tries]
        if args.model_file:
            there += ["--model-file", sync.model_file(where, Path(args.model_file).expanduser().resolve(), remote.ssh, base=remote.folder(where))]
        return remote.run_there(where, there, timeout=7200)
    finally:
        cluster.call("release", node, allow_failure=True)

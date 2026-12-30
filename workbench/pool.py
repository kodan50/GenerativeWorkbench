"""One job on SEVERAL computers at once (`workbench get image --spread`): this computer first, then every other that can run it.

This computer goes first so that its server has the job's usual port (8190 for images); each other computer's server is reached on the
next free port here (remote.py, _local_port). A program that gives each server its own work reads the `servers` list of the answer."""
import argparse

from . import bench, cluster, remote, servers
from .common import Problem, say


def get(cat, args, jobs, names, pins, run_local):
    """args: the parsed `get` arguments. run_local(args) is the CLI's own `run`, used to start (or find) the server on this computer.
    Returns (data, text) like every command."""
    job, local = jobs[0], []
    here_plan = cluster.options(cat, jobs, [cluster.here()], bench.load(), pins, running=servers.running())[0]["plan"]
    if here_plan["placed"]:
        try:
            data, _ = run_local(argparse.Namespace(**{**vars(args), "command": "ensure", "kinds": names, "swap": True, "lan": False, "cpu": False, "strict": True}))
            local = [{**x, "node": "this computer"} for x in data["servers"]]
        except Problem as problem:
            say(f"This computer was left out: {problem}")
    done = {"where": "", "servers": [], "nodes": []}
    try:
        done = remote.spread(cat, job, limit=args.max_computers, keep_free=args.keep_free, model_file=args.model_file, lora_dir=args.lora_dir,
                             extra=args.extra, pins=pins)
    except Problem:
        if not local:
            raise
    every = local + done["servers"]
    nodes = (["this computer"] if local else []) + done["nodes"]
    return ({"where": ", ".join(nodes), "servers": every, "nodes": nodes, "split": False, "spread": True},
            "\n".join(f"{x['job']}: {x['url']}  (on {x['node']})" for x in every))

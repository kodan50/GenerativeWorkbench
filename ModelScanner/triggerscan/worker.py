"""One graphics card's share of a split scan. farm.py starts it, here or over ssh, and talks to it by stdin/stdout.

    python worker.py sd15|sdxl      then one JSON line per request, one JSON line per answer
    python worker.py --cards        the Vulkan graphics cards here, as JSON

Requests:  {"put": SHA256, "size": N}  followed by the N bytes of a LoRA file
           {"scan": SHA256 or {"ref": NAME}, "words": [...]}
Messages for people go to stderr. The word list is chosen by the caller, so every card scores what it is given
and nothing else: a word's score does not depend on the other words.
"""
import hashlib
import json
import os
import sys

# The math library's default is a thread per processor. The work here is many small sums, where that only gets in
# the way, above all with two workers on one computer or other programs running. Set before numpy is loaded.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "4")

import lib

INCOMING = lib.OUT / "incoming"


def cards():
    import wgpu
    found = [a.info for a in wgpu.gpu.enumerate_adapters_sync() if a.info["backend_type"] == "Vulkan"]
    return list(dict.fromkeys(i["device"] for i in found if i["adapter_type"] in ("DiscreteGPU", "IntegratedGPU")))


def serve(kind, stdin, answer):
    import scan
    try:
        scanner = scan.SDXL() if kind == "sdxl" else scan.SD15()
    except Exception as error:   # usually a card without room; said in one line, not as a crash
        answer({"error": f"{type(error).__name__}: {' '.join(str(error).split())}"})
        return
    states = scanner.states_of if kind == "sdxl" else scanner.encode
    bases = {}   # words without a LoRA, kept so that the next LoRA on the same words is quicker
    answer({"ready": scanner.gpu.name})
    while True:
        line = stdin.readline()
        if not line:
            return
        request = json.loads(line)
        if "put" in request:
            data = stdin.read(request["size"])
            if hashlib.sha256(data).hexdigest() != request["put"]:
                answer({"error": "the LoRA arrived damaged"})
                continue
            INCOMING.mkdir(parents=True, exist_ok=True)
            (INCOMING / f"{request['put']}.safetensors").write_bytes(data)
            answer({"ok": True})
            continue
        try:
            which, words = request["scan"], request["words"]
            path = (lib.REFS / f"{which['ref']}.safetensors" if isinstance(which, dict)
                    else INCOMING / f"{which}.safetensors")
            key = hashlib.sha256("\n".join(words).encode()).hexdigest()
            if key not in bases:
                bases[key] = states(words)
            answer({"scores": scanner.scan(path, words, bases[key])})
        except Exception as error:
            answer({"error": f"{type(error).__name__}: {error}"})


if __name__ == "__main__":
    out = sys.stdout
    sys.stdout = sys.stderr

    def reply(message):
        print(json.dumps(message), file=out, flush=True)

    if sys.argv[1:] == ["--cards"]:
        reply({"cards": cards()})
    else:
        serve(sys.argv[1], sys.stdin.buffer, reply)

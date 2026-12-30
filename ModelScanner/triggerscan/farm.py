"""A scanner that shares the words between several graphics cards, here or on other computers.

It offers what scan.SD15 and scan.SDXL offer (.words and .scan(path, words)), so the rest of the tool does
not care which it has. TRIGGERSCAN_WORKERS lists the workers: [{"name": ..., "command": [...],
"env": {...}}]; workbench/triggers.py writes it. Each command ends up running worker.py.
Words are handed out in batches as cards become free, so a fast card does more of them. A card keeps to the
batches it has had before, because it remembers their results without a LoRA, and takes another card's only
when its own are done. A card that fails is dropped and its batch goes to another.
"""
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import lib

BATCH = 2048


class Lost(Exception):
    pass


class Worker:
    def __init__(self, spec, kind):
        self.name, self.sent, self.words = spec["name"], set(), 0
        self.had = set()   # batches whose results without a LoRA this worker holds
        self.process = subprocess.Popen([*spec["command"], kind], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        env={**os.environ, **spec.get("env", {})})
        self.ready = False

    def read(self):
        line = self.process.stdout.readline()
        if not line:
            raise Lost("it stopped answering")
        answer = json.loads(line)
        if "error" in answer:
            raise Lost(answer["error"])
        return answer

    def ask(self, request, data=b""):
        try:
            if not self.ready:
                self.name += f" ({self.read()['ready']})"
                self.ready = True
            self.process.stdin.write(json.dumps(request).encode() + b"\n" + data)
            self.process.stdin.flush()
        except OSError:
            raise Lost("it stopped")
        return self.read()

    def close(self):
        try:
            self.process.stdin.close()
            self.process.wait(timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            self.process.kill()
            self.process.wait()
        self.process.stdout.close()


class Farm:
    def __init__(self, specs, kind, words, batch=BATCH):
        self.words, self.batch = words, batch
        self.lock = threading.Lock()
        self.workers = [Worker(spec, kind) for spec in specs]

    def take(self, worker, todo, keys):
        """The batch this worker should do next: one it has had, else one nobody has had, else any."""
        with self.lock:
            if not todo:
                return None
            others = set().union(*(w.had for w in self.workers if w is not worker), set())
            number = min(todo, key=lambda n: (keys[n] not in worker.had, keys[n] in others, n))
            todo.remove(number)
            return number

    def scan(self, path, words=None):
        words = self.words if words is None else words
        path = Path(path)
        if path.parent == lib.REFS:
            which, data = {"ref": path.stem}, None
        else:
            data = path.read_bytes()
            which = hashlib.sha256(data).hexdigest()
        parts = [words[i:i + self.batch] for i in range(0, len(words), self.batch)]
        keys = [hashlib.sha256("\n".join(part).encode()).hexdigest() for part in parts]
        todo, done = set(range(len(parts))), {}

        def run(worker):
            number = None
            try:
                if data is not None and which not in worker.sent:
                    worker.ask({"put": which, "size": len(data)}, data)
                    worker.sent.add(which)
                while len(done) < len(parts):
                    number = self.take(worker, todo, keys)
                    if number is None:   # another worker may yet fail and hand its batch back
                        time.sleep(0.2)
                        continue
                    done[number] = worker.ask({"scan": which, "words": parts[number]})["scores"]
                    worker.had.add(keys[number])
                    worker.words += len(parts[number])
                    number = None
            except Lost as problem:
                if number is not None:
                    with self.lock:
                        todo.add(number)
                print(f"  {worker.name} was left out: {problem}", file=sys.stderr, flush=True)
                self.workers.remove(worker)
                worker.process.kill()
                worker.close()

        started = time.time()
        threads = [threading.Thread(target=run, args=(w,), daemon=True) for w in list(self.workers)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        if len(done) < len(parts):
            raise SystemExit("No graphics card could finish the scan; see the messages above.")
        print(f"  {path.name}: {len(words)} words in {time.time() - started:.0f} s", file=sys.stderr, flush=True)
        return {name: [x for number in range(len(parts)) for x in done[number][name]] for name in done[0]}

    def close(self):
        for worker in self.workers:
            print(f"  {worker.name} scored {worker.words} words", file=sys.stderr, flush=True)
            worker.close()


def from_environment(kind):
    """A Farm over the workers the workbench listed, or None to scan on this computer's card as usual."""
    specs = json.loads(os.environ.get("TRIGGERSCAN_WORKERS") or "[]")
    if not specs:
        return None
    import scan
    return Farm(specs, kind, scan.vocabulary(scan.tokenizer()))

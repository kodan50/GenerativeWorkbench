"""Pick a folder, see what is in it, run a model in GWB's web page. All running is done by `workbench` commands."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import identify
from identify import ROOT, catalog


def workbench(args):
    """Run one workbench command and return its --json answer."""
    python = Path(sys.executable).with_name("python.exe" if os.name == "nt" else Path(sys.executable).name)
    # Files, not pipes: the server that `start` leaves running could hold a pipe open for good.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        subprocess.run([str(python), "-B", "-P", "-m", "workbench", *args, "--json"], cwd=ROOT,
                       env={**os.environ, "PYTHONPATH": str(ROOT)}, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        out.seek(0)
        err.seek(0)
        try:
            answer = json.loads(out.read().decode("utf-8", "replace"))
        except ValueError:
            answer = {"ok": False, "error": err.read().decode("utf-8", "replace")[-1500:] or "no answer"}
    return answer


class Window:
    def __init__(self, root):
        self.root, self.cat = root, catalog.load()
        self.items, self.busy, self.started = [], False, False
        root.title("GWB: models in a folder")
        root.geometry("900x520")

        top = ttk.Frame(root, padding=8)
        top.pack(fill="x")
        ttk.Button(top, text="Choose folder…", command=self.choose).pack(side="left")
        self.where = ttk.Label(top, text="No folder chosen")
        self.where.pack(side="left", padx=8)

        panes = ttk.PanedWindow(root, orient="horizontal")
        panes.pack(fill="both", expand=True, padx=8)
        self.list = tk.Listbox(panes, width=45, exportselection=False)
        self.list.bind("<<ListboxSelect>>", lambda _: self.show())
        self.detail = tk.Text(panes, wrap="word", width=55, state="disabled", relief="flat", padx=8)
        panes.add(self.list, weight=1)
        panes.add(self.detail, weight=2)

        bottom = ttk.Frame(root, padding=8)
        bottom.pack(fill="x")
        self.run_button = ttk.Button(bottom, text="Run", command=self.run, state="disabled")
        self.run_button.pack(side="left")
        self.cpu = tk.BooleanVar()
        ttk.Checkbutton(bottom, text="Use the CPU (slow)", variable=self.cpu, command=self.show).pack(side="left", padx=8)
        self.stop_button = ttk.Button(bottom, text="Stop the image server", command=self.stop, state="disabled")
        self.stop_button.pack(side="left")
        self.status = ttk.Label(bottom, text="")
        self.status.pack(side="left", padx=8)

    def choose(self):
        folder = filedialog.askdirectory(title="Folder with models or LoRAs")
        if not folder:
            return
        self.where["text"] = folder
        self.status["text"] = "Reading…"
        self.root.update_idletasks()
        self.items, self.notes = identify.scan(folder)
        self.list.delete(0, "end")
        for item in self.items:
            mark = "✔" if item.model else "–"
            self.list.insert("end", f"{mark}  {item.path.relative_to(folder)}")
        self.status["text"] = f"{sum(1 for i in self.items if i.model)} of {len(self.items)} can run"
        if self.items:
            self.list.selection_set(0)
        self.show()

    def selected(self):
        chosen = self.list.curselection()
        return self.items[chosen[0]] if chosen else None

    def write(self, text):
        self.detail["state"] = "normal"
        self.detail.delete("1.0", "end")
        self.detail.insert("1.0", text)
        self.detail["state"] = "disabled"

    def show(self):
        item = self.selected()
        steps = item and identify.plan(self.cat, item, self.items, self.cpu.get())
        if item:
            self.write("\n".join([identify.describe(item, steps), "", "About this folder:", *self.notes]))
        else:
            self.write("\n".join(getattr(self, "notes", ["No models found."])))
        self.run_button["state"] = "normal" if steps and not self.busy else "disabled"

    def run(self):
        item = self.selected()
        steps = identify.plan(self.cat, item, self.items, self.cpu.get())
        if steps["download"] and not messagebox.askyesno(
                "Download", "This will download " + " and ".join(steps["download"]) + " into GWB. Continue?"):
            return
        self.busy = True
        self.run_button["state"] = "disabled"
        self.status["text"] = "Working… downloads and loading can take a while"
        threading.Thread(target=self.work, args=(steps,), daemon=True).start()

    def work(self, steps):
        answer = {"ok": True}
        try:
            if steps["install"]:
                answer = workbench(steps["install"])
            if answer["ok"]:
                answer = workbench(steps["start"])
        except OSError as error:
            answer = {"ok": False, "error": str(error)}
        self.root.after(0, self.done, answer)

    def done(self, answer):
        self.busy = False
        self.show()
        if not answer["ok"]:
            self.status["text"] = "Did not start"
            messagebox.showerror("Did not start", answer["error"])
            return
        if not answer.get("already_running"):
            self.started = True
            self.stop_button["state"] = "normal"
        self.status["text"] = answer["url"]
        webbrowser.open(answer["url"])

    def stop(self):
        answer = workbench(["stop", "image", "--here"])
        self.started = not answer["ok"]
        self.stop_button["state"] = "normal" if self.started else "disabled"
        self.status["text"] = "Stopped" if answer["ok"] else answer["error"]


if __name__ == "__main__":
    root = tk.Tk()
    window = Window(root)

    def close():
        if window.started and messagebox.askyesno("Close", "Stop the image server you started here too?"):
            window.stop()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", close)
    window.choose()
    root.mainloop()

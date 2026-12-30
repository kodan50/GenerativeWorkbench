# External models

Point at a folder of models or LoRAs, see what GWB can run, and run it in GWB's image web page.
Nothing is copied or imported: the file is used where it is.

- Windows: double-click `ExternalModels.cmd` (run `workbench.cmd` once first).
- Text listing only: `python ExternalModels/identify.py FOLDER`

It handles single-file SD 1.5 and SDXL checkpoints and LoRAs (`.safetensors`). Other files are named but
not run. `.ckpt`, `.pt` and `.bin` files are never opened, because loading them can run code.

Not done yet: ComfyUI and the other front ends, other model families, GGUF, Hugging Face addresses, Linux launcher.

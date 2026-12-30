import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ExternalModels"))
import identify   # noqa: E402

UNET = "model.diffusion_model.input_blocks.1.1.transformer_blocks.0.attn2.to_k.weight"
SDXL = [(UNET, [640, 2048]), ("first_stage_model.decoder.conv_in.weight", [512, 4, 3, 3]),
        ("conditioner.embedders.0.weight", [1])]
LORA = [("lora_te2_text_model.lora_down.weight", [4, 1280])]


def fake(path, tensors, meta=None):
    """A .safetensors file with a real header and one byte per tensor."""
    table = {name: {"dtype": "F16", "shape": shape, "data_offsets": [i, i + 1]} for i, (name, shape) in enumerate(tensors)}
    if meta:
        table["__metadata__"] = meta
    head = json.dumps(table).encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(struct.pack("<Q", len(head)) + head + bytes(len(tensors)))


class Folder(unittest.TestCase):
    def setUp(self):
        kept = tempfile.TemporaryDirectory()
        self.addCleanup(kept.cleanup)
        self.top = Path(kept.name) / "my models"
        fake(self.top / "xl.safetensors", SDXL, {"modelspec.architecture": "stable-diffusion-xl-turbo-v1"})
        fake(self.top / "style.safetensors", LORA)
        fake(self.top / "unet" / "part.safetensors", [(UNET, [640, 2048])])
        (self.top / "old.ckpt").write_bytes(b"x")
        (self.top / "README.md").write_text("---\nlicense: other\nlicense_name: nc-only\n---\n", encoding="utf-8")
        self.cat = identify.catalog.load()
        hardware = mock.patch.object(identify.catalog, "hardware", return_value={"gpu_mb": 2048})
        hardware.start()
        self.addCleanup(hardware.stop)

    def test_scan(self):
        items, notes = identify.scan(self.top)
        self.assertEqual([(i.path.name, i.kind, i.model) for i in items],
                         [("xl.safetensors", "checkpoint", "sdxl"), ("style.safetensors", "lora", "sdxl")])
        text = "\n".join(notes)
        self.assertIn("not needed", text)
        self.assertIn("can run code", text)
        self.assertIn("nc-only", text)

    def test_checkpoint_plan(self):
        items, _ = identify.scan(self.top)
        steps = identify.plan(self.cat, items[0], items)
        self.assertEqual(steps["start"], ["start", "sdxl", "--model-file", str(self.top / "xl.safetensors"),
                                          "--extra=--steps 4 --cfg-scale 1.0"])
        self.assertIn("2048 MB", steps["warning"])
        self.assertEqual(identify.plan(self.cat, items[0], items, cpu=True)["warning"], "")

    def test_lora_uses_the_checkpoint_beside_it(self):
        items, _ = identify.scan(self.top)
        start = identify.plan(self.cat, items[1], items)["start"]
        self.assertIn(str(self.top / "xl.safetensors"), start)
        self.assertEqual(start[start.index("--lora-dir") + 1], str(self.top))

    def test_damaged_file(self):
        (self.top / "cut.safetensors").write_bytes(b"short")
        item = identify.look_at(self.top / "cut.safetensors")
        self.assertIsNone(item.model)
        self.assertIn("damaged", item.what)


if __name__ == "__main__":
    unittest.main()

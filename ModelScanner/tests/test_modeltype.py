import json
import struct
import tempfile
import unittest
from pathlib import Path

import modeltype


def write(path, names, meta=None, shape=(8, 8)):
    header = {n: {"dtype": "F16", "shape": list(shape), "data_offsets": [0, 0]} for n in names}
    if meta:
        header["__metadata__"] = meta
    raw = json.dumps(header).encode()
    path.write_bytes(struct.pack("<Q", len(raw)) + raw)


class ModelType(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)

    def tearDown(self):
        self.dir.cleanup()

    def kind(self, names, meta=None):
        p = self.root / "m.safetensors"
        write(p, names, meta)
        tensors, m = modeltype.read_header(str(p))
        return modeltype.classify(tensors, m)

    def test_ltx2_model_and_lora(self):
        kind, folder, _ = self.kind(["model.diffusion_model.audio_embeddings_connector.a.weight",
                                     "model.diffusion_model.transformer_blocks.0.attn1.to_k.weight"])
        self.assertEqual((kind, folder), ("Diffusion model only, LTX-2", "diffusion_models"))
        kind, folder, _ = self.kind(["diffusion_model.audio_adaln_single.linear.lora_A.weight",
                                     "diffusion_model.audio_adaln_single.linear.lora_B.weight"])
        self.assertEqual((kind, folder), ("LoRA for LTX-2", "loras/ltx2"))

    def test_ltx2_parts(self):
        self.assertEqual(self.kind(["duration_head.mlp_out.weight"])[1], "model_patches")
        up = ["post_upsample_res_blocks.0.conv.weight", "final_conv.weight"]
        kind, folder, _ = self.kind(up, {"config": '{"temporal_upsample": true, "spatial_upsample": false}'})
        self.assertEqual((kind, folder), ("LTX-2 latent upscaler (temporal)", "latent_upscale_models"))
        self.assertIn("spatial)", self.kind(up, {"config": '{"spatial_upsample": true}'})[0])
        self.assertEqual(self.kind(["audio_vae.decoder.conv_in.weight", "vocoder.mel_stft.x"])[1], "vae")
        self.assertEqual(self.kind(["decoder.conv_in.conv.weight"], {"config": '{"vae": {"_class_name": "CausalVideoAutoencoder"}}'})[0],
                         "VAE, LTX-2 video")

    def test_moss_image(self):
        kind, folder, _ = self.kind(["layers.0.proj.ffn_up_gate.weight", "layers.0.k_norm.weight"])
        self.assertEqual((kind, folder), ("Diffusion model only, MOSS-Image", "diffusion_models"))
        self.assertEqual(self.kind(["final_linear_video.weight"])[0], "Diffusion model only, MOSS-Image")
        kind, folder, _ = self.kind(["transformer.layers.0.proj.ffn_down.lora_A.weight",
                                     "transformer.layers.0.proj.ffn_down.lora_B.weight"])
        self.assertEqual((kind, folder), ("LoRA for MOSS-Image", "loras/moss-image"))

    def test_metadata_hint_reads_base_model(self):
        self.assertIn("MOSS", modeltype.metadata_hint({"base_model": "OpenMOSS-Team/MOSS-Image-SFT"}))

    def test_existing_families_unchanged(self):
        self.assertEqual(self.kind(["double_blocks.0.img_attn.qkv.weight"])[0], "Diffusion model only, FLUX.1")
        self.assertEqual(self.kind(["blocks.0.self_attn.q.weight", "blocks.0.cross_attn.q.weight"])[0],
                         "Diffusion model only, Wan (video)")


if __name__ == "__main__":
    unittest.main()

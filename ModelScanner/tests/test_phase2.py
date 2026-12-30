import json
import struct
import tempfile
import unittest
from pathlib import Path

from lorainspect import weight_analysis as wa
from lorainspect.safetensors_reader import read_header

try:
    import numpy as np
except ImportError:
    np = None


class Naming(unittest.TestCase):
    def test_classification(self):
        cases = {
            "lora_unet_down_blocks_1_attentions_0_transformer_blocks_0_attn2_to_k":
                ("unet", "cross-attention", "down 1"),
            "lora_unet_down_blocks_1_attentions_0_proj_in":
                ("unet", "attention projection", "down 1"),
            "lora_unet_mid_block_resnets_0_conv1":
                ("unet", "convolution/resnet", "mid"),
            "lora_te_text_model_encoder_layers_3_self_attn_q_proj":
                ("te1", "self-attention", "layer 03"),
            "lora_te2_text_model_encoder_layers_3_mlp_fc1":
                ("te2", "feed-forward", "layer 03"),
            "diffusion_model.blocks.2.cross_attn.k":
                ("diffusion", "cross-attention", "block 02"),
            "lora_unet_mid_block_attentions_0_transformer_blocks_0_attn1_to_q":
                ("unet", "self-attention", "mid"),
        }
        for name, expected in cases.items():
            self.assertEqual((wa.component_of(name), wa.kind_of(name),
                              wa.block_of(name)), expected, name)


@unittest.skipIf(np is None, "NumPy not installed")
class Statistics(unittest.TestCase):
    def test_matches_dense_product(self):
        rng = np.random.default_rng(0)
        up, down = rng.standard_normal((7, 3)), rng.standard_normal((3, 5))
        data = [("m.lora_up.weight", up.astype("<f4"), "F32"),
                ("m.lora_down.weight", down.astype("<f4"), "F32"),
                ("m.alpha", np.array(1.5, "<f4"), "F32")]
        header, blob = {}, b""
        for name, array, dtype in data:
            raw = array.tobytes()
            header[name] = {"dtype": dtype, "shape": list(array.shape),
                            "data_offsets": [len(blob), len(blob) + len(raw)]}
            blob += raw
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "t.safetensors")
            text = json.dumps(header).encode()
            path.write_bytes(struct.pack("<Q", len(text)) + text + blob)
            _, tensors, offset = read_header(path)
            module = wa.analyze(path, tensors, offset, stats=True)["modules"][0]
        delta = data[0][1].astype(float) @ data[1][1].astype(float) * 0.5
        s = np.linalg.svd(delta, compute_uv=False)
        self.assertAlmostEqual(module["norm"], np.linalg.norm(delta), 5)
        self.assertAlmostEqual(module["effective_rank"],
                               (s ** 2).sum() ** 2 / (s ** 4).sum(), 5)


if __name__ == "__main__":
    unittest.main()

import unittest

from lorainspect import sweep

try:
    import numpy as np
except ImportError:
    np = None


def tiny_encoder():
    rng = np.random.default_rng(0)

    def r(*shape):
        return (rng.standard_normal(shape) * 0.1).astype("float32")

    w = {"embeddings.token_embedding.weight": r(20, 128),
         "embeddings.position_embedding.weight": r(8, 128)}
    names = [("final_layer_norm", (128,))]
    for i in range(2):
        p = f"encoder.layers.{i}."
        names += [(p + "layer_norm1", (128,)), (p + "layer_norm2", (128,)),
                  (p + "mlp.fc1", (256, 128)), (p + "mlp.fc2", (128, 256))]
        names += [(p + f"self_attn.{n}_proj", (128, 128))
                  for n in ("q", "k", "v", "out")]
    for name, shape in names:
        w[name + ".weight"] = r(*shape)
        w[name + ".bias"] = r(shape[0])
    return w


@unittest.skipIf(np is None, "NumPy not installed")
class Encoder(unittest.TestCase):
    def test_batching_and_padding_do_not_change_output(self):
        w = tiny_encoder()
        a, b = [1, 2, 3], [1, 4, 5]
        both = sweep.encode(w, np.array([a, b]))
        padded = sweep.encode(w, np.array([a + [7, 7]]))
        for other in (sweep.encode(w, np.array([a]))[0], padded[0, :3]):
            np.testing.assert_allclose(both[0], other, atol=1e-5)

    def test_unchanged_weights_score_zero(self):
        w = tiny_encoder()
        phrases = [("a", [1]), ("b c", [2, 3])]
        plain = {i: sweep.encode(w, np.array([[sweep.START % 20, *p[1]]]))[0, 1:]
                 for i, p in enumerate(phrases)}
        start, sweep.START = sweep.START, sweep.START % 20
        try:
            self.assertEqual(max(sweep.score(plain, w, phrases, 2)) < 1e-5, True)
        finally:
            sweep.START = start


if __name__ == "__main__":
    unittest.main()

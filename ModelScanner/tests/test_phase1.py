import json
import struct
import tempfile
import unittest
from pathlib import Path

from lorainspect import metadata, triggers
from lorainspect.inspector import inspect_file
from lorainspect.safetensors_reader import read_header, read_rows
from lorainspect.tokenizer_analysis import split_words


def write(path, header, data=b""):
    raw = json.dumps(header).encode()
    path.write_bytes(struct.pack("<Q", len(raw)) + raw + data)


class Phase1(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)

    def tearDown(self):
        self.dir.cleanup()

    def test_trigger_fields(self):
        found = triggers.documented_in_metadata({
            "modelspec.trigger_phrase": "a, b",
            "ss_activation_text": '["x","y"]',
            "keyword_dropout_rate": "0.5", "trigger": "None"})
        self.assertEqual([f["phrase"] for f in found], ["a", "b", "x", "y"])

    def test_tags_are_merged(self):
        meta = {"ss_tag_frequency": '{"d1":{" cat":3},"d2":{"cat":2}}'}
        self.assertEqual(metadata.parse_tag_frequency(meta), {"cat": 5})

    def test_fullwidth_commas(self):
        meta = {"ss_tag_frequency": {"d": {"nature": 3,
                                           "nature\uff0cno humans": 2}}}
        self.assertEqual(metadata.parse_tag_frequency(meta),
                         {"nature": 5, "no humans": 2})
        self.assertEqual(triggers.split_phrases("a\uff0cb\u3001c"),
                         ["a", "b", "c"])

    def test_candidate_from_dataset_folder(self):
        meta = {"ss_tag_frequency": '{"20_zyx person":{"zyx":4,"hat":4}}',
                "ss_dataset_dirs": '{"20_zyx person":{"img_count":4}}'}
        found = triggers.candidates_from_datasets(meta)
        self.assertEqual([c["phrase"] for c in found], ["zyx"])
        self.assertEqual(triggers.candidates_from_datasets(meta, ["ZYX"]), [])

    def test_sidecar_and_classification(self):
        model = self.root / "m.safetensors"
        entry = {"dtype": "F32", "shape": [1, 768], "data_offsets": [0, 0]}
        write(model, {
            "lora_unet_x_attn2_to_k.lora_down.weight": entry})
        (self.root / "m.civitai.info").write_text('{"trainedWords":["zyx"]}')
        result = inspect_file(model)
        self.assertEqual((result["kind"], result["family"]), ("lora", "SD1.x"))
        self.assertEqual(result["triggers"][0]["phrase"], "zyx")

    def test_text_sidecar(self):
        model = self.root / "m.safetensors"
        (self.root / "m.txt").write_text("zyx, zyx person\nzyx")
        found, notes = triggers.documented_in_sidecars(model)
        self.assertEqual([f["phrase"] for f in found], ["zyx", "zyx person"])
        (self.root / "m.txt").write_text("This is a long note. " * 10)
        found, notes = triggers.documented_in_sidecars(model)
        self.assertEqual((found, len(notes)), ([], 1))

    def test_ss_datasets_fallback(self):
        meta = {"ss_datasets": json.dumps([{
            "tag_frequency": {"20_zyx person": {"zyx": 4}},
            "subsets": [{"image_dir": "/a/20_zyx person", "img_count": 4}]}])}
        self.assertEqual(metadata.parse_tag_frequency(meta), {"zyx": 4})
        found = triggers.candidates_from_datasets(meta)
        self.assertIn("across 4 images", found[0]["evidence"][1])

    def test_bad_files(self):
        path = self.root / "bad.safetensors"
        for content in (b"", b"123", struct.pack("<Q", 99) + b"{}"):
            path.write_bytes(content)
            self.assertEqual(inspect_file(path)["status"], "ERROR")

    def test_row_reading(self):
        path = self.root / "t.safetensors"
        for dtype, data in (("BF16", b"\x80\x3f\x00\xc0"),
                            ("F16", struct.pack("<2e", 1, -2)),
                            ("F32", struct.pack("<2f", 1, -2))):
            write(path, {"w": {"dtype": dtype, "shape": [2, 1],
                               "data_offsets": [0, len(data)]}}, data)
            _, tensors, offset = read_header(path)
            rows = read_rows(path, tensors["w"], offset, [0, 1])
            self.assertEqual([rows[0][0], rows[1][0]], [1.0, -2.0], dtype)

    def test_word_splitting(self):
        self.assertEqual(split_words("Silver_Fox  v22's"),
                         ["silver", "_", "fox", "v", "2", "2", "'s"])


if __name__ == "__main__":
    unittest.main()

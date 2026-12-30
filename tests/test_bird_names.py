import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location(
    "bird_names", Path(__file__).resolve().parents[1] / "custom_components" / "kiwibit" / "bird_names.py"
)
names = importlib.util.module_from_spec(spec)
spec.loader.exec_module(names)


class BirdNamesTests(unittest.TestCase):
    def test_known_live_labels(self):
        for raw, common in (("Erithacus rubecula", "Robin"),
                            ("Turdus merula", "Blackbird"),
                            ("Corvus corax", "Raven")):
            with self.subTest(raw=raw):
                self.assertEqual(names.common_bird_name(raw), common)

    def test_normalization_and_aliases(self):
        self.assertEqual(names.common_bird_name("  PARUS_MAJOR  "), "Great Tit")
        self.assertEqual(names.common_bird_name("Cyanistes   caeruleus"), "Blue Tit")
        self.assertEqual(names.common_bird_name("Parus-caeruleus"), "Blue Tit")

    def test_no_guessed_identification(self):
        for raw, expected in (("Robin", "Robin"), ("Unknown species", "Unknown species"),
                              (None, None), (" ", None), (8, None)):
            self.assertEqual(names.common_bird_name(raw), expected)

    def test_all_mapped_names(self):
        for raw, common in names.BIRD_NAMES.items():
            self.assertEqual(names.common_bird_name(raw.upper()), common)

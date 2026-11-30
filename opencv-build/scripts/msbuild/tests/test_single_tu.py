import importlib.util
from pathlib import Path
import unittest


path = Path(__file__).resolve().parents[3] / "single-tu" / "measure.py"
spec = importlib.util.spec_from_file_location("single_tu", path)
study = importlib.util.module_from_spec(spec)
spec.loader.exec_module(study)


class SingleFileTests(unittest.TestCase):
    def test_only_a_source_change_can_be_screened(self):
        a = {"opencv-commit": "a" * 40, "ci-gha-repo": "fixture/ci", "ci-gha-commit": "c" * 40}
        b = dict(a, **{"opencv-commit": "b" * 40})
        profile = {"single_translation_unit": "modules/core/src/example.cpp"}
        self.assertEqual(study.selection(profile, [a, b]), (profile["single_translation_unit"], "a" * 40, "b" * 40))
        with self.assertRaisesRegex(ValueError, "different pinned OpenCV"):
            study.selection(profile, [a, a])
        with self.assertRaisesRegex(ValueError, "same pinned CI builder"):
            study.selection(profile, [a, dict(b, **{"ci-gha-commit": "d" * 40})])
        with self.assertRaisesRegex(ValueError, "single_translation_unit"):
            study.selection({"single_translation_unit": "modules/core/src/../example.cpp"}, [a, b])

    def test_order_and_control_noise_can_each_rule_out_a_saving(self):
        for ab, ba, aa, expected in ((.1, .09, .01, True), (.1, -.02, .01, False), (.01, .02, .1, False)):
            with self.subTest(ab=ab, ba=ba, aa=aa):
                rows = [{"pair": i, "order": order, "arm": arm, "wall_s":
                         (1 + slot * aa if order == "AA" else 1 - (ab if order == "AB" else ba) * (arm == "B"))}
                        for i, order in enumerate(study.SCHEDULE, 1) for slot, arm in enumerate(order)]
                self.assertEqual(study.analyze(rows)["passes_screen"], expected)


if __name__ == "__main__":
    unittest.main()

import struct
import unittest

from analyze_phases import read_clocks, summarize
from verify_objects import fingerprint


class NativeClocks(unittest.TestCase):
    def test_full_paths_under_parenthesized_toolset_and_phase_gap(self):
        def row(phase, start, end, folder):
            return rf"time(C:\VS (x86)\{phase}.dll)={(end-start)/1000:.5f}s < {start} - {end} > BB [C:\src\{folder}\utils.cpp]"
        rows = [row("c2", 140, 180, "a"), row("c1xx", 100, 110, "a"),
                row("c2", 150, 160, "b"), row("c1xx", 110, 125, "b")]
        select = ["a/utils.cpp","b/utils.cpp"]
        clocks = read_clocks("\n".join(rows), select, 1000)
        s = summarize(clocks, 1000)
        self.assertEqual((s["peak_simultaneous_source_phases"], s["at_least_two_active_ms"]), (2, 10))
        self.assertEqual(s["overlapping_pairs"], [{"sources":select, "overlap_ms":10, "same_stem":True}])
        with self.assertRaisesRegex(ValueError, "exactly one"):
            read_clocks("\n".join(rows[:-1]),select,1000)
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            read_clocks("\n".join(rows),select+["utils.cpp"],1000)

    def test_normalizes_timestamp_but_not_payload_or_wrong_machine(self):
        a = struct.pack("<HHI",0x8664,1,1) + bytes(20)
        b = a[:4] + struct.pack("<I",2) + a[8:]
        self.assertEqual(fingerprint(a,"x64"),fingerprint(b,"x64"))
        self.assertNotEqual(fingerprint(a,"x64"),fingerprint(b[:-1]+b"x","x64"))
        with self.assertRaisesRegex(ValueError, "machine"):
            fingerprint(a,"ARM64")


if __name__ == "__main__":
    unittest.main()

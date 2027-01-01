"""Unit tests for the pure dictation text-merge helper.

Covers the whole-word overlap merging used to glue independently-transcribed
streaming chunks without duplicating boundary words, while preserving
coincidental single-letter matches and punctuation-delimited repeats.
"""

import unittest

from src.ai_asr_ui.textutils.dictation_merge import merge_shared_overlap


class TestMergeSharedOverlap(unittest.TestCase):
    def test_no_overlap_joins_with_single_space(self):
        self.assertEqual(merge_shared_overlap("hola", "mundo"), "hola mundo")

    def test_whole_word_overlap_at_boundary_is_merged(self):
        # The last word of chunk A reappears as the first word of chunk B.
        self.assertEqual(merge_shared_overlap("hola mundo", "mundo hoy"), "hola mundo hoy")
        self.assertEqual(merge_shared_overlap("quiero decir", "decir hola"), "quiero decir hola")
        self.assertEqual(merge_shared_overlap("el gato", "gato corre"), "el gato corre")

    def test_multi_word_overlap_is_merged(self):
        self.assertEqual(
            merge_shared_overlap("una prueba larga", "larga de prueba"),
            "una prueba larga de prueba",
        )

    def test_identical_chunk_is_deduplicated(self):
        self.assertEqual(merge_shared_overlap("hola", "hola"), "hola")
        self.assertEqual(merge_shared_overlap("una prueba", "prueba"), "una prueba")

    def test_single_letter_coincidence_is_preserved(self):
        # "...me parece" + "excelente" share an "e" but must NOT be glued.
        self.assertEqual(merge_shared_overlap("me parece", "excelente"), "me parece excelente")

    def test_punctuation_delimited_repeat_is_preserved(self):
        # A comma-terminated "no," is not a whole-word overlap with the next
        # chunk, so deliberate repetition survives.
        self.assertEqual(merge_shared_overlap("no, no", "si"), "no, no si")

    def test_empty_inputs(self):
        self.assertEqual(merge_shared_overlap("", "hola"), "hola")
        self.assertEqual(merge_shared_overlap("hola", ""), "hola")
        self.assertEqual(merge_shared_overlap("", ""), "")

    def test_partial_word_overlap_is_not_merged(self):
        # Overlap that is not a whole word (mid-word) must not be merged.
        self.assertEqual(merge_shared_overlap("estoy bien", "en verdad"), "estoy bien en verdad")


if __name__ == "__main__":
    unittest.main()

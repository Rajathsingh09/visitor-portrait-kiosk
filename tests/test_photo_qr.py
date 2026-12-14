"""Constrained QR bits and fixed-pen geometry; no network or hardware."""
import unittest

import cv2
import numpy as np

from experiments.generators.photo_qr import (DEMO_TEXT,qr_structure,photo_qr_bitmap,filled_cell_strokes,decode_art)


class PhotoQRTests(unittest.TestCase):
    def photo(self):
        gray=np.tile(np.linspace(20,240,80,dtype=np.uint8),(100,1))
        return cv2.cvtColor(gray,cv2.COLOR_GRAY2BGR)

    def test_photo_changes_free_pixels_while_function_and_data_centres_stay_exact(self):
        black,metadata=photo_qr_bitmap(self.photo())
        modules,functions=qr_structure()
        self.assertEqual(black.shape,(147,147))
        self.assertFalse(black[:12].any());self.assertFalse(black[-12:].any())
        self.assertFalse(black[:,:12].any());self.assertFalse(black[:,-12:].any())
        np.testing.assert_array_equal(black[13:-12:3,13:-12:3],modules)
        mask=np.repeat(np.repeat(functions,3,0),3,1)
        expected=np.repeat(np.repeat(modules,3,0),3,1)
        np.testing.assert_array_equal(black[12:-12,12:-12][mask],expected[mask])
        other,_=photo_qr_bitmap(np.full_like(self.photo(),255))
        self.assertFalse(np.array_equal(black,other))
        self.assertEqual(metadata['api_cost_usd'],0)

    def test_filled_pen_cells_preserve_page_fit_and_quiet_zone(self):
        from backend.svg.preparation import layout_options
        black,_=photo_qr_bitmap(self.photo())
        options=layout_options({'paper':'A5','orientation':'portrait','coverage':.7})
        paths,metadata=filled_cell_strokes(black,options)
        points=np.concatenate(paths)
        self.assertEqual(metadata['qr_footprint_mm'],92.4)
        self.assertGreaterEqual(metadata['quiet_zone_mm'],7.54)
        self.assertTrue((points>=[27.8,58.8]).all())
        self.assertTrue((points<=[120.2,151.2]).all())
        with self.assertRaises(ValueError):
            filled_cell_strokes(black,layout_options({'coverage':.1}))

    def test_decoder_is_checked_independently_of_the_art_algorithm(self):
        modules,_=qr_structure()
        self.assertTrue(decode_art(np.pad(modules,4),DEMO_TEXT))
        self.assertFalse(decode_art(np.full((200,200),255,np.uint8),DEMO_TEXT))

    def test_invalid_payload_and_photo_are_rejected(self):
        for text in ('','x'*49,None):
            with self.assertRaises(ValueError):qr_structure(text)
        with self.assertRaises(ValueError):photo_qr_bitmap(None)


if __name__=='__main__':unittest.main()

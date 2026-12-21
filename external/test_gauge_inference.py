"""Run with python -m unittest test_gauge_inference from external/."""
import unittest
from unittest.mock import Mock

import numpy as np

from gauge_inference import predict


class PredictionTests(unittest.TestCase):
    def setUp(self):
        self.frame = np.zeros((101, 320, 3), dtype=np.uint8)
        self.session = Mock()

    def rows(self, *rows):
        self.session.run.return_value = [np.array(rows, dtype=np.float32).T[None]]

    def test_top_box_removes_padding_and_clips(self):
        self.rows([320, 112, 100, 100, .7], [320, 112, 650, 202, .9])
        box = predict(self.session, self.frame, .5)
        np.testing.assert_array_equal(box, [[0, 0], [320, 101]])
        self.assertEqual(self.session.run.call_args.args[1]["images"].shape, (1, 3, 224, 640))

    def test_weak_detection(self):
        self.rows([320, 112, 100, 100, .49])
        self.assertIsNone(predict(self.session, self.frame, .5))

    def test_landmarks_keep_order(self):
        self.rows([320, 112, 600, 200, .9, 320, 111, .9, 600, 191, .9,
                   40, 191, .9, 320, 31, .8])
        np.testing.assert_array_equal(predict(self.session, self.frame, .25),
                                      [[160, 50], [300, 90], [20, 90], [160, 10]])

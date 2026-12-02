# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"""The plane the viewer computes against PyOPIA's own Kernel and forward_transform (see SYNC.md, Reconstruction conventions)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

import numpy as np  # noqa: E402

from canary_explorer.web.reconstruct import Plan  # noqa: E402

try:
    from pyopia.instrument import holo
except ImportError:
    holo = None


@unittest.skipIf(holo is None, "PyOPIA is not installed (pip install .[test])")
class AgainstPyopia(unittest.TestCase):
    PIXEL_UM, WAVELENGTH_NM, N, OFFSET_MM = 3.0, 660.0, 1.33, 12.5

    def setUp(self):
        rng = np.random.default_rng(7)
        self.frame = rng.integers(40, 220, size=(96, 128)).astype(np.uint8)

    def pyopia_plane(self, z):
        im = self.frame.astype(np.float64)
        im /= im.mean()
        spectrum = holo.forward_transform(im, forward_filter_option=2)
        kern = holo.create_kernel(im.shape, self.PIXEL_UM, self.WAVELENGTH_NM, self.N, self.OFFSET_MM, z, z, 0.5)
        stack = np.empty((len(kern),) + im.shape)         # the first plane is at depth z
        holo.inverse_transform(spectrum, kern, stack)
        return stack[0]

    def test_a_plane_agrees_with_the_kernel(self):
        plan = Plan(self.frame, self.PIXEL_UM, self.WAVELENGTH_NM, self.N, self.OFFSET_MM, fft_workers=1)
        for z in (0.0, 7.5, 33.3):
            ref, mine = self.pyopia_plane(z), plan.plane(z)
            scale = ref.max()
            self.assertLess(np.abs(mine - ref).max() / scale, 1e-4, "z = {}".format(z))


if __name__ == "__main__":
    unittest.main()

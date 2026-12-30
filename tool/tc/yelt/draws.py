"""Source of the random draws of a YELT run.

Every draw of the YELT goes through a source with two methods, so that a test can give the draws itself (for
instance the uniforms R drew) and check the rest of the computation exactly:

    uniform(size, low=0, high=1)   uniforms on [low, high): low + (high - low) * u, as R runif(size, low, high)
    normal(size)                   standard normals, size an int or a tuple (rows, columns)

R's generator (Mersenne-Twister with R's seeding and inversion) is not reproduced (migration plan, section 4): the
YELT of the tool equals R's in law, not draw by draw. Default: numpy's PCG64 with the seed 0 (R: set.seed(0)).
"""

import numpy as np

DEFAULT_SEED = 0


class NumpyDraws:
    """Draws of numpy's generator PCG64 from a seed: the same seed gives the same YELT."""

    def __init__(self, seed=DEFAULT_SEED):
        self.seed = seed
        self.generator = np.random.Generator(np.random.PCG64(seed))

    def uniform(self, size, low=0.0, high=1.0):
        return low + (high - low) * self.generator.random(size)

    def normal(self, size):
        return self.generator.standard_normal(size)


class GivenDraws:
    """Draws given in advance (tests): uniforms and normals are taken in order from the two arrays. A table of
    normals is filled column by column, as R's matrix(rnorm(rows * columns), rows, columns)."""

    def __init__(self, uniforms=(), normals=()):
        self.uniforms = np.asarray(uniforms, dtype=float).ravel()
        self.normals = np.asarray(normals, dtype=float).ravel()
        self.used_uniforms = self.used_normals = 0

    def _take(self, values, used, count, what):
        if used + count > values.size:
            raise ValueError(f"{what}: {count} more draws asked, {values.size - used} left")
        return values[used:used + count]

    def uniform(self, size, low=0.0, high=1.0):
        count = int(np.prod(size))
        u = self._take(self.uniforms, self.used_uniforms, count, "uniforms").reshape(size)
        self.used_uniforms += count
        return low + (high - low) * u

    def normal(self, size):
        count = int(np.prod(size))
        z = self._take(self.normals, self.used_normals, count, "normals").reshape(size, order="F")
        self.used_normals += count
        return z

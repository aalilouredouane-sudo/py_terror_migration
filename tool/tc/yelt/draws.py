"""Source of the random draws of a YELT run.

Every draw of the YELT goes through a source with two methods, so that a test can give the draws itself (for
instance the uniforms R drew) and check the rest of the computation exactly:

    uniform(size, low=0, high=1)   uniforms on [low, high): low + (high - low) * u, as R runif(size, low, high),
                                   kept below high (numpy's u reaches 1 - 2^-53: above a low of 0.7 the result
                                   can round to 1, where q_sev gives NaN; R's u stays below 1 - 2^-32)
    normal(size)                   standard normals, size an int or a tuple (rows, columns)
    stream(key)                    the source of a part of the YELT, started again at each call, as R calls
                                   set.seed before it: ("frequency",) for the numbers of events (R set.seed(0)),
                                   ("zones", n) for the areas and charges of the n-th country (R
                                   set.seed(seed_country)), ("supplementation", k) for the supplemented
                                   losses of the k-th RunID (R set.seed(0) before the supplementation, one
                                   stream for every RunID). A source of given draws returns itself: the draws
                                   are taken in the order R made them.

R's generator (Mersenne-Twister with R's seeding and inversion) is not reproduced (migration plan, section 4): the
YELT of the tool equals R's in law, not draw by draw. Default: numpy's PCG64 with the seed 0 (R: set.seed(0)).
"""

import numpy as np

DEFAULT_SEED = 0
_STREAMS = {"frequency": 0, "zones": 1, "supplementation": 2}


def _below(values, low, high):
    """low + (high - low) * u, kept below high when high > low."""
    values = low + (high - low) * values
    if high > low:
        values = np.minimum(values, np.nextafter(high, low))
    return values


class NumpyDraws:
    """Draws of numpy's generator PCG64 from a seed: the same seed gives the same YELT."""

    def __init__(self, seed=DEFAULT_SEED):
        self.seed = seed
        self.generator = np.random.Generator(np.random.PCG64(seed))

    def uniform(self, size, low=0.0, high=1.0):
        return _below(self.generator.random(size), low, high)

    def normal(self, size):
        return self.generator.standard_normal(size)

    def stream(self, key):
        """A new source for a part of the YELT, the same at each call with the same key."""
        name, *numbers = key
        source = NumpyDraws(self.seed)
        source.generator = np.random.Generator(np.random.PCG64(
            np.random.SeedSequence([self.seed, _STREAMS[name], *[int(number) for number in numbers]])))
        return source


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
        return _below(u, low, high)

    def normal(self, size):
        count = int(np.prod(size))
        z = self._take(self.normals, self.used_normals, count, "normals").reshape(size, order="F")
        self.used_normals += count
        return z

    def stream(self, key):
        return self

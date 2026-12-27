"""Optional cost of cryptography in *simulated* time.

By default the simulator charges nothing for encrypting or decrypting: a bundle is
available the instant it is created and readable the instant it arrives, although the
real work takes real time (milliseconds for the fast stand-in, a lot more for pairing
based CP-ABE, and far more again on a spacecraft processor).

With ``crypto_slowdown > 0`` the engine charges a fixed, deterministic time:

* encrypting delays the moment a new bundle can be forwarded,
* decrypting delays the moment a delivered (or read, for group bundles) bundle counts
  as received, so it shows up in the latency.

The reference times below are medians measured with this library on one laptop
(pure-Python ``py_ecc`` for the real backends, one 38-byte message, a two-attribute
policy). They are a starting point, not a benchmark: ``crypto_slowdown`` scales them
to the device you want to model (a flight computer can easily be 10-100x slower).
Fixed values, rather than the measured wall-clock time of each run, keep simulations
reproducible.
"""

from __future__ import annotations

from dataclasses import dataclass

# backend -> (encrypt_ms, decrypt_ms): CP-ABE + RSA-AES + signature, and the reverse.
REFERENCE_MS: dict[str, tuple[float, float]] = {
    "simulated": (0.4, 0.4),
    "bsw07": (85.0, 380.0),
    "bsw07-bn254": (55.0, 575.0),
}


@dataclass(frozen=True)
class CryptoCost:
    """Simulated-time cost of one encryption or decryption."""

    backend: str
    slowdown: float

    @property
    def enabled(self) -> bool:
        return self.slowdown > 0

    def encrypt_s(self) -> float:
        """Seconds a bundle is unavailable while its source encrypts it."""
        return self.slowdown * REFERENCE_MS.get(self.backend, REFERENCE_MS["simulated"])[0] / 1000

    def decrypt_s(self) -> float:
        """Seconds a receiver spends decrypting a bundle."""
        return self.slowdown * REFERENCE_MS.get(self.backend, REFERENCE_MS["simulated"])[1] / 1000

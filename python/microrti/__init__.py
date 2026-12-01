"""MicroRTI for Python: a federate client for HLA 4 (IEEE Std 1516.1-2025).

The package wraps the MicroRTI Rust client. `RtiAmbassador` offers every federate-initiated service of
clauses 4 to 10 as a blocking method; `FederateAmbassador` is the class to subclass to receive the
RTI-initiated services. An ambassador talks to any HLA 4 RTI over the Federate Protocol (12.13), or to an
RTI inside the process (`EmbeddedRti`).

    >>> import microrti
    >>> rti = microrti.EmbeddedRti().ambassador()
    >>> _ = rti.connect(microrti.FederateAmbassador(), microrti.CallbackModel.EVOKED)
    >>> rti.is_connected()
    True
    >>> rti.disconnect()
"""

import atexit as _atexit

from . import _enums, _native, _types
from . import callbacks as callbacks
from . import encoding as encoding
from ._enums import *  # noqa: F403
from ._federate import FederateAmbassador
from ._native import *  # noqa: F403
from ._types import *  # noqa: F403
from .callbacks import Callback

HLA_VERSION: str = _native.RtiAmbassador().hla_version()
"""The HLA version this API implements."""

__all__ = ["HLA_VERSION", "Callback", "FederateAmbassador", "callbacks", "encoding"]
__all__ += _enums.__all__
__all__ += _native.__all__
__all__ += _types.__all__

# A delivery thread must not enter an interpreter that is shutting down.
_atexit.register(_native._shutdown)

"""Keeps what you say on this PC.

Nova talks to its AI models over the network, but only inside your own PC (127.0.0.1). If Windows is set to
use a proxy (some VPNs, schools and companies do that), Python sends even those questions through it.

ONNX Runtime, the library that runs the wake word and the voice, can report usage to Microsoft unless you turn
that off. (Not what you say: things like its version and the kind of model.)
"""
import os

os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")      # newer versions only look at this, and only when they start


def no_reports():
    """Turn it off in the version for Windows of today too. Call this after ONNX Runtime is loaded."""
    import onnxruntime
    onnxruntime.disable_telemetry_events()


# Give this to every request to an AI model: requests.post(..., proxies=offline.DIRECT)
DIRECT = {"http": "", "https": ""}

"""Keeps what you say on this PC.

Nova talks to its AI models over the network, but only inside your own PC (127.0.0.1). If Windows is set to
use a proxy (some VPNs, schools and companies do that), Python sends even those questions through it.
"""
# Give this to every request to an AI model: requests.post(..., proxies=offline.DIRECT)
DIRECT = {"http": "", "https": ""}

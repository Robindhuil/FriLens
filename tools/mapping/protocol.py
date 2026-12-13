"""Wire format between FriLens (MonitorLink) and frilens_monitor.py.

Every message is one line of compact UTF-8 JSON ended by "\\n". A message that carries
binary data gives its length in "n"; exactly that many bytes follow the newline.
Binary numbers are little-endian.

  {"t":"pose","time":12.3,"p":[x,y,z],"q":[x,y,z,w],"tr":"Tracking","why":"None","ang":4.2}
  {"t":"snap","time":12.3,"p":[x,y,z],"q":[x,y,z,w]}
  {"t":"img","time":12.3,"n":<bytes>}       followed by a JPEG
  {"t":"points","time":12.3,"n":<bytes>}    followed by float32 x, y, z, repeated
  {"t":"stat","time":12.3,"log":"frilens-…","bat":0.64,"chg":true,"temp":33.5,"therm":0,
   "free":5210000000,"fps":29.8,"map":{"on":true,"n":2,"saved":184,"failed":0,"queue":1}}
                                            once a second; fields the phone cannot tell are left out

time is seconds since the session log started, the same clock as time_s in the CSV.
p and q are Unity world space as the phone has it: left-handed, Y up. tr is ARCore's
tracking state, why its NotTrackingReason, ang the camera's angular speed in °/s.
A receiver ignores message types it does not know.
"""
import json

PORT = 47800
MAX_LINE = 64 * 1024
MAX_BLOB = 16 * 1024 * 1024


def encode(header, blob=b""):
    header = dict(header)
    if blob:
        header["n"] = len(blob)
    return json.dumps(header, separators=(",", ":")).encode("utf-8") + b"\n" + blob


class Reader:
    """Splits a byte stream into (header, blob) pairs, however TCP chops it."""

    def __init__(self):
        self._buffer = bytearray()

    def feed(self, data):
        self._buffer += data
        out = []
        while True:
            newline = self._buffer.find(b"\n")
            if newline < 0:
                if len(self._buffer) > MAX_LINE:
                    raise ValueError("hlavička bez konca riadku je pridlhá, prúd je rozbitý")
                return out
            header = json.loads(self._buffer[:newline])
            size = int(header.get("n", 0))
            if size < 0 or size > MAX_BLOB:
                raise ValueError(f"nezmyselná dĺžka dát: {size}")
            end = newline + 1 + size
            if len(self._buffer) < end:
                return out
            blob = bytes(self._buffer[newline + 1:end])
            del self._buffer[:end]
            out.append((header, blob))

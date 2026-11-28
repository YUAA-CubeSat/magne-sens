"""Strict, versioned telemetry and physical-unit conversion."""
import math
import re
from dataclasses import dataclass, asdict

PATTERN = re.compile(r'mag=(-?\d{1,5}),(-?\d{1,5}),(-?\d{1,5}) seq=(\d{1,10}) ms=(\d{1,20}) fs=(4|8|12|16) status=(\d{1,3})')
SENSITIVITY = {4: 6842, 8: 3421, 12: 2281, 16: 1711}

@dataclass(frozen=True)
class Sample:
    raw: tuple
    seq: int
    device_ms: int
    full_scale: int
    status: int

    def as_dict(self):
        result = asdict(self)
        field = [v * 100 / SENSITIVITY[self.full_scale] for v in self.raw]
        result.update(field_ut=field, magnitude_ut=math.hypot(*field),
                      saturated=any(v in (-32768, 32767) for v in self.raw),
                      overrun=bool(self.status & 0x80))
        return result

def parse_line(line):
    match = PATTERN.fullmatch(line.strip())
    if not match:
        return None
    x,y,z,seq,ms,fs,status = map(int, match.groups())
    if not all(-32768 <= v <= 32767 for v in (x,y,z)) or seq > 0xffffffff or ms > 0xffffffffffffffff or status > 255 or not status & 8:
        return None
    return Sample((x,y,z),seq,ms,fs,status)

class LineDecoder:
    def __init__(self, limit=512):
        self.limit = limit
        self.pending = bytearray()
        self.discarding = False

    def feed(self, chunk):
        lines = []
        for byte in chunk:
            if byte == 10:
                if not self.discarding:
                    lines.append(self.pending.decode('ascii', errors='replace').strip())
                self.pending.clear()
                self.discarding = False
            elif not self.discarding:
                self.pending.append(byte)
                if len(self.pending) > self.limit:
                    self.pending.clear()
                    self.discarding = True
        return lines

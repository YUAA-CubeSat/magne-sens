"""Thread-safe acquisition state. Serial errors never become zero measurements."""
from collections import deque
import csv
import math
import os
import threading
import time
from .protocol import LineDecoder, parse_line
from .serial_io import SerialInput, discover_ports

class Monitor:
    def __init__(self, args):
        self.args = args
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.start = time.monotonic()
        self.state = 'Starting'
        self.port = ''
        self.latest = None
        self.last_at = None
        self.valid = False
        self.error = ''
        self.samples = self.errors = 0
        self.history = deque(maxlen=2400)
        self.lines = deque(maxlen=30)
        self.log = open(args.csv, 'x', newline='') if args.csv else None
        self.writer = csv.writer(self.log) if self.log else None
        if self.writer:
            self.writer.writerow(['elapsed_s','seq','device_ms','raw_x','raw_y','raw_z','x_uT','y_uT','z_uT','magnitude_uT','full_scale_gauss','status'])

    def consume(self, line):
        with self.lock:
            self.lines.append(line)
            now = time.monotonic()
            if line.startswith('MAG error:'):
                self.error = line
                self.errors += 1
                self.valid = False
                self.history.append([now-self.start, None,None,None])
                return
            sample = parse_line(line)
            if sample is None:
                return
            value = sample.as_dict()
            self.latest, self.last_at = value, now
            self.valid, self.error = True, ''
            self.samples += 1
            self.history.append([now-self.start, *value['field_ut']])
            if self.writer:
                self.writer.writerow([now-self.start,sample.seq,sample.device_ms,*sample.raw,*value['field_ut'],value['magnitude_ut'],sample.full_scale,sample.status])
                self.log.flush()

    def snapshot(self):
        with self.lock:
            now = time.monotonic()
            while self.history and self.history[0][0] < now-self.start-30:
                self.history.popleft()
            age = None if self.last_at is None else now-self.last_at
            return dict(state=self.state, port=self.port, simulation=self.args.demo,
                        latest=self.latest, age=age, fresh=self.valid and age is not None and age < 1,
                        samples=self.samples, errors=self.errors, error=self.error,
                        history=list(self.history), lines=list(self.lines), now=now-self.start)

    def run(self):
        serial = None
        decoder = LineDecoder()
        seq = 0
        try:
            while not self.stop.is_set():
                if self.args.demo:
                    with self.lock: self.state = 'Simulation — generated data'
                    t = time.monotonic()-self.start
                    xyz = [round(2400*math.cos(t*.45)),round(2400*math.sin(t*.45)),round(1500*math.sin(t*.23))]
                    self.consume(f'mag={xyz[0]},{xyz[1]},{xyz[2]} seq={seq} ms={round(t*1000)} fs=4 status=8')
                    seq = (seq+1)&0xffffffff
                    self.stop.wait(.05)
                    continue
                try:
                    if serial is None:
                        ports = [self.args.port] if self.args.port else discover_ports()
                        if len(ports) != 1:
                            with self.lock:
                                self.state = 'Waiting for Nucleo' if not ports else 'Multiple devices: select --port'
                            self.stop.wait(1)
                            continue
                        serial = SerialInput(ports[0],self.args.baud)
                        decoder = LineDecoder()
                        with self.lock:
                            self.state, self.port = 'Connected', ports[0]
                            self.valid = False
                    if os.name == 'posix' and not os.path.exists(self.port):
                        raise OSError('Serial device removed')
                    for line in decoder.feed(serial.read()):
                        self.consume(line)
                    self.stop.wait(.01)
                except (OSError, ValueError) as exc:
                    if serial:
                        serial.close()
                    serial = None
                    with self.lock:
                        self.state = 'Disconnected — reconnecting'
                        self.error = str(exc)
                        self.valid = False
                        self.history.append([time.monotonic()-self.start,None,None,None])
                    self.stop.wait(1)
        except Exception as exc:
            with self.lock:
                self.state, self.error, self.valid = 'Reader stopped', str(exc), False
        finally:
            if serial: serial.close()
            if self.log: self.log.close()

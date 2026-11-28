import csv
import json
import math
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from http.server import ThreadingHTTPServer
from urllib.request import urlopen
from magne_sens.protocol import parse_line, LineDecoder
from magne_sens.monitor import Monitor
from magne_sens.cli import handler_for

class ProtocolTests(unittest.TestCase):
    def test_signed_units_and_status(self):
        s=parse_line('mag=-6842,6842,0 seq=12 ms=1000 fs=4 status=136').as_dict()
        self.assertEqual(s['field_ut'],[-100,100,0])
        self.assertAlmostEqual(s['magnitude_ut'],math.sqrt(20000))
        self.assertTrue(s['overrun'])
        self.assertTrue(parse_line('mag=-32768,32767,-1 seq=0 ms=0 fs=4 status=8').as_dict()['saturated'])
    def test_reject_wrong_protocol_and_ranges(self):
        for line in ('adc=1,2,3,4','mag=32768,1,2 seq=0 ms=1 fs=4 status=8','mag=1,2,3 seq=0 ms=1 fs=3 status=8','mag=1,2,3 seq=0 ms=1 fs=4 status=0','mag=1,2,3 seq=4294967296 ms=0 fs=4 status=8'):
            self.assertIsNone(parse_line(line))
    def test_fragmentation_and_overflow(self):
        d=LineDecoder(limit=80)
        self.assertEqual(d.feed(b'mag=-1,2,'),[])
        self.assertEqual(d.feed(b'3 seq=0 ms=0 fs=4 status=8\r\n'),['mag=-1,2,3 seq=0 ms=0 fs=4 status=8'])
        self.assertEqual(d.feed(b'x'*81+b'mag=1,2,3\nok\n'),['ok'])

class AcquisitionTests(unittest.TestCase):
    def test_errors_and_stale_samples(self):
        m=Monitor(SimpleNamespace(csv=None,demo=False,port=None,baud=115200))
        m.consume('mag=100,200,300 seq=0 ms=0 fs=4 status=8')
        self.assertTrue(m.snapshot()['fresh'])
        m.consume('MAG error: xyz_read')
        self.assertFalse(m.snapshot()['fresh'])
        self.assertEqual(m.snapshot()['latest']['raw'],(100,200,300))
        m.consume('mag=1,2,3 seq=1 ms=50 fs=4 status=8')
        m.last_at-=2
        self.assertFalse(m.snapshot()['fresh'])

    @unittest.skipUnless(os.name=='posix','PTY integration')
    def test_serial_http_csv(self):
        import pty
        master,slave=pty.openpty()
        with tempfile.TemporaryDirectory() as tmp:
            m=Monitor(SimpleNamespace(csv=str(Path(tmp)/'samples.csv'),demo=False,port=os.ttyname(slave),baud=115200))
            server=ThreadingHTTPServer(('127.0.0.1',0),handler_for(m))
            reader=threading.Thread(target=m.run);http=threading.Thread(target=server.serve_forever)
            reader.start();http.start()
            try:
                deadline=time.monotonic()+3
                while m.snapshot()['state']!='Connected' and time.monotonic()<deadline: time.sleep(.01)
                os.write(master,b'mag=-6842,0,6842 seq=7 ms=50 fs=4 status=8\r\n')
                while m.snapshot()['samples']==0 and time.monotonic()<deadline: time.sleep(.01)
                url=f'http://127.0.0.1:{server.server_port}'
                with urlopen(url+'/data') as r: d=json.load(r)
                self.assertEqual(d['latest']['field_ut'],[-100,0,100])
                self.assertTrue(d['fresh'])
                for path,content in [('/',b'Magnetic-field vector'),('/app.js',b'draw3D'),('/style.css',b'@media')]:
                    with urlopen(url+path) as r: self.assertIn(content,r.read())
            finally:
                m.stop.set();reader.join(3);server.shutdown();http.join(3);server.server_close();os.close(master);os.close(slave)
            with open(Path(tmp)/'samples.csv') as f: rows=list(csv.reader(f))
            self.assertEqual(rows[1][3:6],['-6842','0','6842'])
            self.assertEqual(len(rows[0]),len(rows[1]))

if __name__=='__main__': unittest.main()

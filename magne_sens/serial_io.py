"""Platform serial transport and device discovery."""
import glob
import os
import sys

def discover_ports():
    if sys.platform == 'darwin':
        return sorted(glob.glob('/dev/cu.usbmodem*') + glob.glob('/dev/cu.usbserial*'))
    if sys.platform.startswith('linux'):
        return sorted(glob.glob('/dev/ttyACM*') + glob.glob('/dev/ttyUSB*'))
    from serial.tools import list_ports
    return [p.device for p in list_ports.comports() if p.vid == 0x0483]


class SerialInput:
    def __init__(self, port, baud):
        self.fd = None
        self.device = None
        if os.name == 'posix':
            import termios
            self.fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
            try:
                attrs = termios.tcgetattr(self.fd)
                attrs[0] = attrs[1] = attrs[3] = 0
                attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
                attrs[4] = attrs[5] = getattr(termios, f'B{baud}')
                attrs[6][termios.VMIN] = 0
                attrs[6][termios.VTIME] = 0
                termios.tcsetattr(self.fd, termios.TCSANOW, attrs)
            except Exception:
                self.close()
                raise
        else:
            import serial
            self.device = serial.Serial(port, baud, timeout=0)

    def read(self):
        if self.device:
            return self.device.read(min(self.device.in_waiting, 65536))
        try:
            return os.read(self.fd, 65536)
        except BlockingIOError:
            return b''

    def close(self):
        if self.device:
            self.device.close()
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None



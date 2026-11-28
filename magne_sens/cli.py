"""Local HTTP service and acquisition lifecycle."""
import argparse
import json
import os
from pathlib import Path
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from .monitor import Monitor
from .serial_io import discover_ports

ASSETS = Path(__file__).with_name('web')
def handler_for(monitor):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == '/data':
                body, mime = json.dumps(monitor.snapshot(),allow_nan=False).encode(), 'application/json'
            elif self.path in ('/', '/app.js', '/style.css'):
                name = 'index.html' if self.path == '/' else self.path[1:]
                body = (ASSETS/name).read_bytes()
                mime = {'index.html':'text/html; charset=utf-8','app.js':'text/javascript','style.css':'text/css'}[name]
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header('Content-Type',mime)
            self.send_header('Content-Length',str(len(body)))
            self.send_header('Cache-Control','no-store')
            self.end_headers()
            try: self.wfile.write(body)
            except (BrokenPipeError,ConnectionResetError): pass
        def log_message(self,*args): pass
    return Handler

def main():
    parser = argparse.ArgumentParser(description='LIS3MDL live magnetic-field dashboard')
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--port',help='Serial device; auto-detect if omitted')
    source.add_argument('--demo',action='store_true',help='Clearly labeled simulation, without hardware')
    parser.add_argument('--baud',type=int,default=115200)
    parser.add_argument('--http-port',type=int,default=8766)
    parser.add_argument('--no-browser',action='store_true')
    parser.add_argument('--list-ports',action='store_true')
    parser.add_argument('--csv',help='Write samples to a new CSV file')
    args = parser.parse_args()
    if not 0 <= args.http_port <= 65535: parser.error('Invalid HTTP port')
    if args.baud <= 0: parser.error('Baud must be positive')
    if os.name == 'posix':
        import termios
        if not hasattr(termios,f'B{args.baud}'): parser.error('Unsupported baud rate')
    elif not args.demo:
        try: import serial
        except ImportError: parser.error('Windows serial mode requires: pip install pyserial')
    if args.list_ports:
        print('\n'.join(discover_ports()) or 'No serial devices found')
        return
    try: monitor = Monitor(args)
    except OSError as exc: parser.error(str(exc))
    try: server = ThreadingHTTPServer(('127.0.0.1',args.http_port),handler_for(monitor))
    except OSError as exc:
        if monitor.log: monitor.log.close()
        parser.error(str(exc))
    worker = threading.Thread(target=monitor.run,daemon=True)
    worker.start()
    url = f'http://127.0.0.1:{server.server_port}'
    print(f'Magne-sens: {url}',flush=True)
    if not args.no_browser: webbrowser.open(url)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally:
        monitor.stop.set()
        worker.join(3)
        server.server_close()

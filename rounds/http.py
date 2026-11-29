import hmac
from contextlib import contextmanager
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from rounds.storage import ApiError, decode, encode


class PeerUnavailable(Exception):
    pass


def fields(body, names):
    if not isinstance(body, dict) or set(body) != set(names.split()):
        raise ApiError(400, 'invalid_fields')
    return body


def post_json(base, route, body, *, token=None, timeout=3):
    headers = {'Content-Type': 'application/json'}
    if token is not None:
        headers['X-Station-Link'] = token
    request = Request(base + route, data=encode(body).encode('utf-8'), headers=headers, method='POST')
    try:
        with urlopen(request, timeout=timeout) as response:
            result = decode(response.read())
    except HTTPError as error:
        try:
            with error:
                detail = decode(error.read())
            code = detail.get('error') if isinstance(detail, dict) else None
        except (ValueError, OSError, HTTPException) as invalid:
            raise PeerUnavailable(route) from invalid
        if not isinstance(code, str):
            raise PeerUnavailable(route) from error
        raise ApiError(error.code, code) from error
    except (URLError, HTTPException, OSError, ValueError) as error:
        raise PeerUnavailable(route) from error
    if not isinstance(result, dict):
        raise PeerUnavailable(route)
    return result


def make_server(service, port=0, *, token=None, hook=None):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_POST(self):
            try:
                if self.path.startswith('/_/'):
                    received = self.headers.get('X-Station-Link', '').encode('utf-8')
                    if token is None or not hmac.compare_digest(received, token.encode('utf-8')):
                        raise ApiError(403, 'internal_route')
                try:
                    length = int(self.headers.get('Content-Length', '0'))
                    if length < 1 or length > 1024 * 1024:
                        raise ValueError('invalid length')
                    body = decode(self.rfile.read(length))
                except ValueError as error:
                    raise ApiError(400, 'invalid_json') from error
                if hook is not None and hook(self.path, 'before', body):
                    self.close_connection = True
                    return
                result = service.dispatch(self.path, body)
                if hook is not None and hook(self.path, 'after', result):
                    self.close_connection = True
                    return
                self.send_json(200, result)
            except ApiError as error:
                self.send_json(error.status, {'error': error.code})
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True

        def send_json(self, status, body):
            payload = encode(body).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    return ThreadingHTTPServer(('127.0.0.1', port), Handler)


@contextmanager
def running(server):
    thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
    with server:
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}'
        finally:
            server.shutdown()
            thread.join()

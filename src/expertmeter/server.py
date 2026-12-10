from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlsplit
import json

from .fragments.contracts import Window

PATHS = ('GET /healthz', 'GET /routes', 'POST /measure', 'GET /measure',
         'GET /evidence', 'POST /replay', 'GET /receipt', 'GET /replays')


def api(repo, lab, method, target, data):
    try:
        url = urlsplit(target)
        pairs = parse_qsl(url.query, max_num_fields=8, keep_blank_values=True)
        args = dict(pairs)
        if len(args) != len(pairs):
            raise ValueError('duplicate HTTP claim')
        match method, url.path:
            case 'GET', '/healthz':
                return 200, {'status': 'ok'}
            case 'GET', '/routes':
                return 200, {'routes': PATHS}
            case 'POST', '/measure':
                shape = Window(int(args['tokens']), int(args['experts']))
                return 201, repo.ingest(args['capture'], shape, [data])
            case 'GET', '/measure':
                return 200, repo.get(args['capture'], args.get('revision'))
            case 'GET', '/evidence':
                return 200, repo.evidence(args['capture'], int(args['start']), int(args['stop']))
            case 'POST', '/replay':
                return 201, lab.launch(**json.loads(data))
            case 'GET', '/receipt':
                return 200, lab.receipt(int(args['id']))
            case 'GET', '/replays':
                return 200, lab.history(args['cycle'])
        return 404, {'error': 'unknown route'}
    except KeyError as exc:
        return 404, {'error': str(exc)}
    except (TypeError, ValueError) as exc:
        return 422, {'error': str(exc)}


def serve(repo, lab, host, port):
    class Handler(BaseHTTPRequestHandler):
        def call(self):
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 <= length <= 4 * 1024 * 1024:
                    self.close_connection = True
                    value = 413, {'error': 'capture body exceeds limit'}
                else:
                    value = api(repo, lab, self.command, self.path, self.rfile.read(length))
            except ValueError:
                value = 400, {'error': 'invalid request length'}
            status, body = value
            encoded = json.dumps(body).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        do_GET = do_POST = call

    with ThreadingHTTPServer((host, port), Handler) as server:
        server.serve_forever()

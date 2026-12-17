"""Synthetic local provider for a manual B1 smoke test; never calls a real model."""
import argparse
from http.server import ThreadingHTTPServer
from run_live_e2e import FakeProvider


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=5012)
    args = parser.parse_args()
    server = ThreadingHTTPServer(('127.0.0.1', args.port), FakeProvider)
    server.inputs = []
    print(f'Только тестовые ответы: http://127.0.0.1:{server.server_address[1]}/v1', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()

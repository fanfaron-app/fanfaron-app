"""Run fakeredis as a real TCP server.

Development and the e2e suite need a Redis the API, the Dramatiq worker and the
scheduler can all reach, without asking anyone to install one. An in-process
fake cannot do that: it lives in the memory of whichever process built it, so
sessions written by the API are invisible to everything else and vanish on every
reload. This gives the same emulation a socket, which is all that was missing.

Not for production — fakeredis keeps everything in memory and persists nothing.
"""

import argparse
import sys

from fakeredis import TcpFakeServer


def main() -> None:
    """Serve until interrupted."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=6380)
    args = parser.parse_args()

    server = TcpFakeServer((args.host, args.port), server_type="redis")
    # A client thread ends when its client goes away. Daemonising them anyway
    # means a stuck client can never keep the server from shutting down.
    server.daemon_threads = True
    print(f"fakeredis listening on {args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    sys.exit(main())

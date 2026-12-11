"""Run fakeredis as a real TCP server.

Development and the e2e suite need a Redis the API, the Dramatiq worker and the
scheduler can all reach, without asking anyone to install one. An in-process
fake cannot do that: it lives in the memory of whichever process built it, so
sessions written by the API are invisible to everything else and vanish on every
reload. This gives the same emulation a socket, which is all that was missing.

Not for production — fakeredis keeps everything in memory and persists nothing.
"""

import argparse
import select
import socket
import sys

from fakeredis import TcpFakeServer
from fakeredis._tcp_server import LOGGER, TCPFakeRequestHandler

# How long a client thread waits on its socket before looping. The wait exists
# only so pushed messages and the shutdown flag are still noticed while a client
# is silent, so it can be generous: at 5 ms an idle connection wakes 200 times a
# second, which does not register, and a command still gets picked up the moment
# it lands rather than when the timer expires.
POLL_INTERVAL = 0.005


def _handle(self: TCPFakeRequestHandler) -> None:
    """Serve one client, waiting on its socket instead of spinning on it.

    Replaces fakeredis' own loop (2.36.2, unchanged in 2.37.0), which polls a
    non-blocking socket and yields with ``time.sleep(0)`` — a call that does not
    sleep. Two consequences, both measured: every connected client burns about
    17% of a core doing nothing, and a client that goes away is never noticed,
    so its thread keeps spinning for the life of the server. A suite that opens
    and drops connections therefore gets slower as it runs — 32 threads and two
    full cores after 30 short-lived clients — which is what the e2e failures
    clustered at the end of a run turned out to be.
    """
    fd = self.rfile.fileno()
    while not self.server._shutdown_event.is_set():
        try:
            if self.shutdown_request:
                break
            if self.current_client.can_read():
                self.writer.dump(self.current_client.read_response())
                continue

            data = self.rfile.readline()
            if data:
                self.current_client.get_socket().sendall(data)
                continue

            # Nothing buffered and nothing on the wire. Sleep on the socket
            # rather than around it; the timeout is what keeps `can_read` (a
            # push published on another connection) and the shutdown flag above
            # from waiting on a client that may never speak again.
            if not select.select([fd], [], [], POLL_INTERVAL)[0]:
                continue
            # Readable yet `readline` produced nothing: the peer is gone. Left
            # undetected this is the thread leak — the loop would spin on a
            # socket that will never carry another byte.
            if not self.connection.recv(1, socket.MSG_PEEK):
                break
        except Exception as e:
            LOGGER.debug(f"!!! {self.client_address[0]}: {e}")
            self.writer.dump(e)
            break


TCPFakeRequestHandler.handle = _handle  # type: ignore[method-assign]


def main() -> None:
    """Serve until interrupted."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=6380)
    args = parser.parse_args()

    server = TcpFakeServer((args.host, args.port), server_type="redis")
    # Threads that outlive their client are the bug above; with the loop fixed
    # they exit on their own. Daemonising them anyway means a stuck client can
    # never keep the server from shutting down.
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

"""Run the NLIP client against a loopback HTTP receiver without model credentials."""

import asyncio
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import httpx
from openmaris.message_monitor import MessageMonitor
from openmaris.policy import InMemoryEnforcer

from maris_nlip import NLIPClient, structured_message

received = []


class Receiver(BaseHTTPRequestHandler):
    def do_POST(self):
        received.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        body = b'{"format":"text","subformat":"english","content":"accepted"}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


def validate(payload):
    if (set(payload) != {"message_type", "count"} or payload["message_type"] != "aggregate"
            or type(payload["count"]) is not int or not 0 <= payload["count"] <= 100):
        raise ValueError("expected a bounded aggregate")
    return payload


async def send_twice(url):
    rule = dict(type="rate_limit", event="send_aggregate", max_count=1, window=60)
    monitor = MessageMonitor(InMemoryEnforcer([rule]))
    async with httpx.AsyncClient(trust_env=False) as http:
        client = NLIPClient("sender", {"receiver": url}, monitor, validate, http)
        message = structured_message({"message_type": "aggregate", "count": 12})
        for timestamp in (1, 2):
            before = len(received)
            result = await client.send("receiver", message, timestamp=timestamp)
            arrivals = len(received) - before
            print(f"allowed={result.allowed}, arrivals={arrivals}")
            if result.allowed != (timestamp == 1) or arrivals != int(result.allowed):
                raise RuntimeError("Unexpected policy or receiver result")


def main():
    with ThreadingHTTPServer(("127.0.0.1", 0), Receiver) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            asyncio.run(send_twice(f"http://127.0.0.1:{server.server_port}/"))
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    main()

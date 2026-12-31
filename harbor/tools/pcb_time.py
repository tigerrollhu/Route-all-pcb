#!/usr/bin/python3
"""Read the organizer clock. No local time estimate."""
from http.client import HTTPConnection, HTTPSConnection
import os
import socket
from urllib.parse import urlsplit


def main():
    path = os.environ.get("PCB_INTAKE_SOCKET")
    if path:
        client = HTTPConnection("localhost", timeout=10)
        client.sock = socket.socket(socket.AF_UNIX)
        client.sock.settimeout(10)
        client.sock.connect(path)
    else:
        endpoint = urlsplit(os.environ["PCB_INTAKE_URL"])
        connection = HTTPSConnection if endpoint.scheme == "https" else HTTPConnection
        client = connection(endpoint.hostname, endpoint.port, timeout=10)
    client.request("GET", "/time", headers={"X-Intake-Token": os.environ["PCB_INTAKE_TOKEN"]})
    response = client.getresponse()
    print(response.read().decode())
    client.close()
    return int(response.status != 200)


if __name__ == "__main__":
    raise SystemExit(main())

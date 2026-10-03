"""protocol.py - application-level protocol for the P2P network.

Every message sent over a TCP connection has this format:

    [4-byte length][JSON payload]

The length is an unsigned 32-bit integer in network byte order (big-endian)
and tells the receiver how many bytes of JSON follow. This is called message
framing. TCP is only a stream of bytes, so we have to mark where one message
ends and the next one begins.

File contents are not JSON. A "file" message (metadata) is sent first, and
then the raw file bytes follow directly on the same connection.
"""

import json
import struct

HEADER_SIZE = 4                   # size of the length prefix in bytes
MAX_MESSAGE_SIZE = 1024 * 1024    # a JSON message larger than 1 MB is rejected
CHUNK_SIZE = 64 * 1024            # files are sent and received in 64 KB chunks

# Message types
HELLO = "hello"
HELLO_ACK = "hello_ack"
TEXT = "text"
FILE = "file"
ERROR = "error"                   # used only to refuse a connection


def recv_exact(sock, n):
    """Read exactly n bytes from the socket.

    One recv() call may return fewer bytes than requested, so we keep
    reading until we have all n bytes. If the other side closes the
    connection before that, ConnectionError is raised.
    """
    data = bytearray()
    while len(data) < n:
        chunk = sock.recv(n - len(data))
        if not chunk:
            raise ConnectionError("Connection closed by peer")
        data.extend(chunk)
    return bytes(data)


def send_msg(sock, message):
    """Send one dict as [4-byte length][JSON payload]."""
    payload = json.dumps(message).encode("utf-8")
    sock.sendall(struct.pack(">I", len(payload)) + payload)


def recv_msg(sock):
    """Receive one framed JSON message and return it as a dict."""
    header = recv_exact(sock, HEADER_SIZE)
    (length,) = struct.unpack(">I", header)
    if length > MAX_MESSAGE_SIZE:
        raise ValueError("Message is too large")
    payload = recv_exact(sock, length)
    message = json.loads(payload.decode("utf-8"))
    if not isinstance(message, dict) or "type" not in message:
        raise ValueError("Invalid message format")
    return message


# ---------------------------------------------------------------------------
# Message builders
# ---------------------------------------------------------------------------

def make_hello(peer_id, peer_name, port):
    return {"type": HELLO, "peer_id": peer_id, "peer_name": peer_name, "port": port}


def make_hello_ack(peer_id, peer_name, port):
    return {"type": HELLO_ACK, "peer_id": peer_id, "peer_name": peer_name, "port": port}


def make_text(sender_id, sender_name, message):
    return {"type": TEXT, "sender_id": sender_id, "sender_name": sender_name,
            "message": message}


def make_file(sender_id, sender_name, filename, filesize):
    return {"type": FILE, "sender_id": sender_id, "sender_name": sender_name,
            "filename": filename, "filesize": filesize}


def make_error(message):
    return {"type": ERROR, "message": message}

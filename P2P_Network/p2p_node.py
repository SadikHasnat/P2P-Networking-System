"""p2p_node.py - peer networking: connections, text messages and file transfer.

Every peer is both a TCP server (it accepts connections from other peers)
and a TCP client (it connects to other peers). There is no central server.

Threads used by one peer:
  * one accept thread     - waits for incoming connections
  * one receive thread per connected peer - reads messages from that peer
  * short-lived worker threads started by the GUI for connect/send actions
"""

import ipaddress
import os
import re
import socket
import threading
import uuid

import protocol

HANDSHAKE_TIMEOUT = 5  # seconds to wait while connecting / doing the HELLO exchange
DEFAULT_DOWNLOAD_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "downloads")


class P2PError(Exception):
    """An error whose message can be shown directly to the user."""


class Peer:
    """One connected remote peer."""

    def __init__(self, peer_id, name, ip, port, sock):
        self.peer_id = peer_id
        self.name = name
        self.ip = ip
        self.port = port          # the port the remote peer is listening on
        self.sock = sock
        self.send_lock = threading.Lock()   # only one thread may write to the socket at a time

    def label(self):
        return f"{self.name} [{self.peer_id}] {self.ip}:{self.port}"


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def validate_ip(text):
    text = str(text).strip()
    if text.lower() == "localhost":
        return "127.0.0.1"
    try:
        return str(ipaddress.IPv4Address(text))
    except ValueError:
        raise P2PError("Invalid IP address") from None


def validate_port(text):
    try:
        port = int(str(text).strip())
    except ValueError:
        raise P2PError("Invalid port (use a number from 1 to 65535)") from None
    if not 1 <= port <= 65535:
        raise P2PError("Invalid port (use a number from 1 to 65535)")
    return port


def format_size(n):
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{int(size)} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024


def clean_filename(name):
    """Keep only a safe file name. This blocks names like ../../x.txt."""
    if not isinstance(name, str):
        return "received_file"
    name = name.replace("\\", "/").split("/")[-1]
    name = re.sub(r'[<>:"|?*\x00-\x1f]', "_", name).strip().rstrip(" .")
    return name or "received_file"


def open_unique(folder, filename):
    """Create a new file in folder. If the name exists, use 'name (1).ext' and so on."""
    base, ext = os.path.splitext(filename)
    path = os.path.join(folder, filename)
    n = 1
    while True:
        try:
            return open(path, "xb"), path   # "x" fails if the file already exists
        except FileExistsError:
            path = os.path.join(folder, f"{base} ({n}){ext}")
            n += 1


def close_socket(sock):
    try:
        sock.shutdown(socket.SHUT_RDWR)   # also wakes up a thread blocked in recv()
    except OSError:
        pass
    try:
        sock.close()
    except OSError:
        pass


def describe_error(error):
    if isinstance(error, P2PError):
        return str(error)
    if isinstance(error, ConnectionRefusedError):
        return "Connection refused"
    if isinstance(error, socket.timeout):
        return "Connection timed out"
    if isinstance(error, ValueError):
        return "Invalid reply from peer"
    return getattr(error, "strerror", None) or str(error)


# ---------------------------------------------------------------------------
# The peer
# ---------------------------------------------------------------------------

class P2PNode:
    def __init__(self, name, port, on_log=None, on_peers_changed=None,
                 download_dir=DEFAULT_DOWNLOAD_DIR):
        self.name = name
        self.port = port
        self.peer_id = uuid.uuid4().hex[:8]
        self.download_dir = download_dir
        self.on_log = on_log or (lambda text: None)
        self.on_peers_changed = on_peers_changed or (lambda: None)
        self.peers = {}                     # peer_id -> Peer
        self.peers_lock = threading.Lock()  # protects self.peers
        self.server_socket = None
        self.accept_thread = None
        self.running = False

    def _log(self, text):
        self.on_log(text)

    # ----- start / stop ---------------------------------------------------

    def start(self):
        """Create the server socket and start accepting connections."""
        if self.running:
            return
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            # On Windows SO_REUSEADDR lets two programs share one port, which
            # hides "port already in use" errors, so it is only set elsewhere.
            if os.name != "nt":
                server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            server.bind(("0.0.0.0", self.port))
            server.listen()
        except OSError:
            server.close()
            raise
        server.settimeout(0.5)   # so the accept loop can notice stop()
        self.server_socket = server
        self.running = True
        os.makedirs(self.download_dir, exist_ok=True)
        self.accept_thread = threading.Thread(target=self._accept_loop, daemon=True)
        self.accept_thread.start()
        self._log(f"[SYSTEM] Peer started: {self.name} [{self.peer_id}] on port {self.port}")

    def stop(self):
        """Close the server socket and every connection."""
        if not self.running:
            return
        self.running = False
        close_socket(self.server_socket)
        # Wait for the accept thread to finish, so the port is really free
        # when stop() returns and the peer can be started again right away.
        self.accept_thread.join(timeout=2)
        with self.peers_lock:
            peers = list(self.peers.values())
            self.peers.clear()
        for peer in peers:
            close_socket(peer.sock)
        self.on_peers_changed()
        self._log("[SYSTEM] Peer stopped")

    # ----- server role ----------------------------------------------------

    def _accept_loop(self):
        while self.running:
            try:
                conn, addr = self.server_socket.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            # one thread per connection, so we can keep accepting new peers
            threading.Thread(target=self._handle_incoming, args=(conn, addr),
                             daemon=True).start()

    def _handle_incoming(self, conn, addr):
        peer = None
        try:
            conn.settimeout(HANDSHAKE_TIMEOUT)
            hello = protocol.recv_msg(conn)
            if hello.get("type") != protocol.HELLO:
                raise ValueError("The first message must be hello")
            peer_id, name, port = self._read_identity(hello)
            peer = Peer(peer_id, name, addr[0], port, conn)
            reason = self._add_peer(peer)
            if reason:
                peer = None
                protocol.send_msg(conn, protocol.make_error(reason))
                close_socket(conn)
                return
            protocol.send_msg(conn, protocol.make_hello_ack(self.peer_id, self.name, self.port))
            conn.settimeout(None)
        except (OSError, ValueError):
            if peer is not None:
                self._remove_peer(peer)
            close_socket(conn)
            return
        self._log(f"[SYSTEM] {peer.name} connected ({peer.ip}:{peer.port})")
        self._receive_loop(peer)

    # ----- client role ----------------------------------------------------

    def connect(self, ip, port):
        """Connect to another peer and do the HELLO handshake.

        Raises P2PError with a readable message if anything goes wrong.
        """
        if not self.running:
            raise P2PError("Start your peer first")
        ip = validate_ip(ip)
        port = validate_port(port)

        sock = None
        try:
            sock = socket.create_connection((ip, port), timeout=HANDSHAKE_TIMEOUT)
            protocol.send_msg(sock, protocol.make_hello(self.peer_id, self.name, self.port))
            reply = protocol.recv_msg(sock)
            if reply.get("type") == protocol.ERROR:
                raise P2PError(str(reply.get("message", "Connection refused by peer")))
            if reply.get("type") != protocol.HELLO_ACK:
                raise P2PError("Unexpected reply from peer")
            peer_id, name, _ = self._read_identity(reply)
            sock.settimeout(None)
        except (P2PError, OSError, ValueError) as error:
            if sock is not None:
                close_socket(sock)
            if isinstance(error, P2PError):
                raise
            raise P2PError(describe_error(error)) from None

        peer = Peer(peer_id, name, ip, port, sock)
        reason = self._add_peer(peer)
        if reason:
            close_socket(sock)
            raise P2PError(reason)
        self._log(f"[SYSTEM] Connected to {peer.name} ({ip}:{port})")
        threading.Thread(target=self._receive_loop, args=(peer,), daemon=True).start()
        return peer

    # ----- peer list ------------------------------------------------------

    @staticmethod
    def _read_identity(msg):
        peer_id = msg.get("peer_id")
        name = msg.get("peer_name")
        port = msg.get("port")
        if (not isinstance(peer_id, str) or not peer_id
                or not isinstance(name, str) or not name
                or isinstance(port, bool) or not isinstance(port, int)
                or not 1 <= port <= 65535):
            raise ValueError("Invalid hello message")
        return peer_id[:32], name[:50], port

    def _add_peer(self, peer):
        """Register a peer. Returns None on success, or the reason it was refused."""
        with self.peers_lock:
            if not self.running:
                return "Peer is not running"
            if peer.peer_id == self.peer_id:
                return "Cannot connect to yourself"
            if peer.peer_id in self.peers:
                return f"Already connected to {self.peers[peer.peer_id].name}"
            self.peers[peer.peer_id] = peer
        self.on_peers_changed()
        return None

    def _remove_peer(self, peer):
        """Forget a peer and close its socket. True if it was still registered."""
        with self.peers_lock:
            removed = self.peers.get(peer.peer_id) is peer
            if removed:
                del self.peers[peer.peer_id]
        close_socket(peer.sock)
        if removed:
            self.on_peers_changed()
        return removed

    def list_peers(self):
        with self.peers_lock:
            peers = list(self.peers.values())
        return sorted(peers, key=lambda p: p.name.lower())

    def _get_peer(self, peer_id):
        with self.peers_lock:
            peer = self.peers.get(peer_id)
        if peer is None:
            raise P2PError("That peer is not connected")
        return peer

    # ----- receiving ------------------------------------------------------

    def _receive_loop(self, peer):
        """Runs in its own thread: read messages from one peer until it disconnects."""
        invalid = False
        try:
            while True:
                msg = protocol.recv_msg(peer.sock)
                kind = msg.get("type")
                if kind == protocol.TEXT:
                    text = msg.get("message")
                    if isinstance(text, str):
                        self._log(f"{peer.name} -> You: {text}")
                elif kind == protocol.FILE:
                    self._receive_file(peer, msg)
                # other message types are ignored
        except OSError:
            pass                 # normal disconnect or connection error
        except Exception:
            invalid = True       # bad data from the peer
        if self._remove_peer(peer):
            if invalid:
                self._log(f"[ERROR] Invalid data from {peer.name}, connection closed")
            else:
                self._log(f"[SYSTEM] Peer disconnected: {peer.name}")

    def _receive_file(self, peer, msg):
        filename = clean_filename(msg.get("filename"))
        size = msg.get("filesize")
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            raise ValueError("Invalid file size")

        os.makedirs(self.download_dir, exist_ok=True)
        f, path = open_unique(self.download_dir, filename)
        self._log(f"[SYSTEM] Receiving {filename} ({format_size(size)}) from {peer.name}...")
        remaining = size
        try:
            with f:
                # Read exactly `size` bytes. The size from the metadata tells us
                # when the file is complete, not a single recv() call.
                while remaining > 0:
                    chunk = peer.sock.recv(min(protocol.CHUNK_SIZE, remaining))
                    if not chunk:
                        raise ConnectionError("Connection lost during file transfer")
                    f.write(chunk)
                    remaining -= len(chunk)
        except BaseException:
            if os.path.exists(path):
                os.remove(path)      # do not keep a half-written file
            raise
        self._log(f"{peer.name} -> You: File received: {os.path.basename(path)}")

    # ----- sending --------------------------------------------------------

    def _send_failed(self, peer, error):
        if self._remove_peer(peer):
            self._log(f"[SYSTEM] Peer disconnected: {peer.name}")
        raise P2PError(f"Could not send to {peer.name}: {describe_error(error)}") from None

    def send_text(self, peer_id, text):
        peer = self._get_peer(peer_id)
        if not text or not text.strip():
            raise P2PError("Message is empty")
        message = protocol.make_text(self.peer_id, self.name, text)
        with peer.send_lock:
            try:
                protocol.send_msg(peer.sock, message)
            except OSError as error:
                self._send_failed(peer, error)
        self._log(f"You -> {peer.name}: {text}")

    def send_file(self, peer_id, path):
        peer = self._get_peer(peer_id)
        if not path or not os.path.isfile(path):
            raise P2PError("File does not exist")
        size = os.path.getsize(path)
        if size <= 0:
            raise P2PError("Invalid file size (the file is empty)")
        filename = os.path.basename(path)
        try:
            f = open(path, "rb")
        except OSError as error:
            raise P2PError(f"Cannot read file: {describe_error(error)}") from None

        self._log(f"[SYSTEM] Sending {filename} ({format_size(size)}) to {peer.name}...")
        with f, peer.send_lock:   # the lock keeps text messages out of the file bytes
            try:
                # Step 1: metadata (framed JSON). Step 2: raw bytes in chunks.
                protocol.send_msg(peer.sock, protocol.make_file(
                    self.peer_id, self.name, filename, size))
                sent = 0
                while sent < size:
                    chunk = f.read(min(protocol.CHUNK_SIZE, size - sent))
                    if not chunk:
                        break
                    peer.sock.sendall(chunk)
                    sent += len(chunk)
            except OSError as error:
                self._send_failed(peer, error)
            if sent != size:
                # The file got shorter while sending. The receiver would wait
                # for missing bytes, so close the connection.
                self._remove_peer(peer)
                raise P2PError("The file changed while sending, connection closed")
        self._log(f"You -> {peer.name}: File sent: {filename}")

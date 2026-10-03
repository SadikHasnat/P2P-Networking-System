## 1. Project description

This is a small peer-to-peer (P2P) application written in Python with TCP sockets. There is no central server. Every running copy of the program is a peer, and each peer is both:

- a TCP server: it listens on a port and accepts connections from other peers
- a TCP client: it connects to other peers by IP address and port

Connected peers can send each other text messages and files. Any file works (text, image, audio, video, PDF, ZIP), because a file is treated as raw binary data. Received files are saved in the `downloads/` folder. A peer can be connected to many peers at once and chooses which peer to talk to.

Main features:

- Start a peer with a name and a listening port.
- Connect to another peer using its IP address and port (HELLO handshake).
- The "Connect to Another Peer" box is greyed out until the peer is started.
- A list of connected peers, shown as `Name [peer-id] ip:port`.
- A green `Connected (n)` label next to the Connect button when at least one peer is connected.
- Text messages to a selected peer.
- File transfer (any type) to a selected peer, sent in 64 KB chunks.
- Several peers at the same time, with one thread per connection.
- Error messages in the log instead of crashes (invalid IP or port, connection refused, a peer disconnecting, and so on).

## 2. Requirements

- Python 3.9 or later (developed and tested on Python 3.13, Windows)
- Windows, Linux or macOS
- Tkinter for the window. It is included with the standard Python installer. 
- No third-party packages. Only the Python standard library is used (`socket`, `threading`, `json`, `struct`, `tkinter`), so `requirements.txt` has nothing to install.
- For the two-computer test, both computers must be on the same Wi-Fi or LAN.

## 3. Installation and setup

1. Install Python 3.9 or later from <https://www.python.org/downloads/>. On Windows, tick "Add Python to PATH".
2. Check that Python and Tkinter work:

   ```
   python --version
   python -m tkinter

   ```
   `python -m tkinter` opens a small test window. Close it.

3. No `pip install` is needed.

## 4. How to run the application

From the project folder:

```
python main.py

```

A window opens. Type a name and a port, then click Start Peer. The log shows a line like `Peer started: Alice [a83f21c4] on port 5000`, and the "Connect to Another Peer" box becomes active.

To run several peers on one computer, open one terminal per peer and run `python main.py` in each. Do not use the VS Code Run button for this, because it reuses a single terminal. Each peer must use a different port, for example 5000, 5001 and 5002.

## 5. How to connect two peers

On one computer:

|      | Peer A | Peer B |
| ---  | ---    |  ---   |
| Name | kamal  | rubel  |
| Port | 5000   | 5001   |

1. Start both peers with Start Peer, each on its own port.
2. In rubel's window, enter IP `127.0.0.1` and port `5000`, then click Connect.
3. Both windows now list the other peer under "Connected Peers", and the label next to Connect turns green.

On two computers (same Wi-Fi or LAN):

1. On Computer A, find its IP address with `ipconfig` (Windows) or `ip addr` / `ifconfig` (Linux and macOS). An example is `192.168.72.1`.
2. Start a peer on A (port 5000) and a peer on B (port 5001).
3. On B, enter IP `192.168.72.1` and port `5000`, then click Connect.
4. If the connection times out, allow Python through the firewall. On Windows, use Windows Defender Firewall, then Allow an app, or accept the prompt that appears the first time.

Only one side has to click Connect. After that, both sides can send messages and files.

If the two computers are on different networks, they cannot reach each other directly. A free VPN app such as Radmin VPN puts both on one virtual network. Then the VPN IP is used the same way as above.

Three or more peers: connections are made by hand, one pair at a time. For a full mesh of Alice (5000), Bob (5001) and Charlie (5002), Bob connects to Alice, Charlie connects to Alice, and Charlie connects to Bob.

## 6. How to transfer files

1. Click a peer in the "Connected Peers" list. A peer must be selected before sending.
2. For text, type in the "Send Text" box and click Send (or press Enter).
3. For a file, click "Choose File & Send" and pick any file (image, audio, video, PDF, ZIP, and so on).
4. The receiver's log shows `File received: Screenshot 2026-10-04 014518.png` and the file appears in the `downloads/` folder. If a file with that name already exists, it is kept, and the new one is saved as `Screenshot 2026-10-04 014518.png`.

The file is read and sent in small pieces, so large videos do not fill up memory. Files from 1 byte up to 150 MB were tested, and every received file matched the original exactly.

## 7. Example screenshots

The screenshot shows three peers running on one computer: kaka (port 5000), kamal (port 5001) and rubel (port 5003). Every window lists the other two peers under "Connected Peers" and shows the green `Connected (2)` label, so all three peers are connected to each other.

![Three peers connected, sending text messages and files](screenshots/three_peers.png)

What the screenshot shows:

- Connecting: kaka connected to kamal, and rubel connected to kaka and to kamal. Each window logs `Connected to ...` or `... connected (ip:port)`.
- Error handling: kaka tried to connect to its own port. The log shows `[ERROR] Connection failed: Cannot connect to yourself`, and the application kept running.
- Text messages: kaka sent `Hi` to kamal and kamal answered `hello`. rubel sent `ki khobor` to kaka and kaka answered `kmn aso`. The sender sees `You -> name: ...` and the receiver sees `name -> You: ...`. A message appears only in the window of the peer it was sent to.
- Files: kaka sent an image (`Screenshot 2026-10-04 014518.png`, 302.6 KB) to rubel, and an audio file (`alex-morgan-documentary-nature-528316.mp3`, 5.2 MB) and a video (`10395606-hd_1080_1920_24fps.mp4`, 13.5 MB) to kamal. The sender logs `File sent: ...` and each receiver logs `File received: ...`. The received files are saved in the `downloads/` folder.

All file types use exactly the same transfer, because a file is sent as raw binary data.

---

## How it works (extra notes)

```
User interface (main.py)  ->  P2P node (p2p_node.py)  ->  TCP socket  ->  Other peer
                                      |
                              protocol.py (message format)
```

| File | Job |
|---|---|
| `main.py` | Tkinter window, buttons and the event log |
| `p2p_node.py` | Listening socket, outgoing connections, handshake, one thread per peer, text and file transfer |
| `protocol.py` | Message framing and the message types |
| `requirements.txt` | Says that no packages are needed |
| `downloads/` | Files received from other peers |
| `screenshots/` | Example screenshots used in this README |

Connection steps:

1. Peer A starts: `socket()`, `bind()`, `listen()`, then a thread loops on `accept()`.
2. Peer B calls `connect()` to A's IP and port.
3. B sends a `hello` message with its id, name and listening port.
4. A replies with `hello_ack` containing its own id, name and port.
5. Both sides add the other to their peer list and start a receive thread for that connection.

Message framing: TCP is a byte stream, so each message is sent as `[4-byte length][JSON payload]`. The receiver reads the 4-byte length, then loops on `recv()` until it has exactly that many bytes. The helper `recv_exact()` does this.

Message types: `hello` and `hello_ack` (the handshake: peer id, name, listening port), `text` and `file`. The `error` type is also used to refuse a connection, for example a duplicate or a self-connection.

File transfer: the sender transmits a `file` message with `filename` and `filesize`, then the raw bytes in 64 KB chunks. The receiver reads exactly `filesize` bytes, also in chunks, and writes them to `downloads/`. The size from the metadata, not a single `recv()`, decides when the transfer is complete. A lock on each connection keeps a text message from landing in the middle of a file that is being sent.

Threads: one thread accepts connections, and each connected peer has its own thread reading its messages. The window never touches sockets directly. Network threads put events on a queue, and the window reads the queue every 100 ms.

Error handling: the log reports each of these without crashing, for example `[ERROR] Connection failed: ...`.

- invalid IP or port
- connection refused, or no answer within 5 seconds
- a peer that is not running
- a peer that disconnects, even in the middle of a file (the half-written file is deleted)
- a missing or empty file
- a port that is already in use
- sending without selecting a peer

Received file names are stripped of any directory part, so a peer cannot write outside `downloads/`.

## Limitations (out of scope for this assignment)

There is no encryption, login, NAT traversal, peer discovery or routing. Peers must be on a network where they can reach each other directly, such as the same LAN or the loopback address.
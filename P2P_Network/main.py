"""main.py - Tkinter user interface for the P2P network application.

Run with:  python main.py

The window follows the layout in the assignment: My Peer, Connect to Another
Peer, Connected Peers, Messages / Events, Send Text and Send File.
"""

import queue
import threading
import tkinter as tk
from tkinter import filedialog, ttk
from tkinter.scrolledtext import ScrolledText

from p2p_node import P2PNode, P2PError, validate_port


class App:
    def __init__(self, root):
        self.root = root
        self.node = None          # the running P2PNode, or None
        self.peer_ids = []        # peer ids in the same order as the listbox rows
        self.events = queue.Queue()   # worker threads put events here for the GUI

        root.title("P2P Network")
        root.geometry("900x700")
        root.minsize(720, 480)
        self.build_ui()
        self.poll_events()
        root.protocol("WM_DELETE_WINDOW", self.on_close)

    # ------------------------------------------------------------------
    # Building the window
    # ------------------------------------------------------------------

    def build_ui(self):
        pad = {"padx": 8, "pady": 4}

        # --- My Peer ---
        frame = ttk.LabelFrame(self.root, text="My Peer")
        frame.pack(fill="x", **pad)
        ttk.Label(frame, text="Name:").grid(row=0, column=0, padx=(8, 2), pady=4)
        self.name_var = tk.StringVar(value="")
        self.name_entry = ttk.Entry(frame, textvariable=self.name_var, width=18)
        self.name_entry.grid(row=0, column=1, padx=2)
        ttk.Label(frame, text="Port:").grid(row=0, column=2, padx=(14, 2))
        self.port_var = tk.StringVar(value="5000")
        self.port_entry = ttk.Entry(frame, textvariable=self.port_var, width=8)
        self.port_entry.grid(row=0, column=3, padx=2)
        self.start_btn = ttk.Button(frame, text="Start Peer", command=self.start_peer)
        self.start_btn.grid(row=0, column=4, padx=(14, 2))
        self.stop_btn = ttk.Button(frame, text="Stop", command=self.stop_peer,
                                   state="disabled")
        self.stop_btn.grid(row=0, column=5, padx=2)
        self.info_var = tk.StringVar(value="Peer is not running")
        ttk.Label(frame, textvariable=self.info_var).grid(
            row=1, column=0, columnspan=6, sticky="w", padx=8, pady=(0, 4))

        # --- Connect to Another Peer ---
        frame = ttk.LabelFrame(self.root, text="Connect to Another Peer")
        frame.pack(fill="x", **pad)
        ttk.Label(frame, text="IP:").grid(row=0, column=0, padx=(8, 2), pady=4)
        self.ip_var = tk.StringVar(value="127.0.0.1")
        self.ip_entry = ttk.Entry(frame, textvariable=self.ip_var, width=18)
        self.ip_entry.grid(row=0, column=1, padx=2)
        ttk.Label(frame, text="Port:").grid(row=0, column=2, padx=(14, 2))
        self.remote_port_var = tk.StringVar(value="5000")
        self.remote_port_entry = ttk.Entry(frame, textvariable=self.remote_port_var,
                                           width=8)
        self.remote_port_entry.grid(row=0, column=3, padx=2)
        self.connect_btn = ttk.Button(frame, text="Connect", command=self.connect_peer)
        self.connect_btn.grid(row=0, column=4, padx=(14, 2))
        self.conn_label = ttk.Label(frame, text="Not connected", foreground="black")
        self.conn_label.grid(row=0, column=5, padx=(14, 8))

        self.set_connect_enabled(False)

        # The bottom parts are packed BEFORE the big middle part, so they keep
        # their space when the window is small. The middle part shrinks instead.
        # --- Status bar ---
        self.status_var = tk.StringVar(value="Ready")
        ttk.Label(self.root, textvariable=self.status_var, relief="sunken",
                  anchor="w").pack(fill="x", side="bottom")

        # --- Send File ---
        frame = ttk.LabelFrame(self.root, text="Send File")
        frame.pack(side="bottom", fill="x", **pad)
        ttk.Button(frame, text="Choose File & Send", command=self.send_file).pack(
            side="right", padx=6, pady=6)

        # --- Send Text ---
        frame = ttk.LabelFrame(self.root, text="Send Text")
        frame.pack(side="bottom", fill="x", **pad)
        self.message_var = tk.StringVar()
        entry = ttk.Entry(frame, textvariable=self.message_var)
        entry.pack(side="left", fill="x", expand=True, padx=(6, 4), pady=6)
        entry.bind("<Return>", lambda event: self.send_text())
        ttk.Button(frame, text="Send", command=self.send_text).pack(
            side="right", padx=(0, 6), pady=6)

        # --- Connected Peers (left) and Messages / Events (right) ---
        body = ttk.Frame(self.root)
        body.pack(fill="both", expand=True, **pad)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        peers_frame = ttk.LabelFrame(body, text="Connected Peers")
        peers_frame.grid(row=0, column=0, sticky="ns", padx=(0, 6))
        # exportselection=False keeps the selection when the focus moves elsewhere
        self.listbox = tk.Listbox(peers_frame, width=34, exportselection=False,
                                  activestyle="none")
        self.listbox.pack(fill="both", expand=True, padx=4, pady=4)

        log_frame = ttk.LabelFrame(body, text="Messages / Events")
        log_frame.grid(row=0, column=1, sticky="nsew")
        self.log_text = ScrolledText(log_frame, wrap="word", state="disabled",
                                     height=10, font="TkFixedFont")
        self.log_text.pack(fill="both", expand=True, padx=4, pady=4)
        self.log_text.tag_configure("system", foreground="#000000")
        self.log_text.tag_configure("error", foreground="#c0392b")
        self.log_text.tag_configure("in", foreground="#FF7700")
        self.log_text.tag_configure("connected", foreground="#137d36")
        self.log_text.tag_configure("out", foreground="#1f5fbf")

    # ------------------------------------------------------------------
    # Log, peer list and thread-safe 
    # ------------------------------------------------------------------

    def add_log(self, text):
        if text.startswith("[ERROR]"):
            tag = "error"
        elif text.startswith("[SYSTEM]") and ("Connected to" in text or " Connected (" in text):
            tag = "Connected"
        elif text.startswith("[SYSTEM]"):
            tag = "system"
        elif text.startswith("You ->"):
            tag = "out"
        else:
            tag = "in"
        self.log_text.configure(state="normal")
        self.log_text.insert("end", text + "\n", tag)
        self.log_text.see("end")
        self.log_text.configure(state="disabled")
        self.status_var.set(text.splitlines()[0] if text else "")

    # Tkinter is not thread-safe. Network threads call these two methods,
    # which only put an event in the queue. The GUI thread reads the queue.
    def post_log(self, text):
        self.events.put(("log", text))

    def post_peers(self):
        self.events.put(("peers", None))

    def poll_events(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "log":
                    self.add_log(value)
                elif kind == "peers":
                    self.refresh_peers()
        except queue.Empty:
            pass
        self.root.after(100, self.poll_events)

    def refresh_peers(self):
        selected = self.selected_peer_id()
        peers = self.node.list_peers() if self.node else []
        self.listbox.delete(0, "end")
        self.peer_ids = []
        for peer in peers:
            self.listbox.insert("end", peer.label())
            self.peer_ids.append(peer.peer_id)
        if selected in self.peer_ids:
            self.listbox.selection_set(self.peer_ids.index(selected))
        if peers:
            self.conn_label.configure(text=f"Connected ({len(peers)})", foreground="#1a7f37")
        else:
            self.conn_label.configure(text="Not connected", foreground="black")

    def selected_peer_id(self):
        selection = self.listbox.curselection()
        if not selection or selection[0] >= len(self.peer_ids):
            return None
        return self.peer_ids[selection[0]]

    # ------------------------------------------------------------------
    # Button handlers
    # ------------------------------------------------------------------

    def start_peer(self):
        name = self.name_var.get().strip()
        if not name:
            self.add_log("[ERROR] Enter a peer name")
            return
        if len(name) > 30:
            self.add_log("[ERROR] Peer name is too long (30 characters at most)")
            return
        try:
            port = validate_port(self.port_var.get())
        except P2PError as error:
            self.add_log(f"[ERROR] {error}")
            return

        node = P2PNode(name, port, on_log=self.post_log, on_peers_changed=self.post_peers)
        try:
            node.start()
        except OSError as error:
            self.add_log(f"[ERROR] Could not start peer: {error.strerror or error}")
            return

        self.node = node
        self.info_var.set(f"{name} | ID: {node.peer_id} | Port: {port}")
        self.start_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.name_entry.configure(state="disabled")
        self.port_entry.configure(state="disabled")
        self.set_connect_enabled(True)

    def set_connect_enabled(self, enabled):
        state = "normal" if enabled else "disabled"
        self.ip_entry.configure(state=state)
        self.remote_port_entry.configure(state=state)
        self.connect_btn.configure(state=state)

    def stop_peer(self):
        if self.node is None:
            return
        self.node.stop()
        self.node = None
        self.info_var.set("Peer is not running")
        self.start_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")
        self.name_entry.configure(state="normal")
        self.port_entry.configure(state="normal")
        self.refresh_peers()

    def run_in_background(self, task, error_prefix):
        """Run a network action in a thread so the window never freezes."""
        def worker():
            try:
                task()
            except Exception as error:
                self.post_log(f"[ERROR] {error_prefix}: {error}")
        threading.Thread(target=worker, daemon=True).start()

    def connect_peer(self):
        node = self.node
        if node is None:
            self.add_log("[ERROR] Start your peer first")
            return
        ip = self.ip_var.get()
        port = self.remote_port_var.get()
        self.run_in_background(lambda: node.connect(ip, port), "Connection failed")

    def send_text(self):
        node = self.node
        if node is None:
            self.add_log("[ERROR] Start your peer first")
            return
        peer_id = self.selected_peer_id()
        if peer_id is None:
            self.add_log("[ERROR] Select a peer first")
            return
        text = self.message_var.get()
        if not text.strip():
            self.add_log("[ERROR] Type a message first")
            return
        self.message_var.set("")
        self.run_in_background(lambda: node.send_text(peer_id, text), "Send failed")

    def send_file(self):
        node = self.node
        if node is None:
            self.add_log("[ERROR] Start your peer first")
            return
        peer_id = self.selected_peer_id()
        if peer_id is None:
            self.add_log("[ERROR] Select a peer first")
            return
        path = filedialog.askopenfilename(title="Choose a file to send")
        if not path:
            return   # the user cancelled
        self.run_in_background(lambda: node.send_file(peer_id, path), "File send failed")

    def on_close(self):
        if self.node is not None:
            self.node.stop()
        self.root.destroy()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
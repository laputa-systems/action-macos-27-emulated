var bound_port = 0
with listener = net.listen("127.0.0.1", 0)? {
  let port = listener.port
  bound_port = port
  with client = net.connect("127.0.0.1", port, timeout: 5s)? {
    client.send(b"ping-from-xsh", timeout: 5s)?
    with peer = listener.accept(timeout: 5s)? {
      let request = peer.recv(64, timeout: 5s)?
      print f"tcp_request={request == b"ping-from-xsh"}"
      peer.send(b"pong-from-xsh", timeout: 5s)?
      let reply = client.recv(64, timeout: 5s)?
      print f"tcp_reply={reply == b"pong-from-xsh"}"
      print f"tcp_bytes={request.len() + reply.len()}"
    }
  }
}
let closed = net.connect("127.0.0.1", bound_port, timeout: 1s)
print f"refused_connects_fail={closed is Err(_)}"

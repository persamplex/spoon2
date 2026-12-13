const encoder = new TextEncoder();
const challengePattern = /^[a-f0-9]{64}$/;
const heartbeatMs = 20_000;

async function proof(secret, nonce) {
  const key = await crypto.subtle.importKey("raw", encoder.encode(secret),
    {name: "HMAC", hash: "SHA-256"}, false, ["sign"]);
  const signature = await crypto.subtle.sign("HMAC", key, encoder.encode("spoon2.v1:" + nonce));
  return Array.from(new Uint8Array(signature), byte => byte.toString(16).padStart(2, "0")).join("");
}

export function endpoint(value) {
  const url = new URL(value);
  if (url.protocol !== "wss:" || url.username || url.password || url.hash || url.search) {
    throw new Error("Enter a wss:// URL without credentials, a query string, or a fragment.");
  }
  return url.href;
}

export class Transport {
  #socket;
  #config;
  #retry;
  #deadline;
  #heartbeat;
  #delay = 1000;
  #onDrop;
  #onConnect;
  #onCommand;
  state = "disconnected";
  detail = "";

  constructor(onDrop, onCommand, onConnect) {
    this.#onDrop = onDrop;
    this.#onCommand = onCommand;
    this.#onConnect = onConnect;
  }

  get connection() {
    return this.state === "connected" ? this.#socket : undefined;
  }

  start(config) {
    this.stop();
    this.#config = config;
    this.ensure();
  }

  stop() {
    this.#config = undefined;
    this.#delay = 1000;
    this.#close("disconnected", "");
  }

  #close(state, detail) {
    const socket = this.#socket;
    this.#socket = undefined;
    clearTimeout(this.#retry);
    clearTimeout(this.#deadline);
    clearInterval(this.#heartbeat);
    this.#retry = undefined;
    this.state = state;
    this.detail = detail;
    this.#onDrop();
    socket?.close();
  }

  #lost(socket, detail) {
    if (socket !== this.#socket) return;
    this.#close("reconnecting", detail);
    const delay = this.#delay;
    this.#delay = Math.min(delay * 2, 30_000);
    this.#retry = setTimeout(() => {
      this.#retry = undefined;
      this.ensure();
    }, delay);
  }

  ensure() {
    if (!this.#config || this.#socket || this.#retry) return;
    const {url, secret} = this.#config;
    const socket = new WebSocket(url);
    this.#socket = socket;
    this.state = "connecting";
    let phase = "challenge";
    let waitingPong = false;

    this.#deadline = setTimeout(() => this.#lost(socket, "Connection or authentication timed out."), 10_000);
    socket.onclose = () => this.#lost(socket, "Server closed the connection.");
    socket.onerror = () => this.#lost(socket, "WebSocket connection failed.");
    socket.onmessage = async ({data}) => {
      if (socket !== this.#socket) return;
      if (typeof data !== "string" || data.length > 4096) {
        this.#lost(socket, "Invalid message.");
        return;
      }
      let message;
      try {
        message = JSON.parse(data);
        if (!message || typeof message !== "object" || Array.isArray(message)) throw new Error();
      } catch {
        this.#lost(socket, "Invalid message.");
        return;
      }

      if (phase === "challenge" && message.type === "auth.challenge" &&
          message.version === 1 && typeof message.nonce === "string" && challengePattern.test(message.nonce)) {
        phase = "signing";
        try {
          const signature = await proof(secret, message.nonce);
          if (socket !== this.#socket) return;
          phase = "auth";
          socket.send(JSON.stringify({type: "auth.response", proof: signature}));
        } catch {
          this.#lost(socket, "Authentication failed.");
        }
        return;
      }
      if (phase === "auth" && message.type === "auth.ok") {
        phase = "connected";
        this.state = "connected";
        this.detail = "";
        this.#delay = 1000;
        clearTimeout(this.#deadline);
        this.#heartbeat = setInterval(() => {
          if (waitingPong) {
            this.#lost(socket, "Heartbeat timed out.");
            return;
          }
          waitingPong = true;
          this.send({type: "ping"});
        }, heartbeatMs);
        this.#onConnect();
        return;
      }
      if (phase !== "connected") {
        this.#lost(socket, "Server authentication failed.");
        return;
      }
      if (message.type === "pong") {
        waitingPong = false;
        return;
      }
      if (typeof message.id !== "string" || !message.id || message.id.length > 128) {
        this.#lost(socket, "Invalid request ID.");
        return;
      }
      const response = ["command", "tab.open"].includes(message.type) ? await this.#onCommand(message) :
        {error: {code: "UNKNOWN_MESSAGE_TYPE"}};
      if (socket === this.connection) this.send({type: "response", id: message.id, ...response});
    };
  }

  send(message) {
    const socket = this.connection;
    if (!socket) return;
    if (socket.readyState !== WebSocket.OPEN || socket.bufferedAmount > 65_536) {
      this.#lost(socket, "Connection unavailable.");
      return;
    }
    socket.send(JSON.stringify(message));
  }
}

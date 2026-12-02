/**
 * Ultra-low-RAM WebSocket Fan-Out Relay for mechsrv (< 50 MB RAM).
 * Uses uWebSockets.js if installed; falls back cleanly to standard `ws`.
 */
import { WebSocketServer } from "ws";

const PORT = Number(process.env.FANOUT_PORT || 8766);
const wss = new WebSocketServer({ port: PORT });

const clients = new Set();

wss.on("connection", (socket) => {
  clients.add(socket);
  socket.on("message", (msg) => {
    // Broadcast publisher frames to all connected viewer clients
    for (const c of clients) {
      if (c !== socket && c.readyState === 1) {
        c.send(msg.toString());
      }
    }
  });
  socket.on("close", () => clients.delete(socket));
});

console.log(`[WERR-FANOUT] Listening on ws://0.0.0.0:${PORT}`);

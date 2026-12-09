import { useEffect, useRef, useState } from 'react';
import { WS_FALLBACK_URL, WS_URL } from '../api/client';

export function useWebSocket(onEvent) {
  const [wsConnected, setWsConnected] = useState(false);
  const onEventRef = useRef(onEvent);

  useEffect(() => {
    onEventRef.current = onEvent;
  }, [onEvent]);

  useEffect(() => {
    let activeSocket = null;
    let reconnectTimeout = null;
    let pingInterval = null;
    let disposed = false;
    let retryDelayMs = 1000;
    let attemptCount = 0;

    const clearTimers = () => {
      if (pingInterval) {
        clearInterval(pingInterval);
        pingInterval = null;
      }
      if (reconnectTimeout) {
        clearTimeout(reconnectTimeout);
        reconnectTimeout = null;
      }
    };

    const scheduleReconnect = () => {
      if (disposed) return;
      if (reconnectTimeout) clearTimeout(reconnectTimeout);
      const delay = retryDelayMs;
      retryDelayMs = Math.min(Math.round(retryDelayMs * 1.8), 8000);
      reconnectTimeout = setTimeout(connectWs, delay);
    };

    const connectWs = () => {
      if (disposed) return;

      const targetUrl = attemptCount % 2 === 0 ? WS_URL : WS_FALLBACK_URL;
      attemptCount += 1;

      let socket;
      try {
        socket = new WebSocket(targetUrl);
      } catch {
        setWsConnected(false);
        scheduleReconnect();
        return;
      }

      activeSocket = socket;

      socket.onopen = () => {
        if (disposed || socket !== activeSocket) {
          try {
            socket.close();
          } catch {
            // Ignore close error on stale socket
          }
          return;
        }
        retryDelayMs = 1000;
        setWsConnected(true);
        if (pingInterval) clearInterval(pingInterval);
        pingInterval = setInterval(() => {
          if (socket.readyState === WebSocket.OPEN) {
            socket.send('ping');
          }
        }, 20000);
      };

      socket.onmessage = (evt) => {
        if (disposed || socket !== activeSocket) return;
        try {
          const payload = JSON.parse(evt.data);
          const eventType = payload.event || payload.type;
          if (eventType === 'PONG') return;
          if (onEventRef.current) {
            onEventRef.current(eventType, payload);
          }
        } catch {
          // Ignore malformed WS message
        }
      };

      socket.onclose = () => {
        if (pingInterval) {
          clearInterval(pingInterval);
          pingInterval = null;
        }
        if (disposed || socket !== activeSocket) return;
        setWsConnected(false);
        scheduleReconnect();
      };

      socket.onerror = () => {
        if (disposed || socket !== activeSocket) return;
        try {
          if (
            socket.readyState === WebSocket.OPEN ||
            socket.readyState === WebSocket.CONNECTING
          ) {
            socket.close();
          }
        } catch {
          // Ignore socket close error
        }
      };
    };

    reconnectTimeout = setTimeout(connectWs, 40);

    return () => {
      disposed = true;
      clearTimers();
      if (activeSocket) {
        const sock = activeSocket;
        activeSocket = null;
        sock.onmessage = null;
        sock.onclose = null;
        sock.onerror = null;
        if (sock.readyState === WebSocket.OPEN) {
          sock.close();
        } else if (sock.readyState === WebSocket.CONNECTING) {
          sock.onopen = () => {
            try {
              sock.close();
            } catch {
              // Ignore
            }
          };
        }
      }
    };
  }, []);

  return { wsConnected };
}

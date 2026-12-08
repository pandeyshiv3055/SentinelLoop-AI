import { useRef, useState } from 'react';
import { MessageSquare, Send, X } from 'lucide-react';

/**
 * Natural-language copilot. Read-only + proposals: it cannot approve alerts
 * or change rules (rule changes become proposals that a manager approves).
 */
export default function CopilotDrawer({ apiBase }) {
  const [open, setOpen] = useState(false);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [messages, setMessages] = useState([]);
  const endRef = useRef(null);

  const send = async () => {
    const text = input.trim();
    if (!text || busy) return;
    const history = messages.map((m) => ({ role: m.role, content: m.content }));
    setMessages((prev) => [...prev, { role: 'user', content: text }]);
    setInput('');
    setBusy(true);
    try {
      const res = await fetch(`${apiBase}/api/copilot/chat`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message: text, history }),
      });
      if (res.status === 503) {
        setMessages((prev) => [
          ...prev,
          { role: 'assistant', content: 'AI features are disabled on this server (AI_ENABLED=false).' },
        ]);
      } else if (!res.ok) {
        throw new Error(`HTTP ${res.status}`);
      } else {
        const data = await res.json();
        setMessages((prev) => [
          ...prev,
          { role: 'assistant', content: data.answer, tools: (data.tool_calls || []).map((c) => c.tool) },
        ]);
      }
    } catch {
      setMessages((prev) => [...prev, { role: 'assistant', content: 'Copilot request failed.' }]);
    } finally {
      setBusy(false);
      setTimeout(() => endRef.current?.scrollIntoView({ behavior: 'smooth' }), 50);
    }
  };

  return (
    <>
      <button
        type="button"
        className="copilot-fab"
        onClick={() => setOpen((v) => !v)}
        aria-label="Toggle AI copilot"
      >
        {open ? <X size={18} /> : <MessageSquare size={18} />}
      </button>
      {open && (
        <div className="copilot-drawer" data-testid="copilot-drawer">
          <div className="copilot-head">AI copilot <small>read-only · proposals need approval</small></div>
          <div className="copilot-body">
            {messages.length === 0 && (
              <p className="copilot-hint">
                Try: &ldquo;Summarize pending incidents&rdquo; or &ldquo;Propose loitering threshold 30s for shift change&rdquo;.
              </p>
            )}
            {messages.map((m, i) => (
              <div key={i} className={`copilot-msg copilot-${m.role}`}>
                {m.content}
                {m.tools && m.tools.length > 0 && (
                  <div className="copilot-tools">tools: {m.tools.join(', ')}</div>
                )}
              </div>
            ))}
            {busy && <div className="copilot-msg copilot-assistant">Thinking…</div>}
            <div ref={endRef} />
          </div>
          <div className="copilot-input-row">
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && send()}
              placeholder="Ask about alerts, rules, policies…"
              disabled={busy}
            />
            <button type="button" onClick={send} disabled={busy} aria-label="Send">
              <Send size={14} />
            </button>
          </div>
        </div>
      )}
    </>
  );
}

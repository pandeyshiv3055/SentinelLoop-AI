import { useEffect, useRef, useState } from 'react';
import { Bot, Send, Sparkles, X } from 'lucide-react';
import { formatRuleLabel } from '../utils/formatters';

const DEFAULT_STARTERS = [
  'Summarize pending incidents',
  'Which camera has the highest false-alarm rate?',
  'Propose loitering threshold 30s for shift change',
];

/**
 * Natural-language copilot slide-over. Read-only + proposals: it cannot approve
 * alerts or change rules directly (rule changes become proposals for manager approval).
 * Supports optional `contextAlert` so users can ask Copilot directly about a specific incident.
 */
export default function CopilotDrawer({
  apiBase,
  open = false,
  onClose,
  contextAlert = null,
  onClearContext,
}) {
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [messages, setMessages] = useState([]);
  const endRef = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => {
      if (e.key === 'Escape') onClose?.();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  const starterPrompts = contextAlert
    ? [
        `Explain Alert #${contextAlert.id} (${formatRuleLabel(contextAlert.rule_type)}) and whether it should be escalated`,
        `Draft a concise manager review note for Alert #${contextAlert.id}`,
        `Which SOP rules apply to Alert #${contextAlert.id}?`,
      ]
    : DEFAULT_STARTERS;

  const sendMessage = async (overrideText) => {
    const text = (overrideText ?? input).trim();
    if (!text || busy) return;
    const history = messages.map((m) => ({ role: m.role, content: m.content }));
    const promptWithContext =
      contextAlert && !text.includes(`#${contextAlert.id}`)
        ? `[Context: Alert #${contextAlert.id}, ${contextAlert.rule_type}, severity ${contextAlert.severity}, summary: "${contextAlert.summary}"]\n${text}`
        : text;

    setMessages((prev) => [...prev, { role: 'user', content: text }]);
    if (!overrideText) setInput('');
    setBusy(true);
    try {
      const res = await fetch(`${apiBase}/api/copilot/chat`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message: promptWithContext, history }),
      });
      if (res.status === 503) {
        setMessages((prev) => [
          ...prev,
          {
            role: 'assistant',
            content: 'AI Copilot is currently disabled on this server (AI_ENABLED=false).',
          },
        ]);
      } else if (!res.ok) {
        throw new Error(`HTTP ${res.status}`);
      } else {
        const data = await res.json();
        setMessages((prev) => [
          ...prev,
          {
            role: 'assistant',
            content: data.answer,
            tools: (data.tool_calls || []).map((c) => c.tool),
          },
        ]);
      }
    } catch {
      setMessages((prev) => [
        ...prev,
        {
          role: 'assistant',
          content: 'Unable to reach AI Copilot right now. Check that the backend server is running.',
        },
      ]);
    } finally {
      setBusy(false);
      setTimeout(() => endRef.current?.scrollIntoView?.({ behavior: 'smooth' }), 50);
    }
  };

  if (!open) return null;

  return (
    <div className="drawer-backdrop" onClick={onClose} role="presentation">
      <aside
        className="copilot-sheet"
        data-testid="copilot-drawer"
        role="dialog"
        aria-label="AI Copilot"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="copilot-sheet-head">
          <div className="copilot-title-group">
            <div className="copilot-avatar">
              <Bot size={16} />
            </div>
            <div>
              <h2>AI Copilot</h2>
              <p>Read-only assistant · rule changes require approval</p>
            </div>
          </div>
          <button
            type="button"
            className="icon-btn-sm"
            onClick={onClose}
            aria-label="Close AI Copilot"
          >
            <X size={16} />
          </button>
        </div>

        {contextAlert && (
          <div className="copilot-context-bar">
            <div className="copilot-context-copy">
              <span className="copilot-context-label">Focused incident</span>
              <strong>
                Alert #{contextAlert.id} · {formatRuleLabel(contextAlert.rule_type)}
              </strong>
            </div>
            {onClearContext && (
              <button
                type="button"
                className="icon-btn-sm"
                onClick={onClearContext}
                title="Clear incident context"
                aria-label="Clear incident context"
              >
                <X size={13} />
              </button>
            )}
          </div>
        )}

        <div className="copilot-sheet-body">
          {messages.length === 0 ? (
            <div className="copilot-empty">
              <Sparkles size={22} />
              <h3>
                {contextAlert
                  ? `Ask about Alert #${contextAlert.id}`
                  : 'Ask about alerts, rules, or SOPs'}
              </h3>
              <p>
                Copilot can summarize pending incidents, inspect false-alarm drift, or draft a rule
                change proposal for your approval.
              </p>
              <div className="prompt-chips">
                {starterPrompts.map((prompt) => (
                  <button
                    key={prompt}
                    type="button"
                    className="prompt-chip"
                    onClick={() => sendMessage(prompt)}
                  >
                    {prompt}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            messages.map((m, i) => (
              <div key={i} className={`copilot-bubble copilot-${m.role}`}>
                <div className="copilot-text">{m.content}</div>
                {m.tools && m.tools.length > 0 && (
                  <div className="copilot-tool-list">
                    {m.tools.map((tool, idx) => (
                      <span key={`${tool}-${idx}`} className="chip-subtle">
                        {tool}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            ))
          )}
          {busy && <div className="copilot-bubble copilot-assistant">Thinking…</div>}
          <div ref={endRef} />
        </div>

        <div className="copilot-sheet-footer">
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && sendMessage()}
            placeholder={
              contextAlert
                ? `Ask about Alert #${contextAlert.id}…`
                : 'Ask a question or propose a rule change…'
            }
            disabled={busy}
            aria-label="Message AI Copilot"
          />
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => sendMessage()}
            disabled={busy || !input.trim()}
            aria-label="Send message"
          >
            <Send size={14} />
          </button>
        </div>
      </aside>
    </div>
  );
}

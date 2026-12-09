import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { getAlerts, reviewAlert } from '../api/client';

export function useAlerts({ onNewAlert, onUserAction } = {}) {
  const [alerts, setAlerts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [aiTriage, setAiTriage] = useState({});
  const [noteDrafts, setNoteDrafts] = useState({});
  const [reviewingIds, setReviewingIds] = useState({});
  const [alertError, setAlertError] = useState('');

  const onNewAlertRef = useRef(onNewAlert);
  useEffect(() => {
    onNewAlertRef.current = onNewAlert;
  }, [onNewAlert]);

  const refreshAlerts = useCallback(async () => {
    try {
      const data = await getAlerts('ALL');
      if (Array.isArray(data)) {
        setAlerts(data);
        setAlertError('');
      }
    } catch {
      // Backend might not be started yet
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const t = setTimeout(refreshAlerts, 0);
    return () => clearTimeout(t);
  }, [refreshAlerts]);

  const handleWsEvent = useCallback((eventType, payload) => {
    if (eventType === 'AI_TRIAGE_READY') {
      if (payload.alert_id && payload.triage) {
        setAiTriage((prev) => ({ ...prev, [payload.alert_id]: payload.triage }));
      }
      return;
    }

    const incoming = payload.alert;
    if (!incoming || !incoming.id) return;

    if (eventType === 'NEW_ALERT') {
      setAlerts((prev) => {
        const exists = prev.some((a) => a.id === incoming.id);
        if (exists) {
          return prev.map((a) => (a.id === incoming.id ? incoming : a));
        }
        return [incoming, ...prev];
      });
      onNewAlertRef.current?.(incoming);
    } else if (eventType === 'ALERT_CLIP_READY' || eventType === 'ALERT_UPDATED') {
      setAlerts((prev) =>
        prev.map((item) => (item.id === incoming.id ? { ...item, ...incoming } : item))
      );
    }
  }, []);

  const setNoteDraft = useCallback((alertId, text) => {
    setNoteDrafts((prev) => ({ ...prev, [alertId]: text }));
  }, []);

  const submitDecision = useCallback(
    async (alertId, decision) => {
      onUserAction?.();
      setReviewingIds((prev) => ({ ...prev, [alertId]: true }));
      setAlertError('');
      try {
        const note = (noteDrafts[alertId] || '').trim();
        const updated = await reviewAlert(alertId, {
          decision,
          manager_note: note || null,
        });
        setAlerts((prev) => prev.map((a) => (a.id === alertId ? updated : a)));
        setNoteDrafts((prev) => {
          const next = { ...prev };
          delete next[alertId];
          return next;
        });
        return updated;
      } catch (err) {
        setAlertError(err.message || 'Unable to save review decision.');
        return null;
      } finally {
        setReviewingIds((prev) => ({ ...prev, [alertId]: false }));
      }
    },
    [noteDrafts, onUserAction]
  );

  const counts = useMemo(() => {
    let pending = 0;
    let approved = 0;
    let disapproved = 0;
    for (const a of alerts) {
      if (a.status === 'PENDING') pending += 1;
      else if (a.status === 'APPROVED') approved += 1;
      else if (a.status === 'DISAPPROVED') disapproved += 1;
    }
    return {
      PENDING: pending,
      APPROVED: approved,
      DISAPPROVED: disapproved,
      ALL: alerts.length,
    };
  }, [alerts]);

  return {
    alerts,
    loading,
    counts,
    aiTriage,
    setAiTriage,
    noteDrafts,
    setNoteDraft,
    reviewingIds,
    alertError,
    setAlertError,
    refreshAlerts,
    handleWsEvent,
    submitDecision,
  };
}

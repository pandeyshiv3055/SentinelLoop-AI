import { useCallback, useEffect, useRef, useState } from 'react';

export function useAudioChime() {
  const [audioMuted, setAudioMuted] = useState(false);
  const [snoozeUntil, setSnoozeUntil] = useState(null); // timestamp ms or null
  const [nowMs, setNowMs] = useState(() => Date.now());

  const audioCtxRef = useRef(null);
  const silencedRef = useRef(false);

  const isSnoozed = Boolean(snoozeUntil && snoozeUntil > nowMs);
  const snoozeRemainingMin = isSnoozed ? Math.max(1, Math.ceil((snoozeUntil - nowMs) / 60000)) : 0;
  const isSilenced = audioMuted || isSnoozed;

  useEffect(() => {
    silencedRef.current = isSilenced;
  }, [isSilenced]);

  useEffect(() => {
    if (!snoozeUntil) return undefined;
    const timer = setInterval(() => {
      const current = Date.now();
      setNowMs(current);
      if (current >= snoozeUntil) {
        setSnoozeUntil(null);
      }
    }, 15000);
    return () => clearInterval(timer);
  }, [snoozeUntil]);

  const unlockAudioContext = useCallback(() => {
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return null;
      if (!audioCtxRef.current) {
        audioCtxRef.current = new AudioCtx();
      }
      if (audioCtxRef.current.state === 'suspended') {
        audioCtxRef.current.resume();
      }
      return audioCtxRef.current;
    } catch {
      return null;
    }
  }, []);

  const playChime = useCallback(() => {
    if (silencedRef.current) return;
    try {
      const ctx = unlockAudioContext();
      if (!ctx) return;

      const now = ctx.currentTime;
      const gainNode = ctx.createGain();
      gainNode.connect(ctx.destination);
      gainNode.gain.setValueAtTime(0.001, now);
      gainNode.gain.exponentialRampToValueAtTime(0.11, now + 0.02);
      gainNode.gain.exponentialRampToValueAtTime(0.0001, now + 0.34);

      const osc = ctx.createOscillator();
      osc.type = 'sine';
      osc.frequency.setValueAtTime(880, now);
      osc.frequency.setValueAtTime(1174.66, now + 0.12);
      osc.connect(gainNode);

      osc.start(now);
      osc.stop(now + 0.35);
    } catch {
      // Ignore browser autoplay restrictions prior to user gesture
    }
  }, [unlockAudioContext]);

  const toggleMute = useCallback(() => {
    unlockAudioContext();
    setSnoozeUntil(null);
    setAudioMuted((prev) => !prev);
  }, [unlockAudioContext]);

  const snoozeForMinutes = useCallback(
    (minutes) => {
      unlockAudioContext();
      setAudioMuted(false);
      const target = Date.now() + minutes * 60 * 1000;
      setNowMs(Date.now());
      setSnoozeUntil(target);
    },
    [unlockAudioContext]
  );

  const clearSilence = useCallback(() => {
    unlockAudioContext();
    setAudioMuted(false);
    setSnoozeUntil(null);
  }, [unlockAudioContext]);

  return {
    audioMuted,
    isSnoozed,
    isSilenced,
    snoozeRemainingMin,
    toggleMute,
    snoozeForMinutes,
    clearSilence,
    unlockAudioContext,
    playChime,
  };
}

import { useCallback, useEffect, useRef, useState } from 'react';

export function useAudioChime() {
  const [audioMuted, setAudioMuted] = useState(false);
  const audioCtxRef = useRef(null);
  const audioMutedRef = useRef(audioMuted);

  useEffect(() => {
    audioMutedRef.current = audioMuted;
  }, [audioMuted]);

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
    if (audioMutedRef.current) return;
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
    setAudioMuted((prev) => !prev);
  }, [unlockAudioContext]);

  return { audioMuted, toggleMute, unlockAudioContext, playChime };
}

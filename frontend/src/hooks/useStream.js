import { useCallback, useEffect, useRef, useState } from 'react';
import { getRules, getStreamStatus, startStream, stopStream, uploadVideoFile } from '../api/client';

const DEFAULT_RULES = {
  loiter_seconds: 10,
  unattended_seconds: 8,
  unattended_distance_px: 180,
  zone_consecutive_frames: 5,
  cooldown_seconds: 20,
  restricted_zone: [],
  enabled_rules: {},
};

export function useStream({ onUserAction } = {}) {
  const [streamStatus, setStreamStatus] = useState({
    running: false,
    source: '',
    fps: 0,
    active_tracks: 0,
    loiter_seconds: 10,
    error: null,
  });
  const [rules, setRules] = useState(DEFAULT_RULES);
  const [streamSession, setStreamSession] = useState(1);
  const [feedMounted, setFeedMounted] = useState(false);
  const [streamActionBusy, setStreamActionBusy] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadedFile, setUploadedFile] = useState({ path: '', name: '' });
  const [streamError, setStreamError] = useState('');

  const stoppingRef = useRef(false);

  const refreshRules = useCallback(async () => {
    try {
      const data = await getRules();
      if (data) setRules(data);
    } catch {
      // Keep defaults when backend is offline
    }
  }, []);

  const refreshStatus = useCallback(async () => {
    if (stoppingRef.current) return;
    try {
      const data = await getStreamStatus();
      if (stoppingRef.current || !data) return;
      setStreamStatus(data);
      setFeedMounted(Boolean(data.running || data.error));
      if (data.error) {
        setStreamError(data.error);
      }
    } catch {
      // Ignore transient polling failures
    }
  }, []);

  useEffect(() => {
    const initial = setTimeout(() => {
      refreshStatus();
      refreshRules();
    }, 0);
    const interval = setInterval(refreshStatus, 2000);
    return () => {
      clearTimeout(initial);
      clearInterval(interval);
    };
  }, [refreshStatus, refreshRules]);

  const uploadVideo = useCallback(
    async (file) => {
      if (!file) return null;
      onUserAction?.();
      setStreamError('');
      setUploading(true);
      try {
        const data = await uploadVideoFile(file);
        const result = {
          path: data.file_path,
          name: data.filename || file.name,
        };
        setUploadedFile(result);
        return result;
      } catch (err) {
        setStreamError(err.message || 'Unable to upload video file.');
        return null;
      } finally {
        setUploading(false);
      }
    },
    [onUserAction]
  );

  const start = useCallback(
    async ({ source, loiterSeconds, restrictedZone = null }) => {
      onUserAction?.();
      setStreamError('');
      setStreamActionBusy(true);
      try {
        const data = await startStream({
          source,
          loiter_seconds: Number(loiterSeconds) || 10,
          restricted_zone:
            Array.isArray(restrictedZone) && restrictedZone.length >= 3
              ? restrictedZone
              : null,
        });
        stoppingRef.current = false;
        setStreamSession((s) => s + 1);
        setStreamStatus(data);
        setFeedMounted(true);
        return true;
      } catch (err) {
        setStreamError(err.message || 'Could not start monitoring.');
        return false;
      } finally {
        setStreamActionBusy(false);
      }
    },
    [onUserAction]
  );

  const stop = useCallback(async () => {
    onUserAction?.();
    setStreamError('');
    stoppingRef.current = true;
    // Unmount MJPEG <img> immediately to release the open HTTP stream socket before POST /api/stream/stop
    setFeedMounted(false);
    setStreamStatus((prev) => ({
      ...prev,
      running: false,
      fps: 0,
      active_tracks: 0,
      error: null,
    }));
    setStreamActionBusy(true);
    try {
      const data = await stopStream();
      if (data) {
        setStreamStatus(data);
        setFeedMounted(false);
      }
    } catch (err) {
      setStreamError(err.message || 'Failed stopping video stream.');
    } finally {
      stoppingRef.current = false;
      setStreamActionBusy(false);
    }
  }, [onUserAction]);

  return {
    streamStatus,
    rules,
    streamSession,
    feedMounted,
    streamActionBusy,
    uploading,
    uploadedFile,
    streamError,
    setStreamError,
    uploadVideo,
    start,
    stop,
    refreshRules,
    refreshStatus,
  };
}

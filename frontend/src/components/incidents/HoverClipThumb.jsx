import { useState } from 'react';
import { Play } from 'lucide-react';
import { resolveMediaUrl } from '../../api/client';

/**
 * Frigate-style hover video preview thumbnail.
 * Renders a lightweight lazy-loaded JPEG by default and mounts a silent muted
 * video preview only while hovered so HTTP/1.1 sockets are never starved.
 */
export default function HoverClipThumb({ thumbnailUrl, clipUrl, className = 'row-thumb', showPlayBadge = false }) {
  const [hovered, setHovered] = useState(false);
  const thumbSrc = resolveMediaUrl(thumbnailUrl);
  const clipSrc = resolveMediaUrl(clipUrl);

  return (
    <div
      className={`hover-thumb-wrap ${className}`}
      onMouseEnter={() => {
        if (clipSrc) setHovered(true);
      }}
      onMouseLeave={() => setHovered(false)}
    >
      {hovered && clipSrc ? (
        <video
          className="hover-thumb-media"
          src={clipSrc}
          poster={thumbSrc}
          autoPlay
          muted
          loop
          playsInline
        />
      ) : (
        <img className="hover-thumb-media" src={thumbSrc} alt="" loading="lazy" />
      )}
      {showPlayBadge && clipSrc && !hovered && (
        <span className="hover-play-badge" aria-hidden="true">
          <Play size={11} />
        </span>
      )}
    </div>
  );
}

"use client";
import { useState, type ReactNode, type Ref } from "react";

type Props = { kind: string; src: string; at?: number; poster?: string; keep?: boolean; help: ReactNode; ref?: Ref<HTMLVideoElement & HTMLAudioElement> };

/** A video or audio player that says so when the browser can't play the format. */
export function Player({ kind, src, at, poster, keep, help, ref }: Props) {
  const [unplayable, setUnplayable] = useState(false);
  const Tag = kind === "video" ? "video" : "audio";
  return (
    <>
      <Tag ref={ref} controls preload="metadata" src={src} poster={kind === "video" ? poster : undefined} controlsList={keep ? "nodownload" : undefined}
        onLoadedMetadata={(e: React.SyntheticEvent<HTMLMediaElement>) => {
          const el = e.currentTarget;
          if (at) el.currentTime = at;
          // Chrome plays only the sound of a video whose picture it can't decode.
          if (el instanceof HTMLVideoElement && el.videoWidth === 0) setUnplayable(true);
        }}
        onError={() => setUnplayable(true)} />
      {unplayable && <p className="hint" role="status">{help}</p>}
    </>
  );
}

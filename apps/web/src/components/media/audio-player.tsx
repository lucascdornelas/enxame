"use client";

import { DownloadIcon, Loader2Icon, PauseIcon, PlayIcon, Volume2Icon } from "lucide-react";
import React, { useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { useI18n } from "@/i18n/context";
import { formatAudioDuration, getFileNameFromUrl } from "@/lib/media";
import { cn } from "@/lib/utils";

export interface AudioPlayerProps {
  src: string;
  variant?: "inbound" | "outbound" | "pilot";
  className?: string;
  title?: string;
}

const PLAYBACK_SPEEDS: (1 | 1.5 | 2)[] = [1, 1.5, 2];

export function AudioPlayer({
  src,
  variant = "inbound",
  className,
  title,
}: AudioPlayerProps) {
  const { t } = useI18n();
  const audioRef = useRef<HTMLAudioElement | null>(null);

  const [isPlaying, setIsPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [playbackRate, setPlaybackRate] = useState<1 | 1.5 | 2>(1);
  const [isLoading, setIsLoading] = useState(false);
  const [hasError, setHasError] = useState(false);

  const displayName = title || getFileNameFromUrl(src, "audio-message");

  function togglePlay() {
    const audio = audioRef.current;
    if (!audio) return;

    if (isPlaying) {
      audio.pause();
    } else {
      audio.play().catch(() => {
        setIsPlaying(false);
      });
    }
  }

  function syncDuration() {
    if (audioRef.current && Number.isFinite(audioRef.current.duration)) {
      setDuration(audioRef.current.duration);
    }
  }

  function handleSeek(e: React.ChangeEvent<HTMLInputElement>) {
    const nextTime = Number.parseFloat(e.target.value);
    setCurrentTime(nextTime);
    if (audioRef.current) {
      audioRef.current.currentTime = nextTime;
    }
  }

  function handleSpeedCycle() {
    const currentIndex = PLAYBACK_SPEEDS.indexOf(playbackRate);
    const nextSpeed = PLAYBACK_SPEEDS[(currentIndex + 1) % PLAYBACK_SPEEDS.length];
    setPlaybackRate(nextSpeed);
    if (audioRef.current) {
      audioRef.current.playbackRate = nextSpeed;
    }
  }

  const progressPercent = duration > 0 ? Math.min(100, (currentTime / duration) * 100) : 0;

  const isOutbound = variant === "outbound";
  const isPilot = variant === "pilot";

  return (
    <div
      data-slot="audio-player"
      className={cn(
        "flex flex-col gap-2 p-2.5 rounded-xl border text-xs max-w-sm w-full transition-colors",
        isOutbound
          ? "bg-primary/95 text-primary-foreground border-primary-foreground/20"
          : isPilot
            ? "bg-amber-500/10 text-amber-950 dark:text-amber-100 border-amber-500/30"
            : "bg-muted/80 text-foreground border-border/60",
        className,
      )}
    >
      <audio
        ref={audioRef}
        src={src}
        preload="metadata"
        onPlay={() => setIsPlaying(true)}
        onPause={() => setIsPlaying(false)}
        onTimeUpdate={() => {
          if (audioRef.current) setCurrentTime(audioRef.current.currentTime);
        }}
        onLoadedMetadata={() => {
          syncDuration();
          setIsLoading(false);
        }}
        onDurationChange={syncDuration}
        onEnded={() => {
          setIsPlaying(false);
          if (audioRef.current) audioRef.current.currentTime = 0;
          setCurrentTime(0);
        }}
        onWaiting={() => setIsLoading(true)}
        onCanPlay={() => setIsLoading(false)}
        onError={() => {
          setIsLoading(false);
          setHasError(true);
        }}
      />

      <div className="flex items-center justify-between gap-2 min-w-0">
        <div className="flex items-center gap-1.5 min-w-0">
          <Volume2Icon className="size-3.5 shrink-0 opacity-70" />
          <span className="truncate font-mono text-[0.68rem] opacity-90 font-medium">
            {displayName}
          </span>
        </div>

        <a
          href={src}
          download={displayName}
          target="_blank"
          rel="noopener noreferrer"
          title={t("threads.download")}
          className={cn(
            "p-1 rounded-md opacity-70 hover:opacity-100 transition-opacity",
            isOutbound ? "hover:bg-primary-foreground/20" : "hover:bg-foreground/10",
          )}
        >
          <DownloadIcon className="size-3.5" />
          <span className="sr-only">{t("threads.download")}</span>
        </a>
      </div>

      <div className="flex items-center gap-2">
        {/* Play/Pause Button */}
        <Button
          type="button"
          size="icon-sm"
          variant="ghost"
          disabled={hasError}
          onClick={togglePlay}
          aria-label={isPlaying ? t("threads.audioPause") : t("threads.audioPlay")}
          className={cn(
            "size-8 rounded-full shrink-0 shadow-xs",
            isOutbound
              ? "bg-primary-foreground text-primary hover:bg-primary-foreground/90"
              : isPilot
                ? "bg-amber-600 text-white hover:bg-amber-700"
                : "bg-primary text-primary-foreground hover:bg-primary/90",
          )}
        >
          {isLoading ? (
            <Loader2Icon className="size-4 animate-spin" />
          ) : isPlaying ? (
            <PauseIcon className="size-4 fill-current" />
          ) : (
            <PlayIcon className="size-4 fill-current translate-x-0.5" />
          )}
        </Button>

        {/* Scrubber and time */}
        <div className="flex-1 flex flex-col gap-1 min-w-0">
          <div className="relative w-full flex items-center h-4">
            {/* Progress track */}
            <div
              className={cn(
                "absolute inset-x-0 h-1.5 rounded-full overflow-hidden",
                isOutbound
                  ? "bg-primary-foreground/25"
                  : isPilot
                    ? "bg-amber-900/20 dark:bg-amber-100/20"
                    : "bg-foreground/15",
              )}
            >
              <div
                className={cn(
                  "h-full rounded-full transition-all duration-75",
                  isOutbound
                    ? "bg-primary-foreground"
                    : isPilot
                      ? "bg-amber-600 dark:bg-amber-400"
                      : "bg-primary",
                )}
                style={{ width: `${progressPercent}%` }}
              />
            </div>

            {/* Input range overlay */}
            <input
              type="range"
              min={0}
              max={duration > 0 ? duration : 100}
              step="0.05"
              value={currentTime}
              onChange={handleSeek}
              disabled={hasError || duration === 0}
              className="absolute inset-x-0 w-full h-4 opacity-0 cursor-pointer disabled:cursor-not-allowed"
              aria-label="Audio seeker"
            />
          </div>

          <div className="flex items-center justify-between text-[0.65rem] font-mono opacity-80 select-none">
            <span>{formatAudioDuration(currentTime)}</span>
            <span>{formatAudioDuration(duration)}</span>
          </div>
        </div>

        {/* Speed toggle button */}
        <Button
          type="button"
          size="sm"
          variant="ghost"
          onClick={handleSpeedCycle}
          disabled={hasError}
          title={t("threads.audioSpeed", { speed: String(playbackRate) })}
          className={cn(
            "h-6 px-1.5 text-[0.65rem] font-mono font-semibold rounded-md shrink-0",
            isOutbound
              ? "hover:bg-primary-foreground/20 text-primary-foreground"
              : isPilot
                ? "hover:bg-amber-900/15 text-amber-900 dark:text-amber-200"
                : "hover:bg-foreground/10 text-foreground",
          )}
        >
          {playbackRate}x
        </Button>
      </div>

      {hasError && (
        <div className="text-[0.65rem] text-destructive font-medium px-1">
          {t("threads.audioFailed")}
        </div>
      )}
    </div>
  );
}

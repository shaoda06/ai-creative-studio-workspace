import { AudioPreviewButton } from './AudioPreviewButton';
import { PointerTooltip } from './PointerTooltip';
import './AudioReferenceCard.css';

export function formatAudioDuration(duration: number | null) {
  if (duration === null) return '未取得';
  const centiseconds = Math.round(duration * 100);
  const minutes = Math.floor(centiseconds / 6000);
  const seconds = ((centiseconds % 6000) / 100).toFixed(2);
  return minutes ? `${minutes}分${seconds.padStart(5, '0')}秒` : `${seconds}秒`;
}

export function AudioReferenceCard({name,duration,playing,progress,onPlay}: {
  name:string; duration:number|null; playing:boolean; progress:number; onPlay:()=>void;
}) {
  return <article className="audio-reference-card" aria-label={name}>
    <div className="audio-reference-card-heading">
      <PointerTooltip text={name}><h3>{name}</h3></PointerTooltip>
      <AudioPreviewButton name={name} enabled playing={playing} progress={progress} onClick={onPlay} />
    </div>
    <span className="audio-reference-card-duration">时长：{formatAudioDuration(duration)}</span>
  </article>;
}

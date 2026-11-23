import { Link } from 'react-router-dom';
import { PointerTooltip } from './PointerTooltip';
import { useContext, useId, useState } from 'react';
import type { ReactNode } from 'react';
import type { FileItem, RecordData } from '../api';
import { PreviewContext, Rich } from '../components';
import { FileActions } from './FileActions';
import { FullscreenImage } from './FullscreenImage';
import { FullscreenVideo, ReleaseFilmPlayer } from './ReleaseFilms';

const commonAspects = [[1, 1], [5, 4], [4, 3], [3, 2], [16, 10], [16, 9], [2, 1], [21, 9]];

export function commonMediaAspect(width: number, height: number) {
  const ratio = Math.max(width, height) / Math.min(width, height);
  const distance = ([w, h]: number[]) => Math.abs(Math.log(ratio / (w / h)));
  const [w, h] = commonAspects.reduce((closest, aspect) => distance(aspect) < distance(closest) ? aspect : closest);
  return width >= height ? `${w}:${h}` : `${h}:${w}`;
}

export function AssetMediaCard({ title, item, revision, formal = false, compact = false, entry = false, entryNote, hideTitle = false, previewLayout, fullscreenPreview = false, showPreviewCaption = true, showFileActions = true, showVersion = true, showAspectRatio = false, aspectRatio, to, badge, titleActions, onDetails, selection, children }: { title: string; item: RecordData; revision: number; formal?: boolean; compact?: boolean; entry?: boolean; entryNote?: string; hideTitle?: boolean; previewLayout?: 'fixed' | 'fill'; fullscreenPreview?: boolean; showPreviewCaption?: boolean; showFileActions?: boolean; showVersion?: boolean; showAspectRatio?: boolean; aspectRatio?: number | 'natural'; to?: string; badge?: { label: string; tone: 'blue' | 'green' }; titleActions?: ReactNode; onDetails?: () => void; selection?: { selected: boolean; onSelect: () => void; disabled?: boolean }; children?: ReactNode }) {
  const preview = useContext(PreviewContext);
  const badgeId = useId();
  const [dimensions, setDimensions] = useState<[number, number]>();
  const [fullscreen, setFullscreen] = useState(false);
  const recordLink = item.recordUrl ? <a href={item.recordUrl} onClick={event => {
        event.preventDefault();
        preview({ kind: 'markdown', name: item.generation || '生成记录', key: decodeURIComponent(item.recordUrl.split('/files/')[1]), url: item.recordUrl });
      }}>{formal ? '生成记录' : item.generation}</a> : null;
  const version = formal ? item.version?.match(/v\d+(?:\.\d+)*/i)?.[0] : item.version || item.media?.key.match(/(?:候选|草稿)-(v\d+(?:\.\d+)*)/i)?.[1];
  const linked = entry && to;
  const linkedActions = linked && !!(titleActions || children);
  const Cover = linked ? 'div' : 'button';
  const fixedRatioStyle = typeof aspectRatio === 'number' ? { aspectRatio, height: 'auto' } : undefined;
  const naturalRatio = aspectRatio === 'natural';
  const imageStyle = naturalRatio ? { height: 'auto', maxHeight: 'none' } : fixedRatioStyle && { maxHeight: 'none' };
  const media: FileItem | undefined = item.media;
  const isVideo = media?.kind === 'video';
  const opensFullscreen = fullscreenPreview || !!selection;
  const thumbnail = media?.thumbnailUrl;
  const originalDimensions = media?.originalDimensions;
  const size = originalDimensions ?? dimensions;
  const shownDimensions = size ? size.join(' × ') : thumbnail ? '未取得' : '读取中';
  const dimensionCaption = <><span className="field-label">{showAspectRatio ? '尺寸和比例：' : '尺寸：'}</span>{shownDimensions}
    {showAspectRatio && size && ` · ${commonMediaAspect(...size)}`}</>;
  const className = `asset-media-card${compact ? ' asset-media-card-compact' : ''}${entry ? ' asset-media-card-entry' : ''}${linkedActions ? ' asset-media-card-linked-actions' : ''}${selection ? ' asset-media-card-selectable' : ''}${previewLayout === 'fill' ? ' asset-media-card-fill' : ''}`;
  const selectionButton = selection && <button type="button" className="asset-media-card-select"
    aria-label={`选择${title}`} aria-pressed={selection.selected} disabled={selection.disabled || !media?.url} onClick={selection.onSelect}>
    {selection.selected ? <span aria-hidden="true">✓</span> : '选择'}
  </button>;
  const content = <>
    {(!hideTitle || selection || badge) && (titleActions || selection || badge ? <div className="asset-media-card-heading">
      {!hideTitle && <PointerTooltip text={title}><h3>{linkedActions ? <Link to={to!} aria-label={title} aria-describedby={badge ? badgeId : undefined} className="asset-media-card-title-link">{title}</Link> : title}</h3></PointerTooltip>}
      {badge && <span id={badgeId} className={`status-badge status-${badge.tone}`}>{badge.label}</span>}
      {(titleActions || selection) && <div className="asset-media-card-title-actions">{titleActions}{selectionButton}</div>}
    </div> : <PointerTooltip text={title}><h3>{title}</h3></PointerTooltip>)}
    <div className="asset-media-item">
      {previewLayout && isVideo ? <div className="cover">
        <ReleaseFilmPlayer key={media.url} item={media} contained />
      </div> : item.media ? <Cover style={naturalRatio ? { height: 'auto' } : fixedRatioStyle} className="cover" aria-label={opensFullscreen ? isVideo ? `全屏播放${title}` : `查看${title}大图` : undefined}
        onClick={linked ? undefined : opensFullscreen ? () => setFullscreen(true) : () => preview(item.media)}><img style={imageStyle} className="reference" loading="lazy" src={thumbnail || item.media.url + `?v=${revision}`} alt={item.media.name} onLoad={compact || entry || thumbnail || originalDimensions ? undefined : event => {
        const { naturalWidth: width, naturalHeight: height } = event.currentTarget;
        setDimensions([width, height]);
      }} /></Cover> : <div style={fixedRatioStyle} className="cover asset-media-placeholder">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="2" /><circle cx="8" cy="8" r="1.5" /><path d="m3 17 6-6 4 4 3-3 5 5" /></svg>
        <span>{item.emptyLabel || '已登记，图片文件缺失。'}</span>
      </div>}
      {!entry && <>
      {previewLayout ? showPreviewCaption && <p className={`asset-media-field asset-media-preview-caption${isVideo ? '' : ' asset-media-dimensions'}`} title={isVideo ? media.name : undefined} aria-hidden={!media}>
        {isVideo ? media.name : media && dimensionCaption}
      </p> : !compact && media && <p className="asset-media-field asset-media-dimensions">{dimensionCaption}</p>}
      {showFileActions && !compact && item.media && !onDetails && <div className="asset-media-field file-entry-main"><span className="field-label">文件：</span><FileActions url={item.media.url} /></div>}
      {showVersion && version ? <p className="asset-media-field"><span className="field-label">{compact ? '资源版本' : formal ? '采用版本' : '版本'}：</span>{version}</p> : null}
      {!compact && <>
      {Object.entries(item).filter(([key, content]) => key.endsWith('Html') && !['fileCheckHtml', 'visionScopeHtml', 'visionFindingsHtml'].includes(key) && (!formal || key === 'statusHtml') && typeof content === 'string' && content).map(([key, content]) => <div key={key} className="asset-media-html-field"><p className="field-label">{({ statusHtml: '状态', sourceHtml: '来源', userHtml: '用户决定', userReasonHtml: '原因与依据', agentHtml: '历史初审', technicalHtml: '技术审查', contentHtml: '内容审查', contentFindingsHtml: '审查发现', versionHtml: '采用版本' } as Record<string, string>)[key] || key.replace('Html', '')}：</p><Rich html={String(content)} /></div>)}
      {(formal ? ['scope'] : ['scope', 'retentionPurpose', 'pendingLabel', 'userState']).map(key => item[key] && <p key={key} className={`asset-media-field${key === 'scope' ? ' asset-media-scope' : ''}`}><span className="field-label">{({ scope: '适用范围', retentionPurpose: '留存用途', pendingLabel: '留存状态', userState: '用户决定' } as Record<string, string>)[key]}：</span>{item[key]}</p>)}
      {!formal && item.generation && <p className="asset-media-field"><span className="field-label">生成记录：</span>{recordLink || item.generation}</p>}
      {((formal && recordLink) || onDetails) && <div className="asset-media-footer">{formal && recordLink}{onDetails && <button className="asset-media-details" onClick={onDetails}>查看详情</button>}</div>}
      </>}
      </>}
    </div>
    {entry && entryNote && <p className="asset-media-field muted">{entryNote}</p>}
    {children && (linkedActions ? <div className="asset-media-card-linked-content">{children}</div> : children)}
  </>;
  if (linked && !linkedActions) return <Link className={`${className} asset-media-card-link`} to={to!} aria-label={title} aria-describedby={badge ? badgeId : undefined}>{content}</Link>;
  return <article className={linked && children ? `${className} asset-media-card-link` : className} aria-label={hideTitle ? title : undefined}
    onContextMenu={fullscreenPreview && media?.url && !fullscreen ? event => {
      event.preventDefault();
      event.currentTarget.querySelector('video')?.pause();
      setFullscreen(true);
    } : undefined}>
    {content}
    {fullscreen && media?.url && (isVideo ? <FullscreenVideo title={title} item={media} hideDownload={!!previewLayout} close={() => setFullscreen(false)} />
      : <FullscreenImage title={title} src={media.url} alt={title} close={() => setFullscreen(false)} />)}
  </article>;
}

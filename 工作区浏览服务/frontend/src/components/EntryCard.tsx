import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import type { ProjectArchive } from '../api';
import './EntryCard.css';

export function EntryCard({ to, title, description, details, icon, compact = false }: {
  to?: string; title: string; description?: string; details?: ReactNode; icon?: ReactNode; compact?: boolean;
}) {
  const className = `project-card${compact ? ' project-card-compact' : ''}`;
  const content = <>
    {icon && <span className="project-icon">{icon}</span>}
    <h3>{title}</h3>
    {(description || to) && <p>{description}{to && <span>→</span>}</p>}
    {details && <dl className="entry-card-details">{details}</dl>}
  </>;
  return to ? <Link className={className} to={to}>{content}</Link> : <article className={className}>{content}</article>;
}

export function ArchivedProjectCard({ title, archive }: { title: string; archive: ProjectArchive }) {
  const date = new Date(archive.archivedAt);
  const archivedAt = Number.isNaN(date.getTime()) ? archive.archivedAt : date.toLocaleString('zh-CN', {
    year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
  });
  const cleanup = archive.diskCleanup;
  const bytes = cleanup?.releasedBytes ?? 0;
  const released = Math.abs(bytes) >= 1024 ** 3 ? `${(bytes / 1024 ** 3).toFixed(2)} GiB`
    : Math.abs(bytes) >= 1024 ** 2 ? `${(bytes / 1024 ** 2).toFixed(2)} MiB` : `${bytes.toLocaleString('zh-CN')} 字节`;
  return <EntryCard title={title} details={<>
    <dt>归档原因</dt><dd>{archive.reason}</dd>
    <dt>归档时间</dt><dd><time dateTime={archive.archivedAt}>{archivedAt}</time></dd>
    <dt>腾盘状态</dt><dd>{cleanup ? '已腾盘' : '未腾盘'}</dd>
    {cleanup && <>
      <dt>实际释放</dt><dd>{released}</dd>
      <dt className="entry-card-path">百度网盘找回路径</dt><dd className="entry-card-path">{cleanup.restorePath || '未登记'}</dd>
    </>}
  </>} />;
}

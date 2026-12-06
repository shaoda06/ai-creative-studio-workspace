import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import './EntryCard.css';

export function EntryCard({ to, title, description, icon, compact = false }: { to?: string; title: string; description: string; icon?: ReactNode; compact?: boolean }) {
  const className = `project-card${compact ? ' project-card-compact' : ''}`;
  const content = <>
    {icon && <span className="project-icon">{icon}</span>}
    <h3>{title}</h3>
    <p>{description}{to && <span>→</span>}</p>
  </>;
  return to ? <Link className={className} to={to}>{content}</Link> : <article className={className}>{content}</article>;
}

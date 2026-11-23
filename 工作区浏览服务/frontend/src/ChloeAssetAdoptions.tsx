import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { get } from './api';
import { Result } from './components';
import { useChloeScope } from './chloeScope';

type Evidence = { version: string; via: string[]; purpose: string };
type AdoptedWork = { work: string; evidence: Evidence[] };
type AdoptedAsset = { id: string; name: string; kind: string; query: string; evidence: Evidence[] };

export function adoptionCaption(count?: number) {
  if (count === undefined) return undefined;
  return count === 0 ? '暂无正式采用记录' : `被 ${count} 条作品采用`;
}

export function ChloeAssetAdoptions({ asset, work }: { asset: string; work?: never } | { work: string; asset?: never }) {
  const { api, page } = useChloeScope();
  const [expanded, setExpanded] = useState(false);
  const params = new URLSearchParams(work ? { work } : { asset: asset! });
  const query = useQuery({
    queryKey: ['chloe-asset-adoptions', api, work, asset],
    queryFn: ({ signal }) => get<(AdoptedWork | AdoptedAsset)[]>(`${api}/asset-adoptions?${params}`, signal),
    enabled: expanded,
  });
  return <details className="chloe-asset-adoptions" onToggle={event => setExpanded(event.currentTarget.open)}>
    <summary>{work ? '正式采用的公用素材' : '采用该素材的作品'}</summary>
    {expanded && <>
      <Result loading={query.isPending} error={query.error} retry={query.refetch} retrying={query.isFetching} />
      {query.data && (query.data.length ? <ul>
        {query.data.map(item => <li key={'work' in item ? item.work : item.id}>
          {'work' in item
            ? <Link to={`${page}?${new URLSearchParams({ section: 'production', video: item.work })}`}>{item.work}</Link>
            : <><Link to={`${page}?${item.query}`}>{item.id} · {item.name}</Link> <span className="muted">{item.kind}</span></>}
          <ul className="muted">{item.evidence.map(({ version, via, purpose }) =>
            <li key={JSON.stringify([version, via, purpose])}>
              {purpose} · {via.length ? `经 ${via.join(' → ')}` : '直接采用'} · {version}
            </li>)}</ul>
        </li>)}
      </ul> : <p className="muted">暂无正式采用记录。</p>)}
    </>}
  </details>;
}

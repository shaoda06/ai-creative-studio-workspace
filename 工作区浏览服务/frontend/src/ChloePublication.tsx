import { useChloeScope } from './chloeScope';
import { chloeVideoStatuses } from './chloeVideoStatuses';
import { chloeVideoSearchField, matchesChloeVideoId } from './chloeVideoSearch';
import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useSearchParams } from 'react-router-dom';
import { get } from './api';
import type { FileItem } from './api';
import { Dialog, Preview, Result } from './components';
import { PageHeader } from './components/PageHeader';
import { Breadcrumbs } from './components/Breadcrumbs';
import { PageCheckStatus } from './components/PageCheckStatus';
import { ProductionEpisodeButton } from './components/ProductionEpisodeButton';
import { ProductionAccessContext } from './components/ProductionAccess';
import { useChloeProductionAccess } from './chloeProductionAccess';
import { TabSelect } from './components/TabSelect';
import { UnderlineTabs } from './components/UnderlineTabs';
import { AssetMediaCard, commonMediaAspect } from './components/AssetMediaCard';
import { CopyButton } from './components/CopyButton';
import { DownloadButton } from './components/DownloadButton';
import { FilePicker } from './components/FilePicker';
import { LinkButton } from './components/LinkButton';
import { SearchField } from './components/SearchField';
import { useNotify } from './components/Notifications';
import './ChloePublication.css';
import './components/EpisodeProduction.css';

type Video = { project: string; id: string; title: string; status: string; finalCount: number; card?: FileItem };
type Material = { id: string; fields: Record<string, string>; film: FileItem | null; covers: { label: string; media: FileItem | null }[];
  current?: boolean; edition?: string; scope?: string; progress?: string[] };
type PlatformCovers = { platform: string; covers: { label: string; media: FileItem }[] };
type FinalFile = FileItem & {
  key: string;
  url: string;
  fileTime: string;
  fileTimeSource: 'created' | 'modified';
  videoMetadata: { width: number; height: number; duration: number | null } | null;
};
type Edition = { id: string; name: string; fileKey: string | null };
type Publication = { project: string; id: string; title: string; finals: FinalFile[]; adoptedCovers: PlatformCovers[]; materials: Material[];
  versioned: boolean; editions: Edition[];
  history: { fields: Record<string, string>; materialId: string | null; effectiveId: string | null; url: string | null }[] };
type PublicationTab = 'files' | 'release' | 'history';
const publicationTabs: { value: PublicationTab; label: string }[] = [
  { value: 'files', label: '成片与封面' },
  { value: 'release', label: '发布资料' },
  { value: 'history', label: '发布记录' },
];
const versionedTabs: typeof publicationTabs = [
  { value: 'files', label: '成片管理' }, { value: 'release', label: '发布准备' }, { value: 'history', label: '发布记录' },
];
const informationTabs: { value: 'basic' | 'product'; label: string }[] = [
  { value: 'basic', label: '基础信息' },
  { value: 'product', label: '挂品信息' },
];
const copyableFields = ['标题', '正文', '话题'];
const basicFields = [...copyableFields, '建议发布时间', '发布执行'];
const mediaTabs: { value: 'landscape' | 'portrait' | 'video'; label: string }[] = [
  { value: 'landscape', label: '封面（横版）' },
  { value: 'portrait', label: '封面（竖版）' },
  { value: 'video', label: '本次视频' },
];
const missing = new Set(['待确定', '待核实', '未取得', '不适用', '无']);
const fileDateFormat = new Intl.DateTimeFormat('zh-CN', { year: 'numeric', month: '2-digit', day: '2-digit' });
const fileTimeFormat = new Intl.DateTimeFormat('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' });
const publicationTimeFormat = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'long', timeStyle: 'short', hourCycle: 'h23' });
const durationFormat = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 });
function MediaDimensions({ width, height }: { width: number; height: number }) {
  return <>{width} × {height} <span className="muted">· {commonMediaAspect(width, height)}</span></>;
}

function PublicationMediaDetails({ media }: { media: FileItem | null | undefined }) {
  const size = media?.originalDimensions;
  return <div className="chloe-publication-dimensions">
    <span><span className="field-label">尺寸和比例</span>
      {size ? <MediaDimensions width={size[0]} height={size[1]} /> : <span className="muted">—</span>}
    </span>
    {media?.url && <DownloadButton appearance="link" url={media.url} filename={media.name} title={media.name} label="下载" />}
  </div>;
}

export function ChloePublication({ title, baseUrl, selected, onSelect }: {
  title: string; baseUrl: string; selected: string | null; onSelect: (value: string | null) => void;
}) {
  const { workspacePage } = useChloeScope();
  const [listInput, setListInput] = useState('');
  const access = useChloeProductionAccess(baseUrl, selected);
  const list = useQuery({ queryKey: ['chloe-publication', baseUrl], queryFn: ({ signal }) => get<Video[]>(`${baseUrl}/publication-videos`, signal), enabled: !selected, refetchInterval: 15000 });
  const videos = list.data?.filter(video => matchesChloeVideoId(video.id, listInput))
    .sort((a, b) => b.id.localeCompare(a.id, undefined, { numeric: true }));
  return <>
    <PageHeader stacked title={title} actions={<Link to={workspacePage}>返回项目列表</Link>}>
      <Breadcrumbs items={[{ label: '成片与发布', onClick: selected ? () => onSelect(null) : undefined }, ...(selected ? [{ label: selected }] : [])]} />
    </PageHeader>
    {selected ? <PublicationDetail key={`${baseUrl}/${selected}`} baseUrl={baseUrl} project={selected} /> : <section className="panel" aria-label="成片与发布">
      <div className="production-list-heading"><h2>作品列表</h2>
        <SearchField {...chloeVideoSearchField} size="compact" value={listInput} onChange={setListInput} />
        {list.data && <div className="production-statistics" aria-label="作品发布统计"><span>共 <strong>{list.data.length}</strong> 部</span>
          {chloeVideoStatuses.map(status => <span key={status}>{status} <strong>{list.data.filter(video => video.status === status).length}</strong> 部</span>)}
        </div>}
      </div>
      <PageCheckStatus queries={[list]} />
      <Result loading={list.isPending} error={list.error} retry={list.refetch} retrying={list.isFetching} />
      {list.data && videos && (videos.length ? <ProductionAccessContext value={access}><div className="episode-grid episode-grid-pairs">{videos.map(video => <ProductionEpisodeButton key={video.project}
        project={baseUrl} revision={0} item={video.card || { kind: 'group', name: video.project, title: video.title }} onSelect={onSelect} />)}</div></ProductionAccessContext>
        : <p className="muted">{list.data.length ? '暂无匹配的作品。' : '暂无视频项目。已有视频的成片和发布资料会显示在这里。'}</p>)}
    </section>}
  </>;
}

function PublicationDetail({ baseUrl, project }: { baseUrl: string; project: string }) {
  const [params, setParams] = useSearchParams();
  const requestedTab = params.get('publicationTab');
  const tab = requestedTab === 'release' || requestedTab === 'history' ? requestedTab : 'files';
  const [legacyMaterialId, setLegacyMaterialId] = useState('');
  const materialId = params.get('publicationMaterial') || '';
  const url = `${baseUrl}/publication-videos/${encodeURIComponent(project)}`;
  const query = useQuery({ queryKey: ['chloe-publication-detail', baseUrl, project],
    queryFn: ({ signal }) => get<Publication>(url, signal), refetchInterval: 5000 });
  const client = useQueryClient();
  const refreshFinals = () => Promise.all([
    client.invalidateQueries({ queryKey: ['chloe-publication-detail', baseUrl, project] }),
    client.invalidateQueries({ queryKey: ['chloe-publication', baseUrl] }),
  ]);
  const selectTab = (value: PublicationTab) => {
    if (value === tab) return;
    const next = new URLSearchParams(params);
    if (value === 'files') next.delete('publicationTab');
    else next.set('publicationTab', value);
    setParams(next);
  };
  const selectMaterial = (id: string) => {
    if (!query.data?.versioned) {
      setLegacyMaterialId(id);
      selectTab('release');
      return;
    }
    const next = new URLSearchParams(params);
    next.set('publicationTab', 'release');
    next.set('publicationMaterial', id);
    setParams(next);
  };
  return <section className="panel chloe-publication-detail" aria-label="作品成片与发布">
    <UnderlineTabs label="成片与发布子页" items={query.data?.versioned ? versionedTabs : publicationTabs} selected={tab} onChange={selectTab} />
    <PageCheckStatus queries={[query]} />
    <Result loading={query.isPending} error={query.error} retry={query.refetch} retrying={query.isFetching} />
    {query.data && <>
      {tab === 'files' && <>
        <FinalDirectory files={query.data.finals} editions={query.data.versioned ? query.data.editions : undefined}
          materials={query.data.materials} onViewMaterial={selectMaterial} uploadUrl={`${url}/files`} project={project} refresh={refreshFinals} />
        {!query.data.versioned && <AdoptedCovers platforms={query.data.adoptedCovers} />}
      </>}
      {tab === 'release' && <PublicationMaterials materials={query.data.materials}
        versioned={query.data.versioned} materialId={query.data.versioned ? materialId : legacyMaterialId} onMaterialChange={selectMaterial} />}
      {tab === 'history' && <PublicationHistory records={query.data.history} materials={query.data.materials} onViewMaterial={selectMaterial} />}
    </>}
  </section>;
}

function AdoptedCovers({ platforms }: { platforms: PlatformCovers[] }) {
  return <section aria-label="封面" className="chloe-publication-adopted-covers">
    <h2>封面</h2>
    {platforms.length ? platforms.map(({ platform, covers }) => <section key={platform} aria-label={`${platform}已采用封面`}>
      <h3>{platform}</h3>
      <div className="chloe-publication-cover-pair">
        {covers.map(({ label, media }) => <AssetMediaCard key={media.key + label} title={label}
          item={{ media }} revision={0} previewLayout="fixed" fullscreenPreview showPreviewCaption={false} showVersion={false} showFileActions={false}>
          <PublicationMediaDetails media={media} />
        </AssetMediaCard>)}
      </div>
    </section>) : <p className="muted">暂无已采用封面。</p>}
  </section>;
}

function PublicationMaterials({ materials, versioned, materialId, onMaterialChange }: {
  materials: Material[]; versioned: boolean; materialId: string; onMaterialChange: (value: string) => void;
}) {
  const [informationTab, setInformationTab] = useState<'basic' | 'product'>('basic');
  const [mediaTab, setMediaTab] = useState<'landscape' | 'portrait' | 'video'>('landscape');
  const available = materials.flatMap(material => {
    const platform = material.fields['平台']?.trim();
    if (platform && !missing.has(platform)) return [{ platform, material }];
    return versioned ? [{ platform: '平台待确定', material }] : [];
  });
  const current = available.filter(entry => entry.material.current !== false);
  const selected = !versioned ? available.find(entry => entry.material.id === materialId) || current.at(-1)
    : materialId ? available.find(entry => entry.material.id === materialId)
    || current.find(entry => entry.material.fields['资料编号'] === materialId) : current[0];
  const platforms = [...new Set([...current.map(entry => entry.platform), ...(selected ? [selected.platform] : [])])];
  const material = selected?.material;
  const platformMaterials = available.filter(entry => entry.platform === selected?.platform
    && (entry.material.current !== false || entry === selected));
  const choose = (item: Material) => onMaterialChange(item.current ? item.fields['资料编号'] : item.id);
  const videoTab = mediaTab === 'video';
  const mediaLabel = videoTab ? '本次视频' : mediaTab === 'landscape' ? '横版封面' : '竖版封面';
  const media = videoTab ? material?.film : material?.covers.find(item => item.label === mediaLabel)?.media;
  const product = material ? ['商品', '款式或SKU', '挂品链接'].filter(field => !missing.has(material.fields[field]))
    .map(field => `${field}：${material.fields[field]}`).join('\n') : '';
  return <>
    {selected && material ? <>
      <UnderlineTabs label="发布平台" items={platforms.map(platform => ({ value: platform, label: platform }))}
        selected={selected.platform} onChange={platform => {
          if (platform === selected.platform) return;
          const matching = current.filter(entry => entry.platform === platform);
          const next = versioned ? matching[0] : matching.at(-1);
          if (next) choose(next.material);
        }} />
      <div className="chloe-publication-material-picker">
        <div>
          <TabSelect variant="field" label="选择发布资料"
            items={platformMaterials.map(({ material: item }) => ({ value: item.id,
              label: [item.id, item.edition, item.fields['标题']].filter(Boolean).join(' · ') }))}
            selected={material.id} onChange={id => {
              const entry = platformMaterials.find(item => item.material.id === id);
              if (entry) choose(entry.material);
            }} />
        </div>
      </div>
      {material.edition && <p className="muted">{material.edition} · {material.scope} · {material.current ? (material.progress?.join(' / ') || '尚无发布记录') : '历史资料版本'}</p>}
      <div className="chloe-publication-preparation">
        <section aria-label="发布文字资料" className="chloe-publication-column">
          <UnderlineTabs label="发布信息分类" items={informationTabs} selected={informationTab} onChange={setInformationTab} />
          {informationTab === 'basic' ? <div className="chloe-publication-copy">
            {basicFields.map(field => <section key={field} aria-label={field}>
              <div className="chloe-publication-toolbar"><h2>{field}</h2>
                {copyableFields.includes(field) && !missing.has(material.fields[field]) && <CopyButton text={material.fields[field]} label="复制" ariaLabel={`复制${field}`} appearance="link" successMessage={`${field}已复制`} />}
              </div>
              <p className="chloe-publication-text">{material.fields[field]}{field === '建议发布时间' && '（具体发布安排以确认结果为准）'}</p>
            </section>)}
          </div> : <section aria-label="挂品信息">
            {product && <CopyButton text={product} label="复制挂品信息" />}
            {['商品', '款式或SKU', '挂品链接'].map(field => <div className="chloe-publication-product" key={field}>
              <strong>{field}：</strong><span className="chloe-publication-text">{field === '挂品链接' && /^https?:\/\//.test(material.fields[field])
                ? <a href={material.fields[field]} target="_blank" rel="noopener noreferrer">{material.fields[field]}</a> : material.fields[field]}</span>
              {!missing.has(material.fields[field]) && <CopyButton text={material.fields[field]} label={`复制${field}`} />}
            </div>)}
          </section>}
        </section>
        <section aria-label="发布媒体" className="chloe-publication-column chloe-publication-media-column">
          <UnderlineTabs label="发布媒体分类" items={mediaTabs} selected={mediaTab} onChange={setMediaTab} />
          <section aria-label={mediaLabel} className="chloe-publication-preview">
            <PublicationMediaDetails media={media} />
            <AssetMediaCard key={media?.url || mediaLabel} title={mediaLabel} hideTitle previewLayout="fill"
              fullscreenPreview showPreviewCaption={false} revision={0}
              item={{ media: media || undefined, emptyLabel: videoTab ? '尚未指定本次发布使用的成片。' : `尚未准备${mediaLabel}。` }}
              showVersion={false} showFileActions={false} />
          </section>
        </section>
      </div>
      {material.edition && <section aria-label="发布设置" className="chloe-publication-history">
        <h2>发布设置</h2>
        {['自主声明', '可见范围', '保存权限', '拟定发布方式', '确认排期'].map(field => <p key={field}>
          <strong>{field}：</strong>{material.fields[field].replace(/\[([^\]]+)\]\(<?[^)]+\)/g, '$1')}
        </p>)}
      </section>}
    </> : <p className="muted">{versioned && materialId ? '未找到指定的发布资料版本。' : '暂无发布准备资料。'}
      {versioned && materialId && current.length > 0 && <> <LinkButton onClick={() => choose(current[0].material)}>查看当前资料</LinkButton></>}
    </p>}
  </>;
}

function PublicationTime({ value }: { value: string }) {
  const time = Date.parse(value);
  return Number.isNaN(time) ? value : <time dateTime={value}>{publicationTimeFormat.format(time)}</time>;
}

function PublicationHistory({ records, materials, onViewMaterial }: {
  records: Publication['history']; materials: Material[]; onViewMaterial: (id: string) => void;
}) {
  const titles = new Map(materials.map(material => [material.id, material.fields['标题']]));
  return <section aria-label="发布记录"><h2>发布记录</h2>
    {!records.length ? <p className="muted">暂无发布安排或结果。</p> : records.map(({ fields, materialId, effectiveId, url }) => {
      const title = titles.get(effectiveId || materialId || '');
      return <article key={fields['发布编号']} className="chloe-publication-history">
        <header className="chloe-publication-toolbar chloe-publication-history-heading">
          <h3>{title && !missing.has(title) && `${title} · `}{fields['发布编号']} · {fields['发布进展']}</h3>
          {materialId && <LinkButton onClick={() => onViewMaterial(materialId)}>{fields['提交资料版本'] ? '查看提交版本' : '查看发布资料'}</LinkButton>}
          {effectiveId && <LinkButton onClick={() => onViewMaterial(effectiveId)}>查看平台生效版本</LinkButton>}
        </header>
        {['提交资料版本', '生效资料版本', '发布方式', '计划发布时间', '提交时间', '实际发布时间', '平台作品ID',
          ...(fields['提交资料版本'] ? ['授权依据', '结果证据'] : [])].filter(field => field in fields).map(field => <p key={field}>
          <strong>{field}：</strong>{field.endsWith('时间') ? <PublicationTime value={fields[field]} /> : fields[field].replace(/\[([^\]]+)\]\(<?[^)]+\)/g, '$1')}
        </p>)}
        {url && <a href={url} target="_blank" rel="noopener noreferrer">打开已发布作品</a>}
      </article>;
    })}
  </section>;
}

function FinalDirectory({ files, editions, materials, onViewMaterial, uploadUrl, project, refresh }: {
  files: FinalFile[]; editions?: Edition[]; materials: Material[]; onViewMaterial: (id: string) => void;
  uploadUrl: string; project: string; refresh: () => Promise<unknown>;
}) {
  const [preview, setPreview] = useState<FileItem | null>(null);
  const [remove, setRemove] = useState<FileItem | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [upload, setUpload] = useState(false);
  const notify = useNotify();
  const rows: { file: FinalFile | null; key: string; versions: Edition[] }[] = files.map(file => ({
    file, key: file.key, versions: editions?.filter(edition => edition.fileKey === file.key) ?? [],
  }));
  for (const edition of editions ?? []) {
    if (edition.fileKey === null) rows.push({ file: null, key: edition.id, versions: [edition] });
  }
  async function deleteFile() {
    setDeleting(true);
    try {
      const response = await fetch(remove!.url!, { method: 'DELETE' });
      if (!response.ok) throw new Error((await response.json()).detail || '删除失败');
      setRemove(null);
      await refresh();
      notify('已删除成片');
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'error');
    } finally { setDeleting(false); }
  }
  return <>
    <section aria-label="成片">
      <div className="chloe-publication-toolbar chloe-publication-directory-heading">
        <h2>成片</h2><button type="button" onClick={() => setUpload(true)}>上传</button>
      </div>
      <div className="prose"><div className="table-scroll"><table className="chloe-publication-files" aria-label="成片文件">
        <colgroup><col style={{ width: 120 }} /><col /><col style={{ width: 88 }} /><col style={{ width: 136 }} />
          <col style={{ width: 80 }} />{editions && <col style={{ width: 148 }} />}<col style={{ width: 272 }} /></colgroup>
        <thead><tr><th scope="col" title="优先显示文件创建时间，无法取得时显示修改时间">文件时间</th><th scope="col">文件名</th>
          <th scope="col">文件类型</th><th scope="col">分辨率与比例</th><th scope="col">时长</th>
          {editions && <th scope="col">发布资料</th>}<th scope="col">操作</th></tr></thead>
        <tbody>{rows.length ? rows.map(({ file, key, versions }) => {
          const metadata = file?.videoMetadata;
          const extensionAt = file?.name.lastIndexOf('.');
          const date = file && new Date(file.fileTime);
          const related = materials.filter(item => item.current && versions.some(edition => edition.id === item.fields['成片编号']));
          return <tr key={key}>
            <td>{file && date ? <time className="chloe-publication-cell-stack" dateTime={file.fileTime} title={file.fileTimeSource === 'created' ? '文件创建时间' : '文件修改时间'}>
              <span>{fileDateFormat.format(date)}</span><span>{fileTimeFormat.format(date)}</span>
            </time> : '—'}</td>
            <td className="chloe-publication-file-name">
              {file && <FinalName name={file.name.slice(0, extensionAt)} url={file.url} refresh={refresh} />}
              {versions.map(edition => <div key={edition.id} className={file ? 'muted' : undefined}>{edition.name} · {edition.id}</div>)}
              {!file && <div className="muted">待登记成片</div>}
            </td>
            <td>{file ? file.name.slice(extensionAt) : '—'}</td>
            <td>{metadata && metadata.width > 0 && metadata.height > 0
              ? <div className="chloe-publication-cell-stack"><span>{metadata.width} × {metadata.height}</span>
                <span className="muted">{commonMediaAspect(metadata.width, metadata.height)}</span></div>
              : <span title="无法读取视频分辨率">—</span>}</td>
            <td>{metadata?.duration != null ? `${durationFormat.format(metadata.duration)} 秒` : <span title="无法读取视频时长">—</span>}</td>
            {editions && <td>{related.length ? related.map(item => <div key={item.id}>
              <LinkButton onClick={() => onViewMaterial(item.fields['资料编号'])}>{item.fields['资料编号']} · {item.fields['平台']}</LinkButton>
            </div>) : '—'}</td>}
            <td>{file ? <div className="chloe-publication-file-actions">
              <DownloadButton url={file.url} filename={file.name} label="下载" title={file.name} />
              <button type="button" className="danger-button" onClick={() => setRemove(file)}>删除</button>
              <button type="button" className="chloe-publication-file-preview" onClick={() => setPreview(file)}>预览成片</button>
            </div> : '—'}</td>
          </tr>;
        }) : <tr><td colSpan={editions ? 7 : 6}>暂无成片</td></tr>}</tbody>
      </table></div></div>
    </section>
    {upload && <FinalUpload url={uploadUrl}
      close={() => setUpload(false)} done={async () => { await refresh(); setUpload(false); }} />}
    {remove && <Dialog title="删除成片" size="compact" closeDisabled={deleting} close={() => setRemove(null)}>
      <p>确定删除“{remove.name}”吗？文件将从磁盘删除，无法撤销。</p>
      <div className="chloe-publication-toolbar"><button disabled={deleting} onClick={() => setRemove(null)}>取消</button>
        <button className="danger-button" disabled={deleting} onClick={() => void deleteFile()}>{deleting ? '删除中…' : '确认删除'}</button></div>
    </Dialog>}
    {preview && <Preview project={project} item={preview} revision={0} close={() => setPreview(null)} />}
  </>;
}

function FinalName({ name, url, refresh }: { name: string; url: string; refresh: () => Promise<unknown> }) {
  const [draft, setDraft] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  function cancel() {
    setDraft(null);
    setError('');
  }

  if (draft === null) return <div className="chloe-publication-name-row">
    <span className="chloe-publication-text">{name}</span>
    <button type="button" className="chloe-publication-name-action" aria-label="重命名" title="重命名"
      onClick={() => setDraft(name)}>
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="m14 5 5 5M5 19l4-.8L20 7.2 16.8 4 5.8 15Z" />
      </svg>
    </button>
  </div>;

  return <form onSubmit={async event => {
    event.preventDefault();
    if (saving || !draft.trim()) return;
    if (draft.trim() === name) { cancel(); return; }
    setSaving(true);
    setError('');
    try {
      const response = await fetch(url, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: draft.trim() }),
      });
      if (!response.ok) throw new Error((await response.json()).detail || '成片重命名失败');
      await refresh();
      cancel();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      setSaving(false);
    }
  }}>
    <div className="chloe-publication-name-row">
      <input type="text" aria-label="新文件名" aria-invalid={!!error} autoFocus value={draft} disabled={saving}
        onFocus={event => event.currentTarget.select()} onChange={event => { setDraft(event.target.value); setError(''); }}
        onKeyDown={event => {
          if (event.key === 'Enter' && event.nativeEvent.isComposing) event.preventDefault();
          if (event.key === 'Escape' && !event.nativeEvent.isComposing) { event.preventDefault(); cancel(); }
        }} />
      <button type="submit" className="chloe-publication-name-action" aria-label="保存文件名" title="保存文件名"
        disabled={saving || !draft.trim()}>✓</button>
      <button type="button" className="chloe-publication-name-action" aria-label="取消重命名" title="取消重命名"
        disabled={saving} onClick={cancel}>×</button>
    </div>
    {error && <small className="chloe-publication-name-error" role="alert">{error}</small>}
  </form>;
}

function FinalUpload({ url, close, done }: { url: string; close: () => void; done: () => Promise<void> }) {
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const notify = useNotify();
  return <Dialog title="上传成片" size="compact" close={close} closeDisabled={busy}>
    <form className="chloe-publication-upload-form" onSubmit={async event => {
      event.preventDefault();
      if (!file || busy) return;
      const body = new FormData();
      body.append('file', file);
      setBusy(true);
      try {
        const response = await fetch(url, { method: 'POST', body });
        if (!response.ok) throw new Error((await response.json()).detail || '成片上传失败');
        await done();
        notify('成片已上传');
      } catch (error) {
        notify(error instanceof Error ? error.message : String(error), 'error');
      } finally {
        setBusy(false);
      }
    }}>
      <FilePicker label="视频文件" chooseLabel="选择视频" accept="video/*,.mkv,.avi" fileName={file?.name} onSelect={setFile} disabled={busy} />
      <div className="chloe-publication-toolbar chloe-publication-upload-actions">
        <button type="submit" disabled={!file || busy}>{busy ? '上传中…' : '上传'}</button>
        <button type="button" disabled={busy} onClick={close}>取消</button>
      </div>
    </form>
  </Dialog>;
}

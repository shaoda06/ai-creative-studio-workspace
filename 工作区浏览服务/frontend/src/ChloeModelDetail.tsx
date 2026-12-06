import { useChloeScope } from './chloeScope';
import { ChloeModelVoices } from './ChloeModelVoices';
import { ChloeAssetRecords } from './ChloeAssetRecords';
import { adoptionCaption, ChloeAssetAdoptions } from './ChloeAssetAdoptions';
import { FullscreenImage } from './components/FullscreenImage';
import { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import type { UseQueryResult } from '@tanstack/react-query';
import type { FileItem, WorkspaceSpace } from './api';
import { Preview, PreviewContext, Result, Rich } from './components';
import { AssetMediaCard } from './components/AssetMediaCard';
import { chloeAssetStatusBadges } from './chloeAssetPages';
import type { ChloeAssetStatus } from './chloeAssetPages';
import { PageCheckStatus } from './components/PageCheckStatus';
import { UnderlineTabs } from './components/UnderlineTabs';

interface ModelImage {
  purpose: string; resource: string; version: string; adopted: boolean;
  media: FileItem; sourceHtml: string; execution: string;
}
export interface AssetDetail {
  id: string; name: string; images: ModelImage[]; url: string;
  sections: {heading: string; html: string; empty: boolean}[];
}
export interface ModelDetail extends AssetDetail {
  headShoulderBase: (Pick<ModelImage, 'resource' | 'version' | 'media'> & {sourceVersion: string; readyForLook: boolean}) | null;
  looks: (AssetDetail & {status: ChloeAssetStatus; media: FileItem | null; description: string; clothing: {reference: string; executions: string[]; media: FileItem}[]; adoptionCount?: number})[];
}
const tabs = [{value:'info',label:'模特信息'},{value:'images',label:'模特图片'},{value:'looks',label:'造型'}];
const originalPurpose = '全身三视图原图';
const maskedPurpose = '全身三视图遮面版';
const originalView = [{value:'original',label:'原图'}];
const lookViews = [...originalView, {value:'masked',label:'遮面版'}];

export function ChloeModelDetail({ query, workspaceQuery }: { query: UseQueryResult<ModelDetail>; workspaceQuery: UseQueryResult<WorkspaceSpace[]> }) {
  const { api, page } = useChloeScope();
  const [params, setParams] = useSearchParams();
  const [document, setDocument] = useState<FileItem | null>(null);
  const data = query.data;
  const requestedTab = params.get('modelTab');
  const tab = tabs.find(item=>item.value===requestedTab)?.value || 'info';
  const view = params.get('view') === 'masked' ? 'masked' : 'original';
  const select = (key: string, value: string | null) => {
    const next = new URLSearchParams(params);
    next.set('modelTab',tab);
    if (key==='view') next.delete('purpose');
    if (value === null) next.delete(key); else next.set(key, value);
    setParams(next);
  };
  const lookUrl = (id?: string) => {
    const next = new URLSearchParams(params);
    next.set('modelTab','looks'); next.delete('ref');
    next.delete('lookTab'); next.delete('purpose'); next.set('view','original');
    if (id) next.set('look',id); else next.delete('look');
    return `${page}?${next}`;
  };
  const look = tab==='looks' ? data?.looks.find(item=>item.id===params.get('look')) : undefined;
  const asset = look || data;
  const headBase = tab==='images' ? data?.headShoulderBase : undefined;
  const images = [...(asset?.images ?? []), ...(headBase ? [headBase] : [])];
  const preview = images.find(image => `${image.resource}@${image.version}` === params.get('ref'))?.media || look?.clothing.find(item=>item.reference===params.get('ref'))?.media;
  const open = (item: FileItem) => {
    const image = images.find(image => image.media.url === item.url);
    const clothing = look?.clothing.find(reference=>reference.media.url===item.url);
    if (image) select('ref', `${image.resource}@${image.version}`); else if (clothing) select('ref',clothing.reference); else setDocument(item);
  };
  const section = (heading: string) => {
    const value = asset!.sections.find(section => section.heading === heading)!;
    return value.empty ? <p className="muted">暂无{heading}。</p> : <Rich html={value.html} fieldTable={heading==='人物特征'} />;
  };
  const adopted = (purpose: string) => asset!.images.find(image => image.adopted && image.purpose === purpose);
  const faceImage = data && adopted('正面面部');
  const lookFacePurpose = '造型面部三视图';
  const lookFaceImage = look && adopted(lookFacePurpose);
  const bodyPurpose = look && view==='masked' ? maskedPurpose : originalPurpose;
  const bodyImage = data && adopted(bodyPurpose);
  const imageCard = (purpose: string, image?: Pick<ModelImage, 'resource' | 'version' | 'media'> | null, placeholderRatio?: number, emptyLabel = `尚未采用${purpose}`) => <AssetMediaCard aspectRatio={image ? 'natural' : placeholderRatio} title={image ? `${purpose} · ${image.resource}@${image.version}` : purpose} formal hideTitle revision={0} showFileActions={false} showVersion={false}
    item={{ media: image?.media, version: image?.version, emptyLabel }} />;
  const otherVersions = (purpose: string) => asset!.images
    .filter(image=>!image.adopted && image.purpose.split('/')[0]===purpose)
    .reverse().sort((a,b)=>b.version.localeCompare(a.version,undefined,{numeric:true}));
  const references = (purpose: string) => {
    const images = otherVersions(purpose);
    return images.length ? <div className="chloe-model-versions" aria-label={`${purpose}其他版本`} tabIndex={0}>{images.map(image=><div key={`${image.purpose}:${image.resource}@${image.version}`}>
      <AssetMediaCard title={`${image.purpose} · ${image.resource}@${image.version}`} compact aspectRatio="natural" revision={0} item={{media:image.media,version:image.version}} />
      <details><summary>来源与执行记录</summary><p>来源或原图引用：</p><Rich html={image.sourceHtml} /><p>执行编号：{image.execution}</p></details>
    </div>)}</div> : <p className="muted">暂无{purpose}其他版本。</p>;
  };
  const bodyImages = () => <>
          <h2>{look ? '全身定装三视图' : '基础全身三视图'}（4:3）{bodyImage && <span className="muted"> · {bodyImage.resource}@{bodyImage.version}</span>}</h2>
          <div>
            <UnderlineTabs label="当前采用三视图" items={look ? lookViews : originalView} selected={look ? view : 'original'} onChange={value=>{ if (look) select('view',value); }} />
          </div>
          <div>{imageCard(bodyPurpose,bodyImage,look ? undefined : 4/3)}</div>
          <div>{otherVersions(bodyPurpose).length > 0 && <details><summary>其他版本</summary>
            <div className="chloe-assets-content">{references(bodyPurpose)}</div>
          </details>}</div>
  </>;
  return <PreviewContext.Provider value={open}>
    <PageCheckStatus queries={[workspaceQuery, query]} />
    <Result loading={query.isPending} error={query.error} retry={query.refetch} retrying={query.isFetching} />
    {data && <div className="chloe-model-layout">
      <div className="chloe-model-navigation">
      <UnderlineTabs label="模特详情分类" items={tabs} selected={tab} onChange={value=>{
        const next=new URLSearchParams(params); next.set('modelTab',value); next.delete('ref'); next.delete('look');
        setDocument(null); setParams(next);
      }} />
      </div>
      <div className="chloe-model-detail">
      {tab==='info' && <>
        <section className="panel"><h2>人物特征</h2>{section('人物特征')}</section>
        <ChloeModelVoices key={data.id} modelId={data.id} />
      </>}
      {tab==='images' && <div className="chloe-model-images">
        <section className="panel chloe-model-image-column" aria-label="正面面部图">
          <h2>正面面部图（3:4）{faceImage && <span className="muted"> · {faceImage.resource}@{faceImage.version}</span>}</h2>
          <div><UnderlineTabs label="正面面部图视图" items={originalView} selected="original" onChange={() => {}} /></div>
          <div>{imageCard('正面面部',faceImage)}</div>
          <div>{otherVersions('正面面部').length > 0 && <details><summary>其他版本</summary>{references('正面面部')}</details>}</div>
        </section>
        <div className="chloe-model-image-stack">
          <section className="panel chloe-model-image-column" aria-label="头肩编辑底图">
            <h2>头肩编辑底图（21:9）{headBase && <span className="muted"> · {headBase.readyForLook ? '造型用底图' : '历史底图，仅供对照'} {headBase.version} · 来源 {data.id} {headBase.sourceVersion}</span>}</h2>
            <div>{imageCard('头肩编辑底图',headBase,21/9,bodyImage ? '当前全身版本待制作造型用头肩底图' : '基础全身三视图采用后裁排')}</div>
          </section>
          <section className="panel chloe-model-image-column" aria-label="基础全身三视图">
            {bodyImages()}
          </section>
        </div>
      </div>}
      {tab==='looks' && (look ? <>
        <div className="chloe-look-detail">
          <section className="panel chloe-look-info" aria-label="造型信息"><h2>造型信息</h2>
            <dl className="chloe-overview-fields"><div><dt>造型名称</dt><dd>{look.name}</dd></div><div><dt>所属模特</dt><dd>{data.id} · {data.name}</dd></div><div><dt>造型说明</dt><dd>{look.description}</dd></div></dl>
            <section className="chloe-assets-content chloe-look-references" aria-label="造型参考图"><h3>造型参考图</h3>
              {look.clothing.length ? <div className="chloe-look-reference-list" tabIndex={0} aria-label="造型参考图列表">{look.clothing.map(item=><div key={item.reference}>
                <AssetMediaCard title={item.reference} compact revision={0} aspectRatio="natural" item={{media:item.media}} />
                <p className="muted">执行编号：{item.executions.join('、')}</p>
              </div>)}</div> : <p>无</p>}
            </section>
          </section>
          <div className="chloe-look-image-column">
            <section className="panel chloe-look-images" aria-label={lookFacePurpose}>
              <h2>{lookFacePurpose}（21:9）{lookFaceImage && <span className="muted"> · {lookFaceImage.resource}@{lookFaceImage.version}</span>}</h2>
              <div>{imageCard(lookFacePurpose,lookFaceImage,21/9)}</div>
              {otherVersions(lookFacePurpose).length > 0 && <details><summary>其他版本</summary>
                <div className="chloe-assets-content">{references(lookFacePurpose)}</div>
              </details>}
            </section>
            <section className="panel chloe-look-images" aria-label="全身定装三视图">{bodyImages()}</section>
          </div>
        </div>
      </> : <section className="panel">
        {data.looks.length ? <div className="asset-media-grid">{data.looks.map(item=><AssetMediaCard key={item.id} title={`${item.id} · ${item.name}`} formal entry aspectRatio="natural" revision={0}
          entryNote={adoptionCaption(item.adoptionCount)}
          badge={chloeAssetStatusBadges[item.status]} to={lookUrl(item.id)} item={{media:item.media,emptyLabel:'尚未采用全身三视图原图'}} />)}</div> : <p className="muted">暂无该模特的造型资料。</p>}
      </section>)}
      {(tab !== 'looks' || look) && <ChloeAssetAdoptions key={look?.id ?? data.id} asset={look?.id ?? data.id} />}
      {(tab!=='looks' || look) && <ChloeAssetRecords key={`${data.id}/${look?.id || ''}`} sections={asset!.sections} lookId={look?.id}
        url={`${api}/shared-models/${encodeURIComponent(data.id)}?${new URLSearchParams({view:look ? 'looks' : 'images',history:'true',...(look ? {look:look.id} : {})})}`} />}
      </div>
    </div>}
    {document ? <Preview project="" item={document} baseUrl={`${api}/shared-models/${encodeURIComponent(data!.id)}`} revision={0} close={() => setDocument(null)} />
      : preview && <FullscreenImage title={preview.name} src={preview.url!} alt={preview.name} close={() => select('ref',null)} />}
  </PreviewContext.Provider>;
}

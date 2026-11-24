"""Read Chloe model cards from their sole documents and adopted portrait versions."""
import html
import json
import re
from functools import partial
from pathlib import Path
from typing import Literal
from urllib.parse import quote, unquote, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse

from backend.chloe_asset_pages import AssetPage, AssetRow, respond_asset_page
from backend.chloe_asset_adoptions import adoption_counts
from backend.chloe_overview import fields
from backend.chloe_thumbnails import IMAGE_EXTENSIONS, thumbnail_response, thumbnail_url
from backend.parsers import documents
from backend.services.read_views import view_response
from chloe_documents import approved_head_candidate, LINK, asset_status, media_reference, records, template
from backend.chloe_read_cache import read_document, read_catalog_document, asset_sources, document_sources
from backend.services.read_views import views, ReadViews
import project_resources as resources

router = APIRouter(prefix='/shared-models')
file_views = ReadViews(limit=512)


def model_record_candidates(root, requested_id=None, *, id_fragment='', catalog=False):
    folder = resources.local(root, '综合资料/共用素材/AI模特')
    if not folder.is_dir():
        raise FileNotFoundError('模特资料目录不存在')
    seen = set()
    for path in sorted(folder.glob('M*-*/模特说明.md')):
        identity, name = path.parent.name.split('-', 1)
        if (requested_id is not None and identity != requested_id) or id_fragment not in identity.casefold():
            continue
        if not path.resolve().is_relative_to(folder):
            raise ValueError('模特说明越出模特资料目录')
        if identity in seen:
            raise ValueError('模特编号重复：' + identity)
        seen.add(identity)
        load = partial(read_catalog_document if catalog else read_document, root, path, template('chloe-assets', '模特说明模板.md'),
                       {'identity': identity, 'title': name})
        yield identity, name, path, load


def model_records(root, requested_id=None, *, catalog=False):
    for identity, name, path, load in model_record_candidates(root, requested_id, catalog=catalog):
        yield identity, name, path, load()


def model_portrait(root, path, adoption):
    portrait = media_reference(root, path, adoption['资源引用']) if adoption else None
    if portrait and Path(portrait['file']).suffix.lower() not in IMAGE_EXTENSIONS:
        raise ValueError('正面面部采用必须为PNG、JPEG或WebP图片')
    return portrait


def model_adoption(doc):
    return next((row for row in records(doc, '当前采用') if row['用途'] == '正面面部'), None)


def model_documents(root, requested_id):
    for identity, name, path, doc in model_records(root, requested_id):
        yield identity, name, path, doc, model_portrait(root, path, model_adoption(doc))


def portrait_url(base, portrait):
    return f'{base}/portrait/{quote(portrait["resource_id"])}/{quote(portrait["version"])}'


def model_card(root, api, path, doc, adoption, metadata):
    identity, title = path.parent.name.split('-', 1)
    read_document(root, path, template('chloe-assets', '模特说明模板.md'), {'identity': identity, 'title': title})
    portrait = model_portrait(root, path, adoption)
    media = None
    if portrait:
        key = portrait['resource_id'] + '@' + portrait['version']
        url = portrait_url(f'{api}/shared-models/{quote(metadata["id"])}', portrait)
        media = {'kind': 'image', 'name': metadata['name'] + ' · 正面面部', 'key': key,
                 'url': url, 'thumbnailUrl': thumbnail_url(url)}
    return {**metadata, 'identity': fields(doc, '资产身份'), 'features': fields(doc, '人物特征'),
            'media': media, 'version': portrait['version'] if portrait else None}


def model_rows(root, api):
    rows = []
    for identity, name, path, doc in model_records(root, catalog=True):
        adoption = model_adoption(doc)
        status = asset_status(path, doc)['status']
        card = partial(model_card, root, api, path, doc, adoption, {'id': identity, 'name': name, 'status': status})
        rows.append(AssetRow(identity, card, status, bool(adoption)))
    return rows


def model_cards(root, api):
    return [row.card() for row in model_rows(root, api)]


def portrait_file(root, identity, resource_id, version):
    for _, _, _, _, portrait in model_documents(root, identity):
        if portrait and portrait['resource_id'] == resource_id and portrait['version'] == version:
            return resources.local(root, portrait['file'])
    raise FileNotFoundError('该模特没有采用这个正面面部版本')


@router.get('')
def listing(request: Request, options: AssetPage = Depends()):
    space = request.state.workspace_space
    if space.view != 'chloe-commerce':
        raise HTTPException(404, '该空间未接入带货共用资产')
    try:
        return respond_asset_page(request, space, 'shared-models', options,
                                  lambda: model_rows(space.root, space.api), folders=[space.root / '综合资料'],
                                  source_snapshot=lambda: asset_sources(space.root, space.root / '综合资料/共用素材/AI模特', 'M*-*/模特说明.md', summary=True))
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from error
    except ValueError as error:
        raise HTTPException(409, str(error)) from error


@router.get('/{identity}/portrait/{resource_id}/{version}')
def portrait(identity: str, resource_id: str, version: str, request: Request, download: bool = False,
             thumbnail: int | None = None):
    space = request.state.workspace_space
    if space.view != 'chloe-commerce':
        raise HTTPException(404, '该空间未接入带货共用资产')
    try:
        path = portrait_file(space.root, identity, resource_id, version)
        if thumbnail is not None and not download:
            return thumbnail_response(space, path, thumbnail)
        return FileResponse(path, filename=path.name if download else None,
                            headers={'X-Content-Type-Options': 'nosniff'})
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from error
    except ValueError as error:
        raise HTTPException(409, str(error)) from error


def model_context(root, identity):
    for _, name, path, doc, portrait in model_documents(root, identity):
        return name, path, doc, portrait
    raise FileNotFoundError('模特资料不存在：' + identity)


def linked_files(root, path, doc):
    return file_views.read((root, path), [path], lambda: _linked_files(root, path, doc),
                           source_snapshot=lambda: document_sources(root, path))[0]


def _linked_files(root, path, doc):
    """Only files directly referenced by this model's business tables are exposed."""
    allowed = {path.relative_to(root).as_posix()}
    for section in doc['sections']:
        for table in section['tables']:
            for row in table['rows']:
                for cell in row:
                    for _, href in LINK.findall(cell):
                        target = urlsplit(href)
                        if target.scheme or target.netloc:
                            continue
                        file = (path.parent / unquote(target.path)).resolve()
                        if file.is_relative_to(root/'综合资料') and file.is_file():
                            allowed.add(file.relative_to(root).as_posix())
    return allowed


def linked_html(text, source, allowed, base):
    rendered = documents.markdown(text, source)
    def replace(match):
        href, key, label = match.groups()
        key = html.unescape(key)
        if key not in allowed:
            return label
        fragment = urlsplit(html.unescape(href)).fragment
        url = base + '/files/' + quote(key, safe='/') + ('#' + fragment if fragment else '')
        return f'<a href="{html.escape(url, quote=True)}" data-doc="{html.escape(key, quote=True)}">{label}</a>'
    return re.sub(r'<a href="([^"]*)" data-doc="([^"]*)">([^<]*)</a>', replace, rendered)


def look_candidates(root, *, id_fragment='', catalog=False):
    folder = resources.local(root, '综合资料/共用素材/造型')
    for path in sorted(folder.glob('L*-*/造型说明.md')):
        look_id, name = path.parent.name.split('-', 1)
        if id_fragment not in look_id.casefold():
            continue
        if not path.resolve().is_relative_to(folder):
            raise ValueError('造型说明越出造型资料目录')
        load = partial(read_catalog_document if catalog else read_document, root, path, template('chloe-assets', '造型说明模板.md'),
                       {'identity': look_id, 'title': name})
        yield look_id, name, path, load


def model_looks(root, identity=None, requested_look=None, *, catalog=False):
    for look_id, name, path, load in look_candidates(root, catalog=catalog):
        if requested_look is not None and look_id != requested_look:
            continue
        doc = load()
        if identity is None or fields(doc, '造型信息')['模特编号'] == identity:
            yield look_id, name, path, doc


def model_files(root, identity, path, doc):
    allowed = linked_files(root, path, doc)
    for _, _, look_path, look_doc in model_looks(root, identity):
        allowed.update(linked_files(root, look_path, look_doc))
    return allowed


def linked_media(base, key, kind, name):
    url = base + '/files/' + quote(key, safe='/')
    media = {'kind': kind, 'name': name, 'key': key, 'url': url}
    if kind == 'image' and Path(key).suffix.lower() in IMAGE_EXTENSIONS:
        media['thumbnailUrl'] = thumbnail_url(url)
    return media


def reference_media_kind(ref):
    suffix = Path(ref['file']).suffix.lower()
    if suffix in IMAGE_EXTENSIONS:
        return 'image'
    if suffix in resources.KINDS['音频']:
        return 'audio'
    if suffix in resources.KINDS['视频']:
        return 'video'
    return None


def adopted_media(root, path, base, row, media_kinds=('image',)):
    ref = media_reference(root, path, row['资源引用'])
    kind = reference_media_kind(ref)
    if kind not in media_kinds:
        raise ValueError('参考版本媒体类型不符合本资产要求')
    purpose = row['用途']
    version = ref['resource_id'] + '@' + ref['version']
    return {'purpose': purpose, 'resource': ref['resource_id'], 'version': ref['version'], 'adopted': True,
            'media': linked_media(base, ref['file'], kind, purpose + ' · ' + version)}


def asset_content(root, path, doc, allowed, base, media_kinds=('image',), *, history=True):
    source = path.relative_to(root).as_posix()
    adopted = set()
    for row in records(doc, '当前采用'):
        ref = media_reference(root, path, row['资源引用'])
        adopted.add((row['用途'], ref['resource_id'] + '@' + ref['version']))
    images = {}
    # Retain candidates and originals even when they are not currently adopted.
    for row in records(doc, '参考版本') + records(doc, '当前采用'):
        ref = media_reference(root, path, row['资源引用'])
        media_kind = reference_media_kind(ref)
        if media_kind not in media_kinds:
            raise ValueError('参考版本媒体类型不符合本资产要求')
        key = ref['resource_id'] + '@' + ref['version']
        slot = (row['用途'], key)
        if slot not in images:
            media = linked_media(base, ref['file'], media_kind, row['用途'] + ' · ' + key)
            if media_kind == 'image' and slot in adopted:
                metadata = (root / ref['file']).parent / '版本信息.json'
                facts = json.loads(metadata.read_text('utf-8'))['facts']
                media['originalDimensions'] = [facts['width'], facts['height']]
            images[slot] = {'purpose': row['用途'], 'resource': ref['resource_id'], 'version': ref['version'],
                           'adopted': slot in adopted, 'media': media,
                           'sourceHtml': linked_html(row.get('来源或原图引用', '未取得'), source, allowed, base),
                           'execution': row.get('执行编号', '不适用')}
    sections = []
    for section in doc['sections']:
        if section['heading'] in ('填写说明', '资产身份'):
            continue
        if not history and section['heading'] != '人物特征':
            continue
        text = []
        for table in section['tables']:
            text.extend(['| ' + ' | '.join(table['columns']) + ' |', '| ' + ' | '.join(['---']*len(table['columns'])) + ' |'])
            text.extend('| ' + ' | '.join(row) + ' |' for row in table['rows'])
        sections.append({'heading': section['heading'], 'html': linked_html('\n'.join(text), source, allowed, base),
                         'empty': not any(t['rows'] for t in section['tables'])})
    return {'images': list(images.values()), 'sections': sections}


def head_shoulder_base(root, identity, path, doc, images, base):
    source = next((image for image in images if image['adopted'] and image['purpose'] == '全身三视图原图'), None)
    if source is None:
        return None
    use = f"{identity} {source['version']} 现行头肩编辑底图"
    links = [row['说明文件'] for row in records(doc, '关联资料') if row['用途'] == use]
    if not links:
        return None
    match = LINK.fullmatch(links[0])
    if len(links) != 1 or not match:
        raise ValueError('现行头肩编辑底图须有唯一的裁排参数引用')
    record = resources.local(path.parent, match.group(2))
    if not record.is_file():
        raise ValueError('现行头肩编辑底图裁排参数不存在')
    parameters = json.loads(record.read_text('utf-8-sig'))
    if parameters.get('source_version') != f"{source['resource']}@{source['version']}":
        raise ValueError('头肩编辑底图的源版本与当前采用全身图不一致')
    outputs = [row for row in records(doc, '输出记录') if row['执行编号'] == parameters.get('execution')]
    if len(outputs) != 1:
        raise ValueError('头肩编辑底图裁排须有唯一的资源输出')
    ref = media_reference(root, path, outputs[0]['资源引用'])
    owner = root / '综合资料'
    output = resources.local(root, ref['file'])
    resource = resources.reference(owner, output)
    parent = resource['parent'] if resource else None
    version = f"{ref['resource_id']}@{ref['version']}"
    if (reference_media_kind(ref) != 'image' or not parent
            or output != resources.local(owner, parameters.get('actual_result', ''))
            or version != parameters.get('output_version')):
        raise ValueError('头肩编辑底图输出或资源来源与裁排记录不一致')
    meta = json.loads((output.parent / '版本信息.json').read_text('utf-8'))
    ready = bool(parameters.get('review') and parameters.get('verification'))
    if ready:
        native, full = approved_head_candidate(root, path, doc, parent['file'], parameters['review'])
        expected = [max(8, round(native['facts'][axis] * 2 / 8) * 8) for axis in ('width', 'height')]
        if (meta['origin'] != 'process' or resources.local(owner, meta['producer']) != record.parent
                or expected != [meta['facts'][axis] for axis in ('width', 'height')]
                or native['file'] != parameters.get('approved_file')
                or resources.local(owner, full['file']) != resources.local(root, source['media']['key'])):
            raise ValueError('头肩超分与审阅原图或全身源版不一致')
    elif resources.local(owner, parent['file']) != resources.local(root, source['media']['key']):
        raise ValueError('头肩编辑底图缺少同源超分登记')
    facts = meta['facts']
    media = linked_media(base, ref['file'], 'image', '头肩编辑底图 · ' + version)
    media['originalDimensions'] = [facts['width'], facts['height']]
    return {'resource': ref['resource_id'], 'version': ref['version'], 'sourceVersion': source['version'], 'readyForLook': ready, 'media': media}


def look_cover(root, base, path, doc, name):
    cover = next((row for row in records(doc, '当前采用') if row['用途'] == '全身三视图原图'), None)
    if cover:
        ref = media_reference(root, path, cover['资源引用'])
        return linked_media(base, ref['file'], 'image', name)
    return None


def model_detail(root, identity, api, view=None, selected_look=None, history=False):
    name, path, doc, portrait = model_context(root, identity)
    base = f'{api}/shared-models/{quote(identity)}'
    look_docs = list(model_looks(root, identity, selected_look, catalog=view == 'looks' and not selected_look)) if view in (None, 'looks') else []
    allowed = linked_files(root, path, doc)
    for _, _, look_path, look_doc in look_docs:
        if view is None or selected_look:
            allowed.update(linked_files(root, look_path, look_doc))
    content = asset_content(root, path, doc, allowed, base, history=view is None or history)
    head_base = head_shoulder_base(root, identity, path, doc, content['images'], base) if view != 'looks' else None
    if view == 'looks':
        content = {'images': [], 'sections': []}
    if portrait:
        url = thumbnail_url(portrait_url(base, portrait))
        for image in content['images']:
            if image['media']['key'] == portrait['file']:
                image['media']['thumbnailUrl'] = url
    looks = []
    for look_id, look_name, look_path, look_doc in look_docs:
        media = look_cover(root, base, look_path, look_doc, look_name)
        if view == 'looks' and not selected_look:
            looks.append({'id': look_id, 'name': look_name, 'media': media,
                          'status': asset_status(look_path, look_doc)['status']})
            continue
        clothing = {}
        for row in records(look_doc, '输入记录'):
            if row['输入用途'] not in {'服装参考', '配饰参考'}:
                continue
            ref = media_reference(root, look_path, row['资源引用'])
            reference = ref['resource_id'] + '@' + ref['version']
            if reference not in clothing:
                clothing[reference] = {'reference': reference, 'executions': [],
                    'media': linked_media(base, ref['file'], 'image', row['输入用途'] + ' · ' + reference)}
            if row['执行编号'] not in clothing[reference]['executions']:
                clothing[reference]['executions'].append(row['执行编号'])
        key = look_path.relative_to(root).as_posix()
        looks.append({'id': look_id, 'name': look_name, 'media': media, 'status': asset_status(look_path, look_doc)['status'],
                      'description': fields(look_doc, '造型信息')['造型说明'],
                      'clothing': list(clothing.values()),
                      **asset_content(root, look_path, look_doc, allowed, base, history=view is None or history),
                      **({'html': linked_html(look_path.read_text('utf-8-sig').split('## 填写说明')[0], key, allowed, base)} if view is None else {}),
                      'url': base + '/files/' + quote(key, safe='/')})
    return {'id': identity, 'name': name, **content, 'looks': looks, 'headShoulderBase': head_base,
            'url': base + '/files/' + quote(path.relative_to(root).as_posix(), safe='/')}


def assembly_look_card(root, base, path, identity, name, adopted):
    read_document(root, path, template('chloe-assets', '造型说明模板.md'), {'identity': identity, 'title': name})
    face = adopted_media(root, path, base, adopted['造型面部三视图'])
    masked = adopted_media(root, path, base, adopted['全身三视图遮面版'])
    cover = adopted.get('全身三视图原图')
    media = adopted_media(root, path, base, cover)['media'] if cover else masked['media']
    return {'id': identity, 'name': name, 'media': media, 'face': face, 'masked': masked}


def assembly_look_rows(root, api, identity):
    # The second picker step only needs the two adopted views and the card cover.
    base = f'{api}/shared-models/{quote(identity)}'
    model = next(model_records(root, identity), None)
    if not model or asset_status(model[2], model[3])['status'] != '可用':
        return []
    rows = []
    for look_id, name, path, doc in model_looks(root, identity, catalog=True):
        if asset_status(path, doc)['status'] != '可用':
            continue
        adopted = {row['用途']: row for row in records(doc, '当前采用')}
        if {'造型面部三视图', '全身三视图遮面版'} <= adopted.keys():
            rows.append(AssetRow(look_id, partial(assembly_look_card, root, base, path, look_id, name, adopted),
                                 '可用', True))
    return rows


@router.get('/{identity}/assembly-looks')
def assembly_looks(identity: str, request: Request, options: AssetPage = Depends()):
    space = request_space(request)
    try:
        return respond_asset_page(request, space, 'assembly-looks', options,
                                  lambda: assembly_look_rows(space.root, space.api, identity),
                                  folders=[space.root / '综合资料'], scope=identity,
                                  source_snapshot=lambda: model_sources(space.root, identity, 'looks', catalog=True))
    except (ValueError, OSError) as error:
        raise HTTPException(409, str(error)) from error


def model_file(root, identity, key):
    _, source, doc, _ = model_context(root, identity)
    direct = linked_files(root, source, doc)
    def allowed():
        _, path, doc, _ = model_context(root, identity)
        return model_files(root, identity, path, doc)
    files = direct
    if key not in direct:
        files, _ = views.read((root, 'model-files', identity), [root / '综合资料'], allowed,
                             source_snapshot=lambda: model_sources(root, identity, 'looks'))
    if key not in files:
        raise FileNotFoundError('文件未被该模特直接引用')
    path = resources.local(root, key)
    if path.relative_to(root).as_posix() != key:
        raise FileNotFoundError('文件引用路径已改变')
    return path


def model_sources(root, identity, view, selected_look=None, *, catalog=False):
    result = asset_sources(root, root / '综合资料/共用素材/AI模特', f'{identity}-*/模特说明.md')
    if view in (None, 'looks'):
        result.update(asset_sources(root, root / '综合资料/共用素材/造型',
                                    f'{selected_look or "L*"}-*/造型说明.md', summary=catalog))
    return result


def request_space(request):
    space = request.state.workspace_space
    if space.view != 'chloe-commerce':
        raise HTTPException(404, '该空间未接入带货共用资产')
    return space


@router.get('/{identity}')
def detail(identity: str, request: Request, view: Literal['base', 'images', 'looks'] | None = None, look: str | None = None, history: bool = False):
    space = request_space(request)
    try:
        look_list = view == 'looks' and not look
        data, revision = views.read((space.api, 'shared-models', identity, view, look, history), [space.root / '综合资料'],
                                    lambda: model_detail(space.root, identity, space.api, view, look, history),
                                    source_snapshot=lambda: model_sources(space.root, identity, view, look, catalog=look_list))
        if look_list and data['looks']:
            adoptions = adoption_counts(space.root)
            if adoptions is not None:
                counts, adoption_revision = adoptions
                revision += adoption_revision
                data = {**data, 'looks': [{**item, 'adoptionCount': counts.get(item['id'], 0)}
                                          for item in data['looks']]}
        return view_response(request, revision, lambda: data)
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from error
    except ValueError as error:
        raise HTTPException(409, str(error)) from error


@router.get('/{identity}/files/{key:path}')
def linked_file(identity: str, key: str, request: Request, download: bool = False, thumbnail: int | None = None):
    space = request_space(request)
    try:
        path = model_file(space.root, identity, key)
        if thumbnail is not None and not download:
            return thumbnail_response(space, path, thumbnail)
        inline_image = path.suffix.lower() in IMAGE_EXTENSIONS
        return FileResponse(path, filename=path.name if download or not inline_image else None,
                            headers={'X-Content-Type-Options': 'nosniff', 'Content-Security-Policy': 'sandbox'})
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from error
    except ValueError as error:
        raise HTTPException(409, str(error)) from error


@router.get('/{identity}/document')
def linked_document(identity: str, path: str, request: Request):
    space = request_space(request)
    try:
        file = model_file(space.root, identity, path)
        if file.suffix.lower() == '.md':
            _, source, doc, _ = model_context(space.root, identity)
            allowed = model_files(space.root, identity, source, doc)
            base = f'{space.api}/shared-models/{quote(identity)}'
            return {'title': file.stem, 'html': linked_html(file.read_text('utf-8-sig'), path, allowed, base)}
        return documents.plain_text_preview(file)[0]
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from error
    except ValueError as error:
        raise HTTPException(409, str(error)) from error

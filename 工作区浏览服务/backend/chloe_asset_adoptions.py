"""Project Chloe's current adopted outputs back to exact shared asset inputs."""

from collections import defaultdict
from functools import lru_cache
import json
import os
from pathlib import Path
import re
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request

from backend.chloe_production import workspace
from backend.chloe_read_cache import stamp
from backend.services.read_views import view_response, views
from chloe_documents import LINK, MEDIA, MISSING, owner_for, parse, records
from chloe_init import ASSETS
import project_resources as resources

router = APIRouter(prefix='/asset-adoptions')
ASSET_PAGES = {
    '模特': ('models', 'model'), '发型': ('hair', 'hair'), '服装': ('clothing', 'clothing'),
    '配饰': ('accessories', 'accessory'), '场景': ('scenes', 'scene'),
    '声音': ('voices', 'voice'), '参考视频': ('reference-videos', 'referenceVideo'),
}


def asset_documents(root):
    for kind in (*ASSET_PAGES, '造型'):
        folder, prefix, filename = ASSETS[kind]
        for path in sorted((root/'综合资料'/folder).glob(f'{prefix}[0-9]*-*/{filename}')):
            yield kind, path


def work_documents(root):
    for path in sorted((root/'projects').glob('V[0-9]*-*/README.md')):
        if not (path.parent/'.archived').exists():
            yield path


@lru_cache(maxsize=512)
def read_doc(root, path, revision):
    return parse(resources.local(root, path).read_text('utf-8-sig'))


def completed_executions(doc):
    return {row['执行编号']: row for row in records(doc, '执行记录')
            if row['执行状态'] == '已完成'}


def evidence_files(path, execution):
    number = execution['执行编号']
    if not re.fullmatch(r'E\d{3,}', number):
        return ()
    archive = path.parent/'执行记录'/number/'执行档案.json'
    parameter = LINK.fullmatch(execution['参数记录'])
    if parameter:
        candidate = Path(os.path.normpath(path.parent/parameter[2].replace('\\', '/')))
        if candidate.suffix == '.json' and candidate.is_relative_to(archive.parent):
            return archive, candidate
    return (archive,)


def sources(root):
    paths = [path for _, path in asset_documents(root)]
    owners = [root/'综合资料']
    for readme in work_documents(root):
        owners.append(readme.parent)
        record = readme.with_name('制作记录.md')
        paths.extend((readme, record))
        if (revision := stamp(record)) is not None:
            doc = read_doc(root, record, revision)
            explicit = {row['执行编号'] for row in records(doc, '输入记录')}
            for number, execution in completed_executions(doc).items():
                if number not in explicit:
                    paths.extend(evidence_files(record, execution))
    return {path: stamp(path) for path in (*paths, *map(resources.index_path, owners))}


def fields(doc, heading):
    return {row['字段']: row['内容'] for row in records(doc, heading)}


def build(root):
    common = root/'综合资料'
    work_docs = list(work_documents(root))
    version_files = {}
    by_path = {}
    audio_keys = set()
    parents = {}
    for owner in (common, *(path.parent for path in work_docs)):
        index = resources.read_index(owner)
        if index is None:
            continue
        for entry in index['files'].values():
            key = (owner, entry['resource_id'], entry['version'])
            version_files[key] = owner/entry['file']
            by_path[version_files[key]] = key
            if entry['kind'] == '音频':
                audio_keys.add(key)
            if entry['parent']:
                parents[key] = (owner, entry['parent']['resource_id'], entry['parent']['version'])

    def reference(path, value):
        match = MEDIA.fullmatch(value)
        if not match:
            return None
        scope, resource_id, version, href = match.groups()
        owner = common if scope == '共用' else owner_for(root, path)
        key = owner, resource_id, version
        target = version_files.get(key)
        linked = Path(os.path.normpath(path.parent/href.replace('\\', '/')))
        if target is not None and (linked == target or linked.resolve() == target):
            return key
        return None

    # An execution's actual inputs explain its exact outputs. The upstream
    # execution field alone can also describe a rejected draft or a comparison.
    inputs_by_output = defaultdict(set)

    def trace_document(path, doc, *, archived_inputs=False):
        executions = completed_executions(doc)
        inputs = defaultdict(set)
        explicit = set()
        for row in records(doc, '输入记录'):
            explicit.add(row['执行编号'])
            key = reference(path, row['资源引用'])
            if key and row['执行编号'] in executions:
                inputs[row['执行编号']].add((key, False))
        for row in records(doc, '输出记录'):
            output = reference(path, row['资源引用'])
            number = row['执行编号']
            if not output or number not in executions:
                continue
            dependencies = inputs[number]
            if archived_inputs and number not in explicit:
                dependencies = recorded_inputs(path, executions[number], output, version_files, by_path, common)
            inputs_by_output[output].update(dependencies)

    declared, produced = defaultdict(set), defaultdict(set)
    assets = {}
    for kind, path in asset_documents(root):
        doc = read_doc(root, path, stamp(path))
        identity = fields(doc, '资产身份')
        asset = identity['资产编号']
        if kind == '造型':
            model = fields(doc, '造型信息')['模特编号']
            query = {'asset': 'models', 'model': model, 'modelTab': 'looks', 'look': asset}
        else:
            tab, param = ASSET_PAGES[kind]
            query = {'asset': tab, param: asset}
        category = fields(doc, '服装信息').get('服装形态', kind) if kind == '服装' else kind
        assets[asset] = {'id': asset, 'name': identity['资产名称'], 'kind': category,
                         'query': urlencode({'section': 'assets', **query})}

        def claim(values, claims):
            for value in values:
                key = reference(path, value)
                if key:
                    claims[key].add(asset)

        claim((row['资源引用'] for row in records(doc, '输出记录')), produced)
        claim((row['资源引用'] for row in records(doc, '当前采用')), declared)
        claim((row[field] for row in records(doc, '采用变更')
               for field in ('原值或原版本', '新值或新版本')), declared)
        if kind == '参考视频':
            info = fields(doc, '参考视频信息')
            claim((info['原件引用'], info['播放版本引用']), declared)
        if kind == '声音':
            claim((row['资源引用'] for row in records(doc, '参考版本')
                   if row['用途'] == '声音原始参考'), declared)
        trace_document(path, doc)

    ownership = {}
    for key in declared.keys() | produced.keys():
        claims = produced.get(key) or declared[key]
        if len(claims) == 1:
            ownership[key] = next(iter(claims))

    by_work, by_asset = {}, defaultdict(list)
    for path in reversed(work_docs):
        doc = read_doc(root, path, stamp(path))
        work = path.parent.name
        record = path.with_name('制作记录.md')
        if record.is_file():
            trace_document(record, read_doc(root, record, stamp(record)), archived_inputs=True)
        matches = defaultdict(set)
        for row in records(doc, '当前采用'):
            # Director sheets are planning material, even when a page is approved.
            if row['用途'].startswith('导演表') or row['采用依据'] in MISSING:
                continue
            starting = reference(path, row['资源引用'])
            if starting is None:
                continue
            pending = [(starting, (), False)]
            visited = set()
            while pending:
                key, via, picture_only = pending.pop()
                if key not in version_files or (key, via, picture_only) in visited or (picture_only and key in audio_keys):
                    continue
                visited.add((key, via, picture_only))
                asset = ownership.get(key)
                if asset and asset not in via:
                    matches[asset].add((key[1]+'@'+key[2], via, row['用途']))
                    via = (*via, asset)
                elif asset and asset != via[-1]:
                    # An asset's older versions can explain its current one;
                    # a cycle between different owners cannot explain a new use.
                    continue
                dependencies = inputs_by_output.get(key, set())
                if key in parents:
                    dependencies = dependencies | {(parents[key], False)}
                pending.extend((dependency, via, picture_only or picture) for dependency, picture in dependencies)
        result = []
        for asset, matches_for_asset in sorted(matches.items()):
            evidence = [{'version': version, 'via': list(via), 'purpose': purpose}
                        for version, via, purpose in sorted(matches_for_asset)]
            result.append({**assets[asset], 'evidence': evidence})
            by_asset[asset].append({'work': work, 'evidence': evidence})
        by_work[work] = result
    return by_work, by_asset


def recorded_inputs(path, execution, output, version_files, by_path, common):
    files = evidence_files(path, execution)
    if not files:
        return set()
    archive, *parameters = files
    owner = path.parent
    archive = resources.local(owner, archive)

    def linked(value, base=owner):
        if not isinstance(value, str):
            return None
        return by_path.get(Path(os.path.normpath(base/value.replace('\\', '/'))))

    if archive.is_file():
        association = json.loads(archive.read_text('utf-8-sig'))['records'].get('资源关联.json')
        if association and any(linked(row['file']) == output for row in association['outputs']):
            result = set()
            for row in association['inputs']:
                filename = row['file']
                base = common if filename.startswith('@shared/') else owner
                resource = linked(filename.removeprefix('@shared/'), base)
                if resource and resource[1:] == (row['resource_id'], row['version']):
                    result.add((resource, False))
            if result:
                return result

    # Older manual editing receipts record the actual base and replacement
    # track in the parameter file. Use them only for its stated output.
    if execution['执行类型'] != '视频处理' or not parameters:
        return set()
    parameter = resources.local(owner, parameters[0])
    if not parameter.is_file():
        return set()
    report = json.loads(parameter.read_text('utf-8-sig'))
    stated = report.get('output')
    if not isinstance(stated, dict) or linked(stated.get('path')) != output:
        return set()
    audio = report.get('audio')
    audio = audio if isinstance(audio, dict) else {}
    video = report.get('source_video')
    source_audio = report.get('source_audio')
    video = linked(video.get('path') if isinstance(video, dict) else video)
    track = linked(source_audio.get('path')) if isinstance(source_audio, dict) else None
    if track is None:
        track = linked(audio.get('source_path'), common.parent)
    return {(ref, picture) for ref, picture in (
        (video, track is not None and audio.get('original_video_audio') is False), (track, False)
    ) if ref in version_files}


def adoption_view(root):
    return views.read(('chloe-asset-adoptions', root), [], lambda: build(root),
                      source_snapshot=lambda: sources(root))


@router.get('')
def detail(request: Request, asset: str | None = None, work: str | None = None):
    space = workspace(request)
    if bool(work) == bool(asset):
        raise HTTPException(422, '请选择一份公用资产或一个作品')
    try:
        (by_work, by_asset), revision = adoption_view(space.root)
    except (ValueError, OSError, KeyError) as error:
        raise HTTPException(409, '正式采用资料读取失败：'+str(error)) from error
    if work and work not in by_work:
        raise HTTPException(404, '没有这个作品')
    return view_response(request, revision, lambda: by_work[work] if work else by_asset.get(asset, []))

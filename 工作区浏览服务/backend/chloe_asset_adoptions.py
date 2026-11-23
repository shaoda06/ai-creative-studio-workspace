"""Project Chloe's current adopted outputs back to exact shared asset inputs."""

from collections import defaultdict
from functools import cache, lru_cache
import logging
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
import execution_records as recordio
import project_resources as resources

router = APIRouter(prefix='/asset-adoptions')
logger = logging.getLogger(__name__)
READ_ERRORS = (ValueError, OSError, KeyError)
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


@lru_cache(maxsize=2048)
def read_doc(root, path, revision):
    return parse(resources.local(root, path).read_text('utf-8-sig'))


def completed_executions(doc):
    return {row['执行编号']: row for row in records(doc, '执行记录')
            if row['执行状态'] == '已完成'}


def evidence_files(path, execution):
    number = execution['执行编号']
    if not re.fullmatch(r'E\d{3,}', number):
        return ()
    directory = path.parent/'执行记录'/number
    files = (directory/recordio.ARCHIVE, directory/'资源关联.json')
    parameter = LINK.fullmatch(execution['参数记录'])
    if parameter:
        candidate = Path(os.path.normpath(path.parent/parameter[2].replace('\\', '/')))
        if candidate.suffix == '.json' and candidate.is_relative_to(directory):
            return (*files, candidate)
    return files


@lru_cache(maxsize=512)
def evidence_paths(root, record, revision):
    doc = read_doc(root, record, revision)
    explicit = {row['执行编号'] for row in records(doc, '输入记录')}
    paths = []
    for number, execution in completed_executions(doc).items():
        if number not in explicit:
            paths.extend(evidence_files(record, execution))
        elif execution['执行类型'] == '视频处理':
            files = evidence_files(record, execution)
            if len(files) == 3:
                paths.extend((files[0], files[2]))
    return paths


def sources(root):
    paths = [path for _, path in asset_documents(root)]
    owners = [root/'综合资料']
    for readme in work_documents(root):
        owners.append(readme.parent)
        record = readme.with_name('制作记录.md')
        paths.extend((readme, record))
        if (revision := stamp(record)) is not None:
            paths.extend(evidence_paths(root, record, revision))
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

    @cache
    def document_owner(path):
        return owner_for(root, path)

    @cache
    def reference(path, value):
        match = MEDIA.fullmatch(value)
        if not match:
            return None
        scope, resource_id, version, href = match.groups()
        owner = common if scope == '共用' else document_owner(path)
        if scope == '本视频' and owner == common:
            return None
        key = owner, resource_id, version
        target = version_files.get(key)
        linked = Path(os.path.normpath(path.parent/href.replace('\\', '/')))
        if target is not None and (linked == target or linked.resolve() == target):
            return key
        return None

    # An execution's actual inputs explain its exact outputs. The upstream
    # execution field alone can also describe a rejected draft or a comparison.
    inputs_by_output = defaultdict(set)
    work_outputs = defaultdict(list)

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
            if not archived_inputs:
                inputs_by_output[output].update(dependencies)
            elif output[0] == path.parent:
                work_outputs[output].append((path, executions[number], dependencies if number in explicit else None))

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

    for path in work_docs:
        record = path.with_name('制作记录.md')
        if (revision := stamp(record)) is not None:
            trace_document(record, read_doc(root, record, revision), archived_inputs=True)

    @cache
    def dependencies_of(key):
        dependencies = set(inputs_by_output.get(key, ()))
        for path, execution, explicit in work_outputs.get(key, ()):
            dependencies.update(recorded_inputs(path, execution, key, by_path, common, explicit))
        parent = parents.get(key)
        if parent is not None and all(dependency != parent for dependency, _ in dependencies):
            dependencies.add((parent, False))
        return dependencies

    by_work, by_asset = {}, defaultdict(list)
    for path in reversed(work_docs):
        doc = read_doc(root, path, stamp(path))
        work = path.parent.name
        matches = defaultdict(set)
        for row in records(doc, '当前采用'):
            # Director sheets are planning material, even when a page is approved.
            if row['用途'].startswith('导演表') or any(
                row[field] in MISSING for field in ('采用依据', '采用时间')
            ):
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
                pending.extend((dependency, via, picture_only or picture) for dependency, picture in dependencies_of(key))
        result = []
        for asset, matches_for_asset in sorted(matches.items()):
            evidence = [{'version': version, 'via': list(via), 'purpose': purpose}
                        for version, via, purpose in sorted(matches_for_asset)]
            result.append({**assets[asset], 'evidence': evidence})
            by_asset[asset].append({'work': work, 'evidence': evidence})
        by_work[work] = result
    return by_work, by_asset


def optional_evidence(owner, path):
    path = resources.local(owner, path)
    if not path.is_file():
        resources.local(owner, path.parent/recordio.ARCHIVE)
    try:
        return recordio.read(path)
    except FileNotFoundError:
        return None
    except TypeError as error:
        raise ValueError(f'执行凭据格式错误：{path.name}') from error


def recorded_inputs(path, execution, output, by_path, common, explicit):
    processing = execution['执行类型'] == '视频处理'
    if explicit is not None and not processing:
        return explicit
    files = evidence_files(path, execution)
    if not files:
        return explicit or set()
    _, association_file, *parameters = files
    owner = path.parent

    def linked(value, base=owner, *, scope=owner):
        if not isinstance(value, str):
            return None
        key = by_path.get(Path(os.path.normpath(base/value.replace('\\', '/'))))
        return key if key is not None and key[0] == scope else None

    def receipt_reference(value, base=owner, *, scope=owner, path_field='path'):
        if not isinstance(value, dict):
            return linked(value, base, scope=scope)
        key = linked(value.get(path_field), base, scope=scope)
        if key is None:
            return None
        label = ('共用' if scope == common else '本视频') + ':' + '@'.join(key[1:])
        return key if value.get('ref', label) == label else None

    result = set(explicit or ())
    if explicit is None:
        association = optional_evidence(owner, association_file)
        if association is not None:
            if not isinstance(association, dict) or any(
                not isinstance(association[field], list)
                or any(not isinstance(row, dict) or not isinstance(row['file'], str) for row in association[field])
                for field in ('inputs', 'outputs')
            ):
                raise ValueError('资源关联凭据须包含输入和输出条目')
            if any(linked(row['file']) == output and (row['resource_id'], row['version']) == output[1:]
                   for row in association['outputs']):
                for row in association['inputs']:
                    filename = row['file']
                    base = common if filename.startswith('@shared/') else owner
                    resource = linked(filename.removeprefix('@shared/'), base, scope=base)
                    if resource and resource[1:] == (row['resource_id'], row['version']):
                        result.add((resource, False))

    # Older manual editing receipts record the actual base and replacement
    # track in the parameter file. Use them only for its stated output.
    if not processing or not parameters:
        return result
    report = optional_evidence(owner, parameters[0])
    if not isinstance(report, dict):
        return result
    stated = report.get('output')
    audio = report.get('audio')
    audio = audio if isinstance(audio, dict) else {}
    track = receipt_reference(report.get('source_audio'))
    if track is None:
        track = receipt_reference(audio, common.parent, scope=common, path_field='source_path')
    if receipt_reference(audio.get('output')) == output:
        if track is not None:
            result.add((track, False))
        return result
    if receipt_reference(stated) != output:
        return result
    video = receipt_reference(report.get('source_video'))
    picture_only = audio.get('original_video_audio') is False
    if explicit is None and not result:
        return {(ref, picture) for ref, picture in ((video, picture_only), (track, False)) if ref is not None}
    if video is not None and picture_only:
        result.discard((video, False))
        result.add((video, True))
        if track is not None:
            result.add((track, False))
    return result


def adoption_view(root):
    return views.read(('chloe-asset-adoptions', root), [], lambda: build(root),
                      source_snapshot=lambda: sources(root))


def adoption_counts(root):
    try:
        (_, by_asset), revision = adoption_view(root)
    except READ_ERRORS as error:
        # The adoption detail exposes the error. Keep browsing independent of
        # an unreadable production record, and leave the affected count unset.
        logger.warning('Chloe formal adoption counts unavailable: %s', error)
        return None
    return {asset: len(works) for asset, works in by_asset.items()}, revision


@router.get('')
def detail(request: Request, asset: str | None = None, work: str | None = None):
    space = workspace(request)
    if bool(work) == bool(asset):
        raise HTTPException(422, '请选择一份公用资产或一个作品')
    try:
        (by_work, by_asset), revision = adoption_view(space.root)
    except READ_ERRORS as error:
        raise HTTPException(409, '正式采用资料读取失败：'+str(error)) from error
    if work and work not in by_work:
        raise HTTPException(404, '没有这个作品')
    return view_response(request, revision, lambda: by_work[work] if work else by_asset.get(asset, []))

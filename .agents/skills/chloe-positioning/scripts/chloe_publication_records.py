"""Resolve Chloe publication editions, preparation revisions and platform receipts."""

import re
from pathlib import Path

from chloe_documents import LINK, MISSING, has_evidence, records, resources

PUBLICATION_LINK = '[发布资料中的发布记录](<发布资料.md#发布记录>)'


def revision_id(row):
    return row['资料编号'] + '@' + row['资料版本']


def receipt_revision(row):
    return row['提交资料版本'] if row['提交资料版本'] != '未取得' else row['生效资料版本']


def read_publication(root, project, *, body=None):
    from chloe_documents import read_document, template

    path = resources.local(root, (project/'发布资料.md').relative_to(root).as_posix())
    if body is None and not path.exists():
        return None
    identity, title = project.name.split('-', 1)
    return read_document(root, path, template('chloe-handoff', '发布资料模板.md'),
                         {'identity': identity, 'title': title}, body=body)


def versioned(doc):
    return doc is not None and any(section['heading'] == '成片版本' for section in doc['sections'])


def final_path(project, reference):
    match = LINK.fullmatch(reference)
    if match and not Path(match[2]).is_absolute():
        target = (project/match[2]).resolve()
        if (target.is_relative_to(project/'成片') and target.is_file()
                and target.suffix.lower() in resources.KINDS['视频']):
            return target
    raise ValueError('成片文件必须链接本视频成片目录的实际视频')


def validate(project, path, doc):
    editions = {row['成片编号']: row for row in records(doc, '成片版本')}
    plans = {row['资料编号']: row['发布范围'] for row in records(doc, '发布计划')}
    revisions = {revision_id(row): row for row in records(doc, '发布资料')}
    for row in editions.values():
        if row['成片名称'] in MISSING:
            raise ValueError('成片版本须填写名称')
        if row['成片文件'] not in MISSING:
            final_path(project, row['成片文件'])
    if {row['资料编号'] for row in revisions.values()} != set(plans):
        raise ValueError('发布计划与资料编号不对应')
    for row in revisions.values():
        if row['成片编号'] not in editions:
            raise ValueError('发布资料引用不存在的成片编号')
        if row['挂品链接'] not in MISSING and not re.fullmatch(r'https?://\S+', row['挂品链接']):
            raise ValueError('挂品链接须为HTTP(S)原始链接')
    for row in records(doc, '发布记录'):
        submitted = row['提交资料版本']
        effective = row['生效资料版本']
        if receipt_revision(row) not in revisions or (effective != '不适用' and (
                effective not in revisions or (submitted != '未取得' and
                effective.split('@')[0] != submitted.split('@')[0]))):
            raise ValueError('发布记录须引用同一 Q 已登记的准确资料版本')
        if effective != '不适用' and (
                (submitted != '未取得' and int(effective.split('@V')[1]) <= int(submitted.split('@V')[1]))
                or row['发布进展'] in {'待提交', '失败'}
                or not has_evidence(path, row['结果证据'])):
            raise ValueError('生效资料版本须为有平台证据的同次发布后续版本')
        if submitted != '未取得' and effective != '不适用' and any(
                revisions[effective][field] != revisions[submitted][field] for field in ('平台', '账号', '成片编号')):
            raise ValueError('生效版本须沿用同一平台、账号和成片')
        if any(editions[revisions[key]['成片编号']]['成片文件'] in MISSING
               for key in (submitted, effective) if key not in MISSING):
            raise ValueError('发布记录引用的资料须有已登记的成片文件')
        if row['发布方式'] == '定时发布' and row['计划发布时间'] in MISSING:
            raise ValueError('定时发布缺少计划发布时间')
        if row['发布进展'] == '已发布' and (
                row['授权依据'] in MISSING or not has_evidence(path, row['结果证据'])):
            raise ValueError('已发布记录须有实际授权与发布结果证据')


def publication_history(project, readme, publication):
    if versioned(publication):
        return project/'发布资料.md', records(publication, '发布记录')
    return project/'README.md', records(readme, '发布记录')


def publication_status(progress, publication):
    if not versioned(publication):
        return progress
    plans = {row['资料编号']: row['发布范围'] for row in records(publication, '发布计划')}
    scoped = {key for key, scope in plans.items() if scope == '纳入'}
    unresolved = {key for key, scope in plans.items() if scope == '待确认'}
    published = {receipt_revision(row).split('@')[0] for row in records(publication, '发布记录')
                 if row['发布进展'] == '已发布'} & (scoped | unresolved)
    if scoped and scoped <= published and unresolved <= published:
        return '已发布'
    if published:
        return '部分发布'
    return progress


def video_progress(readme):
    progress = {row['字段']: row['内容'] for row in records(readme, '定位与当前进度')}
    progress['视频状态'] = publication_status(progress['视频状态'], readme.get('publication'))
    return progress

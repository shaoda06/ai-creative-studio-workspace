"""Migrate existing Chloe publication records after a read-only validation pass."""

import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import tempfile

from chloe_publication_browser import project_context
from chloe_documents import LINK, MISSING, SKILLS, parse, read_document, records, template
from chloe_publication_records import PUBLICATION_LINK, final_path, read_publication, versioned

SETTINGS = {'自主声明': '自主声明', '可见范围': '可见范围', '保存权限': '保存权限',
            '发布方式': '拟定发布方式', '确认排期': '确认排期'}


def migration(root, name, names, scopes, observed):
    project, identity, title, readme = project_context(root, name)
    readme_path, release_path = project/'README.md', project/'发布资料.md'
    if not release_path.is_file():
        return project, {}
    before = {path: path.read_bytes() for path in (readme_path, release_path)}
    old_readme, old_release = (before[path].decode('utf-8') for path in before)
    release = read_publication(root, project, body=old_release)
    if versioned(release):
        return project, {}
    materials = {row['资料编号']: row for row in records(release, '发布资料')}
    unknown = (set(names) | set(scopes) | observed) - materials.keys()
    if unknown:
        raise ValueError('指定了不存在的发布资料：'+ '、'.join(sorted(unknown)))
    settings = {}
    section = release['sections'][0]
    key = None
    for line in section['text']:
        match = re.fullmatch(r'- \*\*([^*]+)\*\*[：:]\s*(.+)', line.strip())
        if not match:
            continue
        field, value = match.groups()
        if field == '资料编号':
            key = value.rstrip('。')
            if key == '对应上表的 Q 编号':
                key = None
                continue
            if key not in materials or key in settings:
                raise ValueError('原发布设置的 Q 编号缺失或重复：'+key)
            settings[key] = {}
        elif field in SETTINGS:
            if key is None and value.rstrip('。') == '待确定':
                continue
            if key is None or SETTINGS[field] in settings[key]:
                raise ValueError('原发布设置缺少所属 Q 或字段重复：'+field)
            clean = value.rstrip('。')
            settings[key][SETTINGS[field]] = clean if clean in MISSING else value.replace('|', '&#124;')
    editions, plans, revisions, history = {}, [], [], []
    published = set()
    for row in records(readme, '发布记录'):
        link = LINK.fullmatch(row['文案'])
        if not link or link[2].split('#')[0] != '发布资料.md' or link[1] not in materials:
            raise ValueError('无法从原记录确定唯一发布资料：'+row['发布编号'])
        key = link[1]
        material = materials[key]
        if (final_path(project, row['发布文件']) != final_path(project, material['成片文件'])
                or any(row[actual] != material[planned] for actual, planned in (
                    ('标签', '话题'), ('款式或SKU', '款式或SKU'), ('挂品链接', '挂品链接'),
                    ('横版封面引用', '横版封面引用'), ('竖版封面引用', '竖版封面引用')))):
            raise ValueError('原记录与资料有差异，须核对实际版本后迁移：'+row['发布编号'])
        published.add(key)
        revision = key+'@V001'
        actual_evidence = row['结果证据']
        if key in observed and settings.get(key, {}).get('确认排期', '待核实') not in MISSING:
            actual_evidence += ' '+settings[key].pop('确认排期')
        history.append({**row, '提交资料版本': '未取得' if key in observed else revision,
                        '生效资料版本': revision if key in observed else '不适用', '提交时间': '未取得',
                        '结果证据': actual_evidence})
        if key in observed and material['建议发布时间'] == row['计划发布时间']:
            material['建议发布时间'] = '未取得'
    if not observed <= published:
        raise ValueError('只有存在原平台结果的资料才能按已核实版本迁移')
    for key, material in materials.items():
        reference = material['成片文件']
        file = final_path(project, reference) if reference not in MISSING else None
        label = names.get(key, file.stem if file else key)
        edition_key = (label, file)
        if edition_key not in editions:
            editions[edition_key] = {'成片编号': f'CF{len(editions)+1:03d}', '成片名称': label,
                                     '成片文件': reference}
        plans.append({'资料编号': key, '发布范围': scopes.get(key, '纳入' if key in published or
                      len(materials) == 1 else '待确认')})
        revisions.append({**material, '资料版本': 'V001', '成片编号': editions[edition_key]['成片编号'],
                          **dict.fromkeys(SETTINGS.values(), '待核实'),
                          **settings.get(key, {})})
    schema = template('chloe-handoff', '发布资料多版本模板.md').read_text('utf-8')
    schema = (schema.replace('{{identity}}', identity).replace('{{title}}', title)
              .replace('{{skills}}', Path(os.path.relpath(SKILLS, project)).as_posix()))
    sections = dict(zip(('成片版本', '发布计划', '发布资料', '发布记录'),
                        (editions.values(), plans, revisions, history)))
    columns_by_heading = {section['heading']: section['tables'][0]['columns']
                          for section in parse(schema)['sections']}
    parts = re.split(r'(?m)(?=^## )', schema)
    for index, part in enumerate(parts[1:], 1):
        heading = part.splitlines()[0][3:]
        rows = ['| '+' | '.join(re.sub(r'\(<([^>]+)>\)', lambda match: match[0].replace('\\', '/'),
                                     row[column]) for column in columns_by_heading[heading])+' |'
                for row in sections[heading]]
        parts[index] = part.rstrip()+'\n'+(''.join(row+'\n' for row in rows))+'\n'
    new_release = ''.join(parts).rstrip()+'\n'
    new_readme = re.sub(r'(?ms)^## 发布记录\s*\n.*?(?=^## |\Z)',
                        '## 发布记录\n\n'+PUBLICATION_LINK+'\n\n', old_readme, count=1)
    new_readme = new_readme.replace('| 视频状态 | 已发布 |', '| 视频状态 | 待发布 |', 1)
    checked = read_publication(root, project, body=new_release)
    read_document(root, readme_path, template('chloe-creative', '视频README模板.md'),
                  {'identity': identity, 'title': title}, body=new_readme, publication=checked)
    return project, {release_path: (before[release_path], new_release.encode('utf-8')),
                     readme_path: (before[readme_path], new_readme.encode('utf-8'))}


def save(project, changes, backup_root):
    backup = backup_root/project.name
    backup.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix='.publication-migration-', dir=project) as directory:
        staged = Path(directory)
        for path, (before, after) in changes.items():
            (backup/path.name).write_bytes(before)
            (staged/path.name).write_bytes(after)
        if any(path.read_bytes() != before for path, (before, _) in changes.items()):
            raise ValueError('资料已变化，请重新预检')
        applied = []
        try:
            for path in changes:
                if path.read_bytes() != changes[path][0]:
                    raise ValueError('资料已变化，请重新预检')
                (staged/path.name).replace(path)
                applied.append(path)
        except (OSError, ValueError):
            for path in reversed(applied):
                if path.read_bytes() == changes[path][1]:
                    restore = staged/path.name
                    restore.write_bytes(changes[path][0])
                    restore.replace(path)
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('video')
    parser.add_argument('--edition', action='append', default=[], metavar='Q001=成片名称')
    parser.add_argument('--scope', action='append', default=[], metavar='Q001=发布范围')
    parser.add_argument('--observed', action='append', default=[], metavar='Q001')
    parser.add_argument('--backup-dir', type=Path, help='指定备份目录后才写入，否则只预检')
    args = parser.parse_args()
    project, changes = migration(args.root.resolve(), args.video,
                                 dict(value.split('=', 1) for value in args.edition),
                                 dict(value.split('=', 1) for value in args.scope), set(args.observed))
    if not changes:
        print(project.name+'：无需迁移')
    elif args.backup_dir:
        backup = args.backup_dir.resolve()/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        save(project, changes, backup)
        print(project.name+'：迁移完成，备份 '+str(backup/project.name))
    else:
        print(project.name+'：迁移预检通过')


if __name__ == '__main__':
    main()

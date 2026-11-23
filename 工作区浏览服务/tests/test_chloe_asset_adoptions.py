from pathlib import Path
import json
import os
import tempfile
import unittest

from backend.chloe_asset_adoptions import adoption_view
from project_resources import index_path


def table(heading, columns, rows):
    return '\n'.join([f'## {heading}', '', '| '+' | '.join(columns)+' |',
                      '| '+' | '.join(['---']*len(columns))+' |',
                      *('| '+' | '.join(row)+' |' for row in rows), ''])


def document(path, *sections):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('# 隔离资料\n\n'+'\n'.join(sections), 'utf-8')


class AssetAdoptionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1])
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.common = self.root/'综合资料'
        self.files = {}

    def resource(self, owner, identity, version='V001', parent=None):
        kind = {'IMG': '图片', 'VID': '视频'}[identity.split('-')[0]]
        relative = f'资源/{kind}/{identity}/{version}/{identity}.sample'
        self.files.setdefault(owner, {})[relative] = dict(resource_id=identity, version=version,
                                                          file=relative, kind=kind, parent=parent)
        return owner, identity, version, owner/relative

    def reference(self, doc, resource):
        owner, identity, version, path = resource
        scope = '共用' if owner == self.common else '本视频'
        relative = Path(os.path.relpath(path, doc.parent)).as_posix()
        return f'[{scope}:{identity}@{version}](<{relative}>)'

    def asset(self, identity, kind, uses, current=None):
        path = self.common/'共用素材'/('AI模特' if kind == '模特' else kind)/f'{identity}-测试'/f'{kind}说明.md'
        self.lineage(path, uses, [
            table('资产身份', ['字段', '内容'], [('资产编号', identity), ('资产名称', f'{identity}测试')]),
            table('服装信息', ['字段', '内容'], [('服装形态', '套装' if identity=='O002' else '单件')]),
            table('造型信息', ['字段', '内容'], [('模特编号', 'M001')]),
            table('当前采用', ['用途', '资源引用'], [('正式图', self.reference(path, current))] if current else []),
        ])

    def lineage(self, path, runs, initial=()):
        document(path, *initial,
                 table('执行记录', ['执行编号', '执行状态', '执行类型', '参数记录'],
                       [(number, '已完成', '生成', '不适用') for number, _, _ in runs]),
                 table('输出记录', ['执行编号', '资源引用'],
                       [(number, self.reference(path, output)) for number, output, _ in runs]),
                 table('输入记录', ['执行编号', '资源引用'],
                       [(number, self.reference(path, source)) for number, _, inputs in runs for source in inputs]))

    def adopt(self, work, *resources):
        path = work/'README.md'
        document(path, table('当前采用', ['用途', '资源引用', '采用依据'],
                             [(purpose, self.reference(path, resource), '采用证据') for purpose, resource in resources]))

    def indexes(self):
        for owner, entries in self.files.items():
            path = index_path(owner)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({'format': 1, 'files': entries}), 'utf-8')

    def test_current_versions_direct_and_indirect_are_deduplicated(self):
        work = self.root/'projects/V001-测试'
        another = self.root/'projects/V002-测试'
        shirt = self.resource(self.common, 'IMG-shirt')
        outfit = self.resource(self.common, 'IMG-outfit')
        hair = self.resource(self.common, 'IMG-old')
        new_hair = self.resource(self.common, 'IMG-new')
        old_look = self.resource(self.common, 'IMG-look')
        new_look = self.resource(self.common, 'IMG-look', 'V002')
        draft = self.resource(self.common, 'IMG-prop')
        selected = self.resource(work, 'VID-selected')
        trial = self.resource(work, 'VID-trial')
        self.asset('O001', '服装', [], shirt)
        self.asset('O002', '服装', [('E001', outfit, [shirt])], outfit)
        self.asset('H001', '发型', [], hair)
        self.asset('H002', '发型', [], new_hair)
        self.asset('C001', '配饰', [], draft)
        self.asset('L001', '造型', [('E001', old_look, [outfit, hair]), ('E002', new_look, [new_hair])], new_look)
        self.lineage(work/'制作记录.md', [('E001', selected, [old_look, shirt]), ('E002', trial, [draft])])
        self.adopt(work, ('已采用视频', selected), ('导演表/第1页', trial))
        self.adopt(another, ('服装输入', shirt))
        self.indexes()

        (works, assets), revision = adoption_view(self.root)
        self.assertEqual(set(assets), {'O001', 'O002', 'H001', 'L001'})
        self.assertEqual(len(assets['O001']), 2)
        self.assertEqual({tuple(item['via']) for item in assets['O001'][-1]['evidence']}, {(), ('L001', 'O002')})
        self.assertEqual({row['id'] for row in works[work.name]}, {'O001', 'O002', 'H001', 'L001'})
        self.assertEqual(adoption_view(self.root)[1], revision)

        self.adopt(work, ('换用素材', new_look))
        (updated, assets), new_revision = adoption_view(self.root)
        self.assertNotEqual(revision, new_revision)
        self.assertEqual({row['id'] for row in updated[work.name]}, {'H002', 'L001'})
        self.assertEqual(len(assets['O001']), 1)

    def test_exact_output_recovers_saved_execution_inputs(self):
        work = self.root/'projects/V001-测试'
        source = self.resource(self.common, 'IMG-asset')
        other = self.resource(self.common, 'IMG-other')
        output = self.resource(work, 'VID-film')
        self.asset('O001', '服装', [], source)
        self.asset('O002', '服装', [], other)
        self.lineage(work/'制作记录.md', [('E001', output, [])])
        self.adopt(work, ('正式成片', output))
        self.indexes()
        archive = work/'执行记录/E001/执行档案.json'
        archive.parent.mkdir(parents=True)
        archive.write_text(json.dumps({'records': {'资源关联.json': {
            'inputs': [
                dict(file='@shared/'+source[3].relative_to(self.common).as_posix(), resource_id=source[1], version='V001'),
                dict(file='@shared/'+other[3].relative_to(self.common).as_posix(), resource_id=other[1], version='V009'),
            ],
            'outputs': [dict(file=output[3].relative_to(work).as_posix())],
        }}}), 'utf-8')
        (_, assets), _ = adoption_view(self.root)
        self.assertEqual(set(assets), {'O001'})

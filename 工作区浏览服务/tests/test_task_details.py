"""Read-only details, evidence-based outputs and safe project file links."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import httpx
from fastapi import FastAPI
from backend import main
import project_resources as resourceio
from backend.services.comfy_segments import SegmentPlan
from backend.services.task_details import task_detail
from backend.services.project_files import ProjectFiles
from backend.services.workspaces import Workspaces
from tests import test_comfy_tasks as task_tests


class DetailTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = task_tests.TaskTests.asyncSetUp
    asyncTearDown = task_tests.TaskTests.asyncTearDown
    seed = task_tests.TaskTests.seed

    async def test_completed_transfer_times_outputs_and_merged_notification_are_read_only(self):
        self.seed('completed', 'acknowledged')
        output = Path(self.data.outputs[0].path)
        output.parent.mkdir()
        output.write_bytes(b'test media')
        self.store.save('task', enqueued_url='http://primary.invalid', ended_at='2026-10-11T00:00:00+08:00',
                        collected=1, notices=[{'desktop': 'private desktop'}])
        self.store.record('task', 'transfer', 'accepted', source_url='http://primary.invalid', target_url=self.data.url)
        self.store.record('task', 'director', 'progress', segment=1)
        self.store.record('task', 'download', 'success', path=str(output))
        self.store.record('task', 'collection', 'completed')
        self.store.record('task', 'notification', 'sent', notification_id='batch', message='private notification')
        self.store.db.execute('INSERT INTO notification_batches VALUES (?,?,?,?,?)',
                              ('batch', 'thread', json.dumps(['task', 'other']), 'private payload', 'acknowledged'))
        self.store.db.commit()
        before = self.store.db.total_changes
        with patch.object(self.store.client, 'download') as download, patch.object(self.store.client, 'submit') as submit:
            result = await task_detail(self.store, 'task')
        download.assert_not_called()
        submit.assert_not_called()
        self.assertEqual(before, self.store.db.total_changes)
        self.assertEqual(result['summary']['enqueued_url'], 'http://primary.invalid')
        self.assertEqual(result['summary']['ended_at'], '2026-10-11T00:00:00+08:00')
        self.assertEqual(result['summary']['collected_at'], result['events'][2]['time'])
        self.assertEqual([event['stage'] for event in result['events']], ['transfer', 'download', 'collection', 'notification'])
        self.assertEqual(result['outputs'][0]['status'], 'saved')
        self.assertEqual(result['outputs'][0]['bytes'], 10)
        self.assertIn('/files/', result['outputs'][0]['url'])
        self.assertEqual(result['notification_batches'][0]['task_count'], 2)
        serialized = json.dumps(result)
        for private in ('private-pipe', 'listener-id', 'private desktop', 'private payload', 'private notification', 'workflow'):
            self.assertNotIn(private, serialized)

    async def test_file_existence_does_not_prove_collection_and_missing_saved_output_is_explicit(self):
        self.seed('collection_failed')
        output = Path(self.data.outputs[0].path)
        output.parent.mkdir()
        output.write_bytes(b'unconfirmed')
        self.assertEqual((await task_detail(self.store, 'task'))['outputs'][0]['status'], 'pending')
        self.store.record('task', 'download', 'failed', path=str(output), error='HTTP 503')
        failed = (await task_detail(self.store, 'task'))['outputs'][0]
        self.assertEqual((failed['status'], failed['error']), ('failed', 'HTTP 503'))
        self.store.record('task', 'download', 'success', path=str(output))
        output.unlink()
        missing = (await task_detail(self.store, 'task'))['outputs'][0]
        self.assertEqual(missing['status'], 'missing')
        self.assertIsNone(missing['url'])

    async def test_director_success_and_missing_report_output_remain_separate(self):
        self.seed('collection_failed')
        self.data.task_type = 'video-first-pass'
        self.data.outputs = []
        self.data.segment_plan = SegmentPlan(director_node='1', report_node='2', output_root='/output', targets=[
            dict(index=index, path=str(self.project / f'{index}.mp4'), response_name=f'{index}.json') for index in (0, 1)])
        (self.record / '输入映射.json').write_text(json.dumps({'selected_indices': [0, 1], 'segments': [
            {'segment': f'EP001-C001-P00{index + 1}', 'round': 'R001', 'local_execution_dir': '执行附件'} for index in (0, 1)]}))
        first = self.project / '0.mp4'
        first.write_bytes(b'video')
        self.store.record('task', 'download', 'success', path=str(first))
        self.store.record('task', 'download', 'failed', identity='EP001-C001-P002-R001-一采', error='最终报告缺少该段的保存路径')
        outputs = (await task_detail(self.store, 'task'))['outputs']
        self.assertEqual([item['status'] for item in outputs], ['saved', 'failed'])
        self.assertEqual(outputs[1]['error'], '最终报告缺少该段的保存路径')
        # Older rows may retain only per-output state, without the event log or mapping file.
        self.store.db.execute('DELETE FROM task_events WHERE task_id=?', ('task',))
        (self.record / '输入映射.json').unlink()
        self.store.rows['task']['state']['segments'] = {
            '0': {'identity': 'EP001-C001-P001-R001-一采', 'path': str(first), 'check': '已取回'},
            '1': {'identity': 'EP001-C001-P002-R001-一采', 'check': '取回失败', 'error': '最终报告缺少该段的保存路径'}}
        outputs = (await task_detail(self.store, 'task'))['outputs']
        self.assertEqual([item['status'] for item in outputs], ['saved', 'failed'])
        self.assertEqual(outputs[1]['error'], '最终报告缺少该段的保存路径')

    async def test_outside_project_and_hidden_files_have_no_links(self):
        self.seed()
        for path in (self.root / 'outside.png', self.project / '.private.png'):
            path.write_bytes(b'private')
            self.data.outputs[0].path = str(path)
            self.store.record('task', 'download', 'success', path=str(path))
            result = (await task_detail(self.store, 'task'))['outputs'][0]
            self.assertIsNone(result['url'])
            self.assertIsNone(result['bytes'])

    async def test_legacy_without_events_does_not_invent_times_or_saved_evidence(self):
        self.seed('cancelled')
        result = await task_detail(self.store, 'task')
        self.assertEqual(result['events'], [])
        self.assertIsNone(result['summary']['collected_at'])
        self.assertIsNone(result['summary']['started_at'])
        self.assertEqual(result['outputs'][0]['status'], 'pending')

    async def test_legacy_completed_direct_outputs_use_collection_counts(self):
        self.seed('completed')
        output = Path(self.data.outputs[0].path)
        output.parent.mkdir()
        output.write_bytes(b'old output')
        result = await task_detail(self.store, 'task')
        self.assertEqual(result['outputs'][0]['status'], 'pending')
        self.store.save('task', collected=1)
        result = await task_detail(self.store, 'task')
        self.assertEqual(result['outputs'][0]['status'], 'saved')
        self.assertIsNone(result['outputs'][0]['downloaded_at'])

    async def test_legacy_verified_segment_links_to_its_registered_resource(self):
        self.seed('completed')
        identity = 'EP001-C001-P001-R001-一采'
        original = f'09-剧集制作/EP001/其他资料/候选视频/{identity}.mp4'
        media = self.project / f'资源/视频/VID-example/V001/{identity}.mp4'
        media.parent.mkdir(parents=True)
        media.write_bytes(b'migrated media')
        self.data.outputs = []
        self.data.task_type = 'video-first-pass'
        self.data.segment_plan = SegmentPlan(director_node='1', report_node='2', output_root='/output')
        (self.record / '输入映射.json').write_text(json.dumps({'selected_indices': [0], 'segments': [
            {'segment': 'EP001-C001-P001', 'round': 'R001', 'local_execution_dir': '执行附件'}]}))
        self.store.save('task', collected=1, segments={
            '0': {'identity': identity, 'path': original, 'check': '已核对不变'}})
        with resourceio.edit_index(self.project) as index:
            index['aliases'][original] = media.relative_to(self.project).as_posix()
        row = self.store.rows['task']
        row.pop('_record_paths')
        row['state'] = self.store.record_paths('task').convert(row['state'])
        self.assertEqual(row['state']['segments']['0']['path'], str(media))
        output = (await task_detail(self.store, 'task'))['outputs'][0]
        self.assertEqual((output['status'], output['bytes']), ('saved', len(b'migrated media')))
        self.assertTrue(output['url'].endswith('.mp4'))
        self.assertIsNone(output['downloaded_at'])
        self.assertEqual(ProjectFiles(self.root / 'projects').file(self.project.name, original), media)

    async def test_http_missing_task_and_corrupt_mapping_are_distinct(self):
        api = FastAPI()
        api.add_api_route('/tasks/{key}', main.comfy_task_detail, methods=['GET'])
        api.state.comfy_tasks = self.store
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url='http://test') as client:
            self.assertEqual((await client.get('/tasks/missing')).status_code, 404)
            self.seed()
            self.data.segment_plan = SegmentPlan(director_node='1', report_node='2', output_root='/output')
            (self.record / '输入映射.json').write_text('{broken')
            response = await client.get('/tasks/task')
            self.assertEqual(response.status_code, 503)
            self.assertIn('任务详情读取失败', response.json()['detail'])

    async def test_historical_links_open_from_another_space_after_source_removal(self):
        self.seed('completed', 'acknowledged')
        target = self.root / 'iris'
        archive = target / 'projects/归档项目/归档/原项目'
        record = archive / '执行附件/任务001'
        record.mkdir(parents=True)
        (record / '后台任务状态.json').write_text('{}')
        (archive / '候选').mkdir()
        (archive / '候选/result.png').write_bytes(b'archived result')
        self.store.record('task', 'download', 'success', path=self.data.outputs[0].path)
        before = self.store.db.total_changes
        self.project.rename(self.root / 'retired-source')
        runtime = self.root / 'runtime'
        (runtime / 'workspaces.json').write_text(json.dumps([{
            'id': 'archive-space', 'name': '归档空间', 'path': str(target),
            'task_history_archives': [{'source_space': 'nora', 'project': '归档项目',
                                       'directory': '归档/原项目', 'task_ids': ['task']}],
        }]))
        api = FastAPI()
        api.add_api_route('/tasks/{key}', main.comfy_task_detail, methods=['GET'])
        api.state.comfy_tasks = self.store
        api.state.workspaces = Workspaces(self.root, runtime, ProjectFiles(self.root / 'projects'), 'test')
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url='http://test') as client:
            response = await client.get('/tasks/task')
        self.assertEqual(response.status_code, 200, response.text)
        detail = response.json()
        self.assertEqual(detail['summary']['project'], '测试项目')
        self.assertEqual(detail['outputs'][0]['status'], 'saved')
        for item in [detail['outputs'][0], *detail['records']]:
            self.assertTrue(item['url'].startswith('/api/workspaces/archive-space/projects/'))
        self.assertEqual(len(detail['records']), 1)

        project_root = target / 'projects/归档项目'
        archived_copy = archive.rename(self.root / '离线归档')
        with self.assertRaisesRegex(ValueError, '历史任务归档登记无效'):
            Workspaces(self.root, runtime, ProjectFiles(self.root / 'projects'), 'test')
        (project_root / 'README.md').write_text(
            '- 项目管理状态：已归档\n- 归档原因：暂缓制作\n'
            '- 最近归档时间：2026-12-06T12:00:00-06:00\n- 最近恢复时间：无\n'
            '- 2026-12-06T12:01:00-06:00：现行百度网盘归档包为 `我的应用数据/bdpan/示例.tar.gz`。\n'
            '- 2026-12-06T12:02:00-06:00：本地腾盘已完成。实测净增 1024 字节。\n',
            encoding='utf-8',
        )
        api.state.workspaces = Workspaces(self.root, runtime, ProjectFiles(self.root / 'projects'), 'test')
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url='http://test') as client:
            response = await client.get('/tasks/task')
            self.assertEqual(response.status_code, 200, response.text)
            output = response.json()['outputs'][0]
            self.assertEqual((output['status'], output['url']), ('missing', None))
            self.assertEqual(response.json()['records'], [])

            restored = project_root / '98-归档/原项目'
            restored.parent.mkdir()
            archived_copy.rename(restored)
            with resourceio.edit_index(project_root) as index:
                index['aliases']['归档/原项目'] = '98-归档/原项目'
            response = await client.get('/tasks/task')
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()['outputs'][0]['status'], 'saved')
            self.assertTrue(response.json()['outputs'][0]['url'].startswith('/api/workspaces/archive-space/projects/'))
            self.assertEqual(len(response.json()['records']), 1)
        self.assertEqual(self.store.db.total_changes, before)


if __name__ == '__main__':
    unittest.main()

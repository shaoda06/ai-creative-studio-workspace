from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from songssx_workflow import (GUIDE, GUIDE_IMAGE, SAMPLER, SAVE, TRIM, loop_node_ids, prepare, validate,
                              validate_dimensions, validate_shots, video_references)


def prompt(description):
    return (
        'subject_definitions: <Picture 1> sets the room.\n'
        'summary: A pause.\nretention_analysis: Keep the room.\n'
        f'detailed_description: {description}\n'
        'overall_soundscape: Room tone.\nnon_diegetic_music: N/A'
    )


class ShotChecks(unittest.TestCase):
    def test_requires_contiguous_shots_starting_with_shot_one(self):
        for description in ('Hold.', '[Shot 2] At 00:01.000, cut.',
                            '[Shot 1] Hold. [Shot 3] At 00:01.000, cut.',
                            '[Shot 1] Hold. [Shot 1] Hold.'):
            with self.subTest(description=description), self.assertRaisesRegex(ValueError, '连续镜号'):
                validate_shots(prompt(description), 2, 124, 22)

    def test_accepts_continuous_shot_and_cuts_at_rounded_overlap_boundary(self):
        validate_shots(prompt('[Shot 1] The same shot continues.'), 2, 124, 22)
        for overlap, timestamp in ((22, '00:00.917'), (5, '00:00.208')):
            with self.subTest(overlap=overlap):
                validate_shots(prompt(f'[Shot 1] Hold. [Shot 2] At {timestamp}, cut.'), 2, 124, overlap)

    def test_rejects_early_missing_repeated_and_out_of_range_cut_times(self):
        for next_shots, error in (
            ('[Shot 2] At 00:00.400, cut.', '重叠区内'),
            ('[Shot 2] Cut to a new angle.', '标出切镜时码'),
            ('[Shot 2] At 00:01.000, cut. [Shot 3] At 00:01.000, cut.', '严格递增'),
            ('[Shot 2] At 00:06.000, cut.', '采样区间内'),
        ):
            with self.subTest(next_shots=next_shots), self.assertRaisesRegex(ValueError, error):
                validate_shots(prompt(f'[Shot 1] Hold. {next_shots}'), 2, 124, 22)

    def test_checks_both_dimension_limits_and_alignment(self):
        validate_dimensions(32, 16384)
        for width, height in ((0, 736), (1280, 16416), (16416, 736), (1280, 735)):
            with self.subTest(width=width, height=height), self.assertRaisesRegex(ValueError, '对齐 32'):
                validate_dimensions(width, height)


class VideoReferences(unittest.TestCase):
    def test_timeline_order_uses_the_intersection_with_each_gen(self):
        clips = [dict(start=8, duration=8), dict(start=0, duration=8), dict(start=6, duration=4)]
        self.assertEqual(video_references(clips, 0, 192), [(1, 8), (2, 2)])
        self.assertEqual(video_references(clips, 192, 384), [(2, 2), (0, 8)])
        self.assertEqual(video_references(clips, 144, 336), [(1, 2), (2, 4), (0, 6)])
        self.assertEqual(video_references([dict(start=0, duration=8)] * 2, 0, 192), [(0, 8), (1, 8)])


class ImageGuide(unittest.TestCase):
    def test_short_scene_with_a_real_guide_binding_and_editable_video(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'guide.png').touch()
            (root / 'motion.mp4').touch()
            documents = SimpleNamespace(new_json=lambda *_: None)
            text = prompt('[Shot 1] Retain the movement of <Video 1>.').replace(
                '<Picture 1> sets the room.', '<Video 1> sets the motion; <Audio 1> is the source mix.')
            spec = dict(title='Short scene', record_dir='proof', output='candidate.mp4', songssx=dict(
                width=1280, height=736, seed=7, remote_prefix='video/proof',
                configuration=dict(high_steps=4, scene_type='dialogue', speed=None, loras=[]),
                reference_videos=[dict(file='motion.mp4', start=0, duration=107/24)],
                image_guide=dict(file='guide.png', frame=31),
                segments=[dict(p='P001', duration=103/24, overlap_frames=0, prompt=text)]))
            with patch('songssx_workflow.probe', return_value=dict(duration=107/24, audio=[{}])):
                task = prepare(root, spec, documents)
                invalid = deepcopy(spec)
                invalid['songssx']['image_guide']['frame'] = 103
                with self.assertRaisesRegex(ValueError, '计划保留帧'):
                    prepare(root, invalid, documents)
            api, plan, uploads = (task[key] for key in ('workflow', 'video_plan', 'uploads'))
            outputs = [SimpleNamespace(**item) for item in task['outputs']]
            self.assertEqual(plan['segments'][0]['generation_frames'], [0, 107])
            self.assertEqual(plan['segments'][0]['output_frames'], [0, 103])
            self.assertEqual(api[GUIDE]['inputs']['frame_idx'], 31)
            self.assertEqual(api[GUIDE]['inputs']['image'], [GUIDE_IMAGE, 0])
            self.assertEqual(api[SAMPLER]['inputs']['positive'], [GUIDE, 0])
            self.assertEqual(api[TRIM]['inputs']['output_frames'], 103)
            validate(api, plan, outputs, uploads)
            with self.assertRaisesRegex(ValueError, '实际上传目标'):
                validate(api, plan, outputs, uploads[:-1])
            api[SAMPLER]['inputs']['positive'] = api[GUIDE]['inputs']['positive']
            with self.assertRaisesRegex(ValueError, '连到采样条件'):
                validate(api, plan, outputs, uploads)

    def test_multi_gen_guides_share_a_scene_and_keep_an_unguided_gen(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for file in ('first.png', 'third.png', 'motion.mp4'):
                (root / file).touch()
            docs = {}
            documents = SimpleNamespace(new_json=lambda path, obj: docs.update({path.name: obj}))
            text = prompt('[Shot 1] Follow <Video 1>.').replace(
                '<Picture 1> sets the room.', '<Video 1> sets motion; <Audio 1> is the source mix.')
            spec = dict(title='Multi GEN', record_dir='proof', output='scene.mp4', songssx=dict(
                width=1280, height=736, seed=7, remote_prefix='video/proof',
                configuration=dict(high_steps=4, scene_type='dialogue', speed=None, loras=[]),
                reference_videos=[dict(file='motion.mp4', start=i*107/24, duration=107/24) for i in range(3)],
                segments=[dict(p=f'P{i:03d}', duration=4, overlap_frames=0, prompt=text) for i in range(1,4)]))
            for index,file in ((0,'first.png'), (2,'third.png')):
                spec['songssx']['segments'][index]['first_frame_guide'] = file
            with patch('songssx_workflow.probe', return_value=dict(duration=107/24, audio=[{}])):
                task = prepare(root, spec, documents)
                spec['songssx']['segments'][2]['overlap_frames'] = 1
                with self.assertRaisesRegex(ValueError, '0 帧入段重叠'):
                    prepare(root, spec, documents)
            api, plan, uploads = (task[key] for key in ('workflow', 'video_plan', 'uploads'))
            outputs = [SimpleNamespace(**item) for item in task['outputs']]
            validate(api, plan, outputs, uploads)
            self.assertEqual([row.get('first_frame_guide', False) for row in plan['segments']], [True, False, True])
            load1, load3 = (loop_node_ids(i)[2] for i in (1,3))
            files = {entry['node']: Path(entry['file']).name for entry in uploads}
            self.assertEqual((files[load1], files[load3]), ('first.png', 'third.png'))
            guide1 = loop_node_ids(1)[3]
            _, encoder2, _, guide2, prep2, _, archive2 = loop_node_ids(2)
            _, _, _, guide3, prep3, _, archive3 = loop_node_ids(3)
            self.assertNotIn(guide2, api)
            self.assertEqual(api[prep2]['inputs']['positive'], [encoder2, 0])
            self.assertEqual(api[prep3]['inputs']['positive'], [guide3, 0])
            self.assertEqual(api[prep3]['inputs']['loop_state'], [archive2, 0])
            self.assertEqual(api[SAMPLER]['inputs']['state'], [archive3, 0])
            self.assertEqual(api[SAVE]['inputs']['video'], [SAMPLER, 1])
            self.assertEqual(len(outputs), 1)
            canvas = docs['任务.workflow.json']
            self.assertEqual(sum(node['type'] == 'MiniMaxH3AddGuide' for node in canvas['nodes']), 2)
            api[prep3]['inputs']['positive'] = [guide1, 0]
            with self.assertRaisesRegex(ValueError, '各自 GEN'):
                validate(api, plan, outputs, uploads)

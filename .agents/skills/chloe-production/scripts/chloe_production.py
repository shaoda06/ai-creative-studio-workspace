"""Chloe production records: references only; never submit, copy media or infer approval."""
import argparse
from datetime import datetime
import json
from math import isfinite
from pathlib import Path
import re
import sys

SKILLS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SKILLS/'chloe-positioning/scripts'))
sys.path.insert(0, str(SKILLS/'studio-h3-songssx/scripts'))
from chloe_documents import records, media_reference, MISSING, read_document, template, check_manifest
from chloe_init import resources
from songssx_browser import scene_playbacks

SCENE_STAGE = '场次生成'
SCENE_SLOT = '整场视频'
STAGES = ('一采', '二采', SCENE_STAGE, '后处理')
POSTPRODUCTION_KINDS = ('剪辑', '调色', '补帧', '音频')
WHOLE_REVIEW_SEGMENT = 'P000'
VIDEO_PURPOSE = re.compile(r'(P\d{3,})/(' + '|'.join(STAGES) + ')')


def upstream_candidate(candidates, value):
    sources = [item for item in candidates.values()
               if item['execution'] == value['record']['上游执行'] and item['id'] == value['id']]
    if len(sources) != 1:
        raise ValueError('须关联同一分段的唯一上游执行')
    return sources[0]


def scene_source(candidates, value):
    visited = set()
    while value['stage'] == '后处理':
        if value['execution'] in visited:
            raise ValueError('后处理上游执行循环引用')
        visited.add(value['execution'])
        value = upstream_candidate(candidates, value)
    return value if value['stage'] == '场次生成' else None


def video_version(root, reference):
    path = root / reference['file']
    return json.loads((path.parent/'版本信息.json').read_text('utf-8'))


def timeline_values(round_row):
    values = round_row['values']
    return values[:1] if round_row['scene_source'] else values


def local(project, value):
    return resources.local(project, value)


def link_path(project, value):
    match = re.fullmatch(r'\[[^\]]+\]\(<([^>]+)>\)', value)
    return local(project, match[1] if match else value)


def document(project, name):
    filename=Path(name).name
    kind='视频README模板.md' if filename=='README.md' else '制作记录模板.md' if filename=='制作记录.md' else '脚本模板.md'
    identity,title=project.name.split('-',1)
    return read_document(project.parent.parent,project/name,template('chloe-creative',kind),{'identity':identity,'title':title})


def fields(doc, heading):
    return {row['字段']: row['内容'] for row in records(doc, heading)}


def plan(project, source='脚本.md'):
    doc = document(project, source)
    return doc, doc['segment_plan']


def director_slot(value):
    if not value.startswith('导演表/'):
        return None
    match = re.fullmatch(r'导演表/脚本(v\d+)/图表(v\d+)/候选([1-9]\d*)/第([1-9]\d*)页', value)
    if match:
        return {'sourceVersion':match[1], 'version':match[2], 'candidateNumber':int(match[3]), 'page':int(match[4])}
    legacy = re.fullmatch(r'导演表/(v\d+)/第([1-9]\d*)页', value)
    if legacy:
        return {'sourceVersion':'', 'version':legacy[1], 'page':int(legacy[2])}
    raise ValueError('导演表输出槽位须明确脚本版本、图表版本、候选编号和页码')


def director_output_slot(plan, page):
    return f"导演表/脚本{plan['source_version']}/图表{plan['chart_version']}/候选{plan['candidate']}/第{page}页"


def validate_director_versions(sheets):
    versions = {}
    pages = set()
    for sheet in sheets:
        version = sheet['version']
        number = int(version[1:])
        page = (number, sheet['page'])
        origin = (sheet['sourceVersion'], sheet.get('candidateNumber'))
        if number in versions and versions[number] != (version, origin):
            raise ValueError('同一图表版本不能混用来源脚本版本或候选编号：'+version)
        if page in pages:
            raise ValueError(f'同一图表版本的页码重复：{version} 第{sheet["page"]}页')
        versions[number] = (version, origin)
        pages.add(page)


def review_outputs(project, root, item):
    for output in item.get('review_outputs', []):
        if 'playback' in output:
            continue
        if set(output) == {'label', 'postprocess', 'source'}:
            local(project, output['postprocess'])
            local(project, output['source'])
        elif set(output) == {'label', 'resource'}:
            media_reference(root, project/'制作记录.md', output['resource'])
        else:
            raise ValueError('审阅附加输出须为 label 和准确 resource 引用')


def edit_intervals(project, record, duration):
    """Read frame boundaries on the exported edit, never timings from a generation plan."""
    if record['参数记录'] in MISSING:
        return []
    path = link_path(project, record['参数记录'])
    if path.suffix.lower() != '.json' or not path.is_file():
        return []
    params = json.loads(path.read_text('utf-8-sig'))
    if not isinstance(params, dict) or 'cuts' not in params:
        return []
    fps = params.get('fps', params.get('frame_rate'))
    frames = params.get('frames', params.get('total_frames'))
    cuts = params['cuts']
    if type(frames) is not int or type(fps) not in (int, float) or not isinstance(cuts, list):
        return []
    starts = [0]
    for cut in cuts:
        frame = cut.get('timeline_frame', cut.get('frame')) if isinstance(cut, dict) else cut
        if type(frame) is not int or not starts[-1] < frame < frames:
            return []
        starts.append(frame)
    if not isfinite(fps) or fps <= 0 or frames <= 0 or abs(frames - duration * fps) > 1:
        return []
    return [{'id': f'P{n:03d}', 'start': start / fps, 'end': end / fps}
            for n, (start, end) in enumerate(zip(starts, starts[1:] + [frames]), 1)]


def postproduction_round(project, root, item, rounds, executions, outputs):
    field = item['postproduction']
    if set(item)-{'review_outputs'} != {'number', 'created_at', 'note', 'base_round', 'postproduction'}:
        raise ValueError('整片后期轮次须登记来源轮次及整片输出')
    if (not isinstance(field, dict) or set(field) != {'kind', 'execution', 'slot'}
            or field['kind'] not in POSTPRODUCTION_KINDS):
        raise ValueError('整片后期须填写有效的展示分类、执行编号及输出槽位')
    base = item['base_round']
    if type(base) is not int or base not in rounds:
        raise ValueError('整片后期须引用既有来源轮次')
    execution, slot = field['execution'], field['slot']
    record, output = executions.get(execution), outputs.get((execution, slot))
    if not record or record['执行类型'] != '视频处理' or record['执行状态'] != '已完成' or not output:
        raise ValueError('整片后期须引用已完成的视频处理及实际输出')
    reference = media_reference(root, project/'制作记录.md', output['资源引用'])
    if (reference['owner'] != project.relative_to(root).as_posix() or not reference['resource_id'].startswith('VID-')
            or (root/reference['file']).suffix.lower() != '.mp4'):
        raise ValueError('整片后期须引用本视频的准确 MP4 版本')
    if any(round_.get('postproduction') and round_['values'][0]['ref'] == reference for round_ in rounds.values()):
        raise ValueError('同一整片后期输出已登记轮次')
    if any(set(output) != {'label', 'resource'} for output in item.get('review_outputs', [])):
        raise ValueError('整片后期的对照只作为审阅产出引用准确资源')
    review_outputs(project, root, item)
    duration = video_version(root, reference)['facts']['duration_seconds']
    value = {'id': WHOLE_REVIEW_SEGMENT, 'stage': '后处理', 'run': f"R{item['number']:03d}",
             'execution': execution, 'slot': slot, 'ref': reference, 'record': record, 'duration': duration}
    cuts = edit_intervals(project, record, duration) if field['kind'] == '剪辑' else []
    return {**item, 'values': [value], 'scene_source': None, 'edit_intervals': cuts}


def state(project):
    project = Path(project).resolve()
    root = project.parent.parent
    script, planned = plan(project)
    doc = document(project, '制作记录.md')
    executions = {row['执行编号']: row for row in records(doc, '执行记录')}
    outputs = {(row['执行编号'], row['输出槽位']): row for row in records(doc, '输出记录')}
    sheets = []
    for row in records(doc, '输出记录'):
        sheet = director_slot(row['输出槽位'])
        if sheet is None:
            continue
        reference = media_reference(root, project/'制作记录.md', row['资源引用'])
        if row['执行编号'] not in executions or reference['owner'] != project.relative_to(root).as_posix() or not reference['resource_id'].startswith('IMG-'):
            raise ValueError('导演表须关联原执行及本视频准确图片版本')
        sheets.append(sheet)
    validate_director_versions(sheets)
    candidates = {}
    for row in records(doc, '视频分段执行'):
        identity, stage, run, execution, slot = (row[key] for key in ('分段编号','制作阶段','候选版本','执行编号','输出槽位'))
        if not re.fullmatch(r'P\d{3,}', identity) or stage not in STAGES or not re.fullmatch(r'R\d{3,}', run):
            raise ValueError('视频分段执行的分段、阶段或候选版本无效')
        key = (identity, execution, slot)
        if key in candidates or any((identity, stage, run) == (v['id'],v['stage'],v['run']) for v in candidates.values()):
            raise ValueError('视频分段执行重复')
        if execution not in executions or int(row['模型分段序号']) < 0:
            raise ValueError('视频分段执行缺少原执行或模型分段序号无效')
        output = outputs.get((execution, slot))
        ref = media_reference(root, project/'制作记录.md', output['资源引用']) if output else None
        if ref and (ref['owner'] != project.relative_to(root).as_posix() or not ref['resource_id'].startswith('VID-')):
            raise ValueError('视频产出须引用本视频资源区准确视频版本')
        candidates[key] = {'id':identity,'stage':stage,'run':run,'execution':execution,'slot':slot,
                           'index':int(row['模型分段序号']),'ref':ref,'record':executions[execution]}
    spec = json.loads((project/'制作轮次.json').read_text('utf-8'))
    if set(spec) != {'format','rounds'} or spec['format'] != 1:
        raise ValueError('制作轮次必须使用 format 1 和 rounds')
    rounds = {}; seen = set()
    for item in spec['rounds']:
        if not {'number', 'created_at', 'note'} <= item.keys():
            raise ValueError('制作轮次字段不符合规范')
        number = item['number']
        if type(number) is not int or number != len(rounds)+1:
            raise ValueError('整片轮次从1起连续递增且不可重复')
        if datetime.fromisoformat(item['created_at']).tzinfo is None:
            raise ValueError('轮次时间须包含时区')
        if 'postproduction' in item:
            rounds[number] = postproduction_round(project, root, item, rounds, executions, outputs)
            continue
        required = {'number','created_at','note','script','segments'}
        if not required <= item.keys() or set(item)-required-{'base_round','changed_segments','review_outputs'}:
            raise ValueError('制作轮次字段不符合规范')
        source = local(project, item['script'])
        if source.parent != project/'历史版本' or not source.is_file():
            raise ValueError('轮次脚本须引用历史版本中的准确稿件')
        _, row_plan = plan(project, item['script'])
        ids = []; values = []
        for segment in item['segments']:
            if set(segment) != {'id','execution','slot'}:
                raise ValueError('轮次分段仅保存 id、execution、slot 引用')
            key = (segment['id'], segment['execution'], segment['slot'])
            if key not in candidates:
                raise ValueError('轮次引用不存在的分段执行：'+str(key))
            ids.append(segment['id']); values.append({**candidates[key], **row_plan[segment['id']], 'carried':key in seen})
        if not ids or ids != list(row_plan):
            raise ValueError('轮次必须按脚本计划保存完整且唯一的分段顺序')
        scene_sources = [scene_source(candidates, value) for value in values]
        scene = next((source for source in scene_sources if source), None)
        if scene and (any(not source or (source['execution'], source['slot']) != (scene['execution'], scene['slot'])
                          for source in scene_sources)
                      or len({(value['execution'], value['slot'], value['stage'], value['run']) for value in values}) != 1
                      or [source['index'] for source in scene_sources] != list(range(len(values)))):
            raise ValueError('整场轮次须按原分段顺序关联同一场次执行及一个完整输出')
        base = item.get('base_round')
        if base is not None:
            if base not in rounds:
                raise ValueError('来源轮次不存在')
            previous = {v['id']:(v['execution'],v['slot']) for v in rounds[base]['values']}
            changed = {v['id'] for v in values if previous.get(v['id']) != (v['execution'],v['slot'])} | (previous.keys()-set(ids))
            if set(item.get('changed_segments', [])) != changed:
                raise ValueError('changed_segments 必须对应实际变化的分段')
        elif 'changed_segments' in item:
            raise ValueError('changed_segments 必须有 base_round')
        playbacks = scene_playbacks(item.get('review_outputs', []))
        if playbacks:
            selected = values[0]
            playback = playbacks.get('whole')
            if (not scene or set(playbacks) != {'whole'} or set(playback) != {'label','file','playback'}
                    or selected['stage'] != '后处理' or not selected['ref']
                    or playback['playback']['stage'] != selected['stage'] or playback['playback']['run'] != selected['run']
                    or local(project, playback['file']) != root / selected['ref']['file']):
                raise ValueError('整片主播放须引用本轮登记的准确派生视频')
            upstream = upstream_candidate(candidates, selected)
            info = video_version(root, selected['ref'])
            if not upstream['ref'] or (info['parent'] or {}).get('file') != (root/upstream['ref']['file']).relative_to(project).as_posix():
                raise ValueError('派生整片须关联准确的上游资源版本')
            original = video_version(root, upstream['ref'])
            if abs(info['facts']['duration_seconds']-original['facts']['duration_seconds']) > 1/info['facts']['fps']+0.001:
                raise ValueError('派生整片须保留原片时长及分段时间轴')
        review_outputs(project, root, item)
        seen.update((v['id'],v['execution'],v['slot']) for v in values)
        rounds[number] = {**item, 'values':values, 'scene_source':scene, 'playback':playbacks.get('whole')}
    for value in candidates.values():
        execution=value['record']
        if execution['执行状态']=='已完成' and not value['ref']:
            raise ValueError('已完成的视频分段缺少准确输出引用')
        if value['stage'] in ('二采','后处理'):
            source = upstream_candidate(candidates, value)
            allowed = ('一采',) if value['stage'] == '二采' else STAGES
            if source['stage'] not in allowed or (value['stage']=='后处理' and source['stage']=='后处理'
                                                  and not scene_source(candidates, value)):
                raise ValueError(value['stage']+'的上游执行阶段不符合要求')
    for row in records(document(project,'README.md'),'当前采用'):
        if row['用途'] == SCENE_SLOT:
            reference = media_reference(root, project/'README.md', row['资源引用'])
            if not any(r['scene_source'] and r['values'][0]['ref'] == reference for r in rounds.values()):
                raise ValueError('当前采用的整场视频须对应本轮准确输出')
        match=VIDEO_PURPOSE.fullmatch(row['用途'])
        if match:
            reference=media_reference(root,project/'README.md',row['资源引用'])
            if not any(v['id']==match[1] and v['stage']==match[2] and v['ref']==reference for v in candidates.values()):
                raise ValueError('当前采用未对应同一分段和阶段的真实输出')
    notes = json.loads((project/'视频修改意见.json').read_text('utf-8'))
    if set(notes) != {'notes','rounds'}:
        raise ValueError('视频修改意见须使用公共 notes、rounds 结构')
    return {'project':project,'root':root,'script':script,'plan':planned,'doc':doc,
            'executions':executions,'candidates':candidates,'rounds':rounds}


def prompt_sections(value, row):
    """Read both languages by P identity from the single execution prompt file."""
    execution=row['执行编号']
    prompt=row['提示词或正文']
    if not re.fullmatch(r'\[[^\]]+\]\(<[^>]+>\)', prompt):
        raise ValueError(execution+' 视频生成提示词须使用Markdown文件链接，不直接填写正文')
    path=link_path(value['project'],prompt)
    if path.suffix!='.md' or not path.is_file():
        raise ValueError(execution+' 提示词须引用存在的Markdown文件')
    text=path.read_text('utf-8-sig')
    segments=sorted((v for v in value['candidates'].values() if v['execution']==execution),key=lambda v:v['index'])
    ids=[v['id'] for v in segments]
    result={}
    for heading in ('模型提示词正文','中文提示词参考版'):
        sections=re.findall(r'^## '+heading+r'[^\S\n]*\n(.*?)(?=^## |\Z)',text,re.M|re.S)
        if len(sections)!=1 or not sections[0].strip() or '{{' in sections[0]:
            raise ValueError(execution+' 提示词缺少唯一且已填写的章节：'+heading)
        body=sections[0].strip()
        blocks=list(re.finditer(r'^### (共用|P\d{3,})[^\S\n]*\n',body,re.M))
        if not blocks and len(ids)<=1:
            result[heading]={identity:body for identity in ids}
            continue
        names=[m[1] for m in blocks]
        if names not in (ids,['共用',*ids]) or body[:blocks[0].start()].strip():
            raise ValueError(execution+' '+heading+' 分段标题须按模型分段序号对应：'+','.join(ids))
        parts={m[1]:body[m.end():blocks[i+1].start() if i+1<len(blocks) else len(body)].strip() for i,m in enumerate(blocks)}
        if any(not part for part in parts.values()):
            raise ValueError(execution+' '+heading+' 分段正文不能为空')
        result[heading]={identity:'\n\n'.join(p for p in (parts.get('共用',''),parts[identity]) if p) for identity in ids}
    return result


def check_handoffs(value):
    project, root = value['project'], value['root']
    readme = document(project, 'README.md')
    manifests = list((project/'剪辑交接').glob('*.jianying.json'))
    packages = []
    if not manifests and not records(readme, '剪映交接'):
        return packages
    handoffs = {}
    for row in records(readme, '剪映交接'):
        if row['清单文件'] in MISSING and row['交接状态'] == '待核对':
            continue
        path = link_path(project, row['清单文件'])
        if path.parent != project/'剪辑交接' or not path.name.endswith('.jianying.json') or not path.is_file():
            raise ValueError('剪映交接须引用剪辑交接目录内的实际清单')
        if path in handoffs:
            raise ValueError('同一剪映清单不能重复登记交接')
        if row['记录时间'] in MISSING or row['依据'] in MISSING:
            raise ValueError('剪映交接须填写交接时间与采用依据')
        handoffs[path] = row
    # Existing adoption events preserve the exact choices at each handoff time.
    adoptions = {}
    for row in records(readme, '采用变更'):
        purpose = row['变更范围']
        if VIDEO_PURPOSE.fullmatch(purpose):
            if row['记录时间'] in MISSING or row['依据'] in MISSING:
                raise ValueError('片段采用变更须填写时间和依据')
            ref = None if row['新值或新版本'] in MISSING else media_reference(root, project/'README.md', row['新值或新版本'])
            adoptions.setdefault(purpose, []).append((datetime.fromisoformat(row['记录时间']), ref))
    for row in records(readme, '当前采用'):
        if VIDEO_PURPOSE.fullmatch(row['用途']):
            ref = media_reference(root, project/'README.md', row['资源引用'])
            adoptions.setdefault(row['用途'], []).append((datetime.fromisoformat(row['采用时间']), ref))
    for path in manifests:
        check_manifest(project, path)
        if path not in handoffs:
            raise ValueError('剪映清单缺少README交接记录：'+path.name)
        when = datetime.fromisoformat(handoffs[path]['记录时间'])
        spec = json.loads(path.read_text('utf-8'))
        media = spec['media']
        timeline = [local(project, item['file']) for item in media if item['timeline']]
        matching = [row for row in value['rounds'].values()
                    if all(v['ref'] for v in row['values']) and
                    [root/v['ref']['file'] for v in timeline_values(row)] == timeline and
                    datetime.fromisoformat(row['created_at']) <= when]
        if not matching:
            raise ValueError('剪映时间线须按交接轮次完整匹配片段版本与顺序，不得遗漏、重复或乱序')
        numbers = []
        for round_row in matching:
            for segment in round_row['values']:
                events = [(date, ref) for date, ref in adoptions.get(segment['id']+'/'+segment['stage'], []) if date <= when]
                if not events or sorted(events, key=lambda event: event[0])[-1][1] != segment['ref']:
                    break
            else:
                numbers.append(round_row['number'])
        if not numbers:
            raise ValueError('剪映时间线含交接时尚未采用或已取消采用的片段版本')
        if handoffs[path]['交接状态'] in ('可下载', '已交接'):
            packages.append({'path': path, 'spec': spec, 'rounds': numbers, 'count': len(timeline)})
    return packages


def review_segment_keys(row):
    keys = {(v['id'], v['stage'], v['run']) for v in row['values']}
    if row.get('edit_intervals'):
        whole = row['values'][0]
        keys.update((cut['id'], whole['stage'], whole['run']) for cut in row['edit_intervals'])
    return keys


def check(project):
    value = state(project)
    check_handoffs(value)
    for execution, row in value['executions'].items():
        if row['执行类型'] != '视频生成':
            continue
        prompt = row['提示词或正文']
        if prompt in MISSING:
            if row['执行状态'] in ('已提交', '执行中', '已完成') or row['任务ID'] not in MISSING:
                raise ValueError(execution+' 视频生成缺少中英文提示词文件')
            continue
        prompt_sections(value,row)
    sys.path.insert(0,str(SKILLS.parent.parent/'工作区浏览服务'))
    from backend.services.review_notes import ProjectReviewNotes
    notes=ProjectReviewNotes().read(value['project']/'视频修改意见.json')
    identities={(v['id'],v['stage'],v['run']) for v in value['candidates'].values()}
    rounds={n:review_segment_keys(row) for n,row in value['rounds'].items()}
    for row in value['rounds'].values():
        if 'postproduction' in row:
            identities.update(rounds[row['number']])
    if any(note.number not in rounds for note in notes.rounds.values()) or any(
            (note.segment,note.stage,note.run) not in identities or note.roundNumber is not None and
            (note.segment,note.stage,note.run) not in rounds.get(note.roundNumber,set()) for note in notes.notes.values()):
        raise ValueError('修改意见引用了不存在的候选或轮次')
    return {'project':str(value['project']),'rounds':len(value['rounds']),'candidates':len(value['candidates'])}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['check'])
    parser.add_argument('--project', required=True, type=Path, help='单条 V 视频项目的绝对目录；只读校验，不生成或写入资料')
    args=parser.parse_args()
    print(json.dumps(check(args.project), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

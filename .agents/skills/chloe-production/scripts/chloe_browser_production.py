"""Chloe's reference projection into the complete public ProductionWorkbench."""
import json
from math import isclose
from functools import cache
import re
from urllib.parse import quote

from chloe_production import (state, local, link_path, fields, document, director_slot, STAGES,
                              prompt_sections, check_handoffs, scene_source, timeline_values, upstream_candidate,
                              review_segment_keys, SCENE_SLOT, VIDEO_PURPOSE)
from chloe_documents import records, media_reference, MISSING
from chloe_publication_records import video_progress
from backend.chloe_read_cache import read_document
from chloe_documents import template
from backend.parsers import documents
from backend.services.workspaces import jianying_links
from backend.services.scene_postprocess import review_output
import execution_records as recordio
from project_paths import input_file
from h3_browser_context import request_context, empty_context
from prepared_documents import read_journal
from songssx_browser import playback_video, songssx_contexts, songssx_scene, set_scene_playback
from songssx_workflow import PLANNER, WORKFLOW


def review_page(space, project):
    page = '/#/spaces/' + quote(space.id, safe='')
    context = space.context
    if '::' in project:
        context, project = project.split('::', 1)
    if context:
        page += '/contexts/' + quote(context, safe='')
    if project == '@shared':
        return page + '?section=assets'
    return page + '?section=production&video=' + quote(project, safe='')


def check_work(project, work):
    if work is not None and work != project.name.split('-',1)[0]:
        raise FileNotFoundError('视频编号不属于本项目')


def production_section(project, work=None):
    check_work(project,work)
    return '.'


def notes_path(project, work=None):
    check_work(project, work)
    return project/'视频修改意见.json'


def file_url(api, key):
    return api+'/files/'+quote(key, safe='/')


def ref(project, api, path):
    key=path.relative_to(project).as_posix()
    return {'kind':'json' if path.suffix=='.json' else 'markdown' if path.suffix=='.md' else 'file','name':path.name,'key':key,'url':file_url(api,key)}


def resource_file(data, api, reference):
    path=data['root']/reference['file']
    if path.is_relative_to(data['project']):
        return file_url(api,path.relative_to(data['project']).as_posix())
    return api.split('/projects/')[0]+'/production-files/'+quote(reference['file'],safe='/')


def task_for(project, row):
    if row['参数记录'] in MISSING:
        return None
    path=link_path(project,row['参数记录'])
    journal=path.with_name(path.stem+'-装配结果.json')
    manifest=read_journal(journal) if journal.is_file() else json.loads(path.read_text('utf-8-sig'))
    record=local(project,'执行记录/'+row['执行编号'])
    matches=[task for task in manifest['tasks'] if local(project,task['record_dir'])==record]
    if len(matches) != 1:
        raise ValueError(row['执行编号']+' 参数清单须按执行目录对应唯一任务')
    task=matches[0]
    return task,record


def read_record(path):
    return recordio.read(path) if recordio.exists(path) else {}


def recorded_songssx(project, candidate):
    task_record = task_for(project, candidate['record'])
    if not task_record:
        return False
    task, record = task_record
    request = read_record(record/task.get('request_name', '请求.json'))
    if request:
        return request['prompt'].get(PLANNER, {}).get('class_type') == 'MiniMaxH3TimelinePlanner'
    prepared = read_record(record/'执行检查报告.json').get('prepared_input', {})
    return prepared.get('video_plan', {}).get('workflow_id') == WORKFLOW


def context_for(data, api, candidate, active=None, bindings=None):
    active=set() if active is None else active
    bindings={} if bindings is None else bindings
    execution=candidate['execution']
    if execution in active:
        raise ValueError('上游执行循环引用')
    active.add(execution)
    row=candidate['record']; task_record=task_for(data['project'],row)
    if candidate['stage'] in ('二采','后处理') and row['上游执行'] not in MISSING:
        source=next((v for v in data['candidates'].values() if v['execution']==row['上游执行'] and v['id']==candidate['id']),None)
        if source:
            # The shared projection collects bindings by actual remote filename,
            # including the original upload's source stamp. No new upload is implied.
            upstream=context_for(data,api,source,active,bindings)
            if candidate['stage']=='后处理':
                return upstream
    if not task_record:
        return empty_context('尚未登记实际任务参数。')
    task,record=task_record
    request=read_record(record/task.get('request_name','请求.json'))
    task_state=read_record(record/'后台任务状态.json')
    if not request or not task_state.get('prompt_id'):
        return empty_context('尚未取得实际提交请求及凭据；不以准备稿替代。')
    report=read_record(record/'执行检查报告.json')
    root=data['root']
    def key(_, value, original):
        path=input_file(data['project'],value,recorded=True)
        if not path.is_relative_to(data['project']) and not path.is_relative_to(root/'综合资料/资源'):
            raise ValueError('实际输入越出本视频与共用资源区')
        return path.relative_to(root).as_posix()
    workspace_api=api.split('/projects/')[0]
    prepared = report.get('prepared_input', {})
    if prepared.get('video_plan', {}).get('workflow_id') == WORKFLOW:
        contexts = songssx_contexts(data['project'], prepared, request['prompt'],
            prepared['video_plan']['segments'], lambda _: empty_context(None),
            lambda path: workspace_api+'/production-files/'+quote(path.relative_to(root).as_posix(), safe='/'))
        result = list(contexts)[candidate['index']]
    else:
        result=request_context(root,task,candidate['index'],request,workspace_api,
            report.get('sources',{}),bindings,resolve_key=key,
            file_link=lambda _, path:workspace_api+'/production-files/'+quote(path,safe='/'))
    result['prompts']['englishUrl']=file_url(api,(record/task.get('request_name','请求.json')).relative_to(data['project']).as_posix())
    if row['提示词或正文'] not in MISSING:
        prompt=link_path(data['project'],row['提示词或正文'])
        sections=prompt_sections(data,row)
        result['prompts'].update(chinese=sections['中文提示词参考版'][candidate['id']],
                                chineseUrl=file_url(api,prompt.relative_to(data['project']).as_posix()))
    return result


def video(data,api,value,adopted_refs, *, summary=False):
    reference=value['ref']; project=data['project']
    path=data['root']/reference['file'] if reference else None
    key=path.relative_to(project).as_posix() if path else 'pending/'+value['execution']+'/'+value['slot']
    info=path.stat() if path else None
    approved=bool(reference and adopted_refs.get(value['id']+'/'+value['stage']) == reference)
    task_record=task_for(project,value['record'])
    task_state=read_record(task_record[1]/'后台任务状态.json') if task_record else {}
    return {'key':key,'url':file_url(api,key) if path else '', 'stage':value['stage'],'run':value['run'],
            'approved':approved,'adoptionKnown':True,'candidateNumber':int(value['run'][1:]),
            'fileRevision':f'{info.st_size}:{info.st_mtime_ns}' if info else '',
            'context':empty_context(None) if summary else context_for(data,api,value),'deliveryStatus':'已取回' if path else '未取回',
            'taskStatus':task_state.get('status',value['record']['执行状态']),
            'taskStateUrl':file_url(api,(task_record[1]/'后台任务状态.json').relative_to(project).as_posix()) if task_state else '',
            'checkedAt':task_state.get('updated_at','')}


def script_part(project,source,ids):
    text=local(project,source).read_text('utf-8-sig')
    sections=list(re.finditer(r'^### (SH\d{3,})(?:｜|\s)[^\n]*',text,re.M))
    pieces=[]
    for i,match in enumerate(sections):
        if match[1] in ids:
            end=sections[i+1].start() if i+1<len(sections) else len(text)
            pieces.append(re.split(r'^## ',text[match.start():end],maxsplit=1,flags=re.M)[0])
    return documents.markdown('\n'.join(pieces),source)



def script_document(project,api,source):
    path=local(project,source)
    result=ref(project,api,path)
    result['version']=fields(document(project,source),'脚本信息')['脚本版本']
    chapter=re.search(r'^## 镜头与分镜\s*\n(.*?)(?=^## |\Z)',path.read_text('utf-8-sig'),re.M|re.S)[1]
    result['doc']={'title':'分镜脚本','html':documents.markdown(chapter,source),'url':result['url']}
    return result


def production_data(project,api,work=None,**kwargs):
    check_work(project,work)
    data=state(project)
    return segment_data(data, api, adopted_video_refs(data, document(project, 'README.md')),
                        lambda source, ids: script_part(project, source, ids))


def adopted_video_refs(data, readme):
    return {row['用途']:media_reference(data['root'],data['project']/'README.md',row['资源引用'])
            for row in records(readme,'当前采用')
            if VIDEO_PURPOSE.fullmatch(row['用途']) or row['用途'] == SCENE_SLOT}


def segment_script(part, source, entry, shot_id=None):
    ids = [shot_id] if shot_id else entry['shotIds']
    html = part(source, ids)
    ranges = [item for item in entry.get('shotRanges', []) if item['id'] in ids]
    if ranges:
        labels = '、'.join(f"{x['id']} {x['shotStart']:g}–{x['shotEnd']:g} 秒" for x in ranges)
        html = documents.markdown('**本段覆盖的镜内时码**　'+labels, source) + html
    return html


def segment_data(data, api, adopted_refs, part, *, summary=False):
    segments={key:{**{name:item[name] for name in ('id','duration','shotIds')},
                   'scriptHtml':segment_script(part,'脚本.md',item),
                   'scriptUrl':file_url(api,'脚本.md'),'videos':[]} for key,item in data['plan'].items()}
    for value in data['candidates'].values():
        item=segments.setdefault(value['id'],{'id':value['id'],'duration':0,'scriptHtml':'','videos':[]})
        if not scene_source(data['candidates'], value):
            item['videos'].append(video(data,api,value,adopted_refs, summary=summary))
    for item in segments.values():
        item['planned']=not item['videos']
    return {'segments':list(segments.values()),'batches':[],'issues':[]}


def items(projects,name,space_api):
    project=projects.project(name)
    identity, title = name.split('-', 1)
    doc = read_document(project.parent.parent, project/'README.md', template('chloe-creative', '视频README模板.md'),
                        {'identity': identity, 'title': title})
    return [production_item(name, video_progress(doc))]


def production_item(name, progress):
    status=progress['视频状态']
    color={'制作中':'blue','待发布':'orange','部分发布':'orange','已发布':'green'}[status]
    return {'kind':'group','name':name,'title':progress['视频名称'],'key':'README.md',
             'statusHtml':f'<span class="status-badge status-{color}">{status}</span>',
             'workStatusLabel':status,'hasArchive':False}


def apply_script_timing(context, script_shots, entry):
    """Project this round's explicit script times into segment-local planned times."""
    shots = context['shots']
    if context.get('shotTimingSource') == 'recorded' or not shots or len(shots) != len(entry['shotIds']):
        return
    if ranges := entry.get('shotRanges'):
        timing = [(span['start'], span['duration']) for span in ranges]
    else:
        fields_by_id = {shot['fields']['镜号']: shot['fields'] for shot in script_shots}
        if any(identity not in fields_by_id for identity in entry['shotIds']):
            return
        spans = []
        for identity in entry['shotIds']:
            fields = fields_by_id[identity]
            interval = re.fullmatch(r'\s*((?:\d+:){1,2}\d+(?:\.\d+)?)\s*[-–—]\s*((?:\d+:){1,2}\d+(?:\.\d+)?)\s*秒?\s*', fields['时间'])
            if not interval:
                return
            start, end = (sum(float(part) * 60 ** power for power, part in enumerate(value.split(':')[::-1]))
                          for value in interval.groups())
            duration = float(fields['时长'].removesuffix('秒').strip())
            if end <= start or not isclose(end-start, duration, abs_tol=1e-6) or (spans and not isclose(start, spans[-1][1], abs_tol=1e-6)):
                return
            spans.append((start, end))
        origin = spans[0][0]
        if not isclose(spans[-1][1]-origin, entry['duration'], abs_tol=1e-6):
            return
        timing = [(start-origin, end-start) for start, end in spans]
    for shot, (start, duration) in zip(shots, timing):
        if shot['duration'] is not None and (not isclose(shot['duration'], duration, abs_tol=1e-6)
                or not isclose(shot['start'], start, abs_tol=1e-6)):
            return
    for shot, (start, duration) in zip(shots, timing):
        shot.update(start=start, duration=duration)
    context['shotTimingSource'] = 'plan'


def detail(projects,name,space_api,work,view=None,summary=False,**kwargs):
    project=projects.project(name);check_work(project,work)
    if view=='archive':
        raise FileNotFoundError('本视频无独立归档入口')
    data=state(project);api=space_api+'/projects/'+quote(name,safe='')
    readme = document(project, 'README.md')
    progress = fields(readme, '定位与当前进度')
    result = production_item(name, progress)
    adopted_refs = adopted_video_refs(data, readme)
    script_view = cache(lambda source: script_document(project, api, source))
    shot_rows = cache(lambda source: next(section['shots'] for section in document(project, source)['sections']
                                         if section['heading'] == '镜头与分镜'))
    render_part = cache(lambda source, ids: script_part(project, source, ids))
    def part(source, ids):
        return render_part(source, tuple(ids))

    current=script_view('脚本.md')
    segments=segment_data(data, api, adopted_refs, part, summary=summary)['segments']
    videos_by_revision={(row['id'], v['stage'], v['run']): v for row in segments for v in row['videos']}
    rounds=[]
    standalone_songssx = set()
    for item in data['rounds'].values():
        review_outputs=[]
        for output in item.get('review_outputs',[]):
            if 'playback' in output:
                continue
            if 'postprocess' in output:
                review_outputs.append(review_output(project, output, lambda key: file_url(api, key)))
                continue
            reference=media_reference(data['root'],project/'制作记录.md',output['resource'])
            review_outputs.append({'kind':'video','name':output['label'],'url':resource_file(data,api,reference)})
        record = ref(project, api, project/'制作记录.md')
        if 'postproduction' in item:
            base = item['base_round']
            source_view = rounds[base-1]
            value, = item['values']
            kind = item['postproduction']['kind']
            path = (data['root']/value['ref']['file']).relative_to(project).as_posix()
            main = playback_video(project, {'file':path, 'playback':{'run':value['run'], 'stage':value['stage']}})
            if main['url']:
                main['url'] = api+'/files/'+main['url']
            main['previewNote'] = f'{kind} · 来源第{base}轮'
            description = f'{kind} · 来源第{base}轮。{item["note"]}'
            segments_view = [{**{key:value[key] for key in ('id', 'duration', 'run', 'stage')},
                              'key':main['key'], 'label':'整片', 'outputDuration':value['duration'],
                              'videos':[], 'shotIds':[], 'scriptHtml':documents.markdown(description, project/'制作记录.md'),
                              'scriptUrl':record['url']}]
            workflow = source_view.get('workflow', 'songssx' if source_view.get('songssx') else 'aimixer')
            timings = item['edit_intervals']
            if timings:
                whole = segments_view[0]
                segments_view = [{**whole, 'id': cut['id'], 'label': f'第{index}段',
                                  'duration': cut['end'] - cut['start'],
                                  'outputDuration': cut['end'] - cut['start']}
                                 for index, cut in enumerate(timings, 1)]
            rounds.append({'number':item['number'], 'created_at':item['created_at'], 'note':description,
                           'episodeRound':True, 'script':source_view['script'], 'storyboard':source_view['storyboard'],
                           'segments':segments_view, 'record':record, 'issues':[], 'reviewOutputs':review_outputs,
                           'workflow':workflow, 'songssx':{'recorded':True, 'video':main, 'segments':timings}})
            continue
        script=script_view(item['script'])
        values=[]; contexts={}; issues=[]
        source=item['scene_source']
        for entry in item['values']:
            html=segment_script(part,item['script'],entry)
            values.append({**{key:entry[key] for key in ('id','duration','stage','run','carried','shotIds')},
                           'scriptHtml':html,'scriptUrl':script['url']})
            # Keep original execution context attached to its actual script, never the current draft.
            if source:
                context=contexts[entry['id']]=empty_context(None)
                context['shots']=[{'id':identity,'start':None,'duration':None}
                                  for identity in entry['shotIds']]
            else:
                target=videos_by_revision[entry['id'],entry['stage'],entry['run']]
                values[-1]['key']=target['key']
                context=target['context']
            if source or not entry['carried']:
                context.update(scriptHtml=html,scriptUrl=script['url'])
                context['issues']=[issue for issue in context['issues'] if issue!='执行记录未关联分镜快照；这里展示当次实际提示词中的镜头描述。']
                if len(context['shots'])==len(entry['shotIds']):
                    for shot,identity in zip(context['shots'],entry['shotIds']):
                        shot.update(id=identity,html=segment_script(part,item['script'],entry,identity))
                script_shots=shot_rows(item['script'])
                apply_script_timing(context, script_shots, entry)
                context['dialogues']=[]
                for shot in script_shots:
                    identity=shot['fields']['镜号']
                    if identity not in entry['shotIds']:continue
                    for line in shot['fields']['台词'].splitlines():
                        speaker,separator,original=line.partition('：')
                        if separator and original.strip():
                            context['dialogues'].append({'shot':identity,'index':len(context['dialogues']),'speaker':speaker.strip(),'original':original.strip()})
        round_view={'number':item['number'],'created_at':item['created_at'],'note':item['note'],
                       'episodeRound':True,'script':script,'storyboard':script,'segments':values,
                       'record':record,'issues':issues,'reviewOutputs':review_outputs}
        if not source:
            generation = [upstream_candidate(data['candidates'], entry) if entry['stage'] == '后处理' else entry
                          for entry in item['values']]
            if all(recorded_songssx(project, entry) for entry in generation):
                round_view['workflow'] = 'songssx'
                standalone_songssx.update((entry['id'], entry['execution'], entry['slot']) for entry in item['values'])
        if source:
            scene_entry={'songssx_execution':f"执行记录/{source['execution']}", 'segments':values, 'issues':issues}
            selected=item['values'][0]
            if selected['stage']=='后处理' and not item['playback']:
                upstream=upstream_candidate(data['candidates'], selected)
                scene_entry['songssx_postprocess']=f"执行记录/{selected['execution']}"
                if upstream['ref']:
                    scene_entry['postprocess_source']=(data['root']/upstream['ref']['file']).relative_to(project).as_posix()
            workspace_api=api.split('/projects/')[0]
            scene=songssx_scene(project,scene_entry,contexts.__getitem__,media_url=lambda path:
                workspace_api+'/production-files/'+quote(path.relative_to(data['root']).as_posix(),safe='/'))
            if item['playback'] and scene['recorded'] and scene['segments']:
                set_scene_playback(project,scene,item['playback'],issues)
            if scene_video := scene.get('video'):
                if not selected['ref'] or project / scene_video['key'] != data['root'] / selected['ref']['file']:
                    scene_video['url']=''
                    if selected['ref']:
                        issues.append('整场输出与业务登记的资源版本不一致')
                if scene_video['url']:
                    scene_video['url']=api+'/files/'+scene_video['url']
                    scene_video['approved']=(adopted_refs.get(SCENE_SLOT) == selected['ref']
                        or all(adopted_refs.get(v['id']+'/'+v['stage'])==v['ref'] for v in item['values']))
                    scene_video['adoptionKnown']=True
                if scene_video.get('taskStateUrl'):
                    scene_video['taskStateUrl']=api+'/files/'+scene_video['taskStateUrl']
                prompt = source['record']['提示词或正文']
                if prompt not in MISSING:
                    path = link_path(project, prompt).relative_to(project).as_posix()
                    for segment in scene['segments']:
                        segment['context']['prompts']['chineseUrl']=file_url(api,path)
                for entry in values:
                    entry['key']=scene_video['key']
            round_view['songssx']=scene
        rounds.append(round_view)
    materials=[];seen=set()
    for row in records(data['doc'],'输入记录'):
        reference=media_reference(data['root'],project/'制作记录.md',row['资源引用'])
        identity=reference['file']
        if identity in seen or not reference['resource_id'].startswith('IMG-'):
            continue
        seen.add(identity)
        materials.append({'kind':'image','name':reference['resource_id']+'@'+reference['version'],
                          'url':resource_file(data,api,reference),'materialGroup':'unknown','materialStatus':'实际输入',
                          'materialNote':row['输入槽位'],'materialReview':ref(project,api,project/'制作记录.md')})
    result.update(scenes=['whole'],segments={'whole':segments},sceneRounds={'whole':rounds},
        episodeRounds=[{'number':v['number'],'scenes':['whole']} for v in rounds],
        script=current,storyboards={'whole':current},materials=materials,materialRecord=ref(project,api,project/'制作记录.md'),
        productionTask=ref(project,api,project/'制作记录.md'),roundHistory=ref(project,api,project/'制作轮次.json'),
        directorSheets={'whole':director_sheets(data,api)},productionComplete=False,productionIssues=[],
        workStatus={'label':progress['当前阶段'],'summaryHtml':'','deliverySummary':'','record':ref(project,api,project/'README.md')})
    if any('shotRanges' in entry for entry in data['plan'].values()):
        result['segmentPlanHasShotContinuations'] = True
    recorded_segments = {(row['id'], video['stage'], video['run']) for row in segments
                         for video in row['videos'] if video['url'] or video['taskStateUrl']}
    candidate_workflows = set()
    recorded_workflows = set()
    for key, value in data['candidates'].items():
        if scene_source(data['candidates'], value):
            continue
        workflow = 'songssx' if key in standalone_songssx else 'aimixer'
        candidate_workflows.add(workflow)
        if ((value['id'], value['stage'], value['run']) in recorded_segments
                or value['record']['任务ID'] not in MISSING):
            recorded_workflows.add(workflow)
    recorded_workflows.update(round_.get('workflow', 'songssx') for round_ in rounds
                              if round_.get('songssx', {}).get('recorded'))
    result['productionWorkflows'] = [workflow for workflow in ('aimixer', 'songssx') if workflow in recorded_workflows]
    if not result['productionWorkflows']:
        result['productionWorkflow'] = 'aimixer' if 'aimixer' in candidate_workflows else 'songssx'
    return result


def director_sheets(data,api):
    result={'formal':[],'candidates':[],'record':None}
    adopted={(row['用途'],row['资源引用']) for row in records(document(data['project'],'README.md'),'当前采用')}
    for row in records(data['doc'],'输出记录'):
        sheet=director_slot(row['输出槽位'])
        if sheet is None:
            continue
        reference=media_reference(data['root'],data['project']/'制作记录.md',row['资源引用'])
        item={'kind':'image','name':reference['resource_id'],'url':resource_file(data,api,reference),
              **sheet,'adopted':(f"导演表/第{sheet['page']}页",row['资源引用']) in adopted}
        result['candidates'].append(item)
        if item['adopted']:result['formal'].append(item)
    if result['candidates']:result['record']=ref(data['project'],api,data['project']/'制作记录.md')
    return result


def validate_notes(project,work,identities,changes,view=None):
    check_work(project,work);data=state(project)
    if view=='archive':raise ValueError('不可写入归档意见')
    rounds={n:review_segment_keys(row) for n,row in data['rounds'].items()}
    if any(r.number not in rounds for r in changes.rounds) or any((n.segment,n.stage,n.run) not in identities and
          (n.roundNumber,n.segment,n.stage,n.run) not in identities or
          n.roundNumber is not None and (n.segment,n.stage,n.run) not in rounds.get(n.roundNumber,set()) for n in changes.notes):
        raise ValueError('意见必须对应已有候选及其整片轮次')


def archive_episode(project,work):
    check_work(project,work)
    return None


def selected_round(data, number):
    if number not in data['rounds']:
        raise FileNotFoundError('制作轮次不存在')
    return data['rounds'][number]


def round_videos(data, number, stage=None):
    if stage is not None and stage not in STAGES:
        raise ValueError('制作阶段无效')
    files = []
    for candidate in timeline_values(selected_round(data, number)):
        if (stage is not None and candidate['stage'] != stage) or not candidate['ref']:
            continue
        path = local(data['root'], candidate['ref']['file'])
        if not path.is_file():
            raise FileNotFoundError('原视频缺失：'+str(path))
        member = candidate['id']+'-'+candidate['run']+path.suffix
        files.append((path, member))
    return files


def download_files(projects, name, work, round_number, stage=None):
    project = projects.project(name)
    check_work(project, work)
    files = round_videos(state(project), round_number, stage)
    if not files:
        raise ValueError('所选轮次范围暂无视频')
    return files, work+'-第'+str(round_number)+'轮'+('-'+stage if stage else '')+'.zip'


def downloads(projects,name,space_api,work,scene='whole',view=None,round_number=None):
    project=projects.project(name);check_work(project,work)
    if scene!='whole':raise FileNotFoundError('分段范围不存在')
    data=state(project);api=space_api+'/projects/'+quote(name,safe='')
    result={stage:{kind:{'count':0,'url':None,'files':[]} for kind in ('videos','canvas')} for stage in STAGES}
    if round_number is not None:
        result['round']={kind:{'count':0,'url':None,'files':[]} for kind in ('videos','canvas')}
    result['workPackages']=[];seen=set()
    candidates = list(data['candidates'].values()) if round_number is None else selected_round(data, round_number)['values']
    for candidate in candidates:
        execution=candidate['execution']
        if execution in seen:continue
        seen.add(execution);task_record=task_for(project,candidate['record'])
        if not task_record:continue
        _,record=task_record
        target = result['round'] if round_number is not None else result[candidate['stage']]
        for path in record.glob('*.workflow.json'):
            file=ref(project,api,path)
            if round_number is not None:
                related=[value for value in candidates if value['execution']==execution]
                segments='、'.join(dict.fromkeys(value['id'] for value in related))
                stages='、'.join(dict.fromkeys(value['stage'] for value in related))
                file.update(label=f'{segments} · {stages} · {execution}',description=candidate['record']['工具与模式'])
            group=target['canvas'];group['files'].append(file);group['count']+=1
    if round_number is not None:
        values = round_videos(data, round_number)
        group = result['round']['videos']
        group['files'] = [ref(project, api, path) for path, _ in values]
        group['count'] = len(values)
        if values:
            group['url'] = api+'/works/'+work+'/production-download?round='+str(round_number)+'&format=zip'
        return result
    for package in check_handoffs(data):
        path, spec, numbers = package['path'], package['spec'], package['rounds']
        key=path.relative_to(project).as_posix();urls=jianying_links(space_api,name,key)
        result['workPackages'].append({'key':key,'label':spec['name'],'version':'','purpose':'剪映交接','rounds':numbers,'count':package['count'],**urls})
        stages={v['stage'] for v in data['rounds'][numbers[-1]]['values']}
        stage=max(stages, key=STAGES.index)
        group=result[stage]['videos'];group.setdefault('packages',[]).append({'name':spec['name'],'count':package['count'],'url':urls['zip']})
        group.update(count=package['count'],url=urls['zip'])
    return result

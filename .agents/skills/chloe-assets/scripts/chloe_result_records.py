"""Chloe result rows; update existing documents without copying media or inventing review."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import sys

SKILLS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SKILLS/'studio-workspace-browser/scripts'))
sys.path.insert(0, str(SKILLS/'chloe-positioning/scripts'))
sys.path.insert(0, str(SKILLS/'studio-comfyui/scripts'))
sys.path.insert(0, str(SKILLS/'chloe-production/scripts'))
sys.path.insert(0, str(SKILLS/'studio-image-processing/scripts'))
import project_resources as resources
import chloe_documents as docs
import execution_records as recordio
from image_processing import validate_rtx_wiring


def now():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def link(document, path, label):
    return f'[{label}](<{os.path.relpath(path, document.parent)}>)'


def report_link(document, report_path, label):
    return link(document,recordio.backing_file(report_path),label)


def table(text, heading):
    section = re.search(r'^## '+re.escape(heading)+r'\s*\n(.*?)(?=^## |\Z)', text, re.M|re.S)
    if not section:
        raise ValueError('缺少固定章节：'+heading)
    match = re.search(r'^\|.*\n\|[ :|\-]+\|\n(?:\|.*\n)*', section[1], re.M)
    if not match:
        raise ValueError('缺少固定表格：'+heading)
    lines = match[0].splitlines()
    cells = lambda line: [x.strip() for x in line.strip().strip('|').split('|')]
    columns = cells(lines[0])
    rows = [dict(zip(columns, cells(line), strict=True)) for line in lines[2:]]
    return section.start(1)+match.start(), section.start(1)+match.end(), columns, rows


def rows(text, heading):
    return table(text, heading)[3]


def put(text, heading, key, values, *, replace=False):
    start, end, columns, entries = table(text, heading)
    found = [r for r in entries if all(r[k] == values[k] for k in key)]
    if len(found)>1:
        raise ValueError('重复行身份：'+heading)
    if found:
        if not replace and any(found[0][k] != str(v) for k,v in values.items()):
            raise ValueError('原记录与返回结果不一致：'+heading)
        found[0].update({k:str(v) for k,v in values.items()})
    else:
        if set(values)!=set(columns):
            raise ValueError('新增行须填写固定字段：'+heading)
        entries.append({k:str(v) for k,v in values.items()})
    if any('\n' in v or '|' in v for r in entries for v in r.values()):
        raise ValueError('表格字段不能包含换行或竖线')
    rendered = '\n'.join('| '+' | '.join(r)+' |' for r in [columns,['---']*len(columns), *[[r[c] for c in columns] for r in entries]])+'\n'
    return text[:start]+rendered+text[end:]


def save(path, text):
    if path.read_text('utf-8') == text:
        return
    temp = path.with_name(path.name+'.result-tmp')
    temp.write_text(text, encoding='utf-8')
    temp.replace(path)


def resource(owner, document, filename):
    ref = resources.reference(owner, filename)
    if ref is None or not resources.local(owner, ref['file']).is_file():
        raise ValueError('结果必须已保存为本归属中的准确资源版本')
    prefix = '共用' if owner.name == '综合资料' else '本视频'
    return link(document, resources.local(owner, ref['file']), f"{prefix}:{ref['resource_id']}@{ref['version']}")


def project_root(owner):
    return owner.parent if owner.name == '综合资料' else owner.parent.parent


def resource_path(root, document, value):
    reference = docs.media_reference(root, document, value)
    return root/reference['file']


HEAD_CANDIDATE = '头肩编辑底图/面部校准候选'
HEAD_UPSCALE = '头肩编辑底图/RTX超分'


def derived_head(document, spec):
    return document.name == '模特说明.md' and spec['purpose'] in (HEAD_CANDIDATE, HEAD_UPSCALE)


def requires_upscale(plan):
    return bool(plan.get('adopt')) or any(item.get('purpose') == HEAD_UPSCALE for item in plan['outputs'])


def validate(owner, plan, count):
    document = resources.local(owner, plan['document'])
    body = document.read_text('utf-8')
    execution = [r for r in rows(body,'执行记录') if r['执行编号']==plan['execution']]
    if len(execution)!=1:
        raise ValueError('须先建立唯一执行行')
    if len(plan['outputs'])!=count or len({r['slot'] for r in plan['outputs']})!=count:
        raise ValueError('业务输出槽位须与技术输出逐项对应且不重复')
    if plan['adapter']=='chloe-image':
        if execution[0]['执行类型'] not in ('图片生成','图片处理'):
            raise ValueError('图片收尾只能关联图片执行')
        for item in plan['outputs']:
            if not item['purpose']:
                raise ValueError('图片必须明确用途')
            if item.get('source'):
                resource(owner,document,item['source'])
            if (document.name == '模特说明.md' and not derived_head(document, item)
                    and item['purpose'] not in docs.REQUIRED_ASSET_IMAGES[document.name]):
                raise ValueError('模特结果须使用固定图种或明确的头肩派生用途')
            if derived_head(document, item):
                if plan.get('adopt'):
                    raise ValueError('头肩派生图经专项登记，不写入模特当前采用图种')
                if item['purpose'] == HEAD_UPSCALE:
                    docs.approved_head_candidate(project_root(owner), document, docs.parse(body),
                                                 item['source'], plan.get('review'))
                    if execution[0]['执行类型'] != '图片处理' or not any(
                            row['执行编号'] == plan['execution'] and
                            resource_path(project_root(owner), document, row['资源引用']) == resources.local(owner, item['source'])
                            for row in rows(body, '输入记录')):
                        raise ValueError('须在头肩超分执行中登记批准的原生输入')
                elif execution[0]['执行类型'] != '图片生成' or not item.get('source'):
                    raise ValueError('头肩面部校准候选须来自原生图片生成')

        if any(item['slot'].startswith('导演表/') for item in plan['outputs']):
            from chloe_production import director_slot, validate_director_versions
            existing = {(row['执行编号'], row['输出槽位']) for row in rows(body,'输出记录')}
            proposed = {(plan['execution'], item['slot']) for item in plan['outputs']}
            validate_director_versions(
                sheet for _, slot in sorted(existing | proposed) if (sheet := director_slot(slot)) is not None)
        if plan.get('adopt'):
            review_doc, review = approval(owner, plan, body)
            if execution[0]['执行类型'] != '图片处理':
                raise ValueError('自动采用仅用于已批准原图的技术处理')
            root = project_root(owner)
            approved = resource_path(root, review_doc, review['对象引用'])
            inputs = [row for row in rows(body, '输入记录') if row['执行编号'] == plan['execution']]
            for item in plan['outputs']:
                if not item.get('source'):
                    raise ValueError('自动采用须填写处理来源版本')
                if not isinstance(item.get('previous'), str):
                    raise ValueError('超分清单须填写 previous，尚无采用时填写「无」')
                source = resources.resolve_file(owner, item['source'])
                if approved != source:
                    raise ValueError('批准对象必须是本次处理的准确来源版本')
                if not any(resource_path(root, document, row['资源引用']) == source for row in inputs):
                    raise ValueError('处理来源未登记在原输入记录')
    return document, body, execution[0]


def approval(owner, plan, body):
    decision = plan['adopt']
    review_doc = resources.local(owner,decision['document'])
    reviews = rows(review_doc.read_text('utf-8'),'审阅记录')
    match = next((r for r in reviews if r['审阅编号']==decision['review']),None)
    if not match or match['审阅结论']!='通过':
        raise ValueError('自动采用须引用已通过的原审阅')
    return review_doc, match


def validate_upscale(data, plan):
    owner = Path(data.project)
    if len(plan['outputs']) != 1:
        raise ValueError('一次自动采用的超分任务须对应一张批准原图和一张成果')
    spec, = plan['outputs']
    source = resources.resolve_file(owner, spec['source'])
    validate_rtx_wiring(data, source)
    rtx = data.workflow['1']['inputs']
    if (rtx.get('resize_type'), rtx.get('resize_type.scale'), rtx.get('quality')) != ('scale by multiplier', 2, 'ULTRA'):
        raise ValueError('Chloe 正式图片采用须使用 RTX 2 倍 ULTRA 超分')
    target, = data.outputs
    if target.base_file and resources.resolve_file(owner, target.base_file) != source:
        raise ValueError('超分结果的来源版本必须是已批准的原图')


def validate_task(data, plan, checked):
    if any(derived_head(checked[0], item) and item['purpose'] == HEAD_UPSCALE for item in plan['outputs']):
        if data.task_type != 'image-upscale':
            raise ValueError('头肩超分须使用图片超分任务')
        validate_upscale(data, plan)
        if not data.outputs[0].base_file:
            raise ValueError('头肩超分输出须登记批准的原生父版本')
        return
    if not plan.get('adopt'):
        return
    validate_upscale(data, plan)
    owner = Path(data.project)
    spec, = plan['outputs']
    document, body, _ = checked
    adoption = resources.local(owner, plan.get('adoption_document', plan['document']))
    current = adopted_reference(body if adoption == document else adoption.read_text('utf-8'), spec['purpose'])
    root = project_root(owner)
    if adoption_identity(root, adoption, current) != adoption_identity(root, adoption, spec['previous']):
        raise ValueError('清单中的当前采用与实际版本不一致，请先核对 previous')


def adopted_reference(body, purpose):
    return next((r['资源引用'] for r in rows(body, '当前采用') if r['用途'] == purpose), '无')


def adoption_identity(root, document, value):
    return value if value == '无' else resource_path(root, document, value)


def adopt(body, purpose, reference, basis, time, *, expected=None, identity=lambda value: value):
    old = adopted_reference(body, purpose)
    current = identity(old)
    if current == identity(reference):
        return body
    if expected is not None and current != identity(expected):
        raise ValueError('当前采用已改变，不覆盖后续决定')
    events=rows(body,'采用变更')
    number=max([int(r['记录编号'][1:]) for r in events]+[0])+1
    body=put(body,'采用变更',['记录编号'],dict(zip(
        ['记录编号','记录时间','变更范围','原值或原版本','新值或新版本','依据'],
        [f'B{number:03}',time,purpose,old,reference,basis])))
    return put(body,'当前采用',['用途'],{'用途':purpose,'资源引用':reference,'采用依据':basis,'采用时间':time},replace=True)


def complete_execution(body, execution, task_id, time, proof, started_at=None):
    row=next(r for r in rows(body,'执行记录') if r['执行编号']==execution)
    if row['任务ID'] not in docs.MISSING and row['任务ID'].split('；')[0]!=task_id:
        raise ValueError('返回任务与原执行的任务ID不同')
    return put(body,'执行记录',['执行编号'],{'执行编号':execution,'任务ID':row['任务ID'] if row['任务ID'] not in docs.MISSING else task_id,
        '开始时间':started_at or row['开始时间'],
        '结束时间':time,'执行状态':'已完成','结果说明':proof if row['结果说明'] in docs.MISSING or row['结果说明'] == '待取回' else row['结果说明'] if proof in row['结果说明'] else row['结果说明']+'；'+proof},replace=True)


def finish(owner, plan, report, report_path):
    owner=Path(owner).resolve()
    with resources.index_lock(owner):
        document, body, _ = validate(owner,plan,len(report['items']))
        root = project_root(owner)
        time=now()
        proof=report_link(document,report_path,'结果收尾报告')
        adopt_doc = resources.local(owner, plan.get('adoption_document',plan['document']))
        adopted_body=body if adopt_doc==document else adopt_doc.read_text('utf-8')
        if plan.get('adopt'):
            review_doc = resources.local(owner, plan['adopt']['document'])
        for spec,item in zip(plan['outputs'],report['items'],strict=True):
            reference=resource(owner,document,item['path'])
            body=put(body,'输出记录',['执行编号','输出槽位'],{'执行编号':plan['execution'],'输出槽位':spec['slot'],'资源引用':reference})
            # Video image records intentionally have no reference-version table.
            if not derived_head(document, spec) and re.search(r'^## 参考版本\s*$',body,re.M):
                body=put(body,'参考版本',['用途','资源引用'],{'用途':spec['purpose'],'资源引用':reference,
                    '来源或原图引用':resource(owner,document,spec['source']) if spec.get('source') else '无','执行编号':plan['execution']})
            if plan.get('adopt'):
                if adopt_doc==document:
                    adopted_body=body
                adopted_body=adopt(adopted_body,spec['purpose'],resource(owner,adopt_doc,item['path']),
                    link(adopt_doc,review_doc,plan['adopt']['review'])+'；'+report_link(adopt_doc,report_path,'尺寸核对'),time,
                    expected=spec['previous'],
                    identity=lambda value: adoption_identity(root, adopt_doc, value))
                if adopt_doc==document:
                    body=adopted_body
        body=complete_execution(body,plan['execution'],report['task_id'],report.get('ended_at') or report['recorded_at'],proof,report.get('started_at'))
        save(document,body)
        if adopt_doc!=document and plan.get('adopt'):
            save(adopt_doc,adopted_body)
        # Fixed-document validation is scoped to the documents written in this operation.
        for path in {document,adopt_doc} if plan.get('adopt') else {document}:
            result=docs.check_workspace(root,only=path)
            if result['errors']:
                raise ValueError(str(result['errors']))
        next_action = '完成' if plan.get('adopt') else '用户审阅图片'
        if any(derived_head(document, spec) and spec['purpose'] == HEAD_UPSCALE for spec in plan['outputs']):
            next_action = '同尺度和白底复核后登记造型用底图'
        return {'status':'updated','execution':plan['execution'],'adopted':bool(plan.get('adopt')),
                'paths':[str(document)],'next_action':next_action}


def native(project, manifest, source):
    """The manifest is the existing generation parameter record, not a second ledger."""
    from chloe_resources import import_media
    spec=json.loads(manifest.read_text('utf-8'))
    plan=spec['business_result']
    video=spec.get('video_project')
    owner=project/'projects'/video if video else project/'综合资料'
    if plan.get('adopt'):
        raise ValueError('原生生图只登记候选；用户审阅后单独处理')
    document, _, execution = validate(owner,plan,1)
    if derived_head(document, plan['outputs'][0]) and plan['outputs'][0]['purpose'] == HEAD_UPSCALE:
        raise ValueError('头肩超分须从 RTX 任务取回')
    if len(plan['outputs'])!=1:
        raise ValueError('一次原生结果对应一个明确输出槽位')
    slot=plan['outputs'][0]['slot']
    if execution['参数记录'].startswith('[导演表制作计划](') or (slot.startswith('导演表/') and spec.get('plan')):
        from chloe_production import director_output_slot, link_path
        chart_path = link_path(owner, execution['参数记录'])
        if spec.get('plan') and resources.local(owner, manifest.parent/spec['plan']) != chart_path:
            raise ValueError('导演表参数与原执行引用的制作计划不一致')
        chart = json.loads(chart_path.read_text('utf-8-sig'))
        if not any(page.get('execution',plan['execution']) == plan['execution']
                   and director_output_slot(chart,page['page']) == slot for page in chart['pages']):
            raise ValueError('导演表输出槽位与原执行的计划页不一致')
    result=import_media(project,source,plan['execution']+'/'+plan['document']+'/'+slot,
        project=video,resource_id=spec.get('resource_id'),origin='generated',
        record=str(manifest.relative_to(owner)),parent=plan['outputs'][0].get('source'))
    facts=json.loads((Path(result['absolute_file']).parent/'版本信息.json').read_text('utf-8'))['facts']
    report=spec.get('actual_result') or {'task_id':spec['task_id'],'recorded_at':now(),
        'items':[{'path':result['file'],**facts}]}
    if report['items'][0]['path']!=result['file']:
        raise ValueError('原生结果与已有登记不同')
    spec['actual_result']=report
    resources.write_json(manifest,spec)
    result=finish(owner,plan,report,manifest)
    return {**result,'images':[{'file':str(resources.local(owner,report['items'][0]['path'])),'width':facts['width'],'height':facts['height']}]}


def register_head_base(project, file, manifest, execution, review, verification):
    """Publish the existing RTX result after the visual and background review."""
    project = docs.project_path(project)
    owner = project / '综合资料'
    document = resources.local(project, file)
    if document.name != '模特说明.md' or not verification.strip():
        raise ValueError('须指明模特说明及超分同尺度和白底目视复核结果')
    with resources.index_lock(owner):
        body = document.read_text('utf-8')
        rows_out = [row for row in rows(body, '输出记录') if row['执行编号'] == execution]
        if len(rows_out) != 1:
            raise ValueError('头肩超分须有唯一已登记输出')
        output = resource_path(project, document, rows_out[0]['资源引用'])
        meta = json.loads((output.parent/'版本信息.json').read_text('utf-8-sig'))
        if meta['origin'] != 'process' or not meta.get('parent'):
            raise ValueError('须登记已取回的 RTX 处理结果')
        native, full = docs.approved_head_candidate(project, document, docs.parse(body), meta['parent']['file'], review)
        record_dir = resources.local(owner, meta['producer'])
        report = recordio.read(record_dir/'结果收尾报告.json')
        if report['status'] != 'registered' or [i['path'] for i in report['items']] != [meta['file']]:
            raise ValueError('超分技术报告与待登记输出不一致')
        plans = json.loads(manifest.read_text('utf-8-sig'))['tasks']
        task, = (t for t in plans if resources.local(owner, t['record_dir']) == record_dir)
        request = recordio.read(record_dir/task.get('request_name', '实际请求.json'))['prompt']
        plan = task['image_plan']['business_result']
        item, = plan['outputs']
        if (plan['execution'] != execution or plan.get('review') != review or item['purpose'] != HEAD_UPSCALE
                or resources.local(owner, plan['document']) != document or item['slot'] != rows_out[0]['输出槽位']
                or resources.local(owner, item['source']) != resources.local(owner, native['file'])):
            raise ValueError('已批准原图、任务清单与超分执行不一致')
        uploads = [{**u, 'file': str(resources.local(owner, u['file']))} for u in task['uploads']]
        outputs = [argparse.Namespace(**{'base_file': None, **o}) for o in task['outputs']]
        checked = validate(owner, plan, 1)
        if checked[2]['执行状态'] != '已完成' or checked[2]['任务ID'] != report['task_id']:
            raise ValueError('须使用同一已完成超分执行的技术报告')
        validate_task(argparse.Namespace(task_type=task['task_type'], project=owner, workflow=request, uploads=uploads, outputs=outputs), plan, checked)
        dims = [max(8, round(native['facts'][axis]*2/8)*8) for axis in ('width','height')]
        if dims != [meta['facts'][axis] for axis in ('width','height')]:
            raise ValueError('超分尺寸与原生输入的 RTX 2 倍输出不一致')
        record = record_dir / '头肩底图登记.json'
        source_version = full['resource_id']+'@'+full['version']
        output_version = meta['resource_id']+'@'+meta['version']
        resources.write_json(record, dict(execution=execution, review=review, verification=verification,
            source_version=source_version, approved_file=native['file'], actual_result=meta['file'],
            output_version=output_version))
        model = document.parent.name.split('-', 1)[0]
        entry = {'关系':'制作参考','对象编号':'不适用',
                 '说明文件':'[头肩超分登记](<'+record.relative_to(document.parent).as_posix()+'>)',
                 '用途':f"{model} {full['version']} 现行头肩编辑底图"}
        body = put(body,'关联资料',['用途'],entry,replace=True)
        save(document,body)
        return {'readyForLook':True,'file':meta['file'],'version':meta['version'],'sourceVersion':full['version']}


def register_available(project, file, basis):
    root = docs.project_path(project)
    path = (root / file).resolve()
    if not basis.strip() or basis.strip() in docs.MISSING:
        raise ValueError('须提供用户明确批准该资产登记为可用的依据')
    with resources.index_lock(root/'综合资料'):
        entry = next((e for e in docs.documents(root) if e[0] == path and e[0].name in docs.REQUIRED_ASSET_IMAGES), None)
        if entry is None:
            raise ValueError('不是已登记的Chloe共用图片资产说明')
        body = path.read_text('utf-8')
        state = docs.registration_status(root, path, docs.read_document(root, *entry, body=body))
        if state['missing_images']:
            raise ValueError('资产登记为可用前须完成：'+'、'.join(state['missing_images']))
        if state['status'] == '可用':
            return state
        number = max((int(r['记录编号'][1:]) for r in rows(body, '采用变更')), default=0)+1
        body = put(body, '采用变更', ['记录编号'], {
            '记录编号': f'B{number:03}', '记录时间': now(), '变更范围': '资产状态',
            '原值或原版本': '制作中', '新值或新版本': '可用', '依据': basis.strip(),
        })
        body = put(body, '资产身份', ['字段'], {'字段': '资产状态', '内容': '可用'}, replace=True)
        updated = docs.asset_status(path, docs.read_document(root, *entry, body=body))
        save(path, body)
        return updated


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest='action',required=True)
    native_cmd=commands.add_parser('native',help='原生图片候选：导入一次并登记，不采用、不删除工具原图')
    native_cmd.add_argument('--project-root',required=True,type=Path,help='Chloe具名项目根目录')
    native_cmd.add_argument('--manifest',required=True,type=Path,help='现有生图参数JSON，含business_result、task_id')
    native_cmd.add_argument('--source',required=True,type=Path,help='工具实际返回图片的绝对路径')
    resume=commands.add_parser('finish',help='从已有技术报告恢复业务登记，不取回或重新检测媒体')
    resume.add_argument('--owner',required=True,type=Path,help='任务实际资源归属：综合资料或单条视频绝对目录')
    resume.add_argument('--manifest',required=True,type=Path,help='原任务清单JSON；business_result位于所选任务的image_plan或video_plan')
    resume.add_argument('--task-index',required=True,type=int,help='任务清单tasks中的零基序号')
    resume.add_argument('--report',required=True,type=Path,help='该任务已有的结果收尾报告，兼容执行档案内紧凑记录')
    available=commands.add_parser('register-available',help='用户明确批准后，将一项图片资产登记为可用')
    available.add_argument('--project-root',required=True,type=Path)
    available.add_argument('--file',required=True,type=Path,help='固定资产说明路径，相对项目根目录或绝对路径')
    available.add_argument('--basis',required=True,help='用户明确批准该对象登记为可用的实际依据')
    head = commands.add_parser('register-head-base', help='复核后登记经批准原生整图的 RTX 输出')
    head.add_argument('--project-root', required=True, type=Path)
    head.add_argument('--file', required=True, type=Path)
    head.add_argument('--manifest', required=True, type=Path)
    head.add_argument('--execution', required=True)
    head.add_argument('--review', required=True)
    head.add_argument('--verification', required=True)
    args=parser.parse_args()
    if args.action=='native':
        result=native(args.project_root.resolve(),args.manifest.resolve(),args.source.resolve())
    elif args.action=='register-head-base':
        result=register_head_base(args.project_root,args.file,args.manifest,args.execution,args.review,args.verification)
    elif args.action=='register-available':
        result=register_available(args.project_root,args.file,args.basis)
    else:
        import execution_records as recordio
        task=json.loads(args.manifest.read_text('utf-8'))['tasks'][args.task_index]
        plan=(task.get('image_plan') or task['video_plan'])['business_result']
        record_dir=resources.local(args.owner.resolve(),task['record_dir'])
        if args.report.resolve().parent!=record_dir:
            raise ValueError('报告目录与原任务执行目录不同')
        report=recordio.read(args.report)
        if report.get('status')!='registered':
            raise ValueError('须使用已经完成技术核对的原报告')
        if plan['adapter']=='chloe-video':
            sys.path.insert(0,str(SKILLS/'chloe-production/scripts'))
            from chloe_results import finish as complete
        elif plan['adapter']=='chloe-image':
            complete=finish
            if requires_upscale(plan) and report.get('business_sync', {}).get('status') != 'updated':
                from project_paths import input_file
                owner = args.owner.resolve()
                uploads = [{**item, 'file': str(input_file(owner, item['file'], recorded=True))}
                           for item in task['uploads']]
                outputs = [argparse.Namespace(**{'base_file': None, **item}) for item in task['outputs']]
                validate_upscale(argparse.Namespace(project=owner, workflow=task['workflow'],
                                                    uploads=uploads, outputs=outputs), plan)
        else:
            raise ValueError('未登记的Chloe结果适配')
        result=complete(args.owner.resolve(),plan,report,args.report.resolve())
    print(json.dumps(result,ensure_ascii=True,indent=2))

if __name__=='__main__':
    main()

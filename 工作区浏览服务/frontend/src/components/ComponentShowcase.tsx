import { useCallback, useEffect, useRef, useState } from 'react';
import { Dialog, Document, FileTree, Preview, PreviewContext } from '../components';
import { TabNav } from './TabNav';
import { UnderlineTabs } from './UnderlineTabs';
import { SearchField } from './SearchField';
import { FilePicker } from './FilePicker';
import { CheckboxFilters } from './CheckboxFilters';
import { LinkButton } from './LinkButton';
import { TabSelect } from './TabSelect';
import { SearchCreateSelect } from './SearchCreateSelect';
import { Switch } from './Switch';
import { CopyButton } from './CopyButton';
import { FloatingMessage, useNotify } from './Notifications';
import { MessagePanel } from './MessagePanel';
import { Pagination } from './Pagination';
import { ComponentExample as Example, ShowcaseExamples } from './ShowcaseExamples';
import './ComponentShowcase.css';

const categories = [
  { value: 'controls', label: '按钮与切换' }, { value: 'select', label: '下拉菜单' },
  { value: 'messages', label: '消息提示' }, { value: 'reading', label: '弹窗与阅读' },
  { value: 'lists', label: '列表与分页' },
  { value: 'layout', label: '布局与搜索' }, { value: 'files', label: '文件与正文' },
  { value: 'states', label: '加载与同步' }, { value: 'media', label: '图片与音视频' },
  { value: 'production', label: '选集与分段' }, { value: 'tasks', label: '任务卡片' },
  { value: 'coverage', label: '覆盖范围' },
];
const options = [
  { value: 'one', label: '候选一' }, { value: 'two', label: '候选二', badge: '已采用' },
  { value: 'unavailable', label: '暂不可选', disabled: true },
  { value: 'long', label: '这是一条较长的选项名称，用来查看菜单在窄屏下的换行效果' },
];
const sampleText = '这是一段公共组件演示文字。';
const longSampleText = '这是长文字演示，用来检查桌面窗口内的换行与关闭入口，不读取或修改项目资料。'.repeat(4) + 'LongUnbrokenReference'.repeat(10);
const longSampleTitle = '长标题与正文换行演示：' + 'DocumentRevisionReference'.repeat(4);
const lockedDialogTitle = '锁住背景滚动示例';
const sampleDocument = { html: '<h1>示例阅读文档</h1><p>这里的内容仅用于演示，不属于任何项目。</p><h2 id="demo-overview">内容概览</h2><p>可以展开章节导航、跳到指定章节，也可以复制示例文字。</p><h3 id="demo-detail">阅读细节</h3><p>正文沿用网站的字体、段落与表格样式。</p><h2 id="demo-checks">示例清单</h2><ul><li>打开文档弹窗</li><li>查看章节与正文</li><li>关闭后继续浏览组件</li></ul><table><thead><tr><th>状态</th><th>说明</th></tr></thead><tbody><tr><td>示例</td><td>不读取或修改真实项目资料</td></tr></tbody></table>' };
const sampleItems = Array.from({ length: 18 }, (_, i) => `示例记录 ${String(i + 1).padStart(2, '0')}`);

export function ComponentShowcase({ onImplementation }: { onImplementation: () => void }) {
  const [spacePreview, setSpacePreview] = useState(false);
  const [category, setCategory] = useState('controls');
  const [clicks, setClicks] = useState(0);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(sampleText);
  const [fieldDraft, setFieldDraft] = useState('');
  const [fieldsDisabled, setFieldsDisabled] = useState(false);
  const [sampleFileName, setSampleFileName] = useState('');
  const [sampleFilters, setSampleFilters] = useState<string[]>([]);
  const [longSwitch, setLongSwitch] = useState(false);
  const [tab, setTab] = useState('overview');
  const [selection, setSelection] = useState('one');
  const [styleOptions, setStyleOptions] = useState(['未分类', '通勤', '周末休闲']);
  const [styleChoice, setStyleChoice] = useState(['未分类']);
  const [disabled, setDisabled] = useState(false);
  const [pending, setPending] = useState(false);
  const [dialogBusy, setDialogBusy] = useState(false);
  const [dialog, setDialog] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const [boundaryPage, setBoundaryPage] = useState(9);
  const [longTab, setLongTab] = useState('one');
  const [empty, setEmpty] = useState(false);
  const notify = useNotify();
  const notices = useRef<(() => void)[]>([]);
  useEffect(() => () => { notices.current.forEach(remove => remove()); }, []);
  const showNotice = (text: string, tone: 'info' | 'error' = 'info') => { notices.current.push(notify(text, tone)); };
  const clearNotices = () => { notices.current.forEach(remove => remove()); notices.current = []; setPending(false); };
  const closeDialog = useCallback(() => setDialog(null), []);
  return <div className="component-showcase">
    <header className="component-showcase-heading"><div><h2>公共组件</h2><p>直接操作真实组件，查看网站统一的样式和行为。</p></div><button className="link" onClick={onImplementation}>实现说明</button></header>
    <TabNav label="组件分类" items={categories} selected={category} onChange={value => { clearNotices(); setCategory(value); }} />
    <div className="component-examples">
      {category === 'controls' && <>
        <Example title="按钮与复制" rule="按钮沿用全站样式；禁用后不能操作。普通与链接样式都复制示例文字并显示公共反馈。" usage="文档阅读、提示词、修改意见、Chloe 发布基础信息">
          <div className="component-demo-row"><button onClick={() => setClicks(n => n + 1)}>普通按钮</button><button className="link" onClick={() => setClicks(n => n + 1)}>链接按钮</button><button disabled>禁用按钮</button></div>
          <p>已点击 {clicks} 次</p><p>{sampleText}</p>
          <div className="component-demo-row"><CopyButton text={sampleText} label="复制示例文字" /><CopyButton text={sampleText} label="复制" ariaLabel="用链接按钮复制示例文字" appearance="link" /></div>
        </Example>
        <Example title="编辑开关与页签" rule="开关只控制示例正文的编辑状态。页签选中前后保持字重与宽度，长文字按可用空间换行。末项可以靠右，前方的操作可与末项或左侧页签对齐。" usage="提示词编辑、分镜与提示词页签、Chloe 共用资产导航">
          <div className="component-demo-row"><span>编辑模式</span><Switch label="示例编辑模式" checked={editing} onChange={setEditing} /></div>
          {editing ? <textarea className="component-demo-textarea" aria-label="示例正文" value={draft} onChange={event => setDraft(event.target.value)} /> : <p className="component-draft">{draft}</p>}
          <UnderlineTabs label="示例页签" items={[{ value: 'overview', label: '概览' }, { value: 'detail', label: '详情' }]} selected={tab} onChange={setTab} />
          <UnderlineTabs compact scrollable label="紧凑滚动页签示例" items={[{ value: 'overview', label: '示例节点甲', icon: <span aria-hidden="true">●</span>, tooltip: '节点状态说明示例' }, { value: 'detail', label: '示例节点乙' }]} selected={tab} onChange={setTab} />
          <UnderlineTabs label="长文字页签演示" items={[{ value: 'one', label: '简短页签' }, { value: 'long', label: '长文字与连续英文换行：' + 'LongNavigationReference'.repeat(4) }]} selected={longTab} onChange={setLongTab} />
          <UnderlineTabs alignLastToEnd label="末项靠右页签演示" items={[{ value: 'overview', label: '概览' }, { value: 'detail', label: '详情' }]} selected={tab} onChange={setTab}
            endAction={tab === 'detail' && <LinkButton onClick={() => setTab('overview')}>重置示例</LinkButton>} />
          <UnderlineTabs alignLastToEnd label="行内搜索页签示例" items={[{ value: 'overview', label: '概览' }, { value: 'detail', label: '详情' }]} selected={tab} onChange={setTab}
            endActionPlacement="inline" endAction={<SearchField label="页签内示例搜索" placeholder="仅用于输入演示" value={fieldDraft} onChange={setFieldDraft} size="compact" />} />
          <p>{tab === 'overview' ? '这里是概览内容。' : '这里是详情内容。'}</p>
        </Example>
        <Example title="轮次修改标记" rule="普通页签右上角的小黄点表示本轮有新视频，与分段条共用；选中与未选中时都保留标记。" usage="场次标签、分段条">
          <TabNav label="场次标记示例" items={[{ value: 'one', label: '场次 C001' }, { value: 'long', label: '场次 C002', marker: '本轮新生成视频' }]} selected={longTab} onChange={setLongTab} />
        </Example>
        <Example title="文本输入与禁用" rule="单行与多行输入沿用网站全局样式；长内容在输入框内部显示，窄容器不越界。禁用后不能编辑，只读内容可以选择但不能修改。开关支持点击、空格和回车，长标签不压缩开关。" usage="提示词标题与正文、分类表单、编辑模式">
          <div className="component-demo-row"><span>禁用输入</span><Switch label="禁用输入示例" checked={fieldsDisabled} onChange={setFieldsDisabled} /><button disabled={fieldsDisabled} onClick={() => setFieldDraft(longSampleText)}>填入长文字</button></div>
          <div className="component-demo-stack">
            <label>单行输入<input aria-label="单行输入示例" placeholder="输入中文或很长的标题，查看窄屏显示效果…" value={fieldDraft} onChange={event => setFieldDraft(event.target.value)} disabled={fieldsDisabled} /></label>
            <label>多行输入<textarea aria-label="多行输入示例" placeholder="输入多行正文…" value={fieldDraft} onChange={event => setFieldDraft(event.target.value)} disabled={fieldsDisabled} /></label>
            <label>一行高台词输入<textarea aria-label="一行高台词输入示例" rows={1} placeholder="输入新台词…" value={fieldDraft} onChange={event => setFieldDraft(event.target.value)} disabled={fieldsDisabled} /></label>
            <label>只读输入<input aria-label="只读输入示例" value="可以选择复制，不能修改的示例文字" readOnly /></label>
            <div className="component-demo-row"><span className="component-draft" style={{ flex: 1, minWidth: 0 }}>长说明文字与连续英文：LongSwitchDescriptionLongSwitchDescription</span><Switch label="长说明开关示例" checked={longSwitch} disabled={fieldsDisabled} onChange={setLongSwitch} /></div>
          </div>
        </Example>
        <Example title="文件选择" rule="选择后显示完整文件名，长名称可换行。禁用输入时，选择和更换按钮一并禁用。演示只显示当前文件名。" usage="Chloe 成片上传">
          <FilePicker label="示例视频文件" chooseLabel="选择视频" accept="video/*" fileName={sampleFileName}
            onSelect={file => setSampleFileName(file.name)} disabled={fieldsDisabled} />
        </Example>
        <Example title="复选筛选条" rule="标题与右侧操作之间保留顶边描线。可同时勾选多项。无勾选时显示全部，右侧「清空」禁用。演示在本地更新勾选。" usage="Chloe 配饰、服装、姿态、声音及装配选材">
          <CheckboxFilters options={['包袋', '耳饰', '项链']} selected={sampleFilters} onChange={setSampleFilters} />
        </Example>
      </>}
      {category === 'select' && <Example title="选项菜单" rule="菜单最小与触发按钮同宽，按内容自然撑宽，不设固定最大值；仅限制不超出屏幕，超长选项才换行。纯图标入口同样按内容适配，窗口缩放时重新定位。选中项右侧统一显示“当前”且不另起一行，长名称仅在文字区域内换行；支持方向键、Enter选择与Esc关闭；禁用选项不可选择，键盘会跳过。长选项在菜单内换行，触发按钮显示省略。表单、紧凑、小号、工具栏和选中高亮均为公共规格。" usage="项目切换、修改轮次、视频候选、提示词分类">
        <div className="component-demo-row"><TabSelect label="示例选项" items={options} selected={selection} onChange={setSelection} disabled={disabled} /><span>禁用菜单</span><Switch label="禁用示例菜单" checked={disabled} onChange={setDisabled} /></div>
        <div className="component-demo-stack"><TabSelect variant="field" label="表单选项示例" items={options} selected={selection} onChange={setSelection} disabled={disabled} />
        <div className="component-demo-row"><TabSelect size="compact" label="紧凑选项示例" items={options} selected={selection} onChange={setSelection} disabled={disabled} /><TabSelect size="small" label="小号选项示例" items={options} selected={selection} onChange={setSelection} disabled={disabled} /><TabSelect size="toolbar" highlightSelected label="高亮选项示例" items={options} selected={selection} onChange={setSelection} disabled={disabled} /></div></div>
        <TabNav label="长文字分组导航演示" items={options} selected={selection} onChange={setSelection} groups={[{ label: '示例分组', values: options.map(item => item.value) }]} disabled={disabled} />
        <p className="component-draft">按钮只由组件内的SVG显示一个下拉箭头，选中、高亮或禁用时也不叠加背景箭头。</p>
        <p className="component-draft">已选择：{options.find(item => item.value === selection)!.label}</p>
      </Example>}
      {category === 'select' && <Example title="搜索或新建选项" rule="按钮填满容器内容区，展开菜单与按钮同宽。输入无完全匹配的名称时，输入框右侧显示「新建」。成功后保留菜单并勾选新项，底部「应用」保存勾选。此示例仅更新页面演示数据。" usage="Chloe 套装风格">
        <p>当前选项 {styleChoice.join('、')}</p>
        <SearchCreateSelect items={styleOptions} selected={styleChoice} label="搜索或新建示例选项"
          prompt="搜索或新建" searchLabel="输入示例名称" exclusive="未分类" onChange={setStyleChoice}
          renderOption={name => <span className={`status-badge status-${['gray', 'blue', 'green', 'purple'][styleOptions.indexOf(name) % 4]}`}>{name}</span>}
          onCreate={async name => { setStyleOptions(current => [...current, name]); return name; }} />
      </Example>}
      {category === 'messages' && <>
        <Example title="公共消息" rule="成功提示3秒消失，错误提示不定时消失；所有提示都可关闭。距屏幕左边16像素；长消息最多520像素，在桌面窗口内换行并保留两侧至少16像素；关闭持续提示不会结束演示状态。" usage="保存、复制、下载进度、读取错误与更新提醒">
          <div className="component-demo-row"><button onClick={() => showNotice('演示：操作成功')}>显示成功提示</button><button onClick={() => showNotice('演示：操作失败，请重试', 'error')}>显示错误提示</button><button onClick={() => showNotice(longSampleText, 'error')}>显示长错误提示</button><button disabled={pending} onClick={() => setPending(true)}>显示持续提示</button></div>
          <p>演示状态：{pending ? '进行中' : '未进行'}</p>
          <div className="component-demo-row"><button disabled={!pending} onClick={() => { setPending(false); showNotice('演示已结束'); }}>结束演示</button><button className="link" onClick={clearNotices}>清除演示消息</button></div>
        </Example>
        <Example title="页面内说明" rule="与当前内容相关的说明留在正文中，悬停或聚焦文字可查看详情。操作反馈使用左下角消息。" usage="Nora 剧集制作与 Iris 视频制作的分段说明和资料状态">
          <MessagePanel label="示例页面说明" messages={[{ id: 'info', content: '这是随页面展示的资料说明。', detail: '此处使用公共MessagePanel与详情提示组件。' }, { id: 'warning', tone: 'warning', content: <details><summary>当前候选有 2 项资料关联问题</summary><p>参考素材尚未关联本地原文件。</p><p>分镜快照尚未关联。</p></details>, actions: <button className="link" onClick={() => setDialog('示例资料说明')}>查看说明</button> }]} />
        </Example>
      </>}
      {category === 'reading' && <Example title="项目空间预览" rule="不同项目空间使用同一预览组件；预览关闭后保留当前项目位置。演示使用静态正文，不访问真实项目。" usage="统一项目资料浏览"><button onClick={() => setSpacePreview(true)}>打开项目空间文档</button></Example>}
      {spacePreview && <Preview project="demo-space" baseUrl="/api/workspaces/demo/projects/example" item={{ kind: 'document', name: '项目空间示例', doc: sampleDocument }} revision={0} close={() => setSpacePreview(false)} />}
      {category === 'reading' && <Example title="文档弹窗" rule="弹窗复用正文排版和章节导航。点击关闭、按Esc或点击遮罩可退出，回到原阅读位置。长标题不挤压关闭按钮，正文连续长串也会换行；fullscreen规格使用深灰蓝半透明蒙版，内容四周留白；无顶部栏时右上角保留独立关闭叉号。" usage="开发记录、项目总索引、项目文档预览">
        <div className="component-demo-row"><button onClick={() => setDialog('示例阅读文档')}>打开示例文档</button><button onClick={() => { setDialogBusy(false); setDialog('紧凑弹窗示例'); }}>打开紧凑弹窗</button><button onClick={() => setDialog(longSampleTitle)}>打开长内容弹窗</button><button onClick={() => { setDialogBusy(false); setDialog('全屏查看示例'); }}>打开全屏示例</button><button onClick={() => setDialog(lockedDialogTitle)}>打开滚动锁弹窗</button></div>
        <p>滚动锁示例打开后，滚轮仅滚动弹窗内容，关闭后恢复背景滚动。</p>
        <p>打开后可展开章节、跳转正文，或复制示例文字。</p>
      </Example>}
      {category === 'lists' && <>
        <Example title="彩色状态标记" rule="共用status-badge样式，鼠标悬停统一显示小手。提示文字及点击行为由原调用方决定，标记本身不新增操作。" usage="作品进度、制作列表、文档状态">
          <div className="component-demo-row">{['blue', 'orange', 'green', 'red', 'gray'].map((color, index) => <span key={color} className={`status-badge status-${color}`}>{['进行中', '待确认', '已完成', '受阻', '未开始'][index]}</span>)}</div>
        </Example>
        <Example title="目录与文件" rule="目录按需展开，点击文件进入阅读。这里仅展示示例文件。" usage="项目文档目录、参考资料">
          <PreviewContext.Provider value={item => setDialog(item.name)}><FileTree showOriginal={false} items={[{ kind: 'group', name: '示例目录', files: [{ kind: 'markdown', name: '示例说明', key: 'demo-note', statusHtml: '<span class="status-badge status-gray">示例</span>' }, { kind: 'group', name: '子目录', files: [{ kind: 'markdown', name: '阅读示例', key: 'demo-reading', statusHtml: '<span class="status-badge status-gray">示例</span>' }] }] }]} /></PreviewContext.Provider>
        </Example>
        <Example title="清单打包下载" rule="已登记的媒体清单复用公共下载按钮；点击才请求打包，ZIP按需。此示例以固定文本演示下载；空入口禁用。" usage="登记项目空间的剪映媒体清单">
          <PreviewContext.Provider value={item => setDialog(item.name)}><FileTree showOriginal={false} showStatus={false} items={[
            { kind: 'file', name: '很长的剪映媒体清单名称示例.jianying.json', key: 'demo-package', jianying: { jypack: '/api/component-samples/file', zip: '/api/component-samples/file' } },
            { kind: 'file', name: '不可下载的示例清单', key: 'demo-package-disabled', jianying: { jypack: null, zip: null } },
          ]} /></PreviewContext.Provider>
        </Example>
        <Example title="分页与空状态" rule="示例每页6项，首页和末页会禁用对应方向；无内容时不显示分页。逐页图片阅读可关闭条目总数；arrows规格为图片框左右的圆形按钮，首张隐藏上一张、末张隐藏下一张；与示例页码同步，普通分页仍首尾禁用。" usage="版本记录、资产列表、风格库、导演分镜表">
          <div className="component-demo-row"><span>显示空列表</span><Switch label="显示空列表" checked={empty} onChange={setEmpty} /></div>
          {empty ? <p className="muted">这里还没有记录。</p> : <ul className="component-sample-list">{sampleItems.slice((page - 1) * 6, page * 6).map(item => <li key={item}>{item}</li>)}</ul>}
          <p>多位页码演示：可从第9页切到第10页，观察按钮位置。</p><Pagination page={boundaryPage} total={empty ? 0 : 1000} pageSize={10} change={setBoundaryPage} />
          <Pagination page={page} total={empty ? 0 : sampleItems.length} pageSize={6} change={setPage} />
          <p>图片逐页阅读示例：</p><Pagination page={page} total={empty ? 0 : Math.ceil(sampleItems.length / 6)} pageSize={1} showItemCount={false} change={setPage} />
          {!empty && <div style={{ position: 'relative' }}>
            <img src="/component-samples/image.svg" alt={`第${page}页示例图片`} />
            <Pagination variant="arrows" page={page} total={3} pageSize={1} change={setPage} />
          </div>}
        </Example>
      </>}
      <ShowcaseExamples key={category} category={category} />
    </div>
    {pending && <FloatingMessage>演示进行中。关闭消息不会结束演示，可在展示页点击“结束演示”。</FloatingMessage>}
    {dialog === longSampleTitle || dialog === lockedDialogTitle ? <Dialog title={dialog} close={closeDialog} lockPageScroll={dialog === lockedDialogTitle}><p>{longSampleText}</p><button onClick={() => showNotice(longSampleText, 'error')}>弹窗内错误提示</button>{Array.from({ length: 8 }, (_, i) => <p key={i}>{longSampleText}</p>)}</Dialog> : dialog === '紧凑弹窗示例' ? <Dialog title={dialog} size="compact" closeDisabled={dialogBusy} close={closeDialog}><p>仅模拟提交状态，不执行保存。开启后，关闭按钮、Esc和遮罩都不能关闭弹窗。</p><Switch label="模拟提交中" checked={dialogBusy} onChange={setDialogBusy} /></Dialog> : dialog && <Dialog title={dialog} size={dialog === '全屏查看示例' ? 'fullscreen' : 'default'} showHeader={dialog !== '全屏查看示例'} close={closeDialog}><div className="component-demo-row"><CopyButton text={sampleText} label="复制示例文字" /></div><Document value={sampleDocument} showOriginal={false} /></Dialog>}
  </div>;
}

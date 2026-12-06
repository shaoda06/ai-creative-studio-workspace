import { checkCandidateMessages } from './check-candidate-messages.mjs';
import { checkSharedDownloads } from './check-shared-downloads.mjs';
import { checkEpisodeDirectorSheets } from './check-episode-director-sheets.mjs';
import { checkSharedInputs } from './check-shared-inputs.mjs';
import { checkSharedPlayback } from './check-shared-playback.mjs';
import { checkSharedNavigation } from './check-shared-navigation.mjs';
import assert from 'node:assert/strict';
import { checkSharedFeedback } from './check-shared-feedback.mjs';
import { execFileSync } from 'node:child_process';
import { mkdtemp, realpath, rm, symlink } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join, dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { build, preview } from 'vite';
import react from '@vitejs/plugin-react';
import { chromium } from 'playwright';

// Always build the Git index, never the working tree or an already-running service.
const frontend = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const repo = execFileSync('git', ['rev-parse', '--show-toplevel'], { cwd: frontend, encoding: 'utf8' }).trim();
const prefix = '工作区浏览服务/frontend/';
const temp = await realpath(await mkdtemp(join(tmpdir(), 'nora-shared-layout-')));
const root = join(temp, prefix);
let server, browser;
const selfTest = process.argv.includes('--self-test');
const styleOf = locator => locator.evaluate(el => {
  const style = getComputedStyle(el);
  return Object.fromEntries(['fontSize', 'lineHeight', 'padding', 'height', 'borderRadius'].map(key => [key, style[key]]));
});
async function sameStyle(locator, expected, context) {
  assert.deepEqual(await styleOf(locator), expected, `[字号/样式继承] ${context} 与展示页同规格不同`);
}
async function contained(locator, context) {
  const bounds = await locator.evaluate(el => {
    const own = el.getBoundingClientRect(), parent = el.parentElement.getBoundingClientRect();
    return { left: own.left, right: own.right, parentLeft: parent.left, parentRight: parent.right,
      children: [...el.children].filter(child => child.getClientRects().length).map(child => { const r = child.getBoundingClientRect(); return { left: r.left, right: r.right }; }) };
  });
  assert.ok(bounds.left >= bounds.parentLeft - 1 && bounds.right <= bounds.parentRight + 1
    && bounds.children.every(child => child.left >= bounds.left - 1 && child.right <= bounds.right + 1),
  `[容器越界] ${context}: ${JSON.stringify(bounds)}`);
}
try {
  const files = execFileSync('git', ['ls-files', '-z', '--', prefix], { cwd: repo, encoding: 'utf8' });
  execFileSync('git', ['checkout-index', '-z', '--stdin', `--prefix=${temp}/`], { cwd: repo, input: files });
  await symlink(join(frontend, 'node_modules'), join(root, 'node_modules'), 'junction');
  const config = { root, configFile: false, plugins: [react()], logLevel: 'error',
    define: { __APP_VERSION__: JSON.stringify('layout-check') },
    build: { outDir: 'layout-dist', rollupOptions: { input: join(root, 'tests/shared-layout/index.html') } } };
  await build(config);
  server = await preview({ ...config, preview: { host: '127.0.0.1', port: 0, open: false } });
  const origin = `http://127.0.0.1:${server.httpServer.address().port}`;
  browser = await chromium.launch({ headless: true });
  for (const viewport of [{ width: 1280, height: 640 }, { width: 1366, height: 768 }, { width: 1920, height: 1080 }]) {
    const { width, height } = viewport;
    const page = await browser.newPage({ viewport });
    const errors = [], forbidden = []; let contextAttempts = 0;
    page.on('pageerror', error => errors.push(error.message));
    page.on('console', message => { if (message.type() === 'error') errors.push(message.text()); });
    await page.route('**/*', route => {
      const request = route.request(), url = new URL(request.url());
      if (url.origin === origin && url.pathname === '/api/fixture-context') {
        contextAttempts++;
        return route.fulfill(contextAttempts === 1 ? { status: 503, json: { detail: '隔离读取失败' } } : { json: { scriptHtml: '<p>恢复后的分镜</p>', shots: [], issues: [], prompts: { english: 'Recovered.', chinese: '恢复后的提示词。' }, references: { common: [], segment: [] } } });
      }
      // Local fixture responses only; no request reaches a project service.
      if (url.origin === origin && /^\/api\/projects\/director-fixture\/revision-notes\/EP001\/C00[1-4]$/.test(url.pathname) && request.method() === 'GET')
        return route.fulfill({ json: { notes: {}, rounds: {} } });
      if (url.origin !== origin || url.pathname.startsWith('/api/') || !['GET', 'HEAD'].includes(request.method())) {
        forbidden.push(request.url()); return route.abort();
      }
      return route.continue();
    });
    await page.goto(origin + '/tests/shared-layout/index.html');
    assert.equal(await page.title(), '公共组件布局自动检查');
    for (const [id, prefix] of [['single-revision', 'media-'], ['product-revision', 'source-']]) {
      const player = page.getByTestId(id), media = player.locator('video');
      const observed = player.getByLabel('已加载审阅版本');
      await media.evaluate(el => el.dispatchEvent(new Event('loadedmetadata')));
      assert.equal(await observed.innerText(), prefix + 'old');
      await player.getByRole('button', { name: '更新测试文件' }).click();
      await media.evaluate(el => el.dispatchEvent(new Event('loadedmetadata')));
      assert.equal(await observed.innerText(), prefix + 'old', '尚未加载新文件时，保留实际旧媒体审阅版本');
      await page.getByRole('button', { name: '加载新文件', exact: true }).click();
      assert.equal(await observed.innerText(), prefix + 'new');
    }
    await checkSharedDownloads(page, width);
    await checkSharedInputs(page, width, selfTest);
    const showcase = page.getByTestId('showcase'), business = page.getByTestId('business');
    await showcase.getByRole('button', { name: '文件与正文', exact: true }).click();
    const spacedDocument = showcase.getByRole('region', { name: '分镜章节留白', exact: true });
    assert.equal(await spacedDocument.locator('.prose h3').nth(1).evaluate(el => getComputedStyle(el).marginTop), '40px');
    assert.notEqual(await spacedDocument.locator('.prose h3').first().evaluate(el => getComputedStyle(el).marginTop), '40px');
    assert.equal(await spacedDocument.locator('.prose p').first().evaluate(el => getComputedStyle(el).marginTop), '13px');

    await showcase.getByRole('button', { name: '布局与搜索', exact: true }).click();
    await showcase.getByRole('searchbox', { name: '搜索示例入口', exact: true }).fill('');
    const entryCards = showcase.getByRole('region', { name: '入口卡片与搜索' }).getByRole('link');
    await entryCards.nth(1).waitFor();
    assert.equal(await entryCards.count(), 2);
    const entryBottoms = await entryCards.evaluateAll(cards => cards.map(card => card.querySelector('p').getBoundingClientRect().bottom));
    assert.ok(Math.abs(entryBottoms[0] - entryBottoms[1]) <= 1, `${width}px / 展示页入口卡片贴底对齐`);
    await contained(entryCards.first(), `${width}px / 展示页入口卡片`);
    const archivedEntries = showcase.getByRole('region', { name: '归档项目卡片', exact: true });
    assert.equal(await archivedEntries.getByRole('article').count(), 2);
    assert.equal(await archivedEntries.getByRole('link').count(), 0);
    assert.equal(await archivedEntries.locator('article').first().locator('dd').nth(2).innerText(), '已腾盘');
    assert.equal(await archivedEntries.locator('article').last().locator('dd').last().innerText(), '未腾盘');
    assert.ok(await archivedEntries.locator('article').first().locator('dd').last().evaluate(el => el.scrollWidth <= el.clientWidth + 1),
      `${width}px / 归档找回路径完整换行`);
    for (const entry of await archivedEntries.getByRole('article').all()) await contained(entry, `${width}px / 归档项目卡片`);
    const compactEntries = showcase.getByRole('region', { name: '紧凑入口卡片', exact: true }).getByRole('link');
    assert.deepEqual(await compactEntries.first().evaluate(el => {
      const style = getComputedStyle(el);
      return [style.paddingTop, style.paddingBottom, style.columnGap, getComputedStyle(el.querySelector('h3')).margin];
    }), ['18px', '18px', '6px', '0px']);
    assert.equal(await entryCards.first().evaluate(el => getComputedStyle(el).paddingTop), '23px');
    for (const entry of await compactEntries.all()) await contained(entry, `${width}px / 紧凑入口卡片`);
    const namingPath = showcase.getByRole('navigation', { name: '当前位置', exact: true }).filter({ hasText: '组件演示集' });
    const singlePath = showcase.getByRole('navigation', { name: '当前位置', exact: true }).filter({ hasText: '示例当前栏目' });
    for (const path of [singlePath, namingPath]) {
      assert.equal(await path.evaluate(el => getComputedStyle(el).cursor), 'pointer');
      assert.equal(await path.locator('[aria-current="page"]').evaluate(el => getComputedStyle(el).cursor), 'pointer');
    }
    assert.equal(await namingPath.locator('a').evaluate(el => getComputedStyle(el).cursor), 'pointer');
    const currentStyle = node => {
      const style = getComputedStyle(node);
      return [style.color, style.fontSize, style.fontWeight];
    };
    assert.deepEqual(await singlePath.locator('[aria-current="page"]').evaluate(currentStyle),
      await namingPath.locator('[aria-current="page"]').evaluate(currentStyle));
    assert.equal(await singlePath.evaluate(node => getComputedStyle(node).marginBottom), '0px');
    await contained(singlePath, `${width}px / 页头当前位置`);
    const titleRow = showcase.locator('.page-heading-title-row');
    const titlePositions = await titleRow.evaluate(el => ['h1', '.page-actions'].map(selector => { const r=el.querySelector(selector).getBoundingClientRect(); return {y:r.y,height:r.height}; }));
    assert.ok(Math.abs(titlePositions[0].y+titlePositions[0].height/2-titlePositions[1].y-titlePositions[1].height/2)<=5, `${width}px / 纵向页头标题与操作同行`);
    await contained(titleRow, `${width}px / 纵向页头操作区`);

    assert.match(await namingPath.innerText(), /EP001 · 组件演示集/);
    assert.doesNotMatch(await namingPath.innerText(), /（最终定名）/);
    await contained(namingPath.locator('.episode-title-status.status-green'), `${width}px / 标题集名状态`);
    const downloadPath = showcase.getByRole('navigation', { name: '当前位置', exact: true }).filter({ hasText: '下载操作示例' });
    await contained(downloadPath, `${width}px / 展示页路径与操作插槽`);
    await contained(downloadPath.locator('.breadcrumb-actions'), `${width}px / 展示页双下载按钮`);
    await showcase.getByRole('button', { name: '下拉菜单', exact: true }).click();
    const reference = showcase.getByRole('combobox', { name: '高亮选项示例', exact: true });
    const expected = await styleOf(reference);
    const selectors = business.locator('.segment-selectors');
    for (const wide of [false, true]) {
      if (wide) await business.getByRole('button', { name: '宽屏显示', exact: true }).click();
      for (const candidate of ['候选一', '候选二']) {
        const candidateSelect = business.getByRole('combobox', { name: '版本切换', exact: true });
        await candidateSelect.click();
        const menu = page.getByRole('listbox', { name: '版本切换', exact: true });
        // Popovers intentionally escape their parents; constrain them to the viewport instead.
        const menuBounds = await menu.boundingBox();
        assert.ok(menuBounds.x >= 0 && menuBounds.x + menuBounds.width <= width, '[菜单越界]');
        await menu.getByRole('option', { name: new RegExp(candidate) }).click();
        const context = `${width}px / ${wide ? '宽屏' : '普通'} / ${candidate}`;
        for (const name of ['画质选择', '版本切换']) await sameStyle(business.getByRole('combobox', { name, exact: true }), expected, `${context} / ${name}`);
        const productSelect = business.getByRole('combobox', { name: '产物选择', exact: true });
        assert.equal(await productSelect.count(), candidate === '候选二' ? 1 : 0);
        if (candidate === '候选二') {
          await sameStyle(productSelect, expected, `${context} / 产物选择`);
          assert.match(await productSelect.innerText(), /默认/);
          await productSelect.click();
          const productMenu = page.getByRole('listbox', { name: '产物选择', exact: true });
          const productBounds = await productMenu.boundingBox();
          assert.ok(productBounds.x >= 0 && productBounds.x + productBounds.width <= width, '[产物菜单越界]');
          await productMenu.getByRole('option', { name: /绿底 MP4/ }).click();
          assert.match(await business.locator('.segment-video video').getAttribute('src'), /process=1/);
          await productSelect.click();
          await productMenu.getByRole('option', { name: /透明 MOV 默认/ }).click();
          assert.equal(await business.getByRole('link', { name: /查看视频原文件/ }).count(), 0);
          assert.match(await business.locator('.segment-video video').getAttribute('src'), /preview=1/);
        }
        await contained(selectors, context);
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth);
        assert.equal(overflow, false, `[页面越界] ${context}`);
      }
    }
    if (selfTest && width === 1280) {
      // Inject each known failure, then run the very same assertions used above.
      let injected = await page.addStyleTag({ content: '.video-source{font-size:11px!important}.segment-selectors .tab-select{font-size:inherit!important}' });
      await assert.rejects(sameStyle(business.getByRole('combobox', { name: '画质选择', exact: true }), expected, '模拟宽屏继承'), /字号\/样式继承/);
      await injected.evaluate(el => el.remove());
      injected = await page.addStyleTag({ content: `.segment-selectors{min-width:${width + 100}px!important;max-width:none!important;flex-wrap:nowrap!important}` });
      await assert.rejects(contained(selectors, '模拟桌面容器越界'), /容器越界/);
      await injected.evaluate(el => el.remove());
      await contained(selectors, '恢复后');
      const screenshot = join(tmpdir(), `nora-shared-layout-${process.pid}.png`);
      await selectors.scrollIntoViewIfNeeded();
      await page.screenshot({ path: screenshot });
      console.log(`反向验证：模拟字号继承、容器越界均被拦截，恢复后通过。截图：${screenshot}`);
    }
    await checkSharedFeedback(page, width, selfTest);
    const sheets = page.getByTestId('director-sheets');
    const sheetImage = sheets.locator('.director-sheet-image img');
    const sheetArrows = sheets.locator('.pagination-arrows');
    assert.equal(await sheets.locator('.director-sheet-page-count').count(), 0, '不再显示底部页数');
    const directorGap = await sheets.locator('.director-sheet-toolbar').evaluate(el =>
      el.getBoundingClientRect().top - el.closest('.episode-scene-content').getBoundingClientRect().top);
    assert.equal(directorGap, 21, '标签栏后只保留内容区20px内边距及1px分隔线，不叠加工具栏外边距');
    assert.equal(await sheetImage.count(), 1, '导演表每次仅显示一张大图');
    const originalLink = sheets.getByRole('link', { name: '查看原图 ↗', exact: true });
    const downloadLink = sheets.getByRole('link', { name: '下载原图', exact: true });
    assert.equal(await originalLink.count(), 0);
    assert.equal(await downloadLink.count(), 1);
    assert.match(await downloadLink.getAttribute('href'), /download=true/);
    await contained(sheets.locator('.director-sheet-record'), `${width}px / 记录与下载入口`);
    const recordBounds = await sheets.getByRole('button', { name: '查看记录', exact: true }).boundingBox();
    const downloadBounds = await downloadLink.boundingBox();
    assert.ok(downloadBounds.x >= recordBounds.x + recordBounds.width, '下载位于记录右侧');
    assert.ok(Math.abs(downloadBounds.y + downloadBounds.height / 2 - recordBounds.y - recordBounds.height / 2) < 2, '记录与下载同排居中');
    assert.equal(await sheets.locator('.director-sheet-footer').count(), 0, '图片底部不再放下载行');

    const sheetPages = sheets.getByRole('navigation', { name: '导演分镜表页码' });
    assert.equal(await sheetPages.getByRole('button').count(), 3);
    await sheetPages.getByRole('button', { name: '3', exact: true }).click();
    assert.match(await sheetImage.getAttribute('alt'), /第03页/);
    assert.equal(await sheetPages.getByRole('button', { name: '3', exact: true }).getAttribute('aria-current'), 'page');
    await sheetPages.getByRole('button', { name: '1', exact: true }).click();
    await contained(sheetPages, `${width}px / 导演表数字页码`);
    const pageCenter = await sheetPages.boundingBox();
    const toolbarCenter = await sheets.locator('.director-sheet-toolbar').boundingBox();
    assert.ok(Math.abs(pageCenter.x + pageCenter.width / 2 - toolbarCenter.x - toolbarCenter.width / 2) < 1, '数字页码相对整条工具栏居中');
    assert.equal(await sheets.locator('.director-sheet-source').count(), 0, '本场不显示重复来源版本文字');
    assert.equal(await sheets.getByText(/当前已采用的正式图片|点击图片可放大查看/).count(), 0, '移除说明文字');
    assert.equal(await sheets.locator('.pagination').count(), 0, '底部不重复放翻页按钮');
    assert.equal(await sheetArrows.getByRole('button', { name: '上一张图', exact: true }).count(), 0, '首张隐藏上一张');
    const arrowCircle = await sheetArrows.getByRole('button', { name: '下一张图', exact: true }).evaluate(el => {
      const box = el.getBoundingClientRect(), style = getComputedStyle(el), frame = el.parentElement.getBoundingClientRect();
      return { width: box.width, height: box.height, radius: style.borderRadius, rightGap: frame.right - box.right };
    });
    assert.deepEqual(arrowCircle, { width: 40, height: 40, radius: '50%', rightGap: 12 }, '圆形右箭头固定在图片右侧');
    await sheetArrows.getByRole('button', { name: '下一张图', exact: true }).click();
    assert.equal(await sheetPages.getByRole('button', { name: '2', exact: true }).getAttribute('aria-current'), 'page', '箭头同步顶部页码');
    await sheetArrows.getByRole('button', { name: '下一张图', exact: true }).click();
    assert.match(await sheetImage.getAttribute('alt'), /第03页/);
    assert.equal(await sheetArrows.getByRole('button', { name: '下一张图', exact: true }).count(), 0, '末张隐藏下一张');
    await sheetArrows.getByRole('button', { name: '上一张图', exact: true }).click();
    assert.match(await sheetImage.getAttribute('alt'), /第02页/);
    assert.equal(await sheetPages.getByRole('button', { name: '2', exact: true }).getAttribute('aria-current'), 'page');
    await sheets.getByRole('button', { name: '全屏查看第02页导演分镜表', exact: true }).click();
    const sheetDialog = page.getByRole('dialog');
    await sheetDialog.waitFor({ state: 'visible' });
    assert.match(await sheetDialog.getAttribute('class'), /dialog-fullscreen/);
    assert.equal(await sheetDialog.locator(':scope > header').count(), 0, '全屏看图不显示顶部栏');
    const fullscreenBox = await sheetDialog.boundingBox();
    assert.equal(fullscreenBox.x, 0);
    assert.equal(fullscreenBox.y, 0);
    assert.equal(fullscreenBox.width, width);
    assert.equal(fullscreenBox.height, height);
    const fullscreenStyle = await sheetDialog.evaluate(el => ({ background: getComputedStyle(el).backgroundColor, padding: getComputedStyle(el.querySelector('.dialog-body')).padding }));
    assert.equal(fullscreenStyle.background, 'rgba(24, 34, 47, 0.9)', '深灰蓝半透明蒙版');
    const imageFrame = await sheetDialog.locator('.fullscreen-image-close').boundingBox();
    assert.ok(imageFrame.x >= 16 && imageFrame.y >= 48 && imageFrame.x + imageFrame.width <= width - 16 && imageFrame.y + imageFrame.height <= height - 24, '全屏图像四周留空隙');
    const closeCircle = await sheetDialog.getByRole('button', { name: '关闭', exact: true }).boundingBox();
    assert.equal(closeCircle.width, 40);
    assert.equal(closeCircle.height, 40);
    assert.equal(closeCircle.y, 12);
    assert.equal(closeCircle.x + closeCircle.width, width - 16);
    assert.match(await sheetDialog.locator('.fullscreen-image-close > img').getAttribute('alt'), /第02页/);
    await sheetDialog.getByRole('button', { name: '下一张图', exact: true }).click();
    assert.match(await sheetDialog.locator('.fullscreen-image-close > img').getAttribute('alt'), /第03页/);
    await page.keyboard.press('Escape');
    await sheetDialog.waitFor({ state: 'hidden' });
    assert.match(await sheetImage.getAttribute('alt'), /第03页/, '退出全屏保留当前页');
    await sheets.getByRole('button', { name: '全屏查看第03页导演分镜表', exact: true }).click();
    await sheetDialog.getByRole('button', { name: '退出全屏看图', exact: true }).click();
    await sheetDialog.waitFor({ state: 'hidden' });
    await sheets.getByRole('button', { name: '全屏查看第03页导演分镜表', exact: true }).click();
    await sheetDialog.getByRole('button', { name: '关闭', exact: true }).click();
    await sheetDialog.waitFor({ state: 'hidden' });
    assert.match(await sheetImage.getAttribute('alt'), /第03页/, '叉号退出保留当前页');
    const sheetVersion = sheets.getByRole('combobox', { name: '导演分镜表候选' });
    assert.match(await sheetVersion.innerText(), /候选2.*已采用/s);
    assert.equal(await sheets.getByRole('combobox', { name: '导演分镜表版本' }).count(), 0, '取消独立已采用版本');
    const recordBox = await sheets.locator('.director-sheet-record').boundingBox();
    const toolbarBox = await sheets.locator('.director-sheet-toolbar').boundingBox();
    assert.ok(Math.abs(recordBox.x + recordBox.width - toolbarBox.x - toolbarBox.width) < 2, '审阅记录靠右');
    await sheets.getByRole('button', { name: '查看记录', exact: true }).click();
    await sheetDialog.waitFor({ state: 'visible' });
    assert.equal(await sheetDialog.getByText('隔离示例审阅记录', { exact: true }).count(), 1);
    await sheetDialog.getByRole('button', { name: '关闭', exact: true }).click();
    await sheetVersion.click();
    await page.getByRole('option', { name: '候选1（2张）', exact: true }).click();
    assert.equal(await sheetImage.count(), 1, '候选也逐页显示');
    assert.match(await sheetImage.getAttribute('alt'), /v01-第01页/, '切换版本回到本组第一页');
    await sheetArrows.getByRole('button', { name: '下一张图', exact: true }).click();
    assert.match(await sheetImage.getAttribute('alt'), /v01-第03页/);
    await contained(sheets.locator('.director-sheet-image'), `${width}px / 导演表单页`);
    await contained(sheetArrows, `${width}px / 图片左右箭头`);
    assert.equal(await sheetPages.getByRole('button', { name: '2', exact: true }).getAttribute('aria-current'), 'page', '缺页候选按阅读顺序显示，仍定位实际图片页号');
    await sheets.getByRole('button', { name: '模拟七页候选', exact: true }).click();
    assert.deepEqual(await sheetPages.getByRole('button').allTextContents(), ['1', '2', '3', '4', '5', '6', '7']);
    await sheetPages.getByRole('button', { name: '7', exact: true }).click();
    assert.match(await sheetImage.getAttribute('alt'), /第07页/);
    assert.equal(await sheetPages.getByRole('button', { name: '7', exact: true }).getAttribute('aria-current'), 'page');
    await sheetArrows.getByRole('button', { name: '上一张图', exact: true }).click();
    assert.equal(await sheetPages.getByRole('button', { name: '6', exact: true }).getAttribute('aria-current'), 'page');
    await contained(sheets.locator('.director-sheet-pages'), `${width}px / 七页候选数字选择容器`);
    assert.equal(await sheetPages.evaluate(el => getComputedStyle(el).overflowX), 'auto', '窄屏页码只在自身横向滚动');
    const sevenCenter = await sheets.locator('.director-sheet-pages').boundingBox();
    const sevenToolbar = await sheets.locator('.director-sheet-toolbar').boundingBox();
    assert.ok(Math.abs(sevenCenter.x + sevenCenter.width / 2 - sevenToolbar.x - sevenToolbar.width / 2) < 1, '七页组在桌面及窄屏工具栏中居中');
    const selectedPageBounds = await sheetPages.evaluate(el => {
      const box = el.getBoundingClientRect(), current = el.querySelector('[aria-current="page"]').getBoundingClientRect();
      return { left: box.left, right: box.right, selectedLeft: current.left, selectedRight: current.right };
    });
    assert.ok(selectedPageBounds.selectedLeft >= selectedPageBounds.left - 1 && selectedPageBounds.selectedRight <= selectedPageBounds.right + 1, '直接选择后的当前页在滚动区域可见');
    await sheets.getByRole('button', { name: '模拟仅候选', exact: true }).click();
    assert.match(await sheets.getByRole('combobox', { name: '导演分镜表候选' }).innerText(), /候选2/);
    assert.equal(await sheetImage.count(), 1, '无采用时默认当前来源最新候选');
    await sheets.getByRole('button', { name: '模拟无图旧版分镜', exact: true }).click();
    assert.equal(await sheets.getByText('分镜 v01 暂无对应导演分镜表。', { exact: true }).count(), 1);
    assert.equal(await sheetImage.count(), 0, '旧分镜不换用新图');
    await sheets.getByRole('button', { name: '模拟其他来源分镜', exact: true }).click();
    assert.match(await sheetImage.getAttribute('alt'), /v03-第01页/, '仅显示匹配来源候选');
    assert.equal(await sheetPages.getByRole('button').count(), 1);
    assert.equal(await sheetArrows.count(), 0, '单页不出现翻页箭头');
    await sheets.getByRole('button', { name: '模拟空场次', exact: true }).click();
    assert.equal(await sheets.getByText('分镜 v07 暂无对应导演分镜表。', { exact: true }).count(), 1);
    await sheets.getByRole('button', { name: '模拟脚本来源', exact: true }).click();
    await sheets.getByText('脚本 v02 暂无对应导演分镜表。', { exact: true }).waitFor();
    await sheets.getByRole('button', { name: '历史版本', exact: true }).click();
    assert.match(await sheets.getByRole('combobox', { name: '历史导演分镜表版本', exact: true }).innerText(), /脚本 v07/);
    await sheets.getByRole('button', { name: '模拟未登记脚本版本', exact: true }).click();
    await sheets.getByText('尚未登记来源脚本版本。', { exact: true }).waitFor();

    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false, '导演表桌面无横向溢出');
    await checkEpisodeDirectorSheets(page, sheets, width);
    console.log(`导演分镜表检查：${width}px单图、移除重复版本文字、数字跳页与高亮同步、圆形箭头、首尾隐藏、记录与下载同排靠右、全视口看图与退出、审阅入口靠右、来源版本筛选、候选采用状态、单页及空场次通过。`);
    await showcase.getByRole('button', { name: '列表与分页', exact: true }).click();
    const sheetPagination = showcase.locator('.pagination').last();
    await sheetPagination.getByRole('button', { name: '下一页', exact: true }).click();
    assert.match(await sheetPagination.innerText(), /第2页 \/ 共\d+页/);
    await contained(sheetPagination, `${width}px / 展示页逐页阅读分页`);
    const exampleArrows = showcase.locator('.pagination-arrows');
    await exampleArrows.getByRole('button', { name: '下一张图', exact: true }).click();
    assert.match(await sheetPagination.innerText(), /第3页 \/ 共3页/);
    assert.equal(await exampleArrows.getByRole('button', { name: '下一张图', exact: true }).count(), 0);
    await contained(exampleArrows, `${width}px / 展示页箭头`);
    await showcase.getByRole('button', { name: '弹窗与阅读', exact: true }).click();
    await showcase.getByRole('button', { name: '打开全屏示例', exact: true }).click();
    const fullExample = page.getByRole('dialog');
    assert.match(await fullExample.getAttribute('class'), /dialog-fullscreen/);
    assert.equal(await fullExample.locator(':scope > header').count(), 0, '展示页使用真实无顶部栏规格');
    assert.equal((await fullExample.boundingBox()).width, width);
    await fullExample.getByRole('button', { name: '关闭', exact: true }).click();
    await showcase.getByRole('button', { name: '文件与正文', exact: true }).click();
    const fieldTable=showcase.getByRole('region',{name:'字段表格',exact:true}).locator('table');
    const fieldRatio=await fieldTable.evaluate(table=>table.querySelector('th').getBoundingClientRect().width/table.getBoundingClientRect().width);
    assert.ok(Math.abs(fieldRatio-.4)<.005,'字段表格左列固定40%');
    assert.equal(await fieldTable.evaluate(table=>table.scrollWidth<=table.clientWidth+1),true,'长正文在表格内换行');
    await contained(fieldTable,`${width}px / 字段表格`);
    await showcase.getByRole('button', { name: '图片与音视频', exact: true }).click();
    const compactAsset = showcase.locator('.asset-media-card-compact').filter({ hasText: 'A001 · 已采用示例' });
    await compactAsset.getByText('资源版本：V002', { exact: true }).waitFor();
    await contained(compactAsset, `${width}px / 紧凑图片卡片`);
    assert.equal(await compactAsset.getByRole('link').count(), 0);
    assert.equal(await compactAsset.locator('img').getAttribute('src'), '/component-samples/image.svg?thumbnail=sample');
    await compactAsset.getByRole('button').click();
    await page.getByRole('dialog').getByRole('link', { name: '下载', exact: true }).waitFor();
    assert.equal(await page.getByRole('dialog').locator('img').getAttribute('src'), '/component-samples/image.svg');
    await page.getByRole('dialog').getByRole('button', { name: '关闭', exact: true }).click();
    const entryImageCards = showcase.locator('.asset-media-card-entry:not(.asset-media-card-selectable)');
    assert.equal(await entryImageCards.count(), 6);
    const countedEntry = entryImageCards.filter({has:page.getByRole('heading',{name:'入口卡片示例',exact:true})});
    assert.equal(await countedEntry.locator('.asset-media-field').textContent(),'被 2 条作品采用');
    for (const card of await entryImageCards.all()) {
      await contained(card, `${width}px / 入口图片卡片`);
      const title = await card.locator('h3').evaluate(el => ({height:el.getBoundingClientRect().height, lineHeight:parseFloat(getComputedStyle(el).lineHeight), ellipsis:getComputedStyle(el).textOverflow}));
      assert.ok(Math.abs(title.height-title.lineHeight)<=1);
      assert.equal(title.ellipsis,'ellipsis');
      assert.equal(await card.locator('.asset-media-html-field,.asset-media-footer').count(),0);
    }
    assert.equal(await entryImageCards.locator('.asset-media-field').count(),1);
    assert.equal(await entryImageCards.locator('img').count(),4);
    assert.equal(await entryImageCards.locator('.asset-media-placeholder').count(),2);
    for (const badge of await entryImageCards.locator('.status-badge').all()) {
      await contained(badge, `${width}px / 入口图片卡片状态`);
      assert.ok(await badge.evaluate(el => el.scrollWidth <= el.clientWidth + 1));
    }
    assert.deepEqual(await entryImageCards.locator('.status-green').allTextContents(), ['可用', '可用']);
    assert.deepEqual(await entryImageCards.locator('.status-blue').allTextContents(), ['制作中']);
    const entryLink=showcase.getByRole('link',{name:'入口卡片无图',exact:true});
    assert.equal(await entryLink.getAttribute('href'),'/');
    assert.equal(await entryLink.locator('button,a').count(),0);
    const entryWithFooter = entryImageCards.filter({hasText:'底部可操作的入口卡片'});
    const footerAction = entryWithFooter.getByRole('button',{name:'操作示例卡片',exact:true});
    const footerBounds = await footerAction.boundingBox(), cardBounds = await entryWithFooter.boundingBox();
    assert.ok(footerBounds.y + footerBounds.height <= cardBounds.y + cardBounds.height);
    assert.equal(await entryWithFooter.locator('a button').count(),0);
    const cardPage = page.url();
    await footerAction.click();
    await page.getByText('已操作示例卡片',{exact:true}).waitFor();
    assert.equal(page.url(),cardPage);
    const thumbnailEntry=entryImageCards.filter({has:page.getByRole('heading',{name:/^入口卡片长标题/})});
    assert.equal(await thumbnailEntry.locator('img').getAttribute('src'), '/component-samples/image.svg?thumbnail=sample');
    await thumbnailEntry.getByRole('button').click();
    const imageDownload = page.getByRole('dialog').getByRole('link',{name:'下载',exact:true});
    assert.equal(new URL(await imageDownload.getAttribute('href')).search, '?download=true');
    assert.equal(await page.getByRole('dialog').locator('img').getAttribute('src'), '/component-samples/image.svg');
    await page.getByRole('dialog').getByRole('button',{name:'关闭',exact:true}).click();
    const actionCard=entryImageCards.filter({hasText:'带声音的入口卡片长标题'});
    assert.equal(await actionCard.locator('a button').count(),0);
    const beforePlay=page.url();
    await actionCard.getByRole('button',{name:'播放入口卡片声音',exact:true}).click();
    await actionCard.getByRole('button',{name:'暂停入口卡片声音',exact:true}).waitFor();
    assert.equal(page.url(),beforePlay,'入口试听不触发导航');
    await actionCard.getByRole('button',{name:'暂停入口卡片声音',exact:true}).click();
    assert.ok(await entryImageCards.filter({hasText:'未关联声音的入口卡片'}).getByRole('button').isDisabled());
    await showcase.getByRole('button', { name: '打开资源选择示例', exact: true }).click();
    const assetDialog = page.getByRole('dialog', { name: '资源选择示例', exact: true });
    const confirmAsset = assetDialog.getByRole('button', { name: '确认选择', exact: true });
    const closeAsset = assetDialog.getByRole('button', { name: '关闭', exact: true });
    const assetFilter = assetDialog.getByRole('switch', { name: '只看图片', exact: true });
    const firstChoice = assetDialog.getByRole('button', { name: '选择单选图片甲', exact: true });
    const secondChoice = assetDialog.getByRole('button', { name: '选择单选图片乙', exact: true });
    const unavailableChoice = assetDialog.getByRole('button', { name: '选择单选图片未就绪', exact: true });
    const videoChoice = assetDialog.getByRole('button', { name: '选择单选视频', exact: true });
    await contained(firstChoice, `${width}px / 单选图片卡片`);
    await contained(videoChoice, `${width}px / 单选视频卡片`);
    assert.ok(await unavailableChoice.isDisabled());
    assert.ok(await confirmAsset.isDisabled());
    const [confirmBounds, closeBounds, filterBounds] = await Promise.all([
      confirmAsset.boundingBox(), closeAsset.boundingBox(), assetFilter.boundingBox(),
    ]);
    assert.ok(confirmBounds.x+confirmBounds.width<closeBounds.x && closeBounds.y+closeBounds.height<filterBounds.y);
    const scroll = await assetDialog.evaluate(dialog => {
      dialog.style.maxHeight = '360px';
      const header = dialog.querySelector('header');
      const card = dialog.querySelector('.asset-media-card');
      const headerTop = header.getBoundingClientRect().top;
      const cardTop = card.getBoundingClientRect().top;
      dialog.scrollTop = 120;
      const result = { offset: dialog.scrollTop, header: header.getBoundingClientRect().top-headerTop, card: card.getBoundingClientRect().top-cardTop };
      dialog.scrollTop = 0;
      dialog.style.removeProperty('max-height');
      return result;
    });
    assert.ok(scroll.offset>0 && Math.abs(scroll.header)<1 && scroll.card<0);
    await assetFilter.click();
    assert.equal(await videoChoice.count(),0);
    await assetFilter.click();
    const [imageButton, videoButton] = await Promise.all([firstChoice.boundingBox(), videoChoice.boundingBox()]);
    assert.equal(imageButton.width, videoButton.width);
    assert.equal(imageButton.height, videoButton.height);
    for (const choice of [firstChoice, videoChoice]) {
      assert.ok(await choice.evaluate(button => {
        const card = button.closest('article');
        const bounds = button.getBoundingClientRect();
        const cover = card.querySelector('.cover').getBoundingClientRect();
        return bounds.bottom < cover.top && Math.abs(bounds.right-cover.right)<1;
      }));
    }
    await firstChoice.click();
    assert.equal(await firstChoice.getAttribute('aria-pressed'), 'true');
    assert.equal(await firstChoice.locator('span').textContent(), '✓');
    assert.equal(await firstChoice.locator('span').evaluate(el => getComputedStyle(el).color), 'rgb(37, 113, 99)');
    assert.notEqual(await firstChoice.evaluate(el => getComputedStyle(el).backgroundColor), 'rgba(0, 0, 0, 0)');
    await secondChoice.press('Enter');
    assert.equal(await firstChoice.getAttribute('aria-pressed'), 'false');
    assert.equal(await secondChoice.getAttribute('aria-pressed'), 'true');
    assert.equal(await secondChoice.locator('span').textContent(), '✓');
    const zoomChoice = assetDialog.getByRole('button', { name: '查看单选图片甲大图', exact: true });
    assert.equal(await zoomChoice.locator('img').getAttribute('src'), '/component-samples/image.svg?thumbnail=sample');
    await zoomChoice.click();
    const zoomedChoice = page.getByRole('dialog', { name: '单选图片甲', exact: true });
    await zoomedChoice.waitFor();
    assert.equal(await zoomedChoice.locator('img').getAttribute('src'), '/component-samples/image.svg');
    await page.keyboard.press('Escape');
    await zoomedChoice.waitFor({ state: 'hidden' });
    assert.equal(await firstChoice.getAttribute('aria-pressed'), 'false');
    assert.equal(await secondChoice.getAttribute('aria-pressed'), 'true');
    await assetDialog.getByRole('button', { name: '全屏播放单选视频', exact: true }).click();
    const fullVideo = page.getByRole('dialog', { name: '单选视频', exact: true });
    await fullVideo.waitFor();
    assert.ok((await fullVideo.getAttribute('class')).includes('dialog-fullscreen'));
    const player = fullVideo.locator('video[controls]');
    await player.evaluate(video => video.play());
    await contained(player, `${width}px / 全屏视频播放器`);
    assert.ok(await player.evaluate(video => {
      const { x, y, width, height } = video.getBoundingClientRect();
      return document.elementFromPoint(x+width/2, y+height-16) === video;
    }));
    const playingVideo = await player.elementHandle();
    await page.mouse.click(12, height/2);
    await fullVideo.waitFor({state:'detached'});
    assert.ok(await playingVideo.evaluate(video => video.paused));
    await playingVideo.dispose();
    assert.equal(await videoChoice.getAttribute('aria-pressed'), 'false');
    assert.equal(await secondChoice.getAttribute('aria-pressed'), 'true');
    await videoChoice.click();
    assert.equal(await videoChoice.getAttribute('aria-pressed'), 'true');
    await videoChoice.click();
    assert.equal(await videoChoice.getAttribute('aria-pressed'), 'false');
    assert.ok(await confirmAsset.isDisabled());
    await videoChoice.click();
    await confirmAsset.click();
    await assetDialog.waitFor({state:'detached'});
    const referenceMetadata=showcase.locator('.reference-media-metadata');
    assert.deepEqual(await referenceMetadata.locator(':scope > span').allTextContents(),['2.00秒','背景音乐']);
    await contained(referenceMetadata, `${width}px / 参考媒体卡元信息`);
    const soundCards=showcase.locator('.audio-reference-card');
    assert.equal(await soundCards.count(),2);
    for(const soundCard of await soundCards.all()) {
      await contained(soundCard,`${width}px / 紧凑声音卡片`);
      const title=await soundCard.locator('h3').boundingBox(), duration=await soundCard.locator('.audio-reference-card-duration').boundingBox();
      assert.ok(Math.abs(title.y+title.height/2-duration.y-duration.height/2)<2);
      assert.ok(duration.x>title.x+title.width);
      assert.ok((await soundCard.boundingBox()).height<70);
    }
    assert.equal(await soundCards.first().locator('.audio-reference-card-duration').innerText(),'时长：4.00秒');
    assert.equal(await soundCards.last().locator('.audio-reference-card-duration').innerText(),'时长：未取得');
    await soundCards.first().getByRole('button').click();
    await soundCards.first().getByRole('button',{name:'暂停AUD-SAMPLE@V001',exact:true}).waitFor();
    await soundCards.first().getByRole('button').click();
    const detailCards = showcase.locator('.asset-media-card').filter({ has: page.locator('.asset-media-details') });
    assert.equal(await detailCards.count(), 3);
    const pendingCard = detailCards.filter({ hasText: '已登记尚未生成' });
    assert.equal(await pendingCard.getByText('尚未生成图片', { exact: true }).count(), 1);
    assert.equal(await pendingCard.locator('img').count(), 0);
    const compactEmpty = showcase.locator('.asset-media-card-compact').filter({ hasText: 'A002 · 无图示例' });
    for (const [emptyCard, filledCard, expectedHeight] of [[pendingCard, detailCards.filter({ hasText: '仅有查看详情' }), 260], [compactEmpty, compactAsset, 180]]) {
      const empty = emptyCard.locator('.asset-media-placeholder');
      await contained(empty, `${width}px / 无图占位区域`);
      assert.equal((await empty.boundingBox()).height, expectedHeight);
      assert.equal((await filledCard.locator('.cover').boundingBox()).height, expectedHeight);
      assert.equal(await empty.getByRole('button').count(), 0);
      assert.equal(await empty.locator('svg[aria-hidden="true"]').count(), 1);
      assert.equal(await emptyCard.locator('img').count(), 0);
    }
    assert.equal(await compactEmpty.getByText('已登记，图片文件缺失。', { exact: true }).count(), 1);

    for (const card of await detailCards.all()) {
      const detailButton = card.getByRole('button', { name: '查看详情', exact: true });
      const edges = await detailButton.evaluate(el => ({ button: el.getBoundingClientRect().right, footer: el.parentElement.getBoundingClientRect().right }));
      assert.ok(Math.abs(edges.button - edges.footer) <= 1, `${width}px / 图片详情按钮右对齐`);
      const record = card.getByRole('link', { name: '生成记录', exact: true });
      if (await record.count()) {
        const edges = await record.evaluate(el => ({ link: el.getBoundingClientRect().left, footer: el.parentElement.getBoundingClientRect().left }));
        assert.ok(Math.abs(edges.link - edges.footer) <= 1, `${width}px / 生成记录保留左侧`);
        await record.click();
        await page.getByRole('dialog').getByText('本地示例生成记录。', { exact: true }).waitFor();
        await page.getByRole('dialog').getByRole('button', { name: '关闭', exact: true }).click();
      }
      await detailButton.click();
      await page.getByRole('dialog').getByText('本地图片详情示例。', { exact: true }).waitFor();
      await page.getByRole('dialog').getByRole('button', { name: '关闭', exact: true }).click();
    }
    const extendedCard=showcase.locator('.asset-media-card').filter({has:page.getByRole('heading',{name:'资源版本示例',exact:true})});
    await contained(extendedCard,`${width}px / 含补充信息图片卡`);
    assert.equal(await extendedCard.getByText('IMG-DEMO@V001 · 共用资源',{exact:true}).count(),1);
    const extendedBounds=await extendedCard.boundingBox(),extendedAction=await extendedCard.getByRole('button',{name:'详情',exact:true}).boundingBox();
    assert.ok(extendedAction.y+extendedAction.height<extendedBounds.y+extendedBounds.height,'supplemental actions stay within card');
    await extendedCard.getByRole('button',{name:'详情',exact:true}).click();
    await page.getByRole('dialog').getByText('本地图片详情示例。',{exact:true}).waitFor();
    await page.getByRole('dialog').getByRole('button',{name:'关闭',exact:true}).click();
    const fullscreenExample=showcase.locator('.asset-media-card').filter({has:page.getByRole('heading',{name:'全屏图片示例',exact:true})});
    for (const method of ['click','escape']) {
      await fullscreenExample.locator('.cover').click();
      const fullscreenDialog=page.getByRole('dialog',{name:'全屏图片示例',exact:true});
      await fullscreenDialog.waitFor();
      assert.ok((await fullscreenDialog.getAttribute('class')).includes('dialog-fullscreen'));
      if (method==='click') await fullscreenDialog.getByRole('button',{name:'退出全屏看图',exact:true}).click();
      else await page.keyboard.press('Escape');
      await fullscreenDialog.waitFor({state:'detached'});
    }
    for (const title of ['外层已命名的采用图','外层已命名的空图片']) {
      const card=showcase.getByRole('article',{name:title,exact:true});
      assert.equal(await card.locator('h3').count(),0);
      await contained(card,`${width}px / 隐藏重复标题图片卡`);
      assert.equal(await card.locator('.cover').count(),1);
    }
    await showcase.getByRole('article',{name:'外层已命名的采用图',exact:true}).locator('.cover').click();
    await page.getByRole('dialog').getByRole('link',{name:'下载',exact:true}).waitFor();
    await page.getByRole('dialog').getByRole('button',{name:'关闭',exact:true}).click();
    for (const name of ['16:9图片区域','16:9空图片区域']) {
      const card=showcase.getByRole('article',{name,exact:true});
      const rect=await card.locator('.cover').boundingBox();
      assert.ok(Math.abs(rect.width / rect.height - 16 / 9)<.01);
      await contained(card,`${width}px / ${name}`);
    }
    const ratioImage=showcase.getByRole('article',{name:'16:9图片区域',exact:true}).locator('img');
    assert.equal(await ratioImage.evaluate(el=>getComputedStyle(el).maxHeight),'none');
    assert.equal(await ratioImage.evaluate(el=>getComputedStyle(el).objectFit),'contain');
    const dimensionsCard=showcase.getByRole('article',{name:'仅保留尺寸的采用图',exact:true});
    await dimensionsCard.getByText('尺寸：',{exact:true}).waitFor();
    assert.equal(await dimensionsCard.locator('.asset-media-field').count(),1);
    assert.equal(await dimensionsCard.getByText('读取中',{exact:true}).count(),0);
    assert.match(await dimensionsCard.locator('.asset-media-field').innerText(), /^尺寸：\s*1280 × 720$/);
    assert.equal(await dimensionsCard.locator('img').getAttribute('src'), '/component-samples/image.svg?thumbnail=sample');
    assert.equal(await dimensionsCard.locator('.file-entry-main').count(),0);
    await contained(dimensionsCard,`${width}px / 仅尺寸图片卡`);
    const aspectCard=showcase.getByRole('article').filter({has:page.getByRole('heading',{name:'显示尺寸和比例的采用图',exact:true})});
    const aspectCaption=aspectCard.locator('.asset-media-dimensions');
    assert.match(await aspectCaption.innerText(), /^尺寸和比例：\s*1440 × 1080 · 4:3$/);
    const typography=await aspectCard.locator('h3, .asset-media-dimensions, .asset-media-dimensions .field-label').evaluateAll(nodes=>
      nodes.map(node=>{const style=getComputedStyle(node);return [style.fontFamily,style.fontSize,style.fontWeight,style.color];}));
    assert.deepEqual(typography,[typography[0],typography[0],typography[0]]);
    await contained(aspectCard,`${width}px / 尺寸和比例图片卡`);
    const stableMediaHeights=[];
    for (const name of ['固定预览图片','固定预览视频','固定预览空态']) {
      const card=showcase.getByRole('article',{name,exact:true});
      await contained(card,`${width}px / ${name}`);
      stableMediaHeights.push((await card.boundingBox()).height);
      assert.equal((await card.locator('.cover').boundingBox()).height,260);
      assert.equal(await card.getByRole('button',{name:/^下载/}).count(),0);
    }
    assert.equal(new Set(stableMediaHeights).size,1);
    const cardPlayer=showcase.getByRole('article',{name:'固定预览视频',exact:true}).locator('video');
    await contained(cardPlayer,`${width}px / 固定预览视频播放器`);
    assert.equal(await cardPlayer.getAttribute('controlslist'),'nodownload');
    for (const name of ['填充预览图片','填充预览视频','填充预览空态']) {
      const fill=showcase.getByRole('article',{name,exact:true});
      const {height:cardHeight}=await fill.boundingBox();
      const {height:frameHeight}=await fill.locator('.cover').boundingBox();
      assert.equal(cardHeight,240);
      assert.ok(frameHeight>0 && frameHeight<cardHeight);
      await contained(fill,`${width}px / ${name}`);
    }
    const fillVideo=showcase.getByRole('article',{name:'填充预览视频',exact:true}).locator('video');
    await contained(fillVideo,`${width}px / 容器内视频`);
    const fillImage=showcase.getByRole('article',{name:'填充预览图片',exact:true});
    await fillImage.locator('.cover').click({button:'right'});
    const fillImagePreview=page.getByRole('dialog',{name:'填充预览图片',exact:true});
    await fillImagePreview.getByRole('button',{name:'退出全屏看图'}).waitFor();
    await page.keyboard.press('Escape');
    await fillImagePreview.waitFor({state:'hidden'});
    const defaultCard=showcase.getByRole('article',{name:'外层已命名的采用图',exact:true});
    assert.equal(await defaultCard.getByText('文件：',{exact:true}).count(),1);
    assert.equal(await defaultCard.getByText('采用版本：',{exact:true}).count(),1);
    const emptyDimensionsCard=showcase.getByRole('article',{name:'仅保留尺寸的空图片',exact:true});
    assert.equal(await emptyDimensionsCard.locator('.asset-media-field').count(),0);
    await contained(emptyDimensionsCard,`${width}px / 仅尺寸空图片卡`);
    await dimensionsCard.locator('.cover').click();
    await page.getByRole('dialog').getByRole('link',{name:'下载',exact:true}).waitFor();
    await page.getByRole('dialog').getByRole('button',{name:'关闭',exact:true}).click();
    const naturalCard = showcase.getByRole('article',{name:'按原图比例展示',exact:true});
    const naturalImage = naturalCard.locator('.cover img');
    await naturalImage.scrollIntoViewIfNeeded();
    const natural = await naturalImage.evaluate(async img=>{
      await img.decode();
      const box=img.getBoundingClientRect(), cover=img.parentElement.getBoundingClientRect();
      return {width:box.width,height:box.height,coverWidth:cover.width,coverHeight:cover.height,
        availableWidth:img.parentElement.parentElement.clientWidth,ratio:img.naturalWidth/img.naturalHeight};
    });
    assert.ok(Math.abs(natural.width-natural.availableWidth)<1 && Math.abs(natural.width-natural.coverWidth)<1);
    assert.ok(Math.abs(natural.height-natural.coverHeight)<1 && Math.abs(natural.width/natural.height-natural.ratio)<.01);
    await contained(naturalCard,`${width}px / 按原图比例的图片卡片`);
    console.log(`图片卡片：${width}px普通／紧凑占位、默认与自定义提示、详情及记录对齐、本地预览和原图比例展示通过。`);
    await showcase.getByRole('button', { name: '文件与正文', exact: true }).click();
    const sampleDocument = showcase.locator('.document').filter({ has: page.locator('#sample-text') });
    const referenceSummary = sampleDocument.getByText('参考资料', { exact: true });
    const referenceContent = sampleDocument.getByText('这里是与示例正文关联的参考资料。', { exact: true });
    await sampleDocument.getByText('章节导航', { exact: true }).waitFor();
    assert.deepEqual(await sampleDocument.locator(':scope > details > summary').allTextContents(), ['文档信息', '章节导航', '参考资料']);
    assert.equal(await referenceContent.isVisible(), false);
    await referenceSummary.click();
    await referenceContent.waitFor();
    await contained(referenceContent, `${width}px / 文档参考入口`);
    await referenceSummary.click();
    assert.equal(await referenceContent.isVisible(), false);
    const liveDocument = showcase.getByRole('region', { name: '文档内的实时状态', exact: true });
    await liveDocument.getByText('制作状态：待启动', { exact: true }).waitFor();
    await liveDocument.getByText('章节导航', { exact: true }).click();
    await liveDocument.getByRole('button', { name: '切换示例制作状态', exact: true }).click();
    const changedStatus = liveDocument.getByText('制作状态：待审阅', { exact: true });
    await changedStatus.waitFor();
    await liveDocument.getByRole('navigation', { name: '章节导航', exact: true }).waitFor();
    assert.equal(await showcase.getByRole('button', { name: '读取新版本', exact: true }).count(), 0);
    await contained(changedStatus, `${width}px / 文档内的实时状态`);
    for (const [name, tag] of [['正文视频示例', 'video'], ['正文音频示例', 'audio'], ['正文原文件示例', null]]) {
      await showcase.getByRole('link', { name, exact: true }).click();
      const preview = page.getByRole('dialog', { name, exact: true });
      if (tag) await preview.locator(`${tag}[controls]`).waitFor();
      else await preview.getByRole('link', { name: /查看/ }).waitFor();
      await preview.getByRole('button', { name: '关闭', exact: true }).click();
    }
    const release = showcase.locator('.release-films');
    const releaseCategories = release.getByRole('navigation', { name: '成片交付分类', exact: true });
    assert.deepEqual(await releaseCategories.getByRole('button').allTextContents(), ['片头', '片尾', 'EP003', '其他文件']);
    assert.equal(await release.locator('video').getAttribute('aria-label'), '先导版.webm');
    assert.equal(await release.getByRole('button', { name: '上一页', exact: true }).count(), 0);
    assert.equal(await release.getByRole('button', { name: '下一页', exact: true }).count(), 0);
    await releaseCategories.getByRole('button', { name: '片尾', exact: true }).click();
    assert.equal(await release.locator('video').getAttribute('aria-label'), '结束版.webm');
    await releaseCategories.getByRole('button', { name: 'EP003', exact: true }).click();
    assert.equal(await release.getByRole('button', { name: '上一页', exact: true }).isDisabled(), true);
    assert.equal(await release.getByRole('button', { name: '下一页', exact: true }).isEnabled(), true);
    const releaseFiles = release.getByRole('navigation', { name: '成片交付选集', exact: true });
    assert.deepEqual(await releaseFiles.getByRole('button').allTextContents(), ['第1集', '第2集', '第3集', '第4集', '第5集']);
    await release.getByRole('button', { name: '下一页', exact: true }).click();
    assert.equal(await release.locator('video').getAttribute('aria-label'), '第6集.webm');
    const releasePlayer = await release.locator('video').elementHandle();
    await releaseCategories.getByRole('button', { name: '其他文件', exact: true }).click();
    assert.equal(await releasePlayer.evaluate(el => el.isConnected), false);
    assert.equal(await release.locator('video').getAttribute('aria-label'), '旧导出示例.webm');
    await releaseCategories.getByRole('button', { name: 'EP003', exact: true }).click();
    assert.equal(await release.locator('video').getAttribute('aria-label'), '第1集.webm');
    await contained(releaseCategories, `${width}px / 成片交付分类`);
    await contained(release.locator('.pagination'), `${width}px / 成片交付分类内分页`);
    assert.equal(await showcase.getByRole('link', { name: '查看原图 ↗', exact: true }).count(), 1);
    assert.equal(await showcase.getByRole('link', { name: '下载原图', exact: true }).count(), 1);
    await showcase.getByRole('button', { name: '选集与分段', exact: true }).click();
    const stripDemo = showcase.getByRole('region', { name: '分段与制作状态', exact: true });
    for (const layout of ['切换竖排', '切换横排']) {
      const output = stripDemo.getByRole('button', { name: /^分段 P001，成片时长 2\.375秒/ });
      const planned = stripDemo.getByRole('group', { name: '本场分段' }).last().getByRole('button', { name: '分段 P002，计划时长 3秒' });
      assert.ok((await output.innerText()).includes('2.375秒'));
      assert.ok((await planned.innerText()).includes('计划 3秒'));
      await stripDemo.getByRole('button', { name: layout }).click();
    }
    const episodeButtons = showcase.locator('.episode-grid-pairs .episode-button');
    assert.equal(await episodeButtons.count(), 5);
    assert.deepEqual(await episodeButtons.locator('.episode-button-duration').allTextContents(), ['1分20秒', '2分5.5秒*', '9.4秒', '20秒*']);
    assert.deepEqual(await episodeButtons.filter({has:page.locator('.episode-button-duration')}).evaluateAll(nodes=>nodes.map(el=>el.getBoundingClientRect().height)),[48,48,48,48]);
    await episodeButtons.last().click();
    await showcase.getByText('已选择：V001-穿搭展示',{exact:true}).waitFor();
    const episodeBounds = await episodeButtons.evaluateAll(nodes => nodes.map(node => {
      const box = node.getBoundingClientRect(); return { x: box.x, y: box.y, width: box.width };
    }));
    assert.equal(episodeBounds[0].y, episodeBounds[1].y, '桌面选集保持两列');
    assert.ok(episodeBounds[2].y > episodeBounds[0].y, '第三集另起一行');
    for (const button of await episodeButtons.all()) {
      await contained(button, `${width}px / 选集按钮及其时长`);
      for (const meta of await button.locator('.episode-button-meta').all()) await contained(meta, `${width}px / 选集时长与状态`);
    }
    for (const [titleStatus, background, color] of [
      ['待定集名', 'rgb(239, 241, 239)', 'rgb(105, 118, 111)'],
      ['临时集名', 'rgb(255, 241, 220)', 'rgb(162, 105, 22)'],
      ['最终定名', 'rgb(227, 242, 233)', 'rgb(36, 122, 72)'],
    ]) {
      const badge = showcase.locator('.episode-title-status').filter({ hasText: titleStatus });
      assert.deepEqual(await badge.evaluate(el => ({ background: getComputedStyle(el).backgroundColor, color: getComputedStyle(el).color })), { background, color }, `${width}px / ${titleStatus}颜色`);
      await contained(badge, `${width}px / ${titleStatus}标签`);
    }
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false, '集名状态示例不可横向越界');
    await checkSharedNavigation(page, width, selfTest);
    await checkSharedPlayback(page, width);
    await showcase.getByRole('button', { name: '任务卡片', exact: true }).click();
    const taskLinkStyles = [];
    for (const [selector, rowSelector] of [['.comfy-task', '.comfy-task-session-row'], ['.local-queue-card', '.local-queue-card-title']]) {
      const card = showcase.locator(selector), detail = card.getByRole('button', { name: /查看.*详情/ });
      assert.equal(await detail.textContent(), '任务组详情 →');
      taskLinkStyles.push(await styleOf(detail));
      assert.match(await detail.evaluate(el => getComputedStyle(el).textDecorationLine), /underline/);
      const edges = await detail.evaluate(el => ({ button: el.getBoundingClientRect().right, row: el.parentElement.getBoundingClientRect().right }));
      assert.ok(Math.abs(edges.button - edges.row) <= 1, `${width}px / 任务详情入口右对齐`);
      await contained(card.locator(rowSelector), `${width}px / 任务详情行`);
      await contained(card, `${width}px / 任务卡片`);
      await detail.click();
      await showcase.getByRole('status').filter({ hasText: '示例任务组：' }).waitFor();
    }
    assert.deepEqual(taskLinkStyles[0], taskLinkStyles[1], '运行与排队的任务组详情使用同一链接外观');
    await showcase.getByRole('button', { name: '按钮与切换', exact: true }).click();
    const linkExample = showcase.getByRole('button', { name: '链接操作示例', exact: true });
    await sameStyle(linkExample, taskLinkStyles[0], `${width}px / 公共下划线链接`);
    const copyLink=showcase.getByRole('button',{name:'用链接按钮复制示例文字',exact:true});
    await sameStyle(copyLink,taskLinkStyles[0],`${width}px / 链接复制按钮`);
    assert.equal(await copyLink.innerText(),'复制');
    assert.equal(await showcase.getByRole('button', { name: '禁用链接示例', exact: true }).isDisabled(), true);
    await linkExample.focus(); await page.keyboard.press('Enter');
    await showcase.getByRole('status').filter({ hasText: '链接示例已点击' }).waitFor();
    assert.deepEqual(forbidden, [], '测试不得访问API、外部网络或写入业务');
    assert.deepEqual(errors, [], '浏览器错误');
    console.log(`公共组件布局检查：${width}px普通/宽屏、最新/旧候选、展示页同规格样式、父容器及菜单边界通过。`);
    await checkCandidateMessages(page, width);
    await page.close();
  }
} finally {
  if (browser) await browser.close();
  if (server) await new Promise((resolve, reject) => server.httpServer.close(error => error ? reject(error) : resolve()));
  await rm(temp, { recursive: true, force: true });
}

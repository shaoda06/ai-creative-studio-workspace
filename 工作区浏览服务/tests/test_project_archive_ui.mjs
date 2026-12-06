// Real application with read-only in-memory API responses; no project or Codex writes.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { mkdtemp, readFile } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(new URL('../frontend/package.json', import.meta.url));
const { chromium } = require('playwright');
const { createServer } = await import(require.resolve('vite'));
const react = (await import(require.resolve('@vitejs/plugin-react'))).default;
const version = JSON.parse(await readFile(new URL('../frontend/package.json', import.meta.url))).version;
const restorePath = `我的应用数据/bdpan/Codex项目归档/示例电脑/示例空间/${'LongArchiveName'.repeat(8)}.tar.gz`;
const screenshots = await mkdtemp(path.join(os.tmpdir(), 'studio-project-archive-'));
const server = await createServer({ configFile: false, root: fileURLToPath(new URL('../frontend', import.meta.url)),
  plugins: [react()], define: { __APP_VERSION__: JSON.stringify(version) }, server: { host: '127.0.0.1', port: 0 } });
await server.listen();
const browser = await chromium.launch({ channel: 'chrome', headless: true });
try {
  for (const [width, height] of [[1280, 640], [1366, 768], [1920, 1080]]) {
    const page = await browser.newPage({ viewport: { width, height } });
    const errors = [], unexpected = [];
    page.on('pageerror', error => errors.push(String(error)));
    const spaces = [
      { id: 'nora', name: 'Nora 隔离空间', view: 'serial-drama', reasons: ['暂缓制作', '已完成'] },
      { id: 'iris', name: 'Iris 隔离空间', view: 'iris-commercial', reasons: ['停止合作', '已完成'] },
      { id: 'chloe', name: 'Chloe 隔离空间', view: 'chloe-commerce', project_layout: 'nested', reasons: ['暂停运营', '停止运营'] },
    ].map(space => ({ ...space, projects: [
      { id: '进行中的项目', name: '进行中的项目' },
      ...space.reasons.map((reason, index) => ({ id: `归档项目${index + 1}`, name: `归档项目${index + 1}`,
        ...(space.id === 'chloe' && index === 0 ? { detailsAvailable: false } : {}),
        archive: { status: 'archived', reason, archivedAt: '2026-11-08T12:00:00+08:00', restoredAt: '无',
          ...(index === 0 ? { diskCleanup: { releasedBytes: 536870912, restorePath } } : {}) } })),
    ] }));
    let fail = false;
    await page.route('**/api/**', route => {
      const url = decodeURIComponent(new URL(route.request().url()).pathname);
      if (route.request().method() !== 'GET') { unexpected.push(url); return route.abort(); }
      if (url === '/api/service') return route.fulfill({ json: { version, ready: true } });
      if (url === '/api/task-monitor') return route.fulfill({ json: { tasks: [], local_tasks: [], remote_nodes: [], local_counts: {}, history_updated_at: {} } });
      if (url === '/api/workspaces') return route.fulfill(fail ? { status: 409, json: { detail: '隔离项目：归档标记错误' } } : { json: spaces });
      if (/^\/api\/workspaces\/(nora|iris|chloe)\/project-index$/.test(url)) return route.fulfill({ json: { title: '项目总索引', html: `<p>${url.split('/')[3]} 隔离索引</p>` } });
      if (url === '/api/workspaces/iris/projects/归档项目1') return route.fulfill({ json: { name: '归档项目1', files: [] } });
      if (url === '/api/workspaces/chloe/contexts/进行中的项目/account-overview') return route.fulfill({ json: { direction: {}, videos: [] } });
      unexpected.push(url);
      return route.fulfill({ status: 404, json: { detail: 'Unexpected fixture request' } });
    });
    for (const space of spaces) {
      await page.goto(server.resolvedUrls.local[0] + '#/');
      const workspaceCard = page.getByRole('link', { name: new RegExp(space.name) });
      await workspaceCard.waitFor();
      assert.match(await workspaceCard.innerText(), /进行中 1 个 · 已归档 2 个/);
      await workspaceCard.click();
      await page.getByRole('button', { name: '进行中（1）', exact: true }).waitFor();
      await page.waitForFunction(count => document.querySelectorAll('.project-card').length === count, 1);
      assert.equal(await page.locator('.project-card').count(), 1);
      assert.match(await page.locator('.project-card').innerText(), /01-进行中的项目/);
      const active = space.id === 'nora' ? '/projects/进行中的项目' : `/spaces/${space.id}/${space.id === 'chloe' ? 'contexts' : 'projects'}/进行中的项目`;
      assert.equal(decodeURIComponent(await page.locator('a.project-card').getAttribute('href')), '#' + active);
      await page.getByRole('button', { name: '已归档（2）', exact: true }).click();
      await page.waitForFunction(count => document.querySelectorAll('.project-card').length === count, 2);
      assert.equal(await page.locator('.project-card').count(), 2);
      await page.getByRole('combobox', { name: '归档原因', exact: true }).click();
      await page.getByRole('option', { name: space.reasons[0], exact: true }).click();
      await page.waitForFunction(count => document.querySelectorAll('.project-card').length === count, 1);
      assert.equal(await page.locator('.project-card').count(), 1);
      const archiveCard = page.locator('article.project-card');
      assert.equal(await archiveCard.count(), 1);
      assert.equal(await archiveCard.getByRole('heading').innerText(), '归档项目1');
      assert.deepEqual(await archiveCard.locator('dt').allTextContents(), ['归档原因', '归档时间', '腾盘状态', '实际释放', '百度网盘找回路径']);
      assert.equal(await archiveCard.locator('dd').first().innerText(), space.reasons[0]);
      assert.equal(await archiveCard.locator('time').getAttribute('datetime'), '2026-11-08T12:00:00+08:00');
      assert.deepEqual(await archiveCard.locator('dd').allTextContents().then(items => items.slice(2)), ['已腾盘', '512.00 MiB', restorePath]);
      assert.ok(await archiveCard.locator('dd').last().evaluate(el => el.scrollWidth <= el.clientWidth + 1));
      assert.equal(await archiveCard.getAttribute('tabindex'), null);
      assert.equal(await archiveCard.locator('a, button').count(), 0);
      assert.doesNotMatch(await archiveCard.innerText(), /→/);
      const archiveListUrl = page.url();
      await archiveCard.click();
      assert.equal(page.url(), archiveListUrl);
      await page.reload();
      await page.getByRole('combobox', { name: '归档原因', exact: true }).waitFor();
      await page.waitForFunction(count => document.querySelectorAll('.project-card').length === count, 1);
      assert.equal(await page.locator('.project-card').count(), 1);
      await page.getByRole('combobox', { name: '归档原因', exact: true }).click();
      await page.getByRole('option', { name: '全部原因', exact: true }).click();
      await page.waitForFunction(count => document.querySelectorAll('.project-card').length === count, 2);
      assert.equal(await page.locator('.project-card').count(), 2);
      const untouched = page.locator('article.project-card').filter({ has: page.getByRole('heading', { name: '归档项目2', exact: true }) });
      assert.deepEqual(await untouched.locator('dt').allTextContents(), ['归档原因', '归档时间', '腾盘状态']);
      assert.equal(await untouched.locator('dd').last().innerText(), '未腾盘');
      await page.getByRole('button', { name: '查看项目总索引', exact: true }).click();
      await page.getByRole('dialog').getByText(space.id + ' 隔离索引', { exact: true }).waitFor();
      await page.keyboard.press('Escape');
      await page.screenshot({ path: path.join(screenshots, `${space.id}-${width}.png`) });
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
    }
    await page.goto(server.resolvedUrls.local[0] + '#/spaces/iris/projects/' + encodeURIComponent('归档项目1'));
    await page.getByRole('combobox', { name: '切换项目', exact: true }).click();
    await page.getByRole('option', { name: /归档项目1.*已归档.*停止合作/ }).waitFor();
    assert.ok(await page.evaluate(() => [...document.querySelectorAll('[role="listbox"]:popover-open')].every(el => {
      const r = el.getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth + 1 && r.bottom <= innerHeight + 1;
    })));
    await page.keyboard.press('Escape');
    await page.goto(server.resolvedUrls.local[0] + '#/spaces/chloe/contexts/' + encodeURIComponent('进行中的项目'));
    await page.getByRole('combobox', { name: '切换项目', exact: true }).click();
    await page.getByRole('option', { name: /归档项目2.*已归档.*停止运营/ }).waitFor();
    assert.equal(await page.getByRole('option', { name: /归档项目1/ }).count(), 0);
    await page.keyboard.press('Escape');
    spaces[1].projects = [];
    await page.goto(server.resolvedUrls.local[0] + '#/');
    await page.reload();
    const emptyWorkspace = page.getByRole('link', { name: /Iris 隔离空间/ });
    await emptyWorkspace.waitFor();
    assert.match(await emptyWorkspace.innerText(), /进行中 0 个 · 已归档 0 个/);
    await emptyWorkspace.click();
    await page.getByText('暂无进行中的项目。', { exact: true }).waitFor();
    await page.getByRole('button', { name: '已归档（0）', exact: true }).click();
    await page.getByText('暂无已归档项目。', { exact: true }).waitFor();
    fail = true;
    await page.reload();
    await page.getByText('资料读取失败，请点击重新读取。', { exact: false }).first().waitFor();
    fail = false;
    await page.getByRole('button', { name: '重新读取', exact: true }).first().click();
    await page.getByText('暂无已归档项目。', { exact: true }).waitFor();
    assert.deepEqual(errors, []);
    assert.deepEqual(unexpected, []);
    await page.close();
  }
  console.log('PASS: home workspace counts and links, static archive cards, archive reasons, refresh, switcher badges, empty/error recovery and three desktop sizes. Screenshots: ' + screenshots);
} finally { await browser.close(); await server.close(); }

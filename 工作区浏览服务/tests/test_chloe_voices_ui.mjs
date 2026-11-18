import { chloeAssetResponse } from './chloe_asset_fixtures.mjs';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { mkdtemp, readFile } from 'node:fs/promises';
const require=createRequire(new URL('../frontend/package.json',import.meta.url));
const {chromium}=require('playwright');
const {createServer}=await import(pathToFileURL(require.resolve('vite')).href);
const react=(await import(pathToFileURL(require.resolve('@vitejs/plugin-react')).href)).default;
const frontend=fileURLToPath(new URL('../frontend/',import.meta.url));
const version=JSON.parse(await readFile(frontend+'package.json','utf8')).version;
const output=await mkdtemp(join(tmpdir(),'chloe-voices-'));
const server=await createServer({configFile:false,root:frontend,plugins:[react()],define:{__APP_VERSION__:JSON.stringify(version)},server:{host:'127.0.0.1',port:0}});
await server.listen();
const browser=await chromium.launch({channel:'chrome',headless:true});
const media={kind:'audio',name:'样本',key:'sample.wav',url:'/component-samples/tone.wav'};
const types=['背景音乐','环境声','音效','人物声音参考'];
const cards=[
 {id:'A001',name:'声音甲',media,type:types[3],reference:{duration:1}},
 {id:'A002',name:'声音乙',media:null,type:types[3]},
 {id:'A003',name:'配乐甲',media,type:types[0],reference:{duration:65}},
 ...Array.from({length:22},(_,index)=>({
  id:`A${String(index+4).padStart(3,'0')}`,name:`声音样本 ${index+4}`,media,type:types[3],reference:{duration:59.999},
 })),
];
const detail={id:'A001',name:'声音甲',description:'轻柔、自然的普通话声线',models:[{id:'M001',name:'M001 · 模特甲'}],sections:['关联资料','当前采用','采用变更','执行记录','输入记录','输出记录','审阅记录','返修记录'].map(heading=>({heading,html:'',empty:true})),versions:[
 {purpose:'声音原始参考',resource:'AUD-TEST',version:'V001',media,duration:1,adopted:false,execution:'不适用',sourceHtml:'<p>原件</p>'},
 {purpose:'声音原始参考',resource:'VID-TEST',version:'V001',media:{kind:'video',name:'原始视频',key:'sample.webm',url:'/component-samples/video.webm'},duration:1,adopted:false,execution:'不适用',sourceHtml:'<p>原件</p>'},
 ...Array.from({length:8},(_,i)=>({purpose:'声音参考',resource:'AUD-TEST',version:`V00${i+1}`,media,duration:i+1,adopted:i===7,execution:'不适用',sourceHtml:'<p>来源样本</p>'}))
]};
try {
 for(const [width,height] of [[1280,640],[1366,768],[1920,1080]]){
  const page=await browser.newPage({viewport:{width,height}}); const errors=[],unexpected=[];let empty=false,failed=false,noReference=false;
  let finishInitialLoad;
  const initialLoad=new Promise(resolve=>{finishInitialLoad=resolve;});
  page.on('pageerror',error=>errors.push(String(error)));
  await page.route('**/api/**',route=>{
   const path=new URL(route.request().url()).pathname;
   if(route.request().method()!=='GET') unexpected.push(route.request().method()+' '+path);
   if(path==='/api/workspaces/test/shared-voices') {
    const search=new URL(route.request().url()).searchParams.get('search');
    const selected=empty?[]:cards.filter(card=>!search || card.name.includes(search));
    return initialLoad.then(()=>failed ? route.fulfill({status:409,json:{detail:'声音资料错误'}}) : route.fulfill({json:{...chloeAssetResponse(route.request().url(),selected),types}}));
   }
   if(path==='/api/workspaces/test/shared-voices/A001') return route.fulfill({json:noReference ? {...detail,versions:[]} : detail});
   if(path==='/api/workspaces/test/shared-models') return route.fulfill({json:chloeAssetResponse(route.request().url(), [])});
   if(path==='/api/service') return route.fulfill({json:{version,ready:true}});
   if(path==='/api/task-monitor') return route.fulfill({json:{tasks:[],local_tasks:[],remote_nodes:[],local_counts:{},history_updated_at:{}}});
   if(path==='/api/workspaces') return route.fulfill({json:[{id:'test',name:'Chloe声音隔离验证',view:'chloe-commerce',projects:[]}]});
   unexpected.push(path);return route.fulfill({status:404,json:{detail:'unexpected'}});
  });
  const url=server.resolvedUrls.local[0]+'#/spaces/test?section=assets&asset=voices';
  await page.goto(url);
  const filters=page.getByRole('group',{name:'按类型筛选',exact:true});
  const clear=filters.getByRole('button',{name:'清空',exact:true});
  const loading=page.locator('.chloe-assets-content .page-loading');
  await loading.waitFor();
  assert.ok((await filters.boundingBox()).y < (await loading.boundingBox()).y);
  assert.ok(await clear.isDisabled());
  finishInitialLoad();
  const music=filters.getByRole('checkbox',{name:'背景音乐',exact:true});
  const effect=filters.getByRole('checkbox',{name:'音效',exact:true});
  await music.waitFor();
  assert.equal(await filters.getByRole('checkbox').count(),4);
  assert.equal(await filters.locator('input:checked').count(),0);
  const voiceCards=page.locator('.chloe-voices-list .reference-media-card');
  assert.equal(await voiceCards.count(),24);
  const rowTops=await voiceCards.evaluateAll(cards=>cards.map(card=>card.getBoundingClientRect().top));
  assert.equal(new Set(rowTops).size,12);
  assert.deepEqual(await voiceCards.nth(0).locator('.reference-media-metadata > span').allTextContents(),['人物声音参考','0分01.00秒']);
  assert.equal(await voiceCards.nth(3).getByText('1分00.00秒',{exact:true}).count(),1);
  const filterColors=await filters.locator('.status-badge').evaluateAll(badges=>badges.map(badge=>getComputedStyle(badge).backgroundColor));
  assert.equal(new Set(filterColors).size,4);
  assert.equal(await voiceCards.nth(2).locator('.status-badge').evaluate(badge=>getComputedStyle(badge).backgroundColor),filterColors[0]);
  const [first,second,third]=await Promise.all([0,1,2].map(index=>voiceCards.nth(index).boundingBox()));
  assert.ok(first.y===second.y && second.x>first.x && third.y>first.y && third.x===first.x,'声音列表每行两张卡片');
  if(width===1280){
   await page.setViewportSize({width:700,height});
   const [upper,lower]=await Promise.all([0,1].map(index=>voiceCards.nth(index).boundingBox()));
   assert.ok(lower.y>upper.y && lower.x===upper.x,'窄屏使用单列');
   await page.setViewportSize({width,height});
  }
  await page.getByRole('button',{name:'下一页',exact:true}).click();
  await page.getByRole('button',{name:'A025 · 声音样本 25',exact:true}).waitFor();
  assert.equal(await voiceCards.count(),1);
  await music.check();
  await voiceCards.getByText('1分05.00秒',{exact:true}).waitFor();
  assert.equal(await voiceCards.count(),1);
  assert.equal(new URLSearchParams(new URL(page.url()).hash.split('?')[1]).get('assetPage'),null);
  await page.getByRole('button',{name:'播放A003 · 配乐甲',exact:true}).click();
  await page.waitForFunction(()=>document.querySelector('audio')?.currentTime>0);
  await effect.check();
  await voiceCards.getByText('1分05.00秒',{exact:true}).waitFor();
  await music.uncheck();
  await page.getByText('暂无声音资料。',{exact:true}).waitFor();
  await clear.click();
  const search=page.getByRole('searchbox',{name:'搜索声音',exact:true});
  await search.fill('配乐甲');
  await effect.check();
  await page.getByText('暂无声音资料。',{exact:true}).waitFor();
  await clear.click();
  assert.equal(await search.inputValue(),'配乐甲');
  await page.getByRole('button',{name:'A003 · 配乐甲',exact:true}).waitFor();
  await page.getByRole('button',{name:'A001 · 声音甲',exact:true}).waitFor({state:'hidden'});
  await search.clear();
  await page.getByRole('button',{name:'A001 · 声音甲',exact:true}).waitFor();
  assert.ok(await page.getByRole('button',{name:'A002 · 声音乙暂无音频'}).isDisabled());
  await page.getByRole('button',{name:'播放A001 · 声音甲'}).click();
  await page.waitForFunction(()=>document.querySelector('audio')?.currentSrc.includes('tone.wav'));
  await page.getByRole('button',{name:'A001 · 声音甲',exact:true}).click();
  await page.getByRole('heading',{name:'声音信息',exact:true}).waitFor();
  assert.equal(await page.getByRole('region',{name:'原始参考'}).getByRole('button').count(),2);
  const modelRow=page.locator('.chloe-overview-fields > div').filter({has:page.getByText('关联模特',{exact:true})});
  const labelBox=await modelRow.locator('dt').boundingBox(), modelBox=await modelRow.locator('a').boundingBox();
  assert.ok(Math.abs(labelBox.y+labelBox.height/2-modelBox.y-modelBox.height/2)<2,'关联模特标签和链接对齐');
  const recording=page.locator('.audio-reference-card').first();
  const titleBox=await recording.locator('h3').boundingBox(), durationBox=await recording.locator('.audio-reference-card-duration').boundingBox();
  assert.ok(Math.abs(titleBox.y+titleBox.height/2-durationBox.y-durationBox.height/2)<2,'标题和时长同排');
  assert.ok(durationBox.x>titleBox.x+titleBox.width,'时长靠右');
  assert.ok((await recording.boundingBox()).height<70,'声音卡片保持紧凑');
  await page.getByRole('button',{name:'播放AUD-TEST@V008'}).click();
  await page.waitForFunction(()=>document.querySelector('audio')?.currentSrc.includes('tone.wav'));
  await page.getByRole('button',{name:'参考 1 · AUD-TEST@V001'}).click();
  await page.getByRole('dialog').waitFor();
  assert.ok(await page.locator('audio').first().evaluate(node=>node.paused));
  await page.keyboard.press('Escape');
  await page.getByText('其他版本',{exact:true}).click();
  const versions=page.getByRole('region',{name:'声音参考'}).locator('.chloe-model-versions');
  assert.equal(await versions.locator('article').count(),7);
  assert.equal(await versions.locator('h3').first().textContent(),'AUD-TEST@V007');
  assert.ok(await versions.evaluate(node=>node.scrollHeight>node.clientHeight));
  assert.ok(Math.abs((await versions.locator('.audio-reference-card').first().boundingBox()).height-(await recording.boundingBox()).height)<1,'采用与候选使用同一紧凑卡片');
  const left=await page.getByRole('region',{name:'声音信息',exact:true}).boundingBox();
  const right=await page.getByRole('region',{name:'声音参考',exact:true}).boundingBox();
  assert.ok(left.x<right.x && Math.abs(left.y-right.y)<2);
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true);
  await page.screenshot({path:output+`/${width}.png`,fullPage:true});
  await page.getByRole('link',{name:'返回声音列表'}).click();
  await page.getByRole('button',{name:'A001 · 声音甲',exact:true}).waitFor();
  empty=true;await page.reload();await page.getByText('暂无声音资料。',{exact:true}).waitFor();
  failed=true;await page.reload();await page.getByText('资料读取失败，请点击重新读取。',{exact:false}).waitFor();
  failed=false;await page.getByRole('button',{name:'重新读取',exact:true}).click();await page.getByText('暂无声音资料。',{exact:true}).waitFor();
  assert.equal(await page.getByRole('link',{name:/演示/}).count(),0);
  noReference=true; empty=false; await page.goto(url+'&voice=A001');
  await page.getByText('尚未采用声音参考。',{exact:true}).waitFor();
  assert.equal(await page.getByText('其他版本',{exact:true}).count(),0);
  assert.deepEqual(errors,[]);assert.deepEqual(unexpected,[]);
  await page.close();
 }
 console.log('声音列表、详情、采用、试听切换、空态及错误重试：三档桌面通过。截图：'+output);
}finally{await browser.close();await server.close();}

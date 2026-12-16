'use strict';
// What the lobby and the page of an episode share.
const $ = (id) => document.getElementById(id);
const all = (q, root = document) => [...root.querySelectorAll(q)];
const query = new URLSearchParams(location.search);
let lang = query.get('lang') || localStorage.getItem('board_lang') || (navigator.language.startsWith('zh') ? 'zh' : 'en');
if (query.get('lang')) localStorage.setItem('board_lang', lang);
const L = (pair) => lang === 'en' ? pair[1] : pair[0];
const say = (x) => !x ? '' : typeof x === 'string' ? x : lang === 'en' ? x.en : x.zh;
const pause = (ms) => new Promise((done) => setTimeout(done, ms));
const make = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };
const put = (e, text) => { if (e.textContent !== text) e.textContent = text; };  // touched only when it changes

const TASKS = {
  align_blocks: ['用三角板把三个方块推成一排', 'push three blocks into a row with the set square'],
  arrange_largest_number: ['把数字排成最大的数', 'arrange digits into the largest number'],
  build_tower: ['搭塔', 'build a tower'],
  classify_objects: ['按类别放进三个篮子', 'sort objects into three baskets'],
  classify_objects_by_language: ['按指令分类放进三个篮子', 'sort objects into the baskets named'],
  cover_blocks: ['用杯子罩住方块，再按颜色揭开', 'cover blocks with cups, uncover by colour'],
  deposit_coin: ['把硬币投进存钱罐', 'put the coin into the coin bank'],
  fasten_screws: ['把螺母拧到同色的螺栓上', 'screw nuts onto bolts of the same colour'],
  fill_egg_holder: ['把四个鸡蛋放进蛋托，盖上盖子', 'put four eggs into the holder, close the lid'],
  fill_pen_holder: ['一手拿笔筒，一手把笔放进去', 'hold the pen holder, put all pens in'],
  fold_clothes: ['叠衣服', 'fold the clothes'],
  general_pickup: ['把指定的物体拿起 10 cm', 'lift the named object by 10 cm'],
  hang_mugs: ['把杯子挂到杯架上', 'hang the mugs on the rack'],
  imitate_sorting_sequence: ['记住放的顺序，照样放进篮子', 'remember the order, repeat it'],
  insert_key: ['换手、插钥匙、转动', 'hand over the key, insert and turn it'],
  insert_tubes: ['把三根试管插进架子', 'insert three tubes into the rack'],
  make_kong: ['麻将：等对手出牌后开杠', 'mahjong: declare a kong'],
  make_toast: ['烤面包', 'make toast'],
  match_and_pick_from_conveyor: ['传送带：记住第一个，再出现时拿起来', 'conveyor: pick the first object when it comes again'],
  organize_table: ['整理桌面', 'organize the table'],
  pack_objects_into_box: ['把物体正面朝左装进盒子', 'pack the objects, fronts to the left'],
  pick_from_conveyor_by_image: ['传送带：按图片挑物体放进篮子', 'conveyor: pick what the picture shows'],
  play_Xylophone: ['敲木琴', 'play the xylophone'],
  play_stacking_toy: ['把套圈放到对应的柱子上', 'put the pieces onto the right pegs'],
  play_tic_tac_toe: ['下井字棋', 'play tic-tac-toe'],
  plug_in_charger: ['把充电器插进插排', 'plug in the charger'],
  pour_balls_into_vase: ['把杯里的球倒进花瓶', 'pour the balls into the vase'],
  pour_by_language: ['按指令倒', 'pour as told'],
  pour_liquid_into_cup: ['把瓶里的液体倒进杯子', 'pour the liquid into the cup'],
  press_by_number: ['按卡片上的数字按按钮', 'press buttons as often as the cards say'],
  push_T: ['把 T 形块推到垫子上对齐', 'push the T block onto its pad'],
  put_bottles_into_dustbin: ['把瓶子扔进垃圾桶', 'throw the bottles into the bin'],
  solve_equation: ['补全算式', 'complete the equation'],
  sort_nesting_dolls_by_size: ['套娃从小到大排成一排', 'line up nesting dolls by size'],
  stack_blocks: ['叠三个方块', 'stack three blocks'],
  stack_blocks_by_language: ['按指令叠方块', 'stack blocks as told'],
  stack_bowls: ['叠三个碗', 'stack three bowls'],
  store_laptop_and_headphones: ['挂好耳机，合上电脑放进立架', 'hang the headphones, store the laptop'],
  store_tools_in_toolbox: ['把工具放进工具箱对应的位置', 'put each tool into its place'],
  swap_T: ['交换两个 T 形块', 'swap two T blocks'],
  swap_blocks: ['借空垫子交换两个方块', 'swap two blocks using an empty mat'],
  sweep_blocks: ['用扫帚和簸箕扫方块', 'sweep the blocks into the dustpan'],
};
function taskName(name) {
  if (TASKS[name]) return L(TASKS[name]);
  const base = TASKS[name.replace(/_random$/, '')];
  return base ? L(base) + L(['（随机场景）', ' (random scene)']) : '';
}
const aboutRun = (run) => run.robot ? run.instruction || '' : taskName(run.task);  // in a line: a robot's goal, a task in plain words
const PHASES = {queued: ['排队中', 'queued'], starting: ['启动中', 'starting'], running: ['就绪', 'ready'], stopping: ['正在关闭', 'closing'],
  stopped: ['已关闭', 'closed'], failed: ['没有跑起来', 'failed']};
function chipOf(run, busy) {  // [class, text] of a run's phase
  if (run.robot) return robotChip(run, busy);
  if (run.phase === 'over') return run.success ? ['success', L(['成功', 'success'])] : ['over', L(['没有成功', 'not successful'])];
  if (run.phase === 'running' && busy) return ['busy', L(['执行中', 'working'])];
  return [run.phase === 'running' ? 'ready' : run.phase, L(PHASES[run.phase] || ['…', '…'])];
}

function robotChip(run, busy) {  // a session with a real robot: nobody judges it
  if (run.phase === 'over') return run.report ? ['told', run.report.done ? L(['报告：完成', 'reported done']) : L(['报告：没有完成', 'reported not done'])] : ['', L(['没有写报告', 'no report'])];
  if (run.phase === 'starting') return ['starting', L(['正在连接', 'connecting'])];
  if (run.phase === 'failed') return ['failed', run.left_moving ? L(['断开时还在动', 'broke off moving']) : L(['没有连上或中途断开', 'failed'])];
  if (run.phase !== 'running') return [run.phase, L(PHASES[run.phase] || ['…', '…'])];
  if (run.silent) return ['failed', L(['会话没有应答', 'no answer'])];
  if (run.lost) return ['failed', L(['机器人没有应答', 'no answer'])];
  if (run.moving) return ['busy', L(['在动', 'moving'])];
  if (run.held) return ['held', L(['已锁住', 'held'])];
  return busy ? ['busy', L(['执行中', 'working'])] : ['ready', L(['就绪', 'ready'])];
}

function words(root = document) {  // the fixed texts of the page or of a part of it, in the language chosen
  document.documentElement.lang = lang === 'en' ? 'en' : 'zh-CN';
  all('[data-zh]', root).forEach((e) => { e.textContent = lang === 'en' ? e.dataset.en : e.dataset.zh; });
  $('lang').textContent = lang === 'en' ? '中文' : 'EN';
}
function otherLanguage() {
  lang = lang === 'en' ? 'zh' : 'en';
  localStorage.setItem('board_lang', lang);
}
const once = (action) => (e) => { if (e.detail < 2) action(e); };  // a double click counts as one click
function twice(button, first, second, action) {  // a button that asks once more before it does what cannot be undone
  let timer = null;
  const show = (pair) => { button.dataset.zh = pair[0]; button.dataset.en = pair[1]; button.textContent = L(pair); };
  const calm = () => { clearTimeout(timer); timer = null; button.classList.remove('sure'); show(first); };
  show(first);
  button.onclick = once(() => {
    if (timer) { calm(); action(); return; }
    button.classList.add('sure'); show(second);
    timer = setTimeout(calm, 5000);
  });
}
async function post(path, body) {
  try {
    const r = await fetch(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {})});
    return await r.json();
  } catch (e) { return {ok: false, error: L(['连接断开了，请再点一次', 'the connection broke: press it again'])}; }
}

// -- text to be read ---------------------------------------------------------------------------------------
const descriptions = {};
async function description(task) {  // RoboDojo's official description of a task, and how it is scored
  if (!descriptions[task]) descriptions[task] = (await (await fetch('/api/task?name=' + encodeURIComponent(task))).json()).description || '';
  return descriptions[task];
}
function inline(text) {  // `code` and **bold**
  return text.split(/(`[^`]+`|\*\*[^*]+\*\*)/).filter(Boolean).map((t) => /^`.+`$/.test(t) ? make('code', '', t.slice(1, -1)) : /^\*\*.+\*\*$/.test(t) ? make('b', '', t.slice(2, -2)) : t);
}
function typeset(text) {  // the little Markdown that these texts use, as elements
  const blocks = [], cjk = /[⺀-鿿＀-￯]$/;
  let now = null, fence = false;  // the block that the next line may belong to
  const begin = (kind, text, mark) => { blocks.push(now = {kind, text, mark}); };
  const go = (line) => { now.text += (cjk.test(now.text) ? '' : ' ') + line.trim(); };
  for (const line of text.trim().split('\n')) {
    const head = line.match(/^#+ (.*)/), item = line.match(/^(-|\d+\.) +(.*)/);
    if (line.startsWith('```')) { fence = !fence; if (fence) begin('pre', ''); else now = null; }
    else if (fence) now.text += (now.text && '\n') + line;
    else if (!line.trim()) now = null;
    else if (head) { begin('h3', head[1]); now = null; }
    else if (line.startsWith('|')) { if (now && now.kind === 'table') now.text += '\n' + line; else begin('table', line); }
    else if (item) begin('item', item[2], item[1] === '-' ? '•' : item[1]);
    else if (now && (now.kind === 'p' || now.kind === 'item')) go(line);
    else begin('p', line.trim());
  }
  return blocks.map(({kind, text, mark}) => {
    if (kind === 'pre') return make('pre', '', text);
    const e = make(kind === 'item' ? 'p' : kind, kind === 'item' ? 'item' : '');
    if (kind !== 'table') { if (mark) e.append(make('i', '', mark)); e.append(...inline(text)); return e; }
    const rows = text.split('\n').filter((row) => !/^[|\s-]+$/.test(row));
    if (rows.length < 8) e.className = 'whole';  // a small table stays in one piece
    e.append(make('thead'), make('tbody'));  // the head of a larger one keeps the first row with it
    rows.forEach((row, n) => {
      const tr = make('tr');
      for (const cell of row.replace(/^\||\|$/g, '').split('|')) { const c = make(n ? 'td' : 'th'); c.append(...inline(cell.trim())); tr.append(c); }
      e.children[n > 1 ? 1 : 0].append(tr);
    });
    return e;
  });
}
function fit(box, text) {  // a description in its box: a little smaller where it can all be seen at once that way, else with a button to the rest
  const over = () => box.clientHeight && box.scrollHeight > box.clientHeight + 1;
  all('.more', box).forEach((b) => b.remove());
  text.style.fontSize = '';
  for (const size of ['.9063rem', '.8438rem']) if (over()) text.style.fontSize = size;
  if (!over()) return;
  const more = make('button', 'open more');
  more.dataset.zh = '下面还有 ↓'; more.dataset.en = 'More below ↓';
  more.textContent = L([more.dataset.zh, more.dataset.en]);
  more.onclick = () => { box.scrollTop += box.clientHeight * .75; };
  box.onscroll = () => { more.hidden = box.scrollTop + box.clientHeight > box.scrollHeight - 6; };
  box.append(more);
  box.onscroll();
}
function plain(text) {  // the quick reference: its columns matter, so it stays as it is but for the "## " headings
  const out = [];
  let body = null;
  for (const line of text.trim().split('\n')) {
    const head = line.match(/^## (.*)/);
    if (head) { out.push(make('h3', '', head[1])); body = null; } else if (body) body.textContent += '\n' + line; else if (line.trim()) out.push(body = make('pre', '', line));
  }
  return out;
}

// -- the views of a page, behind the large buttons at the top: the page's own ones, how to use it, the prompt --------
// The two texts come one screenful at a time, so that nobody has to scroll to the right place.
const GUIDE = `
  <div id="guidebar">
    <h2 id="guidetitle" data-zh="怎么用这个看板（人和 computer-use agent 都适用）" data-en="How to use this board (people and computer-use agents)"></h2>
    <div class="seg" id="whose"></div>
    <div class="seg" id="kinds"><button data-kind="quick" data-zh="速查" data-en="Quick reference"></button><button data-kind="full" data-zh="完整提示词（英文）" data-en="Full prompt"></button></div>
    <span class="grow"></span>
    <span id="copied" class="muted"></span>
    <button id="copy" data-zh="复制全文" data-en="Copy all"></button>
    <button id="previous" data-zh="← 上一屏" data-en="← Previous"></button><b id="screenno" class="num"></b><button id="next" class="act" data-zh="下一屏 →" data-en="Next →"></button>
  </div>
  <div id="chapters"></div>
  <div id="screen"><div id="text" class="doc"></div></div>`;
let view = 'work', kind = 'quick', screenNo = 0, source = '', wanted = '', viewed = () => {};
// whose texts they are: {name, title (in both languages), help and prompt (their addresses)}; with several there is a button each
let texts = [{name: '', help: '/api/help', prompt: '/api/prompt'}], whose = 0;
function textsOf(list) {
  if (JSON.stringify(list) === JSON.stringify(texts)) return;
  const name = texts[whose] && texts[whose].name;
  texts = list;
  whose = Math.max(0, texts.findIndex((t) => t.name === name));
  if (!$('guide').hidden) read();
}
function show(name) {  // 'work', 'howto', 'prompt', or one of the page's own
  view = name;
  const reading = name === 'howto' || name === 'prompt';
  document.querySelector('main').hidden = reading;
  $('guide').hidden = !reading;
  all('#views button').forEach((b) => { b.classList.toggle('on', b.dataset.view === name); b.setAttribute('aria-selected', b.dataset.view === name); });
  history.replaceState(null, '', location.pathname + location.search + (reading ? '#' + name : ''));
  if (reading) read();
  viewed(name);
}
async function read() {
  const full = view === 'prompt' && kind === 'full';
  $('guidetitle').hidden = !($('kinds').hidden = view !== 'prompt');
  all('#kinds button').forEach((b) => b.classList.toggle('on', b.dataset.kind === kind));
  const places = texts.map((t) => view === 'howto' ? t.help : t.prompt), one = places.every((at) => at === places[0]);
  $('whose').hidden = one;
  $('whose').replaceChildren(...(one ? [] : texts).map((t, i) => {
    const b = make('button', i === whose ? 'on' : '', L(t.title));
    b.onclick = () => { whose = i; read(); };
    return b;
  }));
  const at = places[whose], more = (what) => at + (at.includes('?') ? '&' : '?') + what;
  const from = view === 'howto' ? more(`lang=${lang}`) : full ? at : more(`quick=1&lang=${lang}`);
  wanted = from;
  const text = await (await fetch(from)).text();
  if (wanted !== from) return;  // something else was asked for meanwhile
  source = text;
  $('copied').textContent = '';
  const quick = view === 'prompt' && !full;
  $('text').classList.toggle('plain', quick);
  $('text').replaceChildren(...(quick ? plain : typeset)(text));
  $('chapters').hidden = !full;
  $('chapters').replaceChildren(...(full ? all('h3', $('text')) : []).map((h) => {
    const b = make('button', '', h.textContent);
    b.onclick = () => turn(Math.floor((h.getBoundingClientRect().left - $('text').getBoundingClientRect().left + 5) / width()));
    return b;
  }));
  turn(0);
}
const width = () => $('screen').clientWidth + parseFloat(getComputedStyle($('text')).columnGap);  // of a screenful, with the gap that follows it
function turn(to) {
  const count = Math.max(1, Math.ceil(($('text').scrollWidth + 30) / width()));
  screenNo = Math.max(0, Math.min(count - 1, to));
  $('text').style.transform = `translateX(${-screenNo * width()}px)`;
  $('screenno').textContent = `${screenNo + 1} / ${count}`;
  $('previous').disabled = screenNo === 0;
  $('next').disabled = screenNo === count - 1;
  const from = $('text').getBoundingClientRect().left + screenNo * width();
  let here = 0;  // the chapter that begins on this screenful, or goes on there
  all('h3', $('text')).forEach((h, i) => { if (h.getBoundingClientRect().left < from + width() - 20) here = i; });
  [...$('chapters').children].forEach((b, i) => b.classList.toggle('on', i === here));
}
function guide(onView) {
  viewed = onView;
  $('guide').innerHTML = GUIDE;
  all('#views button').forEach((b) => { b.onclick = () => show(b.dataset.view); });
  all('#kinds button').forEach((b) => { b.onclick = () => { kind = b.dataset.kind; read(); }; });
  $('previous').onclick = () => turn(screenNo - 1);
  $('next').onclick = () => turn(screenNo + 1);
  $('copy').onclick = async () => {
    try { await navigator.clipboard.writeText(source); $('copied').textContent = L(['已复制', 'copied']); } catch (e) {
      const r = document.createRange();
      r.selectNodeContents($('text')); getSelection().removeAllRanges(); getSelection().addRange(r);
      $('copied').textContent = L(['已选中，按 Ctrl+C', 'selected: press Ctrl+C']);
    }
  };
  let wheel = 0;
  $('guide').addEventListener('wheel', (e) => { if (Date.now() - wheel > 350 && Math.abs(e.deltaY) > 3) { wheel = Date.now(); turn(screenNo + Math.sign(e.deltaY)); } }, {passive: true});
  document.addEventListener('keydown', (e) => {
    if ($('guide').hidden) return;
    const by = {PageDown: 1, ArrowRight: 1, ArrowDown: 1, PageUp: -1, ArrowLeft: -1, ArrowUp: -1}[e.key];
    if (by) { e.preventDefault(); turn(screenNo + by); }
  });
  addEventListener('resize', () => { if (!$('guide').hidden) turn(screenNo); });
}
const asked = () => ['howto', 'prompt'].find((v) => location.hash === '#' + v) || 'work';  // the view that the address names

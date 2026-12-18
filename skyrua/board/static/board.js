'use strict';
// Episodes to write code for, each in a column of its own with its pictures, its code box and what its code printed:
// one on the page /s/<run>/, two side by side on /two/?left=<run>&right=<run>.  An episode is RoboDojo's, or a session
// with a real robot (run.robot): that one can be stopped from every view, and says all the time what it is.
const CAMS = ['head', 'left_wrist', 'right_wrist'].map((name) => ({name, width: 640, height: 480, fixed: name === 'head'}));
const ENDED = ['over', 'stopped', 'failed'];
const DOUBLE = !location.pathname.startsWith('/s/');
// the calls of `robot`: [name on the button, text it types, the part that is then selected, what it does]
const CALLS = [
  ['look', "robot.look('head', grid=True)", "'head', grid=True", ['看图；all 三个相机，grid 像素网格，marks 画标记', 'a picture; all: three cameras, grid: pixel grid, marks: draw marks']],
  ['look zoom', "robot.look('head', crop=(240, 180, 400, 300), zoom=4)", '(240, 180, 400, 300)', ['放大看一块区域', 'enlarge a region']],
  ['to_world', "p = robot.to_world('head', (320, 240)); print(p)", "'head', (320, 240)", ['像素变世界坐标；z= 给定高度，pair= 两个相机交会', 'a pixel to a world point; z= at a height, pair= from two cameras']],
  ['to_pixel', "print(robot.to_pixel((p[0], p[1], 0.80), 'head'))", '(p[0], p[1], 0.80)', ['世界坐标变像素', 'a world point to a pixel']],
  ['goto', "print(robot.goto('left', (p[0], p[1], 0.90), pitch=90, yaw=0, grip='open'))", '(p[0], p[1], 0.90)', ['移动手；dry_run=True 只试算', 'move a hand; dry_run=True only checks']],
  ['goto by', "print(robot.goto('left', by=(0, 0, 0.10)))", '(0, 0, 0.10)', ['相对现在的位置移动', 'move relative to where it is']],
  ['gripper', "g = robot.gripper('left', 'close'); print(g)", "'left', 'close'", ['张开、合上或 0~1', 'open, close or 0..1']],
  ['home', 'print(robot.home())', '', ['双臂回到初始位置', 'both arms to the start pose']],
  ['wait', 'print(robot.wait(25))', '25', ['原地等几步', 'hold still for some steps']],
  ['state', 'print(robot.state())', '', ['两只手的位置、角度、夹爪、步数', 'the hands: position, angles, gripper, steps']],
  ['image', "im = robot.image('head')", "'head'", ['画面的 numpy 数组', 'the picture as a numpy array']],
  ['camera', "print(robot.camera('head'))", "'head'", ['相机的焦距、中心、位姿', 'focal length, centre and pose of a camera']],
  ['task', 'print(robot.task)', '', ['任务指令和已用步数', 'the instruction and the steps used']],
];
const EXAMPLE = [`# 例子：抓起左边的方块。点一下图，像素就填进来
p = robot.to_world('head', (236, 250)); print(p)
print(robot.goto('left', (p[0], p[1], 0.88), pitch=90, yaw=0, grip='open'))
print(robot.goto('left', (p[0], p[1], 0.785)))
g = robot.gripper('left', 'close'); print(g)
if g.holding: print(robot.goto('left', by=(0, 0, 0.10)))
robot.look('head')`, `# An example: pick up a block. A click on the picture types its pixel
p = robot.to_world('head', (236, 250)); print(p)
print(robot.goto('left', (p[0], p[1], 0.88), pitch=90, yaw=0, grip='open'))
print(robot.goto('left', (p[0], p[1], 0.785)))
g = robot.gripper('left', 'close'); print(g)
if g.holding: print(robot.goto('left', by=(0, 0, 0.10)))
robot.look('head')`];
// the same for the real robots: kind is 'urai' (two arms) or 'franka' (one, which no call names)
function callsOf(kind, cams) {
  if (!kind) return CALLS;
  const arm = kind === 'urai' ? "'left', " : '', {name: main, width: w, height: h} = cams[0], at = (x, y) => `${Math.round(x * w)}, ${Math.round(y * h)}`;
  const above = `(p[0], p[1], p[2] + ${kind === 'urai' ? '0.08' : '0.10'})`, goto = `robot.goto(${arm}${above}, pitch=90, yaw=0, roll=0, grip='open'`;
  const up = kind === 'urai' ? '(0, 0, 0.08)' : '(0, 0, 0.10)';
  return [
    ['look', `robot.look('${main}', grid=True)`, `'${main}', grid=True`, ['看图；all 全部相机，grid 像素网格，marks 画标记', 'a picture; all: every camera, grid: pixel grid, marks: draw marks']],
    ['look zoom', `robot.look('${main}', crop=(${at(.375, .375)}, ${at(.625, .625)}), zoom=3)`, `(${at(.375, .375)}, ${at(.625, .625)})`, ['放大看一块区域', 'enlarge a region']],
    ['to_world', `p = robot.to_world('${main}', (${at(.5, .5)})); print(p)`, `'${main}', (${at(.5, .5)})`, ['像素变世界坐标；z= 给定高度，pair= 两个相机交会', 'a pixel to a world point; z= at a height, pair= from two cameras']],
    ['to_pixel', `print(robot.to_pixel(p, '${main}'))`, `p, '${main}'`, ['世界坐标变像素', 'a world point to a pixel']],
    ['try goto', `print(${goto}, dry_run=True))`, above, kind === 'urai' ? ['只试算，不动（终点允许差到机器人服务的容差）', 'only plans: nothing moves (the plan’s end may be off by the service’s tolerance)']
      : ['只试算，不动：够不够得到', 'only checks whether it can be reached: nothing moves']],
    ['goto', `print(${goto}))`, above, ['真的移动手', 'moves the hand']],
    ['goto by', `print(robot.goto(${arm}by=${up}))`, up, ['相对现在的位置移动', 'move relative to where it is']],
    ['gripper', `g = robot.gripper(${arm}'close'); print(g)`, `${arm}'close'`, ['张开、合上或 0~1', 'open, close or 0..1']],
    ...(kind === 'urai' ? [['both', 'print(robot.both(left=dict(by=(0, 0, 0.05)), right=dict(by=(0, 0, 0.05))))', 'left=dict(by=(0, 0, 0.05)), right=dict(by=(0, 0, 0.05))', ['两只手臂同时动', 'both arms at once']]] : []),
    ['home', 'print(robot.home())', '', ['按关节摆回会话开始时的位置；它不会自己抬高，先用 by= 抬起来', 'by a joint swing to where the session began; does NOT lift by itself: raise the hand first']],
    ['wait', 'print(robot.wait(25))', '25', ['原地等几步，一步 0.04 秒', 'hold still for some steps of 0.04 s']],
    ['state', 'print(robot.state())', '', ['手的位置、角度、夹爪', 'the hand: position, angles, gripper']],
    ['image', `im = robot.image('${main}')`, `'${main}'`, ['画面的 numpy 数组', 'the picture as a numpy array']],
    ['camera', `print(robot.camera('${main}'))`, `'${main}'`, ['相机的内参和位姿', 'matrix and pose of a camera']],
  ];
}
function exampleOf(kind, cams) {
  if (!kind) return EXAMPLE;
  const text = (first, then) => `${first}
print(robot.state()); robot.look('all', tile=True)
${callsOf(kind, cams)[2][1]}
${callsOf(kind, cams)[4][1]}
${then}`;
  return [text('# 例子：先看清楚，再试算；这几行不会让机器人动。点一下图，像素就填进来', '# 读过输出、看过画面，再把 dry_run=True 去掉，真的移动'),
    text('# An example: look, then try it out; these lines do not move the robot. A click on the picture types its pixel', '# Read what it says and look at the picture; then run the last line again without dry_run=True')];
}
const PLACES = {  // what the buttons of a column are called
  only: {badge: ['', ''], run: ['运行 (Ctrl+Enter)', 'Run (Ctrl+Enter)'], real: ['在真实机器人上运行 (Ctrl+Enter)', 'Run on the robot (Ctrl+Enter)'], halt: ['停 (Esc)', 'Stop (Esc)'], code: 'Python code'},
  left: {badge: ['左', 'Left'], run: ['运行左边', 'Run left'], real: ['在左边的真实机器人上运行', 'Run on the left robot'], halt: ['停左边', 'Stop left'], code: 'Python code, left column'},
  right: {badge: ['右', 'Right'], run: ['运行右边', 'Run right'], real: ['在右边的真实机器人上运行', 'Run on the right robot'], halt: ['停右边', 'Stop right'], code: 'Python code, right column'},
};
const STOP_LOST = {zh: '停止没有送到！请按机器人旁边的急停。', en: 'Stop did NOT get through: press the emergency stop at the robot.'};

function column(place) {
  const root = $('column').content.firstElementChild.cloneNode(true), ui = {};
  all('[data-ui]', root).forEach((e) => { ui[e.dataset.ui] = e; });
  const named = (e, pair) => { e.dataset.zh = pair[0]; e.dataset.en = pair[1]; };
  root.id = place;
  const label = (e, pair) => { named(e, pair); put(e, L(pair)); };
  named(ui.badge, PLACES[place].badge); named(ui.runcode, PLACES[place].run); named(ui.halt, PLACES[place].halt);
  ui.code.setAttribute('aria-label', PLACES[place].code);
  ui.runcode.title = 'Ctrl+Enter';
  $('columns').append(root);

  // the episode, and what is known of it
  let name = null, run = null, state = null, rev = -1, cam = '', shownSeq = {}, loading = {}, shownAt = {};
  let endOpen = false, lastPhase = '', aside = 'write', flashed = 0, heard = 0;  // aside: what is beside the pictures
  let looking = null, lookedAt = 0;  // a picture that robot.look took, in place of the live one
  let cells = [], cellsRev = -1, sentCode = null;
  let choosing = false, chosen = 0, form = null;
  const opened = new Set(), api = () => `/s/${name}/api/`, busy = () => !!(state && state.busy);
  const robot = () => !!(run && run.robot), kind = () => (run && run.kind) || '';  // a real robot's session, and which kind of robot
  const real = () => robot() && !!(state && state.robot && !state.robot.simulated);
  const called = () => `${run.robot} (${run.machine})`;  // two machines may each have an 'fr3'
  const open_ = () => robot() && (!ENDED.includes(run.phase) || run.left_moving);  // something to stop, perhaps
  const cut = () => robot() && run.phase === 'running' && (run.silent || Date.now() - heard > 5000);  // what the page shows is not how it stands now
  const prompts = () => robot() ? `${api()}prompt` : '/api/prompt';

  function open(next) {  // another episode takes this column's place (null: none yet, choose one)
    if (open_() && next !== name) tell(L([`${called()} 不在这个页面上了，这里的「停」管不到它。`, `${called()} is no longer on this page: STOP here does not reach it.`]), true);
    name = next;
    run = state = looking = sentCode = null;
    rev = cellsRev = -1; lookedAt = flashed = 0; cam = ''; lastPhase = '';
    shownSeq = {}; loading = {}; shownAt = {}; cells = []; opened.clear();
    endOpen = false; heard = Date.now();
    showAside('write');
    ui.note.value = '';
    tall(false);
    ui.code.value = '';
    all('img', root).forEach((img) => img.removeAttribute('src'));
    ui.starterror.textContent = '';
    look(null);
    choose(!next);
    renderCells();
    render();
    moved();
    if (next) follow();
  }
  function flash(text) {
    flashed = Date.now() + 3000;
    ui.hint.textContent = ui.hint.title = text; ui.hint.classList.add('told');
    setTimeout(render, 3100);
  }

  // -- pictures ---------------------------------------------------------------------------------------
  const cameras = () => (robot() ? state && state.cams || (run.cams || []).map((c) => ({name: c, width: 640, height: 480})) : CAMS);
  const camera = (which = cam) => cameras().find((c) => c.name === which) || cameras()[0] || CAMS[0];
  const others = () => cameras().filter((c) => c.name !== camera().name).map((c) => c.name);
  // which picture it is: RoboDojo's change with the simulation only, a robot's all the time
  const stamp = (key) => !robot() ? state.seq : run.phase !== 'running' ? run.phase : Math.floor(Date.now() / (key !== 'picture' ? 2500 : busy() ? 400 : 800));
  function load(key, img, camera, size) {
    const want = `${camera}.jpg?seq=${stamp(key)}${size}${busy() ? '&fast=1' : ''}${robot() ? '&any=1' : ''}`, mine = name;  // while the arms move: fewer bytes; any: however old, its age is shown
    if (shownSeq[key] === want || loading[key]) return;
    const next = loading[key] = new Image();
    next.onload = () => { if (mine !== name) return; img.src = next.src; shownSeq[key] = want; shownAt[camera] = Date.now(); loading[key] = null; refreshPictures(); };
    next.onerror = () => { if (mine !== name) return; loading[key] = null; setTimeout(refreshPictures, 600); };
    next.src = api() + 'frame/' + want;
  }
  function refreshPictures() {
    if (!state || (!robot() && state.seq === undefined)) return;
    load('picture', ui.picture, camera().name, '');
    others().slice(0, 2).forEach((other, i) => load('thumb' + i, [ui.thumb1, ui.thumb2][i].querySelector('img'), other, '&small=1'));
  }
  function enlarge(camera) { cam = camera; shownSeq = {}; look(null); render(); refreshPictures(); }
  ui.thumb1.onclick = () => enlarge(others()[0]);
  ui.thumb2.onclick = () => enlarge(others()[1]);
  function renderCameras() {  // a button each, the sizes, and where the world's x and y run in the picture of a fixed one
    const list = cameras(), now = camera(), names = list.map((c) => c.name).join();
    if (ui.cams.dataset.names !== names) {
      ui.cams.dataset.names = names;
      ui.cams.replaceChildren(...list.map((c) => { const b = make('button', '', c.name); b.setAttribute('role', 'radio'); b.onclick = () => enlarge(c.name); return b; }));
    }
    list.forEach((c, i) => { const b = ui.cams.children[i]; b.classList.toggle('on', c === now); b.setAttribute('aria-checked', c === now); });
    root.classList.toggle('wide', list.length > 0 && list[0].width > 1.5 * list[0].height);
    [ui.thumb1, ui.thumb2].forEach((b, i) => {
      const other = others()[i];
      b.hidden = !other;
      if (!other) return;
      const old = ageOf(other);
      put(b.querySelector('span'), other + (old > 600 ? L([' · 没有新画面', ' · no new picture']) : old ? L([` · ${old} 秒前`, ` · ${old} s old`]) : ''));
      b.title = L([`把 ${other} 放到大图`, `enlarge ${other}`]);
    });
    const axes = robot() && now.fixed && state && state.axes, old = ageOf(now.name);
    ui.axes.toggleAttribute('hidden', !axes);
    if (axes && ui.axes.dataset.of !== JSON.stringify(axes)) { ui.axes.dataset.of = JSON.stringify(axes); ui.axes.innerHTML = compass(axes); }
    ui.stale.hidden = !old;
    if (old) put(ui.stale, old > 600 ? L(['没有新画面', 'no new picture']) : L([`画面是 ${old} 秒前的`, `picture ${old} s old`]));
  }
  function ageOf(which) {  // how old a robot's picture is, in seconds, where that matters; else 0
    if (!robot() || run.phase !== 'running' || !state || !state.ages) return 0;
    const age = Math.max(which in state.ages ? state.ages[which] : 999, (Date.now() - (shownAt[which] || 0)) / 1000);
    return age > 4.5 ? Math.round(age) : 0;
  }

  const pictureUrl = (p) => `${api()}picture/${p.n}.jpg`;
  function look(p) {
    looking = p;
    ui.lookview.hidden = ui.looktools.hidden = !p;
    ui.tools.hidden = !!p;
    ui.at.textContent = '';
    if (p) { ui.lookimage.src = pictureUrl(p); ui.lookcaption.textContent = ui.lookcaption.title = p.caption; }
  }
  function pixelAt(e) {  // [camera, x, y] under the mouse (null: none), the middle of the first pixel being (0, 0)
    const box = ui.view.getBoundingClientRect(), u = e.clientX - box.left, v = e.clientY - box.top;
    const on = looking || camera(), scale = Math.min(box.width / on.width, box.height / on.height);  // it is shown whole, in the middle of the box
    const x = (u - (box.width - on.width * scale) / 2) / scale, y = (v - (box.height - on.height * scale) / 2) / scale;
    if (x < 0 || y < 0 || x > on.width || y > on.height || looking && !looking.cam) return null;
    return looking ? [looking.cam, looking.x0 + x / looking.zoom - 0.5, looking.y0 + y / looking.zoom - 0.5] : [on.name, x - 0.5, y - 0.5];
  }
  const digits = (v) => looking && looking.zoom > 1 ? (Math.round(v * 10) / 10).toFixed(1) : String(Math.max(0, Math.round(v)));
  const pair = (at) => `(${digits(at[1])}, ${digits(at[2])})`;
  ui.view.addEventListener('mousemove', (e) => { const at = pixelAt(e); ui.at.textContent = at ? pair(at) : ''; });
  ui.view.addEventListener('mouseleave', () => { ui.at.textContent = ''; });
  ui.view.addEventListener('click', (e) => {
    const box = ui.view.getBoundingClientRect(), ring = ui.cross;
    ring.style.left = (e.clientX - box.left) + 'px'; ring.style.top = (e.clientY - box.top) + 'px';
    ring.classList.remove('on'); void ring.offsetWidth; ring.classList.add('on');
    const at = pixelAt(e);
    if (at) typePixel(at); else flash(looking && !looking.cam ? L(['这张图上取不到像素，请看单个相机的图', 'no pixel there: look at the picture of one camera']) : L(['那里不在画面上', 'that is not on the picture']));
  });

  // -- typing for the person ----------------------------------------------------------------------------
  function lineAt(box, from, to) {  // where the line (or lines) of a selection begins and ends
    const end = box.value.indexOf('\n', to);
    return [box.value.lastIndexOf('\n', from - 1) + 1, end < 0 ? box.value.length : end];
  }
  function typePixel([camera, ...xy]) {  // where a pixel fits, only that; anywhere else a line of its own
    const box = ui.code, from = box.selectionStart, to = box.selectionEnd, chosen = box.value.slice(from, to);
    const [start, end] = lineAt(box, from, to), before = box.value.slice(start, from), point = pair([camera, ...xy]);
    const line = `p = robot.to_world('${camera}', ${point}); print(p)`;
    let text = `'${camera}', ${point}`;
    if (/^\(\s*[\d.]+\s*,\s*[\d.]+\s*\)$/.test(chosen)) box.setRangeText(text = point, from, to, 'end');  // an old pixel
    else if (/^'\w+', *\(\s*[\d.]+\s*,\s*[\d.]+\s*\)$/.test(chosen)) box.setRangeText(text, from, to, 'end');  // and its camera
    else if (!chosen && /[(,] *$/.test(before)) box.setRangeText(text, from, to, 'end');  // an argument is due here
    else if (!chosen && /= *$/.test(before)) box.setRangeText(text = `(${text})`, from, to, 'end');  // pair=
    else if (chosen) box.setRangeText((text = line) + '\n', start, start, 'preserve');  // above what is selected
    else if (!box.value.slice(start, end).trim()) box.setRangeText((text = line) + '\n', start, end, 'end');
    else box.setRangeText('\n' + (text = line), end, end, 'end');
    box.focus();
    flash(L([`已填进代码：${text}`, `typed into the code: ${text}`]));
  }
  function typeCall([, text, part]) {  // on a line of its own, with the part that one changes selected
    const box = ui.code;
    let [start, end] = lineAt(box, box.selectionStart, box.selectionEnd);
    if (box.value.slice(start, end).trim()) { box.setRangeText('\n' + text, end, end); start = end + 1; } else box.setRangeText(text, start, end);
    const at = part ? start + text.indexOf(part) : start + text.length;
    box.focus();
    box.setSelectionRange(at, at + part.length);
  }
  let fitted = null;
  function fitKind() {  // the calls, the example and the run button for the robot of this episode
    const of = JSON.stringify([!!run, kind(), real(), lang, cameras()]);
    if (fitted === of || !cameras().length) return;
    fitted = of;
    ui.calls.replaceChildren(...callsOf(kind(), cameras()).map((c) => {
      const b = make('button', 'call ' + c[0].replace(' ', '-'), c[0]);
      b.title = L(c[3]);
      b.onclick = () => typeCall(c);
      return b;
    }));
    ui.code.placeholder = L(exampleOf(kind(), cameras()));
    root.classList.toggle('robot', robot());
    label(ui.runcode, real() ? PLACES[place].real : PLACES[place].run);
    if (!cells.length) renderCells();
  }

  // -- code ---------------------------------------------------------------------------------------------
  async function runCode() {
    const text = ui.code.value, mine = name;
    if (!text.trim()) return flash(L(['先在代码框里写代码', 'write some code first']));
    if (!state || state.phase !== 'ready' || state.busy || state.cells_rev !== cellsRev) return flash(L(['上一段还在运行，等它结束或点「停」', 'the last cell is still running: wait, or press Stop']));
    sentCode = text;
    flashed = 0;
    look(null);
    state.busy = {zh: '开始运行', en: 'starting'};  // until the next state says more
    render();
    const r = await post(api() + 'code', {code: text, wait: false});
    if (mine === name && !r.ok && r.cell === undefined) { sentCode = null; state.busy = null; render(); flash(r.error); }
  }
  async function refreshCells() {
    if (!state || state.cells_rev === cellsRev) return;
    const want = state.cells_rev, mine = name, got = await (await fetch(api() + 'cells')).json();
    if (mine !== name) return;
    cells = got.cells; cellsRev = want;
    const last = cells[cells.length - 1];
    if (last && !last.running) {
      if (sentCode !== null && last.code === sentCode) {  // an error leaves the code in the box, to be put right
        if (!last.error && ui.code.value === sentCode) ui.code.value = '';
        sentCode = null;
      }
      const newest = last.pictures[last.pictures.length - 1];
      if (newest && newest.n > lookedAt) { lookedAt = newest.n; look(newest); }
    }
    renderCells();
  }
  async function showQuick() {
    if (!run) return ui.cells.replaceChildren();
    const from = `${prompts()}?quick=1&lang=${lang}`, r = await fetch(from), li = make('li', 'quick');
    if (!r.ok) return;
    li.append(...plain(await r.text()));
    if (!cells.length && from === `${prompts()}?quick=1&lang=${lang}`) ui.cells.replaceChildren(li);
  }
  function renderCells() {
    if (!cells.length) return showQuick();
    ui.cells.replaceChildren(...[...cells].reverse().map((c) => {
      const ended = (c.error || '').startsWith('EpisodeOver');  // the episode ended under it: that is no mistake
      const li = make('li', c.running ? 'running' : c.error && !ended ? 'error' : 'ok');
      const head = make('div', 'row head');
      head.append(make('b', '', `[${c.n}]`), make('span', 'muted grow', c.running ? L(['运行中…', 'running…'])
        : robot() ? L([`运动 ${(c.steps * .04).toFixed(1)} 秒，共 ${c.seconds} 秒`, `moved for ${(c.steps * .04).toFixed(1)} of ${c.seconds} s`]) : L([`${c.steps} 步 · ${c.seconds} 秒`, `${c.steps} steps · ${c.seconds} s`])));
      const again = make('button', 'small', L(['放回代码框', 'edit again']));
      again.onclick = () => { ui.code.value = c.code; ui.code.focus(); };
      head.append(again);
      const src = make('pre', 'src' + (opened.has(c.n) ? ' open' : ''), c.code.trim());
      src.onclick = () => { if (!opened.delete(c.n)) opened.add(c.n); src.classList.toggle('open'); };
      li.append(head, src);
      if (c.output) li.append(make('pre', 'out', c.output));
      if (c.error) li.append(make('pre', ended ? 'muted' : 'err', ended ? L(['（这一局在这里结束了）', '(the episode ended here)']) : c.error));
      if (!c.running && !c.output && !c.error && !c.pictures.length) li.append(make('pre', 'muted', L(['（没有输出）', '(no output)'])));
      if (c.pictures.length) {
        const pics = make('div', 'pics');
        for (const p of c.pictures) {
          const b = make('button'), img = make('img');
          img.src = pictureUrl(p); b.title = img.alt = p.caption; b.onclick = () => look(p);
          b.append(img); pics.append(b);
        }
        li.append(pics);
      }
      return li;
    }));
  }
  const halt = () => { if (robot()) stopRobots(true, [self]); else if (busy()) post(api() + 'halt'); };
  async function stop(hold) {  // a real robot: asked for whatever the page believes, and its answer is told
    const still = state && state.phase === 'ready' && !state.busy && !state.moving && !cut();
    Object.values(loading).forEach((picture) => { if (picture) picture.src = ''; });  // a browser has six connections to the board: none waits for a picture now
    const r = await Promise.race([post(api() + 'halt', {hold: hold || !still}), pause(9000)]);
    const text = !r ? STOP_LOST : r.zh ? r : r.ok ? {zh: '已停。', en: 'Stopped.'} : run && run.phase === 'starting' ? {zh: '还没有连上：这个页面没有让它动过。手臂如果在动，请按机器人旁边的急停。', en: 'Not connected yet: this page has moved nothing. If the arms move, press the emergency stop at the robot.'} : STOP_LOST;
    return {ok: !!(r && r.ok), text: (DOUBLE ? `${called()}: ` : '') + say(text)};
  }
  function tall(yes) {  // two columns: the output in place of the pictures
    root.classList.toggle('tall', yes);
    named(ui.tall, yes ? ['回到画面', 'Pictures'] : ['展开输出', 'More output']);
    ui.tall.textContent = L([ui.tall.dataset.zh, ui.tall.dataset.en]);
  }
  ui.runcode.onclick = once(runCode);
  ui.halt.onclick = halt;
  ui.goon.onclick = once(async () => {
    ui.goon.disabled = true;
    const takeover = !!state?.held?.takeover;
    const r = await post(api() + 'go_on', takeover ? {takeover: true} : {});
    ui.goon.disabled = false;
    if (r.ok && takeover) tell(L(['双臂已恢复 CAN 控制，未执行轨迹。', 'CAN control restored. No trajectory executed.']));
    else if (r.ok) $('told').hidden = true;
    else tell(say(r) || r.error, true);
  });
  ui.codeclear.onclick = () => { ui.code.value = ''; ui.code.focus(); };
  ui.lookclose.onclick = () => look(null);
  ui.tall.onclick = () => tall(!root.classList.contains('tall'));
  ui.lookfull.onclick = () => { $('fullimage').src = ui.lookimage.src; $('fullsheet').hidden = false; };
  ui.code.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); if (!e.repeat) runCode(); }
    if (e.key === 'Tab' && !e.shiftKey && !e.ctrlKey && !e.altKey) { e.preventDefault(); ui.code.setRangeText('    ', ui.code.selectionStart, ui.code.selectionEnd, 'end'); }
  });

  // -- the episode's buttons ----------------------------------------------------------------------------
  twice(ui.finish, ['结束并判分', 'Finish'], ['确定现在判分？', 'Score it now?'], async () => { const r = await post(api() + 'finish'); if (!r.ok) flash(r.error); });
  twice(ui.bootstop, ['取消启动', 'Cancel'], ['确定取消？', 'Really?'], () => post(api() + 'stop'));
  // the task's official description, in place of the code box: the pictures stay beside it
  function showAside(what) {  // 'write', 'read' or 'report'
    aside = what;
    ui.write.hidden = what !== 'write'; ui.read.hidden = what !== 'read'; ui.reporting.hidden = what !== 'report';
    label(ui.toread, what === 'read' ? ['回到代码', 'To the code'] : robot() ? ['机器人', 'The robot'] : ['任务说明', 'The task']);
    ui.toread.classList.toggle('on', what === 'read');
    if (what !== 'write') tall(false);
    if (what === 'read') readText();
  }
  const read = (yes) => showAside(yes ? 'read' : 'write');
  function robotText() {  // what there is to know before it is moved
    const facts = state && state.facts;
    if (!facts) return L(['连上机器人之后，这里显示它的底座、桌面和相机在哪里。', 'Once the robot is connected, this says where its bases, the table and the cameras are.']);
    return [L(['### 目标', '### The goal']), state.task.instruction,
      '- ' + L(['没有自动判分，达到目标也不会自动结束：看过画面之后点「结束」，说明完成了还是没有完成。', 'Nobody judges it, and nothing ends by itself when it is reached: look at the pictures, then press “Finish” and say whether it is done.']),
      L(['### 动之前', '### Before it moves']),
      '- ' + (real() ? L(['**这是真实的机器人。**点「运行」它就会动，旁边必须有人守着急停。', '**It is a real robot**: it moves when you press Run. Somebody must stand at its emergency stop.']) : L(['这是机器人的仿真，不会让真的手臂动。', 'It is the robot’s simulator: it moves no real arm.'])),
      '- ' + L([`最快每秒 ${Math.round(100 * state.robot.speed_m_s)} 厘米。每个新位置先用 \`dry_run=True\` 试算。`, `At most ${Math.round(100 * state.robot.speed_m_s)} cm/s. Try every new pose with \`dry_run=True\` first.`]),
      '- ' + L(['规划时只避开桌面和手臂自己，**不知道桌上的物体**：先抬高，再横着移动。', 'Motions are planned around the table and the arms, **not around the objects**: lift before you cross.']),
      ...(state.robot.read_only ? ['- ' + L(['**只读**：可以看图、可以试算，所有移动都会被拒绝（机器人端的服务启动时没有允许运动）。', '**Read-only**: looking and dry runs work, every motion is refused (its service was started without leave to move).'])] : []),
      L(['### 这台机器人', '### The robot']), ...facts[lang === 'en' ? 'en' : 'zh'].map((line) => '- ' + line),
    ].join('\n\n').replace(/\n\n- /g, '\n- ');
  }
  async function readText() {
    if (!run) return;
    const mine = name, text = robot() ? robotText() : (state && state.task && state.task.description) || await description(run.task);
    if (mine !== name) return;
    if (ui.readtext.dataset.text !== text) {
      ui.readtext.dataset.text = text;
      ui.readtext.replaceChildren(...typeset(text || L(['这个任务没有更多说明。', 'There is nothing more about this task.'])));
      ui.readtext.scrollTop = 0;
    } else if (ui.readtext.dataset.height === String(ui.readtext.clientHeight)) return;
    fit(ui.readtext, ui.readtext);
    ui.readtext.dataset.height = ui.readtext.clientHeight;
  }
  ui.toread.onclick = () => read(aside !== 'read');
  ui.report.onclick = () => { if (!DOUBLE) show('work'); ui.reporterror.textContent = ''; showAside('report'); ui.note.focus(); };
  ui.notyet.onclick = () => read(false);
  ui.done.onclick = () => report(true);
  ui.notdone.onclick = () => report(false);
  async function report(done) {  // how it went, by whoever worked the robot: that ends the session
    const note = ui.note.value.trim();
    if (!note) { ui.reporterror.textContent = L(['先写一句你看到了什么', 'write a line about what you saw first']); ui.note.focus(); return; }
    const r = await post(api() + 'finish', {done, note});
    if (r.ok) read(false); else ui.reporterror.textContent = say(r) || r.error;
  }
  ui.readok.onclick = () => { if (DOUBLE) read(false); else show('work'); ui.code.focus(); };
  ui.readhowto.onclick = () => show('howto');
  ui.readprompt.onclick = () => show('prompt');
  ui.next.onclick = () => { endOpen = true; render(); };
  ui.stay.onclick = () => { endOpen = false; render(); };
  ui.nextlayout.onclick = () => another(run.layout + 1);
  ui.again.onclick = () => another(run.layout);
  async function another(layout) {  // another episode of this task: in this column, or on its own page
    ui.starterror.textContent = '';
    const buttons = all('button', ui.endsheet);
    buttons.forEach((b) => { b.disabled = true; });
    const r = await post('/api/start', {task: run.task, seed: run.seed, layout});
    buttons.forEach((b) => { b.disabled = false; });
    if (!r.ok) ui.starterror.textContent = r.error;
    else if (DOUBLE) open(r.run.name);
    else location.href = r.url;
  }

  // -- which episode --------------------------------------------------------------------------------------
  async function choose(yes) {
    if (choosing === yes) return;
    const mine = ++chosen;
    choosing = yes;
    ui.choose.hidden = !yes;
    if (!yes) return;
    if (!form) form = startForm(ui.form, {started: ([run]) => columns.some((c) => c !== self && c.name === run.name) ? tell(L(['它已经在另一栏里。', 'It is in the other column already.'])) : open(run.name)});
    kindOf('new');
    while (mine === chosen) {
      if (!document.hidden) {
        try {
          const seen = await (await fetch('/api/runs', {signal: AbortSignal.timeout(15000)})).json();
          form.render(seen.machines, seen.robots || []);
          offer(seen.runs.filter((r) => !ENDED.includes(r.phase) && !columns.some((c) => c.name === r.name)), unheard(seen.machines));
        } catch (e) { form.offline(); }
      }
      await pause(2000);
    }
  }
  function kindOf(which) {
    ui.form.hidden = which !== 'new'; ui.running.hidden = which === 'new';
    ui.kindnew.classList.toggle('on', which === 'new'); ui.kindrunning.classList.toggle('on', which !== 'new');
  }
  ui.kindnew.onclick = () => kindOf('new');
  ui.kindrunning.onclick = () => kindOf('running');
  const offers = new Map();  // run name -> its button: kept, so that no click gets lost
  function offer(runs, lost) {  // lost: what is said of machines that may have others
    for (const r of runs) {
      let b = offers.get(r.name);
      if (!b) {
        b = make('button', 'offer');
        b.append(make('img'), make('b'), make('span', 'muted', r.robot ? r.instruction : `seed ${r.seed} · layout ${r.layout} · ${r.machine}`), make('span', 'chip'));
        b.firstChild.alt = '';
        b.onclick = () => open(r.name);
        offers.set(r.name, b);
      }
      put(b.children[1], r.robot ? form.called({name: r.robot, machine: r.machine}) : r.task);
      const [cls, text] = chipOf(r, !!r.busy), src = r.phase === 'running' ? `${r.url}api/frame/${(r.cams || ['head'])[0]}.jpg?small=1&seq=${r.robot ? Math.floor(Date.now() / 6000) + '&any=1' : r.seq}` : '';
      b.lastChild.className = 'chip ' + cls; put(b.lastChild, text);
      if (src && b.dataset.want !== src) { b.dataset.want = src; b.firstChild.src = src; }
    }
    const list = runs.map((r) => offers.get(r.name));
    if (list.length !== ui.offers.children.length || list.some((b, i) => ui.offers.children[i] !== b)) ui.offers.replaceChildren(...list);
    ui.nooffers.hidden = runs.length > 0 && !lost;
    label(ui.nooffers, lost || ['没有别的对局在进行。', 'No other episode is running.']);
    put(ui.kindrunning, L([`正在进行的 ${runs.length} 局`, `Running: ${runs.length}`]) + (lost ? ' + ?' : ''));
  }
  ui.change.onclick = ui.endchange.onclick = ui.bootchange.onclick = () => choose(true);
  ui.keep.onclick = () => choose(false);

  // -- showing ----------------------------------------------------------------------------------------------
  const verdict = () => (state && state.verdict) || (run && run.phase === 'over' ? run : null);  // the episode's own word may come a moment later
  function renderRobotEnd(phase) {
    const r = run.report, at = (zh, en) => L([zh, en]);
    ui.verdict.className = 'verdict' + (phase === 'failed' ? '' : ' told');
    ui.verdict.textContent = called() + (!run.begun ? at('：会话没有开始', ': no session was begun') : phase === 'failed' ? at('：会话中途断开了', ': the session broke off')
      : r ? (r.done ? at('：报告完成了', ': reported done') : at('：报告没有完成', ': reported not done')) : at('：会话结束了，没有写报告', ': the session has ended without a report'));
    ui.endnote.textContent = r ? r.note : '';
    // (how the arms stand is not known here: another program may move them)
    ui.endedby.textContent = [say(phase === 'failed' ? run.why : state && state.ended_by), run.left_moving ? at('它断开时还在动，看板正在让它停下。', 'It was moving when that happened; the board is stopping it.')
      : run.begun && at('这次会话不会再让手臂动了。', 'This session no longer moves the arms.')].filter(Boolean).join(L(['。', '. '])).replace(/。。/g, '。').replace(/\.\. /g, '. ');
  }
  function renderEnd(phase) {
    [ui.nextlayout, ui.again].forEach((b) => { b.hidden = robot(); });
    ui.newsession.hidden = !robot();
    ui.newsession.href = '/?' + new URLSearchParams({robot: run.robot || '', machine: run.machine});
    ui.endlog.hidden = phase !== 'failed' || !run.log;
    ui.endlog.textContent = run.log || '';
    if (robot()) return renderRobotEnd(phase);
    ui.endnote.textContent = '';
    ui.verdict.classList.remove('told');
    const v = verdict(), steps = state ? state.steps : run.steps;
    ui.verdict.classList.toggle('success', phase === 'over' && !!(v && v.success));
    ui.verdict.textContent = `${run.task} seed ${run.seed} layout ${run.layout}` + (
      phase === 'failed' ? L([state ? '：中途断开了' : '：仿真没有启动起来', state ? ': broke off' : ': the simulator did not start'])
        : phase === 'stopped' || !v ? L(['：已关闭，没有判分', ': closed without a verdict'])
          : L([v.success ? '：成功' : '：没有成功', v.success ? ': success' : ': not successful'])
            + (run.score == null ? '' : L([`，得分 ${Math.round(run.score)}`, `, score ${Math.round(run.score)}`])) + (steps == null ? '' : L([`，用了 ${steps} 步`, `, ${steps} steps`])));
    ui.endedby.textContent = say(state && state.ended_by);
  }
  function renderBand(phase) {  // what it is, all the time; and what is the matter with it
    ui.band.hidden = !robot() || ENDED.includes(phase);
    if (ui.band.hidden) return;
    const it = state && state.robot, held = state && state.held;
    const [cls, text] = run.silent ? ['lost', L(['会话没有应答，机器人可能还在动。按「停」；拿不准就按机器人旁边的急停。', 'The session does not answer. The robot may still be moving: press STOP, and if in doubt its emergency stop.'])]
      : cut() ? ['lost', L(['和看板的连接断了，机器人可能还在动；拿不准就按机器人旁边的急停。', 'No connection to the board. The robot may still be moving: if in doubt press its emergency stop.'])]
      : !it ? ['', L(['正在连接…', 'connecting…'])]
        : state.lost ? ['lost', L(['机器人的服务没有应答。已经发出的动作可能还在进行；拿不准就按急停。', 'The robot’s service does not answer. A motion already sent may still run: if in doubt press the emergency stop.'])]
          : state.busy?.takeover ? ['held', say(state.busy)]
          : held ? ['held', say(held)]
            : it.read_only ? ['held', L(['只读：可以看图，可以用 dry_run=True 试算，移动一律被拒绝。', 'Read-only: looking and dry_run=True work, every motion is refused.'])]
              : !real() ? ['', L(['这次会话不会让真的手臂动。', 'This session moves no real arm.'])]
                : ['', it.kind === 'urai' && it.can_move ? L(['双臂 · CAN 控制', 'Both arms · CAN control']) : ''];
    ui.band.className = 'band ' + (!it ? 'sim' : real() ? 'real' : 'sim') + (cls ? ' ' + cls : '');
    put(ui.bandkind, !it ? '…' : real() ? L(['真实机器人', 'REAL ROBOT']) : L(['机器人仿真', 'SIMULATOR']));
    put(ui.bandtext, text); ui.bandtext.title = text;
    ui.goon.hidden = cut() || run.silent || !held || !!state.lost || !!state.busy || !!state.moving;
    const go = DOUBLE ? '继续' : '继续 / Go on';  // (the code's messages name the English button)
    label(ui.goon, held?.takeover ? ['已松手并清场，原位接管', 'Arms clear · Take control in place']
      : real() ? [go + '：手臂旁边没有人', 'Go on: nobody is near the arms'] : [go, 'Go on']);
  }
  function renderArms() {
    const arms = (state && state.arms) || {};
    ui.arms.replaceChildren(...Object.keys(arms).map((arm) => {
      const a = arms[arm], p = make('p'), where = make('div', '', `(${a.at.map((n) => n.toFixed(3)).join(', ')})` + (a.angles ? `\npitch ${a.angles[0]} yaw ${a.angles[1]} roll ${a.angles[2]}` : ''));
      const what = a.holding ? L([`夹着 ${a.width_cm} cm 宽的东西`, `holds ${a.width_cm} cm`]) : a.closed ? L(['合着，空的', 'closed, empty']) : L([`张开 ${a.gripper.toFixed(2)}`, `open ${a.gripper.toFixed(2)}`]);
      p.append(make('b', '', arm), '  ' + what + (a.home ? L([' · 在初始位', ' · home']) : ''), where);
      return p;
    }));
  }
  function render() {
    const phase = run ? run.phase : 'none', ended = ENDED.includes(phase), working = busy();
    if (ended && (phase === 'failed' ? lastPhase !== phase : lastPhase && !ENDED.includes(lastPhase))) endOpen = true;
    lastPhase = phase;
    ui.endsheet.hidden = !(ended && endOpen);
    ui.next.hidden = !ended;
    ui.finish.hidden = ended || robot(); ui.report.hidden = ended || !robot();
    label(ui.next, robot() ? ['已结束…', 'Ended…'] : ['再开一局…', 'Next…']);
    if (ended) renderEnd(phase);
    if (ended && aside === 'report') showAside('write');
    renderBand(phase);
    ui.booting.hidden = !['queued', 'starting'].includes(phase);
    if (!ui.booting.hidden) {
      ui.bootread.hidden = robot();
      ui.boottitle.textContent = robot() ? L(['正在连接机器人…', 'Connecting to the robot…']) : phase === 'queued' ? L(['排队等着启动…', 'Waiting for its turn to start…']) : L(['正在启动仿真…', 'The simulator is starting…']);
      ui.boottime.textContent = robot() ? L([`已用 ${run.seconds} 秒，一般几秒钟。连接不会让机器人动。连上之后画面会自动出现。`, `${run.seconds} s so far, a few as a rule. Connecting does not move it. The picture comes by itself.`]) : L([`已用 ${run.seconds} 秒，一般 1~3 分钟。启动好了画面会自动出现。`, `${run.seconds} s so far, 1 to 3 minutes as a rule. The picture comes by itself.`]);
      ui.bootlog.textContent = run.log || '';
      ui.bootlog.hidden = !run.log;
    }
    const showTask = run && !robot();
    ui.episode.title = showTask ? `${run.task} · seed ${run.seed} · layout ${run.layout}` : '';
    put(ui.taskname, showTask ? run.task : '');
    put(ui.where, !showTask ? '' : DOUBLE ? `s${run.seed} l${run.layout}` : ` · seed ${run.seed} · layout ${run.layout}`);
    root.setAttribute('aria-label', [L({only: ['对局', 'episode'], left: ['左栏', 'left column'], right: ['右栏', 'right column']}[place]), ui.episode.title].filter(Boolean).join(': '));
    const v = verdict();
    root.classList.toggle('busy', working);
    const [cls, text] = !run ? ['', '…'] : cut() && !run.silent ? ['failed', L(['连接断了', 'no connection'])]
      : chipOf(robot() ? {...run, ...(state && state.robot && {moving: state.moving, held: state.held, lost: state.lost}), report: run.report || state && state.report} : {phase, success: !!(v && v.success)}, working);
    ui.phase.className = 'chip ' + cls; ui.phase.textContent = text;
    const ready = phase === 'running' && !!state && state.phase === 'ready';
    ui.runcode.disabled = ui.finish.disabled = ui.report.disabled = !ready || working;
    ui.view.classList.toggle('blank', !state);
    ui.view.classList.toggle('gone', cut());
    fitKind();
    renderCameras();
    renderArms();
    pageKnows();
    const t = (state && state.task) || {};
    put(ui.instruction, t.instruction || (!run ? '' : run.instruction || `${run.task} ${taskName(run.task)}`));
    if (run && !ended && !sessionStorage.getItem('read ' + run.name)) {  // the task first, once, when the page is opened
      sessionStorage.setItem('read ' + run.name, '1');
      if (DOUBLE) read(true); else if (view === 'work') show('task');
    }
    if (aside === 'read') readText();
    if (robot() && aside !== 'read') label(ui.toread, ['机器人', 'The robot']);
    if (robot()) ui.steps.textContent = state && state.step_s ? L([`运动 ${(state.steps * state.step_s).toFixed(1)} 秒`, `moved ${(state.steps * state.step_s).toFixed(1)} s`]) : '';
    else ui.steps.textContent = state ? L(['步数 ', 'steps ']) + state.steps + (state.step_limit ? ' / ' + state.step_limit : '') : '';
    ui.steps.classList.toggle('low', !!(state && state.step_limit && state.steps > 0.85 * state.step_limit));
    put(ui.choosetitle, L({only: ['', ''], left: ['左边操控哪一局？', 'Which episode on the left?'], right: ['右边操控哪一局？', 'Which episode on the right?']}[place]));
    ui.keep.hidden = !name;
    if (Date.now() < flashed) return;
    ui.hint.classList.remove('told');
    const left = ready && !working && state.idle_left_s < 600 ? Math.ceil(state.idle_left_s / 60) : 0;
    if (robot()) {
      put(ui.hint, ended ? L(['会话已经结束', 'the session has ended']) : !state ? L(['正在连接机器人…', 'connecting to the robot…']) : working ? say(state.busy) + '…'
        : left ? L([`再过 ${left} 分钟没有运行代码，会话就自动结束`, `the session ends by itself after ${left} more minutes without code`]) : L(['Python；变量、函数会保留到下一段', 'Python; variables and functions stay']));
      ui.hint.title = ui.hint.textContent;
      return;
    }
    ui.hint.textContent = ui.hint.title = !run ? '…' : ended ? (state ? L(['这一局已经结束', 'this episode is over']) : L(['这一局没有留下画面', 'nothing is left of this episode']))
      : !state ? L(['正在启动仿真…', 'the simulator is starting…']) : working ? say(state.busy) + '…'
        : left ? L([`再过 ${left} 分钟没有运行代码，这一局就自动结束`, `the episode ends by itself after ${left} more minutes without code`])
          : L(['Python；变量、函数会保留到下一段', 'Python; variables and functions stay']);
  }

  async function follow() {
    const mine = name;
    while (mine === name) {
      try {
        const limit = new AbortController(), timer = robot() ? setTimeout(() => limit.abort(), 8000) : 0;
        const r = await fetch(`${api()}state?rev=${rev}&wait=${document.hidden || !run ? 0 : robot() ? 2 : 8}`, {signal: limit.signal});  // a page in the background holds no connection
        if (mine !== name) return;
        if (r.status === 403) { location.reload(); return; }
        if (r.status === 404) {
          if (DOUBLE) open(null); else { show('work'); ui.hint.textContent = L(['没有这一局，请回到「全部对局」', 'no such episode: go back to all episodes']); }
          return;
        }
        const s = await r.json();
        clearTimeout(timer);
        if (mine !== name) return;
        if (!s.run) throw new Error(s.error);
        run = s.run;
        if (!run.silent) heard = Date.now();
        if (s.board) { state = s.board; rev = state.rev; } else { state = null; rev = -1; }
        render();
        refreshPictures();
        refreshCells();
        await pause(document.hidden ? 2500 : run.phase === 'running' ? 60 : ENDED.includes(run.phase) ? 4000 : 1000);
      } catch (e) {
        if (mine !== name) return;
        render();
        ui.hint.textContent = L(['连接断开，正在重连…', 'connection lost, trying again…']);
        await pause(1500);
      }
    }
  }
  setInterval(() => {  // a robot's pictures change while nothing else does, and so does how old they are
    if (!robot() || document.hidden || run.phase !== 'running') return;
    renderBand(run.phase); renderCameras(); refreshPictures();
    ui.view.classList.toggle('gone', cut());
  }, 400);

  function translate() {
    if (form) form.render();
    renderCells();
    render();
  }
  const self = {root, ui, open, read, translate, halt, stop, get name() { return name; }, get robot() { return open_() ? run.robot : ''; },
    get texts() { return !run ? null : robot() ? {name: kind(), title: state && state.robot ? [state.robot.title.zh, state.robot.title.en] : [run.robot, run.robot], help: api() + 'help', prompt: api() + 'prompt'} : {name: '', title: ['RoboDojo 仿真', 'RoboDojo'], help: '/api/help', prompt: '/api/prompt'}; },
    get title() { return !run ? '' : robot() ? (real() ? L(['真实机器人 ', 'REAL ']) : '') + called() : `${run.task} s${run.seed} l${run.layout}`; }};
  return self;
}
function compass({from, x_to: x, y_to: y}) {  // the directions of the world's x and y in a picture
  const way = (to, name, colour) => {
    const dx = to[0] - from[0], dy = to[1] - from[1], n = Math.hypot(dx, dy) || 1, u = dx / n, v = dy / n, ex = 50 + 30 * u, ey = 50 + 30 * v;
    return `<path d="M50 50L${ex} ${ey}M${ex - 8 * u - 6 * v} ${ey - 8 * v + 6 * u}L${ex} ${ey}L${ex - 8 * u + 6 * v} ${ey - 8 * v - 6 * u}" stroke="${colour}"/><text x="${50 + 41 * u}" y="${55 + 41 * v}" fill="${colour}">${name}</text>`;
  };
  return '<rect width="100" height="100" rx="10"/>' + way(x, 'x', '#ff8a80') + way(y, 'y', '#8ce99a');
}

// -- the page ---------------------------------------------------------------------------------------------
$('fullclose').onclick = () => { $('fullsheet').hidden = true; };

document.body.className = DOUBLE ? 'double' : 'single';
const columns = [];
guide((name) => { if (!DOUBLE) columns[0].read(name === 'task'); });
(DOUBLE ? ['left', 'right'] : ['only']).forEach((place) => columns.push(column(place)));
let active = columns[0];  // the column used last: Esc stops its code (but first every real robot)

// -- the robots of the page: STOP reaches them from every view, and what it did is told there
let toldTimer = null;
function tell(text, bad) {
  $('told').textContent = text;
  $('told').className = bad ? 'bad' : '';
  $('told').hidden = false;
  clearTimeout(toldTimer);
  toldTimer = setTimeout(() => { $('told').hidden = true; }, bad ? 20000 : 6000);
}
async function stopRobots(hold, those = columns) {
  const there = those.filter((c) => c.robot);
  if (!there.length) return;
  tell(L(['正在停…', 'stopping…']));
  const answers = await Promise.all(there.map((c) => c.stop(hold)));
  tell(answers.map((a) => a.text).join('\n'), answers.some((a) => !a.ok));
}
function pageKnows() {  // which robots there are, and whose texts
  const there = columns.filter((c) => c.robot), seen = new Set();
  $('stopall').hidden = !there.length;
  document.body.classList.toggle('robots', columns.some((c) => c.texts && c.texts.name));
  const list = columns.map((c) => c.texts).filter((t) => t && !seen.has(t.name) && seen.add(t.name));
  if (list.length) textsOf(list);
  if (!DOUBLE) { const b = document.querySelector('#views [data-view="task"]'), t = there.length || list[0] && list[0].name ? ['机器人', 'The robot'] : ['任务说明', 'The task']; b.dataset.zh = t[0]; b.dataset.en = t[1]; put(b, L(t)); }
}
$('stopall').dataset.zh = '停 (Esc)'; $('stopall').dataset.en = 'STOP (Esc)';
$('stopall').onclick = () => stopRobots(true);
function use(c) { active = c; columns.forEach((x) => x.root.classList.toggle('active', DOUBLE && x === c)); }
columns.forEach((c) => ['pointerdown', 'focusin'].forEach((what) => c.root.addEventListener(what, () => use(c))));
document.addEventListener('keydown', (e) => {
  if (e.key !== 'Escape' || e.repeat) return;
  stopRobots($('guide').hidden);  // the red STOP, except where it only closes the guide over a robot that stands still
  if (!$('guide').hidden) show('work'); else if (!active.robot) active.halt();
});
function moved() {  // an episode was opened: the address names what is shown
  if (DOUBLE && columns.length === 2) history.replaceState(null, '', twoUrl(...columns.map((c) => c.name)) + location.hash);
}
function title() { document.title = [DOUBLE ? columns.map((c) => c.title || '…').join(' | ') : columns[0].title, L(columns.some((c) => c.texts && c.texts.name) ? ['机器人执行看板', 'Robot board'] : ['RoboDojo 执行看板', 'RoboDojo board'])].filter(Boolean).join(' · '); }
function translate() {
  words();
  $('stopall').title = L(DOUBLE ? ['停下这个页面上的机器人，不管动作是谁发出的。它不是急停；急停在机器人旁边。', 'Stops the robots of this page, whoever started the motion. It is not the emergency stop, which is at the robot.']
    : ['停下这台机器人，不管动作是谁发出的。它不是急停；急停在机器人旁边。', 'Stops this robot, whoever started the motion. It is not the emergency stop, which is at the robot.']);
  columns.forEach((c) => c.translate()); title(); if (!$('guide').hidden) read();
}
$('lang').onclick = () => { otherLanguage(); translate(); };
setInterval(title, 2000);

show(asked());
translate();
if (DOUBLE) {
  const [left, right] = ['left', 'right'].map((side) => query.get(side));
  columns[0].open(left);
  columns[1].open(right === left ? null : right);
  use(columns[0]);
} else {
  const name = decodeURIComponent(location.pathname.split('/')[2]);
  $('top').insertBefore(columns[0].ui.bar, $('totwo'));
  $('totwo').href = twoUrl(name);
  columns[0].open(name);
}

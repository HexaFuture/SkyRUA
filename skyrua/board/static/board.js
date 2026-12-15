'use strict';
// Episodes to write code for, each in a column of its own with its pictures, its code box and what its code printed:
// one on the page /s/<run>/, two side by side on /two/?left=<run>&right=<run>.
const CAMS = ['head', 'left_wrist', 'right_wrist'];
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
const PLACES = {  // what the buttons of a column are called
  only: {badge: ['', ''], run: ['运行 (Ctrl+Enter)', 'Run (Ctrl+Enter)'], halt: ['停 (Esc)', 'Stop (Esc)'], code: 'Python code'},
  left: {badge: ['左', 'Left'], run: ['运行左边', 'Run left'], halt: ['停左边', 'Stop left'], code: 'Python code, left column'},
  right: {badge: ['右', 'Right'], run: ['运行右边', 'Run right'], halt: ['停右边', 'Stop right'], code: 'Python code, right column'},
};

function column(place) {
  const root = $('column').content.firstElementChild.cloneNode(true), ui = {};
  all('[data-ui]', root).forEach((e) => { ui[e.dataset.ui] = e; });
  const named = (e, pair) => { e.dataset.zh = pair[0]; e.dataset.en = pair[1]; };
  root.id = place;
  named(ui.badge, PLACES[place].badge); named(ui.runcode, PLACES[place].run); named(ui.halt, PLACES[place].halt);
  ui.code.setAttribute('aria-label', PLACES[place].code);
  ui.runcode.title = 'Ctrl+Enter';
  $('columns').append(root);
  const cameras = all('button', ui.cams);

  // the episode, and what is known of it
  let name = null, run = null, state = null, rev = -1, cam = 'head', shownSeq = {}, loading = {};
  let endOpen = false, lastPhase = '', reading = false, flashed = 0;
  let looking = null, lookedAt = 0;  // a picture that robot.look took, in place of the live one
  let cells = [], cellsRev = -1, sentCode = null;
  let choosing = false, chosen = 0, form = null;
  const opened = new Set(), api = () => `/s/${name}/api/`, busy = () => !!(state && state.busy);

  function open(next) {  // another episode takes this column's place (null: none yet, choose one)
    name = next;
    run = state = looking = sentCode = null;
    rev = cellsRev = -1; lookedAt = flashed = 0; cam = 'head'; lastPhase = '';
    shownSeq = {}; loading = {}; cells = []; opened.clear();
    endOpen = false;
    read(false);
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
  const others = () => CAMS.filter((c) => c !== cam);
  function load(key, img, camera, size) {
    const want = `${camera}.jpg?seq=${state.seq}${size}${busy() ? '&fast=1' : ''}`, mine = name;  // while the arms move: fewer bytes
    if (shownSeq[key] === want || loading[key]) return;
    loading[key] = true;
    const next = new Image();
    next.onload = () => { if (mine !== name) return; img.src = next.src; shownSeq[key] = want; loading[key] = false; refreshPictures(); };
    next.onerror = () => { if (mine !== name) return; loading[key] = false; setTimeout(refreshPictures, 600); };
    next.src = api() + 'frame/' + want;
  }
  function refreshPictures() {
    if (!state || state.seq === undefined) return;
    load('picture', ui.picture, cam, '');
    others().forEach((other, i) => load('thumb' + i, [ui.thumb1, ui.thumb2][i].querySelector('img'), other, '&small=1'));
  }
  function enlarge(camera) { cam = camera; shownSeq.picture = null; look(null); render(); refreshPictures(); }
  ui.thumb1.onclick = () => enlarge(others()[0]);
  ui.thumb2.onclick = () => enlarge(others()[1]);
  cameras.forEach((b) => { b.onclick = () => enlarge(b.dataset.cam); });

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
    if (!looking) return [cam, u / box.width * 640 - 0.5, v / box.height * 480 - 0.5];
    if (!looking.cam) return null;
    const scale = Math.min(box.width / looking.width, box.height / looking.height);
    const x = (u - (box.width - looking.width * scale) / 2) / scale, y = (v - (box.height - looking.height * scale) / 2) / scale;
    return x < 0 || y < 0 || x > looking.width || y > looking.height ? null : [looking.cam, looking.x0 + x / looking.zoom - 0.5, looking.y0 + y / looking.zoom - 0.5];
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
    if (at) typePixel(at); else flash(L(['这张图上取不到像素，请看单个相机的图', 'no pixel there: look at the picture of one camera']));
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
  const callButtons = CALLS.map((c) => {
    const b = make('button', 'call ' + c[0].replace(' ', '-'), c[0]);
    b.onclick = () => typeCall(c);
    ui.calls.append(b);
    return b;
  });

  // -- code ---------------------------------------------------------------------------------------------
  async function runCode() {
    const text = ui.code.value, mine = name;
    if (!text.trim()) return flash(L(['先在代码框里写代码', 'write some code first']));
    if (!state || state.phase !== 'ready' || state.busy) return flash(L(['上一段还在运行，等它结束或点「停」', 'the last cell is still running: wait, or press Stop']));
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
    const text = await (await fetch(`/api/prompt?quick=1&lang=${lang}`)).text(), li = make('li', 'quick');
    li.append(...plain(text));
    if (!cells.length) ui.cells.replaceChildren(li);
  }
  function renderCells() {
    if (!cells.length) return showQuick();
    ui.cells.replaceChildren(...[...cells].reverse().map((c) => {
      const ended = (c.error || '').startsWith('EpisodeOver');  // the episode ended under it: that is no mistake
      const li = make('li', c.running ? 'running' : c.error && !ended ? 'error' : 'ok');
      const head = make('div', 'row head');
      head.append(make('b', '', `[${c.n}]`), make('span', 'muted grow', c.running ? L(['运行中…', 'running…']) : L([`${c.steps} 步 · ${c.seconds} 秒`, `${c.steps} steps · ${c.seconds} s`])));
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
  const halt = () => { if (busy()) post(api() + 'halt'); };
  function tall(yes) {  // two columns: the output in place of the pictures
    root.classList.toggle('tall', yes);
    named(ui.tall, yes ? ['回到画面', 'Pictures'] : ['展开输出', 'More output']);
    ui.tall.textContent = L([ui.tall.dataset.zh, ui.tall.dataset.en]);
  }
  ui.runcode.onclick = runCode;
  ui.halt.onclick = halt;
  ui.codeclear.onclick = () => { ui.code.value = ''; ui.code.focus(); };
  ui.lookclose.onclick = () => look(null);
  ui.tall.onclick = () => tall(!root.classList.contains('tall'));
  ui.lookfull.onclick = () => { $('fullimage').src = ui.lookimage.src; $('fullsheet').hidden = false; };
  ui.code.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); runCode(); }
    if (e.key === 'Tab' && !e.shiftKey && !e.ctrlKey && !e.altKey) { e.preventDefault(); ui.code.setRangeText('    ', ui.code.selectionStart, ui.code.selectionEnd, 'end'); }
  });

  // -- the episode's buttons ----------------------------------------------------------------------------
  twice(ui.finish, ['结束并判分', 'Finish'], ['确定现在判分？', 'Score it now?'], async () => { const r = await post(api() + 'finish'); if (!r.ok) flash(r.error); });
  twice(ui.bootstop, ['取消启动', 'Cancel'], ['确定取消？', 'Really?'], () => post(api() + 'stop'));
  // the task's official description, in place of the code box: the pictures stay beside it
  function read(yes) {
    reading = yes;
    ui.read.hidden = !yes; ui.write.hidden = yes;
    named(ui.toread, yes ? ['回到代码', 'To the code'] : ['任务说明', 'The task']);
    put(ui.toread, L([ui.toread.dataset.zh, ui.toread.dataset.en]));
    ui.toread.classList.toggle('on', yes);
    if (yes) { tall(false); readText(); }
  }
  async function readText() {
    if (!run) return;
    const mine = name, text = (state && state.task && state.task.description) || await description(run.task);
    if (mine !== name) return;
    if (ui.readtext.dataset.text !== text) {
      ui.readtext.dataset.text = text;
      ui.readtext.replaceChildren(...typeset(text || L(['这个任务没有更多说明。', 'There is nothing more about this task.'])));
      ui.readtext.scrollTop = 0;
    } else if (ui.readtext.dataset.height === String(ui.readtext.clientHeight)) return;
    fit(ui.readtext, ui.readtext);
    ui.readtext.dataset.height = ui.readtext.clientHeight;
  }
  ui.toread.onclick = () => read(!reading);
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
    if (!form) form = startForm(ui.form, {started: (runs) => open(runs[0].name)});
    kindOf('new');
    while (mine === chosen) {
      if (!document.hidden) {
        try {
          const seen = await (await fetch('/api/runs')).json();
          form.render(seen.machines.map((m) => m.name));
          offer(seen.runs.filter((r) => !ENDED.includes(r.phase) && !columns.some((c) => c.name === r.name)));
        } catch (e) { /* asked again in a moment */ }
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
  function offer(runs) {
    for (const r of runs) {
      let b = offers.get(r.name);
      if (!b) {
        b = make('button', 'offer');
        b.append(make('img'), make('b', '', r.task), make('span', 'muted', `seed ${r.seed} · layout ${r.layout} · ${r.machine}`), make('span', 'chip'));
        b.firstChild.alt = '';
        b.onclick = () => open(r.name);
        offers.set(r.name, b);
      }
      const [cls, text] = chipOf(r, !!r.busy), src = r.phase === 'running' ? `${r.url}api/frame/head.jpg?small=1&seq=${r.seq}` : '';
      b.lastChild.className = 'chip ' + cls; put(b.lastChild, text);
      if (src && b.dataset.want !== src) { b.dataset.want = src; b.firstChild.src = src; }
    }
    const list = runs.map((r) => offers.get(r.name));
    if (list.length !== ui.offers.children.length || list.some((b, i) => ui.offers.children[i] !== b)) ui.offers.replaceChildren(...list);
    ui.nooffers.hidden = runs.length > 0;
    put(ui.kindrunning, L([`正在进行的 ${runs.length} 局`, `Running: ${runs.length}`]));
  }
  ui.change.onclick = ui.endchange.onclick = ui.bootchange.onclick = () => choose(true);
  ui.keep.onclick = () => choose(false);

  // -- showing ----------------------------------------------------------------------------------------------
  const verdict = () => (state && state.verdict) || (run && run.phase === 'over' ? run : null);  // the episode's own word may come a moment later
  function renderEnd(phase) {
    const v = verdict(), steps = state ? state.steps : run.steps;
    ui.verdict.classList.toggle('success', phase === 'over' && !!(v && v.success));
    ui.verdict.textContent = `${run.task} seed ${run.seed} layout ${run.layout}` + (
      phase === 'failed' ? L([state ? '：中途断开了' : '：仿真没有启动起来', state ? ': broke off' : ': the simulator did not start'])
        : phase === 'stopped' || !v ? L(['：已关闭，没有判分', ': closed without a verdict'])
          : L([v.success ? '：成功' : '：没有成功', v.success ? ': success' : ': not successful'])
            + (run.score == null ? '' : L([`，得分 ${Math.round(run.score)}`, `, score ${Math.round(run.score)}`])) + (steps == null ? '' : L([`，用了 ${steps} 步`, `, ${steps} steps`])));
    ui.endedby.textContent = say(state && state.ended_by);
    ui.endlog.hidden = phase !== 'failed';
    ui.endlog.textContent = run.log || '';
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
    ui.next.hidden = !(ui.finish.hidden = ended);
    if (ended) renderEnd(phase);
    ui.booting.hidden = !['queued', 'starting'].includes(phase);
    if (!ui.booting.hidden) {
      ui.boottitle.textContent = phase === 'queued' ? L(['排队等着启动…', 'Waiting for its turn to start…']) : L(['正在启动仿真…', 'The simulator is starting…']);
      ui.boottime.textContent = L([`已用 ${run.seconds} 秒，一般 1~3 分钟。启动好了画面会自动出现。`, `${run.seconds} s so far, 1 to 3 minutes as a rule. The picture comes by itself.`]);
      ui.bootlog.textContent = run.log || '';
      ui.bootlog.hidden = !run.log;
    }
    ui.episode.title = run ? `${run.task} · seed ${run.seed} · layout ${run.layout}` : '';
    put(ui.taskname, run ? run.task : '');
    put(ui.where, !run ? '' : DOUBLE ? `s${run.seed} l${run.layout}` : ` · seed ${run.seed} · layout ${run.layout}`);
    root.setAttribute('aria-label', [L({only: ['对局', 'episode'], left: ['左栏', 'left column'], right: ['右栏', 'right column']}[place]), ui.episode.title].filter(Boolean).join(': '));
    const v = verdict();
    root.classList.toggle('busy', working);
    const [cls, text] = run ? chipOf({phase, success: !!(v && v.success)}, working) : ['', '…'];
    ui.phase.className = 'chip ' + cls; ui.phase.textContent = text;
    const ready = phase === 'running' && !!state && state.phase === 'ready';
    ui.runcode.disabled = ui.finish.disabled = !ready || working;
    ui.view.classList.toggle('blank', !state);
    cameras.forEach((b) => { b.classList.toggle('on', b.dataset.cam === cam); b.setAttribute('aria-checked', b.dataset.cam === cam); });
    others().forEach((other, i) => { const b = [ui.thumb1, ui.thumb2][i]; b.querySelector('span').textContent = other; b.title = L([`把 ${other} 放到大图`, `enlarge ${other}`]); });
    renderArms();
    const t = (state && state.task) || {};
    put(ui.instruction, t.instruction || (run ? `${run.task} ${taskName(run.task)}` : ''));
    if (run && !ended && !sessionStorage.getItem('read ' + run.name)) {  // the task first, once, when the page is opened
      sessionStorage.setItem('read ' + run.name, '1');
      if (DOUBLE) read(true); else if (view === 'work') show('task');
    }
    if (reading) readText();
    ui.steps.textContent = state ? L(['步数 ', 'steps ']) + state.steps + (state.step_limit ? ' / ' + state.step_limit : '') : '';
    ui.steps.classList.toggle('low', !!(state && state.step_limit && state.steps > 0.85 * state.step_limit));
    put(ui.choosetitle, L({only: ['', ''], left: ['左边操控哪一局？', 'Which episode on the left?'], right: ['右边操控哪一局？', 'Which episode on the right?']}[place]));
    ui.keep.hidden = !name;
    if (Date.now() < flashed) return;
    ui.hint.classList.remove('told');
    const left = ready && !working && state.idle_left_s < 600 ? Math.ceil(state.idle_left_s / 60) : 0;
    ui.hint.textContent = ui.hint.title = !run ? '…' : ended ? (state ? L(['这一局已经结束', 'this episode is over']) : L(['这一局没有留下画面', 'nothing is left of this episode']))
      : !state ? L(['正在启动仿真…', 'the simulator is starting…']) : working ? say(state.busy) + '…'
        : left ? L([`再过 ${left} 分钟没有运行代码，这一局就自动结束`, `the episode ends by itself after ${left} more minutes without code`])
          : L(['Python；变量、函数会保留到下一段', 'Python; variables and functions stay']);
  }

  async function follow() {
    const mine = name;
    while (mine === name) {
      try {
        const r = await fetch(`${api()}state?rev=${rev}&wait=${document.hidden ? 0 : 8}`);  // a page in the background holds no connection
        if (mine !== name) return;
        if (r.status === 403) { location.reload(); return; }
        if (r.status === 404) {
          if (DOUBLE) open(null); else { show('work'); ui.hint.textContent = L(['没有这一局，请回到「全部对局」', 'no such episode: go back to all episodes']); }
          return;
        }
        const s = await r.json();
        if (mine !== name) return;
        if (!s.run) throw new Error(s.error);
        run = s.run;
        if (s.board) { state = s.board; rev = state.rev; } else { state = null; rev = -1; }
        render();
        refreshPictures();
        refreshCells();
        await pause(document.hidden ? 2500 : run.phase === 'running' ? 60 : ENDED.includes(run.phase) ? 4000 : 1000);
      } catch (e) {
        if (mine !== name) return;
        ui.hint.textContent = L(['连接断开，正在重连…', 'connection lost, trying again…']);
        await pause(1500);
      }
    }
  }

  function translate() {
    ui.code.placeholder = L(EXAMPLE);
    callButtons.forEach((b, i) => { b.title = L(CALLS[i][3]); });
    if (form) form.render();
    renderCells();
    render();
  }
  return {root, ui, open, read, translate, halt, get name() { return name; }, get title() { return run ? `${run.task} s${run.seed} l${run.layout}` : ''; }};
}

// -- the page ---------------------------------------------------------------------------------------------
$('fullclose').onclick = () => { $('fullsheet').hidden = true; };

document.body.className = DOUBLE ? 'double' : 'single';
const columns = [];
guide((name) => { if (!DOUBLE) columns[0].read(name === 'task'); });
(DOUBLE ? ['left', 'right'] : ['only']).forEach((place) => columns.push(column(place)));
let active = columns[0];  // the column used last: Esc stops its code
function use(c) { active = c; columns.forEach((x) => x.root.classList.toggle('active', DOUBLE && x === c)); }
columns.forEach((c) => ['pointerdown', 'focusin'].forEach((what) => c.root.addEventListener(what, () => use(c))));
document.addEventListener('keydown', (e) => { if (e.key !== 'Escape') return; if ($('guide').hidden) active.halt(); else show('work'); });
function moved() {  // an episode was opened: the address names what is shown
  if (DOUBLE && columns.length === 2) history.replaceState(null, '', twoUrl(...columns.map((c) => c.name)) + location.hash);
}
function title() { document.title = [DOUBLE ? columns.map((c) => c.title || '…').join(' | ') : columns[0].title, L(['RoboDojo 执行看板', 'RoboDojo board'])].filter(Boolean).join(' · '); }
function translate() { words(); columns.forEach((c) => c.translate()); title(); if (!$('guide').hidden) read(); }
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

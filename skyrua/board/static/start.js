'use strict';
// The form that starts an episode, or a session with a real robot: in the lobby, and in a column that has none yet.
const START_FORM = `
  <div class="groups" role="tablist"></div>
  <div class="choices" role="radiogroup"></div>
  <div class="options">
    <div class="scenes"><span class="label" data-zh="场景" data-en="Scene"></span><div class="seg scene" role="radiogroup"></div></div>
    <div><span class="label" data-zh="种子" data-en="Seed"></span><div class="seg seed" role="radiogroup"></div></div>
    <div><span class="label range"></span><div class="seg step"><button data-by="-1">−</button><input class="layout" type="text" inputmode="numeric" value="0" aria-label="layout"><button data-by="1">+</button></div></div>
    <div><span class="label" data-zh="机器" data-en="Machine"></span><div class="seg host" role="radiogroup"></div></div>
    <div class="many"><span class="label" data-zh="连开几局" data-en="Episodes"></span><div class="seg step"><button data-by="-1">−</button><input class="count" type="text" inputmode="numeric" value="1" aria-label="how many"><button data-by="1">+</button></div></div>
  </div>
  <div class="aim" hidden>
    <label class="label" data-zh="目标：要它做什么" data-en="The goal: what it is to do"></label>
    <textarea class="goaltext" rows="3" maxlength="2000"></textarea>
    <p class="muted note1" data-zh="开始不会让机器人动，之后运行的代码才会。" data-en="Starting does not move the robot; the code that you run does."></p>
  </div>
  <div class="gorow"><button class="act go"></button><button class="pair many" data-zh="开两局，左右双栏" data-en="Start two, side by side"></button></div>
  <p class="bad told" role="status"></p>`;
// RoboDojo's capability dimensions (/api/tasks names them), in Chinese
const GROUPS = {Generalization: '泛化', Memory: '记忆', Precision: '精度', 'Long-Horizon': '长程', Open: '开放', Other: '其他'};
const isRandom = (task) => task.endsWith('_random');
const plainOf = (task) => task.replace(/_random$/, '');
const twoUrl = (left, right) => '/two/' + (left || right ? '?' + new URLSearchParams({...(left && {left}), ...(right && {right})}) : '');

const keyOf = (r) => `${r.machine}/${r.name}`;  // two machines may each have an 'fr3'
const robotTitle = (r) => r.title || say(r.kind_title);
function robotState(r) {  // [class, text]: how a robot stands, in a word or two
  if (r.run) return ['busy', L(['正在被使用', 'in use'])];
  if (r.reachable === null) return ['', L(['正在询问…', 'asking…'])];
  if (!r.reachable) return ['failed', L(['连不上', 'not reached'])];
  if (r.moving) return ['busy', L(['别的程序在用', 'used by another program'])];
  if (r.trouble) return ['held', L(['要先由人恢复', 'needs a person first'])];
  return r.read_only ? ['held', L(['只读', 'read-only'])] : ['ready', L(['空闲', 'free'])];
}

// what is said of the machines that have not answered for a while, in both languages (null: all of them answer)
function unheard(machines) {
  const names = machines.filter((m) => m.error).map((m) => m.name).join(', ');
  return !names ? null : [`${names} 没有应答，那里有什么在进行，这里不知道。`, `${names} does not answer: what runs there is not known here.`];
}

// many: whether several can be started at once; first: the task, or {robot: name, machine: name}, chosen at the beginning; started:
// told of the new runs (or of the session that has the robot); picked: told of the task, or of the robot (null: none is there),
// whenever another one is chosen
function startForm(root, {many = false, first = null, started, picked = () => {}}) {
  root.innerHTML = START_FORM;
  root.classList.add('start');
  root.classList.toggle('single-start', !many);
  const ui = (name) => root.querySelector('.' + name);
  let tasks = {}, groups = [], group = null, task = null, seed = '0', machine = 'auto', machines = [], busy = false;
  let robots = [], robot = null, sure = null;  // the real robots; the one chosen (then no task is); asked once more
  let several = false;  // machines, two of which may have a robot of the same name
  const called = (r) => several ? `${r.name} (${r.machine})` : r.name;
  const ROBOTS = {name: 'robots', tasks: []}, there = () => robots.find((r) => keyOf(r) === robot);

  const layouts = () => (task && tasks[task].layouts[seed]) || 1;
  const number = (name, low, high) => Math.max(low, Math.min(high, Math.round(+ui(name).value) || 0));
  function tidy() { ui('layout').value = number('layout', 0, layouts() - 1); ui('count').value = number('count', 1, 16); }
  all('[data-by]', root).forEach((b) => { b.onclick = () => { const box = b.parentElement.querySelector('input'); box.value = +box.value + +b.dataset.by; tidy(); render(); }; });
  ui('layout').onchange = ui('count').onchange = () => { tidy(); render(); };

  function choose(name) {
    task = name; robot = null; calm();
    if (!(seed in tasks[name].layouts)) seed = Object.keys(tasks[name].layouts)[0];
    if (!group || !group.tasks.includes(name)) open(groups.find((g) => g.tasks.includes(name)));
    tidy(); render();
    picked(task, tasks[task]);
  }
  function chooseRobot(key) {
    robot = key; calm();
    if (group !== ROBOTS) open(ROBOTS);
    render();
    picked(null, there());
  }
  function begin() {  // what is chosen at first: what the address names (that very robot or none, never another one), else the first there is
    const named = first && first.robot, fit = robots.filter((r) => r.name === named && (!first.machine || r.machine === first.machine));
    const r = named ? fit.length === 1 && fit[0] : !groups.length && robots[0];
    if (r) return chooseRobot(keyOf(r));
    if (groups.length && !(named && robots.length)) return choose(typeof first === 'string' && first in tasks ? first : groups[0].tasks[0]);
    open(ROBOTS);
    picked(null, null);
  }
  function openRobots() { open(ROBOTS); if (!robot) chooseRobot(keyOf(robots[0])); }
  function open(g) {  // the tasks of a dimension, a _random one behind the button of its plain one; what is chosen stays chosen
    group = g;
    ui('choices').replaceChildren(...(g === ROBOTS ? robots.map(robotButton) : g.tasks.filter((t) => !isRandom(t) || !(plainOf(t) in tasks)).map(button)));
    ui('choices').scrollTop = 0;
    render();
  }
  function button(name) {
    const b = make('button'), title = make('b');
    b.dataset.task = name; b.setAttribute('role', 'radio');
    name.split(/(?<=_)/).forEach((part) => title.append(part, make('wbr')));  // a long name breaks behind an underscore
    b.append(title, make('small'));
    b.onclick = () => choose(task && isRandom(task) && name + '_random' in tasks ? name + '_random' : name);  // the scene stays as it was
    return b;
  }
  function robotButton(r) {
    const b = make('button', 'robot');
    b.dataset.robot = keyOf(r); b.setAttribute('role', 'radio');
    b.append(make('b'), make('span', 'chip'), make('small'));
    b.onclick = () => chooseRobot(keyOf(r));
    return b;
  }
  function tabs() {  // RoboDojo's dimensions, and the real robots apart from them
    ui('groups').replaceChildren(...groups.map((g) => {
      const b = make('button');
      b.dataset.group = g.name; b.setAttribute('role', 'tab');
      b.append(make('b', '', g.name), make('small'));
      b.onclick = () => { open(g); if (!task) choose(g.tasks[0]); };
      return b;
    }));
    if (!robots.length) return;
    const b = make('button', 'robots');
    b.dataset.group = ROBOTS.name; b.setAttribute('role', 'tab');
    b.append(make('b'), make('small'));
    b.onclick = openRobots;
    ui('groups').append(b);
  }
  async function load() {
    const [r, now] = await Promise.all(['/api/tasks', '/api/runs'].map(async (at) => (await fetch(at)).json()));
    tasks = r.tasks; groups = r.groups; robots = now.robots || [];
    setMachines(now.machines);
    tabs();
    begin();
    render();
  }
  function setMachines(list) { several = list.length > 1; machines = list.filter((m) => m.robodojo !== false).map((m) => m.name); }
  const away = (r, zh, en) => ({...r, reachable: false, run: null, error: {zh, en}});
  function knows(list) {  // the robots as they stand now; the one chosen stays, also when it is no longer there
    const r = there();
    if (r && !list.some((x) => keyOf(x) === robot)) list = [...list, away(r, '看板不再列出它', 'the board lists it no longer')];
    const same = list.length === robots.length && list.every((x, i) => keyOf(x) === keyOf(robots[i]));
    robots = list;
    if (same) return;
    tabs();
    if (group === ROBOTS) open(ROBOTS);
    if (group === ROBOTS && !robot) begin();
  }
  function offline() { knows(robots.map((r) => away(r, '和看板的连接断了', 'no connection to the board'))); render(); }  // nothing is known of them now
  function calm() { clearTimeout(sure); sure = null; }
  async function startRobot() {
    const r = there(), instruction = ui('goaltext').value.trim();
    if (busy || !r) return;
    if (r.run) return started([{name: r.run, url: r.url}]);
    if (!instruction) { ui('told').textContent = L(['先写下目标', 'write the goal first']); ui('goaltext').focus(); return; }
    if (!r.simulated && !sure) { sure = setTimeout(() => { calm(); render(); }, 8000); return render(); }  // a real one: once more
    calm(); busy = true;
    ui('told').textContent = '';
    render();
    const a = await post('/api/start', {robot: r.name, instruction, machine: r.machine});
    busy = false;
    if (a.ok) started([a.run]);
    else ui('told').textContent = say(a) || a.error;
    render();
  }
  function choices(box, values, chosen, label, pick) {  // a row of buttons, one of them pressed
    if (box.dataset.values !== values.join()) {
      box.dataset.values = values.join();
      box.replaceChildren(...values.map((v) => { const b = make('button'); b.dataset.v = v; b.setAttribute('role', 'radio'); b.onclick = () => pick(v); return b; }));
    }
    for (const b of box.children) { b.classList.toggle('on', b.dataset.v === chosen); b.setAttribute('aria-checked', b.dataset.v === chosen); put(b, label(b.dataset.v)); }
  }
  async function start(count, then) {
    if (busy || !task) return;
    busy = true;
    ui('told').textContent = '';
    tidy(); render();
    const r = await post('/api/start', {task, seed: +seed, layout: +ui('layout').value, count, machine});
    busy = false;
    if (!r.ok) ui('told').textContent = r.error;
    else {
      ui('told').textContent = r.note ? L([`开了 ${r.runs.length} 局，其余没有空位`, r.note]) : '';
      ui('layout').value = Math.min(+ui('layout').value + r.runs.length, layouts() - 1);
      then(r.runs);
    }
    render();
  }
  ui('go').onclick = once(() => robot ? startRobot() : start(many ? +ui('count').value : 1, started));
  ui('pair').onclick = once(() => start(2, (runs) => { location.href = twoUrl(...runs.map((r) => r.name)); }));

  function renderRobot() {
    const r = there();
    ui('go').className = 'act go' + (sure ? ' sure' : '');
    if (!r) { put(ui('go'), robots.length ? L(['先选一台机器人', 'Choose a robot first']) : L(['现在没有机器人', 'No robot is there now'])); ui('go').disabled = true; return; }
    const [, state] = robotState(r), free = !r.run;
    put(ui('go'), busy ? L(['正在连接…', 'connecting…']) : !free ? L(['进入正在进行的会话', 'Open the running session'])
      : !r.reachable ? `${called(r)}: ${state}` : r.simulated ? L([`开始：${called(r)}，仿真`, `Start: ${called(r)}, simulator`])
        : sure ? L([`${called(r)} 的急停旁边有人吗？有人，开始`, `Is somebody at the emergency stop of ${called(r)}? Yes, start`])
          : L([`在真实机器人上开始：${called(r)}`, `Start on the REAL robot: ${called(r)}`]));
    ui('go').disabled = busy || (free && !r.reachable);
    ui('goaltext').placeholder = L(['例如：把红色方块放进碗里', 'for example: put the red block into the bowl']);
    ui('goaltext').disabled = !free;
  }
  function render() {
    const robotic = group === ROBOTS;
    root.classList.toggle('for-robot', robotic);
    ui('aim').hidden = !robot; ui('options').hidden = ui('pair').hidden = robotic;
    for (const b of ui('choices').children) {
      const r = robots.find((x) => keyOf(x) === b.dataset.robot);
      if (!r) continue;
      const [cls, text] = robotState(r), kind = r.reachable ? (r.simulated ? L(['仿真', 'simulator']) : L(['真实机器人', 'REAL'])) + ' · ' : '';
      b.classList.toggle('on', keyOf(r) === robot); b.setAttribute('aria-checked', keyOf(r) === robot);
      put(b.firstChild, called(r)); b.children[1].className = 'chip ' + cls; put(b.children[1], kind + text);
      put(b.lastChild, robotTitle(r) + (r.title ? ` · ${say(r.kind_title)}` : ''));
    }
    for (const b of ui('groups').children) {
      if (b.dataset.group === ROBOTS.name) {
        b.classList.toggle('on', group === ROBOTS); b.setAttribute('aria-selected', group === ROBOTS);
        put(b.firstChild, robots.some((x) => x.reachable && !x.simulated) ? L(['机器人', 'Robots']) : L(['仿真', 'Simulators'])); put(b.lastChild, L([`${robots.length} 台`, robots.length === 1 ? '1 robot' : `${robots.length} robots`]));
        continue;
      }
      const g = groups.find((x) => x.name === b.dataset.group), n = g.tasks.filter((t) => !isRandom(t)).length;
      b.classList.toggle('on', g === group); b.setAttribute('aria-selected', g === group);
      put(b.lastChild, L([`${GROUPS[g.name] || ''} ${n}`.trim(), `${n} tasks`]));
    }
    if (robotic) return renderRobot();
    ui('go').className = 'act go';
    for (const b of ui('choices').children) {
      if (!b.dataset.task) continue;
      const on = !!task && plainOf(b.dataset.task) === plainOf(task);
      b.classList.toggle('on', on); b.setAttribute('aria-checked', on);
      put(b.lastChild, taskName(b.dataset.task));
    }
    if (task) {
      const base = plainOf(task), random = base + '_random';
      ui('scenes').hidden = !(base in tasks && random in tasks);
      choices(ui('scene'), ['', '_random'], isRandom(task) ? '_random' : '', (v) => v ? L(['随机', 'random']) : L(['标准', 'plain']), (v) => choose(base + v));
      choices(ui('seed'), Object.keys(tasks[task].layouts), seed, (v) => v, (v) => { seed = v; tidy(); render(); });
      put(ui('range'), L([`布局 0~${layouts() - 1}`, `Layout 0..${layouts() - 1}`]));
    }
    const names = ['auto', ...machines], count = +ui('count').value || 1;
    if (!names.includes(machine)) machine = 'auto';
    choices(ui('host'), names, machine, (v) => v === 'auto' ? L(['自动', 'any']) : v, (v) => { machine = v; render(); });
    put(ui('go'), busy ? L(['正在开…', 'starting…']) : L(['开始', 'Start']) + (many && count > 1 ? L([` ${count} 局`, ` ${count}`]) : '') + (task ? L(['：', ': ']) + task : ''));
    ui('go').disabled = ui('pair').disabled = busy || !task;
  }
  words(root);
  render();
  return {loaded: load(), render: (list, now) => { if (list) setMachines(list); if (now) knows(now); render(); }, offline, called,
    get robot() { return there(); }, get robots() { return robots; }, get groups() { return groups; }};
}

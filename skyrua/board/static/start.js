'use strict';
// The form that starts an episode: in the lobby, and in a column that has none yet.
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
  <div class="gorow"><button class="act go"></button><button class="pair many" data-zh="开两局，左右双栏" data-en="Start two, side by side"></button></div>
  <p class="bad told" role="status"></p>`;
// RoboDojo's capability dimensions (/api/tasks names them), in Chinese
const GROUPS = {Generalization: '泛化', Memory: '记忆', Precision: '精度', 'Long-Horizon': '长程', Open: '开放', Other: '其他'};
const isRandom = (task) => task.endsWith('_random');
const plainOf = (task) => task.replace(/_random$/, '');
const twoUrl = (left, right) => '/two/' + (left || right ? '?' + new URLSearchParams({...(left && {left}), ...(right && {right})}) : '');

// many: whether several can be started at once; first: the task chosen at the beginning; started: told of the new runs;
// picked: told of the task, whenever another one is chosen
function startForm(root, {many = false, first = null, started, picked = () => {}}) {
  root.innerHTML = START_FORM;
  root.classList.add('start');
  root.classList.toggle('single-start', !many);
  const ui = (name) => root.querySelector('.' + name);
  let tasks = {}, groups = [], group = null, task = null, seed = '0', machine = 'auto', machines = [], busy = false;

  const layouts = () => (task && tasks[task].layouts[seed]) || 1;
  const number = (name, low, high) => Math.max(low, Math.min(high, Math.round(+ui(name).value) || 0));
  function tidy() { ui('layout').value = number('layout', 0, layouts() - 1); ui('count').value = number('count', 1, 16); }
  all('[data-by]', root).forEach((b) => { b.onclick = () => { const box = b.parentElement.querySelector('input'); box.value = +box.value + +b.dataset.by; tidy(); render(); }; });
  ui('layout').onchange = ui('count').onchange = () => { tidy(); render(); };

  function choose(name) {
    task = name;
    if (!(seed in tasks[name].layouts)) seed = Object.keys(tasks[name].layouts)[0];
    if (!group || !group.tasks.includes(name)) open(groups.find((g) => g.tasks.includes(name)));
    tidy(); render();
    picked(task, tasks[task]);
  }
  function open(g) {  // the tasks of a dimension, a _random one behind the button of its plain one; what is chosen stays chosen
    group = g;
    ui('choices').replaceChildren(...g.tasks.filter((t) => !isRandom(t) || !(plainOf(t) in tasks)).map(button));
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
  async function load() {
    const r = await (await fetch('/api/tasks')).json();
    tasks = r.tasks; groups = r.groups;
    ui('groups').replaceChildren(...groups.map((g) => {
      const b = make('button');
      b.dataset.group = g.name; b.setAttribute('role', 'tab');
      b.append(make('b', '', g.name), make('small'));
      b.onclick = () => open(g);
      return b;
    }));
    choose(first in tasks ? first : groups[0].tasks[0]);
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
  ui('go').onclick = () => start(many ? +ui('count').value : 1, started);
  ui('pair').onclick = () => start(2, (runs) => { location.href = twoUrl(...runs.map((r) => r.name)); });

  function render() {
    for (const b of ui('groups').children) {
      const g = groups.find((x) => x.name === b.dataset.group), n = g.tasks.filter((t) => !isRandom(t)).length;
      b.classList.toggle('on', g === group); b.setAttribute('aria-selected', g === group);
      put(b.lastChild, L([`${GROUPS[g.name] || ''} ${n}`.trim(), `${n} tasks`]));
    }
    for (const b of ui('choices').children) {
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
  return {loaded: load(), render: (names) => { if (names) machines = names; render(); }};
}

'use strict';
// The lobby: what each task asks, starting episodes, and every episode on every machine.
let seen = {machines: [], runs: []};
let picked = null;  // [task, what is known of it]: its description is shown
const shown = new Map();  // run name -> its card or row: kept and changed in place, so that no click gets lost
const mine = new Set(JSON.parse(sessionStorage.getItem('board_mine') || '[]'));  // started from this page: they come first
const form = startForm($('start'), {many: true, first: query.get('task'), started: (runs) => {
  for (const run of runs) { mine.add(run.name); if (!seen.runs.some((x) => x.name === run.name)) seen.runs.unshift(run); }
  sessionStorage.setItem('board_mine', JSON.stringify([...mine].slice(-60)));
  side('runs');
  render();
  $('runs').scrollTop = 0;
}, picked: (task, about) => { const first = !picked; picked = [task, about]; if (!first) side('task'); showTask(); }});

// -- showing -------------------------------------------------------------------------------------------
const place = (run) => `seed ${run.seed} · layout ${run.layout} · ${run.machine}` + (run.gpu === null || run.gpu === undefined ? '' : ` GPU ${run.gpu}`);
const minutes = (s) => s >= 5400 ? L([`${(s / 3600).toFixed(1)} 小时`, `${(s / 3600).toFixed(1)} h`]) : s >= 100 ? L([`${Math.round(s / 60)} 分钟`, `${Math.round(s / 60)} min`]) : L([`${Math.round(s)} 秒`, `${Math.round(s)} s`]);
function element(html) { const t = document.createElement('template'); t.innerHTML = html.trim(); return t.content.firstChild; }

function side(name) {  // what the right side shows: the task chosen, or the episodes (a wide window has room for both)
  $('side').dataset.side = name;
  all('#sides button').forEach((b) => { b.classList.toggle('on', b.dataset.side === name); b.setAttribute('aria-selected', b.dataset.side === name); });
  if (name === 'task') fit($('task'), $('tasktext'));
}
async function showTask() {
  if (!picked) return;
  const [task, about] = picked;
  put($('taskname'), task);
  put($('taskline'), taskName(task));
  put($('tasksteps'), L([`步数上限 ${about.steps}`, `${about.steps} steps at most`]));
  const text = await description(task);
  if (picked[0] !== task) return;
  const parts = typeset(text || L(['开局后在「任务说明」里看。', 'Shown under “The task” once the episode runs.']));
  if (/<\w+>/.test(text)) parts.push(make('p', 'muted', L(['尖括号里的内容由每个布局决定，开局后显示。', 'What stands in angle brackets depends on the layout; it is shown once the episode runs.'])));
  $('tasktext').replaceChildren(...parts);
  $('task').scrollTop = 0;
  fit($('task'), $('tasktext'));
}

function card(run) {
  let e = shown.get(run.name);
  if (!e || !e.classList.contains('run')) {
    e = element(`<article class="run"><a class="look"><img alt="" draggable="false"><span class="wait"></span></a>
      <div class="about"><div class="row"><b></b><span class="chip"></span></div>
      <div class="what"></div><div class="where muted"></div><div class="now"></div></div>
      <div class="do"><a class="button act enter"></a><button class="stop1"></button></div></article>`);
    e.querySelector('.look').href = e.querySelector('.enter').href = run.url;
    twice(e.querySelector('.stop1'), ['关闭', 'Close'], ['确定？不判分', 'Sure? Not judged'], async () => { await post(run.url + 'api/stop'); refresh(); });
    shown.set(run.name, e);
  }
  const busy = !!run.busy, [cls, text] = chipOf(run, busy);
  e.classList.toggle('mine', mine.has(run.name));
  put(e.querySelector('b'), run.task);
  put(e.querySelector('.what'), taskName(run.task));
  put(e.querySelector('.where'), place(run));
  const chip = e.querySelector('.chip');
  chip.className = 'chip ' + cls; put(chip, text);
  const up = ['running', 'over'].includes(run.phase);
  let now = '';
  if (run.phase === 'running') now = L([`步数 ${run.steps ?? 0} / ${run.step_limit}`, `steps ${run.steps ?? 0} / ${run.step_limit}`])
    + (run.idle_s > 120 ? L([` · 空闲 ${minutes(run.idle_s)}`, ` · idle for ${minutes(run.idle_s)}`]) : '');
  else if (run.phase === 'over') now = L([`得分 ${Math.round(run.score || 0)} · ${run.steps} 步`, `score ${Math.round(run.score || 0)} · ${run.steps} steps`]);
  else if (run.phase === 'queued') now = L([`已等 ${minutes(run.seconds)}：等前面的启动完，或等显卡有空位`, `${minutes(run.seconds)} so far: for others to come up, or for room on a GPU`]);
  else if (run.phase === 'starting') now = L([`已等 ${minutes(run.seconds)}（一般 1~3 分钟）`, `${minutes(run.seconds)} so far (1 to 3 minutes as a rule)`]);
  put(e.querySelector('.now'), now);
  put(e.querySelector('.wait'), up ? '' : text + '…');
  const img = e.querySelector('img'), src = up ? `${run.url}api/frame/head.jpg?small=1&seq=${run.seq ?? run.phase}` : '';
  if (src && img.dataset.want !== src) { img.dataset.want = src; const next = new Image(); next.onload = () => { img.src = next.src; }; next.src = src; }
  put(e.querySelector('.enter'), L(['进入', 'Open']));
  e.querySelector('.stop1').disabled = run.phase === 'stopping';
  return e;
}
function row(run) {
  let e = shown.get(run.name);
  if (!e || e.tagName !== 'TR') {
    e = element(`<table><tr><td><a></a> <span class="what muted"></span></td><td class="where"></td><td><span class="chip"></span></td><td class="num"></td><td class="when muted"></td></tr></table>`).querySelector('tr');
    e.querySelector('a').href = run.url;
    shown.set(run.name, e);
  }
  const [cls, text] = chipOf(run, false), cells = e.children;
  put(e.querySelector('a'), run.task); put(e.querySelector('.what'), taskName(run.task)); put(cells[1], `seed ${run.seed} · layout ${run.layout}`);
  const chip = e.querySelector('.chip');
  chip.className = 'chip ' + cls; put(chip, text);
  put(cells[3], run.phase === 'over' ? L([`${Math.round(run.score || 0)} 分 · ${run.steps} 步`, `score ${Math.round(run.score || 0)} · ${run.steps} steps`]) : '');
  put(cells[4], new Date(1000 * run.created).toLocaleString(lang === 'en' ? 'en-GB' : 'zh-CN', {month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit'}));
  e.title = run.machine;
  return e;
}
function fill(box, list) {  // the elements in this order, touching only what changed
  list.forEach((e, i) => { if (box.children[i] !== e) box.insertBefore(e, box.children[i] || null); });
  while (box.children.length > list.length) box.lastChild.remove();
}
function render() {
  form.render(seen.machines.map((m) => m.name));
  const room = seen.machines.reduce((n, m) => n + m.slots, 0);
  const chips = $('machines');
  while (chips.children.length > seen.machines.length) chips.lastChild.remove();
  while (chips.children.length < seen.machines.length) {
    const b = make('button');
    b.onclick = () => { $('gpusheet').hidden = false; render(); };
    chips.append(b);
  }
  seen.machines.forEach((m, i) => {
    chips.children[i].className = 'machine' + (m.error ? ' lost' : m.slots ? '' : ' full');
    chips.children[i].title = m.error || m.why || '';
    put(chips.children[i], m.name + (m.error ? L(['：连不上', ': not reached']) : L([`：空 ${m.slots}`, `: room for ${m.slots}`])));
  });
  if (!$('gpusheet').hidden) showGpus();
  const ended = ['over', 'stopped', 'failed'], first = (list) => [...list.filter((r) => mine.has(r.name)), ...list.filter((r) => !mine.has(r.name))];
  const live = first(seen.runs.filter((r) => !ended.includes(r.phase))), old = first(seen.runs.filter((r) => ended.includes(r.phase)));
  fill($('live'), live.map(card));
  fill($('ended').tBodies[0], old.map(row));
  $('nolive').hidden = live.length > 0;
  $('two').href = twoUrl(...live.slice(0, 2).reverse().map((r) => r.name));  // the two started last; each column can change to another
  put(all('#sides button')[1], L([`正在进行 ${live.length} 局`, `Running: ${live.length}`]));
  put($('livecount'), L([`还能开 ${room} 局`, `room for ${room}`]));
  const here = new Set(seen.runs.map((r) => r.name));
  for (const name of [...shown.keys()]) if (!here.has(name)) shown.delete(name);
}
function showGpus() {  // who is on the GPUs: what is looked at before an episode starts
  const head = L([['显卡', '空闲显存', '本看板', '其他仿真', '其他程序', '还能开'], ['GPU', 'free memory', 'this board', 'other simulators', 'other programs', 'room for']]);
  const line = (tag, texts) => { const tr = make('tr'); tr.append(...texts.map((t) => make(tag, '', t))); return tr; };
  $('gpus').replaceChildren(...seen.machines.map((m) => {
    const box = make('div'), table = make('table');
    table.append(line('th', head), ...(m.gpus || []).map((g) => line('td', [g.gpu, `${(g.free / 1024).toFixed(1)} / ${(g.total / 1024).toFixed(0)} GB`, g.mine, g.evals, g.programs, g.slots])));
    box.append(make('b', '', m.name + (m.error ? L(['：连不上', ': not reached']) : L([`：在跑 ${m.active} / 最多 ${m.max}，负载 ${m.load} / ${m.cpus} 核`, `: ${m.active} running of ${m.max} at most, load ${m.load} on ${m.cpus} CPUs`]))), table);
    return box;
  }));
  const m = seen.machines.find((x) => x.per_gpu) || {per_gpu: 1, needs: 10000};
  put($('gpurule'), L([`每一局启动前都重新看一遍进程和显存：一张卡上连别人的在内最多 ${m.per_gpu} 局仿真；留出别人最近 10 分钟的最高占用后，还剩 ${(m.needs / 1000).toFixed(0)} GB 以上才开，否则排队，15 分钟还没有空位就不开了。`,
    `Processes and memory are looked at again before every start: ${m.per_gpu} simulators at most on one GPU, others' included, and only where ${(m.needs / 1000).toFixed(0)} GB are left beside the most that others took in the last 10 minutes. Otherwise it waits, for 15 minutes at most.`]));
}
async function refresh() {
  const r = await fetch('/api/runs');
  if (r.status === 403) { location.reload(); return; }
  seen = await r.json();
  render();
}
all('#sides button').forEach((b) => { b.onclick = () => side(b.dataset.side); });
$('lang').onclick = () => { otherLanguage(); words(); render(); showTask(); if (!$('guide').hidden) read(); };
$('gpuok').onclick = () => { $('gpusheet').hidden = true; };
addEventListener('resize', () => fit($('task'), $('tasktext')));
(async () => {
  guide(() => {});
  words();
  side('task');
  show(asked());
  await form.loaded;
  for (;;) {
    try { if (!document.hidden) await refresh(); } catch (e) { put($('livecount'), L(['连接断开，正在重连…', 'connection lost, trying again…'])); await pause(2000); }
    await pause(2000);
  }
})();

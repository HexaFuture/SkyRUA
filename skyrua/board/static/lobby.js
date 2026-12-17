'use strict';
// The lobby: what each task asks, starting episodes, and every episode on every machine.
let seen = {machines: [], runs: []};
let picked = null;  // [task, what is known of it], or [null, a real robot (null: none is there)]: its description is shown
const shown = new Map();  // run name -> its card or row: kept and changed in place, so that no click gets lost
const mine = new Set(JSON.parse(sessionStorage.getItem('board_mine') || '[]'));  // started from this page: they come first
const form = startForm($('start'), {many: true, first: query.get('robot') ? {robot: query.get('robot'), machine: query.get('machine')} : query.get('task'), started: (runs) => {
  if (runs[0].robot || !runs[0].phase) { location.href = runs[0].url; return; }  // a robot's session is there in a few seconds
  for (const run of runs) { mine.add(run.name); if (!seen.runs.some((x) => x.name === run.name)) seen.runs.unshift(run); }
  sessionStorage.setItem('board_mine', JSON.stringify([...mine].slice(-60)));
  side('runs');
  render();
  $('runs').scrollTop = 0;
}, picked: (task, about) => { const first = !picked; picked = [task, about]; if (!first) side('task'); steps(!task); showTask(); }});

// -- showing -------------------------------------------------------------------------------------------
const place = (run) => run.robot ? run.machine : `seed ${run.seed} · layout ${run.layout} · ${run.machine}` + (run.gpu === null || run.gpu === undefined ? '' : ` GPU ${run.gpu}`);
const minutes = (s) => s >= 5400 ? L([`${(s / 3600).toFixed(1)} 小时`, `${(s / 3600).toFixed(1)} h`]) : s >= 100 ? L([`${Math.round(s / 60)} 分钟`, `${Math.round(s / 60)} min`]) : L([`${Math.round(s)} 秒`, `${Math.round(s)} s`]);
function element(html) { const t = document.createElement('template'); t.innerHTML = html.trim(); return t.content.firstChild; }

function side(name) {  // what the right side shows: the task chosen, or the episodes (a wide window has room for both)
  $('side').dataset.side = name;
  all('#sides button').forEach((b) => { b.classList.toggle('on', b.dataset.side === name); b.setAttribute('aria-selected', b.dataset.side === name); });
  if (name === 'task') fit($('task'), $('tasktext'));
}
function steps(robot) {  // the four steps at the top, for a task or for a real robot
  const texts = robot ? [['选机器人，写下目标', 'Choose a robot, write the goal'], ['点「开始」，几秒钟', 'Start, a few seconds'], ['看图写代码，每一步先试算', 'Look, write code, try each step first']]
    : [['选任务，读右边的「任务说明」', 'Choose a task, read it on the right'], ['点「开始」，等 1~3 分钟', 'Start, wait 1 to 3 minutes'], ['点「进入」，看图写代码', 'Open, look, write code']];
  texts.forEach((t, i) => { const li = $('steps').children[i + 1]; li.dataset.zh = t[0]; li.dataset.en = t[1]; put(li, L(t)); });
  const b = document.querySelector('#sides [data-side="task"]'), t = robot ? ['机器人', 'The robot'] : ['任务说明', 'The task'];
  b.dataset.zh = t[0]; b.dataset.en = t[1]; put(b, L(t));
}
function robotText(r) {
  const at = (zh, en) => L([zh, en]);
  return [at('### 怎么操控', '### How it is worked'),
    '- ' + at('和仿真一样写 Python：看图、换算坐标、移动手臂。点「开始」连上它，再写代码。', 'By writing Python, as in the simulator: look at the pictures, turn pixels into points, move the arms. Press Start to connect to it.'),
    '- ' + at('一台机器人同时只有一个会话。没有自动判分，做完由操作的人说明完成了没有。', 'One session at a time. Nobody judges the result: whoever worked it says at the end whether it is done.'),
    at('### 安全', '### Safety'),
    ...(r.simulated ? ['- ' + at('这是机器人的仿真，不会让真的手臂动。', 'This one is a simulator of the robot: it moves no real arm.')] : [
      '- ' + at('**用它的时候，急停旁边要一直有人。**页面上的「停」不是急停。', '**Somebody stands at its emergency stop the whole time.** The page’s STOP is not one.'),
      '- ' + at('不要把手伸进手臂的活动范围，会话开着的时候更不要；别的程序也可能让它动。', 'Nobody reaches into the arms’ space, least of all while a session is open; another program may move them too.'),
      '- ' + at('关掉网页不会让它停下：先按「停」。', 'Closing the page does not stop it: press STOP first.')]),
    '- ' + at(`最快每秒 ${Math.round(100 * r.speed_m_s)} 厘米。规划只避开桌面和手臂自己，不知道桌上的物体。`, `At most ${Math.round(100 * r.speed_m_s)} cm/s. Motions are planned around the table and the arms, not around the objects.`),
  ].join('\n\n').replace(/\n\n- /g, '\n- ');
}
function showRobot(r) {
  if (!r) {  // the address may name one
    put($('taskname'), query.get('robot') || ''); put($('taskline'), ''); put($('tasksteps'), '');
    $('tasktext').dataset.text = '';
    $('tasktext').replaceChildren(...typeset(form.robots.length ? L(['这个机器人现在不在这里，或者几台机器都有这个名字：请在左边选。', 'This robot is not there now, or several machines have one of this name: choose on the left.'])
      : L(['现在没有机器人。', 'No robot is there now.'])));
    return;
  }
  const [cls, text] = robotState(r), away = seen.machines.some((m) => m.error && m.name === r.machine);  // its machine does not answer, whatever the robot does
  put($('taskname'), form.called(r));
  put($('taskline'), robotTitle(r) + (r.title ? ` · ${say(r.kind_title)}` : ''));
  $('tasksteps').className = 'chip ' + cls;
  put($('tasksteps'), (r.reachable ? (r.simulated ? L(['仿真', 'simulator']) : L(['真实机器人', 'REAL'])) + ' · ' : '') + text);
  const all_ = [r.model ? L([`**机器人**：${r.model}`, `**Robot**: ${r.model}`]) : '', r.reachable !== false ? '' : away ? L([`**连不上它**：${r.machine} 没有应答`, `**Not reached**: ${r.machine} does not answer`])
      : L([`**连不上它**：${say(r.error) || '没有应答'}`, `**Not reached**: ${say(r.error) || 'no answer'}`]),
    r.trouble ? `**${say(r.trouble)}**` : '', r.read_only ? L(['**只读**：可以看图和试算，移动会被拒绝。', '**Read-only**: looking and dry runs work, motions are refused.']) : '', robotText(r)].filter(Boolean).join('\n\n');
  if ($('tasktext').dataset.text === all_) return;
  $('tasktext').dataset.text = all_;
  $('tasktext').replaceChildren(...typeset(all_));
  fit($('task'), $('tasktext'));
}
async function showTask() {
  if (!picked) return;
  const [task, about] = picked;
  if (!task) return showRobot(form.robot);
  $('tasktext').dataset.text = ''; $('tasksteps').className = 'muted';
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
    twice(e.querySelector('.stop1'), ['关闭', 'Close'], run.robot ? ['确定？会话会结束', 'Sure? The session ends'] : ['确定？不判分', 'Sure? Not judged'], async () => { await post(run.url + 'api/stop'); refresh(); });
    shown.set(run.name, e);
  }
  const busy = !!run.busy, [cls, text] = chipOf(run, busy);
  e.classList.toggle('mine', mine.has(run.name));
  put(e.querySelector('b'), run.robot || run.task);
  put(e.querySelector('.what'), aboutRun(run));
  e.classList.toggle('robot', !!run.robot);
  put(e.querySelector('.where'), place(run));
  const chip = e.querySelector('.chip');
  chip.className = 'chip ' + cls; put(chip, text);
  const up = ['running', 'over'].includes(run.phase);
  let now = '';
  if (run.robot) now = run.phase === 'running' && run.simulated !== null ? (run.simulated ? L(['机器人仿真', 'simulator']) : L(['真实机器人', 'REAL ROBOT']))
    + (run.idle_s > 120 ? L([` · 空闲 ${minutes(run.idle_s)}`, ` · idle for ${minutes(run.idle_s)}`]) : '') : '';
  else if (run.phase === 'running') now = L([`步数 ${run.steps ?? 0} / ${run.step_limit}`, `steps ${run.steps ?? 0} / ${run.step_limit}`])
    + (run.idle_s > 120 ? L([` · 空闲 ${minutes(run.idle_s)}`, ` · idle for ${minutes(run.idle_s)}`]) : '');
  else if (run.phase === 'over') now = L([`得分 ${Math.round(run.score || 0)} · ${run.steps} 步`, `score ${Math.round(run.score || 0)} · ${run.steps} steps`]);
  else if (run.phase === 'queued') now = L([`已等 ${minutes(run.seconds)}：等前面的启动完，或等显卡有空位`, `${minutes(run.seconds)} so far: for others to come up, or for room on a GPU`]);
  else if (run.phase === 'starting') now = L([`已等 ${minutes(run.seconds)}（一般 1~3 分钟）`, `${minutes(run.seconds)} so far (1 to 3 minutes as a rule)`]);
  put(e.querySelector('.now'), now);
  put(e.querySelector('.wait'), up ? '' : text + '…');
  // (a robot's picture changes without a number that says so)
  const which = !run.robot ? run.seq ?? run.phase : (run.phase === 'running' ? Math.floor(Date.now() / 6000) : run.phase) + '&any=1';
  const img = e.querySelector('img'), src = !up ? '' : `${run.url}api/frame/${(run.cams || ['head'])[0]}.jpg?small=1&seq=${which}`;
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
  put(e.querySelector('a'), run.robot || run.task); put(e.querySelector('.what'), aboutRun(run)); put(cells[1], !run.robot ? `seed ${run.seed} · layout ${run.layout}` : seen.machines.length > 1 ? run.machine : '');
  const chip = e.querySelector('.chip');
  chip.className = 'chip ' + cls; put(chip, text);
  put(cells[3], run.phase === 'over' && !run.robot ? L([`${Math.round(run.score || 0)} 分 · ${run.steps} 步`, `score ${Math.round(run.score || 0)} · ${run.steps} steps`]) : '');
  put(cells[4], new Date(1000 * run.created).toLocaleString(lang === 'en' ? 'en-GB' : 'zh-CN', {month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit'}));
  e.title = run.machine;
  return e;
}
function fill(box, list) {  // the elements in this order, touching only what changed
  list.forEach((e, i) => { if (box.children[i] !== e) box.insertBefore(e, box.children[i] || null); });
  while (box.children.length > list.length) box.lastChild.remove();
}
function render() {
  form.render(seen.machines, seen.robots || []);
  const robots = form.robots, dojo = form.groups.length > 0;  // what there is here: RoboDojo, real robots, or both
  if (picked && !picked[0]) showTask();
  const kinds = new Map(robots.map((r) => [r.kind, r]));
  textsOf([...(dojo || !robots.length ? [{name: '', title: ['RoboDojo 仿真', 'RoboDojo'], help: '/api/help', prompt: '/api/prompt'}] : []),
    ...[...kinds].map(([kind, r]) => ({name: kind, title: [r.kind_title.zh, r.kind_title.en], help: '/api/help', prompt: `/api/prompt?kind=${kind}`}))]);
  const title = robots.length || !dojo ? ['机器人执行看板', 'Robot board'] : ['RoboDojo 执行看板', 'RoboDojo board'];
  $('title').dataset.zh = title[0]; $('title').dataset.en = title[1]; put($('title'), L(title)); document.title = L(title);
  const work = document.querySelector('#views [data-view="work"]'), start = dojo ? ['选任务开局', 'Start a task'] : ['开始', 'Start'];
  work.dataset.zh = start[0]; work.dataset.en = start[1]; put(work, L(start));
  const room = seen.machines.reduce((n, m) => n + m.slots, 0);
  const chips = $('machines'), hosts = seen.machines.filter((m) => m.error || dojo && m.robodojo !== false);
  while (chips.children.length > hosts.length) chips.lastChild.remove();
  while (chips.children.length < hosts.length) {
    const b = make('button');
    b.onclick = () => { if (!form.groups.length) return side('runs'); $('gpusheet').hidden = false; render(); };
    chips.append(b);
  }
  hosts.forEach((m, i) => {
    chips.children[i].className = 'machine' + (m.error ? ' lost' : m.slots ? '' : ' full');
    chips.children[i].title = m.error || m.why || '';
    put(chips.children[i], m.name + (m.error ? L(['：连不上', ': not reached']) : L([`：空 ${m.slots}`, `: room for ${m.slots}`])));
  });
  if (!$('gpusheet').hidden) showGpus(hosts);
  const ended = ['over', 'stopped', 'failed'], first = (list) => [...list.filter((r) => mine.has(r.name)), ...list.filter((r) => !mine.has(r.name))];
  const live = first(seen.runs.filter((r) => !ended.includes(r.phase))), old = first(seen.runs.filter((r) => ended.includes(r.phase)));
  fill($('live'), live.map(card));
  fill($('ended').tBodies[0], old.map(row));
  const lost = unheard(seen.machines);  // (there may be more that run)
  $('nolive').hidden = live.length > 0 && !lost;
  $('two').href = twoUrl(...live.slice(0, 2).reverse().map((r) => r.name));  // the two started last; each column can change to another
  put(all('#sides button')[1], L([`正在进行 ${live.length} 局`, `Running: ${live.length}`]) + (lost ? ' + ?' : ''));
  put($('livecount'), dojo ? L([`还能开 ${room} 局`, `room for ${room}`]) : '');
  put($('nolive'), lost ? L(lost) : dojo ? L(['还没有对局。在左边选一个任务，点「开始」；启动仿真要 1~3 分钟。', 'No episode yet. Choose a task on the left and press Start; a simulator takes 1 to 3 minutes to come up.'])
    : L(['没有会话在进行。在左边选一台机器人，写下目标，点「开始」。', 'No session is running. Choose a robot on the left, write the goal and press Start.']));
  const here = new Set(seen.runs.map((r) => r.name));
  for (const name of [...shown.keys()]) if (!here.has(name)) shown.delete(name);
}
function showGpus(hosts) {  // who is on the GPUs: what is looked at before an episode starts
  const head = L([['显卡', '空闲显存', '本看板', '其他仿真', '其他程序', '还能开'], ['GPU', 'free memory', 'this board', 'other simulators', 'other programs', 'room for']]);
  const line = (tag, texts) => { const tr = make('tr'); tr.append(...texts.map((t) => make(tag, '', t))); return tr; };
  $('gpus').replaceChildren(...hosts.map((m) => {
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
  const r = await fetch('/api/runs', {signal: AbortSignal.timeout(15000)});
  if (r.status === 403) { location.reload(); return; }
  seen = await r.json();
  render();
}
all('#sides button').forEach((b) => { b.onclick = () => side(b.dataset.side); });
$('lang').onclick = () => { otherLanguage(); words(); picked && steps(!picked[0]); render(); showTask(); if (!$('guide').hidden) read(); };
$('gpuok').onclick = () => { $('gpusheet').hidden = true; };
addEventListener('resize', () => fit($('task'), $('tasktext')));
(async () => {
  guide(() => {});
  words();
  side('task');
  show(asked());
  await form.loaded;
  for (;;) {
    try { if (!document.hidden) await refresh(); } catch (e) {
      form.offline();
      if (picked && !picked[0]) showTask();
      put($('livecount'), L(['连接断开，正在重连…', 'connection lost, trying again…']));
      await pause(2000);
    }
    await pause(2000);
  }
})();

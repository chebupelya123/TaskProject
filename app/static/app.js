// === Утилиты ===
const $ = id => document.getElementById(id);
const fmt = n => Math.round(n).toLocaleString('ru-RU') + ' ₽';
const fmtNum = n => Math.round(n).toLocaleString('ru-RU');

async function api(path, opts = {}) {
  const res = await fetch('/api' + path, {
    headers: { 'Content-Type': 'application/json' },
    ...opts,
  });
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail || detail; } catch {}
    throw new Error(detail);
  }
  return res.status === 204 ? null : res.json();
}

function toast(msg, type = '') {
  const el = document.createElement('div');
  el.className = 'msg ' + type;
  el.textContent = msg;
  $('toast').appendChild(el);
  setTimeout(() => el.style.opacity = '0', 3000);
  setTimeout(() => el.remove(), 3500);
}

// === Сцена ===
const STAGE_ICON = { stall: '🏪', shop: '🏬', chain: '🏢' };
const STAGE_NAME = { stall: 'Ларёк', shop: 'Магазин', chain: 'Торговая сеть' };
const STAGE_SHOP_NAME = { stall: 'Ларёк у дома', shop: 'Магазин «Уют»', chain: 'Сеть «Мега»' };
const STAGE_GOAL = {
  stall: { day: 3, money: 1500, next: 'Магазин' },
  shop:  { day: 10, money: 6000, next: 'Торговая сеть' },
  chain: null,
};

function animateCustomer() {
  const layer = $('customersLayer');
  const el = document.createElement('div');
  el.className = 'customer';
  el.textContent = ['🧑', '👩', '👨', '🧓', '👧'][Math.floor(Math.random() * 5)];
  el.style.left = (20 + Math.random() * 60) + '%';
  layer.appendChild(el);
  setTimeout(() => el.remove(), 1300);
}

function renderScene(state, products) {
  $('shopIcon').textContent = STAGE_ICON[state.stage] || '🏪';
  $('shopName').textContent = STAGE_SHOP_NAME[state.stage] || '';
  $('stageBadge').textContent = STAGE_NAME[state.stage] || state.stage;

  const shelf = $('shelfRow');
  shelf.innerHTML = '';
  products.filter(p => p.available).slice(0, 6).forEach(p => {
    const s = document.createElement('div');
    s.className = 'shelf';
    s.innerHTML = `${p.icon} <b>${p.stock}</b>`;
    shelf.appendChild(s);
  });
}

// === Рендер: верхняя панель ===
function renderTop(state) {
  $('dayLabel').textContent = state.day;
  $('moneyLabel').textContent = fmt(state.money);
  $('playerLabel').textContent = fmt(state.player_taken);
  $('revLabel').textContent = fmt(state.total_revenue);
  $('expLabel').textContent = fmt(state.total_expenses);
}

// === Рендер: товары ===
let productsCache = [];

function renderProducts(products) {
  productsCache = products;
  const q = $('prodSearch').value.toLowerCase().trim();
  const filter = $('prodFilter').value;

  const rows = products.filter(p => {
    if (q && !p.name.toLowerCase().includes(q) && !p.key.toLowerCase().includes(q)) return false;
    if (filter === 'available' && !p.available) return false;
    if (filter === 'low' && p.stock >= 5) return false;
    if (filter === 'out' && p.stock > 0) return false;
    return true;
  });

  const tbody = $('prodBody');
  tbody.innerHTML = '';
  rows.forEach(p => {
    const margin = p.sell_price - p.buy_price;
    const tr = document.createElement('tr');
    tr.innerHTML = `
      <td>${p.icon} ${p.name}${!p.available ? ' <span class="muted small">(недоступен)</span>' : ''}</td>
      <td class="num ${p.stock === 0 ? 'neg' : ''}">${p.stock}</td>
      <td class="num">${fmt(p.buy_price)}</td>
      <td class="num">${fmt(p.sell_price)}</td>
      <td class="num pos">+${fmt(margin)}</td>
      <td class="num">${p.sold_total}</td>
      <td>
        <input type="number" min="1" value="5" class="num-input" data-key="${p.key}" ${!p.available ? 'disabled' : ''}>
        <button data-order="${p.key}" ${!p.available ? 'disabled' : ''}>Заказ</button>
      </td>
    `;
    tbody.appendChild(tr);
  });

  tbody.querySelectorAll('button[data-order]').forEach(btn => {
    btn.addEventListener('click', async () => {
      const key = btn.dataset.order;
      const input = tbody.querySelector(`input[data-key="${key}"]`);
      const qty = parseInt(input.value, 10) || 1;
      try {
        const r = await api('/order', { method: 'POST', body: JSON.stringify({ product_key: key, qty }) });
        toast(`Заказано ${qty} × ${key} на ${fmt(r.cost)}`, 'good');
        await refreshAll();
      } catch (e) {
        toast(e.message, 'bad');
      }
    });
  });
}

// === Рендер: операции ===
function renderOperations(ops) {
  const tbody = $('opBody');
  tbody.innerHTML = '';
  const labels = { supply:'Поставка', sell:'Продажа', buy:'Закупка', withdraw:'Изъятие', auto:'Авто' };
  ops.forEach(o => {
    const sign = o.amount > 0 ? '+' : '';
    const cls = o.amount > 0 ? 'pos' : (o.amount < 0 ? 'neg' : 'muted');
    const tr = document.createElement('tr');
    tr.innerHTML = `
      <td>${o.day}</td>
      <td><span class="tag ${o.type}">${labels[o.type] || o.type}</span></td>
      <td>${o.product_name || '—'}</td>
      <td class="num">${o.qty}</td>
      <td class="num ${cls}">${sign}${fmt(o.amount)}</td>
      <td class="num">${o.stock_after ?? '—'}</td>
      <td class="num">${fmt(o.money_after)}</td>
    `;
    tbody.appendChild(tr);
  });
}

// === Рендер: развитие ===
function renderStage(state) {
  const goal = STAGE_GOAL[state.stage];
  const info = $('stageInfo');
  const hint = $('stageHint');
  const progress = $('stageProgress');
  const btn = $('btnExpand');

  if (!goal) {
    info.innerHTML = `<div>Максимальный этап достигнут.</div>`;
    progress.style.width = '100%';
    hint.textContent = '';
    btn.disabled = true;
    btn.textContent = 'Максимум';
    return;
  }

  const dayOk = state.day >= goal.day;
  const moneyOk = state.money >= goal.money;
  const dayPct = Math.min(100, (state.day / goal.day) * 100);
  const moneyPct = Math.min(100, (state.money / goal.money) * 100);
  const pct = Math.min(dayPct, moneyPct);

  info.innerHTML = `
    <div>Следующий этап: <b>${goal.next}</b></div>
    <div class="small muted">
      День: ${state.day} / ${goal.day} ${dayOk ? '✓' : ''}<br>
      Деньги: ${fmt(state.money)} / ${fmt(goal.money)} ${moneyOk ? '✓' : ''}
    </div>
  `;
  progress.style.width = pct + '%';
  hint.textContent = dayOk && moneyOk
    ? 'Условия выполнены — можно расширяться.'
    : 'Выполните оба условия для расширения.';

  btn.disabled = !(dayOk && moneyOk);
  btn.textContent = 'Расширить';
}

// === Рендер: автоматизация ===
function renderAuto(state) {
  $('autoEnabled').checked = state.auto.enabled;
  $('autoThreshold').value = state.auto.threshold;
  $('autoTarget').value = state.auto.target;
  $('autoLog').innerHTML = state.auto.log || '—';
}

// === Рендер: адаптация ===
function renderAdapt(state, products) {
  const factors = products.filter(p => p.available).map(p => ({
    name: p.name,
    f: p.demand_factor,
  }));
  const avg = factors.length ? factors.reduce((a, b) => a + b.f, 0) / factors.length : 1;
  const lines = factors
    .sort((a, b) => b.f - a.f)
    .slice(0, 4)
    .map(x => `${x.name}: ×${x.f.toFixed(2)}`)
    .join(' · ');
  $('adaptInfo').innerHTML = `
    <div>Средний множитель спроса: <b>×${avg.toFixed(2)}</b></div>
    <div class="small muted">${lines || '—'}</div>
    <div class="small muted">Сброс: день ${state.adapt_last_reset_day}</div>
  `;
}

// === Рендер: сводка ===
async function renderSummary() {
  try {
    const r = await api('/reconcile');
    $('summary').innerHTML = `
      <div class="small">Выручка: <b>${fmt(r.revenue.state)}</b> (журнал ${fmt(r.revenue.journal)})</div>
      <div class="small">Расходы: <b>${fmt(r.expenses.state)}</b> (журнал ${fmt(r.expenses.journal)})</div>
      <div class="small">Изъято: <b>${fmt(r.withdraw.state)}</b> (журнал ${fmt(r.withdraw.journal)})</div>
      <div class="small ${r.ok ? 'pos' : 'neg'}">
        Сверка: ${r.ok ? '✓ сходится' : '✗ расхождение'}
      </div>
    `;
    $('reconcile').innerHTML = r.ok
      ? '<span class="pos">✓ Итоги сходятся с операциями.</span>'
      : '<span class="neg">✗ Есть расхождения — проверьте журнал.</span>';
  } catch (e) {
    $('summary').textContent = 'Не удалось получить сверку: ' + e.message;
  }
}

// === Загрузка данных ===
let stateCache = null;

async function refreshAll() {
  const [state, products] = await Promise.all([
    api('/state'),
    api('/products'),
  ]);
  stateCache = state;
  renderTop(state);
  renderScene(state, products);
  renderProducts(products);
  renderStage(state);
  renderAuto(state);
  renderAdapt(state, products);
  await renderSummary();
  await loadOperations();
}

let opOffset = 0;

function renderOpsPagination(data) {
  let bar = document.getElementById('opsPager');
  if (!bar) {
    bar = document.createElement('div');
    bar.id = 'opsPager';
    bar.className = 'rowline';
    bar.style.marginTop = '8px';
    $('opBody').closest('.card').appendChild(bar);
  }
  const page = Math.floor(data.offset / data.limit) + 1;
  const pages = Math.max(1, Math.ceil(data.total / data.limit));
  bar.innerHTML = `
    <button id="opsPrev" ${data.offset === 0 ? 'disabled' : ''}>← Назад</button>
    <span class="muted small">Стр. ${page} из ${pages} (всего ${data.total})</span>
    <button id="opsNext" ${data.offset + data.limit >= data.total ? 'disabled' : ''}>Вперёд →</button>
  `;
  bar.querySelector('#opsPrev').onclick = () => {
    opOffset = Math.max(0, opOffset - data.limit);
    loadOperations();
  };
  bar.querySelector('#opsNext').onclick = () => {
    opOffset += data.limit;
    loadOperations();
  };
}


async function loadOperations() {
  const params = new URLSearchParams();
  const q = $('opSearch').value.trim();
  const type = $('opType').value;
  const from = $('opDayFrom').value;
  const to = $('opDayTo').value;
  if (q) params.set('product', q);
  if (type) params.set('type', type);
  if (from) params.set('day_from', from);
  if (to) params.set('day_to', to);
  params.set('limit', '50');
  params.set('offset', String(opOffset));
  const data = await api('/operations?' + params.toString());
  renderOperations(data.items);
  renderOpsPagination(data);
}



// === Действия ===
$('btnDay').addEventListener('click', async () => {
  try {
    const r = await api('/day', { method: 'POST' });
    animateCustomer();
    $('dayResult').innerHTML =
      `📅 День ${r.day}: покупателей ${r.buyers}, продано ${r.sold} шт., ` +
      `выручка ${fmt(r.revenue)}, поставки ${fmt(r.supply_cost)}.`;
    if (r.auto_triggered.length) toast(`Автозаказ: ${r.auto_triggered.length} товар(ов)`, 'warn');
    if (r.auto_failed.length) toast(`Автозаказ не прошёл: ${r.auto_failed.length}`, 'bad');
    await refreshAll();
  } catch (e) { toast(e.message, 'bad'); }
});

$('btnSim').addEventListener('click', async () => {
  try {
    const rs = await api('/days?n=5', { method: 'POST' });
    const totalRev = rs.reduce((a, b) => a + b.revenue, 0);
    const totalSold = rs.reduce((a, b) => a + b.sold, 0);
    $('dayResult').innerHTML =
      `⏩ 5 дней: продано ${totalSold} шт., выручка ${fmt(totalRev)}.`;
    for (let i = 0; i < 5; i++) setTimeout(animateCustomer, i * 200);
    toast('Симуляция 5 дней завершена', 'good');
    await refreshAll();
  } catch (e) { toast(e.message, 'bad'); }
});

$('btnOrderAll').addEventListener('click', async () => {
  // Заказываем каждый доступный товар до target (по умолчанию 10)
  const products = productsCache.filter(p => p.available && p.stock < 10);
  if (!products.length) { toast('Все товары уже в норме', 'warn'); return; }
  let ordered = 0, spent = 0;
  for (const p of products) {
    const qty = 10 - p.stock;
    try {
      const r = await api('/order', { method: 'POST', body: JSON.stringify({ product_key: p.key, qty }) });
      ordered++; spent += r.cost;
    } catch (e) {
      toast(`Не удалось заказать ${p.name}: ${e.message}`, 'bad');
    }
  }
  toast(`Заказано ${ordered} товар(ов) на ${fmt(spent)}`, 'good');
  await refreshAll();
});

$('btnWithdraw').addEventListener('click', async () => {
  if (!stateCache) return;
  const profit = stateCache.total_revenue - stateCache.total_expenses;
  if (profit <= 0) { toast('Прибыли пока нет', 'bad'); return; }
  const amount = Math.floor(profit * 0.2);
  try {
    await api('/withdraw', { method: 'POST', body: JSON.stringify({ amount }) });
    toast(`Забрано ${fmt(amount)}`, 'good');
    await refreshAll();
  } catch (e) { toast(e.message, 'bad'); }
});

$('btnExpand').addEventListener('click', async () => {
  try {
    const r = await api('/expand', { method: 'POST' });
    toast(`Расширение выполнено (${fmt(r.cost)})`, 'good');
    await refreshAll();
  } catch (e) { toast(e.message, 'bad'); }
});

$('btnAutoSave').addEventListener('click', async () => {
  try {
    const body = {
      enabled: $('autoEnabled').checked,
      threshold: parseInt($('autoThreshold').value, 10) || 0,
      target: parseInt($('autoTarget').value, 10) || 1,
    };
    await api('/auto', { method: 'POST', body: JSON.stringify(body) });
    toast('Правило сохранено', 'good');
    await refreshAll();
  } catch (e) { toast(e.message, 'bad'); }
});

$('btnAdaptReset').addEventListener('click', async () => {
  try {
    await api('/adapt/reset', { method: 'POST' });
    toast('Адаптация сброшена', 'good');
    await refreshAll();
  } catch (e) { toast(e.message, 'bad'); }
});

// === Фильтры ===
$('prodSearch').addEventListener('input', () => renderProducts(productsCache));
$('prodFilter').addEventListener('change', () => renderProducts(productsCache));
$('opSearch').addEventListener('input', () => { opOffset = 0; loadOperations(); });
$('opType').addEventListener('change', () => { opOffset = 0; loadOperations(); });
$('opDayFrom').addEventListener('input', () => { opOffset = 0; loadOperations(); });
$('opDayTo').addEventListener('input', () => { opOffset = 0; loadOperations(); });

// === Старт ===
refreshAll().catch(e => toast('Ошибка загрузки: ' + e.message, 'bad'));
setInterval(() => {
  if (!document.hidden) refreshAll();
}, 30000);
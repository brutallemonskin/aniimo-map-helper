(() => {
  'use strict';

  const HIDDEN_KEY = 'aniimo-preview-hidden-layers-v1';
  const DIFF_KEY = 'aniimo-preview-difficulty-v1';
  const DIFF_ZH = { normal: '普通', hard: '困难', nightmare: '噩梦', chaos: '混沌' };
  const NAME_ZH = {
    'Tide Pearl Altar': '海潮珠祭坛',
    'Egg Nest': '蛋巢',
    'Lost Sanctum Main Entrance': '地宫正门',
    'Lost Sanctum Side Entrance': '地宫侧门',
    'Gold Key Room': '金钥匙房',
    'Limited-Time Challenge': '限时挑战',
    'Umbral Malevsera': '幽黯魔海蝶',
    'Umbral Omega Stellarys': '幽黯欧米伽首领',
    'Raye Turbo Alpha': '雷伊涡轮 Alpha',
    'Exquisite Relic Chest': '精致遗物宝箱',
    'Simple Relic Chest': '简易遗物宝箱',
    'Ornate Wooden Chest': '华丽木箱',
    'Worn Wooden Chest': '破旧木箱',
    'Simple Iron Chest': '简易铁箱',
    'Ornate Iron Chest': '华丽铁箱',
    'Simple Stone Sarcophagus': '简易石棺',
    'Ornate Stone Sarcophagus': '华丽石棺',
    'Legendary Sarcophagus': '传说石棺',
    'Crystal-Crusted Coffin': '晶簇棺椁',
    'Deluxe Ruins Chest': '豪华遗迹宝箱',
    'Gleamstone': '光耀石',
    'Treasure Globe': '珍宝球',
    'Fossil Pile': '化石堆',
    'Ornate Clay Pot': '华丽陶罐',
    'Ornate Clay Vat': '华丽陶缸',
    'Simple Clay Pot': '简易陶罐',
  };
  const LAYER_SIZE = {
    // S2 晶矿洞
    sanctum_door_main: 34, sanctum_door_side: 34,
    sanctum_nest: 32, sanctum_tide_altar: 32,
    sanctum_alpha: 32, sanctum_omega: 32,
    sanctum_malevsera: 30, sanctum_rare_chest: 28,
    sanctum_challenge: 28, sanctum_chest: 21,
    sanctum_loot_pile: 21, sanctum_pot: 21,
    // S1 旧地图
    entrance: 34, 'side-entrance': 34, sanctums: 26, teleporters: 26, extraction: 28,
    'key-rooms-gold': 28, 'key-rooms-purple': 28, 'key-rooms-blue': 28,
    'egg-nests': 30, 'giant-egg': 30, 'egg-boats': 28,
    'chests-legendary': 24, 'chests-epic': 24, 'chests-rare': 24, 'chests-uncommon': 24,
    'rare-chests': 24, chests: 22, collectibles: 22,
    'unique-rooms': 26, 'timed-challenges': 28, merchants: 26, 'coin-monsters': 24, rooms: 12,
    aniimo: 21, 'aniimo-spawns': 20,
    // Lost Isles（aniimoguide）
    egg_boat: 28, egg_landing: 30, egg_sanctum_main: 34, egg_sanctum_side: 34,
    egg_chest: 28, egg_lesser_chest: 21, egg_loot_pile: 21, egg_pot: 21,
    pvp_cocoon: 28, pvp_rally_yellow: 28, pvp_rally_pink: 28, pvp_rally_cyan: 28,
  };

  const $ = (id) => document.getElementById(id);
  const els = {
    groupTabs: $('group-tabs'), shownStat: $('shown-stat'),
    groupDesc: $('group-desc'), groupCount: $('group-count'),
    mapList: $('map-list'), prevSide: $('btn-prev-side'), nextSide: $('btn-next-side'),
    stage: $('stage'), viewport: $('viewport'), mapTransform: $('map-transform'),
    mapCanvas: $('map-canvas'), mapImage: $('map-image'), markers: $('markers'),
    loading: $('loading'), mapNumber: $('map-number'), mapName: $('map-name'), mapSub: $('map-sub'),
    zoomLabel: $('zoom-label'), zoomIn: $('zoom-in'), zoomOut: $('zoom-out'), zoomReset: $('zoom-reset'),
    prev: $('btn-prev'), next: $('btn-next'), noteBar: $('note-bar'), tooltip: $('tooltip'),
    filterList: $('filter-list'), toggleAll: $('toggle-all'), hideAll: $('hide-all'),
    diffBar: $('difficulty-bar'), mapBadges: $('map-badges'),
  };

  const state = {
    catalog: null,
    groupIdx: 0,
    mapIdx: 0,
    dataCache: new Map(),
    data: null,
    entry: null,
    hidden: loadHidden(),
    difficulty: loadDifficulty(),
    zoom: 1, panX: 0, panY: 0,
    loadSeq: 0,
    dragging: null,
    moved: false,
    activeMarker: null,
    layerEls: new Map(),
    catEls: [],
    markerCount: 0,
  };

  function loadHidden() {
    try {
      const arr = JSON.parse(localStorage.getItem(HIDDEN_KEY) || '[]');
      return new Set(Array.isArray(arr) ? arr : []);
    } catch (_) { return new Set(); }
  }
  function saveHidden() {
    try { localStorage.setItem(HIDDEN_KEY, JSON.stringify([...state.hidden])); } catch (_) {}
  }
  function loadDifficulty() {
    try { return localStorage.getItem(DIFF_KEY) || 'all'; } catch (_) { return 'all'; }
  }
  function saveDifficulty() {
    try { localStorage.setItem(DIFF_KEY, state.difficulty); } catch (_) {}
  }
  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }
  function stepText(n) { return String(n).padStart(2, '0'); }

  /* ---------------- 启动 ---------------- */
  async function init() {
    bindStaticEvents();
    try {
      const res = await fetch('data/catalog.json', { cache: 'no-store' });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      state.catalog = await res.json();
    } catch (err) {
      showFatal('无法加载 data/catalog.json：' + err.message);
      return;
    }
    if (!state.catalog.groups || !state.catalog.groups.length) {
      showFatal('catalog.json 里没有地图分组');
      return;
    }
    if (state.difficulty !== 'all' && !(state.catalog.difficulties || []).some((d) => d.key === state.difficulty)) {
      state.difficulty = 'all';
    }
    renderGroupTabs();
    const h = parseHash();
    renderDifficultyBar();
    selectGroup(h.g, h.m);
    window.addEventListener('resize', onResize);
  }

  function parseHash() {
    const m = /g=(\d+)&m=(\d+)(?:&d=([a-z]+))?/.exec(location.hash || '');
    const groups = state.catalog.groups;
    let g = m ? Number(m[1]) : 0;
    let mi = m ? Number(m[2]) : 0;
    if (!Number.isInteger(g) || g < 0 || g >= groups.length) g = 0;
    const len = groups[g].maps.length;
    if (!Number.isInteger(mi) || mi < 0 || mi >= len) mi = 0;
    const d = m && m[3];
    if (d) {
      const keys = ['all', ...(state.catalog.difficulties || []).map((x) => x.key)];
      if (keys.includes(d)) state.difficulty = d;
    }
    return { g, m: mi };
  }
  function updateHash() {
    const tail = state.difficulty && state.difficulty !== 'all' ? '&d=' + state.difficulty : '';
    try { history.replaceState(null, '', '#g=' + state.groupIdx + '&m=' + state.mapIdx + tail); } catch (_) {}
  }
  function showFatal(msg) {
    els.loading.hidden = false;
    els.loading.textContent = msg;
    els.mapName.textContent = '加载失败';
    els.mapSub.textContent = msg;
  }

  /* ---------------- 分组与地图 ---------------- */
  function renderGroupTabs() {
    els.groupTabs.innerHTML = '';
    state.catalog.groups.forEach((group, idx) => {
      const btn = el('button', 'group-tab');
      btn.type = 'button';
      btn.append(el('span', null, group.short || group.name), el('span', 'tab-count', String(group.maps.length)));
      btn.title = group.name || '';
      btn.addEventListener('click', () => selectGroup(idx, 0));
      state.catalog.groups[idx]._tab = btn;
      els.groupTabs.appendChild(btn);
    });
  }

  /* ---------------- 难度筛选 ---------------- */
  function diffMeta(key) {
    return (state.catalog.difficulties || []).find((d) => d.key === key)
      || { key, label: DIFF_ZH[key] || key, color: '#9aa3b2' };
  }
  function entryMatches(entry) {
    if (state.difficulty === 'all') return true;
    return Array.isArray(entry.difficulties) && entry.difficulties.includes(state.difficulty);
  }
  function visibleMapIdxs(groupIdx) {
    const maps = state.catalog.groups[groupIdx === undefined ? state.groupIdx : groupIdx].maps;
    const out = [];
    maps.forEach((m, i) => { if (entryMatches(m)) out.push(i); });
    return out;
  }
  function difficultyBadges(entry) {
    const nodes = [];
    (entry.difficulties || []).forEach((k) => {
      const d = diffMeta(k);
      const b = el('span', 'diff-badge diff-' + k, d.label || DIFF_ZH[k] || k);
      if (d.color) b.style.setProperty('--dc', d.color);
      nodes.push(b);
    });
    (entry.tags || []).forEach((t) => nodes.push(el('span', 'tag-badge', t)));
    return nodes;
  }
  function renderDifficultyBar() {
    els.diffBar.innerHTML = '';
    const opts = [{ key: 'all', label: '全部', color: '#2ee6c5', title: '不按难度筛选，显示本组全部地图' }]
      .concat((state.catalog.difficulties || []).map((d) => ({
        key: d.key, label: d.label, color: d.color, title: `只显示「${d.label}」难度会抽到的地图`,
      })));
    opts.forEach((o) => {
      const btn = el('button', 'diff-btn' + (state.difficulty === o.key ? ' is-active' : ''));
      btn.type = 'button';
      btn.dataset.diff = o.key;
      btn.textContent = o.label;
      btn.title = o.title;
      if (o.color) btn.style.setProperty('--dc', o.color);
      btn.setAttribute('aria-pressed', state.difficulty === o.key ? 'true' : 'false');
      btn.addEventListener('click', () => setDifficulty(o.key));
      els.diffBar.appendChild(btn);
    });
  }
  function setDifficulty(key) {
    if (state.difficulty === key) return;
    state.difficulty = key;
    saveDifficulty();
    renderDifficultyBar();
    renderMapList();
    const maps = state.catalog.groups[state.groupIdx].maps;
    if (!entryMatches(maps[state.mapIdx])) {
      const vis = visibleMapIdxs();
      if (vis.length) { loadMap(vis[0]); return; }
    }
    updateHash();
    markActiveListItem();
  }

  function selectGroup(groupIdx, mapIdx) {
    state.groupIdx = groupIdx;
    const group = state.catalog.groups[groupIdx];
    state.catalog.groups.forEach((g, i) => {
      if (g._tab) {
        g._tab.classList.toggle('is-active', i === groupIdx);
        g._tab.setAttribute('aria-pressed', i === groupIdx ? 'true' : 'false');
      }
    });
    els.groupDesc.textContent = group.description || '';
    renderMapList();
    loadMap(mapIdx || 0);
  }

  function renderMapList() {
    const group = state.catalog.groups[state.groupIdx];
    const vis = visibleMapIdxs();
    els.mapList.innerHTML = '';
    els.groupCount.textContent = state.difficulty === 'all' ? String(group.maps.length) : `${vis.length}/${group.maps.length}`;
    els.groupCount.title = state.difficulty === 'all'
      ? '本组地图总数'
      : `当前难度下 ${vis.length} 张 / 本组共 ${group.maps.length} 张`;
    if (!vis.length) {
      const li = document.createElement('li');
      li.className = 'empty-tip';
      li.textContent = `「${diffMeta(state.difficulty).label}」难度下本组没有地图`;
      els.mapList.appendChild(li);
      return;
    }
    vis.forEach((idx) => {
      const entry = group.maps[idx];
      const li = document.createElement('li');
      const btn = el('button', 'map-item');
      btn.type = 'button';
      btn.dataset.idx = String(idx);
      const main = el('span', 'item-main');
      main.append(el('span', 'item-name', entry.name));
      if (entry.nameEn) main.append(el('span', 'item-sub', entry.nameEn));
      const badges = difficultyBadges(entry);
      if (badges.length) {
        const wrap = el('span', 'item-badges');
        wrap.append(...badges);
        main.append(wrap);
      }
      btn.append(
        el('span', 'item-num', String(entry.number ?? stepText(idx + 1))),
        main,
        el('span', 'item-count', String(entry.count ?? ''))
      );
      btn.addEventListener('click', () => loadMap(idx));
      li.appendChild(btn);
      els.mapList.appendChild(li);
    });
  }

  function markActiveListItem() {
    els.mapList.querySelectorAll('.map-item').forEach((node) => {
      const on = Number(node.dataset.idx) === state.mapIdx;
      node.classList.toggle('is-active', on);
      if (on) node.setAttribute('aria-current', 'true');
      else node.removeAttribute('aria-current');
    });
  }

  async function loadMap(idx) {
    const group = state.catalog.groups[state.groupIdx];
    const maps = group.maps;
    if (!maps.length) return;
    idx = ((idx % maps.length) + maps.length) % maps.length;
    if (!entryMatches(maps[idx])) {
      const vis = visibleMapIdxs();
      if (vis.length) idx = vis[0];
    }
    state.mapIdx = idx;
    state.entry = maps[idx];
    updateHash();
    markActiveListItem();
    hideTooltip();

    const entry = state.entry;
    els.mapNumber.textContent = entry.number !== undefined ? String(entry.number) : stepText(idx + 1);
    els.mapName.textContent = entry.name || '';
    els.mapSub.textContent = entry.nameEn || '';
    els.mapBadges.innerHTML = '';
    els.mapBadges.append(...difficultyBadges(entry));
    els.noteBar.textContent = entry.note || group.note || '';
    els.tooltip.hidden = true;
    els.loading.hidden = false;
    els.loading.textContent = '载入地图…';

    const seq = ++state.loadSeq;
    let data = state.dataCache.get(entry.data);
    if (!data) {
      try {
        const res = await fetch(entry.data, { cache: 'no-store' });
        if (!res.ok) throw new Error('HTTP ' + res.status);
        data = await res.json();
        state.dataCache.set(entry.data, data);
      } catch (err) {
        if (seq === state.loadSeq) {
          els.loading.hidden = false;
          els.loading.textContent = '数据加载失败：' + err.message;
        }
        return;
      }
    }
    if (seq !== state.loadSeq) return;

    state.data = data;
    state.markerCount = data.markers.length;

    els.mapImage.onload = () => { if (seq === state.loadSeq) els.loading.hidden = true; };
    els.mapImage.onerror = () => {
      if (seq === state.loadSeq) {
        els.loading.hidden = false;
        els.loading.textContent = '底图加载失败：' + (entry.image || '');
      }
    };
    els.mapImage.src = entry.image || data.image;
    if (els.mapImage.complete && els.mapImage.naturalWidth > 0) els.loading.hidden = true;

    renderFilters();
    renderMarkers();
    fitMap();
    resetView();
    applyVisibility();
  }

  function stepMap(delta) {
    if (!state.catalog) return;
    const group = state.catalog.groups[state.groupIdx];
    const vis = visibleMapIdxs();
    const list = vis.length ? vis : group.maps.map((_, i) => i);
    if (!list.length) return;
    const pos = list.indexOf(state.mapIdx);
    const next = pos === -1 ? 0 : (pos + delta + list.length) % list.length;
    loadMap(list[next]);
  }

  /* ---------------- 视图：适配 / 缩放 / 平移 ---------------- */
  function fitMap() {
    if (!state.data) return;
    const w = state.data.width || 2048;
    const h = state.data.height || 2048;
    const availW = Math.max(160, els.viewport.clientWidth - 104);
    const availH = Math.max(160, els.viewport.clientHeight - 30);
    const ratio = Math.min(availW / w, availH / h);
    els.mapCanvas.style.width = Math.max(120, Math.round(w * ratio)) + 'px';
    els.mapCanvas.style.height = Math.max(120, Math.round(h * ratio)) + 'px';
  }

  function resetView() {
    state.zoom = 1; state.panX = 0; state.panY = 0;
    applyTransform();
  }

  function clampPan() {
    const cw = els.mapCanvas.offsetWidth || 0;
    const ch = els.mapCanvas.offsetHeight || 0;
    const maxX = Math.max(0, ((state.zoom - 1) * cw) / 2);
    const maxY = Math.max(0, ((state.zoom - 1) * ch) / 2);
    state.panX = Math.min(maxX, Math.max(-maxX, state.panX));
    state.panY = Math.min(maxY, Math.max(-maxY, state.panY));
  }

  function applyTransform() {
    clampPan();
    els.mapTransform.style.transform = `translate(${state.panX}px, ${state.panY}px) scale(${state.zoom})`;
    els.zoomLabel.textContent = Math.round(state.zoom * 100) + '%';
  }

  function setZoom(z) {
    state.zoom = Math.min(5, Math.max(1, z));
    applyTransform();
  }

  function onResize() {
    fitMap();
    resetView();
  }

  function bindStaticEvents() {
    els.prev.addEventListener('click', () => stepMap(-1));
    els.next.addEventListener('click', () => stepMap(1));
    els.prevSide.addEventListener('click', () => stepMap(-1));
    els.nextSide.addEventListener('click', () => stepMap(1));

    els.zoomIn.addEventListener('click', () => setZoom(state.zoom * 1.2));
    els.zoomOut.addEventListener('click', () => setZoom(state.zoom / 1.2));
    els.zoomReset.addEventListener('click', resetView);

    els.viewport.addEventListener('wheel', (e) => {
      if (!state.data) return;
      e.preventDefault();
      setZoom(state.zoom * (e.deltaY < 0 ? 1.12 : 1 / 1.12));
    }, { passive: false });

    els.viewport.addEventListener('dblclick', (e) => {
      if (e.target.closest('.nav-arrow')) return;
      resetView();
    });

    els.viewport.addEventListener('pointerdown', (e) => {
      if (e.button !== 0 || e.target.closest('.nav-arrow')) return;
      state.dragging = { id: e.pointerId, sx: e.clientX, sy: e.clientY, px: state.panX, py: state.panY };
      state.moved = false;
      try { els.viewport.setPointerCapture(e.pointerId); } catch (_) {}
      els.viewport.classList.add('is-dragging');
    });
    els.viewport.addEventListener('pointermove', (e) => {
      const d = state.dragging;
      if (!d || d.id !== e.pointerId) return;
      const dx = e.clientX - d.sx;
      const dy = e.clientY - d.sy;
      if (Math.abs(dx) > 3 || Math.abs(dy) > 3) state.moved = true;
      if (state.zoom > 1) {
        state.panX = d.px + dx;
        state.panY = d.py + dy;
        applyTransform();
      }
    });
    const endDrag = (e) => {
      if (!state.dragging || state.dragging.id !== e.pointerId) return;
      state.dragging = null;
      els.viewport.classList.remove('is-dragging');
    };
    els.viewport.addEventListener('pointerup', endDrag);
    els.viewport.addEventListener('pointercancel', endDrag);

    els.toggleAll.addEventListener('click', () => {
      state.hidden.clear();
      saveHidden(); syncFilterUI(); applyVisibility();
    });
    els.hideAll.addEventListener('click', () => {
      if (state.data) Object.keys(state.data.layers).forEach((l) => state.hidden.add(l));
      saveHidden(); syncFilterUI(); applyVisibility();
    });

    els.markers.addEventListener('mouseover', (e) => {
      const node = e.target.closest('.marker');
      if (node && state.data) showTooltip(node, e);
    });
    els.markers.addEventListener('mousemove', (e) => {
      if (state.activeMarker) positionTooltip(e);
    });
    els.markers.addEventListener('mouseout', (e) => {
      const node = e.target.closest('.marker');
      if (!node) return;
      const to = e.relatedTarget;
      if (to && node.contains(to)) return;
      hideTooltip();
    });

    window.addEventListener('keydown', (e) => {
      const tag = (e.target && e.target.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select') return;
      if (e.key === 'ArrowLeft') { e.preventDefault(); stepMap(-1); }
      else if (e.key === 'ArrowRight') { e.preventDefault(); stepMap(1); }
      else if (e.key === 'Escape') { resetView(); hideTooltip(); }
      else if (e.key === '+' || e.key === '=') { e.preventDefault(); setZoom(state.zoom * 1.2); }
      else if (e.key === '-') { e.preventDefault(); setZoom(state.zoom / 1.2); }
      else if (e.key === '0') { resetView(); }
    });
  }

  /* ---------------- 筛选面板 ---------------- */
  function renderFilters() {
    const data = state.data;
    state.layerEls = new Map();
    state.catEls = [];
    els.filterList.innerHTML = '';

    (data.categories || []).forEach((cat) => {
      const layerIds = (cat.layers || []).filter((l) => data.layers[l]);
      if (!layerIds.length) return;
      const total = layerIds.reduce((sum, l) => sum + (data.layers[l].count || 0), 0);

      const sec = el('section', 'filter-cat');
      const head = document.createElement('header');
      const allCb = document.createElement('input');
      allCb.type = 'checkbox';
      allCb.title = '切换该分类下全部标记';
      head.append(allCb, el('span', 'cat-name', cat.labelZh || cat.label || cat.id), el('span', 'cat-count', String(total)));
      sec.appendChild(head);

      const list = el('div', 'layer-list');
      layerIds.forEach((lid) => {
        const layer = data.layers[lid];
        const row = document.createElement('label');
        row.className = 'layer-row';
        row.dataset.layer = lid;

        const cb = document.createElement('input');
        cb.type = 'checkbox';
        cb.checked = !state.hidden.has(lid);
        cb.addEventListener('change', () => {
          if (cb.checked) state.hidden.delete(lid); else state.hidden.add(lid);
          saveHidden(); syncFilterUI(); applyVisibility();
        });

        const thumb = el('span', 'layer-thumb');
        const dot = el('span', 'layer-dot');
        dot.style.setProperty('--c', layer.color || '#9aa3b2');
        if (layer.icon) {
          const img = el('img');
          img.src = layer.icon; img.alt = '';
          img.addEventListener('error', () => { img.style.display = 'none'; dot.style.display = 'block'; });
          dot.style.display = 'none';
          thumb.append(img, dot);
        } else {
          thumb.append(dot);
        }

        const text = el('span', 'layer-text');
        text.append(el('span', 'layer-zh', layer.labelZh || layer.label || lid));
        if (layer.labelEn || layer.label) text.append(el('span', 'layer-en', layer.labelEn || layer.label));
        const cnt = el('span', 'layer-count', String(layer.count || 0));

        row.append(cb, thumb, text, cnt);
        list.appendChild(row);
        state.layerEls.set(lid, { row, cb });
      });

      allCb.addEventListener('change', () => {
        const hide = !allCb.checked;
        layerIds.forEach((lid) => { if (hide) state.hidden.add(lid); else state.hidden.delete(lid); });
        saveHidden(); syncFilterUI(); applyVisibility();
      });
      state.catEls.push({ cb: allCb, layers: layerIds });

      sec.appendChild(list);
      els.filterList.appendChild(sec);
    });
  }

  function syncFilterUI() {
    state.layerEls.forEach(({ row, cb }, lid) => {
      const off = state.hidden.has(lid);
      cb.checked = !off;
      row.classList.toggle('is-off', off);
    });
    state.catEls.forEach(({ cb, layers }) => {
      const visible = layers.filter((l) => !state.hidden.has(l)).length;
      cb.checked = visible === layers.length;
      cb.indeterminate = visible > 0 && visible < layers.length;
    });
    els.toggleAll.classList.toggle('is-disabled', state.hidden.size === 0);
  }

  function applyVisibility() {
    let shown = 0;
    els.markers.querySelectorAll('.marker').forEach((node) => {
      const off = state.hidden.has(node.dataset.layer);
      node.classList.toggle('is-hidden', off);
      if (!off) shown += 1;
    });
    els.shownStat.textContent = `显示 ${shown} / ${state.markerCount} 个标记`;
  }

  /* ---------------- 标记渲染 ---------------- */
  function renderMarkers() {
    const data = state.data;
    els.markers.innerHTML = '';
    const order = new Map();
    (data.categories || []).forEach((cat) => {
      (cat.layers || []).forEach((lid) => { if (!order.has(lid)) order.set(lid, order.size); });
    });
    const frag = document.createDocumentFragment();

    data.markers.forEach((m, idx) => {
      const layer = data.layers[m.l] || { label: m.l, color: '#9aa3b2' };
      const node = el('button', 'marker');
      node.type = 'button';
      node.dataset.layer = m.l;
      node.dataset.idx = String(idx);
      node.style.left = (m.x * 100).toFixed(3) + '%';
      node.style.top = (m.y * 100).toFixed(3) + '%';
      node.style.setProperty('--size', (LAYER_SIZE[m.l] || 22) + 'px');
      node.style.setProperty('--layer', layer.color || '#9aa3b2');
      node.style.zIndex = String(100 + (order.get(m.l) || 0));
      node.setAttribute('aria-label', (NAME_ZH[m.n] || layer.labelZh || layer.label || m.l));

      const iconSrc = m.icon || layer.icon || '';
      if (iconSrc) {
        const img = el('img');
        img.src = iconSrc; img.alt = ''; img.draggable = false;
        img.addEventListener('error', () => node.classList.add('icon-missing'));
        node.appendChild(img);
        node.appendChild(el('span', 'marker-dot'));
      } else {
        node.classList.add('is-dot');
        node.appendChild(el('span', 'marker-dot'));
      }

      if (state.hidden.has(m.l)) node.classList.add('is-hidden');
      frag.appendChild(node);
    });
    els.markers.appendChild(frag);
  }

  /* ---------------- 悬浮提示 ---------------- */
  function showTooltip(node, e) {
    const idx = Number(node.dataset.idx);
    const m = state.data.markers[idx];
    if (!m) return;
    const layer = state.data.layers[m.l] || {};
    const layerZh = layer.labelZh || layer.label || m.l;
    const layerEn = layer.labelEn || layer.label || '';
    const rawName = m.n || '';
    const nameZh = NAME_ZH[rawName] || rawName || layerZh;
    const asciiName = rawName && /^[\x00-\x7f]+$/.test(rawName) ? rawName : '';
    const nameEn = asciiName || layerEn;

    const tt = els.tooltip;
    tt.innerHTML = '';
    tt.append(el('div', 'tt-name', nameZh));
    if (nameEn && nameEn !== nameZh) tt.append(el('div', 'tt-sub', nameEn));

    const meta = el('div', 'tt-meta');
    const dot = el('span', 'tt-dot');
    dot.style.background = layer.color || '#9aa3b2';
    meta.append(dot, el('span', null, layerZh));
    if (Array.isArray(m.v) && m.v.length) {
      meta.append(el('span', 'tt-tag', '难度 ' + m.v.join(' / ')));
    }
    meta.append(el('span', null, `(${(m.x * 100).toFixed(1)}%, ${(m.y * 100).toFixed(1)}%)`));
    tt.append(meta);

    tt.hidden = false;
    state.activeMarker = node;
    positionTooltip(e);
  }

  function positionTooltip(e) {
    const tt = els.tooltip;
    if (tt.hidden) return;
    const sr = els.stage.getBoundingClientRect();
    const tw = tt.offsetWidth;
    const th = tt.offsetHeight;
    let x = e.clientX - sr.left + 16;
    let y = e.clientY - sr.top + 16;
    if (x + tw > sr.width - 8) x = e.clientX - sr.left - tw - 16;
    if (y + th > sr.height - 8) y = e.clientY - sr.top - th - 16;
    tt.style.left = Math.max(8, x) + 'px';
    tt.style.top = Math.max(8, y) + 'px';
  }

  function hideTooltip() {
    els.tooltip.hidden = true;
    state.activeMarker = null;
  }

  init();
})();

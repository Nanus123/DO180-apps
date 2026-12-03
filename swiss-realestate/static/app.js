'use strict';

(() => {
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const nf = new Intl.NumberFormat('de-CH', { maximumFractionDigits: 0 });
  const chf = (n) => (n == null ? '–' : `CHF ${nf.format(n)}`);
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const safeUrl = (u) => (/^https?:\/\//i.test(u || '') ? u : null);
  const icon = (id, cls = 'icon') => `<svg class="${cls}" aria-hidden="true"><use href="#${id}"/></svg>`;

  const ROOMS = [1, 1.5, 2, 2.5, 3, 3.5, 4, 4.5, 5, 5.5, 6, 6.5, 7];
  const MULTI = ['features', 'cantons', 'transit_types', 'sources'];
  const BOOLS = ['hide_swap', 'lake_view', 'deal_only'];
  const TRANSIT_ICON = { train: 'i-train', tram: 'i-tram', bus: 'i-bus', ship: 'i-ship', cableway: 'i-train' };
  const TRANSIT_SHORT = { train: 'Zug', tram: 'Tram', bus: 'Bus', ship: 'Schiff', cableway: 'Bergbahn' };
  const MAP_COLORS = { good: '#16a34a', fair: '#64748b', high: '#ea580c' };

  const state = {
    offer: 'rent', estOffer: 'rent', page: 1, mode: 'list', meta: null, featureLabels: {},
    map: null, layer: null, reqId: 0, mapReqId: 0, metaLoaded: false,
  };
  const form = $('#filters');
  const sortSelect = $('select[name="sort"]');
  const dialog = $('#detail');

  async function api(path, opts = {}) {
    const res = await fetch(path, opts);
    if (!res.ok) {
      let msg = `${res.status} ${res.statusText}`;
      try {
        const body = await res.json();
        if (body.detail) msg = typeof body.detail === 'string' ? body.detail : body.detail.map((d) => d.msg).join(', ');
      } catch (_) { /* ignore */ }
      throw new Error(msg);
    }
    return res.json();
  }

  // ---------- helpers for rendering ----------
  const devText = (d) => `${d > 0 ? '+' : d < 0 ? '−' : '±'}${Math.abs(Math.round(d))} %`;
  const devLabel = { good: 'Unter Marktwert', fair: 'Marktgerecht', high: 'Über Marktwert' };
  const hue = (s) => { let h = 0; for (const c of s || '') h = (h * 31 + c.charCodeAt(0)) % 360; return h; };
  const perUnit = (offer) => (offer === 'rent' ? '/ Mt.' : '');

  function factsLine(it) {
    const parts = [];
    if (it.rooms) parts.push(`${it.rooms} Zi.`);
    if (it.area_m2) parts.push(`${nf.format(it.area_m2)} m²`);
    if (it.floor != null) parts.push(it.floor === 0 ? 'EG' : it.floor < 0 ? 'UG' : `${it.floor}. OG`);
    return parts.join(' · ');
  }
  function addrLine(it) {
    const place = [it.zip, it.city].filter(Boolean).join(' ');
    return [it.street, place].filter(Boolean).join(', ') + (it.canton ? ` (${it.canton})` : '');
  }
  function transitLine(t) {
    if (!t || t.distance_m == null) return '';
    const types = t.types || [];
    const main = types.find((x) => x !== 'bus') || types[0] || 'bus';
    const labels = types.map((x) => TRANSIT_SHORT[x] || x).join(' / ') || 'ÖV';
    const travel = t.travel_time_hub_min != null
      ? ` · ${t.travel_time_hub_min === 0 ? 'im Zentrum' : `${t.travel_time_hub_min} Min. bis ${esc(t.hub || 'Zentrum')}`}` : '';
    return `${icon(TRANSIT_ICON[main] || 'i-bus')}<span>${esc(labels)} · ${nf.format(t.distance_m)} m${travel}</span>`;
  }
  function sourceLabels(it) {
    const labels = [it.source_label, ...(it.also_on || []).map((a) => a.source_label)];
    return [...new Set(labels)];
  }

  // ---------- filters ----------
  function fillRoomSelects() {
    const opts = (first) => `<option value="">${first}</option>` + ROOMS.map((r) => `<option value="${r}">${r}</option>`).join('');
    form.rooms_min.innerHTML = opts('von');
    form.rooms_max.innerHTML = opts('bis');
    $('#e-rooms').innerHTML = ROOMS.map((r) => `<option value="${r}"${r === 3.5 ? ' selected' : ''}>${r}</option>`).join('');
  }

  function checkedValues(name, root = form) {
    return $$(`input[name="${name}"]:checked`, root).map((i) => i.value);
  }

  function renderStaticFilters(meta) {
    state.featureLabels = Object.fromEntries(meta.features.map((f) => [f.key, f.label]));
    const featureChecks = (name) => meta.features.map((f) =>
      `<label class="check"><input type="checkbox" name="${name}" value="${f.key}">${esc(f.label)}</label>`).join('');
    $('#feature-list').innerHTML = featureChecks('features');
    $('#e-features').innerHTML = featureChecks('features');
    const transitChips = meta.transit_types.filter((t) => t.key !== 'cableway').map((t) =>
      `<label class="chip-toggle"><input type="checkbox" name="transit_types" value="${t.key}"><span>${esc(TRANSIT_SHORT[t.key] || t.label)}</span></label>`).join('');
    $('#transit-types').innerHTML = transitChips;
    $('#e-transit-types').innerHTML = transitChips;
  }

  function renderDynamicFilters(meta) {
    const selCantons = new Set(checkedValues('cantons'));
    const selSources = new Set(checkedValues('sources'));
    $('#canton-list').innerHTML = meta.cantons.map((c) =>
      `<label class="chip-toggle" title="${esc(c.name)} (${c.count})"><input type="checkbox" name="cantons" value="${c.code}"${selCantons.has(c.code) ? ' checked' : ''}><span>${c.code}</span></label>`).join('');
    $('#source-list').innerHTML = meta.sources.map((s) =>
      `<label class="check"><input type="checkbox" name="sources" value="${esc(s.name)}"${selSources.has(s.name) ? ' checked' : ''}>${esc(s.label)}<span class="count">${nf.format(s.count)}</span></label>`).join('')
      || '<span class="addr">Keine Quellen</span>';
    $('#swap-count').textContent = meta.swap_count ? `${nf.format(meta.swap_count)} erkannt` : '';
    $('#demo-banner').hidden = !meta.demo_mode;
    const stats = [[nf.format(meta.total || 0), meta.total === 1 ? 'Inserat' : 'Inserate'],
      [meta.sources.length, meta.sources.length === 1 ? 'Plattform' : 'Plattformen'],
      [meta.cantons.length, 'Kantone']];
    $('#hero-stats').innerHTML = stats.map(([v, l]) => `<span><b>${v}</b> ${l}</span>`).join('');
  }

  async function loadMeta() {
    const meta = await api(`/api/meta?offer_type=${state.offer}`);
    state.meta = meta;
    if (!state.metaLoaded) {
      renderStaticFilters(meta);
      state.metaLoaded = true;
    }
    renderDynamicFilters(meta);
  }

  function filterParams() {
    const p = new URLSearchParams({ offer_type: state.offer });
    const fd = new FormData(form);
    for (const [k, v] of fd.entries()) {
      if (v === '' || MULTI.includes(k) || BOOLS.includes(k)) continue;
      p.set(k, String(v).trim());
    }
    for (const k of MULTI) {
      const vals = checkedValues(k);
      if (vals.length) p.set(k, vals.join(','));
    }
    if (form.lake_view.checked) p.set('lake_view', 'true');
    if (form.deal_only.checked) p.set('deal_only', 'true');
    p.set('hide_swap', form.hide_swap.checked ? 'true' : 'false');
    if (sortSelect.value && sortSelect.value !== 'newest') p.set('sort', sortSelect.value); else p.delete('sort');
    return p;
  }

  function applyParams(params) {
    for (const [k, v] of params.entries()) {
      if (MULTI.includes(k)) {
        const vals = new Set(v.split(','));
        $$(`input[name="${k}"]`, form).forEach((i) => { i.checked = vals.has(i.value); });
      } else if (BOOLS.includes(k)) {
        form[k].checked = v === 'true';
      } else if (k === 'sort') {
        sortSelect.value = v;
      } else if (form.elements.namedItem(k) && k !== 'offer_type') {
        form.elements.namedItem(k).value = v;
      }
    }
  }

  function setPriceInputs() {
    const rent = state.offer === 'rent';
    $('#price-label').textContent = rent ? 'Miete pro Monat (CHF)' : 'Kaufpreis (CHF)';
    for (const name of ['price_min', 'price_max']) {
      form[name].step = rent ? 100 : 50000;
    }
  }

  // ---------- search ----------
  let debounce;
  const scheduleSearch = () => { clearTimeout(debounce); debounce = setTimeout(() => runSearch(true), 280); };

  async function runSearch(reset = true) {
    const id = ++state.reqId;
    if (reset) state.page = 1;
    const p = filterParams();
    history.replaceState(null, '', `?${p}${location.hash}`);
    p.set('page', state.page);
    p.set('page_size', 24);
    $('#results').classList.add('loading');
    if (reset && !$('#cards').children.length) $('#cards').innerHTML = skeletonCards();
    try {
      const data = await api(`/api/listings?${p}`);
      if (id !== state.reqId) return;
      renderHead(data);
      renderCards(data.items, !reset);
      $('#load-more').hidden = state.mode === 'map' || state.page * data.page_size >= data.total;
      if (reset && state.mode === 'map') loadMap();
    } catch (err) {
      if (id === state.reqId) $('#cards').innerHTML = `<div class="empty error">Fehler beim Laden: ${esc(err.message)}</div>`;
    } finally {
      if (id === state.reqId) $('#results').classList.remove('loading');
    }
  }

  function renderHead(data) {
    const noun = state.offer === 'rent' ? (data.total === 1 ? 'Mietwohnung' : 'Mietwohnungen') : (data.total === 1 ? 'Kaufobjekt' : 'Kaufobjekte');
    $('#result-count').textContent = `${nf.format(data.total)} ${noun}`;
    const s = data.stats || {};
    const chips = [];
    if (s.median_price != null) chips.push(`Median <b>${chf(s.median_price)}</b>`);
    if (s.median_price_m2 != null) chips.push(`<b>${chf(s.median_price_m2)}</b> / m²`);
    if (s.below_market_pct != null) chips.push(`<b>${s.below_market_pct} %</b> unter Marktwert`);
    $('#stats').innerHTML = chips.map((c) => `<span class="stat">${c}</span>`).join('');
  }

  function skeletonCards(n = 6) {
    const one = `<article class="card skeleton" aria-hidden="true"><div class="sk sk-media"></div><div class="card-body">
      <div class="sk sk-line" style="width:45%;height:22px"></div><div class="sk sk-line" style="width:70%"></div>
      <div class="sk sk-line" style="width:90%"></div><div class="sk sk-line" style="width:60%"></div></div></article>`;
    return one.repeat(n);
  }

  function cardHTML(it, i = 0) {
    const pred = it.prediction;
    const cls = pred ? pred.rating : null;
    const media = safeUrl(it.image_url)
      ? `<img src="${esc(it.image_url)}" alt="" loading="lazy">`
      : `<div class="ph">${icon('i-home')}<span>${esc(it.city || '')}</span></div>`;
    const tags = [];
    if (it.is_swap) tags.push(`<span class="tag swap">Tauschwohnung</span>`);
    if (it.lake_view) tags.push(`<span class="tag lake">${icon('i-wave')} Seesicht</span>`);
    if (it.is_temporary) tags.push(`<span class="tag">Befristet</span>`);
    const feats = it.features || [];
    feats.slice(0, 4).forEach((f) => tags.push(`<span class="tag">${esc(state.featureLabels[f] || f)}</span>`));
    if (feats.length > 4) tags.push(`<span class="tag">+${feats.length - 4}</span>`);
    return `
      <article class="card" tabindex="0" data-id="${esc(it.id)}" aria-label="${esc(it.title)}" style="--i:${Math.min(i, 12)}">
        <div class="card-media" style="--hue:${hue(it.city)}">
          ${media}
          <div class="media-badges">${sourceLabels(it).map((l) => `<span class="src">${esc(l)}</span>`).join('')}</div>
          ${cls && cls !== 'fair' ? `<span class="deal ${cls}">${devLabel[cls]}</span>` : ''}
        </div>
        <div class="card-body">
          <div class="price-row"><span class="price">${chf(it.price)}</span><span class="per">${perUnit(it.offer_type)}</span></div>
          ${pred ? `<div class="ai-row">${icon('i-spark')} KI-Schätzung ${chf(pred.price)} <span class="dev ${cls}">${devText(pred.deviation_pct)}</span></div>` : ''}
          <h3>${esc(it.title)}</h3>
          <div class="facts">${esc(factsLine(it))}</div>
          <div class="addr">${esc(addrLine(it))}</div>
          <div class="tags">${tags.join('')}</div>
          ${it.transit && it.transit.distance_m != null ? `<div class="transit">${transitLine(it.transit)}</div>` : ''}
        </div>
      </article>`;
  }

  function renderCards(items, append) {
    const box = $('#cards');
    if (!append && !items.length) {
      box.innerHTML = `<div class="empty"><b>Keine Wohnungen gefunden.</b><br>Passe die Filter an oder vergrössere den Umkreis.</div>`;
      return;
    }
    const html = items.map(cardHTML).join('');
    if (append) box.insertAdjacentHTML('beforeend', html); else box.innerHTML = html;
  }

  // ---------- detail ----------
  function rangeHTML(pred, actual) {
    if (!pred || pred.low == null) return '';
    const values = [pred.low, pred.high, pred.price, actual].filter((v) => v != null);
    const lo = Math.min(...values); const hi = Math.max(...values);
    const pad = (hi - lo) * 0.18 || hi * 0.1;
    const min = lo - pad; const max = hi + pad;
    const pos = (v) => ((v - min) / (max - min)) * 100;
    return `
      <div class="range" role="img" aria-label="KI-Preisspanne ${chf(pred.low)} bis ${chf(pred.high)}">
        <div class="track"></div>
        <div class="band" style="left:${pos(pred.low)}%;width:${pos(pred.high) - pos(pred.low)}%"></div>
        <div class="mark" style="left:${pos(pred.price)}%"></div>
        <div class="lbl top" style="left:${pos(pred.price)}%">KI ${chf(pred.price)}</div>
        ${actual != null ? `<div class="pin" style="left:${pos(actual)}%"></div><div class="lbl bottom" style="left:${pos(actual)}%">Inserat ${chf(actual)}</div>` : ''}
      </div>`;
  }

  function analysisHTML(it) {
    const pred = it.prediction;
    if (!pred) return '<div class="analysis"><div class="sub">Für dieses Inserat gibt es keine verlässliche KI-Schätzung: Fläche oder Zimmerzahl sind ungewöhnlich oder fehlen, oder das Modell ist noch nicht trainiert.</div></div>';
    const cls = pred.rating || 'fair';
    return `
      <div class="analysis">
        <div>
          <div class="sub">${icon('i-spark')} KI-Marktwert</div>
          <div class="big">${chf(pred.price)} <span class="per">${perUnit(it.offer_type)}</span></div>
          <div class="sub">80-%-Spanne ${chf(pred.low)} – ${chf(pred.high)}</div>
          <div style="margin-top:6px"><span class="dev ${cls}">${devText(pred.deviation_pct)} · ${devLabel[cls]}</span></div>
        </div>
        ${rangeHTML(pred, it.price)}
      </div>`;
  }

  async function openDetail(id) {
    let it;
    try {
      it = await api(`/api/listings/${encodeURIComponent(id)}`);
    } catch (err) {
      alert(`Inserat konnte nicht geladen werden: ${err.message}`);
      return;
    }
    const facts = [
      ['Preis', `${chf(it.price)} ${perUnit(it.offer_type)}`],
      ['Zimmer', it.rooms ?? '–'],
      ['Wohnfläche', it.area_m2 ? `${nf.format(it.area_m2)} m²` : '–'],
      ['Preis / m²', it.price_m2 ? chf(it.price_m2) : '–'],
      ['Stockwerk', it.floor == null ? '–' : it.floor === 0 ? 'Erdgeschoss' : `${it.floor}. OG`],
      ['Baujahr', it.year_built ?? '–'],
    ];
    const t = it.transit || {};
    const transit = t.distance_m != null ? `
      <div class="d-section"><h3>ÖV-Anbindung</h3>
        <div class="d-grid">
          <div class="fact"><span>Nächste Haltestelle</span><b>${esc(t.station || '–')}</b></div>
          <div class="fact"><span>Distanz</span><b>${nf.format(t.distance_m)} m</b></div>
          <div class="fact"><span>Verkehrsmittel</span><b>${esc((t.types || []).map((x) => TRANSIT_SHORT[x] || x).join(', ') || '–')}</b></div>
          <div class="fact"><span>Reisezeit ${esc(t.hub ? `nach ${t.hub}` : 'ins Zentrum')}</span><b>${t.travel_time_hub_min != null ? `${t.travel_time_hub_min} Min.` : '–'}</b></div>
        </div></div>` : '';
    const platforms = [{ source_label: it.source_label, url: it.url, price: it.price }, ...(it.also_on || [])];
    const tags = [];
    if (it.is_swap) tags.push('<span class="tag swap">Tauschwohnung</span>');
    if (it.lake_view) tags.push(`<span class="tag lake">${icon('i-wave')} Seesicht</span>`);
    if (it.is_temporary) tags.push('<span class="tag">Befristet</span>');
    if (it.is_demo) tags.push('<span class="tag">Demo-Inserat</span>');

    dialog.innerHTML = `
      <div class="d-head">
        <div>
          <div class="tags" style="margin-bottom:6px">${tags.join('')}</div>
          <h2 id="detail-title">${esc(it.title)}</h2>
          <div class="addr">${esc(addrLine(it))}</div>
        </div>
        <button class="close" type="button" aria-label="Schliessen" data-close>×</button>
      </div>
      <div class="d-body">
        ${analysisHTML(it)}
        <div class="d-grid">${facts.map(([k, v]) => `<div class="fact"><span>${k}</span><b>${esc(v)}</b></div>`).join('')}</div>
        ${(it.features || []).length ? `<div class="d-section"><h3>Ausstattung</h3><div class="tags">${it.features.map((f) => `<span class="tag">${esc(state.featureLabels[f] || f)}</span>`).join('')}</div></div>` : ''}
        ${transit}
        <div class="d-section"><h3>Beschreibung</h3><p class="d-desc">${esc(it.description || '–')}</p></div>
        <div class="d-section"><h3>Inseriert auf ${platforms.length > 1 ? `(${platforms.length} Plattformen)` : ''}</h3>
          <ul class="platform-list">${platforms.map((p) => `
            <li><b>${esc(p.source_label)}</b><span>${chf(p.price)}</span>
              ${safeUrl(p.url) ? `<a href="${esc(p.url)}" target="_blank" rel="noopener noreferrer">Zum Inserat ↗</a>` : '<span class="addr">kein Link (Demo)</span>'}
            </li>`).join('')}
          </ul>
        </div>
      </div>`;
    dialog.showModal();
    dialog.scrollTop = 0;
  }

  dialog.addEventListener('click', (e) => {
    if (e.target === dialog || e.target.closest('[data-close]')) dialog.close();
  });

  // ---------- map ----------
  function initMap() {
    if (state.map) return;
    state.map = L.map('map', { preferCanvas: true }).setView([46.8, 8.23], 8);
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 18, attribution: '&copy; OpenStreetMap-Mitwirkende',
    }).addTo(state.map);
    state.layer = L.layerGroup().addTo(state.map);
    state.map.on('popupopen', (e) => {
      const btn = e.popup.getElement().querySelector('[data-open]');
      if (btn) btn.addEventListener('click', () => openDetail(btn.dataset.open));
    });
  }

  async function loadMap() {
    if (!window.L) {
      $('#map').innerHTML = '<div class="empty">Die Karte konnte nicht geladen werden (Kartenbibliothek nicht erreichbar).</div>';
      return;
    }
    initMap();
    const id = ++state.mapReqId;
    const { points } = await api(`/api/map?${filterParams()}`);
    if (id !== state.mapReqId) return;
    state.layer.clearLayers();
    const bounds = [];
    for (const pt of points) {
      const cls = pt.rating || 'fair';
      L.circleMarker([pt.lat, pt.lon], { radius: 6, color: '#ffffff', weight: 1, fillColor: MAP_COLORS[cls], fillOpacity: 0.9 })
        .bindPopup(`<b>${chf(pt.price)}</b><br>${pt.rooms ?? '?'} Zi. · ${pt.area_m2 ?? '?'} m² · ${esc(pt.city || '')}`
          + `${pt.deviation_pct != null ? `<br>KI: ${devText(pt.deviation_pct)} (${devLabel[cls]})` : ''}`
          + `<br><button class="link-btn" type="button" data-open="${esc(pt.id)}">Details ansehen</button>`)
        .addTo(state.layer);
      bounds.push([pt.lat, pt.lon]);
    }
    setTimeout(() => {
      state.map.invalidateSize();
      if (bounds.length) state.map.fitBounds(bounds, { padding: [30, 30], maxZoom: 14 });
    }, 30);
  }

  function setMode(mode) {
    state.mode = mode;
    $$('#view-toggle button').forEach((b) => b.classList.toggle('active', b.dataset.mode === mode));
    $('#map-wrap').hidden = mode !== 'map';
    $('#cards').hidden = mode === 'map';
    if (mode === 'map') { $('#load-more').hidden = true; loadMap(); } else { runSearch(true); }
  }

  // ---------- estimate ----------
  function renderEstimate(r, req) {
    const unit = req.offer_type === 'rent' ? '/ Mt.' : '';
    const pred = { price: r.price, low: r.low, high: r.high };
    $('#estimate-result').innerHTML = `
      <div class="sub">${icon('i-spark')} Geschätzter Marktwert · ${esc(r.location.city)} (${esc(r.location.canton || '–')})</div>
      <div class="big">${chf(r.price)} <span class="per">${unit}</span></div>
      <div class="sub">80-%-Spanne ${chf(r.low)} – ${chf(r.high)} · ${chf(r.price_m2)} pro m²</div>
      ${r.warning ? `<p class="addr error">Achtung, unsichere Schätzung: ${esc(r.warning)}.</p>` : ''}
      <div style="margin:18px 0 6px">${rangeHTML(pred, null)}</div>
      <p class="addr">Modell trainiert auf ${nf.format(r.model.n_samples || 0)} Inseraten; durchschnittliche Abweichung im Test ±${r.model.mape_pct ?? '–'} %.</p>
      <h2 style="margin-top:18px">Vergleichbare Angebote in der Nähe</h2>
      <div class="comp-list">${(r.comparables || []).map((c) => `
        <div class="comp" tabindex="0" data-id="${esc(c.id)}">
          <b>${chf(c.price)} <span class="per">${unit}</span></b>
          <span class="addr comp-right">${c.distance_km != null ? `${c.distance_km} km entfernt` : ''}</span>
          <span>${esc(factsLine(c))}${c.lake_view ? ' · Seesicht' : ''}</span>
          <span class="addr comp-right">${esc(c.source_label)}</span>
          <span class="addr comp-addr">${esc(addrLine(c))}</span>
        </div>`).join('') || '<p class="addr">Keine vergleichbaren Inserate gefunden.</p>'}
      </div>`;
  }

  $('#estimate-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const f = e.currentTarget;
    const fd = new FormData(f);
    const body = {
      offer_type: state.estOffer,
      location: String(fd.get('location') || '').trim(),
      rooms: Number(fd.get('rooms')),
      area_m2: Number(fd.get('area_m2')),
      features: fd.getAll('features'),
      transit_types: fd.getAll('transit_types'),
      lake_view: f.lake_view.checked,
    };
    for (const k of ['floor', 'year_built', 'transit_distance_m', 'travel_time_hub_min']) {
      const v = fd.get(k);
      if (v !== null && v !== '') body[k] = Number(v);
    }
    const btn = f.querySelector('button[type="submit"]');
    btn.disabled = true;
    try {
      renderEstimate(await api('/api/predict', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      }), body);
    } catch (err) {
      $('#estimate-result').innerHTML = `<p class="placeholder-note error">${esc(err.message)}</p>`;
    } finally {
      btn.disabled = false;
    }
  });

  // ---------- model ----------
  async function loadModel() {
    const box = $('#model-panels');
    try {
      const { models } = await api('/api/model');
      box.innerHTML = ['rent', 'buy'].map((type) => {
        const m = models[type];
        const title = type === 'rent' ? 'Mietpreis-Modell' : 'Kaufpreis-Modell';
        if (!m) return `<section class="panel"><h2>${title}</h2><p class="addr">Noch nicht trainiert (zu wenige Daten).</p></section>`;
        const x = m.metrics;
        const metric = (label, value) => `<div class="metric"><span>${label}</span><b>${value}</b></div>`;
        return `
          <section class="panel">
            <h2>${title}</h2>
            <div class="metrics">
              ${metric('Trainingsdaten', nf.format(x.n_samples))}
              ${metric('Ø Abweichung', chf(x.mae_chf))}
              ${metric('Ø Abweichung %', `${x.mape_pct} %`)}
              ${metric('R²', x.r2)}
              ${metric('Treffer 80-%-Spanne', `${x.interval_coverage_pct} %`)}
            </div>
            <h2>Was den Preis bestimmt</h2>
            <div class="bars">${(m.importances || []).map((imp) => `
              <div class="bar"><span>${esc(imp.label)}</span>
                <div class="track"><div class="fill" style="width:${Math.max(2, imp.share * 100 / m.importances[0].share)}%"></div></div>
                <span class="val">${(imp.share * 100).toFixed(1)} %</span></div>`).join('')}
            </div>
            <p class="addr" style="margin-top:12px">Trainiert am ${new Date(m.trained_at).toLocaleString('de-CH')}</p>
          </section>`;
      }).join('');
    } catch (err) {
      box.innerHTML = `<section class="panel error">${esc(err.message)}</section>`;
    }
  }

  $('#refresh-btn').addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    const headers = { 'Content-Type': 'application/json' };
    if (state.meta && state.meta.refresh_protected) {
      const token = prompt('Admin-Token:');
      if (!token) return;
      headers['X-Admin-Token'] = token;
    }
    btn.disabled = true;
    $('#refresh-status').textContent = 'Lade Daten und trainiere … das kann einen Moment dauern.';
    try {
      const stats = await api('/api/admin/refresh', { method: 'POST', headers, body: '{}' });
      const n = Object.values(stats.sources || {}).reduce((a, s) => a + (s.stored || 0), 0);
      $('#refresh-status').textContent = `Fertig: ${nf.format(n)} Inserate, ${nf.format(stats.dedup?.duplicates || 0)} Duplikate zusammengeführt.`;
      await Promise.all([loadMeta(), loadModel()]);
      runSearch(true);
    } catch (err) {
      $('#refresh-status').textContent = `Fehler: ${err.message}`;
    } finally {
      btn.disabled = false;
    }
  });

  // ---------- navigation ----------
  const VIEWS = { suche: 'search', schaetzen: 'estimate', modell: 'model' };
  function showView(view) {
    for (const v of ['search', 'estimate', 'model']) $(`#view-${v}`).hidden = v !== view;
    $$('.tab').forEach((t) => t.classList.toggle('active', t.dataset.view === view));
    $('#offer-toggle').style.visibility = view === 'search' ? 'visible' : 'hidden';
    if (view === 'model') loadModel();
    if (view === 'search' && state.mode === 'map' && state.map) setTimeout(() => state.map.invalidateSize(), 30);
  }
  window.addEventListener('hashchange', () => showView(VIEWS[location.hash.slice(1)] || 'search'));

  async function setOffer(offer) {
    state.offer = offer;
    $$('[data-offer-group] button').forEach((b) => b.classList.toggle('active', b.dataset.offer === offer));
    form.price_min.value = '';
    form.price_max.value = '';
    setPriceInputs();
    await loadMeta();
    runSearch(true);
  }

  // ---------- events ----------
  $$('[data-offer-group] button').forEach((b) => b.addEventListener('click', () => {
    if (b.dataset.offer !== state.offer) setOffer(b.dataset.offer);
  }));
  $$('#est-offer button').forEach((b) => b.addEventListener('click', () => {
    state.estOffer = b.dataset.offer;
    $$('#est-offer button').forEach((x) => x.classList.toggle('active', x === b));
  }));
  $$('#view-toggle button').forEach((b) => b.addEventListener('click', () => setMode(b.dataset.mode)));
  // Hero quick search drives the location filter.
  $('#quick-search').addEventListener('submit', (e) => {
    e.preventDefault();
    form.location.value = $('#quick-location').value.trim();
    runSearch(true);
    $('#results').scrollIntoView({ behavior: 'smooth', block: 'start' });
  });
  form.location.addEventListener('input', () => { $('#quick-location').value = form.location.value; });
  form.addEventListener('input', scheduleSearch);
  form.addEventListener('submit', (e) => { e.preventDefault(); runSearch(true); });
  form.addEventListener('reset', () => setTimeout(() => runSearch(true), 0));
  sortSelect.addEventListener('change', () => runSearch(true));
  $('#load-more').addEventListener('click', () => { state.page += 1; runSearch(false); });

  const openCard = (e) => {
    const card = e.target.closest('.card, .comp');
    if (card) openDetail(card.dataset.id);
  };
  $('#cards').addEventListener('click', openCard);
  $('#estimate-result').addEventListener('click', openCard);
  for (const el of [$('#cards'), $('#estimate-result')]) {
    el.addEventListener('keydown', (e) => { if (e.key === 'Enter') openCard(e); });
  }

  const toggleFilters = (open) => {
    form.classList.toggle('open', open);
    $('#scrim').hidden = !open;
  };
  $('#open-filters').addEventListener('click', () => toggleFilters(true));
  $('#scrim').addEventListener('click', () => toggleFilters(false));

  // ---------- init ----------
  async function init() {
    fillRoomSelects();
    const params = new URLSearchParams(location.search);
    if (params.get('offer_type') === 'buy') {
      state.offer = 'buy';
      $$('[data-offer-group] button').forEach((b) => b.classList.toggle('active', b.dataset.offer === 'buy'));
    }
    setPriceInputs();
    try {
      const [, locs] = await Promise.all([loadMeta(), api('/api/locations')]);
      $('#locations').innerHTML = locs.locations.map((l) => `<option value="${esc(l.name)}">${esc(l.zip || '')} · ${esc(l.canton || '')}</option>`).join('');
    } catch (err) {
      $('#cards').innerHTML = `<div class="empty error">Server nicht erreichbar: ${esc(err.message)}</div>`;
      return;
    }
    applyParams(params);
    $('#quick-location').value = form.location.value;
    showView(VIEWS[location.hash.slice(1)] || 'search');
    runSearch(true);
  }

  init();
})();

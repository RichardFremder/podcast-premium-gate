/* Événements Timeline Story — alimenté par la base Notion « Événements ».
   Utilisé par index.html (5 événements, mise en page « à la une ») et evenements.html (liste complète). */
(function () {
  var EVENTS_DB = '439011abd129804cb342fa099e3eec6d'; // base Notion « Événements »

  var TAG_COLORS = {
    'colloque': '#f5b316',
    'fiction': '#e0457b',
    'nouveau podcast': '#22c48a',
    'signature': '#9b7bff',
    'partenariat': '#3fa9f5'
  };
  var MOIS = ['janv.', 'févr.', 'mars', 'avr.', 'mai', 'juin', 'juil.', 'août', 'sept.', 'oct.', 'nov.', 'déc.'];

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function txt(p) {
    if (!p) return '';
    var arr = p.title || p.rich_text;
    return arr ? arr.map(function (t) { return t.plain_text; }).join('') : '';
  }

  function parse(item) {
    var p = item.properties || {};
    var dateProp = p['Date'] || p['Date mise en ligne radio'];
    var start = dateProp && dateProp.date ? dateProp.date.start : '';
    var image = '';
    if (p.Image) {
      if (p.Image.url) image = p.Image.url;
      else if (p.Image.files && p.Image.files[0]) {
        var f = p.Image.files[0];
        image = f.file ? f.file.url : (f.external ? f.external.url : '');
      }
    }
    var type = '';
    if (p.Tag) type = p.Tag.select ? p.Tag.select.name : txt(p.Tag);
    return {
      id: item.id,
      titre: txt(p.Titre) || 'Sans titre',
      desc: txt(p.Description),
      type: type,
      lieu: txt(p.Lieu),
      partenaire: txt(p.Partenaire),
      lien: p.Lien && p.Lien.url ? p.Lien.url : '',
      image: image,
      start: start,
      visible: !p.Visible || p.Visible.checkbox === true,
      une: !!(p['À la une'] && p['À la une'].checkbox)
    };
  }

  function today() {
    var d = new Date();
    return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  }

  // À venir d'abord (du plus proche au plus lointain), puis les passés (du plus récent au plus ancien).
  function order(list) {
    var t = today();
    var up = list.filter(function (e) { return e.start && e.start.slice(0, 10) >= t; })
      .sort(function (a, b) { return a.start < b.start ? -1 : 1; });
    var nodate = list.filter(function (e) { return !e.start; });
    var past = list.filter(function (e) { return e.start && e.start.slice(0, 10) < t; })
      .sort(function (a, b) { return a.start < b.start ? 1 : -1; });
    up.concat(nodate).concat(past).forEach(function (e) { e.past = !!(e.start && e.start.slice(0, 10) < t); });
    return up.concat(nodate).concat(past);
  }

  function card(e, big) {
    var color = TAG_COLORS[(e.type || '').toLowerCase()] || '#166bf5';
    var d = e.start ? new Date(e.start.slice(0, 10) + 'T12:00:00') : null;
    var href = e.lien || '/evenements.html';
    var ext = e.lien && !/^\//.test(e.lien) && e.lien.indexOf(location.host) === -1;
    var meta = [e.lieu, big ? '' : e.partenaire].filter(Boolean).join(' · ');
    return '<a class="evt-card' + (big ? ' big' : '') + (e.past ? ' past' : '') + '" href="' + esc(href) + '"' +
        (ext ? ' target="_blank" rel="noopener"' : '') + '>' +
      (e.image ? '<img src="' + esc(e.image) + '" alt="' + esc(e.titre) + '" loading="lazy">' : '') +
      '<div class="evt-ov"></div>' +
      (e.type ? '<div class="evt-tag"><i style="background:' + color + '"></i>' + esc(e.type) + '</div>' : '') +
      (d ? '<div class="evt-date"><b>' + String(d.getDate()).padStart(2, '0') + '</b><span>' + MOIS[d.getMonth()] + '</span></div>' : '') +
      '<div class="evt-lbl">' +
        (meta ? '<div class="evt-meta">' + esc(meta) + '</div>' : '') +
        '<div class="evt-title">' + esc(e.titre) + '</div>' +
        (big && e.desc ? '<div class="evt-desc">' + esc(e.desc.length > 220 ? e.desc.slice(0, 220).trim() + '…' : e.desc) + '</div>' : '') +
        (big && e.partenaire ? '<div class="evt-partner">En partenariat avec ' + esc(e.partenaire) + '</div>' : '') +
        (big && e.lien ? '<span class="evt-cta">' + (e.past ? 'Revivre l\'événement →' : 'En savoir plus →') + '</span>' : '') +
      '</div></a>';
  }

  function renderHome(grid, list) {
    var items = list.slice(0, 5);
    // L'événement « À la une » à venir passe en premier (grand format), sinon le prochain événement.
    var une = list.filter(function (e) { return e.une && !e.past; })[0] || list.filter(function (e) { return e.une; })[0];
    if (une) items = [une].concat(list.filter(function (e) { return e !== une; })).slice(0, 5);
    var n = items.length;
    grid.className = 'evt-grid n' + n;
    var bigFirst = (n === 3 || n === 5);
    grid.innerHTML = items.map(function (e, i) { return card(e, bigFirst && i === 0); }).join('');
  }

  function renderList(grid, list) {
    grid.className = 'evt-grid list';
    grid.innerHTML = list.length ? list.map(function (e) { return card(e, false); }).join('')
      : '<div class="evt-empty">Aucun événement pour le moment</div>';
  }

  async function load() {
    var all = [], cursor = null, guard = 0;
    do {
      var res = await fetch('/api/notion?db=' + EVENTS_DB + (cursor ? '&cursor=' + cursor : ''));
      var data = await res.json();
      (data.results || []).forEach(function (it) { all.push(parse(it)); });
      cursor = data.has_more ? data.next_cursor : null;
    } while (cursor && ++guard < 10);
    return order(all.filter(function (e) { return e.visible; }));
  }

  function filters(el, list, onPick) {
    if (!el) return;
    var types = [];
    list.forEach(function (e) { if (e.type && types.indexOf(e.type) === -1) types.push(e.type); });
    if (types.length < 2) { el.style.display = 'none'; return; }
    el.innerHTML = ['Tout'].concat(types).map(function (t, i) {
      return '<button type="button" class="evt-chip' + (i === 0 ? ' on' : '') + '" data-type="' + esc(t) + '">' + esc(t) + '</button>';
    }).join('');
    el.addEventListener('click', function (ev) {
      var b = ev.target.closest('.evt-chip'); if (!b) return;
      el.querySelectorAll('.evt-chip').forEach(function (c) { c.classList.toggle('on', c === b); });
      var t = b.getAttribute('data-type');
      onPick(t === 'Tout' ? list : list.filter(function (e) { return e.type === t; }));
    });
  }

  window.initEvenements = async function (opts) {
    var section = document.getElementById(opts.section);
    var grid = document.getElementById(opts.grid);
    var filt = document.getElementById(opts.filters);
    try {
      var list = await load();
      if (opts.mode === 'home') {
        if (!list.length) { if (section) section.style.display = 'none'; return; }
        if (section) section.style.display = '';
        renderHome(grid, list);
        filters(filt, list, function (l) { renderHome(grid, l); });
      } else {
        renderList(grid, list);
        filters(filt, list, function (l) { renderList(grid, l); });
      }
    } catch (e) {
      console.log('Événements error:', e);
      if (opts.mode === 'home' && section) section.style.display = 'none';
    }
  };
})();

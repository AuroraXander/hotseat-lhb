/* HotSeat · 前端逻辑（原生 JS，无构建） */
(function () {
  'use strict';

  var S = {
    date: '', dates: [], rows: [], seats: [], flow: [],
    sel: '', force: 'all', style: 'all', q: '',
    alias: [], meta: null, ident: null, stats: null
  };

  function $(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function api(path, opt) {
    return fetch(path, opt).then(function (r) { return r.json(); });
  }
  function yi(v) {
    var n = Number(v || 0);
    if (Math.abs(n) >= 1e8) return (n / 1e8).toFixed(2) + '亿';
    return (n / 1e4).toFixed(0) + '万';
  }
  function yiShort(v) {
    var n = Number(v || 0);
    if (Math.abs(n) >= 1e8) return (n / 1e8).toFixed(2) + '亿';
    if (Math.abs(n) >= 1e4) return (n / 1e4).toFixed(0) + '万';
    return String(Math.round(n));
  }
  function clr(v) {
    var n = Number(v || 0);
    return n > 0 ? 'var(--up)' : (n < 0 ? 'var(--down)' : 'var(--neu)');
  }
  function pct(v) {
    if (v === null || v === undefined || v === '') return '—';
    var n = Number(v);
    return (n > 0 ? '+' : '') + n.toFixed(2) + '%';
  }
  function seatBase(name) { return String(name || '').replace(/#\d+$/, ''); }

  /* ---------- 风格 / 势力 筛选 ---------- */
  // 两个筛选都作用在「席位」上：命中席位的个股才留在左侧列表，
  // 列表的净买额也按命中席位重算，避免出现「筛了势力但票是别人的」这种假筛选。
  var FORCE_ORDER = ['一线游资', '新生代游资', '区域游资', '三班组', '量化打板', '量化', '机构',
                     '外资', '北向', '散户量化', '转债专户', 'ST专户', '未定性'];
  function forceRank(k) {
    var i = FORCE_ORDER.indexOf(k);
    return i < 0 ? FORCE_ORDER.length : i;
  }

  function FLT(x) {
    if (S.style !== 'all' && String(x.style_tag || '') !== S.style) return false;
    if (S.force !== 'all' && String(x.force_tag || '') !== S.force) return false;
    return true;
  }
  function isFiltered() { return S.style !== 'all' || S.force !== 'all'; }

  /** 命中席位的个股聚合（code -> 净买额），没筛选时返回 null 表示不过滤 */
  function matchAgg() {
    if (!isFiltered()) return null;
    var agg = {};
    S.seats.forEach(function (s) {
      if (!FLT(s)) return;
      agg[s.code] = (agg[s.code] || 0) + Number(s.net || 0);
    });
    return agg;
  }

  /** 筛选状态下的汇总：N 席 / M 人 / 买 X / 卖 Y */
  function filterSummary() {
    if (!isFiltered()) return '';
    var seats = S.seats.filter(FLT);
    var buy = 0, sell = 0, names = {};
    seats.forEach(function (s) {
      var v = Math.abs(Number(s.net || 0));
      if (s.side === 'buy') buy += v; else sell += v;
      if (s.alias) names[s.alias] = 1;
    });
    var label = S.force !== 'all' ? S.force : S.style;
    return '<span class="flt">' + esc(label) + ' · ' + seats.length + ' 席 · ' +
      Object.keys(names).length + ' 人 · 买 ' + yi(buy) + ' / 卖 ' + yi(sell) + '</span>';
  }

  /* ---------------- 初始化 ---------------- */
  function boot() {
    // 支持 ?force=三班组&style=量化T0 直接带筛选进页面，方便存书签/分享
    try {
      var qs = new URLSearchParams(location.search);
      if (qs.get('force')) S.force = qs.get('force');
      if (qs.get('style')) S.style = qs.get('style');
      if (qs.get('date')) S.date = qs.get('date');
    } catch (e) {}
    bindUI();
    loadMeta().then(function () {
      return loadAlias();
    }).then(function () {
      return loadDay(S.date);
    }).then(function () {
      var hash = (location.hash || '').replace('#', '');
      if (hash) {
        var hb = document.querySelector('button[data-tab="' + hash + '"]');
        if (hb) hb.click();
      }
    });
  }

  function loadMeta() {
    return api('/api/meta').then(function (d) {
      if (!d.ok) return;
      S.meta = d;
      S.dates = d.dates || [];
      S.date = S.date || (S.dates[0] || '');
      var sel = $('dateSel');
      sel.innerHTML = (S.dates.length ? S.dates : ['']).map(function (x) {
        return '<option value="' + x + '">' + (x || '无数据') + '</option>';
      }).join('');
      sel.value = S.date;
      var fs = $('forceSel');
      fs.innerHTML = '<option value="all">全部势力</option>' +
        (d.force_tags || []).slice().sort(function (a, b) {
          var r = forceRank(a) - forceRank(b);
          return r !== 0 ? r : (a < b ? -1 : 1);
        }).map(function (x) {
          return '<option value="' + esc(x) + '">' + esc(x) + '</option>';
        }).join('');
      fs.value = S.force;
      var ss = $('styleSel');
      ss.innerHTML = '<option value="all">全部风格</option>' +
        (d.style_tags || []).map(function (x) {
          return '<option value="' + esc(x) + '">' + esc(x) + '</option>';
        }).join('');
      ss.value = S.style;
      var nf = $('newForce');
      nf.innerHTML = (d.force_tags || []).map(function (x) {
        return '<option value="' + esc(x) + '">' + esc(x) + '</option>';
      }).join('');
      $('meta').textContent = '别名 ' + d.alias_count + ' 席 · 最近抓取 ' +
        (d.last_fetched || '—');
    });
  }

  function loadDay(date) {
    if (!date) {
      $('list').innerHTML = '<div class="empty">还没有数据<br><br>' +
        '点右上角「补 5 日」抓一批回来</div>';
      return Promise.resolve();
    }
    return api('/api/lhb?date=' + date).then(function (d) {
      if (!d.ok) return;
      S.date = d.date;
      S.rows = d.rows || [];
      S.seats = d.seats || [];
      S.flow = d.flow || [];
      S.dates = d.dates || S.dates;
      S.ident = null;
      var agg0 = matchAgg();
      if (S.rows.length && (!S.sel || (agg0 && !agg0[S.sel]))) {
        var first = S.rows.filter(function (r) { return !agg0 || agg0[r.code]; })[0];
        S.sel = first ? first.code : '';
      }
      renderAll();
    });
  }

  /** 筛选变化：选中票可能已被筛掉，自动跳到第一只命中票，并联动所有视图 */
  function onFilterChange() {
    var agg = matchAgg();
    if (agg && !agg[S.sel]) {
      var first = S.rows.filter(function (r) { return agg[r.code]; })[0];
      S.sel = first ? first.code : '';
    }
    renderAll();
    if (S.stats) renderStats(S.stats);
    if (S.ident) renderIdent();
  }

  function uniqCodes() {
    var set = {};
    S.rows.forEach(function (r) { set[r.code] = 1; });
    return Object.keys(set).length;
  }

  function renderAll() {
    renderList();
    renderDetail();
    renderFlow();
    renderKpi();
    $('listStat').innerHTML = filterSummary();
    $('meta').textContent = S.meta ? ('别名 ' + S.meta.alias_count + ' 席 · 最近抓取 ' +
      (S.meta.last_fetched || '—')) : '';
  }

  /** 顶部指标带：一眼看当日体量，替代挤在卡头里的灰字 */
  function renderKpi() {
    var known = 0, names = {};
    S.seats.forEach(function (s) {
      if (s.known) { known++; if (s.alias) names[s.alias] = 1; }
    });
    var total = S.seats.length;
    var net = S.rows.reduce(function (a, r) { return a + Number(r.net_buy_yi || 0); }, 0);
    var cov = total ? (known * 100 / total) : 0;
    var cls = net >= 0 ? 'up' : 'down';
    var head = net >= 0 ? '+' : '';
    var html =
      '<div class="k"><i>当日净买入</i><b class="' + cls + '">' + head + net.toFixed(2) +
        '<u>亿</u></b></div>' +
      '<div class="k"><i>上榜个股</i><b>' + uniqCodes() + '<u>只</u></b></div>' +
      '<div class="k"><i>席位识别率</i><b class="gold">' + cov.toFixed(0) +
        '<u>%</u></b></div>' +
      '<div class="k"><i>识别出游资</i><b class="cy">' + Object.keys(names).length +
        '<u>路</u></b></div>';
    $('kpiBar').innerHTML = html;
  }

  /* ---------------- 列表 ---------------- */
  function forcesOf(code) {
    var set = {};
    S.seats.forEach(function (s) {
      if (s.code === code && s.force_tag) set[s.force_tag] = 1;
    });
    return Object.keys(set);
  }

  function aliasesOf(code, agg) {
    var seen = {}, out = [];
    S.seats.forEach(function (s) {
      if (s.code === code && s.alias && s.match_by !== 'rule' && !seen[s.alias]) {
        if (agg && !FLT(s)) return;   // 筛选时只显示命中势力的名字
        seen[s.alias] = 1; out.push(s.alias);
      }
    });
    return out;
  }

  /** 关键词命中席位：返回 {code: ['陈小群', '银河大连黄河路']}；游资名优先，其次营业部短名 */
  function seatHitMap(q) {
    var map = {};
    if (!q) return map;
    S.seats.forEach(function (s) {
      var al = (s.alias || '').toLowerCase();
      var nm = (s.seat_name || '').toLowerCase();
      var label = '';
      if (al && al.indexOf(q) >= 0) label = s.alias;
      else if (nm && nm.indexOf(q) >= 0) label = shortSeat(s.seat_name);
      if (!label) return;
      if (!map[s.code]) map[s.code] = [];
      if (map[s.code].indexOf(label) < 0 && map[s.code].length < 8) map[s.code].push(label);
    });
    return map;
  }

  function renderList() {
    var box = $('list');
    var q = S.q.trim().toLowerCase();
    var agg = matchAgg();
    var seatHit = seatHitMap(q);
    // 一只票可能因多条上榜原因重复出现，列表按代码合并
    var seenCode = {};
    var rows = S.rows.filter(function (r) {
      if (seenCode[r.code]) return false;
      seenCode[r.code] = 1;
      if (q) {
        var bySelf = r.code.indexOf(q) >= 0 || (r.name || '').toLowerCase().indexOf(q) >= 0;
        if (!bySelf && !seatHit[r.code]) return false;
      }
      if (agg) return !!agg[r.code];
      return true;
    });
    // 有筛选时按命中席位的净买额排序，金额用筛后的口径显示
    if (agg) {
      rows = rows.slice().sort(function (a, b) {
        return Math.abs(agg[b.code] || 0) - Math.abs(agg[a.code] || 0);
      });
    }
    if (!rows.length) {
      box.innerHTML = '<div class="empty">' + (q
        ? '当天没有匹配「' + esc(S.q.trim()) + '」的票或席位'
        : '该筛选下没有票') + '</div>';
      return;
    }
    box.innerHTML = rows.map(function (r) {
      var n = agg ? Number(agg[r.code] || 0) : Number(r.net_buy_yi || 0) * 1e8;
      var tags = '<span class="st" style="color:' + clr(n) + ';border-color:' +
        (n >= 0 ? '#5a2e2e' : '#265a44') + '">' + (n > 0 ? '+' : '') + yi(n) + '</span>';
      if (r.change_pct != null) {
        tags += '<span class="st" style="color:' + clr(r.change_pct) + '">' + pct(r.change_pct) + '</span>';
      }
      var who = aliasesOf(r.code, agg);
      /* 搜索命中名号时把它顶到前面，否则被 slice(0,2) 截掉，看不出为什么这只票被搜出来 */
      if (q && seatHit[r.code] && who.length) {
        who = who.slice().sort(function (a, b) {
          return (seatHit[r.code].indexOf(a) >= 0 ? 0 : 1) - (seatHit[r.code].indexOf(b) >= 0 ? 0 : 1);
        });
      }
      if (who.length) {
        tags += '<span class="st" style="color:#e8c766;border-color:#6b5522">' +
          esc(who.slice(0, 2).join('·')) + '</span>';
      }
      // 关键词命中的是席位/游资而不是票本身时，标出来是哪一路（已有的名号标签不重复打）
      var hit = seatHit[r.code];
      var bySelf = q && (r.code.indexOf(q) >= 0 || (r.name || '').toLowerCase().indexOf(q) >= 0);
      if (hit && !bySelf && who.slice(0, 2).join('·').toLowerCase().indexOf(q) < 0) {
        tags += '<span class="st" style="color:#9fb8ff;border-color:#2f4a7a">' +
          esc(hit.slice(0, 1).join('')) + ' 席</span>';
      }
      return '<div class="item' + (r.code === S.sel ? ' on' : '') + '" data-code="' + esc(r.code) + '"' +
        ' title="' + esc(r.reason || '') + '">' +
        '<div class="nm">' + esc(r.name) + '<i>' + esc(r.code) + '</i></div>' +
        '<div class="tags">' + tags + '</div></div>';
    }).join('');
  }

  /* ---------------- 详情 ---------------- */
  /** 营业部全称压成「券商·网点」：宽度省一半，认人更快，全称留在 title 里 */
  function shortSeat(n) {
    var s = String(n || '').replace(/股份有限公司|有限责任公司|有限公司/g, '')
      .replace(/证券营业部$|营业部$/, '');
    var m = s.match(/^(.{2,8}?)证券(.+)$/);
    return m ? (m[1] + '·' + m[2]) : s;
  }

  function seatNameCell(s) {
    var raw = String(s.seat_name || '');
    var base = seatBase(raw);
    var m = raw.match(/^(.*?)#(\d+)$/);
    var nm = m ? esc(shortSeat(m[1])) + '<i>' + m[2] + '</i>' : esc(shortSeat(raw));
    var badge = '';
    // 结构席位（机构专用 / 北向 / 总部）名字本身就是结论，不用再挂徽章
    if (s.alias && s.match_by !== 'rule' && s.alias !== base && s.alias !== raw.split('#')[0]) {
      var c = s.polarity === 1 ? '#ffd97a' : (s.polarity === -1 ? '#7fd8a8' : '#93a2b4');
      badge = '<span class="badge" style="color:' + c + '">' + esc(s.alias) + '</span>';
    }
    // 战绩角标：这个席位历史上榜后 T+1 平均溢价 / 赔率
    var prem = '';
    if (s.prem && s.prem.d1 != null) {
      prem = '<span class="prem" title="近 60 日 ' + s.prem.times + ' 次上榜 · T+1 均溢 ' +
        s.prem.d1 + '% · 赔率 ' + (s.prem.ratio == null ? '—' : s.prem.ratio) + '">' +
        'T+1 ' + (s.prem.d1 > 0 ? '+' : '') + s.prem.d1.toFixed(1) + '%</span>';
    }
    var tl = [];
    if (s.force_tag && s.force_tag !== s.alias) tl.push(s.force_tag);
    var tag = (tl.length && tl[0] !== s.alias)
      ? '<span style="font-size:10px;color:#5f6878;margin-left:4px">' +
        esc(tl.join('·')) + '</span>' : '';
    // 筛选状态下，不命中筛选的席位淡化，一眼看出这只票里哪些是「你筛的那路人」
    var dim = (isFiltered() && !FLT(s)) ? ' dim' : '';
    return '<span class="nm3 ' + (s.alias ? 'known' : 'unknown') + dim +
      '" title="' + esc(raw) + '"><span class="nmtxt">' +
      badge + nm + tag + '</span>' + prem + '</span>';
  }

  function seatRow(s) {
    var amt = Number(s.amount || 0), net = Number(s.net || 0);
    var buyA = null, sellA = null;
    if (amt > 0) {
      if (s.side === 'sell') { sellA = amt; buyA = amt + net; }
      else { buyA = amt; sellA = amt - net; }
    }
    function cell(v, color) {
      return '<span class="v" style="color:' + (v == null ? '#5f6878' : color) + '">' +
        (v == null ? '—' : yi(v)) + '</span>';
    }
    return '<div class="seatrow">' + seatNameCell(s) +
      cell(buyA, 'var(--up)') + cell(sellA, 'var(--down)') + cell(net, clr(net)) + '</div>';
  }

  function seatHead() {
    return '<div class="seathdr"><span>席位</span><span>买入</span><span>卖出</span>' +
      '<span>净买</span></div>';
  }

  function renderDetail() {
    var box = $('detail');
    var d = null;
    for (var i = 0; i < S.rows.length; i++) {
      if (S.rows[i].code === S.sel) { d = S.rows[i]; break; }
    }
    if (!d) { box.innerHTML = '<div class="empty">左侧选择一只票</div>'; return; }

    var buys = S.seats.filter(function (s) { return s.code === d.code && s.side === 'buy'; })
      .sort(function (a, b) { return Number(b.net) - Number(a.net); });
    var sells = S.seats.filter(function (s) { return s.code === d.code && s.side === 'sell'; })
      .sort(function (a, b) { return Number(a.net) - Number(b.net); });
    var n = Number(d.net_buy_yi || 0);

    box.innerHTML =
      '<div class="hd"><div>' +
        '<div class="nm">' + esc(d.name) + '<i>' + esc(d.code) + '</i></div>' +
        '<div class="sub">' + esc(d.reason || '—') + '</div></div>' +
        '<span class="cov" style="color:' + clr(n) + '">净买 ' + (n > 0 ? '+' : '') +
        n.toFixed(2) + '亿</span></div>' +
      '<div class="kv">' +
        kv('涨幅', pct(d.change_pct), clr(d.change_pct)) +
        kv('成交额', d.amount_yi == null ? '—' : d.amount_yi + '亿', '#cfd6e2') +
        kv('换手', d.turnover == null ? '—' : Number(d.turnover).toFixed(2) + '%', '#cfd6e2') +
        kv('T+1', pct(d.d1), clr(d.d1)) +
        kv('T+2', pct(d.d2), clr(d.d2)) +
        kv('T+5', pct(d.d5), clr(d.d5)) +
      '</div>' +
      '<div class="seatgrid">' +
        '<div class="seatcol"><div class="cap b">买入席位前 ' + buys.length + '</div>' +
          seatHead() + (buys.length ? buys.map(seatRow).join('') :
            '<div class="note">无数据</div>') + '</div>' +
        '<div class="seatcol"><div class="cap s">卖出席位前 ' + sells.length + '</div>' +
          seatHead() + (sells.length ? sells.map(seatRow).join('') :
            '<div class="note">无数据</div>') + '</div>' +
      '</div>' +
      '<div class="note" style="margin-top:auto">未标注的席位 = 还没进别名库。' +
        '去下面「一键识别」批量认领，认完当天这张票立刻会显示是谁。</div>';
  }

  function kv(k, v, c) {
    return '<div><div class="k">' + k + '</div><div class="v" style="color:' +
      (c || '#cfd6e2') + '">' + v + '</div></div>';
  }

  /* ---------------- 资金流向 ---------------- */
  function renderFlow() {
    var box = $('flowBody');
    if (!S.flow.length) {
      box.innerHTML = '<div class="empty">当日还没有已识别的游资席位<br><br>' +
        '先去「一键识别」把席位认领掉</div>';
      return;
    }
    box.innerHTML = S.flow.filter(function (f) {
      if (S.force !== 'all' && String(f.force_tag || '') !== S.force) return false;
      if (S.style !== 'all' && String(f.style_tag || '') !== S.style) return false;
      return true;
    }).map(function (f) {
      var n = Number(f.net || 0);
      return '<div class="flow-card"><div class="h"><b>' + esc(f.alias) + '</b>' +
        '<span class="pill y">' + esc(f.force_tag || '未定性') + '</span>' +
        '<span style="color:' + clr(n) + '">' + (n > 0 ? '+' : '') + yi(n) + '</span></div>' +
        '<div class="c">' + (f.codes || []).map(function (c) {
          return '<span title="' + esc(c.code) + '">' + esc(c.name || c.code) + ' ' +
            (Number(c.net) > 0 ? '+' : '') + yiShort(c.net) + '</span>';
        }).join('') + '</div></div>';
    }).join('');
  }

  /* ---------------- 一键识别 ---------------- */
  function runIdentify() {
    $('identBody').innerHTML = '<div class="hint">识别中…</div>';
    api('/api/identify?date=' + (S.date || '')).then(function (d) {
      if (!d.ok) { $('identBody').innerHTML = '<div class="hint">识别失败</div>'; return; }
      S.ident = d;
      renderIdent();
    });
  }

  function renderIdent() {
    var d = S.ident || { hits: [], pending: [], auto: [], summary: {} };
    var sm = d.summary || {};
    $('identBadge').textContent = (sm.alias_count || 0) || '';
    $('identStat').textContent = '当日席位 ' + (sm.total || 0) + ' · 已认人 ' + (sm.known || 0) +
      '（' + (sm.coverage || 0) + '%）· 待认领池 ' + (d.pending || []).length;

    var html = '';
    if (d.auto && d.auto.length) {
      html += '<div class="ident-top"><b style="font-size:12px">今日已识别 ' + d.auto.length +
        ' 路资金</b><span class="hint" style="margin:0">（含结构席位规则命中）</span></div>' +
        '<div class="flow-grid" style="margin-bottom:14px">' +
        d.auto.filter(function (a) {
          if (S.force !== 'all' && String(a.force_tag || '') !== S.force) return false;
          if (S.style !== 'all' && String(a.style_tag || '') !== S.style) return false;
          return true;
        }).slice(0, 24).map(function (a) {
          return '<div class="flow-card"><div class="h">' +
            '<b>' + esc(a.alias) + '</b>' +
            '<span class="pill y">' + esc(a.force_tag) + '</span>' +
            '<span style="color:' + clr(a.net) + '">' + (Number(a.net) > 0 ? '+' : '') +
            yi(a.net) + '</span></div>' +
            '<div class="c"><span>' + a.count + ' 席</span>' +
            (a.match_by === 'rule' ? '<span>规则</span>' : '<span>' + esc(a.match_by || 'alias') + '</span>') +
            '</div></div>';
        }).join('') + '</div>';
    }

    if (d.hits && d.hits.length) {
      html += '<div class="ident-top"><b style="font-size:12px">模糊匹配到（建议采纳）</b>' +
        '<span class="sp"></span><button class="btn gold mini" id="btnAdoptAll">全部采纳</button></div>' +
        '<table class="tbl"><thead><tr><th>席位</th><th>建议归属</th><th>方式</th>' +
        '<th class="num">置信</th><th class="num">上榜</th><th></th></tr></thead><tbody>' +
        d.hits.map(function (h, i) {
          return '<tr><td>' + esc(h.seat_name) + '</td>' +
            '<td><span class="badge" style="color:#ffd97a">' + esc(h.guess.alias) + '</span>' +
            '<span class="pill">' + esc(h.guess.force_tag || '') + '</span></td>' +
            '<td><span class="pill g">' + esc(h.guess.how) + '</span></td>' +
            '<td class="num">' + h.guess.score.toFixed(2) + '</td>' +
            '<td class="num">' + h.times + '</td>' +
            '<td class="num"><button class="btn mini" data-adopt="' + i + '">采纳</button></td></tr>';
        }).join('') + '</tbody></table>';
    }

    if (d.pending && d.pending.length) {
      html += '<div class="ident-top" style="margin-top:14px"><b style="font-size:12px">' +
        '待认领（跨日累计，按累计成交金额排序）</b>' +
        '<span class="hint" style="margin:0">金额大的先认，别让大资金藏在长尾里；认完历史与未来自动打标</span></div>' +
        '<table class="tbl"><thead><tr><th>席位</th><th class="num">上榜</th>' +
        '<th class="num">累计成交</th><th class="num">单笔最大</th>' +
        '<th class="num">累计净买</th><th>近期个股</th><th>命名</th></tr></thead><tbody>' +
        d.pending.slice(0, 120).map(function (p, i) {
          var hot = (p.maxnet || 0) >= 5e7;
          return '<tr><td title="' + esc(p.seat_name) + '">' +
            (hot ? '<span style="color:#ff6b60;margin-right:4px">●</span>' : '') +
            esc(shortSeat(p.seat_name)) + '</td>' +
            '<td class="num">' + p.times + '</td>' +
            '<td class="num" style="color:#cfd6e2">' + yi(p.amt || 0) + '</td>' +
            '<td class="num" style="color:' + (hot ? '#ff6b60' : '#93a2b4') + '">' +
              yi(p.maxnet || 0) + '</td>' +
            '<td class="num" style="color:' + clr(p.net) + '">' + yi(p.net) + '</td>' +
            '<td style="color:#8a93a3;font-family:var(--mono);font-size:11px">' +
            (p.codes || []).slice(0, 5).join(' ') + '</td>' +
            '<td><input placeholder="游资名号" data-name="' + i + '" style="width:96px;height:24px">' +
            '<button class="btn mini" data-claim="' + i + '">确认</button></td></tr>';
        }).join('') + '</tbody></table>';
    }

    if (!html) html = '<div class="hint">当日席位全部已标注，没有需要处理的</div>';
    $('identBody').innerHTML = html;

    var all = $('btnAdoptAll');
    if (all) all.onclick = function () { adopt(d.hits); };
    Array.prototype.forEach.call($('identBody').querySelectorAll('[data-adopt]'), function (b) {
      b.onclick = function () {
        adopt([d.hits[Number(b.getAttribute('data-adopt'))]]);
      };
    });
    Array.prototype.forEach.call($('identBody').querySelectorAll('[data-claim]'), function (b) {
      b.onclick = function () {
        var i = Number(b.getAttribute('data-claim'));
        var inp = $('identBody').querySelector('[data-name="' + i + '"]');
        var alias = (inp.value || '').trim();
        if (!alias) { inp.focus(); return; }
        var p = d.pending[i];
        postAlias([{ seat_name: p.seat_name, alias: alias, polarity: 1,
                     force_tag: $('newForce').value || '未定性' }]);
      };
    });
  }

  function adopt(hits) {
    var items = hits.map(function (h) {
      return { seat_name: h.seat_name, alias: h.guess.alias, tier: 2 };
    });
    postAlias(items);
  }

  function postAlias(items) {
    api('/api/alias', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ items: items })
    }).then(function (r) {
      if (!r.ok) { alert('保存失败：' + (r.error || '')); return; }
      return loadMeta().then(loadAlias).then(function () {
        return loadDay(S.date);
      }).then(runIdentify);
    });
  }

  /* ---------------- 席位画像 ---------------- */
  function loadStats() {
    $('statsBody').innerHTML = '<div class="hint">统计中…</div>';
    api('/api/stats?days=60').then(function (d) {
      if (!d.ok) { $('statsBody').innerHTML = '<div class="hint">统计失败</div>'; return; }
      S.stats = d;
      renderStats(d);
    });
  }

  function statTable(title, arr, color, dim) {
    if (!arr.length) {
      return '<div class="stat-t">' + title + '</div><div class="hint" style="margin:0 0 10px">该分组暂无样本</div>';
    }
    return '<div class="stat-t" style="color:' + color + '">' + title +
      '（' + arr.length + '）</div>' +
      '<table class="tbl"><thead><tr>' +
      '<th>席位</th><th>风格 / 势力</th><th class="num">上榜</th>' +
      '<th class="num">T+1均溢</th><th class="num">T+2均溢</th>' +
      '<th class="num">均盈</th><th class="num">均亏</th>' +
      '<th class="num">赔率</th><th class="num">单次最大</th></tr></thead><tbody>' +
      arr.map(function (it) {
        var r = it.pl_ratio;
        var rc = r == null ? '#8a93a3' : (r >= 2 ? '#ffd97a' : (r >= 1 ? '#cfd6e2' : '#3ec98a'));
        return '<tr>' +
          '<td style="color:' + (dim ? '#93a2b4' : '#ffd97a') + '">' + esc(it.alias) + '</td>' +
          '<td style="color:#8a93a3;font-size:10.5px;white-space:nowrap">' +
            esc((it.style_tag || '—') + (it.force_tag ? ' / ' + it.force_tag : '')) + '</td>' +
          '<td class="num">' + it.occurrences + '</td>' +
          '<td class="num" style="color:' + clr(it.avg_d1) + '">' + pct(it.avg_d1) + '</td>' +
          '<td class="num" style="color:' + clr(it.avg_d2) + '">' + pct(it.avg_d2) + '</td>' +
          '<td class="num" style="color:var(--up)">' + pct(it.avg_win_d1) + '</td>' +
          '<td class="num" style="color:var(--down)">' + pct(it.avg_loss_d1) + '</td>' +
          '<td class="num" style="color:' + rc + ';font-weight:600">' +
            (r == null ? '—' : r.toFixed(2)) + '</td>' +
          '<td class="num" style="color:var(--up)">' + pct(it.max_gain_d1) + '</td>' +
          '</tr>';
      }).join('') + '</tbody></table>';
  }

  function renderStats(d) {
    var pos = (d.items || []).filter(FLT);
    var neu = (d.neutral || []).filter(FLT);
    var rev = (d.reverse || []).filter(FLT);

    // 筛选时的加权 T+1：按上榜次数加权，比算术平均更贴近真实体感
    var extra = '';
    if (isFiltered()) {
      var all = pos.concat(neu, rev);
      var occ = 0, w = 0, acc = 0;
      all.forEach(function (x) {
        var o = Number(x.occurrences || 0);
        occ += o;
        if (x.avg_d1 != null) { acc += Number(x.avg_d1) * o; w += o; }
      });
      extra = '<div class="flt-bar">筛选「' + esc(S.force !== 'all' ? S.force : S.style) + '」：' +
        all.length + ' 个席位 · 上榜 ' + occ + ' 次 · 加权 T+1 ' +
        (w ? pct(acc / w) : '—') + '</div>';
    }

    $('statsBody').innerHTML = extra +
      (pos.length || !isFiltered() ? statTable('正向游资（参与加权）', pos, '#ffd97a', false) : '') +
      (neu.length || !isFiltered() ? statTable('中性席位（只记资金面，不加分不扣分）', neu, '#93a2b4', true) : '') +
      (rev.length || !isFiltered() ? statTable('散户 / 量化（反向参考）', rev, '#7fd8a8', true) : '') +
      (isFiltered() && !pos.length && !neu.length && !rev.length
        ? '<div class="hint">该势力/风格在 60 日窗口内没有买入样本</div>' : '');
  }

  /* ---------------- 别名库 ---------------- */
  function loadAlias() {
    return api('/api/alias').then(function (d) {
      if (!d.ok) return;
      S.alias = d.items || [];
      renderAlias();
    });
  }

  function renderAlias() {
    var q = ($('aliasSearch').value || '').trim().toLowerCase();
    var pol = $('aliasPol').value;
    var rows = S.alias.filter(function (a) {
      if (pol !== 'all' && String(a.polarity) !== pol) return false;
      if (q && ((a.seat_name || '').toLowerCase().indexOf(q) < 0 &&
        (a.alias || '').toLowerCase().indexOf(q) < 0)) return false;
      return true;
    });
    $('aliasStat').textContent = '共 ' + S.alias.length + ' 席 · 当前显示 ' + rows.length;
    $('aliasBody').innerHTML = '<table class="tbl"><thead><tr><th>营业部</th>' +
      '<th>游资</th><th>势力</th><th>风格</th><th>极性</th><th></th></tr></thead><tbody>' +
      rows.map(function (a, i) {
        var pol2 = a.polarity === 1 ? '<span class="pill y">正向</span>' :
          (a.polarity === -1 ? '<span class="pill r">反向</span>' : '<span class="pill">中性</span>');
        return '<tr><td style="max-width:520px;overflow:hidden;text-overflow:ellipsis;' +
          'white-space:nowrap" title="' + esc(a.seat_name) + '">' + esc(a.seat_name) +
          (a.verified ? '' : ' <span class="pill">待核</span>') + '</td>' +
          '<td style="color:#ffd97a">' + esc(a.alias) + '</td>' +
          '<td style="color:#8a93a3">' + esc(a.force_tag || '') + '</td>' +
          '<td style="color:#8a93a3">' + esc(a.style_tag || '') + '</td>' +
          '<td>' + pol2 + '</td>' +
          '<td class="num"><button class="btn mini" data-del="' + esc(a.seat_name) + '">删</button></td>' +
          '</tr>';
      }).join('') + '</tbody></table>';

    Array.prototype.forEach.call($('aliasBody').querySelectorAll('[data-del]'), function (b) {
      b.onclick = function () {
        var seat = b.getAttribute('data-del');
        if (!confirm('删除后该席位历史标注也会一起清掉，确定？\n' + seat)) return;
        api('/api/alias/delete', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ seat_name: seat })
        }).then(function () {
          return loadMeta().then(loadAlias).then(function () { return loadDay(S.date); });
        });
      };
    });
  }

  /* ---------------- UI 绑定 ---------------- */
  function bindUI() {
    $('dateSel').onchange = function () { S.date = this.value; loadDay(S.date); };
    $('search').oninput = function () {
      S.q = this.value;
      renderList();
      // 搜到只剩一只票时直接选中，省一次点击
      var items = $('list').querySelectorAll('.item');
      if (items.length === 1) {
        S.sel = items[0].getAttribute('data-code');
        renderList();
        renderDetail();
      }
    };
    $('forceSel').onchange = function () { S.force = this.value; onFilterChange(); };
    $('styleSel').onchange = function () { S.style = this.value; onFilterChange(); };

    $('list').onclick = function (e) {
      var el = e.target.closest ? e.target.closest('.item') : null;
      if (!el) return;
      S.sel = el.getAttribute('data-code');
      renderList();
      renderDetail();
    };

    $('btnSync').onclick = function () { sync({ days: 1 }); };
    $('btnSync5').onclick = function () { sync({ days: 5 }); };

    $('tabbar').onclick = function (e) {
      var b = e.target.closest ? e.target.closest('button[data-tab]') : null;
      if (!b) return;
      var tab = b.getAttribute('data-tab');
      Array.prototype.forEach.call(this.querySelectorAll('button[data-tab]'), function (x) {
        x.classList.toggle('on', x === b);
      });
      ['ident', 'flow', 'stats', 'alias'].forEach(function (k) {
        $('pane-' + k).hidden = k !== tab;
      });
      if (tab === 'stats') loadStats();
      if (tab === 'alias') loadAlias();
      if (tab === 'ident') { if (S.ident) renderIdent(); else runIdentify(); }
    };

    $('btnIdentify').onclick = runIdentify;

    $('btnAddAlias').onclick = function () {
      var seat = ($('newSeat').value || '').trim();
      var alias = ($('newAlias').value || '').trim();
      if (!seat || !alias) { alert('营业部全称和游资名号都要填'); return; }
      postAlias([{ seat_name: seat, alias: alias,
                   force_tag: $('newForce').value,
                   polarity: Number($('newPol').value) }]);
      $('newSeat').value = ''; $('newAlias').value = '';
    };

    $('aliasSearch').oninput = renderAlias;
    $('aliasPol').onchange = renderAlias;

    $('btnExport').onclick = function () {
      api('/api/alias/export').then(function (d) {
        var blob = new Blob([JSON.stringify(d, null, 2)], { type: 'application/json' });
        var a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = 'hotseat-alias-' + new Date().toISOString().slice(0, 10) + '.json';
        a.click();
      });
    };
    $('btnImport').onclick = function () { $('fileImport').click(); };
    $('fileImport').onchange = function () {
      var f = this.files && this.files[0];
      if (!f) return;
      var fr = new FileReader();
      fr.onload = function () {
        try {
          var data = JSON.parse(fr.result);
          var items = data.items || data;
          if (!Array.isArray(items)) throw new Error('格式不对');
          api('/api/alias/import', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ items: items })
          }).then(function (r) {
            alert('导入完成：' + (r.saved || 0) + ' 条');
            loadMeta().then(loadAlias).then(function () { return loadDay(S.date); });
          });
        } catch (err) { alert('解析失败：' + err.message); }
      };
      fr.readAsText(f);
    };
  }

  function sync(body) {
    var btn = body.days > 1 ? $('btnSync5') : $('btnSync');
    btn.disabled = true;
    var old = btn.textContent;
    btn.textContent = '抓取中…';
    api('/api/sync', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    }).then(function (d) {
      btn.disabled = false;
      btn.textContent = old;
      if (d.errors && d.errors.length) {
        console.warn(d.errors);
        alert('部分日期失败：\n' + d.errors.slice(0, 4).join('\n'));
      }
      return loadMeta().then(function () { return loadDay(S.date || (d.dates || [])[0]); });
    }).catch(function (e) {
      btn.disabled = false;
      btn.textContent = old;
      alert('抓取失败：' + e);
    });
  }

  document.addEventListener('DOMContentLoaded', boot);
})();
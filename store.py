# -*- coding: utf-8 -*-
"""SQLite 存储层：写入榜单、席位打标、查询与一键识别。

三张表就够用：
  lhb_detail  当日上榜个股（一只票可能有多条 reason）
  lhb_seat    买五卖五席位（含买入额 / 卖出额 / 净额 / 标注结果）
  alias       席位 → 游资的映射表（可增删改，改完回刷历史）

为什么席位要拆号（`机构专用#1/#2`）
------------------------------------
「机构专用」是匿名席位，一天可能同时占买三、买四、买五三个位置。主键里含 seat_name，
同名会被后写的覆盖掉，页面就只剩一行。所以入库前按金额降序给同名的编上号，
保证「买五卖五」十个位置一个不少。展示层再把 `#n` 换成上标小字即可。
"""
import os
import re
import sqlite3
import threading
from datetime import datetime

import alias_seed
import config
import seat_norm

_lock = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS lhb_detail (
    trade_date TEXT NOT NULL,
    code       TEXT NOT NULL,
    name       TEXT DEFAULT '',
    reason     TEXT DEFAULT '',
    net_buy    REAL DEFAULT 0,
    buy_amt    REAL DEFAULT 0,
    sell_amt   REAL DEFAULT 0,
    amount     REAL,
    change_pct REAL,
    turnover   REAL,
    float_mv   REAL,
    d1  REAL, d2 REAL, d5 REAL, d10 REAL,
    fetched_at TEXT DEFAULT '',
    PRIMARY KEY (trade_date, code, reason)
);
CREATE TABLE IF NOT EXISTS lhb_seat (
    trade_date TEXT NOT NULL,
    code       TEXT NOT NULL,
    side       TEXT NOT NULL,
    seat_name  TEXT NOT NULL,
    amount     REAL DEFAULT 0,
    net        REAL DEFAULT 0,
    is_known   INTEGER DEFAULT 0,
    alias      TEXT DEFAULT '',
    polarity   INTEGER DEFAULT 0,
    style_tag  TEXT DEFAULT '',
    force_tag  TEXT DEFAULT '',
    match_by   TEXT DEFAULT '',
    fetched_at TEXT DEFAULT '',
    PRIMARY KEY (trade_date, code, side, seat_name)
);
CREATE TABLE IF NOT EXISTS alias (
    seat_name  TEXT PRIMARY KEY,
    alias      TEXT DEFAULT '',
    tier       INTEGER DEFAULT 2,
    polarity   INTEGER DEFAULT 0,
    verified   INTEGER DEFAULT 1,
    style_tag  TEXT DEFAULT '',
    force_tag  TEXT DEFAULT '',
    note       TEXT DEFAULT '',
    source     TEXT DEFAULT 'seed',
    updated_at TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_seat_date  ON lhb_seat(trade_date);
CREATE INDEX IF NOT EXISTS ix_seat_alias ON lhb_seat(alias, trade_date);
CREATE INDEX IF NOT EXISTS ix_detail_date ON lhb_detail(trade_date);
CREATE INDEX IF NOT EXISTS ix_detail_code ON lhb_detail(code, trade_date);
"""

# 交易所按「投资者类型」给的口径行，不是营业部席位：
# 认不出「是谁」是正常的，它们本来就不该出现在待认领池里。
NON_SEAT = {
    '自然人', '非自然人', '中小投资者', '其他自然人',
    '机构', '机构投资者', '其他', '沪股通专用', '深股通专用', '北向资金',
}


def now_str():
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def norm_date(v):
    if v in (None, ''):
        return None
    s = re.sub(r'[^0-9]', '', str(v))
    if len(s) != 8:
        raise ValueError('日期格式应为 YYYYMMDD')
    return s


def is_weekend(day):
    return datetime.strptime(day, '%Y%m%d').weekday() >= 5


def prepare_seats(seats):
    """同榜去重 + 同名拆号，保证十个位置不被主键撞掉。"""
    grouped = {}
    for s in seats or []:
        code = str(s.get('code') or '').strip()
        if not code:
            continue
        grouped.setdefault((code, str(s.get('side') or 'buy')), []).append(s)

    out = []
    for (code, side), rows in grouped.items():
        buckets = {}
        for r in rows:
            buckets.setdefault(str(r.get('reason') or ''), []).append(r)
        if len(buckets) > 1:
            # 一只票上多个榜单（如「日涨幅偏离 7%」+「连续三日 20%」）各有一套买五卖五，
            # 取当日口径（reason 不含「连续」）那一套；都没有就取行数最多的。
            def rank(item):
                reason, rs = item
                return (0 if '连续' in reason else 1, len(rs))
            rows = max(buckets.items(), key=rank)[1]

        by_seat = {}
        for r in rows:
            by_seat.setdefault(str(r.get('seat_name') or '').strip(), []).append(r)
        for seat, rs in by_seat.items():
            if not seat:
                continue
            if len(rs) == 1:
                out.append(rs[0])
                continue
            if len({round(float(x.get('amount') or 0), 2) for x in rs}) == 1:
                out.append(rs[0])                      # 完全重复，留一条
                continue
            rs = sorted(rs, key=lambda x: -float(x.get('amount') or 0))
            for i, x in enumerate(rs, 1):
                y = dict(x)
                y['seat_name'] = '%s#%d' % (seat, i)
                out.append(y)
    return out


def base_seat(name):
    """去掉拆号后缀，拿回真实营业部名。"""
    return re.sub(r'#\d+$', '', str(name or ''))


class Store:
    def __init__(self, db_path=None):
        self.path = db_path or config.DB_PATH
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.conn = sqlite3.connect(self.path, check_same_thread=False, timeout=15)
        self.conn.row_factory = sqlite3.Row
        try:
            self.conn.execute('PRAGMA journal_mode=WAL')
            self.conn.execute('PRAGMA synchronous=NORMAL')
        except sqlite3.DatabaseError:
            pass
        with _lock, self.conn:
            for stmt in SCHEMA.split(';'):
                if stmt.strip():
                    self.conn.execute(stmt)
        self._index = None
        self.seed()

    # ---------------- 种子 ----------------
    def seed(self):
        """写入内置席位库。

        alias_seed.py 是名录唯一权威源：种子条目每次启动按源覆盖
        （alias / tier / polarity / style_tag / force_tag / note），
        否则改了 alias_seed 里的势力归属，老库永远不生效。
        source 非 seed（用户手工录入或改过）的条目一律不动。
        """
        ts = now_str()
        added = 0
        with _lock, self.conn:
            for r in alias_seed.rows():
                cur = self.conn.execute(
                    'INSERT INTO alias (seat_name, alias, tier, polarity, verified,'
                    ' style_tag, force_tag, note, source, updated_at)'
                    ' VALUES (?,?,?,?,?,?,?,?,?,?)'
                    " ON CONFLICT(seat_name) DO UPDATE SET"
                    "  alias=excluded.alias, tier=excluded.tier, polarity=excluded.polarity,"
                    "  style_tag=excluded.style_tag, force_tag=excluded.force_tag,"
                    "  note=excluded.note, updated_at=excluded.updated_at"
                    " WHERE alias.source='seed'",
                    (r['seat_name'], r['alias'], r['tier'], r['polarity'], r['verified'],
                     r['style_tag'], r['force_tag'], r['note'], 'seed', ts))
                added += cur.rowcount
        self._index = None
        self.relabel()
        return added

    def relabel(self):
        """按 alias 表回刷 lhb_seat 的历史标注。

        名录（alias_seed.py）改过一次归属/极性后，已经落库的历史席位行不会自动变；
        不回刷就会出现「下拉里是新势力，列表里还是旧标签」的错乱。
        """
        sub_alias = "(SELECT a.alias FROM alias a WHERE a.seat_name=lhb_seat.seat_name)"
        sub_pol = "(SELECT a.polarity FROM alias a WHERE a.seat_name=lhb_seat.seat_name)"
        sub_sty = "(SELECT a.style_tag FROM alias a WHERE a.seat_name=lhb_seat.seat_name)"
        sub_force = "(SELECT a.force_tag FROM alias a WHERE a.seat_name=lhb_seat.seat_name)"
        sql = (
            "UPDATE lhb_seat SET alias=%s, polarity=%s, style_tag=%s, force_tag=%s"
            " WHERE seat_name IN (SELECT seat_name FROM alias)"
            "   AND (alias IS NOT %s OR polarity IS NOT %s"
            "        OR style_tag IS NOT %s OR force_tag IS NOT %s)"
            % (sub_alias, sub_pol, sub_sty, sub_force,
               sub_alias, sub_pol, sub_sty, sub_force)
        )
        with _lock, self.conn:
            cur = self.conn.execute(sql)
            n = cur.rowcount
        if n:
            self._index = None
        return n

    # ---------------- 写入 ----------------
    def save_day(self, day, details, seats):
        day = norm_date(day)
        if not day or is_weekend(day):
            return {'date': day, 'details': 0, 'seats': 0, 'skipped': 'weekend'}
        ts = now_str()
        seats = prepare_seats(seats)
        index = self.index()
        with _lock, self.conn:
            for d in details or []:
                code = str(d.get('code') or '').strip()
                if not code:
                    continue
                self.conn.execute(
                    """INSERT INTO lhb_detail (trade_date, code, name, reason, net_buy,
                        buy_amt, sell_amt, amount, change_pct, turnover, float_mv,
                        d1, d2, d5, d10, fetched_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(trade_date, code, reason) DO UPDATE SET
                         name=excluded.name, net_buy=excluded.net_buy,
                         buy_amt=excluded.buy_amt, sell_amt=excluded.sell_amt,
                         amount=excluded.amount, change_pct=excluded.change_pct,
                         turnover=excluded.turnover, float_mv=excluded.float_mv,
                         d1=COALESCE(excluded.d1, lhb_detail.d1),
                         d2=COALESCE(excluded.d2, lhb_detail.d2),
                         d5=COALESCE(excluded.d5, lhb_detail.d5),
                         d10=COALESCE(excluded.d10, lhb_detail.d10),
                         fetched_at=excluded.fetched_at""",
                    (day, code, str(d.get('name') or ''), str(d.get('reason') or ''),
                     float(d.get('net_buy') or 0), float(d.get('buy_amt') or 0),
                     float(d.get('sell_amt') or 0), d.get('amount'), d.get('change_pct'),
                     d.get('turnover'), d.get('float_mv'), d.get('d1'), d.get('d2'),
                     d.get('d5'), d.get('d10'), ts))
            for s in seats:
                seat = str(s.get('seat_name') or '').strip()
                code = str(s.get('code') or '').strip()
                if not seat or not code:
                    continue
                hit = index.get(base_seat(seat))
                if not hit:
                    hit = alias_seed.struct_match(base_seat(seat)) or {}
                self.conn.execute(
                    """INSERT INTO lhb_seat (trade_date, code, side, seat_name, amount, net,
                        is_known, alias, polarity, style_tag, force_tag, match_by, fetched_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(trade_date, code, side, seat_name) DO UPDATE SET
                         amount=excluded.amount, net=excluded.net,
                         is_known=excluded.is_known, alias=excluded.alias,
                         polarity=excluded.polarity, style_tag=excluded.style_tag,
                         force_tag=excluded.force_tag, match_by=excluded.match_by,
                         fetched_at=excluded.fetched_at""",
                    (day, code, str(s.get('side') or 'buy'), seat,
                     float(s.get('amount') or 0), float(s.get('net') or 0),
                     1 if hit else 0, hit.get('alias') or '', int(hit.get('polarity') or 0),
                     hit.get('style_tag') or '', hit.get('force_tag') or '',
                     hit.get('match_by') or '', ts))
        return {'date': day, 'details': len(details or []), 'seats': len(seats)}

    # ---------------- 别名库 ----------------
    def _build_index(self):
        """席位名 → 标注，并附带三层归一化 key，用于模糊匹配。"""
        idx = {}
        with _lock:
            rows = self.conn.execute('SELECT * FROM alias').fetchall()
        for r in rows:
            d = dict(r)
            idx[d['seat_name']] = d
        return idx

    def index(self):
        if self._index is None:
            self._index = self._build_index()
        return self._index

    def alias_list(self):
        with _lock:
            rows = self.conn.execute(
                'SELECT * FROM alias ORDER BY verified DESC, tier ASC, alias ASC').fetchall()
        return [dict(r) for r in rows]

    def alias_upsert(self, items):
        ts = now_str()
        saved = 0
        with _lock, self.conn:
            for it in items or []:
                seat = str(it.get('seat_name') or '').strip()
                if not seat:
                    continue
                alias = str(it.get('alias') or '').strip()
                style, force = alias_seed.meta_of(alias)
                style = alias_seed.STYLE_NORM.get(
                    str(it.get('style_tag') or style).strip(),
                    str(it.get('style_tag') or style).strip())
                force = str(it.get('force_tag') or force).strip()
                polarity = int(it.get('polarity', alias_seed.polarity_of(alias)) or 0)
                verified = int(it.get('verified', 1) or 0)
                self.conn.execute(
                    """INSERT INTO alias (seat_name, alias, tier, polarity, verified,
                        style_tag, force_tag, note, source, updated_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(seat_name) DO UPDATE SET
                         alias=excluded.alias, tier=excluded.tier,
                         polarity=excluded.polarity, verified=excluded.verified,
                         style_tag=excluded.style_tag, force_tag=excluded.force_tag,
                         note=excluded.note, source=excluded.source,
                         updated_at=excluded.updated_at""",
                    (seat, alias, int(it.get('tier') or 2), polarity, verified,
                     style, force, str(it.get('note') or ''), 'user', ts))
                self.conn.execute(
                    """UPDATE lhb_seat SET alias=?, is_known=?, polarity=?,
                              style_tag=?, force_tag=?, match_by='manual'
                       WHERE seat_name=? OR seat_name LIKE ?""",
                    (alias, 1 if verified else 0, polarity, style, force, seat, seat + '#%'))
                saved += 1
        self._index = None
        return {'saved': saved}

    def alias_delete(self, seat):
        with _lock, self.conn:
            self.conn.execute('DELETE FROM alias WHERE seat_name=?', (seat,))
            self.conn.execute(
                """UPDATE lhb_seat SET alias='', is_known=0, polarity=0,
                          style_tag='', force_tag='', match_by=''
                   WHERE seat_name=? OR seat_name LIKE ?""", (seat, seat + '#%'))
        self._index = None
        return {'deleted': seat}

    # ---------------- 回刷 ----------------
    def relabel_all(self):
        """按当前别名库 + 结构规则，重刷全部历史席位的标注。

        改完别名库、或升级内置种子后调用，保证历史样本和页面口径一致。
        """
        index = self.index()
        upd = []
        with _lock:
            rows = self.conn.execute(
                'SELECT trade_date, code, side, seat_name, alias, is_known, match_by '
                'FROM lhb_seat').fetchall()
        for r in rows:
            base = base_seat(r['seat_name'])
            hit = index.get(base) or alias_seed.struct_match(base) or {}
            alias = hit.get('alias') or ''
            known = 1 if alias else 0
            if (r['alias'] or '') == alias and int(r['is_known'] or 0) == known:
                continue
            upd.append((alias, known, int(hit.get('polarity') or 0),
                        hit.get('style_tag') or '', hit.get('force_tag') or '',
                        hit.get('match_by') or '', r['trade_date'], r['code'],
                        r['side'], r['seat_name']))
        if upd:
            with _lock, self.conn:
                self.conn.executemany(
                    """UPDATE lhb_seat SET alias=?, is_known=?, polarity=?,
                              style_tag=?, force_tag=?, match_by=?
                       WHERE trade_date=? AND code=? AND side=? AND seat_name=?""", upd)
        return {'updated': len(upd)}

    # ---------------- 查询 ----------------
    def dates(self, limit=60):
        with _lock:
            rows = self.conn.execute(
                'SELECT DISTINCT trade_date FROM lhb_detail ORDER BY trade_date DESC LIMIT ?',
                (max(1, int(limit)),)).fetchall()
        return [r['trade_date'] for r in rows]

    def day_detail(self, day):
        with _lock:
            rows = self.conn.execute(
                'SELECT * FROM lhb_detail WHERE trade_date=? ORDER BY net_buy DESC',
                (day,)).fetchall()
        return [dict(r) for r in rows]

    def day_seats(self, day, code=None):
        with _lock:
            if code:
                rows = self.conn.execute(
                    'SELECT * FROM lhb_seat WHERE trade_date=? AND code=? '
                    'ORDER BY side, net DESC', (day, code)).fetchall()
            else:
                rows = self.conn.execute(
                    'SELECT * FROM lhb_seat WHERE trade_date=? ORDER BY net DESC',
                    (day,)).fetchall()
        return [dict(r) for r in rows]

    def last_fetched(self):
        with _lock:
            r = self.conn.execute(
                'SELECT MAX(fetched_at) AS t FROM lhb_detail').fetchone()
        return (r['t'] if r else '') or ''

    # ---------------- 匹配 ----------------
    def guess(self, seat_name):
        """给一个未标注席位找最可能的归属，返回 None 或 {alias, score, how, seat}。"""
        base = base_seat(seat_name)
        struct = alias_seed.struct_match(base)
        if struct:
            return {'alias': struct['alias'], 'score': 1.0, 'how': 'rule',
                    'seat': base, 'force_tag': struct['force_tag']}
        target = seat_norm.keys(base)
        best = None
        for name, row in self.index().items():
            k = seat_norm.keys(name)
            score, how = 0.0, ''
            if k['strict'] and k['strict'] == target['strict']:
                score, how = 1.0, 'strict'
            elif len(k['loose']) >= 4 and k['loose'] == target['loose']:
                score, how = 0.9, 'loose'
            elif len(k['broker']) >= 4 and k['broker'] == target['broker']:
                score, how = 0.85, 'broker'
            if score and (not best or score > best['score']):
                best = {'alias': row['alias'], 'score': score, 'how': how,
                        'seat': name, 'force_tag': row.get('force_tag') or ''}
        return best

    def identify(self, day=None):
        """一键识别。

        返回三块：
          summary 当日覆盖率（多少席位已认人）
          auto    当日自动识别出来的名单（含规则命中，按游资聚合）
          pending 仍未标注的席位（**跨日累计**，按上榜次数排序），带模糊候选 guess

        说明：alias 库里能精确命中的，在 save_day 时就已经标好，不会堆到这里；
        所以 pending 里的都是「库里没有 + 结构规则也不匹配」的真营业部。
        """
        dates = self.dates(limit=1)
        day = norm_date(day) or (dates[0] if dates else '')
        out = {'date': day, 'summary': {}, 'auto': [], 'hits': [], 'pending': []}
        if not day:
            return out

        with _lock:
            rows = self.conn.execute(
                "SELECT alias, force_tag, style_tag, polarity, match_by, code, side, amount, net"
                " FROM lhb_seat WHERE trade_date=? AND is_known=1", (day,)).fetchall()
            total = self.conn.execute(
                "SELECT COUNT(*) c FROM lhb_seat WHERE trade_date=?", (day,)).fetchone()['c']
            pend = self.conn.execute(
                """SELECT seat_name, COUNT(*) AS times, SUM(net) AS net,
                          SUM(ABS(net)) AS amt, MAX(ABS(net)) AS maxnet,
                          MAX(trade_date) AS last,
                          GROUP_CONCAT(DISTINCT code) AS codes
                   FROM lhb_seat WHERE is_known=0
                   GROUP BY seat_name ORDER BY amt DESC, times DESC
                   LIMIT 400""").fetchall()
            name_map = {r['code']: r['name'] for r in self.conn.execute(
                "SELECT code, name FROM lhb_detail").fetchall()}

        agg = {}
        for r in rows:
            a = agg.setdefault(r['alias'], {
                'alias': r['alias'], 'force_tag': r['force_tag'] or '未定性',
                'style_tag': r['style_tag'] or '', 'polarity': int(r['polarity'] or 0),
                'match_by': r['match_by'] or '', 'seats': set(), 'codes': set(),
                'net': 0.0, 'count': 0})
            a['seats'].add(r['code'])
            a['codes'].add(r['code'])
            a['net'] += float(r['net'] or 0)
            a['count'] += 1
        for a in agg.values():
            a['seats'] = len(a['seats'])
            a['codes'] = sorted(a['codes'])[:12]
        auto = sorted(agg.values(), key=lambda x: -abs(x['net']))

        pending = []
        for p in pend:
            name = base_seat(p['seat_name'])
            # 交易所「投资者分类」口径不是席位，混进待认领池只会挤占大资金的位置
            if name in NON_SEAT:
                continue
            g = self.guess(name)
            pending.append({
                'seat_name': name,
                'times': int(p['times'] or 0),
                'net': float(p['net'] or 0),
                'amt': float(p['amt'] or 0),
                'maxnet': float(p['maxnet'] or 0),
                'last': p['last'] or '',
                'codes': [name_map.get(c) or c for c in (p['codes'] or '').split(',')[:10]],
                'guess': g,
            })
            if g and g['score'] >= 0.85:
                out['hits'].append(pending[-1])

        out['auto'] = auto
        out['pending'] = pending
        out['summary'] = {'total': int(total or 0), 'known': len(rows),
                          'coverage': round(len(rows) * 100.0 / total, 1) if total else 0,
                          'alias_count': len(auto)}
        return out

    # ---------------- 聚合 ----------------
    def flow(self, day):
        """当日按游资聚合：谁上了哪几只票、买卖两边各多少钱。"""
        seats = self.day_seats(day)
        detail = {d['code']: d for d in self.day_detail(day)}
        agg = {}
        for s in seats:
            if not s['alias']:
                continue
            key = s['alias']
            f = agg.setdefault(key, {
                'alias': key, 'force_tag': s['force_tag'] or '未定性',
                'style_tag': s['style_tag'] or '', 'polarity': int(s['polarity'] or 0),
                'buy': 0.0, 'sell': 0.0, 'net': 0.0, 'codes': {}})
            f['buy' if s['side'] == 'buy' else 'sell'] += float(s['amount'] or 0)
            f['net'] += float(s['net'] or 0)
            c = f['codes'].setdefault(s['code'], {'code': s['code'], 'net': 0.0, 'side': s['side']})
            c['net'] += float(s['net'] or 0)
            if s['side'] == 'buy':
                c['side'] = 'buy'
        out = []
        for f in agg.values():
            f['name'] = next((detail.get(c) or {}).get('name', '') for c in f['codes'])
            for c in f['codes'].values():
                c['name'] = (detail.get(c['code']) or {}).get('name', '')
            f['codes'] = sorted(f['codes'].values(), key=lambda x: -abs(x['net']))[:10]
            out.append(f)
        return sorted(out, key=lambda x: -x['net'])

    def seat_stats(self, days=60):
        """席位画像：上榜次数 + T+1/T+2 平均溢价 + 赔率（均盈利 / |均亏损|）。

        按极性拆三组返回，前端分开渲染（AX 口径）：
          items   正向游资（参与加权）
          neutral 中性席位（只记资金面）
          reverse 反向 / 散户量化（反向参考）
        """
        dates = self.dates(limit=max(5, min(250, int(days))))
        if not dates:
            return {'window': days, 'items': [], 'neutral': [], 'reverse': []}
        since = dates[-1]
        sql = """
        SELECT s.alias AS alias, MAX(s.polarity) AS pol,
               MAX(s.style_tag) AS st, MAX(s.force_tag) AS ft,
               COUNT(*) AS occurrences,
               AVG(d.d1) AS a1, AVG(d.d2) AS a2,
               AVG(CASE WHEN d.d1 > 0 THEN d.d1 END) AS aw1,
               AVG(CASE WHEN d.d1 < 0 THEN d.d1 END) AS al1,
               MAX(d.d1) AS mx1, MAX(d.d2) AS mx2, MAX(s.trade_date) AS last
        FROM lhb_seat s
        JOIN (SELECT trade_date, code, MAX(d1) d1, MAX(d2) d2 FROM lhb_detail
              GROUP BY trade_date, code) d
          ON d.trade_date = s.trade_date AND d.code = s.code
        WHERE s.side='buy' AND s.alias<>'' AND s.trade_date>=?
        GROUP BY s.alias ORDER BY occurrences DESC
        """
        with _lock:
            rows = self.conn.execute(sql, (since,)).fetchall()
        items, neutral, reverse = [], [], []
        for r in rows:
            aw, al = r['aw1'], r['al1']
            it = {
                'alias': r['alias'], 'polarity': int(r['pol'] or 0),
                'style_tag': r['st'] or '', 'force_tag': r['ft'] or '',
                'occurrences': int(r['occurrences'] or 0),
                'avg_d1': None if r['a1'] is None else round(r['a1'], 2),
                'avg_d2': None if r['a2'] is None else round(r['a2'], 2),
                'avg_win_d1': None if aw is None else round(aw, 2),
                'avg_loss_d1': None if al is None else round(al, 2),
                'pl_ratio': round(aw / abs(al), 2) if (aw is not None and al) else None,
                'max_gain_d1': None if r['mx1'] is None else round(r['mx1'], 2),
                'max_gain_d2': None if r['mx2'] is None else round(r['mx2'], 2),
                'last': r['last'],
            }
            pol = it['polarity']
            (items if pol > 0 else (reverse if pol < 0 else neutral)).append(it)
        return {'window': days, 'since': since,
                'items': items, 'neutral': neutral, 'reverse': reverse}

    def premium_map(self, days=60):
        """alias -> 战绩（T+1 均溢 / T+2 / 赔率 / 上榜次数），给榜单席位行挂角标用。"""
        st = self.seat_stats(days)
        out = {}
        for grp in ('items', 'neutral', 'reverse'):
            for it in st.get(grp) or []:
                out[it['alias']] = {
                    'd1': it['avg_d1'], 'd2': it['avg_d2'],
                    'ratio': it['pl_ratio'], 'times': it['occurrences'],
                }
        return out


_store = None


def store():
    global _store
    if _store is None:
        _store = Store()
    return _store
# -*- coding: utf-8 -*-
"""HotSeat · 龙虎榜席位识别（独立版）

单文件 Flask 服务，启动后浏览器打开 http://127.0.0.1:5173

    python app.py                # 启动并自动抓最近几天（首次）
    python app.py --sync 20      # 先抓 20 个交易日再启动
"""
import argparse
import json
import os
import socket
import threading
import time
import traceback
import webbrowser
from datetime import datetime

from flask import Flask, jsonify, request, send_from_directory

import alias_seed
import config
import seat_norm
import source_eastmoney as src
import store as st

app = Flask(__name__, static_folder='static', static_url_path='')


def S():
    return st.store()


# ---------------- 静态页 ----------------
@app.route('/')
def index():
    return send_from_directory('static', 'index.html')


# ---------------- 元信息 ----------------
@app.route('/api/meta')
def api_meta():
    s = S()
    return jsonify({
        'ok': True,
        'dates': s.dates(limit=90),
        'last_fetched': s.last_fetched(),
        'alias_count': len(s.alias_list()),
        'force_tags': alias_seed.FORCE_TAGS,
        'style_tags': alias_seed.STYLE_TAGS,
        'db': os.path.basename(s.path),
    })


# ---------------- 榜单 ----------------
@app.route('/api/lhb')
def api_lhb():
    s = S()
    dates = s.dates(limit=90)
    day = (request.args.get('date') or '').replace('-', '') or (dates[0] if dates else '')
    details = s.day_detail(day) if day else []
    seats = s.day_seats(day) if day else []
    prem = s.premium_map(60) if day else {}
    return jsonify({
        'ok': True, 'date': day, 'dates': dates,
        'rows': [{
            'code': d['code'], 'name': d['name'], 'reason': d['reason'],
            'net_buy_yi': round(float(d['net_buy'] or 0) / 1e8, 2),
            'amount_yi': None if d['amount'] is None else round(float(d['amount']) / 1e8, 2),
            'change_pct': d['change_pct'], 'turnover': d['turnover'],
            'd1': d['d1'], 'd2': d['d2'], 'd5': d['d5'],
        } for d in details],
        'seats': [{
            'code': r['code'], 'side': r['side'], 'seat_name': r['seat_name'],
            'alias': r['alias'] or '', 'known': bool(int(r['is_known'] or 0)),
            'polarity': int(r['polarity'] or 0),
            'style_tag': r['style_tag'] or '', 'force_tag': r['force_tag'] or '',
            'match_by': r['match_by'] or '',
            'amount': float(r['amount'] or 0), 'net': float(r['net'] or 0),
            'prem': prem.get(r['alias'] or ''),
        } for r in seats],
        'flow': s.flow(day) if day else [],
    })


# ---------------- 一键识别 ----------------
@app.route('/api/identify')
def api_identify():
    s = S()
    day = (request.args.get('date') or '').replace('-', '')
    res = s.identify(day or None)
    for h in res['hits']:
        h['codes'] = h['codes']
    return jsonify(dict(ok=True, **res))


@app.route('/api/identify/adopt', methods=['POST'])
def api_adopt():
    """批量采纳识别结果（一次把多个席位写进别名库）。"""
    body = request.get_json(silent=True) or {}
    items = body.get('items') or []
    if not items:
        return jsonify({'ok': False, 'error': '没有要采纳的席位'}), 400
    res = S().alias_upsert(items)
    return jsonify({'ok': True, **res})


# ---------------- 别名库 ----------------
@app.route('/api/alias')
def api_alias():
    return jsonify({'ok': True, 'items': S().alias_list()})


@app.route('/api/alias', methods=['POST'])
def api_alias_post():
    body = request.get_json(silent=True) or {}
    items = body.get('items') if isinstance(body.get('items'), list) else [body]
    items = [i for i in items if str(i.get('seat_name') or '').strip()]
    if not items:
        return jsonify({'ok': False, 'error': '缺少 seat_name'}), 400
    return jsonify({'ok': True, **S().alias_upsert(items)})


@app.route('/api/alias/delete', methods=['POST'])
def api_alias_delete():
    body = request.get_json(silent=True) or {}
    seat = str(body.get('seat_name') or '').strip()
    if not seat:
        return jsonify({'ok': False, 'error': '缺少 seat_name'}), 400
    return jsonify({'ok': True, **S().alias_delete(seat)})


@app.route('/api/alias/export')
def api_alias_export():
    items = S().alias_list()
    return jsonify({'schema': 'hotseat.alias/v1',
                    'exported_at': st.now_str(), 'items': items})


@app.route('/api/alias/import', methods=['POST'])
def api_alias_import():
    body = request.get_json(silent=True) or {}
    items = body.get('items') or []
    if not isinstance(items, list) or not items:
        return jsonify({'ok': False, 'error': 'items 必须是非空数组'}), 400
    return jsonify({'ok': True, **S().alias_upsert(items)})


@app.route('/api/stats')
def api_stats():
    days = int(request.args.get('days') or 60)
    return jsonify({'ok': True, **S().seat_stats(days)})


# ---------------- 抓取 ----------------
@app.route('/api/sync', methods=['POST'])
def api_sync():
    body = request.get_json(silent=True) or {}
    s = S()
    day = str(body.get('date') or '').replace('-', '').strip()
    days = int(body.get('days') or 1)
    targets = src.recent_days(days, end=day or None) if days > 1 else \
        [day or datetime.now().strftime('%Y%m%d')]
    done, errors = [], []
    for d in targets:
        if st.is_weekend(d):
            continue
        try:
            payload = src.fetch_day(d)
            if not payload['details']:
                errors.append('%s 无榜单数据（非交易日或尚未发布）' % d)
                continue
            r = s.save_day(d, payload['details'], payload['seats'])
            done.append(r)
        except Exception as e:
            errors.append('%s %s' % (d, e))
    return jsonify({'ok': True, 'synced': done, 'errors': errors,
                    'dates': s.dates(limit=90)})


@app.errorhandler(Exception)
def on_error(e):
    traceback.print_exc()
    return jsonify({'ok': False, 'error': str(e)}), 500


def bootstrap(days):
    """库里没数据时自动抓一段，避免首次打开是空白页。"""
    try:
        s = S()
        if s.dates(limit=1):
            return
        print('[bootstrap] 本地无数据，抓取最近 %d 个交易日…' % days)
        for d in src.recent_days(days):
            try:
                payload = src.fetch_day(d)
                if payload['details']:
                    r = s.save_day(d, payload['details'], payload['seats'])
                    print('  %s  个股 %d / 席位 %d' % (d, r['details'], r['seats']))
            except Exception as e:
                print('  %s 失败：%s' % (d, e))
    except Exception:
        traceback.print_exc()


def _browse_host(host):
    return '127.0.0.1' if host in ('', '0.0.0.0', '::') else host


def _port_busy(host, port, timeout=0.4):
    """端口上已经有人在听，说明本服务已经跑起来了。"""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sk:
            sk.settimeout(timeout)
            return sk.connect_ex((_browse_host(host), port)) == 0
    except OSError:
        return False


def _open_browser_when_ready(host, port, timeout=20.0):
    """等端口真正能连上之后再开浏览器，避免打开一个「无法连接」的页面。"""
    url = 'http://%s:%d/' % (_browse_host(host), port)
    deadline = time.time() + timeout
    while time.time() < deadline:
        if _port_busy(host, port, 0.3):
            break
        time.sleep(0.2)
    if os.environ.get('LHB_NO_BROWSER') == '1':
        print('[browser] 已就绪但跳过自动打开 → %s' % url)
        return
    try:
        webbrowser.open(url)
        print('[browser] 已调起默认浏览器 → %s' % url)
    except Exception as e:
        print('[browser] 自动打开失败（%s），请手动访问 %s' % (e, url))


def main():
    ap = argparse.ArgumentParser(description='HotSeat 龙虎榜席位识别')
    ap.add_argument('--sync', type=int, default=0, help='启动前先抓最近 N 个交易日')
    ap.add_argument('--host', default=config.HOST)
    ap.add_argument('--port', type=int, default=config.PORT)
    ap.add_argument('--no-browser', action='store_true', help='不自动打开浏览器')
    args = ap.parse_args()

    # 已经跑着一份了：不要再起第二个，直接把页面推给浏览器
    if _port_busy(args.host, args.port):
        url = 'http://%s:%d/' % (_browse_host(args.host), args.port)
        print('[i] 端口 %d 上已有 HotSeat 在运行，直接打开现有页面：%s' % (args.port, url))
        if not args.no_browser and os.environ.get('LHB_NO_BROWSER') != '1':
            try:
                webbrowser.open(url)
            except Exception:
                pass
        return

    S()
    try:
        print('[relabel] 回刷历史席位标注：%s' % S().relabel_all())
    except Exception:
        traceback.print_exc()
    if args.sync:
        for d in src.recent_days(args.sync):
            try:
                p = src.fetch_day(d)
                if p['details']:
                    r = S().save_day(d, p['details'], p['seats'])
                    print('%s 个股 %d / 席位 %d' % (d, r['details'], r['seats']))
            except Exception as e:
                print('%s 失败：%s' % (d, e))
    elif config.AUTO_BOOTSTRAP_DAYS:
        threading.Thread(target=bootstrap, args=(config.AUTO_BOOTSTRAP_DAYS,),
                         daemon=True).start()

    print('HotSeat 已启动 → http://%s:%d' % (args.host, args.port))
    if not args.no_browser:
        threading.Thread(target=_open_browser_when_ready,
                         args=(args.host, args.port), daemon=True).start()
    app.run(host=args.host, port=args.port, debug=config.DEBUG, threaded=True)


if __name__ == '__main__':
    main()
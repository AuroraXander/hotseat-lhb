# -*- coding: utf-8 -*-
"""东财数据中心 · 龙虎榜抓取。

三张报表对应三类数据：
  RPT_DAILYBILLBOARD_DETAILSNEW     当日上榜个股（含净买额、T+1/T+2/T+5/T+10 复权涨幅）
  RPT_BILLBOARD_DAILYDETAILSBUY     买入前五席位（每行自带买入额、卖出额、净额）
  RPT_BILLBOARD_DAILYDETAILSSELL    卖出前五席位

东财这三张表都是「一行 = 一个席位 × 一只票 × 一条上榜原因」，同一只票上多个榜单时
会出现多套买五卖五，所以抓完必须去重（见 store.prepare_seats）。
"""
import time
from datetime import datetime, timedelta

import requests

import config


class SourceError(RuntimeError):
    def __init__(self, msg, status=None):
        super().__init__(msg)
        self.status = status


URL = 'https://datacenter-web.eastmoney.com/api/data/v1/get'
RPT_DETAIL = 'RPT_DAILYBILLBOARD_DETAILSNEW'
RPT_BUY = 'RPT_BILLBOARD_DAILYDETAILSBUY'
RPT_SELL = 'RPT_BILLBOARD_DAILYDETAILSSELL'


def dash(date):
    s = str(date or '').replace('-', '').strip()
    if len(s) != 8 or not s.isdigit():
        raise ValueError('日期格式应为 YYYYMMDD 或 YYYY-MM-DD，收到：%s' % date)
    return '%s-%s-%s' % (s[:4], s[4:6], s[6:8])


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def pick(row, *names):
    for n in names:
        v = row.get(n)
        if v not in (None, '', '-'):
            return v
    return None


def fetch_report(report, dash_date, page_size=2000, max_pages=6):
    """带重试的分页拉取；403/429 视为限流直接抛出，不做无效重试。"""
    rows, page, pages = [], 1, 1
    while page <= min(pages, max_pages):
        params = {
            'reportName': report, 'columns': 'ALL',
            'filter': "(TRADE_DATE='%s')" % dash_date,
            'pageNumber': page, 'pageSize': page_size,
            'sortColumns': 'SECURITY_CODE', 'sortTypes': '1',
            'source': 'WEB', 'client': 'WEB', '_': int(time.time() * 1000),
        }
        body = None
        for attempt in range(config.SOURCE_RETRY):
            try:
                r = requests.get(URL, params=params, timeout=config.SOURCE_TIMEOUT,
                                 headers={'User-Agent': config.SOURCE_UA,
                                          'Referer': config.SOURCE_REFERER})
                if r.status_code in (403, 429):
                    raise SourceError('东财限流 HTTP %s，请降低抓取频率' % r.status_code,
                                      status=r.status_code)
                r.raise_for_status()
                body = r.json() or {}
                break
            except SourceError:
                raise
            except Exception as e:
                if attempt == config.SOURCE_RETRY - 1:
                    raise SourceError('抓取失败：%s' % e)
                time.sleep(1.2 * (attempt + 1))
        if not body or body.get('success') is False:
            break
        result = body.get('result') or {}
        data = result.get('data') or []
        rows.extend(data)
        pages = int(result.get('pages') or 1)
        if page >= pages or not data:
            break
        page += 1
        time.sleep(0.25)
    return rows


def parse_detail(row):
    code = str(pick(row, 'SECURITY_CODE', 'SECUCODE') or '').split('.')[0]
    if not code:
        return None
    return {
        'code': code,
        'name': str(pick(row, 'SECURITY_NAME_ABBR', 'SECURITY_NAME') or ''),
        'reason': str(pick(row, 'EXPLANATION', 'EXPLAIN', 'BILLBOARD_TYPE') or ''),
        'net_buy': num(pick(row, 'BILLBOARD_NET_AMT')) or 0,
        'buy_amt': num(pick(row, 'BILLBOARD_BUY_AMT')) or 0,
        'sell_amt': num(pick(row, 'BILLBOARD_SELL_AMT')) or 0,
        'amount': num(pick(row, 'ACCUM_AMOUNT', 'BILLBOARD_DEAL_AMT')),
        'change_pct': num(pick(row, 'CHANGE_RATE')),
        'turnover': num(pick(row, 'TURNOVERRATE')),
        'float_mv': num(pick(row, 'FREE_MARKET_CAP')),
        'd1': num(pick(row, 'D1_CLOSE_ADJCHRATE')),
        'd2': num(pick(row, 'D2_CLOSE_ADJCHRATE')),
        'd5': num(pick(row, 'D5_CLOSE_ADJCHRATE')),
        'd10': num(pick(row, 'D10_CLOSE_ADJCHRATE')),
    }


def parse_seats(rows, side):
    out = []
    for row in rows:
        code = str(pick(row, 'SECURITY_CODE', 'SECUCODE') or '').split('.')[0]
        seat = str(pick(row, 'OPERATEDEPT_NAME', 'OPERATE_DEPT_NAME') or '').strip()
        if not code or not seat:
            continue
        buy = num(pick(row, 'BUY', 'BUY_AMT')) or 0
        sell = num(pick(row, 'SELL', 'SELL_AMT')) or 0
        net = num(pick(row, 'NET', 'NET_AMT'))
        out.append({
            'code': code, 'side': side, 'seat_name': seat,
            'reason': str(pick(row, 'EXPLANATION', 'BILLBOARD_TYPE') or ''),
            'amount': buy if side == 'buy' else sell,
            'net': net if net is not None else (buy - sell),
        })
    return out


def fetch_day(date):
    d = dash(date)
    details = [x for x in (parse_detail(r) for r in fetch_report(RPT_DETAIL, d)) if x]
    buys = parse_seats(fetch_report(RPT_BUY, d), 'buy')
    sells = parse_seats(fetch_report(RPT_SELL, d), 'sell')
    return {'date': str(date).replace('-', ''), 'details': details,
            'seats': buys + sells}


def prev_weekday(day):
    d = datetime.strptime(day, '%Y%m%d')
    while True:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            return d.strftime('%Y%m%d')


def recent_days(n, end=None):
    """最近 n 个工作日（含 end 当天，跳过周末）。"""
    day = str(end or datetime.now().strftime('%Y%m%d')).replace('-', '')
    out = []
    guard = 0
    while len(out) < n and guard < n * 3:
        guard += 1
        if datetime.strptime(day, '%Y%m%d').weekday() < 5:
            out.append(day)
        day = prev_weekday(day)
    return out
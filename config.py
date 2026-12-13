# -*- coding: utf-8 -*-
"""运行配置：全部走环境变量，开箱即用。"""
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, 'data')

DB_PATH = os.environ.get('LHB_DB') or os.path.join(DATA_DIR, 'lhb.sqlite')
HOST = os.environ.get('LHB_HOST', '127.0.0.1')
PORT = int(os.environ.get('LHB_PORT', '5173'))
DEBUG = os.environ.get('LHB_DEBUG', '0') == '1'

# 东财接口
SOURCE_TIMEOUT = 20
SOURCE_RETRY = 3
SOURCE_UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
             '(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36')
SOURCE_REFERER = 'https://data.eastmoney.com/stock/lhb.html'

# 首次启动若库里没有数据，自动抓最近 N 个交易日（设 0 关闭）
AUTO_BOOTSTRAP_DAYS = int(os.environ.get('LHB_BOOTSTRAP_DAYS', '5'))
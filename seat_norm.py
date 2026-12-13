# -*- coding: utf-8 -*-
"""席位名归一化：解决「同一个营业部四五种写法」的匹配问题。

东财 / 交易所返回的营业部名称长期不统一，实测至少四类差异：

  1. 公司后缀不同：`国盛证券有限责任公司宁波桑田路证券营业部`
     vs `国盛证券股份有限公司宁波桑田路证券营业部`
  2. 省市区前缀可有可无：`国泰海通证券股份有限公司江苏路证券营业部`
     vs `国泰海通证券股份有限公司上海长宁区江苏路证券营业部`
  3. 「证券营业部 / 营业部 / 分公司」尾巴不一致
  4. 券商合并改名：`国泰君安` → `国泰海通`、`中金财富` → `中国中金财富`

匹配分三级，逐级放宽，命中即止：

  L1  strict  去公司后缀 + 去营业部尾巴，其余原样   → 置信度 1.00
  L2  loose   在 L1 基础上再剥省市/区县前缀          → 置信度 0.90
  L3  broker  在 L2 基础上再统一券商名（合并改名）    → 置信度 0.85

注意：**不能**无脑把省市前缀全删。`上海分公司` 与 `上海浦东新区XX路` 是两家，
所以 L2 只剥「省 / 市 / 区县」这类纯行政区划词，且要求剩下的部分还能对上。
"""
import re

# 券商改名 / 简称归一（只放确定合并过的，别乱加）
BROKER_ALIAS = {
    '国泰君安': '国泰海通',
    '中金财富': '中国中金财富',
    '中投证券': '中国中金财富',
    '申万宏源西部': '申万宏源',
    '东方财富': '东方财富',
    '同信证券': '东方财富',
    '西藏同信': '东方财富',
    '民族证券': '方正证券',
    '财富证券': '财信证券',
    '新时代': '国新证券',
    '华融证券': '国新证券',
    '国新': '国新证券',
    '安信证券': '国投证券',
    '国投': '国投证券',
    '网信证券': '麦高证券',
    '川财证券': '华宝证券',
}

# 公司性质后缀
_CORP = ['有限责任公司', '股份有限公司', '有限公司', '（的特殊机构专用）']

# 营业部尾巴（顺序敏感：先长后短）
_TAIL = ['证券营业部', '营业部', '分公司']

# 纯行政区划词，只在 L2 剥掉
_PROVINCE = ['北京', '上海', '天津', '重庆', '河北', '山西', '辽宁', '吉林', '黑龙江',
             '江苏', '浙江', '安徽', '福建', '江西', '山东', '河南', '湖北', '湖南',
             '广东', '海南', '四川', '贵州', '云南', '陕西', '甘肃', '青海', '内蒙古',
             '广西', '西藏', '宁夏', '新疆', '香港', '澳门', '台湾']
_CITY = ['深圳', '广州', '杭州', '宁波', '南京', '苏州', '武汉', '成都', '西安',
         '厦门', '青岛', '大连', '佛山', '绍兴', '嘉兴', '无锡', '常州', '温州',
         '金华', '台州', '泉州', '福州', '合肥', '长沙', '郑州', '济南', '昆明',
         '南昌', '南宁', '贵阳', '太原', '石家庄', '沈阳', '长春', '哈尔滨',
         '兰州', '西宁', '银川', '乌鲁木齐', '呼和浩特', '拉萨', '海口', '珠海',
         '东莞', '中山', '惠州', '汕头', '南通', '扬州', '镇江', '泰州', '盐城',
         '徐州', '湖州', '衢州', '丽水', '舟山', '芜湖', '蚌埠', '洛阳', '宜昌',
         '襄阳', '株洲', '岳阳', '烟台', '潍坊', '淄博', '威海', '绵阳', '宜宾']
_DISTRICT = re.compile(r'^[\u4e00-\u9fa5]{2,3}(新区|区|县)')


def _strip_corp(s):
    for c in _CORP:
        s = s.replace(c, '')
    return s


def _strip_tail(s):
    for t in _TAIL:
        if s.endswith(t):
            return s[: -len(t)]
    return s


def _strip_prefix(s):
    """剥掉开头的省市/区县行政区划，剥不动就原样返回。"""
    changed = True
    guard = 0
    while changed and guard < 4 and s:
        changed = False
        guard += 1
        for p in _PROVINCE + _CITY:
            if s.startswith(p) and len(s) > len(p) + 1:
                s = s[len(p):]
                changed = True
                break
        if changed:
            continue
        m = _DISTRICT.match(s)
        if m and len(s) > m.end() + 1:
            s = s[m.end():]
            changed = True
    return s


def normalize(name, level='strict'):
    """返回归一化 key；level ∈ strict / loose / broker。"""
    s = str(name or '').strip()
    if not s:
        return ''
    s = s.replace('（', '(').replace('）', ')')
    s = re.sub(r'\(.*?\)', '', s)          # 去掉括号注释
    s = re.sub(r'\s+', '', s)
    s = _strip_corp(s)
    s = _strip_tail(s)
    if level == 'strict':
        return s
    s = _strip_prefix(s)
    if level == 'loose':
        return s
    for old, new in BROKER_ALIAS.items():
        if old != new and s.startswith(old):
            s = new + s[len(old):]
            break
    return s


def keys(name):
    """三层 key，拿去建索引。"""
    return {
        'strict': normalize(name, 'strict'),
        'loose': normalize(name, 'loose'),
        'broker': normalize(name, 'broker'),
    }


def display(name):
    """列表展示用：超长营业部名压成「券商 + 地段」两段。"""
    s = str(name or '').strip()
    base = re.sub(r'#\d+$', '', s)
    m = re.match(r'^(.*?证券|.*?银行|.*?基金)(?:有限)?(?:责任)?公司?(.*)$', base)
    if m and m.group(2):
        return m.group(1), m.group(2)
    return base, ''
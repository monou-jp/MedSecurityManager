# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王（monou.jp）加藤 真也
"""共通ユーティリティ（年度・和暦・日付解析・CSV入出力・名寄せ）。"""
import csv
import datetime as dt
import io
import re
import unicodedata

ERA = [("令和", dt.date(2019, 5, 1)), ("平成", dt.date(1989, 1, 8)), ("昭和", dt.date(1926, 12, 25))]


def today():
    return dt.date.today()


def fiscal_year(d=None) -> int:
    """日本の会計年度（4月始まり）。"""
    d = d or today()
    return d.year if d.month >= 4 else d.year - 1


def wareki_fy(fy: int) -> str:
    if fy >= 2019:
        n = fy - 2018
        return f"令和{'元' if n == 1 else n}年度"
    return f"{fy}年度"


def fmt_date(d, fmt="%Y/%m/%d"):
    if not d:
        return ""
    if isinstance(d, str):
        d = parse_date(d)
        if not d:
            return ""
    return d.strftime(fmt)


def wareki(d):
    if not d:
        return ""
    for name, start in ERA:
        if d >= start:
            n = d.year - start.year + 1
            return f"{name}{'元' if n == 1 else n}年{d.month}月{d.day}日"
    return d.strftime("%Y年%m月%d日")


_ERA_RE = re.compile(r"^(R|H|S|令和|平成|昭和)\s*(\d{1,2}|元)[./年-]\s*(\d{1,2})[./月-]\s*(\d{1,2})日?$")
_ERA_BASE = {"R": 2018, "令和": 2018, "H": 1988, "平成": 1988, "S": 1925, "昭和": 1925}


def parse_date(s):
    """2026-10-01 / 2026/10/1 / 20261001 / R8.10.1 / 令和8年10月1日 / Excelシリアル値 に対応。"""
    if s is None:
        return None
    if isinstance(s, dt.datetime):
        return s.date()
    if isinstance(s, dt.date):
        return s
    s = unicodedata.normalize("NFKC", str(s)).strip()
    if not s or s in ("-", "－", "なし", "未定"):
        return None
    s = s.split(" ")[0].split("T")[0]
    m = _ERA_RE.match(s)
    if m:
        y = 1 if m.group(2) == "元" else int(m.group(2))
        try:
            return dt.date(_ERA_BASE[m.group(1)] + y, int(m.group(3)), int(m.group(4)))
        except ValueError:
            return None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y%m%d", "%Y年%m月%d日", "%Y-%m", "%Y/%m"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    if s.isdigit() and 20000 < int(s) < 80000:  # Excel シリアル値
        return dt.date(1899, 12, 30) + dt.timedelta(days=int(s))
    return None


def parse_datetime(s):
    if not s:
        return None
    if isinstance(s, dt.datetime):
        return s
    s = unicodedata.normalize("NFKC", str(s)).strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M"):
        try:
            return dt.datetime.strptime(s, fmt)
        except ValueError:
            pass
    d = parse_date(s)
    return dt.datetime.combine(d, dt.time()) if d else None


TRUE_WORDS = {"1", "true", "yes", "y", "はい", "有", "あり", "○", "〇", "◯", "済", "有効", "on", "t"}


def parse_bool(v) -> bool:
    if isinstance(v, bool):
        return v
    return unicodedata.normalize("NFKC", str(v or "")).strip().lower() in TRUE_WORDS


def parse_int(v, default=None):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return default


def norm_name(s) -> str:
    """名寄せ用: 全角半角統一・空白除去・小文字化。"""
    s = unicodedata.normalize("NFKC", str(s or ""))
    return re.sub(r"[\s・･]", "", s).lower()


# ---------------------------------------------------------------- CSV
def decode_bytes(data: bytes) -> str:
    for enc in ("utf-8-sig", "cp932", "utf-16"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def read_csv(text: str):
    """ヘッダ行付きCSVを list[dict] に。ヘッダの前後空白を除去。"""
    sample = text[:4096]
    try:
        delimiter = csv.Sniffer().sniff(sample, delimiters=",\t;").delimiter
    except csv.Error:
        delimiter = ","
    # 引用符は Excel と同じ " に固定（Sniffer が ' を引用符と誤判定するのを防ぐ）
    rows = list(csv.reader(io.StringIO(text), csv.excel, delimiter=delimiter))
    if not rows:
        return []
    header = [unicodedata.normalize("NFKC", h).strip() for h in rows[0]]
    out = []
    for r in rows[1:]:
        if not any(c.strip() for c in r):
            continue
        out.append({header[i]: _unescape_cell(r[i].strip()) if i < len(r) else "" for i in range(len(header))})
    return out


_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def _escape_cell(v):
    """CSV（数式）インジェクション対策: Excel が数式と解釈する先頭文字の前に ' を付ける。数値は対象外。"""
    if isinstance(v, str) and v.startswith(_FORMULA_START):
        if v.startswith("-") and re.fullmatch(r"-\d+(\.\d+)?", v):
            return v
        return "'" + v
    return v


def _unescape_cell(v):
    """_escape_cell で付けた ' を取り込み時に外す（出力→再取込の往復で値が変わらないように）。"""
    if len(v) > 1 and v[0] == "'" and v[1] in "=+-@":
        return v[1:]
    return v


def write_csv(header, rows) -> bytes:
    """Excel でそのまま開けるよう BOM 付き UTF-8 で出力。"""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(header)
    for r in rows:
        w.writerow(["" if v is None else _escape_cell(v) for v in r])
    return ("﻿" + buf.getvalue()).encode("utf-8")


def days_until(d):
    if not d:
        return None
    return (d - today()).days


def dt_delta(days):
    return dt.timedelta(days=days or 0)


def fy_range(fy):
    """年度の開始日・終了日（4/1〜翌3/31）。"""
    return dt.date(fy, 4, 1), dt.date(fy + 1, 3, 31)


def now_dt():
    return dt.datetime.now().replace(microsecond=0)

# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王（monou.jp）加藤 真也
"""脆弱性情報の手動取込（外部通信はしない）と資産台帳との照合。

対応形式:
- CSV（列名例: ID, タイトル, 製品, ベンダ, CVSS, 深刻度, 公開日, URL, 概要）
- JVN iPedia / MyJVN の RSS・XML（JVNRSS/RDF）を別PCでダウンロードして持ち込んだもの
"""
import re
import unicodedata
import xml.etree.ElementTree as ET

from . import util
from .db import db
from .models import Asset, Vulnerability, VulnMatch

CSV_ALIASES = {
    "vuln_id": ["ID", "JVNDB", "JVN ID", "識別番号", "CVE", "vuln_id", "identifier"],
    "title": ["タイトル", "表題", "title", "名称"],
    "product": ["製品", "製品名", "対象製品", "product", "products"],
    "vendor_name": ["ベンダ", "ベンダー", "ベンダー名", "製造元", "vendor"],
    "cvss": ["CVSS", "CVSSスコア", "cvss", "score"],
    "severity": ["深刻度", "severity"],
    "published_on": ["公開日", "公表日", "発行日", "published", "issued", "date"],
    "url": ["URL", "url", "link", "リンク"],
    "description": ["概要", "説明", "description", "summary"],
}


def _get(row, key):
    low = {k.lower(): v for k, v in row.items()}
    for a in CSV_ALIASES[key]:
        if a.lower() in low:
            return low[a.lower()]
    return ""


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def parse(text, filename=""):
    s = text.lstrip()
    if s.startswith("<"):
        return _parse_xml(s)
    rows = util.read_csv(text)
    out = []
    for r in rows:
        vid = _get(r, "vuln_id")
        title = _get(r, "title")
        if not vid and not title:
            continue
        out.append(dict(vuln_id=vid or title[:40], title=title or vid, product=_get(r, "product"),
                        vendor_name=_get(r, "vendor_name"), cvss=_get(r, "cvss"), severity=_get(r, "severity"),
                        published_on=util.parse_date(_get(r, "published_on")), url=_get(r, "url"),
                        description=_get(r, "description"), source="CSV"))
    return out


def _parse_xml(text):
    # DTD・実体宣言を含むXMLは拒否（実体展開による資源枯渇攻撃対策。JVN の RSS/XML は DTD を使わない）
    head = text[:4096].upper() if isinstance(text, str) else ""
    if "<!DOCTYPE" in head or "<!ENTITY" in text.upper():
        raise ValueError("DTD を含む XML は取り込めません")
    root = ET.fromstring(text.encode("utf-8") if isinstance(text, str) else text)
    out = []
    for item in root.iter():
        if _local(item.tag) not in ("item", "entry", "Vulinfo"):
            continue
        d = dict(vuln_id="", title="", product="", vendor_name="", cvss="", severity="", published_on=None,
                 url="", description="", source="JVN XML")
        products, vendors = [], []
        for el in item.iter():
            t = _local(el.tag)
            txt = (el.text or "").strip()
            if t in ("identifier", "VulinfoID") and not d["vuln_id"]:
                d["vuln_id"] = txt
            elif t == "title" and not d["title"]:
                d["title"] = txt
            elif t == "link" and not d["url"]:
                d["url"] = txt or el.attrib.get("href", "")
            elif t in ("description", "summary", "Overview") and not d["description"]:
                d["description"] = txt
            elif t == "cvss":
                d["cvss"] = el.attrib.get("score", txt)
                d["severity"] = el.attrib.get("severity", "")
            elif t == "cpe" or t == "cpe-item":
                if el.attrib.get("product"):
                    products.append(el.attrib["product"])
                if el.attrib.get("vendor"):
                    vendors.append(el.attrib["vendor"])
            elif t in ("ProductName",):
                products.append(txt)
            elif t in ("VendorName",):
                vendors.append(txt)
            elif t in ("issued", "date", "DateFirstPublished", "published") and not d["published_on"]:
                d["published_on"] = util.parse_date(txt[:10])
        d["product"] = ", ".join(dict.fromkeys(p for p in products if p))
        d["vendor_name"] = ", ".join(dict.fromkeys(v for v in vendors if v))
        if d["vuln_id"] or d["title"]:
            out.append(d)
    return out


def import_rows(rows):
    new = 0
    with db.atomic():
        for r in rows:
            v = Vulnerability.get_or_none(Vulnerability.vuln_id == r["vuln_id"])
            if v:
                for k, val in r.items():
                    if val:
                        setattr(v, k, val)
                v.save()
            else:
                Vulnerability.create(**r)
                new += 1
    return new


def _norm(s):
    return re.sub(r"[\s_\-]+", " ", unicodedata.normalize("NFKC", s or "").lower()).strip()


def match_all(min_len=3):
    """製品名（とベンダ名）が資産の機種・OS・ファーム・ソフトに含まれるものを照合候補にする。"""
    assets = list(Asset.select().where(Asset.status != "disposed"))
    hay = {a.id: _norm(" ".join(filter(None, [a.name, a.maker, a.model, a.os, a.os_version, a.firmware,
                                              a.software]))) for a in assets}
    existing = {(m.vuln_id, m.asset_id) for m in VulnMatch.select(VulnMatch.vuln, VulnMatch.asset)}
    made = 0
    with db.atomic():
        for v in Vulnerability.select():
            prods = [_norm(p) for p in re.split(r"[,、;/\n]", v.product or "") if len(_norm(p)) >= min_len]
            vendors = [_norm(p) for p in re.split(r"[,、;/\n]", v.vendor_name or "") if len(_norm(p)) >= 2]
            for a in assets:
                if (v.id, a.id) in existing:
                    continue
                h = hay[a.id]
                hit = next((p for p in prods if p in h), None)
                if hit and (not vendors or any(vn in h for vn in vendors) or len(hit) >= 6):
                    VulnMatch.create(vuln=v, asset=a, matched_by=f"製品名一致: {hit}")
                    made += 1
    return made

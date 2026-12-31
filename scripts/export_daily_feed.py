#!/usr/bin/env python3
"""
marketing-os-radar/scripts/export_daily_feed.py (v9.0 · 品牌诊断 + 受众舆情 + 国内外双轨 + 竞品社媒全景版)
1. 严格 14 天新鲜度过滤；
2. 营销案例库拆分为「国内营销与平台」与「海外与全球营销」双池，强制均衡精选 3 篇国内 + 3 篇海外（共 6 篇），并自动生成「国内外双视角·认知成长洞察」；
3. 16 家光储竞品动态按 6 大营销动作分类，优先展示社媒/战役/展会/安装商活动，并自动汇总「竞品营销打法全局雷达」；
4. 新增「爱士惟 / Solplanet 受众舆情池」（自动标注正向口碑/中性动态/负面预警，负面置顶）与「储能/工商储PCS/地面电站/智慧能源受众热议池」，并由 AI 提炼「受众舆情与品类痛点摘要」。
"""

import datetime
import glob
import json
import os
import re
import sqlite3
import hashlib
import html as html_lib
import urllib.parse
import urllib.request

BRAND_KEYWORDS = {
    "思格新能源": ["思格", "sigenergy"],
    "固德威": ["固德威", "goodwe"],
    "阳光电源": ["阳光电源", "sungrow"],
    "华为智能光伏": ["华为智能光伏", "华为数字能源", "fusionsolar", "华为储能", "华为光伏"],
    "麦田能源": ["麦田能源", "foxess", "fox ess"],
    "锦浪科技": ["锦浪", "solis"],
    "首航新能源": ["首航", "sofar"],
    "德业新能源": ["德业", "deye"],
    "隆基": ["隆基", "longi"],
    "禾迈": ["禾迈", "hoymiles"],
    "艾罗": ["艾罗", "solax"],
    "安泰新能源": ["安泰新能源", "antaisolar"],
    "爱旭": ["爱旭", "aiko"],
    "海辰储能": ["海辰储能", "hithium"],
    "华昱新": ["华昱欣", "华昱新", "hyxipower"],
    "晶科": ["晶科", "jinko"],
}

NOISE_WORDS = [
    "招聘", "股票代码", "涨停板", "跌停", "股市", "回购", "公告", "募集资金",
    "富途牛牛", "融资", "增持", "减持", "主力资金", "控股股东", "实控人",
    "证券之星", "东方财富", "对外投资", "专利授权", "ETF", "开盘涨", "上涨", "下跌", "财报", "股价",
    "suministros del sol", "enf solar", "github", "issue #", "evcc-io", "pull request",
    "daddy's tips", "ebay", "amazon", "aliexpress", "datasheet", "price list", "manual pdf",
    "buy ", "buy online", "online store", "for sale", "prices in ", "power & sun", "3buy",
    "bunnings", "u-home.vn", "wholesale", "distributor", "sizing your inverters", "error codes",
    "startup jobs", "dailyremote", "jobgether", "glassdoor", "indeed", "hiring", "vacancy",
    "manager at ", "engineer at ", "director at ", "specialist at ", "archived products",
    "technical data:", "add to cart", "€", "£", "s.r.o.", "eco-asset", "silizium.com", "indexbox", "导电涂层箔", "正极材料", "碳酸锂", "电池材料链", "市场展望", "market size", "cagr", "forecast 203"
]

ACTION_PRIORITY = {
    "社媒动态": 0,
    "品牌战役/赞助": 1,
    "展会/线下活动": 2,
    "渠道/安装商营销": 3,
    "新品/GTM发布": 4,
    "标杆/公关动态": 5,
}

SENTIMENT_PRIORITY = {"负面预警": 0, "正向口碑": 1, "中性动态": 2}


def is_noise(title: str, url: str = "") -> bool:
    t = f"{title} {url}".lower()
    return any(w.lower() in t for w in NOISE_WORDS)


def parse_date_safe(raw: str):
    if not raw:
        return None
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", str(raw))
    if not m:
        return None
    try:
        return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def is_recent(raw_date: str, max_days: int = 14) -> bool:
    d = parse_date_safe(raw_date)
    if d is None:
        return True
    delta = (datetime.date.today() - d).days
    return -1 <= delta <= max_days


def classify_comp_action(title: str, url: str = "", feed_id: str = "") -> str:
    text = f"{title} {url} {feed_id}".lower()
    if any(k in text for k in ("linkedin", "youtube", "instagram", "tiktok", "小红书", "抖音", "视频号", "公众号", "社媒", "social", "vlog", "短视频")):
        return "社媒动态"
    if any(k in text for k in ("campaign", "sponsorship", "sponsor", "ambassador", "联名", "赞助", "冠名", "品牌活动", "品牌日", "营销", "广告", "破圈", "宣传片", "tvc", "创意")):
        return "品牌战役/赞助"
    if any(k in text for k in ("intersolar", "snec", "re+", "all-energy", "genera", "exhibition", "expo", "展会", "论坛", "峰会", "亮相", "大会", "巡展")):
        return "展会/线下活动"
    if any(k in text for k in ("installer", "roadshow", "training", "webinar", "partner", "安装商", "渠道", "路演", "合作伙伴", "直播", "生态大会", "经销商")):
        return "渠道/安装商营销"
    if any(k in text for k in ("launch", "unveil", "debut", "新品", "发布会", "推出", "首秀", "全新一代", "发布")):
        return "新品/GTM发布"
    return "标杆/公关动态"


def classify_sentiment(title: str, summary: str = "") -> str:
    t = f"{title} {summary}".lower()
    if any(k in t for k in ("故障", "投诉", "避坑", "差评", "起火", "维权", "售后差", "噪音大", "报错", "召回", "issue", "problem", "fault", "error", "bad", "terrible", "broken", "fail", "warning", "complaint")):
        return "负面预警"
    if any(k in t for k in ("获奖", "第一", "认可", "推荐", "好评", "标杆", "领先", "中标", "award", "best", "top", "reliable", "recommend", "great", "excellent", "milestone")):
        return "正向口碑"
    return "中性动态"


def classify_industry_biz_line(title: str, summary: str = "") -> str:
    t = f"{title} {summary}".lower()
    if any(k in t for k in ("地面电站", "大基地", "构网型", "集中式", "300kw", "350kw", "utility scale", "utility-scale", "grid-forming", "epc")):
        return "地面电站"
    if any(k in t for k in ("工商储", "工商业储能", "pcs", "变流器", "峰谷套利", "c&i", "commercial storage", "bess")):
        return "工商储PCS"
    if any(k in t for k in ("智慧能源", "ai mode", "ai 储能", "ai 光伏", "ai能源", "虚拟电厂", "vpp", "微电网", "hems", "smart energy", "dynamic tariff")):
        return "智慧能源与AI"
    if any(k in t for k in ("储能逆变器", "储能电池", "户用储能", "户储", "光储一体", "小型工商", "hybrid inverter", "home battery", "residential storage")):
        return "户用及小工商储"
    return "户用光伏"


def call_gemini(prompt: str, timeout: int = 50):
    api_key = os.environ.get("AI_API_KEY", "").strip()
    if not api_key:
        return None
    model = os.environ.get("AI_MODEL", "gemini-3.5-flash-lite").replace("gemini/", "").strip() or "gemini-3.5-flash-lite"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    body = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"]).strip()
    except Exception as exc:
        print(f"[WARN] Gemini call skipped: {exc}")
        return None



CASE_COVERS_DIR = os.path.join("assets", "case_covers")


def is_valid_image_bytes(data: bytes) -> bool:
    if not data or len(data) < 6000 or len(data) > 3_500_000:
        return False
    return (
        data.startswith(b"\xff\xd8\xff")  # JPEG
        or data.startswith(b"\x89PNG\r\n\x1a\n")  # PNG
        or (data.startswith(b"RIFF") and data[8:12] == b"WEBP")  # WebP
    )


def guess_img_ext(data: bytes) -> str:
    if data.startswith(b"\x89PNG"):
        return ".png"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return ".webp"
    return ".jpg"


def download_cover_to_repo(img_url: str, slug: str) -> str:
    """Download a real campaign KV image into assets/case_covers/ so GitHub Pages serves it with zero hotlink failures."""
    if not img_url or not img_url.startswith("http"):
        return ""
    low = img_url.lower()
    if any(b in low for b in ("favicon", "logo_google", "googleusercontent.com/s2", ".svg", "1x1", "avatar", "icon")):
        return ""
    os.makedirs(CASE_COVERS_DIR, exist_ok=True)
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
    }
    try:
        req = urllib.request.Request(img_url, headers=headers)
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = resp.read(3_600_000)
        if not is_valid_image_bytes(data):
            return ""
        ext = guess_img_ext(data)
        h = hashlib.md5(f"{slug}:{img_url}".encode("utf-8")).hexdigest()[:12]
        fname = f"kv_{h}{ext}"
        out_path = os.path.join(CASE_COVERS_DIR, fname)
        with open(out_path, "wb") as f:
            f.write(data)
        return f"./assets/case_covers/{fname}"
    except Exception:
        return ""


def search_bing_kv_images(query: str, max_count: int = 2):
    """Fetch real campaign KV / poster image URLs from Bing Images (zero API key, works cleanly on GitHub Actions)."""
    if not query.strip():
        return []
    url = f"https://www.bing.com/images/search?q={urllib.parse.quote_plus(query)}&form=HDRSC2&first=1"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    found = []
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=10) as resp:
            page = resp.read(350_000).decode("utf-8", errors="ignore")
        # Bing embeds JSON metadata with murl (original image URL)
        for m in re.finditer(r'murl&quot;:&quot;(https?://[^&]+?)&quot;', page):
            cand = html_lib.unescape(m.group(1)).strip()
            if cand not in found and not any(b in cand.lower() for b in (".svg", "favicon", "stock", "shutterstock", "gettyimages")):
                found.append(cand)
            if len(found) >= max_count * 4:
                break
    except Exception:
        pass
    return found


def search_embeddable_video(query: str, is_cn: bool = False):
    """Find a real YouTube or Bilibili campaign video embed URL."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    }
    try:
        if is_cn:
            u = f"https://www.bing.com/videos/search?q={urllib.parse.quote_plus(query + ' bilibili')}"
            req = urllib.request.Request(u, headers=headers)
            with urllib.request.urlopen(req, timeout=8) as resp:
                page = resp.read(250_000).decode("utf-8", errors="ignore")
            bm = re.search(r'bilibili\.com/video/(BV[0-9A-Za-z]{8,14})', page)
            if bm:
                bvid = bm.group(1)
                return f"https://www.bilibili.com/video/{bvid}", f"https://player.bilibili.com/player.html?bvid={bvid}&high_quality=1&autoplay=0"
        u_yt = f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(query + (' 广告 TVC' if is_cn else ' commercial campaign'))}"
        req = urllib.request.Request(u_yt, headers=headers)
        with urllib.request.urlopen(req, timeout=8) as resp:
            page = resp.read(300_000).decode("utf-8", errors="ignore")
        ym = re.search(r'"videoId":"([A-Za-z0-9_-]{11})"', page)
        if ym:
            vid = ym.group(1)
            return f"https://www.youtube.com/watch?v={vid}", f"https://www.youtube.com/embed/{vid}"
    except Exception:
        pass
    return "", ""


def prune_old_case_covers(max_files: int = 36):
    if not os.path.isdir(CASE_COVERS_DIR):
        return
    files = [os.path.join(CASE_COVERS_DIR, f) for f in os.listdir(CASE_COVERS_DIR) if f.startswith("kv_")]
    files.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    for old in files[max_files:]:
        try:
            os.remove(old)
        except Exception:
            pass


def extract_real_url_and_visuals(url: str, brand: str = "", action: str = "", region: str = "国内营销"):
    """For each curated case, resolve publisher URL, download 1-2 real KV/poster images into assets/case_covers/, and locate an embeddable YouTube/Bilibili video."""
    res = {"realUrl": "", "coverImage": "", "coverImages": [], "videoUrl": "", "videoEmbedUrl": ""}
    slug = f"{brand}_{action}"
    raw_img_candidates = []

    if url and url.startswith("http"):
        headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml",
        }
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=8) as resp:
                final_url = resp.geturl() or url
                if "news.google.com" not in final_url and "consent.google.com" not in final_url:
                    res["realUrl"] = final_url
                    raw_html = resp.read(220_000).decode("utf-8", errors="ignore")
                    for pat in (
                        r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\'](https?://[^"\']+)["\']',
                        r'<meta[^>]+content=["\'](https?://[^"\']+)["\'][^>]+property=["\']og:image["\']',
                        r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\'](https?://[^"\']+)["\']',
                    ):
                        m = re.search(pat, raw_html, re.IGNORECASE)
                        if m:
                            raw_img_candidates.append(m.group(1).strip())
                    ym = re.search(r'(?:youtube\.com/watch\?v=|youtu\.be/|youtube\.com/embed/)([A-Za-z0-9_-]{11})', raw_html)
                    if ym:
                        vid = ym.group(1)
                        res["videoUrl"] = f"https://www.youtube.com/watch?v={vid}"
                        res["videoEmbedUrl"] = f"https://www.youtube.com/embed/{vid}"
                    bm = re.search(r'bilibili\.com/video/(BV[0-9A-Za-z]{8,14})', raw_html)
                    if bm and not res["videoEmbedUrl"]:
                        bvid = bm.group(1)
                        res["videoUrl"] = f"https://www.bilibili.com/video/{bvid}"
                        res["videoEmbedUrl"] = f"https://player.bilibili.com/player.html?bvid={bvid}&high_quality=1&autoplay=0"
        except Exception:
            pass

    # Fallback / supplement: fetch real campaign KV images via Bing Images so Google News cases ALWAYS get real KVs!
    kw = f"{brand} {action}".strip()
    if kw:
        q_img = f"{kw} 海报 主视觉" if region == "国内营销" else f"{kw} campaign ad visual"
        raw_img_candidates.extend(search_bing_kv_images(q_img, max_count=2))

    # Download up to 2 valid KV images directly into repo assets/case_covers/
    saved_paths = []
    seen_cands = set()
    for cand in raw_img_candidates:
        if cand in seen_cands:
            continue
        seen_cands.add(cand)
        local_path = download_cover_to_repo(cand, slug)
        if local_path:
            saved_paths.append(local_path)
        if len(saved_paths) >= 2:
            break

    res["coverImages"] = saved_paths
    res["coverImage"] = saved_paths[0] if saved_paths else ""

    # Locate embeddable campaign video if not already found on article page
    if not res["videoEmbedUrl"] and kw:
        v_url, v_embed = search_embeddable_video(kw, is_cn=(region == "国内营销"))
        res["videoUrl"] = v_url
        res["videoEmbedUrl"] = v_embed

    return res


def curate_balanced_cases_with_gemini(raw_cn_cases, raw_global_cases):
    cn_pool = raw_cn_cases[:12]
    gl_pool = raw_global_cases[:12]
    candidates = cn_pool + gl_pool
    if not candidates:
        return []

    lines = []
    for i, c in enumerate(candidates):
        tag = "国内营销" if i < len(cn_pool) else "海外营销"
        lines.append(f"[{i}] ({tag} | {c['date']}) {c['title']} | 来源:{c.get('sourceName','')}")

    prompt = (
        "你是一位拥有15年经验的全球品牌营销专家，正在为一位兼顾国内市场与海外品牌的营销操盘手筛选【每日国内外双轨品牌营销案例库】。\n"
        "请从下面候选列表中**强制均衡精选 6 个最高水准案例：3 个「国内营销」（含国内品牌战役、小红书/抖音/视频号/B站平台打法、本土破圈）+ 3 个「海外营销」（含全球品牌整合、跨文化表达、B2B/消费品标杆）**。\n"
        "如果某一侧候选不足3个则尽数精选并补足，坚决淘汰普通人事变动、财报新闻、水文。\n"
        "严格输出纯 JSON 数组（不要 markdown 代码块），每项包含：\n"
        "- idx: 候选编号整数(0开始)\n"
        "- region: 只能填 \"国内营销\" 或 \"海外营销\"\n"
        "- brand: 品牌名（简短准确）\n"
        "- platformFocus: 核心营销阵地（如 小红书/抖音、微信/视频号、B站/内容、线下/快闪、LinkedIn/B2B、全球整合）\n"
        "- action: 一句话概括品牌具体做了什么动作（15字内）\n"
        "- caseType: 营销类型（从以下选1个：整合 Campaign / 国内平台打法 / 品牌定位与心智 / 视觉与设计美学 / 事件/跨界营销 / B2B 破圈打法 / 高维认知沉淀）\n"
        "- title: 提炼后的中文深度标题（格式：品牌：核心观点或策略命题）\n"
        "- goal: 1. 核心动作与商业背景（60字内）\n"
        "- distilled: 2. Strategy Review 策略机制拆解（90字内）\n"
        "- excerpt: 3. 视觉、表达与平台执行看点（50字内）\n"
        "- logic: 4. 批判性判断与证据局限（80字内）\n"
        "- template: 5. 认知沉淀与工作启发（如何转化为个人品牌阅历并赋能爱士惟国内/Solplanet海外工作，85字内）\n\n"
        "候选列表：\n" + "\n".join(lines)
    )

    text = call_gemini(prompt)
    if not text:
        return (cn_pool[:3] + gl_pool[:3])

    try:
        text = text.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        parsed = json.loads(text)
        curated = []
        if isinstance(parsed, list):
            for item in parsed[:6]:
                if not isinstance(item, dict):
                    continue
                idx = item.get("idx")
                base = candidates[idx] if isinstance(idx, int) and 0 <= idx < len(candidates) else candidates[0]
                inferred_region = "国内营销" if (isinstance(idx, int) and idx < len(cn_pool)) else "海外营销"
                region = item.get("region") if item.get("region") in ("国内营销", "海外营销") else inferred_region
                vis = extract_real_url_and_visuals(base.get("url", ""), brand=str(item.get("brand") or ""), action=str(item.get("action") or ""), region=region)
                curated.append({
                    "region": region,
                    "brand": str(item.get("brand") or ""),
                    "platformFocus": str(item.get("platformFocus") or base.get("platform", "全平台")),
                    "action": str(item.get("action") or ""),
                    "caseType": str(item.get("caseType") or "整合 Campaign"),
                    "category": str(item.get("caseType") or "整合 Campaign"),
                    "title": str(item.get("title") or base["title"]),
                    "rawTitle": base.get("title", ""),
                    "url": vis["realUrl"] or base.get("url", ""),
                    "coverImage": vis["coverImage"],
                    "coverImages": vis["coverImages"],
                    "videoUrl": vis["videoUrl"],
                    "videoEmbedUrl": vis["videoEmbedUrl"],
                    "sourceName": base.get("sourceName", "精选营销案例"),
                    "platform": base.get("platform", "全平台"),
                    "date": base.get("date", datetime.date.today().isoformat()),
                    "goal": str(item.get("goal") or ""),
                    "distilled": str(item.get("distilled") or ""),
                    "excerpt": str(item.get("excerpt") or ""),
                    "logic": str(item.get("logic") or ""),
                    "template": str(item.get("template") or "")
                })
        if curated:
            return curated
    except Exception as exc:
        print(f"[WARN] AI balanced curation parse failed: {exc}")
    return (cn_pool[:3] + gl_pool[:3])


def synthesize_brand_growth_insight_with_gemini(curated_cases):
    if not curated_cases:
        return ""
    lines = [f"- [{c.get('region','国内营销')} | {c.get('platformFocus','')}] {c.get('title','')}：{c.get('distilled','')}" for c in curated_cases[:6]]
    prompt = (
        "你是一位资深全球品牌营销导师。请基于以下本期精选的【国内营销与平台案例】与【海外品牌案例】，"
        "输出一份 260 字以内的「国内外双视角·认知成长复盘」（不要 markdown 标题符号，分3点）：\n"
        "1. 国内外营销打法对照；\n"
        "2. 值得沉淀进个人长期阅历的 1 个底层营销思维模型；\n"
        "3. 对爱士惟国内（公众号/视频号/抖音/小红书）与海外（Solplanet）实战工作的 2 条具体启发。\n\n"
        + "\n".join(lines)
    )
    return call_gemini(prompt) or ""


def synthesize_competitor_playbooks_with_gemini(competitor_logs):
    lines = []
    for brand, logs in competitor_logs.items():
        if not logs:
            continue
        items = "；".join([f"[{l['platform']}] {l['title']}" for l in logs[:3]])
        lines.append(f"- {brand}：{items}")
    if not lines:
        return ""
    prompt = (
        "你是光储新能源行业品牌营销顾问。请基于近 14 天抓到的 16 家竞品动态，剔除普通公关通稿，聚焦「社媒动态、品牌战役/赞助、展会活动、安装商/渠道打法、新品 GTM」，"
        "输出 3 点精炼的中文全局简报（总计 240 字以内，不要 markdown 标题符号）：\n"
        "1. 近期最值得关注的竞品社媒与营销活动；\n"
        "2. 行业营销打法共性趋势；\n"
        "3. 给爱士惟 (AISWEI) / Solplanet 的 1-2 条差异化动作建议。\n\n"
        + "\n".join(lines[:14])
    )
    return call_gemini(prompt) or ""


def synthesize_sentiment_and_painpoints_with_gemini(brand_sentiment, industry_discussions):
    if not brand_sentiment and not industry_discussions:
        return ""
    s_lines = [f"- [{s['sentiment']}/{s['platform']}] {s['title']}" for s in brand_sentiment[:8]]
    i_lines = [f"- [{d['bizLine']}] {d['title']}" for d in industry_discussions[:10]]
    prompt = (
        "你是爱士惟 (AISWEI) 品牌策略顾问。爱士惟最新定位为「智慧能源解决方案提供商」，户用光伏市占基本第一，接下来三大核心开发重点为「户用及小型工商储能系统、中大型工商储PCS、地面电站」，AI 为战略方向但目前仅落地 AI Mode。\n"
        "请基于以下近 14 天的品牌公开舆情与行业受众热议，输出 230 字以内的 3 点反哺洞察（不要 markdown 标题符号）：\n"
        "1. 爱士惟 / Solplanet 近期公开口碑与需警惕的舆情信号；\n"
        "2. 受众对储能系统、工商储PCS、地面电站与智慧能源最焦虑的真实痛点；\n"
        "3. 反哺品牌方向与近期内容选题的 2 条务实建议（严禁夸大未落地的 AI 功能）。\n\n"
        "品牌舆情：\n" + ("\n".join(s_lines) or "暂无") + "\n\n行业与受众讨论：\n" + ("\n".join(i_lines) or "暂无")
    )
    return call_gemini(prompt) or ""



PLATFORM_MAP = {
    "douyin": "抖音",
    "weibo": "微博/知乎",
    "zhihu": "微博/知乎",
    "tieba": "微博/知乎",
    "bilibili-hot-search": "视频号",
    "toutiao": "公众号",
    "baidu": "公众号",
    "thepaper": "公众号",
    "wallstreetcn-hot": "公众号",
    "cls-hot": "公众号",
    "ifeng": "公众号",
}

def load_social_hotspots_from_news_db(today_str: str, limit: int = 12):
    """Read real multi-platform hot topics from TrendRadar's output/news/*.db (Douyin/Weibo/Zhihu/Bilibili/Toutiao/etc.)."""
    news_dbs = sorted(glob.glob(os.path.join("output", "news", "*.db")))
    if not news_dbs:
        return []
    results = []
    seen = set()
    try:
        conn = sqlite3.connect(news_dbs[-1])
        cur = conn.cursor()
        tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        for t in tables:
            cols = [c[1] for c in cur.execute(f"PRAGMA table_info({t})").fetchall()]
            if "title" not in cols:
                continue
            rows = cur.execute(f"SELECT * FROM {t} ORDER BY rowid DESC LIMIT 200").fetchall()
            # Pick balanced top items across platforms (up to 3 per platform)
            per_plat = {}
            for row in rows:
                rec = dict(zip(cols, row))
                title = (rec.get("title") or "").strip()
                if not title or title in seen or is_noise(title):
                    continue
                pid = str(rec.get("platform_id") or rec.get("source_id") or rec.get("platform") or "").lower()
                display_plat = PLATFORM_MAP.get(pid, "全网热榜")
                if display_plat == "全网热榜":
                    if "douyin" in pid:
                        display_plat = "抖音"
                    elif any(k in pid for k in ("weibo", "zhihu", "tieba")):
                        display_plat = "微博/知乎"
                    elif "bilibili" in pid:
                        display_plat = "视频号"
                    else:
                        display_plat = "公众号"
                if per_plat.get(display_plat, 0) >= 3:
                    continue
                url = (rec.get("url") or rec.get("mobile_url") or rec.get("link") or "").strip()
                rank = rec.get("rank") or rec.get("ranks") or ""
                heat = f"热榜 #{rank}" if rank else (pid or "全网热榜")
                raw_date = str(rec.get("crawled_at") or rec.get("created_at") or rec.get("first_time") or today_str)
                pub_date = (parse_date_safe(raw_date) or datetime.date.today()).isoformat()
                results.append({
                    "title": title,
                    "url": url,
                    "platform": display_plat,
                    "category": "全平台热榜",
                    "heat": str(heat),
                    "angle": f"来自 TrendRadar {pid or '全平台热榜'} 实时抓取，可结合品牌视角借势",
                    "date": pub_date
                })
                seen.add(title)
                per_plat[display_plat] = per_plat.get(display_plat, 0) + 1
                if len(results) >= limit:
                    break
            if len(results) >= limit:
                break
        conn.close()
    except Exception as exc:
        print(f"[WARN] Failed reading output/news/*.db: {exc}")
    return results



def ai_gatekeep_intel_items(items, item_type: str = "industry"):
    """Use free Gemini as a strict editorial gatekeeper: drop ALL job posts, e-commerce product pages, price lists, and spec sheets; keep only real news/marketing/user discussions with a crisp Chinese insight."""
    if not items:
        return []
    candidates = items[:20]
    lines = "\n".join([f"[{i}] ({x.get('date','')}) {x.get('title','')}" for i, x in enumerate(candidates)])
    if item_type == "sentiment":
        role_desc = "爱士惟 (AISWEI) / Solplanet 外部受众舆情与第三方口碑（只保留第三方媒体评价、安装商/用户真实评测、Reddit/知乎/论坛讨论或负面吐槽）"
        extra_sent_rule = "5. 任何品牌官方主页链接（如 Solplanet - LinkedIn）、官方App使用教程/安装视频（Tutorial / How to install）或纯品牌日常通稿（这些不是外部受众舆情）；\n"
    elif item_type == "audience":
        role_desc = "储能系统/工商储PCS/地面电站/智慧能源受众痛点与行业热议（只保留用户/安装商/EPC真实选型讨论、回本/安全/并网痛点、政策变化与终端趋势）"
        extra_sent_rule = "5. 任何上游原材料/矿产/化工新闻（如正极材料、锂矿、导电箔、电池材料链）或付费市场研究报告广告（如 IndexBox、Market Forecast 2035）；\n"
    else:
        role_desc = "光储行业与竞品营销情报（必须是有价值的品牌动作、展会、新品发布、行业趋势或深度报道）"
        extra_sent_rule = ""
    prompt = (
        f"你是严格的品牌情报主编，正在审核【{role_desc}】列表。\n"
        "请**坚决剔除**以下所有非舆情/垃圾条目：\n"
        "1. 任何英文/中文招聘信息（如 Sales Manager / Service Engineer / Jobs / Careers）；\n"
        "2. 任何电商产品售卖页、报价页、库存页（含型号+价格/kWh/买/Archived products）；\n"
        "3. 任何纯产品参数表、说明书、故障代码手册（Technical data / Datasheet / Error codes）；\n"
        "4. 与目标品牌或光储营销毫无关系的杂讯；\n"
        f"{extra_sent_rule}"
        "只保留真正有阅读价值的高质量条目（宁缺毋滥，如果全都是垃圾就输出空数组 []）。\n"
        "严格输出纯 JSON 数组（不要 markdown 代码块），每项包含：\n"
        "- idx: 保留条目的原编号整数\n"
        "- angle: 一句25字以内的中文关注点/切入建议（不要照抄原英文标题）\n"
        + ("- sentiment: 只能填 \"正向口碑\"、\"中性动态\" 或 \"负面预警\"\n" if item_type == "sentiment" else "")
        + f"\n候选列表：\n{lines}"
    )
    text = call_gemini(prompt)
    if not text:
        return candidates
    try:
        text = text.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        parsed = json.loads(text)
        if isinstance(parsed, list):
            kept = []
            for entry in parsed:
                if not isinstance(entry, dict):
                    continue
                idx = entry.get("idx")
                if isinstance(idx, int) and 0 <= idx < len(candidates):
                    obj = dict(candidates[idx])
                    if entry.get("angle"):
                        if item_type in ("sentiment", "audience"):
                            obj["note"] = str(entry["angle"])
                        else:
                            obj["angle"] = str(entry["angle"])
                    if item_type == "sentiment" and entry.get("sentiment") in ("正向口碑", "中性动态", "负面预警"):
                        obj["sentiment"] = entry["sentiment"]
                    kept.append(obj)
            print(f"[OK] AI gatekeeper ({item_type}): kept {len(kept)}/{len(candidates)} high-signal items.")
            return kept
    except Exception as exc:
        print(f"[WARN] AI gatekeeper ({item_type}) skipped: {exc}")
    return candidates


def main():
    today = datetime.date.today().isoformat()
    rss_dbs = sorted(glob.glob(os.path.join("output", "rss", "*.db")))
    if not rss_dbs:
        print("[WARN] No RSS sqlite db found under output/rss/")
        return

    db_path = rss_dbs[-1]
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()

    hotspots = []
    raw_cn_cases = []
    raw_global_cases = []
    seen_case_titles = set()
    competitor_logs = {k: [] for k in BRAND_KEYWORDS}
    seen_brand_titles = {k: set() for k in BRAND_KEYWORDS}
    brand_sentiment = []
    seen_sent_titles = set()
    industry_discussions = []
    seen_ind_titles = set()

    tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
    for t in tables:
        cols = [c[1] for c in cur.execute(f"PRAGMA table_info({t})").fetchall()]
        if "title" not in cols:
            continue
        rows = cur.execute(f"SELECT * FROM {t} ORDER BY rowid DESC LIMIT 800").fetchall()
        for row in rows:
            rec = dict(zip(cols, row))
            title = (rec.get("title") or "").strip()
            url = (rec.get("url") or rec.get("link") or "").strip()
            summary = (rec.get("summary") or rec.get("description") or "").strip()
            feed_id = str(rec.get("feed_id") or rec.get("source_id") or rec.get("feed_name") or "").lower()
            raw_date = str(rec.get("published_at") or rec.get("created_at") or today)
            pub_date = (parse_date_safe(raw_date) or datetime.date.today()).isoformat()

            if not title or is_noise(title, url):
                continue
            if not is_recent(raw_date, max_days=14):
                continue

            # 1. Domestic & Global Marketing Cases
            is_cn_case = any(k in feed_id for k in ("brand-cases-cn", "brand-platforms-cn")) or any(
                d in url.lower() for d in ("socialbeta", "digitaling", "adquan", "brandstar", "meihua", "topys", "socialone")
            )
            is_global_case = "brand-cases-global" in feed_id or any(
                d in url.lower() for d in ("thedrum", "adweek", "marketingdive", "campaignlive")
            )
            if is_cn_case or is_global_case:
                if title not in seen_case_titles:
                    seen_case_titles.add(title)
                    item = {
                        "title": title,
                        "url": url,
                        "summary": summary[:160] if summary else "",
                        "region": "海外营销" if (is_global_case and not is_cn_case) else "国内营销",
                        "platform": "海外媒体" if (is_global_case and not is_cn_case) else "国内营销与平台",
                        "sourceName": "The Drum / Adweek / Campaign" if (is_global_case and not is_cn_case) else "品牌星球 / SocialBeta / 数英 / 广告门 / 平台营销",
                        "date": pub_date
                    }
                    if is_global_case and not is_cn_case:
                        raw_global_cases.append(item)
                    else:
                        raw_cn_cases.append(item)
                continue

            # 2. AISWEI / Solplanet Brand Sentiment & Public Mentions (STRICT: title MUST mention 爱士惟 / AISWEI / Solplanet!)
            t_low = title.lower()
            is_own_brand = any(k in t_low for k in ("爱士惟", "aiswei", "solplanet"))
            if is_own_brand and title not in seen_sent_titles:
                seen_sent_titles.add(title)
                plat_label = "Reddit/海外社区" if "reddit" in url.lower() else ("ProductReview" if "productreview" in url.lower() else ("LinkedIn" if "linkedin" in (t_low + url.lower() + feed_id) else ("知乎/中文社区" if "zhihu" in url.lower() else "公开舆情")))
                brand_sentiment.append({
                    "title": title,
                    "url": url,
                    "platform": plat_label,
                    "sentiment": classify_sentiment(title, summary),
                    "date": pub_date,
                    "note": summary[:140] if summary else "点击原文查看完整受众讨论或报道。"
                })

            # 3. Industry & Audience Pain-Point Discussions (Storage / C&I PCS / Utility-Scale / Smart Energy)
            is_ind_feed = any(k in feed_id for k in ("pv-storage-audience", "pv-utility-smart"))
            if is_ind_feed and title not in seen_ind_titles:
                seen_ind_titles.add(title)
                plat_label = "Reddit/海外社区" if "reddit" in url.lower() else ("知乎/中文讨论" if "zhihu" in url.lower() else "行业与受众热议")
                industry_discussions.append({
                    "title": title,
                    "url": url,
                    "bizLine": classify_industry_biz_line(title, summary),
                    "platform": plat_label,
                    "date": pub_date,
                    "note": summary[:140] if summary else ""
                })
                continue

            action_tag = classify_comp_action(title, url, feed_id)

            if is_own_brand:
                hotspots.append({
                    "title": title,
                    "url": url,
                    "platform": "LinkedIn" if "linkedin" in (t_low + url.lower() + feed_id) else "公众号",
                    "heat": "自有/舆情监测",
                    "angle": summary[:100] if summary else "爱士惟 / Solplanet 最新公开动态，点击直达原文",
                    "date": pub_date
                })
            elif len(hotspots) < 10 and any(k in t_low for k in ("爱士惟", "aiswei", "solplanet", "思格", "固德威", "阳光电源", "华为智能光伏", "华为数字能源", "麦田能源", "锦浪", "首航", "德业", "隆基", "禾迈", "艾罗", "安泰新能源", "爱旭", "海辰储能", "华昱欣", "晶科", "sigenergy", "goodwe", "sungrow", "fusionsolar", "fox ess", "solis", "sofar", "deye", "longi", "hoymiles", "solax", "aiko", "hithium", "jinko")):
                hotspots.append({
                    "title": title,
                    "url": url,
                    "platform": action_tag,
                    "category": "营销情报",
                    "heat": action_tag,
                    "angle": summary[:100] if summary else "近14天光储营销与行业动态，点击查看原文",
                    "date": pub_date
                })

            for brand, kws in BRAND_KEYWORDS.items():
                if any(kw in t_low for kw in kws):
                    if title not in seen_brand_titles[brand]:
                        seen_brand_titles[brand].add(title)
                        competitor_logs[brand].append({
                            "title": title,
                            "url": url,
                            "platform": action_tag,
                            "date": pub_date,
                            "note": summary[:140] if summary else "点击链接查看原文详情。"
                        })

    conn.close()

    for brand in list(competitor_logs.keys()):
        logs = competitor_logs[brand]
        logs.sort(key=lambda x: (ACTION_PRIORITY.get(x["platform"], 9), -(parse_date_safe(x["date"]) or datetime.date.today()).toordinal()))
        competitor_logs[brand] = logs[:8]

    brand_sentiment.sort(key=lambda x: (SENTIMENT_PRIORITY.get(x["sentiment"], 9), -(parse_date_safe(x["date"]) or datetime.date.today()).toordinal()))
    competitor_logs = {k: v for k, v in competitor_logs.items() if v}

    curated_cases = curate_balanced_cases_with_gemini(raw_cn_cases, raw_global_cases)
    growth_insight = synthesize_brand_growth_insight_with_gemini(curated_cases)
    playbook_summary = synthesize_competitor_playbooks_with_gemini(competitor_logs)
    sentiment_summary = synthesize_sentiment_and_painpoints_with_gemini(brand_sentiment, industry_discussions)

    clean_rss_hotspots = ai_gatekeep_intel_items(hotspots, item_type="industry")
    brand_sentiment = ai_gatekeep_intel_items(brand_sentiment, item_type="sentiment")
    industry_discussions = ai_gatekeep_intel_items(industry_discussions, item_type="audience")
    social_hotspots = load_social_hotspots_from_news_db(today, limit=12)
    merged_hotspots = (social_hotspots + clean_rss_hotspots)[:22]

    payload = {
        "updatedAt": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "hotspots": merged_hotspots,
        "brandCases": curated_cases,
        "brandGrowthInsight": growth_insight,
        "competitorLogs": competitor_logs,
        "competitorPlaybookSummary": playbook_summary,
        "brandSentiment": brand_sentiment[:20],
        "industryDiscussions": industry_discussions[:24],
        "sentimentSummary": sentiment_summary
    }

    prune_old_case_covers(max_files=36)
    with open("daily_feed.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print(f"[OK] v9 daily_feed.json: {len(payload['hotspots'])} hotspots, {len(payload['brandCases'])} cases, {len(competitor_logs)} brands, {len(payload['brandSentiment'])} sentiment, {len(payload['industryDiscussions'])} industry discussions.")


if __name__ == "__main__":
    main()

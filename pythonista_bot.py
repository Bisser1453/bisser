import os
import time
import traceback
from datetime import datetime, timedelta

import requests
from PIL import Image, ImageDraw, ImageFont

BOT_TOKEN = os.getenv("BOT_TOKEN", "8226967792:AAEZx-QTMODhRFB00-f7EILvKx_QGbvm_YE")
CHAT_ID = os.getenv("CHAT_ID", "541625280")
API_KEY = os.getenv("API_KEY", "5c6f86e60933e82293ae8bd0917f7f7a")

# ----------  AYARLAR
BASE_URL = "https://v3.football.api-sports.io"
HEADERS = {"x-apisports-key": API_KEY}

# Görünüm / filtre
THRESHOLD = 70  # %70 altı kırmızı, üstü yeşil
MAX_MATCHES_PER_DAY = 10  # çok uzamasın
TODAY_RANGE = (9, 16)  # 09:00–15:59 (üst sınır hariç)
TOMORROW_RANGE = (16, 24)  # 16:00–23:59

# ----------  TELEGRAM  ----------

def send_telegram(text):
    try:
        url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
        r = requests.post(
            url,
            data={"chat_id": CHAT_ID, "text": text, "parse_mode": "Markdown"},
            timeout=20,
        )
        r.raise_for_status()
    except Exception as e:
        print("Telegram metin hatası:", e)


def send_telegram_photo(path, caption=""):
    try:
        url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto"
        with open(path, "rb") as f:
            r = requests.post(
                url,
                data={"chat_id": CHAT_ID, "caption": caption, "parse_mode": "Markdown"},
                files={"photo": f},
                timeout=40,
            )
            r.raise_for_status()
    except Exception as e:
        print("Telegram fotoğraf hatası:", e)


def send_error(ctx, exc):
    err = "".join(traceback.format_exception_only(type(exc), exc)).strip()
    send_telegram(f"🔴 *Hata* — {ctx}\n`{err}`")


# ----------  API  ----------

def api_get(path, params=None, timeout=20):
    url = f"{BASE_URL}/{path.lstrip('/')}"
    r = requests.get(url, headers=HEADERS, params=params or {}, timeout=timeout)
    r.raise_for_status()
    return r.json()


def with_retry(func, *a, **kw):
    delay = 1
    for _ in range(3):
        try:
            return func(*a, **kw)
        except requests.HTTPError as e:
            sc = getattr(e.response, "status_code", 0)
            if sc in (429, 500, 502, 503, 504):
                time.sleep(delay)
                delay *= 2
                continue
            raise
        except Exception:
            time.sleep(delay)
            delay *= 2
    return None


def fixtures_for_date(dt_iso):
    """Return list of dicts: home, away, league, ids, season, kickoff (HH:MM) & hour"""
    p = {"date": dt_iso, "timezone": "Europe/Istanbul"}
    js = api_get("fixtures", p)
    out = []
    for it in js.get("response", []):
        home = it["teams"]["home"]["name"]
        hid = it["teams"]["home"]["id"]
        away = it["teams"]["away"]["name"]
        aid = it["teams"]["away"]["id"]
        lg = it["league"]["name"]
        lgid = it["league"]["id"]
        season = it["league"]["season"]
        ds = it["fixture"]["date"]
        try:
            dt = datetime.fromisoformat(ds.replace("Z", "+00:00"))
            hhmm = dt.strftime("%H:%M")
            hour = int(dt.strftime("%H"))
        except Exception:
            hhmm = "--:--"
            hour = 0
        out.append(
            {
                "home": home,
                "away": away,
                "league": lg,
                "home_id": hid,
                "away_id": aid,
                "league_id": lgid,
                "season": season,
                "kickoff": hhmm,
                "kickoff_hour": hour,
            }
        )
    return out


def in_range(h, lo, hi):
    # hi exclusive
    try:
        return lo <= int(h) < hi
    except Exception:
        return False


# ----------  FORM / H2H  ----------

def get_team_form(team_id, n=5):
    """son n maç: win%, gf_avg, ga_avg, pts_avg"""
    js = api_get("fixtures", {"team": team_id, "last": n})
    res = js.get("response", [])
    wins = draws = loss = gf = ga = 0
    for f in res:
        sc = f["score"]["fulltime"] or {}
        h = f["teams"]["home"]
        a = f["teams"]["away"]
        hg = sc.get("home") or 0
        ag = sc.get("away") or 0
        if h["id"] == team_id:
            gf += hg
            ga += ag
            if hg > ag:
                wins += 1
            elif hg == ag:
                draws += 1
            else:
                loss += 1
        else:
            gf += ag
            ga += hg
            if ag > hg:
                wins += 1
            elif ag == hg:
                draws += 1
            else:
                loss += 1
    n = max(1, len(res))
    return {
        "n": len(res),
        "win_pct": int(round(100 * wins / n)),
        "pts_avg": round((wins * 3 + draws) / n, 1),
        "gf_avg": round(gf / n, 2),
        "ga_avg": round(ga / n, 2),
    }


def get_h2h(home_id, away_id, n=5):
    js = api_get("fixtures/headtohead", {"h2h": f"{home_id}-{away_id}", "last": n})
    res = js.get("response", [])
    wins_h = draws = wins_a = gf = ga = 0
    for f in res:
        sc = f["score"]["fulltime"] or {}
        h = f["teams"]["home"]
        a = f["teams"]["away"]
        hg = sc.get("home") or 0
        ag = sc.get("away") or 0
        if h["id"] == home_id:
            gf += hg
            ga += ag
            if hg > ag:
                wins_h += 1
            elif hg == ag:
                draws += 1
            else:
                wins_a += 1
        else:
            gf += ag
            ga += hg
            if ag > hg:
                wins_h += 1
            elif ag == hg:
                draws += 1
            else:
                wins_a += 1
    n = max(1, len(res))
    return {
        "n": len(res),
        "home_win_pct": int(round(100 * wins_h / n)),
        "draw_pct": int(round(100 * draws / n)),
        "away_win_pct": int(round(100 * wins_a / n)),
        "gf_avg": round(gf / n, 2),
        "ga_avg": round(ga / n, 2),
    }


# ----------  ANALİZ  ----------

def clamp(x, lo=50, hi=90):
    return max(lo, min(hi, int(round(x))))


def analyze(m):
    """Form + H2H ile güven yüzdeleri"""
    hid, aid = m["home_id"], m["away_id"]
    hf = with_retry(get_team_form, hid) or {
        "win_pct": 50,
        "pts_avg": 1.0,
        "gf_avg": 1.0,
        "ga_avg": 1.0,
    }
    af = with_retry(get_team_form, aid) or {
        "win_pct": 50,
        "pts_avg": 1.0,
        "gf_avg": 1.0,
        "ga_avg": 1.0,
    }
    hh = with_retry(get_h2h, hid, aid) or {"home_win_pct": 50, "away_win_pct": 50}

    score_home = (
        0.35 * hf["win_pct"]
        + 0.25 * hf["pts_avg"] * 10
        + 0.20 * (hf["gf_avg"] + af["ga_avg"]) * 6
        + 0.20 * hh["home_win_pct"]
    )
    score_away = (
        0.35 * af["win_pct"]
        + 0.25 * af["pts_avg"] * 10
        + 0.20 * (af["gf_avg"] + hf["ga_avg"]) * 6
        + 0.20 * hh["away_win_pct"]
    )

    total = max(1, score_home + score_away)
    ms1 = clamp(50 + (score_home - score_away) / total * 50)
    ms2 = clamp(50 + (score_away - score_home) / total * 50)
    ms0 = clamp(100 - max(ms1, ms2))

    if max(ms1, ms2) - ms0 < 5:
        ms_side, ms_conf = "0", ms0
    elif ms1 >= ms2:
        ms_side, ms_conf = "1", ms1
    else:
        ms_side, ms_conf = "2", ms2

    # İlk yarı
    iy1 = clamp(ms1 - 5)
    iy2 = clamp(ms2 - 5)
    if abs(iy1 - iy2) <= 3:
        iy_side, iy_conf = "0", clamp((iy1 + iy2) / 2 - 5)
    else:
        if iy1 > iy2:
            iy_side, iy_conf = "1", iy1
        else:
            iy_side, iy_conf = "2", iy2
    iyms_label = f"{iy_side}/{ms_side}"
    iyms_conf = clamp(min(iy_conf, ms_conf))

    # Goller
    avg_goals = (hf["gf_avg"] + af["gf_avg"] + hf["ga_avg"] + af["ga_avg"]) / 2.0
    o15 = clamp(60 + (avg_goals - 2.2) * 20)
    o25 = clamp(55 + (avg_goals - 2.6) * 20)
    iy05 = clamp(55 + (avg_goals - 1.0) * 25)
    btts = clamp(
        55
        + (15 if (hf["gf_avg"] > 0.9 and af["gf_avg"] > 0.9) else 0)
        + (avg_goals - 2.3) * 15
    )
    ga, ga_lbl = clamp(60 + (avg_goals - 2.4) * 15), "2–4"

    diff = abs(ms1 - ms2)
    if diff <= 5 or ms_side == "0":
        cs_pick = "12"
    elif ms_side == "1" and ms_conf < THRESHOLD:
        cs_pick = "1X"
    elif ms_side == "2" and ms_conf < THRESHOLD:
        cs_pick = "X2"
    else:
        cs_pick = ""

    return {
        "ms_side": ms_side,
        "ms_conf": ms_conf,
        "iyms_label": iyms_label,
        "iyms_conf": iyms_conf,
        "iy05": iy05,
        "o15": o15,
        "o25": o25,
        "btts": btts,
        "ga": ga,
        "ga_lbl": ga_lbl,
        "cs_pick": cs_pick,
    }


# ----------  GÖRSEL (TEK SÜTUN KART) ----------

def _load_font(size):
    for p in [
        "/System/Library/Fonts/Helvetica.ttc",
        "/System/Library/Fonts/Core/Helvetica.ttc",
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/Library/Fonts/Arial.ttf",
    ]:
        try:
            return ImageFont.truetype(p, size)
        except Exception:
            continue
    return ImageFont.load_default()


def _text_size(drw, text, font):
    try:
        b = drw.textbbox((0, 0), text, font=font)
        return b[2] - b[0], b[3] - b[1]
    except Exception:
        return drw.textsize(text, font=font)


def _badge(drw, x, y, text, ok=True, font=None):
    font = font or _load_font(22)
    pad_x, pad_y = 12, 8
    tw, th = _text_size(drw, text, font)
    bw, bh = tw + 2 * pad_x, th + 2 * pad_y
    fill = (212, 245, 221) if ok else (253, 219, 219)
    bord = (67, 160, 71) if ok else (198, 40, 40)
    try:
        drw.rounded_rectangle(
            [x, y, x + bw, y + bh], radius=10, fill=fill, outline=bord, width=2
        )
    except Exception:
        drw.rectangle([x, y, x + bw, y + bh], fill=fill, outline=bord, width=2)
    drw.text((x + pad_x, y + pad_y), text, font=font, fill=(20, 20, 20))
    return bw, bh


def render_single_column(
    cards,
    title="Günlük Analiz",
    out_path="cards_01.png",
    card_w=760,
    card_h=300,
    gap=22,
    margin=26,
    header_h=80,
    threshold=THRESHOLD,
):
    if cards:
        total_cards_h = len(cards) * card_h + max(0, len(cards) - 1) * gap
    else:
        total_cards_h = card_h
    h = margin * 2 + header_h + total_cards_h
    w = margin * 2 + card_w
    img = Image.new("RGB", (w, h), (245, 246, 248))
    drw = ImageDraw.Draw(img)

    f_title = _load_font(34)
    f_name = _load_font(30)
    f_sub = _load_font(22)
    f_stat = _load_font(22)
    drw.text((margin, margin), title, font=f_title, fill=(22, 24, 28))
    y = margin + header_h

    for m in cards:
        x = margin
        try:
            drw.rounded_rectangle(
                [x, y, x + card_w, y + card_h],
                radius=16,
                fill=(255, 255, 255),
                outline=(225, 227, 232),
                width=2,
            )
        except Exception:
            drw.rectangle(
                [x, y, x + card_w, y + card_h],
                fill=(255, 255, 255),
                outline=(225, 227, 232),
                width=2,
            )

        drw.text((x + 22, y + 18), m["title"], font=f_name, fill=(18, 20, 23))
        drw.text((x + 22, y + 60), m["sub"], font=f_sub, fill=(90, 96, 102))

        left_x, right_x = x + 22, x + card_w // 2 + 10
        yy, step = y + 105, 40
        metrics = m["metrics"][:8] + [("", None)] * max(0, 8 - len(m["metrics"]))
        for row in range(4):
            lab, pct = metrics[row * 2]
            if lab:
                txt = f"{lab} {pct}%" if pct is not None else lab
                _badge(
                    drw,
                    left_x,
                    yy + row * step,
                    txt,
                    ok=(pct is None or pct >= threshold),
                    font=f_stat,
                )
            lab, pct = metrics[row * 2 + 1]
            if lab:
                txt = f"{lab} {pct}%" if pct is not None else lab
                _badge(
                    drw,
                    right_x,
                    yy + row * step,
                    txt,
                    ok=(pct is None or pct >= threshold),
                    font=f_stat,
                )
        y += card_h + gap

    img.save(out_path, "PNG", optimize=True)
    return out_path


def build_cards_from_matches(matches):
    cards = []
    for m in matches:
        try:
            r = analyze(m)
            tags = [
                (f"MS{r['ms_side']}", r["ms_conf"]),
                (f"İYMS {r['iyms_label']}", r["iyms_conf"]),
            ]
            if r.get("cs_pick"):
                tags.append((f"ÇŞ {r['cs_pick']}", None))
            tags += [
                ("İY0.5", r["iy05"]),
                ("1.5Ü", r["o15"]),
                ("2.5Ü", r["o25"]),
                ("KG", r["btts"]),
                (f"GA ({r['ga_lbl']})", r["ga"]),
            ]
            cards.append(
                {
                    "title": f"{m['home']} – {m['away']}",
                    "sub": f"{m['league']} • {m.get('kickoff', '--:--')}",
                    "metrics": tags,
                }
            )
        except Exception as e:
            print("card error:", e)
    return cards


def chunk(arr, n):
    for i in range(0, len(arr), n):
        yield arr[i : i + n]


# ----------  RAPOR  ----------

def run_report():
    try:
        today_iso = datetime.now().strftime("%Y-%m-%d")
        tomor_iso = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")

        t_all = fixtures_for_date(today_iso)
        y_all = fixtures_for_date(tomor_iso)

        tlist = [
            m for m in t_all if in_range(m["kickoff_hour"], *TODAY_RANGE)
        ][:MAX_MATCHES_PER_DAY]
        ylist = [
            m for m in y_all if in_range(m["kickoff_hour"], *TOMORROW_RANGE)
        ][:MAX_MATCHES_PER_DAY]

        # Kartları üret
        cards_today = build_cards_from_matches(tlist)
        cards_tomor = build_cards_from_matches(ylist)
        all_cards = cards_today + cards_tomor

        if not all_cards:
            send_telegram("⚠️ Uygun maç bulunamadı.")
            return

        # Sayfa sayfa çiz ve gönder (6 kart/sayfa)
        page_no = 0
        for page in chunk(all_cards, 6):
            page_no += 1
            out = f"cards_{page_no:02d}.png"
            title = f"Günlük Analiz • Sayfa {page_no}"
            render_single_column(page, title=title, out_path=out, threshold=THRESHOLD)
            send_telegram_photo(out, caption=f"🖼 {title}")

        send_telegram("🟢 Rapor bitti.")
    except Exception as e:
        send_error("run_report", e)


# ----------  MANUEL ÇALIŞTIRMA ----------
if __name__ == "__main__":
    send_telegram("🟢 Bot (Pythonista) başlıyor...")
    run_report()

"""
March Madness Trading Dashboard
================================
Run with:  streamlit run mm_dashboard.py

First time setup:
  pip install streamlit requests
  streamlit run mm_dashboard.py

To use live odds:
  Get a free API key at https://the-odds-api.com
  Paste it into the sidebar when the app loads
"""

import streamlit as st
import requests
import json
import time
import datetime

# ── Page config ───────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="March Madness Trading",
    page_icon="🏀",
    layout="wide",
)

# ── Constants ─────────────────────────────────────────────────────────────────
CONTRACT   = 64
HALF_KELLY = 0.5
MAX_POS    = 200

# ── Bracket adjustments ───────────────────────────────────────────────────────
BRACKET_ADJ = {
    "Michigan":  +0.08,
    "Duke":      -0.08,
    "Florida":   -0.05,
    "Houston":   +0.10,
}

# ── Hardcoded fallback odds (DraftKings, Mar 17 2026) ─────────────────────────
FALLBACK = [
    ("Duke",           1, "ACC",      330),
    ("Michigan",       1, "Big Ten",  350),
    ("Arizona",        1, "Big 12",   400),
    ("Florida",        1, "SEC",      700),
    ("Houston",        2, "Big 12",  1000),
    ("UConn",          2, "Big East",1700),
    ("Illinois",       3, "Big Ten", 1900),
    ("Iowa State",     2, "Big 12",  2200),
    ("Purdue",         2, "Big Ten", 3500),
    ("Michigan State", 3, "Big Ten", 4000),
    ("Kansas",         4, "Big 12",  5000),
    ("Arkansas",       4, "SEC",     5000),
    ("St. John's",     3, "Big East",5000),
    ("Gonzaga",        4, "WCC",     5500),
    ("Virginia",       5, "ACC",     6000),
    ("Vanderbilt",     5, "SEC",     6500),
    ("Wisconsin",      5, "Big Ten", 7000),
    ("Tennessee",      6, "SEC",     9000),
    ("Nebraska",       6, "Big Ten",10000),
    ("Kentucky",       6, "SEC",    10000),
    ("Alabama",        7, "SEC",    10000),
    ("UNC",            7, "ACC",    11000),
    ("Texas Tech",     7, "Big 12", 11000),
    ("Louisville",     8, "ACC",    12000),
    ("BYU",            8, "Big 12", 13000),
    ("UCLA",           8, "Big Ten",13000),
    ("Iowa",           9, "Big Ten",20000),
    ("Clemson",        9, "ACC",    20000),
    ("NC State",      11, "ACC",    20000),
    ("Missouri",      10, "SEC",    25000),
    ("Villanova",     10, "Big East",25000),
    ("Utah State",    10, "MWC",    25000),
    ("Saint Mary's",  11, "WCC",    25000),
    ("Ohio State",    11, "Big Ten",25000),
    ("Northern Iowa", 10, "MVC",    25000),
    ("Miami OH",      11, "MAC",    25000),
    ("SMU",           12, "ACC",    35000),
    ("Akron",         12, "MAC",    35000),
    ("McNeese",       12, "Southland",35000),
    ("VCU",           12, "A-10",   40000),
    ("Drake",         13, "MVC",    50000),
    ("Santa Clara",   13, "WCC",    50000),
    ("Yale",          13, "Ivy",    50000),
    ("High Point",    14, "Big South",100000),
    ("Kennesaw St",   14, "C-USA",  100000),
    ("North Dakota St",14,"Summit", 100000),
    ("Lipscomb",      14, "ASUN",   100000),
    ("Colgate",       14, "Patriot",100000),
    ("Samford",       15, "SoCon",  100000),
    ("Norfolk St",    15, "MEAC",   100000),
    ("FGCU",          15, "ASUN",   100000),
    ("Wofford",       15, "SoCon",  100000),
    ("Tennessee St",  15, "OVC",    100000),
    ("Sacramento St", 15, "Big West",100000),
    ("Tarleton St",   15, "WAC",    100000),
    ("UMBC",          16, "Am East",200000),
    ("Howard",        16, "MEAC",   200000),
    ("Lehigh",        16, "Patriot",200000),
    ("Prairie View",  16, "SWAC",   200000),
    ("Penn",          16, "Ivy",    200000),
    ("Siena",         16, "MAAC",   200000),
    ("Furman",        16, "SoCon",  200000),
    ("LIU",           16, "NEC",    200000),
    ("Bryant",        16, "NEC",    200000),
    ("Nebraska Omaha",16, "Summit", 200000),
]

# ── Session state defaults ────────────────────────────────────────────────────
if "eliminated" not in st.session_state:
    st.session_state.eliminated = set()
if "positions" not in st.session_state:
    st.session_state.positions = []
if "last_fetch" not in st.session_state:
    st.session_state.last_fetch = None
if "live_odds" not in st.session_state:
    st.session_state.live_odds = None

# ── Core math ─────────────────────────────────────────────────────────────────
def american_to_prob(odds):
    return 100 / (odds + 100) if odds > 0 else abs(odds) / (abs(odds) + 100)

def compute_fair_values(teams, eliminated):
    active = [t for t in teams if t["team"] not in eliminated]
    overround = sum(american_to_prob(t["odds"]) for t in active)
    result = []
    for t in teams:
        if t["team"] in eliminated:
            result.append({**t, "fv": 0.0, "overround": overround, "eliminated": True})
            continue
        rp  = american_to_prob(t["odds"])
        vfp = rp / overround
        rfv = vfp * CONTRACT
        adj = BRACKET_ADJ.get(t["team"], 0)
        fv  = rfv * (1 + adj)
        result.append({**t, "raw_fv": rfv, "fv": fv, "adj": adj,
                        "overround": overround, "eliminated": False})
    return sorted(result, key=lambda x: -x["fv"])

def round_half(x):
    return round(x * 2) / 2

def make_market(fv, seed):
    half = 2.0 if seed == 1 else 1.5
    return max(0.5, round_half(fv - half)), round_half(fv + half)

def kelly_size(fv, price, side):
    if side == "buy":
        prob = fv / CONTRACT
        b    = (CONTRACT - price) / price
        edge = prob * b - (1 - prob)
        f    = edge / b if b > 0 else 0
    else:
        prob = 1 - fv / CONTRACT
        b    = price / (CONTRACT - price) if CONTRACT > price else 0
        edge = prob * b - (1 - prob)
        f    = edge / b if b > 0 else 0
    return max(0, min(MAX_POS, int(f * HALF_KELLY * MAX_POS)))

# ── Live odds fetch ───────────────────────────────────────────────────────────
def fetch_live_odds(api_key):
    url = "https://api.the-odds-api.com/v4/sports/basketball_ncaab_championship_winner/odds"
    params = {
        "apiKey":     api_key,
        "markets":    "outrights",
        "bookmakers": "draftkings",
        "oddsFormat": "american",
    }
    try:
        r = requests.get(url, params=params, timeout=10)
        r.raise_for_status()
        data = r.json()
    except Exception as e:
        return None, str(e)

    seed_map = {t[0]: (t[1], t[2]) for t in FALLBACK}
    teams = []
    for event in data:
        for bk in event.get("bookmakers", []):
            if bk["key"] != "draftkings":
                continue
            for mkt in bk.get("markets", []):
                if mkt["key"] != "outrights":
                    continue
                for outcome in mkt.get("outcomes", []):
                    name = outcome["name"]
                    seed, conf = seed_map.get(name, (0, ""))
                    teams.append({"team": name, "seed": seed,
                                  "conf": conf, "odds": int(outcome["price"])})
    if teams:
        return teams, None
    return None, "No data returned"

def get_teams(api_key):
    if api_key:
        teams, err = fetch_live_odds(api_key)
        if teams:
            st.session_state.live_odds = teams
            st.session_state.last_fetch = datetime.datetime.now()
            return teams, True
        st.warning(f"Live fetch failed: {err}. Using fallback odds.")
    if st.session_state.live_odds:
        return st.session_state.live_odds, True
    return [{"team": t[0], "seed": t[1], "conf": t[2], "odds": t[3]}
            for t in FALLBACK], False

# ── Sidebar ───────────────────────────────────────────────────────────────────
with st.sidebar:
    st.title("🏀 MM Trading")
    st.divider()

    api_key = st.secrets.get("ODDS_API_KEY", "") or st.text_input(
        "Odds API key",
        type="password",
        placeholder="Already configured — leave blank",
    )

    auto_refresh = st.checkbox("Auto-refresh odds", value=False)
    refresh_mins = st.slider("Refresh interval (min)", 5, 60, 15,
                              disabled=not auto_refresh)

    if st.button("Refresh now", use_container_width=True):
        st.session_state.live_odds = None

    if st.session_state.last_fetch:
        st.caption(f"Last fetch: {st.session_state.last_fetch.strftime('%H:%M:%S')}")

    st.divider()
    st.subheader("Eliminations")
    st.caption("Mark teams as they lose. Fair values auto-update.")

    teams_raw, is_live = get_teams(api_key)
    all_names = [t["team"] for t in teams_raw]

    for name in sorted(st.session_state.eliminated):
        col1, col2 = st.columns([3, 1])
        col1.write(f"~~{name}~~")
        if col2.button("✕", key=f"restore_{name}"):
            st.session_state.eliminated.discard(name)
            st.rerun()

    new_elim = st.selectbox(
        "Eliminate team",
        ["— select —"] + [n for n in all_names
                          if n not in st.session_state.eliminated],
        key="elim_select",
    )
    if new_elim != "— select —":
        if st.button("Mark eliminated", use_container_width=True):
            st.session_state.eliminated.add(new_elim)
            st.rerun()

    st.divider()
    st.caption("Built for Duke FINTECH · Tim Brown's Options Class")

# ── Auto-refresh logic ────────────────────────────────────────────────────────
if auto_refresh and api_key:
    last = st.session_state.last_fetch
    if last is None or (datetime.datetime.now() - last).total_seconds() > refresh_mins * 60:
        teams_raw, is_live = get_teams(api_key)

# ── Compute ───────────────────────────────────────────────────────────────────
teams = compute_fair_values(teams_raw, st.session_state.eliminated)
active = [t for t in teams if not t["eliminated"]]

# ── Header ────────────────────────────────────────────────────────────────────
st.title("March Madness Trading Dashboard")
source = "🟢 Live DraftKings" if is_live else "🟡 Fallback odds (Mar 17)"
st.caption(f"{source} · {len(active)} teams remaining · "
           f"Overround: {active[0]['overround']:.1%}" if active else source)

# ── Metric cards ──────────────────────────────────────────────────────────────
c1, c2, c3, c4 = st.columns(4)
c1.metric("Teams remaining", len(active))
c2.metric("Eliminated", len(st.session_state.eliminated))
c3.metric("Top fair value",
          f"${active[0]['fv']:.2f} ({active[0]['team']})" if active else "—")
c4.metric("Overround",
          f"{active[0]['overround']:.1%}" if active else "—")

st.divider()

# ── Tabs ──────────────────────────────────────────────────────────────────────
tab1, tab2, tab3, tab4 = st.tabs(
    ["📊 Fair values", "🔍 Market checker", "📋 My positions", "📱 WhatsApp markets"]
)

# ── Tab 1: Fair values ────────────────────────────────────────────────────────
with tab1:
    show_all = st.checkbox("Show all teams (incl. eliminated)", value=False)
    display  = teams if show_all else active

    rows = []
    for t in display:
        if t["eliminated"]:
            rows.append({
                "Team": t["team"], "Seed": t["seed"], "Conf": t["conf"],
                "DK odds": f"+{t['odds']:,}",
                "Fair value": "ELIMINATED",
                "Bracket adj": "—",
                "Your market": "—",
            })
        else:
            bid, offer = make_market(t["fv"], t["seed"])
            adj = t.get("adj", 0)
            adj_str = f"+{adj:.0%}" if adj > 0 else f"{adj:.0%}" if adj < 0 else "—"
            rows.append({
                "Team": t["team"], "Seed": t["seed"], "Conf": t["conf"],
                "DK odds": f"+{t['odds']:,}",
                "Fair value": f"${t['fv']:.2f}",
                "Bracket adj": adj_str,
                "Your market": f"${bid:.1f} / ${offer:.1f}",
            })

    st.dataframe(rows, use_container_width=True, hide_index=True,
                 column_config={
                     "Fair value": st.column_config.TextColumn(width="small"),
                     "Your market": st.column_config.TextColumn(width="medium"),
                 })

# ── Tab 2: Market checker ─────────────────────────────────────────────────────
with tab2:
    st.subheader("Paste a class market — get a signal")

    fv_map = {t["team"]: t for t in active}
    active_names = [t["team"] for t in active]

    col_a, col_b, col_c = st.columns([2, 1, 1])
    ck_team  = col_a.selectbox("Team", active_names, key="ck_team")
    ck_bid   = col_b.number_input("Class bid $", min_value=0.0, step=0.5, key="ck_bid")
    ck_offer = col_c.number_input("Class offer $", min_value=0.0, step=0.5, key="ck_offer")

    if st.button("Check this market", type="primary"):
        if ck_bid >= ck_offer:
            st.error("Bid must be less than offer.")
        elif ck_team not in fv_map:
            st.error("Team not found.")
        else:
            t  = fv_map[ck_team]
            fv = t["fv"]
            buy_edge  = (fv - ck_offer) / ck_offer
            sell_edge = (ck_bid - fv)   / ck_bid if ck_bid > 0 else -1

            if buy_edge > 0.10:
                sz = kelly_size(fv, ck_offer, "buy")
                st.success(f"**BUY {ck_team} at ${ck_offer:.1f}**  —  "
                           f"Fair value ${fv:.2f}, edge +{buy_edge:.1%}, "
                           f"half-Kelly size: {sz} contracts")
                st.code(f"{ck_team} — {sz} BOT at {ck_offer:.1f}")
            elif sell_edge > 0.10:
                sz = kelly_size(fv, ck_bid, "sell")
                st.error(f"**SELL {ck_team} at ${ck_bid:.1f}**  —  "
                         f"Fair value ${fv:.2f}, edge +{sell_edge:.1%}, "
                         f"half-Kelly size: {sz} contracts")
                st.code(f"{ck_team} — {sz} SLD at {ck_bid:.1f}")
            else:
                bid_mkt, offer_mkt = make_market(fv, t["seed"])
                if fv < ck_bid:
                    reason = f"Fair value ${fv:.2f} is below the bid — edge only {sell_edge:.1%}, below 10% threshold"
                elif fv > ck_offer:
                    reason = f"Fair value ${fv:.2f} is above the offer — edge only {buy_edge:.1%}, below 10% threshold"
                else:
                    reason = f"Fair value ${fv:.2f} sits between bid and offer"
                st.info(f"**Pass** — {reason}. Your tighter market: ${bid_mkt:.1f} / ${offer_mkt:.1f}")
                st.code(f"{ck_team} — {bid_mkt:.1f} bid / {offer_mkt:.1f} offered")

            st.caption(
                f"**Math:** DK +{t['odds']:,} → raw prob "
                f"{american_to_prob(t['odds']):.2%} → vig-free "
                f"{american_to_prob(t['odds'])/t['overround']:.2%} → "
                f"raw FV ${t.get('raw_fv', fv):.2f}"
                + (f" → bracket adj {t.get('adj',0):+.0%} → ${fv:.2f}" 
                   if t.get('adj', 0) != 0 else "")
            )

# ── Tab 3: Positions ──────────────────────────────────────────────────────────
with tab3:
    st.subheader("My positions")

    with st.expander("Add position"):
        p1, p2, p3, p4, p5 = st.columns(5)
        p_team  = p1.selectbox("Team", active_names, key="p_team")
        p_side  = p2.selectbox("Side", ["Long", "Short"], key="p_side")
        p_size  = p3.number_input("Contracts", 1, 200, 10, key="p_size")
        p_entry = p4.number_input("Entry $", 0.0, 64.0, step=0.5, key="p_entry")
        p_mkt   = p5.number_input("Current mkt $", 0.0, 64.0, step=0.5, key="p_mkt")
        if st.button("Add", type="primary"):
            st.session_state.positions.append({
                "team": p_team, "side": p_side, "size": p_size,
                "entry": p_entry, "mkt": p_mkt,
            })
            st.rerun()

    if not st.session_state.positions:
        st.caption("No positions yet.")
    else:
        total_pnl = 0
        rows = []
        for i, p in enumerate(st.session_state.positions):
            fv  = fv_map.get(p["team"], {}).get("fv", 0)
            pnl = (p["mkt"] - p["entry"]) * p["size"] if p["side"] == "Long" \
                  else (p["entry"] - p["mkt"]) * p["size"]
            ev  = (fv - p["mkt"]) / p["mkt"] if p["mkt"] > 0 else 0
            total_pnl += pnl
            rows.append({
                "Team": p["team"], "Side": p["side"],
                "Size": p["size"], "Entry $": p["entry"],
                "Mkt $": p["mkt"], "Fair val $": f"${fv:.2f}",
                "EV": f"{ev:+.1%}", "PnL $": f"${pnl:+.0f}",
            })

        st.dataframe(rows, use_container_width=True, hide_index=True)

        col_pnl, col_del = st.columns([3, 1])
        pnl_color = "normal" if total_pnl >= 0 else "inverse"
        col_pnl.metric("Total PnL", f"${total_pnl:+.0f}")
        if col_del.button("Clear all positions"):
            st.session_state.positions = []
            st.rerun()

# ── Tab 4: WhatsApp markets ───────────────────────────────────────────────────
with tab4:
    st.subheader("Markets to post — copy and paste into WhatsApp")
    st.caption("Showing seed 1–4 only. Wide spreads for price discovery.")

    top_seeds = [t for t in active if t["seed"] <= 4]
    for t in top_seeds:
        bid, offer = make_market(t["fv"], t["seed"])
        adj = t.get("adj", 0)
        adj_note = f"  *(draw adj {adj:+.0%})*" if adj != 0 else ""
        msg = f"{t['team']} — {bid:.1f} bid / {offer:.1f} offered"
        col1, col2 = st.columns([4, 1])
        col1.code(msg)
        col1.caption(f"Fair value ${t['fv']:.2f}{adj_note}")
        col2.write("")

    st.divider()
    st.subheader("One-sided bids (where you have conviction)")
    st.caption("Only post the side you actually want to trade.")
    for t in top_seeds:
        bid, _ = make_market(t["fv"], t["seed"])
        st.code(f"{t['team']} — {bid:.1f} bid")

# ── Auto-refresh trigger ──────────────────────────────────────────────────────
if auto_refresh and api_key:
    time.sleep(refresh_mins * 60)
    st.rerun()

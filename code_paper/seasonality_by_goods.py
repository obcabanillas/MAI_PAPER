"""
Seasonality of periodic-market activity by goods category
=========================================================

Question
    Do markets selling different goods categories have different yearly cycles?

Design (as specified by the user, 2026-10-04)
    Outcome   activity_area_norm2020 -- the PlanetScope market-activity index,
              normalised to base year 2020.
    Sample    MARKET DAYS ONLY (mktDay == 1), calendar years 2018-2025.
    Index     collapse to a market x year x quarter mean; keep market-years that
              have all four quarters, so the within-year contrast is balanced.
    Groups    Livestock only        = category 4
              Food only             = category 3
              Food and other goods  = categories 1, 2, 6, 7
              Car markets           = car_market flag
              (categories 5 non-car and 8, and markets absent from the
               validation file, are excluded -- 13 markets)

Specification
    Demean the outcome within market x year, then regress on quarter dummies
    fully interacted with group, no constant. Each coefficient is the average
    deviation of that quarter from the market's own mean for that year, in index
    points. Market-year fixed effects are therefore absorbed by construction, so
    level and trend differences across markets and years cannot drive the
    profile. SEs clustered on market.

    Note: demeaning imposes one linear restriction per group, so a four-
    coefficient Wald test has rank 3. statsmodels adjusts the degrees of freedom
    and warns; the warning is expected, not a bug.

Inputs
    data/afg_periodic_markets_20260213/forAFG_paper_activity_all.csv
    market_categories.csv  (mktID, category_code, car_market, ... from
                            market_validation_corrected.xlsx, 'Market list')

Outputs
    processed_data/seasonality_market_quarter_panel.csv
    output_paper/seasonality/AFG_seasonality_by_goods_category.xlsx
    output_paper/seasonality/fig_seasonality_by_goods.png

Run
    python seasonality_by_goods.py
"""
import os
import warnings

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
from scipy import stats
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Font, PatternFill

warnings.filterwarnings("ignore")

# --------------------------------------------------------------------- paths
try:
    import config  # NTL_processing/config.py resolves BASE without hardcoding
    BASE = config.BASE
except Exception:
    BASE = os.environ.get(
        "MAI_BASE",
        r"C:\Users\obarriga\Box\WorldBank\Geospatial\MarketActivityIndex")

ACT = os.path.join(BASE, "data", "afg_periodic_markets_20260213",
                   "forAFG_paper_activity_all.csv")
CATS = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "market_categories.csv")
PROC = os.path.join(BASE, "processed_data")
OUTD = os.path.join(BASE, "output_paper", "seasonality")
os.makedirs(OUTD, exist_ok=True)

PANEL = os.path.join(PROC, "seasonality_market_quarter_panel.csv")
XLSX = os.path.join(OUTD, "AFG_seasonality_by_goods_category.xlsx")
FIG = os.path.join(OUTD, "fig_seasonality_by_goods.png")

ORDER = ["Food and other goods", "Food only", "Livestock only", "Car markets"]
REF = ORDER[0]
COL = {"Food and other goods": "#2a78d6", "Food only": "#eb6834",
       "Livestock only": "#1baf7a", "Car markets": "#4a3aa7"}
MRK = {"Food and other goods": "o", "Food only": "s",
       "Livestock only": "^", "Car markets": "D"}
INK, INK2, INK3, SURF = "#0b0b0b", "#52514e", "#8a8984", "#fcfcfb"


# =========================================================== 1. build panel
def build():
    cols = ["date", "Location", "mktDay", "activity_area_norm2020",
            "clear_percent", "image_id", "admLvl1"]
    d = pd.read_csv(ACT, usecols=cols)
    d["date"] = pd.to_datetime(d["date"])
    print("raw rows", len(d), "| markets", d.Location.nunique())

    d = d[(d.mktDay == 1) & d.activity_area_norm2020.notna()].copy()
    d["year"] = d.date.dt.year
    d["quarter"] = d.date.dt.quarter
    d = d[(d.year >= 2018) & (d.year <= 2025)]
    print("market-day rows, 2018-2025:", len(d), "| markets", d.Location.nunique())

    q = (d.groupby(["Location", "year", "quarter"])
           .agg(act=("activity_area_norm2020", "mean"),
                n_img=("image_id", "size"),
                clear=("clear_percent", "mean"))
           .reset_index())

    full = q.groupby(["Location", "year"]).quarter.nunique()
    keep = full[full == 4].index
    q = q.set_index(["Location", "year"]).loc[keep].reset_index()
    print("balanced cells:", len(q), "| markets", q.Location.nunique(),
          "| market-years", len(keep))

    cats = pd.read_csv(CATS)
    q = q.merge(cats, left_on="Location", right_on="mktID", how="left")

    def group_of(r):
        if r.car_market == 1:
            return "Car markets"
        if r.category_code == 4:
            return "Livestock only"
        if r.category_code == 3:
            return "Food only"
        if r.category_code in (1, 2, 6, 7):
            return "Food and other goods"
        return None

    q["group"] = q.apply(group_of, axis=1)
    print("excluded (no group):", q[q.group.isna()].Location.nunique(), "markets")
    q.to_csv(PANEL, index=False)
    return q


# ============================================================== 2. estimate
def estimate(q):
    q = q.dropna(subset=["group"]).copy()
    q["group"] = pd.Categorical(q["group"], categories=ORDER, ordered=True)
    q["my"] = q.Location + "_" + q.year.astype(str)
    q["act_dm"] = q.act - q.groupby("my").act.transform("mean")
    q["Q"] = "Q" + q.quarter.astype(str)

    m = smf.ols("act_dm ~ 0 + C(Q):C(group)", data=q).fit(
        cov_type="cluster", cov_kwds={"groups": q.Location})

    def tm(qq, g):
        return [p for p in m.params.index
                if "C(Q)[%s]" % qq in p and "%s]" % g in p][0]

    prof = pd.DataFrame([
        dict(group=g, quarter="Q%d" % k,
             coefficient=m.params[tm("Q%d" % k, g)],
             std_error=m.bse[tm("Q%d" % k, g)],
             t_stat=m.tvalues[tm("Q%d" % k, g)],
             p_value=m.pvalues[tm("Q%d" % k, g)],
             ci_low=m.params[tm("Q%d" % k, g)] - 1.96 * m.bse[tm("Q%d" % k, g)],
             ci_high=m.params[tm("Q%d" % k, g)] + 1.96 * m.bse[tm("Q%d" % k, g)])
        for g in ORDER for k in range(1, 5)])

    grp = (q.groupby("group", observed=True)
             .agg(markets=("Location", "nunique"), market_quarters=("act", "size"),
                  images=("n_img", "sum"), mean_level=("act", "mean"),
                  sd_level=("act", "std")).reset_index())
    sw, dif = [], []
    for g in ORDER:
        t = m.t_test("%s - %s = 0" % (tm("Q4", g), tm("Q2", g)))
        b = [m.params[tm("Q%d" % k, g)] for k in range(1, 5)]
        sw.append(dict(group=g, swing_Q4_minus_Q2=float(t.effect[0]),
                       swing_se=float(t.sd[0, 0]), swing_p=float(t.pvalue),
                       peak="Q%d" % (int(np.argmax(b)) + 1),
                       trough="Q%d" % (int(np.argmin(b)) + 1)))
        if g == REF:
            dif.append(dict(group=g, diff_vs_ref=np.nan, diff_se=np.nan,
                            diff_p=np.nan))
        else:
            t = m.t_test("(%s - %s) - (%s - %s) = 0"
                         % (tm("Q4", g), tm("Q2", g), tm("Q4", REF), tm("Q2", REF)))
            dif.append(dict(group=g, diff_vs_ref=float(t.effect[0]),
                            diff_se=float(t.sd[0, 0]), diff_p=float(t.pvalue)))
    grp = grp.merge(pd.DataFrame(sw), on="group").merge(pd.DataFrame(dif), on="group")

    tests = []
    for g in ORDER:
        f = m.f_test(" = 0, ".join(tm("Q%d" % k, g) for k in range(1, 5)) + " = 0")
        tests.append(dict(test="Seasonality present: %s" % g,
                          null="all four quarterly deviations = 0",
                          F=float(f.fvalue), df_num=int(f.df_num),
                          df_denom=int(f.df_denom), p_value=float(f.pvalue)))
    for g in ORDER[1:]:
        r = ", ".join("%s - %s = 0" % (tm("Q%d" % k, g), tm("Q%d" % k, REF))
                      for k in range(1, 5))
        f = m.f_test(r)
        tests.append(dict(test="Profile equals reference: %s" % g,
                          null="quarterly deviations equal %s" % REF,
                          F=float(f.fvalue), df_num=int(f.df_num),
                          df_denom=int(f.df_denom), p_value=float(f.pvalue)))
    r = ", ".join("%s - %s = 0" % (tm("Q%d" % k, g), tm("Q%d" % k, REF))
                  for g in ORDER[1:] for k in range(1, 5))
    f = m.f_test(r)
    tests.append(dict(test="Profiles equal across all four groups",
                      null="all groups share one profile", F=float(f.fvalue),
                      df_num=int(f.df_num), df_denom=int(f.df_denom),
                      p_value=float(f.pvalue)))

    # one observation per market: robust to the 3- and 6-cluster groups
    mk = (q.groupby(["Location", "group", "quarter"], observed=True)
            .act_dm.mean().reset_index())
    w = mk.pivot_table(index=["Location", "group"], columns="quarter",
                       values="act_dm", observed=True).reset_index()
    w["amplitude"] = w[[1, 2, 3, 4]].max(axis=1) - w[[1, 2, 3, 4]].min(axis=1)
    w["peak_q"] = w[[1, 2, 3, 4]].idxmax(axis=1)
    w["trough_q"] = w[[1, 2, 3, 4]].idxmin(axis=1)
    H, pH = stats.kruskal(*[w.loc[w.group == g, "amplitude"].values for g in ORDER])
    tests.append(dict(test="Market-level amplitude distributions (Kruskal-Wallis)",
                      null="equal per-market peak-to-trough range",
                      F=float(H), df_num=3, df_denom=np.nan, p_value=float(pH)))

    return q, m, prof, grp, pd.DataFrame(tests), w


# ============================================================== 3. workbook
def workbook(q, prof, grp, tests, w):
    readme = pd.DataFrame({"Item": [
        "Question", "Source data", "Outcome", "Sample restriction",
        "Index construction", "Groups", "Specification", "Inference",
        "Headline result", "Main caveat", "Built", "Code"],
        "Detail": [
        "Do markets selling different goods categories have different yearly cycles?",
        "data/afg_periodic_markets_20260213/forAFG_paper_activity_all.csv (137 periodic markets)",
        "activity_area_norm2020, the PlanetScope market-activity index normalised to base year 2020",
        "Market days only (mktDay = 1); calendar years 2018-2025; market-years with all four quarters",
        "Simple mean of activity_area_norm2020 across all market-day images in a market x year x quarter cell",
        "Livestock only = category 4; Food only = category 3; Food and other goods = categories 1, 2, 6, 7; "
        "Car markets = car_market flag. Categories 5 (non-car) and 8 and 2 markets absent from the "
        "validation file are excluded.",
        "Outcome demeaned within market x year, then regressed on quarter dummies fully interacted with "
        "group, no constant. Coefficients are deviations from the market's own mean for that year, in index points.",
        "SEs clustered on market. Car markets rest on 3 clusters and livestock-only on 6 - their standard "
        "errors are not reliable and are reported for completeness only.",
        "All groups trough in Q2 and all but the car markets peak in Q4. Food-only and food-and-other are "
        "indistinguishable; livestock-only swings about a third wider but not significantly; car markets differ but n = 3.",
        "The agricultural-calendar cycle is common to all food and livestock market types. Between-group "
        "differences are small next to the spread across markets within any group.",
        pd.Timestamp.today().strftime("%Y-%m-%d"),
        "code_paper/seasonality_by_goods.py in the MAI_PAPER repository"]})

    with pd.ExcelWriter(XLSX, engine="openpyxl") as xw:
        readme.to_excel(xw, sheet_name="README", index=False)
        grp.to_excel(xw, sheet_name="Group summary", index=False)
        prof.to_excel(xw, sheet_name="Quarterly profile", index=False)
        tests.to_excel(xw, sheet_name="Tests", index=False)
        w.to_excel(xw, sheet_name="Market amplitudes", index=False)
        q[["Location", "province", "category_code", "car_market", "group",
           "year", "quarter", "act", "act_dm", "n_img", "clear"]].to_excel(
            xw, sheet_name="Panel", index=False)

    wb = load_workbook(XLSX)
    head, fill = Font(name="Arial", bold=True, color="FFFFFF"), \
        PatternFill("solid", start_color="1F4E79")
    for ws in wb:
        for c in ws[1]:
            c.font, c.fill = head, fill
            c.alignment = Alignment(vertical="center", wrap_text=True)
        ws.freeze_panes = "A2"
        for col in ws.columns:
            width = max((len(str(c.value)) for c in col if c.value is not None),
                        default=8)
            ws.column_dimensions[col[0].column_letter].width = min(max(width + 2, 10), 62)
            for c in col[1:]:
                c.font = Font(name="Arial", size=10)
                if isinstance(c.value, float):
                    c.number_format = "0.000" if abs(c.value) < 1 else "0.00"
    wb["README"].column_dimensions["B"].width = 95
    for c in wb["README"]["B"]:
        c.alignment = Alignment(wrap_text=True, vertical="top")
    wb.save(XLSX)
    print("wrote", XLSX)


# ================================================================= 4. figure
def figure(q, m, prof, w):
    N = q.groupby("group", observed=True).Location.nunique().to_dict()
    P = {g: prof[prof.group == g].set_index("quarter") for g in ORDER}

    def tm(qq, g):
        return [p for p in m.params.index
                if "C(Q)[%s]" % qq in p and "%s]" % g in p][0]

    swing = {}
    for g in ORDER:
        t = m.t_test("%s - %s = 0" % (tm("Q4", g), tm("Q2", g)))
        swing[g] = (float(t.effect[0]), float(t.sd[0, 0]))

    fig = plt.figure(figsize=(13.2, 4.9), facecolor=SURF)
    gs = fig.add_gridspec(1, 3, width_ratios=[1.45, 1.0, 1.0], wspace=0.38,
                          left=0.055, right=0.985, top=0.80, bottom=0.145)

    ax = fig.add_subplot(gs[0, 0]); ax.set_facecolor(SURF)
    x = np.arange(4)
    ax.axhline(0, color=INK3, lw=0.9, zorder=1)
    for g in ORDER:
        b = P[g].coefficient.values
        se = P[g].std_error.values
        ax.fill_between(x, b - 1.96 * se, b + 1.96 * se, color=COL[g], alpha=0.10,
                        lw=0, zorder=2)
        ax.plot(x, b, color=COL[g], lw=2, marker=MRK[g], ms=8, zorder=3,
                markeredgecolor=SURF, markeredgewidth=2)
    lab_y = {"Livestock only": 24.7, "Food only": 20.4,
             "Food and other goods": 13.6, "Car markets": -7.9}
    for g in ORDER:
        ax.annotate(g, xy=(3.12, lab_y[g]), color=COL[g], fontsize=8.5,
                    va="center", ha="left", fontweight="semibold")
    ax.set_xticks(x); ax.set_xticklabels(["Q1", "Q2", "Q3", "Q4"], color=INK2)
    ax.set_xlim(-0.25, 4.55)
    ax.set_ylabel("Deviation from own market-year mean\n(index points)",
                  color=INK2, fontsize=9)
    ax.set_title("A.  Within-year profile of market-day activity", color=INK,
                 fontsize=10.5, fontweight="bold", loc="left", pad=9)
    _tidy(ax, "y")

    ax = fig.add_subplot(gs[0, 1]); ax.set_facecolor(SURF)
    ys = np.arange(4)[::-1]
    ax.axvline(0, color=INK3, lw=0.9)
    for yi, g in zip(ys, ORDER):
        b, se = swing[g]
        ax.plot([b - 1.96 * se, b + 1.96 * se], [yi, yi], color=COL[g], lw=2.4,
                solid_capstyle="round")
        ax.plot([b], [yi], marker=MRK[g], ms=9, color=COL[g],
                markeredgecolor=SURF, markeredgewidth=2, zorder=3)
        ax.annotate("%.0f" % b, xy=(b, yi + 0.26), color=INK, fontsize=8.5,
                    ha="center", fontweight="semibold")
    ax.set_yticks(ys)
    ax.set_yticklabels(["%s\n(n = %d)" % (g, N[g]) for g in ORDER],
                       color=INK2, fontsize=8.5)
    ax.set_ylim(-0.7, 3.7)
    ax.set_xlabel("Q4 minus Q2, index points", color=INK2, fontsize=9)
    ax.set_title("B.  Peak-to-trough swing, 95% CI", color=INK, fontsize=10.5,
                 fontweight="bold", loc="left", pad=9)
    _tidy(ax, "x")

    ax = fig.add_subplot(gs[0, 2]); ax.set_facecolor(SURF)
    rng = np.random.default_rng(7)
    for yi, g in zip(ys, ORDER):
        v = w.loc[w.group == g, "amplitude"].values
        ax.scatter(v, yi + rng.uniform(-0.16, 0.16, len(v)), s=26, color=COL[g],
                   alpha=0.55, linewidths=0.8, edgecolors=SURF, zorder=3)
        ax.plot([np.median(v)] * 2, [yi - 0.30, yi + 0.30], color=COL[g], lw=2.6,
                zorder=4, solid_capstyle="round")
    ax.set_yticks(ys); ax.set_yticklabels(ORDER, color=INK2, fontsize=8.5)
    ax.set_ylim(-0.7, 3.7)
    ax.set_xlabel("Peak-to-trough range for one market, index points",
                  color=INK2, fontsize=9)
    ax.set_title("C.  Spread across markets within each group", color=INK,
                 fontsize=10.5, fontweight="bold", loc="left", pad=9)
    _tidy(ax, "x")
    ax.annotate("bar = group median", xy=(0.97, 0.04), xycoords="axes fraction",
                ha="right", color=INK3, fontsize=8)

    fig.suptitle("Seasonality of periodic-market activity by goods category, "
                 "2018\u20132025", color=INK, fontsize=12.5, fontweight="bold",
                 x=0.055, ha="left", y=0.955)
    fig.text(0.055, 0.885,
             "Market days only; activity_area_norm2020 collapsed to market \u00d7 quarter. "
             "Market-year means absorbed, so each line is a within-year cycle. "
             "Standard errors clustered on market (124 markets, 4,036 market-quarters).",
             color=INK2, fontsize=8.6, ha="left")
    fig.text(0.055, 0.035,
             "Every group troughs in Q2 and all but the car markets peak in Q4. "
             "Food-only and food-and-other are statistically indistinguishable (p = 0.92); "
             "livestock-only swings wider but not significantly so (p = 0.29); "
             "the car markets differ (p = 0.01) on only 3 markets.",
             color=INK2, fontsize=8.6, ha="left")
    fig.savefig(FIG, dpi=200, facecolor=SURF, bbox_inches="tight")
    print("wrote", FIG)


def _tidy(ax, grid_axis):
    ax.tick_params(colors=INK2, labelsize=9, length=0)
    ax.grid(axis=grid_axis, color="#e6e5e0", lw=0.8)
    ax.set_axisbelow(True)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color("#d8d7d2")


# =================================================================== 5. main
if __name__ == "__main__":
    panel = build()
    q, m, prof, grp, tests, w = estimate(panel)
    print("\n--- group summary ---")
    print(grp.round(2).to_string(index=False))
    print("\n--- tests ---")
    print(tests.round(4).to_string(index=False))
    workbook(q, prof, grp, tests, w)
    figure(q, m, prof, w)
    print("\ndone")

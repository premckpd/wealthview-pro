import streamlit as st
import casparser
import pandas as pd
import io
import re
import numpy as np
import plotly.express as px
from pyxirr import xirr
from datetime import datetime

# 1. HELPER FUNCTIONS & CACHING
@st.cache_data
def parse_cas_files(uploaded_files, pdf_password):
    """Parses CAS PDFs and aggregates data to prevent duplicates."""
    aggregated_schemes = {}
    for f in uploaded_files:
        try:
            data = casparser.read_cas_pdf(io.BytesIO(f.getvalue()), pdf_password)
            for folio in data.folios:
                f_num = str(folio.folio).strip()
                for s in folio.schemes:
                    sn = str(s.scheme)
                    key = f"{f_num}_{sn}".strip()
                    val_obj = getattr(s, 'valuation', None)
                    u = safe_float(getattr(val_obj, 'balance', getattr(s, 'close', 0)))
                    n = safe_float(getattr(val_obj, 'nav', getattr(s, 'nav', 0)))
                    if key not in aggregated_schemes:
                        is_debt = any(kw in sn.upper() for kw in ['DEBT', 'LIQUID', 'CASH', 'BOND', 'ARBITRAGE', 'SAVINGS'])
                        aggregated_schemes[key] = {
                            "name": sn, "folio": f_num, "clean": clean_fund_name(sn),
                            "val": u * n, "units": u, "nav": n, "invested": 0.0,
                            "group": 'Debt' if is_debt else 'Equity', "txns": []
                        }
                        
                    for txn in s.transactions:
                        amt = safe_float(getattr(txn, 'amount', 0))
                        u_txn = safe_float(getattr(txn, 'units', 0))
                        n_txn = safe_float(getattr(txn, 'nav', 0))
                        desc = str(getattr(txn, 'description', '')).upper()

                        if amt == 0 and u_txn != 0 and n_txn != 0:
                            amt = abs(u_txn) * n_txn

                        if u_txn < 0:
                            amt = -abs(amt)
                        elif u_txn > 0:
                            amt = abs(amt)
                        else:
                            if any(word in desc for word in ['PAYOUT', 'DIVIDEND', 'TAX', 'STT', 'STAMP']):
                                amt = -abs(amt)
                            else:
                                amt = abs(amt)

                        if amt != 0:
                            aggregated_schemes[key]["txns"].append({'date': pd.to_datetime(txn.date), 'amount': amt})
                            aggregated_schemes[key]["invested"] += amt
                            
        except Exception as e:
            st.error(f"Error parsing {f.name}: {e}")
    return aggregated_schemes

def format_indian_commas(number, decimals=0):
    if number is None: return "0"
    is_neg = number < 0
    number = abs(number)
    str_num = f"{number:.{decimals}f}"
    main, dec = str_num.split(".") if "." in str_num else (str_num, "")
    last_three = main[-3:]
    others = main[:-3]
    if others != '':
        others = re.sub(r'(\d+?)(?=(\d{2})+$)', r'\1,', others)
        formatted = others + "," + last_three
    else: formatted = last_three
    if dec: formatted += "." + dec
    return f"-{formatted}" if is_neg else formatted

def safe_float(value):
    try:
        if value is None: return 0.0
        val_str = str(value).replace('%', '').replace(',', '').replace('(', '-').replace(')', '').strip()
        if not val_str or val_str.lower() in ['nan', 'na', '-']: return 0.0
        return float(val_str)
    except (ValueError, TypeError): return 0.0

def clean_fund_name(name):
    terms = [r'-?\s*Direct\s*Plan', r'-?\s*Direct\s*Growth', r'-?\s*Direct', 
             r'-?\s*Growth\s*Option', r'-?\s*Growth\s*Plan', r'-?\s*Growth', 
             r'\(Non\s*-Demat\)', r'-?\s*Plan', r'Reg\s*Growth', r'-?\s*G$',
             r'Mutual\s*Fund', r'Standard\s*Multicap']
    cleaned = str(name)
    for t in terms: cleaned = re.sub(t, '', cleaned, flags=re.IGNORECASE)
    cleaned = cleaned.replace("PPFAS", "Parag Parikh")
    return cleaned.strip().rstrip('-').strip()

# 2. PAGE CONFIG & MODERN STYLING
st.set_page_config(page_title="WealthView Pro", layout="wide", page_icon="✨")

st.markdown("""<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');
    html, body, [class*="css"] { font-family: 'Inter', sans-serif; }
    .stApp { background-color: #fafaf9; }

    /* --- COLORFUL & MINIMALIST SUMMARY CARDS --- */
    .glass-summary-grid {
        display: grid;
        grid-template-columns: 1.5fr 1fr 1fr;
        gap: 20px;
        margin-bottom: 40px;
    }
    .glass-card {
        background: #ffffff;
        border: 1px solid #f1f5f9;
        border-radius: 20px;
        padding: 24px;
        box-shadow: 0 10px 25px -5px rgba(0, 0, 0, 0.05), 0 8px 10px -6px rgba(0, 0, 0, 0.01);
        transition: transform 0.2s ease;
    }
    .glass-card:hover { transform: translateY(-3px); }
    
    .glass-card-primary { background: linear-gradient(135deg, #eff6ff 0%, #ffffff 100%); border-left: 5px solid #3b82f6; }
    .glass-card-purple { background: linear-gradient(135deg, #faf5ff 0%, #ffffff 100%); border-left: 5px solid #a855f7; }
    .glass-card-success { background: linear-gradient(135deg, #f0fdf4 0%, #ffffff 100%); border-left: 5px solid #10b981; }
    .glass-card-danger { background: linear-gradient(135deg, #fef2f2 0%, #ffffff 100%); border-left: 5px solid #ef4444; }

    .m-label { color: #64748b; font-size: 0.8rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.08em; margin-bottom: 12px; }
    .m-value-main { color: #0f172a; font-size: 2.5rem; font-weight: 800; letter-spacing: -0.03em; margin: 0; }
    .m-value-sub { color: #1e293b; font-size: 1.5rem; font-weight: 700; margin: 0; }
    
    .trend-pill {
        display: inline-flex;
        align-items: center;
        padding: 6px 12px;
        border-radius: 20px;
        font-size: 0.85rem;
        font-weight: 700;
        margin-top: 14px;
        box-shadow: 0 2px 5px rgba(0,0,0,0.05);
    }
    .trend-up { background: #dcfce7; color: #166534; }
    .trend-down { background: #fee2e2; color: #991b1b; }

    /* --- TAB STYLING --- */
    .stTabs [data-baseweb="tab-list"] { gap: 10px; border-bottom: 2px solid #f1f5f9; padding-bottom: 5px; }
    .stTabs [data-baseweb="tab"] { height: 50px; background-color: transparent !important; border: none !important; color: #64748b !important; font-size: 1rem !important; border-radius: 8px 8px 0 0; padding: 0 16px;}
    .stTabs [data-baseweb="tab"]:hover { background-color: #f8fafc !important; color: #3b82f6 !important; }
    .stTabs [data-baseweb="tab"][aria-selected="true"] { color: #0f172a !important; border-bottom: 3px solid #3b82f6 !important; font-weight: 700 !important; }
    
    /* --- FUND CARDS --- */
    .fund-card-split { display: flex; background: white; border-radius: 16px; overflow: hidden; border: 1px solid #e2e8f0; margin-bottom: 20px; box-shadow: 0 4px 6px -1px rgba(0,0,0,0.02); }
    .pane-left { flex: 0 0 45%; padding: 20px; background: #f8fafc; border-right: 1px dashed #cbd5e1; }
    .pane-right { flex: 1; padding: 20px; display: flex; flex-direction: column; justify-content: center; }
    .market-val-large { font-size: 1.6rem; font-weight: 800; color: #2563eb; margin: 8px 0; }
    .folio-tag { font-size: 0.7rem; color: #475569; font-family: monospace; background: #e2e8f0; padding: 3px 8px; border-radius: 6px; margin-bottom: 8px; display: inline-block; font-weight: 600;}
    .detail-row { display: flex; justify-content: space-between; padding: 6px 0; border-bottom: 1px solid #f1f5f9; }
    .detail-row:last-child { border-bottom: none; }
    .detail-label { font-size: 0.75rem; font-weight: 600; color: #94a3b8; text-transform: uppercase; }
    .detail-value { font-size: 0.95rem; font-weight: 700; color: #334155; }
    
    /* Small minimal badges */
    .xirr-badge-minimal { display: inline-block; padding: 4px 10px; border-radius: 8px; font-size: 0.8rem; font-weight: 700; }
    .pos-gain { background: #dcfce7; color: #166534; }
    .neg-gain { background: #fee2e2; color: #991b1b; }
</style>""", unsafe_allow_html=True)

with st.sidebar:
    st.markdown("### ✨ WealthView Pro")
    with st.form("input_form"):
        uploaded_cas = st.file_uploader("📄 1. MF CAS (PDF)", type="pdf", accept_multiple_files=True)
        password = st.text_input("🔒 PDF Password", type="password")
        st.divider()
        uploaded_stocks = st.file_uploader("📈 2. Direct Stocks (Excel/CSV)", type=["xlsx", "csv"])
        st.divider()
        portfolio_files = st.file_uploader("🔍 3. MF Holdings (CSV/Excel)", type=["csv", "xlsx"], accept_multiple_files=True)
        debug_mode = st.toggle("🛠️ Enable Debug Logs", value=False)
        submit_button = st.form_submit_button("🚀 Sync Portfolio", use_container_width=True)

# 3. MAIN LOGIC - EXTRACT & SAVE TO SESSION STATE
if submit_button:
    try:
        scheme_data = parse_cas_files(uploaded_cas, password) if uploaded_cas else {}
        st.session_state['scheme_data'] = scheme_data

        stock_data = []
        if uploaded_stocks:
            uploaded_stocks.seek(0)
            sdf = pd.read_csv(uploaded_stocks) if uploaded_stocks.name.endswith('.csv') else pd.read_excel(uploaded_stocks)
            for _, row in sdf.iterrows():
                inv, cur = safe_float(row.get('Invested', 0)), safe_float(row.get('Cur. val', 0))
                stock_data.append({'Symbol': str(row.get('Instrument', '')).upper(), 'Qty': safe_float(row.get('Qty.', 0)), 'Avg': safe_float(row.get('Avg. cost', 0)), 'LTP': safe_float(row.get('LTP', 0)), 'Invested': inv, 'Value': cur, 'GainPct': ((cur/inv)-1) if inv > 0 else 0})
        st.session_state['stock_data'] = stock_data

        mf_lookthru_holdings = []
        if portfolio_files and scheme_data:
            for pf in portfolio_files:
                pf.seek(0)
                raw = pd.read_csv(pf) if pf.name.endswith('.csv') else pd.read_excel(pf)
                file_ctx = (str(raw.head(20)) + str(pf.name)).upper()
                matched_keys = [k for k, v in scheme_data.items() if all(w in file_ctx for w in v['clean'].upper().split() if len(w) > 3)]
                if matched_keys:
                    h_idx, n_col, w_col = 0, None, None
                    for i, row in raw.head(25).iterrows():
                        vals = [str(x).upper() for x in row.values]
                        if any(x in v for x in ['INSTRUMENT', 'STOCK', 'COMPANY', 'NAME'] for v in vals):
                            h_idx, raw.columns = i, [str(x).strip() for x in row.values]
                            break
                    n_col = next((c for c in raw.columns if any(x in str(c).upper() for x in ['INSTRUMENT', 'STOCK', 'COMPANY', 'NAME'])), None)
                    w_col = next((c for c in raw.columns if any(x in str(c).upper() for x in ['WEIGHT', '%', 'NAV', 'ASSETS'])), None)
                    if n_col and w_col:
                        sample_sum = raw[w_col].iloc[h_idx+1:h_idx+11].apply(safe_float).sum()
                        is_percentage_scale = sample_sum > 2.0 
                        p_val = sum([scheme_data[m]['val'] for m in matched_keys])
                        for _, r in raw.iloc[h_idx+1:].iterrows():
                            name = str(r.get(n_col, '')).strip()
                            raw_w = safe_float(r.get(w_col, 0))
                            weight_factor = (raw_w / 100) if is_percentage_scale else raw_w
                            forbidden = ['TOTAL', 'GRAND', 'SUBTOTAL', 'NET ASSET', 'OTHERS', 'CASH', 'TREPS', 'RECEIVABLE']
                            if weight_factor > 0 and name and not any(f in name.upper() for f in forbidden):
                                mf_lookthru_holdings.append({'Stock': name.title(), 'Value': weight_factor * p_val})
        st.session_state['mf_lookthru_holdings'] = mf_lookthru_holdings
        
        st.session_state['data_loaded'] = True
    except Exception as e:
        st.error(f"Analysis failed: {e}")
        if debug_mode: st.exception(e)

# 4. DASHBOARD RENDERER
if st.session_state.get('data_loaded', False):
    
    # Check Session State for Toggle (Allows bottom-rendered toggle to filter top-rendered items)
    if 'hide_zero_toggle' not in st.session_state:
        st.session_state['hide_zero_toggle'] = True
    hide_zero_balance = st.session_state['hide_zero_toggle']

    scheme_data = st.session_state['scheme_data']
    stock_data = st.session_state['stock_data']
    mf_lookthru_holdings = st.session_state['mf_lookthru_holdings']
    today = pd.Timestamp(datetime.now().date())

    # --- Metrics Calculations ---
    t_inv_mf = sum([v['invested'] for v in scheme_data.values()])
    t_val_mf = sum([v['val'] for v in scheme_data.values()])
    t_inv_stk = sum([s['Invested'] for s in stock_data])
    t_val_stk = sum([s['Value'] for s in stock_data])

    total_inv = t_inv_mf + t_inv_stk
    total_val = t_val_mf + t_val_stk
    net_gain = total_val - total_inv
    gain_pct = (net_gain / total_inv * 100) if total_inv > 0 else 0
    trend_class = "trend-up" if net_gain >= 0 else "trend-down"
    trend_symbol = "↑" if net_gain >= 0 else "↓"
    pnl_card_class = "glass-card-success" if net_gain >= 0 else "glass-card-danger"

    # Overall MF Gain Pct calculation for the total row in MF table
    mf_gain_pct = ((t_val_mf / t_inv_mf) - 1) * 100 if t_inv_mf > 0 else 0

    # --- MAIN HEADER ---
    st.markdown("## 📈 Consolidated Portfolio Summary")
    st.markdown("<br>", unsafe_allow_html=True)

    # Colorful Summary Widgets
    st.markdown(f"""
    <div class="glass-summary-grid">
        <div class="glass-card glass-card-primary">
            <div class="m-label">💎 Total Portfolio Value</div>
            <h1 class="m-value-main">₹{format_indian_commas(total_val, 0)}</h1>
            <div class="trend-pill {trend_class}">
                {trend_symbol} ₹{format_indian_commas(abs(net_gain), 0)} ({gain_pct:+.2f}%)
            </div>
        </div>
        <div class="glass-card glass-card-purple">
            <div class="m-label">🏦 Net Invested Capital</div>
            <h2 class="m-value-sub">₹{format_indian_commas(total_inv, 0)}</h2>
            <div style="color: #64748b; font-size: 0.8rem; margin-top: 16px; font-weight: 500;">
                Cost Basis (Inflows - Outflows)
            </div>
        </div>
        <div class="glass-card {pnl_card_class}">
            <div class="m-label">✨ Net Unrealized P&L</div>
            <h2 class="m-value-sub" style="color: {'#059669' if net_gain >= 0 else '#dc2626'};">
                ₹{format_indian_commas(net_gain, 0)}
            </h2>
            <div style="color: #64748b; font-size: 0.8rem; margin-top: 16px; font-weight: 500;">
                Absolute Returns
            </div>
        </div>
    </div>
    """, unsafe_allow_html=True)

    tab_mf, tab_stocks, tab_exposure, tab_yoy, tab_monthly = st.tabs([
        "📊 Mutual Funds", 
        "📈 Direct Stocks", 
        "🔍 Exposure", 
        "📅 Yearly Flows", 
        "🔎 Monthly Drill-down"
    ])

    with tab_mf:
        if not scheme_data: 
            st.info("No Mutual Fund data found.")
        else:
            display_schemes = []
            for k, info in scheme_data.items():
                if hide_zero_balance and info['val'] < 1.0: 
                    continue 
                
                if info["txns"]:
                    dl, al = [t['date'] for t in info["txns"]], [-(t['amount']) for t in info["txns"]]
                    if info['val'] > 0: dl.append(today); al.append(info['val'])
                    try: info['xirr'] = xirr(dl, al)
                    except: info['xirr'] = None
                else:
                    info['xirr'] = None
                
                display_schemes.append({
                    "Scheme Name": info['clean'],
                    "Folio": info['folio'],
                    "Group": info['group'],
                    "Invested": info['invested'],
                    "Current Value": info['val'],
                    "Units": info['units'],
                    "NAV": info['nav'],
                    "XIRR (%)": info['xirr'] * 100 if info['xirr'] is not None else 0.0
                })
            
            s_df = pd.DataFrame(display_schemes)
            
            if s_df.empty:
                st.warning("All portfolios have a zero balance. Turn off the 'Hide Zero Balance' toggle at the bottom of the screen to view them.")
            else:
                # 1. ADD TOTALS ROW
                totals = {
                    "Scheme Name": "TOTAL PORTFOLIO",
                    "Folio": "-",
                    "Group": "-",
                    "Invested": s_df["Invested"].sum(),
                    "Current Value": s_df["Current Value"].sum(),
                    "Units": 0,
                    "NAV": 0,
                    "XIRR (%)": mf_gain_pct # Using overall MF absolute return % as proxy for total row
                }
                # Append totals to a copy for display
                df_with_total = pd.concat([s_df, pd.DataFrame([totals])], ignore_index=True)

                # 2. APPLY STYLING (Bold Totals & Color Highlights)
                def style_mf_table(styler):
                    # Bold the last row (Total)
                    styler.set_table_styles([
                        {'selector': 'tr:last-child', 'props': [('font-weight', 'bold'), ('background-color', '#f1f5f9')]}
                    ], overwrite=False)
                    
                    # Color Column Values
                    styler.format({
                        "Invested": "₹{:,.0f}", 
                        "Current Value": "₹{:,.0f}", 
                        "Units": "{:,.3f}", 
                        "NAV": "₹{:,.2f}", 
                        "XIRR (%)": "{:.2f}%"
                    })
                    
                    # Gradient for Value and XIRR colors
                    styler.background_gradient(subset=['Current Value'], cmap='Blues')
                    
                    # Safe check for Pandas map vs applymap
                    if hasattr(styler, 'map'):
                        styler.map(lambda x: 'color: #10b981;' if x > 0 else 'color: #ef4444;', subset=['XIRR (%)'])
                    else:
                        styler.applymap(lambda x: 'color: #10b981;' if x > 0 else 'color: #ef4444;', subset=['XIRR (%)'])
                        
                    return styler

                # 3. RENDER TABLE
                st.markdown("<h4 style='color: #334155;'>📊 Fund Performance Table</h4>", unsafe_allow_html=True)
                
                # We use st.dataframe for built-in sorting on all columns. Height removes inner scroll.
                st.dataframe(
                    df_with_total.style.pipe(style_mf_table),
                    use_container_width=True,
                    hide_index=True,
                    height=int(35.2 * (len(df_with_total) + 1)) 
                )

    with tab_stocks:
        if not stock_data: 
            st.info("No Direct Stock data found.")
        else:
            display_stocks = [s for s in stock_data if not (hide_zero_balance and s['Value'] < 1.0)]
            stk_df = pd.DataFrame(display_stocks)
            
            if stk_df.empty:
                st.warning("All stocks have a zero balance. Turn off the filter at the bottom to view them.")
            else:
                stk_df = stk_df.sort_values('Value', ascending=False)
                sc1, sc2 = st.columns(2)
                half = len(stk_df)//2 + len(stk_df)%2
                for col, d_slice in zip([sc1, sc2], [stk_df.iloc[:half], stk_df.iloc[half:]]):
                    for _, r in d_slice.iterrows():
                        c_bg = "pos-gain" if r['GainPct'] >= 0 else "neg-gain"
                        col.markdown(f"""<div class="fund-card-split"><div class="pane-left"><div style="font-weight:800; font-size:1.1rem; color:#0f172a;">{r['Symbol']}</div><div class="market-val-large">₹{format_indian_commas(r['Value'],0)}</div><div class="xirr-badge-minimal {c_bg}">{r['GainPct']:.2%} Return</div></div><div class="pane-right"><div class="detail-row"><span class="detail-label">Qty</span><span class="detail-value">{int(r['Qty'])}</span></div><div class="detail-row"><span class="detail-label">LTP</span><span class="detail-value">₹{format_indian_commas(r['LTP'],2)}</span></div><div class="detail-row"><span class="detail-label">Avg Cost</span><span class="detail-value">₹{format_indian_commas(r['Avg'],2)}</span></div></div></div>""", unsafe_allow_html=True)

    with tab_exposure:
        if mf_lookthru_holdings:
            mf_final = pd.DataFrame(mf_lookthru_holdings).groupby('Stock')['Value'].sum().reset_index()
            top_25 = mf_final.sort_values('Value', ascending=False).head(25)
            st.markdown("<h4 style='color: #334155;'>🌐 Stock-Level Exposure Matrix</h4>", unsafe_allow_html=True)
            st.plotly_chart(px.treemap(top_25, path=['Stock'], values='Value', color='Value', color_continuous_scale='Blues'), use_container_width=True)
            st.write("**Top 25 Holdings Breakdown**")
            st.dataframe(top_25.style.format({'Value': '₹{:,.0f}'}), use_container_width=True, hide_index=True)
        else:
            st.info("Upload MF Holding CSV/Excel files and sync to see stock-level exposure.")

    # --- PREPARE CASH FLOW DATA ---
    all_flows = []
    if scheme_data:
        for k, info in scheme_data.items():
            for txn in info["txns"]:
                amt = txn['amount']
                if amt != 0:
                    flow_type = 'Inflow' if amt > 0 else 'Outflow'
                    all_flows.append({
                        'Date': txn['date'], 
                        'Fund': info['clean'],
                        'Amount': amt, 
                        'Absolute_Amount': abs(amt),
                        'Type': flow_type
                    })
    
    df_flows = pd.DataFrame(all_flows) if all_flows else pd.DataFrame()
    if not df_flows.empty:
        df_flows['Year'] = df_flows['Date'].dt.year
        df_flows['Month'] = df_flows['Date'].dt.month
        df_flows['Month_Name'] = df_flows['Date'].dt.strftime('%b')

    # ==========================================
    # TAB 4: YEARLY FLOWS
    # ==========================================
    with tab_yoy:
        if df_flows.empty:
            st.info("Upload Mutual Fund CAS data to track cash flows.")
        else:
            st.markdown("<h3 style='color: #0f172a;'>📅 Year-over-Year Summary</h3>", unsafe_allow_html=True)
            
            yoy_chart_data = df_flows.groupby(['Year', 'Type'])['Absolute_Amount'].sum().reset_index()
            yoy_chart_data['Year_str'] = yoy_chart_data['Year'].astype(str)

            c_yoy_chart, c_yoy_table = st.columns([2.5, 1])
            
            with c_yoy_chart:
                fig_yoy = px.bar(
                    yoy_chart_data, 
                    x='Year_str', 
                    y='Absolute_Amount',
                    color='Type',
                    color_discrete_map={'Inflow': '#10b981', 'Outflow': '#ef4444'},
                    barmode='group',
                    text_auto='.2s'
                )
                fig_yoy.update_traces(textfont_size=12, textposition="outside", cliponaxis=False, marker_line_width=0)
                fig_yoy.update_layout(
                    xaxis_title="", 
                    yaxis_title="Total Volume (₹)", 
                    legend_title="",
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                    margin=dict(t=30, b=0, l=0, r=0),
                    plot_bgcolor='rgba(0,0,0,0)'
                )
                fig_yoy.update_yaxes(showgrid=True, gridwidth=1, gridcolor='#e2e8f0')
                st.plotly_chart(fig_yoy, use_container_width=True)

            with c_yoy_table:
                yoy_pivot = df_flows.pivot_table(
                    index='Year', 
                    columns='Type', 
                    values='Absolute_Amount', 
                    aggfunc='sum', 
                    fill_value=0
                ).reset_index()
                
                if 'Inflow' not in yoy_pivot.columns: yoy_pivot['Inflow'] = 0.0
                if 'Outflow' not in yoy_pivot.columns: yoy_pivot['Outflow'] = 0.0
                
                yoy_pivot['Net'] = yoy_pivot['Inflow'] - yoy_pivot['Outflow']
                yoy_pivot = yoy_pivot.sort_values('Year', ascending=False)
                
                # --- CALCULATE GRAND TOTALS FOR YEARLY TABLE ---
                total_in = yoy_pivot['Inflow'].sum()
                total_out = yoy_pivot['Outflow'].sum()
                total_net_val = yoy_pivot['Net'].sum()
                
                # Convert Year to string so we can append 'TOTAL' cleanly
                yoy_pivot['Year'] = yoy_pivot['Year'].astype(str)
                display_yoy = yoy_pivot[['Year', 'Inflow', 'Outflow', 'Net']].copy()
                
                total_row = pd.DataFrame([{'Year': 'TOTAL', 'Inflow': total_in, 'Outflow': total_out, 'Net': total_net_val}])
                display_yoy = pd.concat([display_yoy, total_row], ignore_index=True)
                
                for col in ['Inflow', 'Outflow', 'Net']:
                    display_yoy[col] = display_yoy[col].apply(lambda x: f"₹{format_indian_commas(x, 0)}")
                
                st.markdown("**Macro Net Flow Table**")
                st.dataframe(display_yoy, use_container_width=True, hide_index=True)

    # ==========================================
    # TAB 5: MONTHLY DRILL-DOWN
    # ==========================================
    with tab_monthly:
        if df_flows.empty:
            st.info("Upload Mutual Fund CAS data to track cash flows.")
        else:
            st.markdown("<h3 style='color: #0f172a;'>🔎 Interactive Monthly Drill-down</h3>", unsafe_allow_html=True)
            st.caption("👈 **Click on any bar in the chart** to reveal the exact funds bought and sold during that month.")
            
            available_years = sorted(df_flows['Year'].unique(), reverse=True)
            selected_year = st.selectbox("🗓️ Filter by Year", available_years)

            df_year = df_flows[df_flows['Year'] == selected_year]
            chart_data = df_year.groupby(['Month', 'Month_Name', 'Type'])['Amount'].sum().reset_index()
            chart_data = chart_data.sort_values('Month')

            col_chart, col_table = st.columns([2.5, 1])

            selected_month = None

            with col_chart:
                if chart_data.empty:
                    st.info(f"No cash flows recorded for {selected_year}.")
                else:
                    fig = px.bar(
                        chart_data, 
                        x='Month_Name', 
                        y='Amount',
                        color='Type',
                        color_discrete_map={'Inflow': '#10b981', 'Outflow': '#ef4444'},
                        text_auto='.2s',
                        barmode='relative',
                        custom_data=['Month_Name'] 
                    )
                    fig.update_traces(textfont_size=12, textposition="outside", cliponaxis=False, marker_line_width=0)
                    fig.update_layout(
                        xaxis_title="", 
                        yaxis_title="Net Flow (₹)", 
                        legend_title="",
                        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                        margin=dict(t=30, b=0, l=0, r=0),
                        plot_bgcolor='rgba(0,0,0,0)',
                        clickmode='event+select'
                    )
                    fig.update_yaxes(showgrid=True, gridwidth=1, gridcolor='#e2e8f0')
                    
                    try:
                        event = st.plotly_chart(fig, use_container_width=True, on_select="rerun")
                        if event and hasattr(event, 'selection') and event.selection.get('points'):
                            selected_month = event.selection['points']['x']
                    except TypeError:
                        st.plotly_chart(fig, use_container_width=True)
                        selected_month = st.selectbox("Select Month for details:", df_year['Month_Name'].unique())

            with col_table:
                if not df_year.empty:
                    pivot_df = df_year.pivot_table(
                        index=['Month', 'Month_Name'], 
                        columns='Type', 
                        values='Amount', 
                        aggfunc='sum', 
                        fill_value=0
                    ).reset_index()
                    
                    if 'Inflow' not in pivot_df.columns: pivot_df['Inflow'] = 0.0
                    if 'Outflow' not in pivot_df.columns: pivot_df['Outflow'] = 0.0
                    
                    pivot_df['Net'] = pivot_df['Inflow'] + pivot_df['Outflow']
                    pivot_df = pivot_df.sort_values('Month')
                    
                    display_df = pivot_df[['Month_Name', 'Inflow', 'Outflow', 'Net']].rename(columns={'Month_Name': 'Month'})
                    
                    # --- CALCULATE GRAND TOTALS FOR MONTHLY TABLE ---
                    total_in = pivot_df['Inflow'].sum()
                    total_out = pivot_df['Outflow'].sum()
                    total_n = pivot_df['Net'].sum()
                    
                    total_row = pd.DataFrame([{'Month': 'TOTAL', 'Inflow': total_in, 'Outflow': total_out, 'Net': total_n}])
                    display_df = pd.concat([display_df, total_row], ignore_index=True)
                    
                    display_df['Inflow'] = display_df['Inflow'].apply(lambda x: f"₹{format_indian_commas(abs(x), 0)}")
                    display_df['Outflow'] = display_df['Outflow'].apply(lambda x: f"₹{format_indian_commas(abs(x), 0)}")
                    display_df['Net'] = display_df['Net'].apply(lambda x: f"₹{format_indian_commas(x, 0)}")
                    
                    st.markdown("**Micro Net Flow Table**")
                    st.dataframe(display_df, use_container_width=True, hide_index=True)

            # --- CLICK DRILL-DOWN RESULTS ---
            if selected_month:
                st.divider()
                st.markdown(f"<h3 style='color: #0f172a;'>🧾 Transaction Breakdown: {selected_month} {selected_year}</h3>", unsafe_allow_html=True)
                
                month_data = df_year[df_year['Month_Name'] == selected_month]
                col_buys, col_sells = st.columns(2)
                
                with col_buys:
                    st.markdown("<h5 style='color: #10b981;'>🟢 Funds Bought (Inflows)</h5>", unsafe_allow_html=True)
                    buys_df = month_data[month_data['Type'] == 'Inflow']
                    
                    if buys_df.empty:
                        st.info("No purchases recorded for this month.")
                    else:
                        grouped_buys = buys_df.groupby('Fund')['Absolute_Amount'].sum().reset_index()
                        grouped_buys = grouped_buys.sort_values('Absolute_Amount', ascending=False)
                        grouped_buys['Investment'] = grouped_buys['Absolute_Amount'].apply(lambda x: f"₹{format_indian_commas(x, 0)}")
                        
                        st.dataframe(grouped_buys[['Fund', 'Investment']], hide_index=True, use_container_width=True)
                        
                with col_sells:
                    st.markdown("<h5 style='color: #ef4444;'>🔴 Funds Sold (Outflows)</h5>", unsafe_allow_html=True)
                    sells_df = month_data[month_data['Type'] == 'Outflow']
                    
                    if sells_df.empty:
                        st.info("No redemptions recorded for this month.")
                    else:
                        grouped_sells = sells_df.groupby('Fund')['Absolute_Amount'].sum().reset_index()
                        grouped_sells = grouped_sells.sort_values('Absolute_Amount', ascending=False)
                        grouped_sells['Redemption'] = grouped_sells['Absolute_Amount'].apply(lambda x: f"₹{format_indian_commas(x, 0)}")
                        
                        st.dataframe(grouped_sells[['Fund', 'Redemption']], hide_index=True, use_container_width=True)

    # --- BOTTOM TOGGLE FOR ZERO BALANCE FILTER ---
    st.markdown("<br><br>", unsafe_allow_html=True)
    st.divider()
    st.toggle("👁️ Hide Zero Balance Portfolios", key="hide_zero_toggle", help="Filters out funds and stocks with ₹0 current value from the top display tabs.")
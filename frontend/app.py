"""珠宝镶嵌出货对账系统 - Streamlit 前端 v1"""
import io
import json
import os

import requests
import streamlit as st

API = os.getenv("API_URL", "http://api:8000")
LOSS_MIN, LOSS_MAX = 1.13, 1.18

st.set_page_config(page_title="出货对账系统", page_icon="💎", layout="wide")


def api(path, method="GET", **kw):
    headers = kw.pop("headers", {})
    if st.session_state.get("user"):
        headers["X-User"] = st.session_state["user"]["username"]
    try:
        r = requests.request(method, f"{API}{path}", headers=headers, timeout=30, **kw)
        if r.status_code >= 400:
            try:
                d = r.json()
                detail = d.get("detail", d)
                if isinstance(detail, dict):
                    return {"__error__": detail.get("detail", str(detail)), **detail}
                return {"__error__": detail}
            except Exception:
                return {"__error__": r.text}
        return r.json() if r.content else {}
    except requests.RequestException as e:
        return {"__error__": f"连接失败: {e}"}


def err(res):
    if isinstance(res, dict) and "__error__" in res:
        st.error(str(res["__error__"]))
        return True
    return False


# ---------- 登录 ----------
if "user" not in st.session_state:
    st.session_state.user = None

if not st.session_state.user:
    st.title("💎 出货对账系统")
    c1, c2 = st.columns(2)
    un = c1.text_input("用户名")
    pw = c2.text_input("密码", type="password")
    if st.button("登录", type="primary"):
        res = api("/api/login", "POST", json={"username": un, "password": pw})
        if not err(res):
            st.session_state.user = res
            st.rerun()
    st.caption("预置账号：admin / userA(跟单人) / userB(结算)，密码均为 123456")
    st.stop()

u = st.session_state.user
st.sidebar.title(f"💎 {u['display_name']}（{u['role']}）")
if st.sidebar.button("退出登录"):
    st.session_state.user = None
    st.rerun()

pages = ["📝 件管理", "🏭 加工回填(B)", "🧾 出货单与收款", "📊 报表导出", "⚙️ 主数据与台账"]
if u["role"] == "A":
    pages = pages[:1]
elif u["role"] == "B":
    pages = pages[1:5]
page = st.sidebar.radio("功能", pages)
m = api("/api/masters")
if err(m):
    st.stop()
cust_map = {c["id"]: c["name"] for c in m["customers"]}
col_map = {c["id"]: c["name"] for c in m["collaborators"]}


def money(x):
    return f"{x:,.4f}"


# ================= 件管理（A/C） =================
if page == "📝 件管理":
    st.title("📝 件管理")
    tab1, tab2 = st.tabs(["➕ 下单创建件", "🔍 件列表检索"])

    with tab1:
        if not cust_map:
            st.warning("还没有客户数据，请先到「⚙️ 主数据与台账」添加客户")
        c1, c2, c3 = st.columns(3)
        name = c1.text_input("品名")
        itype = c2.radio("类型", ["新建件", "维修件"], horizontal=True)
        serial = c3.text_input("序号", disabled=(itype == "维修件"),
                               help="新建件必填序号；维修件无序号，工费即利润")
        serial_no = serial or None
        cu = st.selectbox("客户", list(cust_map), format_func=lambda i: cust_map[i],
                          disabled=not cust_map)
        c4, c5, c6 = st.columns(3)
        col = c4.selectbox("协作方", list(col_map), format_func=lambda i: col_map[i],
                           disabled=not col_map)
        net_w = c5.number_input("净重 (g)", min_value=0.0, step=0.01, format="%.4f")
        loss = c6.number_input(f"损耗系数（{LOSS_MIN}~{LOSS_MAX}）", min_value=0.0, value=1.13,
                               step=0.001, format="%.4f")
        confirm_loss = False
        if loss and not (LOSS_MIN <= loss <= LOSS_MAX):
            st.warning(f"损耗系数 {loss} 不在 {LOSS_MIN}~{LOSS_MAX} 区间，请核对！")
            confirm_loss = st.checkbox("我已核对，确认接受该值")
        gold_src = st.radio("金料来源", ["客户提供", "我方"], horizontal=True) if st.checkbox("本件用到金料") else None

        st.subheader("主石")
        n_ms = st.number_input("主石数量", 0, 10, 1, key="nms")
        ms_list = []
        for k in range(int(n_ms)):
            with st.expander(f"主石 {k+1}", expanded=k == 0):
                c1, c2, c3 = st.columns(3)
                t = c1.text_input("石类", value="圆钻", key=f"mst{k}")
                w = c2.number_input("重量 (g)", min_value=0.0, step=0.01, format="%.4f", key="msw%d" % k)
                cnt = c3.number_input("数量", 1, 99, 1, key="msc%d" % k)
                src = st.radio("来源", ["客户提供", "自购"], horizontal=True, key="mss%d" % k)
                pp = pu = sp = su = None
                if src == "自购":
                    pp = st.number_input("采购单价", min_value=0.0, step=0.01, format="%.4f", key="msp%d" % k)
                    pu = st.selectbox("采购计价单位", ["ct", "g", "件"], key="msu%d" % k)
                ms_list.append({"type_name": t, "weight_g": w, "count": int(cnt),
                                "source": "purchased" if src == "自购" else "customer",
                                "purchase_price": pp, "purchase_unit": pu})

        st.subheader("副石（按克拉 ct 录入）")
        n_ss = st.number_input("副石条目数", 0, 50, 2, key="nss")
        ss_list = []
        for k in range(int(n_ss)):
            with st.expander(f"副石 {k+1}", expanded=k == 0):
                c1, c2, c3, c4 = st.columns(4)
                t = c1.text_input("石类/细分", value="圆钻", key=f"sst{k}")
                w = c2.number_input("重量 (ct)", min_value=0.0, step=0.01, format="%.4f", key="ssw%d" % k)
                cnt = c3.number_input("数量(P)", 1, 9999, 1, key="ssc%d" % k)
                ms_ref = c4.selectbox("所属主石(可选)", [None] + list(range(int(n_ms))),
                                      format_func=lambda x: "不挂主石" if x is None else f"主石{x+1}",
                                      key="ssr%d" % k)
                src = st.radio("来源", ["自购", "客户提供"], horizontal=True, key="sss%d" % k)
                pp = None
                if src == "自购":
                    pp = st.number_input("采购单价(元/ct)", min_value=0.0, step=0.01, format="%.4f", key="ssp%d" % k)
                ss_list.append({"type_name": t, "weight_ct": w, "count": int(cnt),
                                "main_stone_id": (ms_ref if ms_ref is not None and ms_ref < len(ms_list)
                                                  else None),
                                "source": "purchased" if src == "自购" else "customer",
                                "purchase_price": pp, "purchase_unit": "ct"})

        up = st.file_uploader("款图/实拍（最多3张）", type=["png", "jpg", "jpeg", "webp"],
                              accept_multiple_files=True)
        if st.button("✅ 创建件", type="primary", use_container_width=True):
            if not name or not cust_map or not col_map:
                st.error("品名、客户、协作方均需填写（客户/协作方请先在主数据中添加）")
            elif itype == "新建件" and not serial:
                st.error("新建件必须填写序号")
            else:
                res = api("/api/items", "POST", json={
                    "name": name, "serial_no": serial_no, "customer_id": cu,
                    "collaborator_id": col, "net_weight": net_w or None,
                    "loss_factor": loss or None, "confirm_loss_out_of_range": confirm_loss,
                    "gold_source": {"客户提供": "customer", "我方": "ours"}.get(gold_src),
                    "main_stones": ms_list, "side_stones": ss_list})
                if not err(res):
                    st.success(f"件已创建 (ID={res['id']})")
                    for f in (up or [])[:3]:
                        api(f"/api/items/{res['id']}/image", "POST",
                            files={"file": (f.name, f.getvalue())})
                    st.rerun()

    with tab2:
        c1, c2, c3, c4 = st.columns(4)
        q = c1.text_input("品名模糊搜")
        sc = c2.selectbox("客户", [None] + list(cust_map), format_func=lambda x: "全部" if x is None else cust_map[x])
        stype = c3.text_input("主石类检索(如 圆钻)")
        stat = c4.selectbox("状态", [None, "在单", "已出货", "已完结"], format_func=lambda x: x or "全部")
        c5, c6, c7 = st.columns(3)
        unbilled = c5.checkbox("仅未出单")
        mn = c6.number_input("净重≥", 0.0, None, None, key="mnw")
        mx = c7.number_input("净重≤", 0.0, None, None, key="mxw")
        params = {k: v for k, v in {"q": q or None, "customer_id": sc, "stone_type": stype or None,
                                    "status": stat, "unbilled": unbilled, "min_weight": mn or None,
                                    "max_weight": mx or None}.items() if v}
        items = api("/api/items", params=params)
        if err(items):
            st.stop()
        st.caption(f"共 {len(items)} 件")
        for i in items:
            with st.expander(f"#{i['id']} {i['name']} ｜ {i['customer']} ｜ {i['collaborator']} ｜ "
                             f"{i['status']} ｜ 应收 {money(i['receivable'])} ｜ 利润 {money(i['profit'])}"):
                c1, c2, c3, c4 = st.columns(4)
                c1.metric("应收", money(i["receivable"]))
                c2.metric("成本", money(i["cost"]))
                c3.metric("利润", money(i["profit"]))
                c4.metric("金值", money(i["gold_value"]))
                if i["weight_check"]:
                    st.warning(i["weight_check"]["message"])
                st.caption(f"主石：{[(x['type_name'], x['weight_g'], x['source']) for x in i['main_stones']] or '无'}")
                st.caption(f"副石：{[(x['type_name'], x['eff_weight_ct'], x['source']) for x in i['side_stones']] or '无'}")
                for img in i["images"]:
                    st.image(f"{API}{img}", width=120)

# ================= 加工回填（B/C） =================
elif page == "🏭 加工回填(B)":
    st.title("🏭 加工回填（用户B）")
    items = api("/api/items", params={"status": "在单"})
    if err(items):
        st.stop()
    if not items:
        st.info("暂无待加工件")
        st.stop()
    sel = st.selectbox("选择件", items, format_func=lambda i: f"#{i['id']} {i['name']}（{i['customer']}）")
    i = sel
    st.info(f"计划值：净重 {money(i['net_weight'])}g ｜ 副石计划 {[(x['type_name'], x['weight_ct']) for x in i['side_stones']]}")
    c1, c2 = st.columns(2)
    ff = c1.number_input("工厂总费用（成本，一个总数）", 0.0, None, i["factory_fee"] or None, format="%.4f")
    tw = c2.number_input("件总重 (g)", 0.0, None, i["total_weight"] or None, format="%.4f")
    c3, c4, c5 = st.columns(3)
    gu = c3.number_input("实际用金 (g)", 0.0, None, i["gold_used_g"] or None, format="%.4f")
    gp = c4.number_input("金价 (元/g)", 0.0, None, i["gold_price"] or None, format="%.4f",
                         disabled=i["gold_source"] != "ours")
    msw = c5.number_input("主石总重 (g)", 0.0, None, i["main_stone_weight_g"] or None, format="%.4f")

    st.subheader("副石实际重量与出货价")
    side_actuals, side_sales = {}, {}
    price_warns = []
    for ss in i["side_stones"]:
        c1, c2, c3 = st.columns([2, 1, 2])
        act = c1.number_input(f'{ss["type_name"]} 实际重量 (ct)｜计划 {ss["weight_ct"]}',
                              0.0, None, float(ss["actual_weight_ct"] or ss["weight_ct"]),
                              key=f"act{ss['id']}", format="%.4f")
        side_actuals[str(ss["id"])] = act
        sp = c3.number_input(f'{ss["type_name"]} 出货单价(元/{ss["sale_unit"]})', 0.0, None,
                             float(ss["sale_price"] or 0), key=f"sale{ss['id']}", format="%.4f")
        side_sales[str(ss["id"])] = sp or None
        if ss["purchase_price"] and sp and sp < ss["purchase_price"]:
            price_warns.append(f'⚠️ {ss["type_name"]} 出货单价 {sp} 低于采购单价 {ss["purchase_price"]}')
    for w in price_warns:
        st.warning(w)
    confirm_low_price = st.checkbox("出货价低于采购价，确认接受") if price_warns else False

    st.subheader("展示工费分项（给客户看，不进成本）")
    n_fee = st.number_input("分项数", 0, 20, len(i["fee_lines"]) or 1)
    fee_lines = []
    for k in range(int(n_fee)):
        c1, c2 = st.columns(2)
        fn = c1.selectbox(f"费用名 {k+1}", m["fee_items"], key=f"fn{k}") if m["fee_items"] else "工费"
        fa = c2.number_input(f"金额 {k+1}", 0.0, None, None if k >= len(i["fee_lines"]) else i["fee_lines"][k]["amount"],
                             key=f"fa{k}", format="%.4f")
        fee_lines.append({"name": fn, "amount": fa or 0})

    main_sales = {str(ms["id"]): ms["sale_price"] for ms in i["main_stones"]}  # 主石出货价在A阶段/详情改
    confirm_diff = st.checkbox("我已与用户A确认重量差值，接受当前录入")
    if st.button("✅ 提交加工回填", type="primary", use_container_width=True):
        res = api(f"/api/items/{i['id']}/bstage", "PUT", json={
            "factory_fee": ff, "total_weight": tw, "gold_used_g": gu, "gold_price": gp,
            "main_stone_weight_g": msw, "side_actuals": side_actuals, "side_sales": side_sales,
            "main_sales": main_sales, "fee_lines": fee_lines, "confirm_weight_diff": confirm_diff})
        if not err(res):
            st.success(f"已回填。成本 {money(res['cost'])} ｜ 应收 {money(res['receivable'])} ｜ "
                       f"利润 {money(res['profit'])}")

# ================= 出货单与收款（B/C） =================
elif page == "🧾 出货单与收款":
    st.title("🧾 出货单与收款")
    tab1, tab2 = st.tabs(["➕ 勾选件生成出货单", "📋 出货单列表"])

    with tab1:
        if not cust_map:
            st.warning("还没有客户数据，请先到「⚙️ 主数据与台账」添加客户和协作方，再建件出单")
            st.stop()
        cu = st.selectbox("客户", list(cust_map), format_func=lambda i: cust_map[i],
                          key="bill_cust")
        if cu is not None:
            led = api(f"/api/ledger/{cu}")
            if not err(led):
                st.caption(f'预存余额 ¥{money(led["prepay_balance"])} ｜ 预存金料 {money(led["gold_balance_g"])}g')
        items = api("/api/items", params={"customer_id": cu, "unbilled": True})
        if err(items):
            st.stop()
        if not items:
            st.info("该客户下没有未出单的件（需先在「件管理」创建且状态为「在单」）")
        pick = {}
        for i in items:
            if st.checkbox(f"#{i['id']} {i['name']} ｜ 应收 {money(i['receivable'])}", key=f"pick{i['id']}"):
                pick[i["id"]] = i
        if pick:
            st.caption(f"已选 {len(pick)} 件，合计应收 {money(sum(v['receivable'] for v in pick.values()))}")
        if st.button("生成出货单", type="primary", disabled=not pick):
            res = api("/api/bills", "POST", json={"customer_id": cu, "item_ids": list(pick)})
            if not err(res):
                st.success(f'出货单 {res["bill_name"]} 已生成：类型 {res["bill_type"]}，'
                           f'总额 {money(res["total"])}，预存抵扣 {money(res["prepaid_deducted"])}')
                st.rerun()

    with tab2:
        bills = api("/api/bills")
        if err(bills):
            st.stop()
        for b in bills:
            bal = b["balance"]
            exp = st.expander(f'{b["bill_name"]} ｜ {b["customer"]} ｜ '
                              f'{"未收单" if b["bill_type"] == "unpaid" else "应付单"} ｜ '
                              f'状态 {b["status"]} ｜ 总额 {money(b["total"])} ｜ '
                              f'已抵扣 {money(b["prepaid_deducted"])} ｜ 已收 {money(b["paid"])} ｜ '
                              f'余额 {money(bal)}')
            with exp:
                st.caption("；".join(f'#{x["id"]} {x["name"]}' for x in b["items"]))
                c1, c2, c3 = st.columns(3)
                amt = c1.number_input("本次收款", 0.0, None, min(0.0, bal) if bal > 0 else 0.0,
                                      key=f"pay{b['id']}", format="%.4f")
                if c2.button("记收款", key=f"dopay{b['id']}", disabled=bal <= 0):
                    r = api(f"/api/bills/{b['id']}/pay", "POST", json={"amount": amt})
                    if not err(r):
                        st.success(f"已收款，剩余 {money(r['remaining'])}")
                        st.rerun()
                if c3.button("🏁 确认完结（冻结快照）", key=f"done{b['id']}",
                             disabled=b["status"] == "paid"):
                    r = api(f"/api/bills/{b['id']}/complete", "POST")
                    if not err(r):
                        st.success("已完结")
                        st.rerun()
                xlsx = requests.get(f"{API}/api/export/bill.xlsx", params={"bid": b["id"]})
                st.download_button("⬇️ 导出客户出货单(带图片)", xlsx.content,
                                   f'{b["bill_name"]}.xlsx', key=f"exp{b['id']}")

# ================= 报表导出 =================
elif page == "📊 报表导出":
    st.title("📊 报表导出")
    month = st.text_input("月份 (YYYY-MM)", value=__import__("datetime").date.today().strftime("%Y-%m"))
    exps = api("/api/expenses", params={"month": month})
    if not err(exps):
        st.caption("当月支出：" + ("；".join(f'{e["type"]} {money(e["amount"])}' for e in exps) or "未录入"))
    with st.form("exp"):
        c1, c2, c3 = st.columns(3)
        et = c1.selectbox("支出类型", ["工资", "店面", "工费支出", "其他"])
        ea = c2.number_input("金额", 0.0, None, None, format="%.4f")
        en = c3.text_input("备注")
        if st.form_submit_button("录入当月支出"):
            r = api("/api/expenses", "POST", json={"month": month, "type": et, "amount": ea, "note": en})
            if not err(r):
                st.success("已录入")
                st.rerun()
    xlsx = requests.get(f"{API}/api/export/monthly.xlsx", params={"month": month})
    st.download_button("⬇️ 下载月结利润 Excel（总览/件级明细/客户维度）", xlsx.content,
                       f"月结_{month}.xlsx", type="primary")

# ================= 主数据与台账 =================
elif page == "⚙️ 主数据与台账":
    st.title("⚙️ 主数据与台账")
    tab1, tab2, tab3 = st.tabs(["客户/协作方/字典", "用户管理", "客户台账"])
    with tab1:
        c1, c2, c3 = st.columns(3)
        nn = c1.text_input("新客户名")
        if c1.button("添加客户"):
            r = api("/api/masters/customers", "POST", json={"name": nn})
            if not err(r):
                st.rerun()
        cn = c2.text_input("新协作方名")
        ct2 = c2.selectbox("类型", ["factory", "follower"], key="coltype")
        if c2.button("添加协作方"):
            r = api("/api/masters/collaborators", "POST", json={"name": cn, "type": ct2})
            if not err(r):
                st.rerun()
        fn = c3.text_input("新工费杂项名")
        if c3.button("添加工费项"):
            r = api("/api/masters/fee_items", "POST", json={"name": fn})
            if not err(r):
                st.rerun()
        st.caption(f'客户：{[c["name"] for c in m["customers"]]}')
        st.caption(f'协作方：{[(c["name"], c["type"]) for c in m["collaborators"]]}')
    with tab2:
        if u["role"] == "C":
            c1, c2, c3, c4 = st.columns(4)
            n1, n2, n3 = c1.text_input("用户名"), c2.text_input("显示名"), c3.text_input("密码", type="password", key="npw")
            n4 = c4.selectbox("角色", ["A", "B", "C"])
            if st.button("添加用户"):
                r = api("/api/users", "POST", json={"username": n1, "display_name": n2,
                                                    "password": n3, "role": n4})
                if not err(r):
                    st.success("已添加")
            st.caption(f'现有：{[(x["username"], x["role"]) for x in m["users"]]}')
        else:
            st.info("仅管理员可管理用户")
    with tab3:
        if not cust_map:
            st.info("暂无客户，请先在上方添加客户")
        else:
            cu = st.selectbox("客户", list(cust_map), format_func=lambda i: cust_map[i], key="led_cust")
            led = api(f"/api/ledger/{cu}")
            if not err(led):
                st.metric("预存余额", f'¥{money(led["prepay_balance"])}')
                st.metric("预存金料", f'{money(led["gold_balance_g"])} g')
                c1, c2, c3 = st.columns(3)
                d1 = c1.number_input("预存充值金额", 0.0, None, None, key="pp", format="%.4f")
                if c1.button("充值预存"):
                    r = api("/api/ledger/prepay", "POST", json={"customer_id": cu, "delta": d1})
                    if not err(r):
                        st.rerun()
                d2 = c2.number_input("预存金料 (g，负数=用料)", None, None, None, key="gg", format="%.4f")
                if c2.button("记金料流水"):
                    r = api("/api/ledger/gold", "POST", json={"customer_id": cu, "delta": d2})
                    if not err(r):
                        st.rerun()
                st.caption("金料流水：" + "；".join(f'{x["delta_g"]}g {x["note"] or ""}' for x in led["gold"][-8:]))

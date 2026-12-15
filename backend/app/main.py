"""FastAPI 主应用：进销存(珠宝镶嵌对账)系统 v1"""
import hashlib
import io
import json
import os
import uuid
from datetime import datetime

from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from urllib.parse import quote
from pydantic import BaseModel
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from .database import get_db, UPLOAD_DIR, engine, Base
from . import models, calc

Base.metadata.create_all(engine)
os.makedirs(UPLOAD_DIR, exist_ok=True)

app = FastAPI(title="珠宝镶嵌出货对账系统", version="1.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

MAX_IMAGES_PER_ITEM = 3
DEFAULT_FEE_ITEMS = ["镶石费", "主石镶石费", "版费", "拉丝", "分色", "工费"]


def seed(db: Session):
    if not db.scalar(select(func.count(models.User.id))):
        for u, name, role in [("admin", "管理员", "C"), ("userA", "跟单人A", "A"), ("userB", "结算B", "B")]:
            db.add(models.User(username=u, display_name=name, role=role,
                               password=hashlib.sha256("123456".encode()).hexdigest()))
        for n in DEFAULT_FEE_ITEMS:
            db.add(models.FeeItem(name=n, is_default=True))
        for n in ["圆钻", "水滴", "马眼", "T方", "红宝", "蓝宝", "祖母绿", "翡翠", "珍珠", "其他"]:
            db.add(models.StoneType(name=n))
        db.commit()


@app.on_event("startup")
def on_startup():
    with Session(engine) as db:
        seed(db)


def get_user(db: Session = Depends(get_db), x_user: str | None = Header(default=None, alias="X-User")):
    if not x_user:
        raise HTTPException(401, "未登录")
    u = db.scalar(select(models.User).where(models.User.username == x_user))
    if not u:
        raise HTTPException(401, "用户不存在")
    return u


def need_role(u, roles):
    if u.role not in roles:
        raise HTTPException(403, f"权限不足（需要 {'/'.join(roles)}）")


# ---------- 登录 ----------
class LoginIn(BaseModel):
    username: str
    password: str


@app.post("/api/login")
def login(data: LoginIn, db: Session = Depends(get_db)):
    u = db.scalar(select(models.User).where(models.User.username == data.username))
    if not u or u.password != hashlib.sha256(data.password.encode()).hexdigest():
        raise HTTPException(401, "用户名或密码错误")
    return {"username": u.username, "display_name": u.display_name, "role": u.role}


# ---------- 主数据 ----------
@app.get("/api/masters")
def masters(db: Session = Depends(get_db), u=Depends(get_user)):
    return {
        "customers": [{"id": c.id, "name": c.name} for c in db.scalars(select(models.Customer).order_by(models.Customer.name))],
        "collaborators": [{"id": c.id, "name": c.name, "type": c.type, "exclude_profit": c.exclude_profit}
                          for c in db.scalars(select(models.Collaborator))],
        "stone_types": [{"id": s.id, "name": s.name, "parent_id": s.parent_id}
                        for s in db.scalars(select(models.StoneType))],
        "fee_items": [f.name for f in db.scalars(select(models.FeeItem))],
        "users": [{"id": x.id, "username": x.username, "display_name": x.display_name, "role": x.role}
                  for x in db.scalars(select(models.User))],
    }


class NameIn(BaseModel):
    name: str
    type: str | None = None
    note: str | None = None


@app.post("/api/masters/{kind}")
def add_master(kind: str, data: NameIn, db: Session = Depends(get_db), u=Depends(get_user)):
    need_role(u, ["C", "A", "B"])
    if kind == "customers":
        o = models.Customer(name=data.name, note=data.note)
    elif kind == "collaborators":
        o = models.Collaborator(name=data.name, type=data.type or "factory", note=data.note)
    elif kind == "stone_types":
        o = models.StoneType(name=data.name)
    elif kind == "fee_items":
        o = models.FeeItem(name=data.name)
    else:
        raise HTTPException(400, "未知主数据类型")
    try:
        db.add(o)
        db.commit()
    except Exception:
        db.rollback()
        return {"id": None, "exists": True}
    return {"id": o.id}


class UserIn(BaseModel):
    username: str
    password: str
    display_name: str
    role: str


@app.post("/api/users")
def add_user(data: UserIn, db: Session = Depends(get_db), u=Depends(get_user)):
    need_role(u, ["C"])
    db.add(models.User(username=data.username, display_name=data.display_name, role=data.role,
                       password=hashlib.sha256(data.password.encode()).hexdigest()))
    db.commit()
    return {"ok": True}


class ExpenseIn(BaseModel):
    month: str
    type: str
    amount: float
    note: str | None = None


@app.post("/api/expenses")
def add_expense(data: ExpenseIn, db: Session = Depends(get_db), u=Depends(get_user)):
    need_role(u, ["C"])
    db.add(models.Expense(month=data.month, type=data.type, amount=data.amount,
                          note=data.note, created_by=u.id))
    db.commit()
    return {"ok": True}


@app.get("/api/expenses")
def list_expenses(month: str, db: Session = Depends(get_db), u=Depends(get_user)):
    return [{"id": e.id, "type": e.type, "amount": calc.r4(e.amount), "note": e.note}
            for e in db.scalars(select(models.Expense).where(models.Expense.month == month))]


# ---------- 客户台账 ----------
class LedgerIn(BaseModel):
    customer_id: int
    delta: float
    note: str | None = None


@app.post("/api/ledger/gold")
def add_gold(data: LedgerIn, db: Session = Depends(get_db), u=Depends(get_user)):
    db.add(models.GoldLedger(customer_id=data.customer_id, delta_g=data.delta,
                             note=data.note, created_by=u.id))
    db.commit()
    return {"ok": True}


@app.post("/api/ledger/prepay")
def add_prepay(data: LedgerIn, db: Session = Depends(get_db), u=Depends(get_user)):
    db.add(models.PrepayLedger(customer_id=data.customer_id, delta_amount=data.delta,
                               note=data.note, created_by=u.id))
    db.commit()
    return {"ok": True}


@app.get("/api/ledger/{customer_id}")
def ledger(customer_id: int, db: Session = Depends(get_db), u=Depends(get_user)):
    gold = [{"delta_g": calc.r4(g.delta_g), "note": g.note, "at": str(g.created_at)}
            for g in db.scalars(select(models.GoldLedger).where(models.GoldLedger.customer_id == customer_id))]
    prepay = [{"delta": calc.r4(p.delta_amount), "note": p.note, "at": str(p.created_at)}
              for p in db.scalars(select(models.PrepayLedger).where(models.PrepayLedger.customer_id == customer_id))]
    return {"gold_balance_g": calc.customer_gold_balance(db, customer_id),
            "prepay_balance": calc.customer_prepay_balance(db, customer_id),
            "gold": gold, "prepay": prepay}


# ---------- 件 ----------
class MainStoneIn(BaseModel):
    type_name: str
    weight_g: float | None = None
    count: int = 1
    source: str = "customer"
    purchase_price: float | None = None
    purchase_unit: str | None = "ct"
    sale_price: float | None = None
    sale_unit: str | None = "ct"
    show_on_bill: bool = True
    note: str | None = None


class SideStoneIn(MainStoneIn):
    main_stone_id: int | None = None
    weight_ct: float = 0


class ItemIn(BaseModel):
    name: str
    serial_no: str | None = None
    customer_id: int
    collaborator_id: int
    net_weight: float | None = None
    loss_factor: float | None = None
    confirm_loss_out_of_range: bool = False
    gold_source: str | None = None
    main_stones: list[MainStoneIn] = []
    side_stones: list[SideStoneIn] = []


@app.get("/api/items")
def list_items(status: str | None = None, customer_id: int | None = None,
               collaborator_id: int | None = None, q: str | None = None,
               stone_type: str | None = None, min_weight: float | None = None,
               max_weight: float | None = None, bill_id: int | None = None,
               unbilled: bool = False,
               db: Session = Depends(get_db), u=Depends(get_user)):
    stmt = select(models.Item).order_by(models.Item.id.desc())
    if status:
        stmt = stmt.where(models.Item.status == status)
    if customer_id:
        stmt = stmt.where(models.Item.customer_id == customer_id)
    if collaborator_id:
        stmt = stmt.where(models.Item.collaborator_id == collaborator_id)
    if q:
        stmt = stmt.where(models.Item.name.contains(q))
    items = list(db.scalars(stmt))
    if stone_type:
        items = [i for i in items if any(stone_type.lower() in ms.type_name.lower() for ms in i.main_stones)]
    if min_weight is not None:
        items = [i for i in items if i.net_weight and float(i.net_weight) >= min_weight]
    if max_weight is not None:
        items = [i for i in items if i.net_weight and float(i.net_weight) <= max_weight]
    if bill_id:
        linked = {l.item_id for l in db.scalars(select(models.BillItem).where(models.BillItem.bill_id == bill_id))}
        items = [i for i in items if i.id in linked]
    if unbilled:
        linked = {l.item_id for l in db.scalars(select(models.BillItem))}
        items = [i for i in items if i.id not in linked and i.status != "已完结"]
    return [calc.item_view(i) for i in items]


@app.get("/api/items/{iid}")
def get_item(iid: int, db: Session = Depends(get_db), u=Depends(get_user)):
    i = db.get(models.Item, iid)
    if not i:
        raise HTTPException(404, "件不存在")
    return calc.item_view(i)


@app.post("/api/items")
def create_item(data: ItemIn, db: Session = Depends(get_db), u=Depends(get_user)):
    need_role(u, ["A", "C"])
    if not data.confirm_loss_out_of_range and not calc.loss_factor_ok(data.loss_factor):
        raise HTTPException(400, {"code": "LOSS_RANGE", "detail":
            f"损耗系数 {data.loss_factor} 不在 {calc.LOSS_MIN}~{calc.LOSS_MAX} 区间，请核对；确认无误请勾选\"确认接受\"。"})
    i = models.Item(name=data.name, serial_no=data.serial_no, customer_id=data.customer_id,
                    collaborator_id=data.collaborator_id, created_by=u.id,
                    net_weight=data.net_weight, loss_factor=data.loss_factor,
                    loss_warned=not calc.loss_factor_ok(data.loss_factor),
                    gold_source=data.gold_source)
    for ms in data.main_stones:
        i.main_stones.append(models.MainStone(**ms.model_dump()))
    for ss in data.side_stones:
        i.side_stones.append(models.SideStone(**ss.model_dump(exclude={"weight_g"})))
    i.fee_lines = models.FeeLine(lines="[]")
    db.add(i)
    db.commit()
    return {"id": i.id}


@app.put("/api/items/{iid}")
def update_item(iid: int, data: ItemIn, db: Session = Depends(get_db), u=Depends(get_user)):
    need_role(u, ["A", "C"])
    i = db.get(models.Item, iid)
    if not i or i.status == "已完结":
        raise HTTPException(400, "件不存在或已完结")
    for k in ["name", "serial_no", "customer_id", "collaborator_id", "net_weight",
              "loss_factor", "gold_source"]:
        setattr(i, k, getattr(data, k))
    i.loss_warned = not calc.loss_factor_ok(data.loss_factor)
    i.main_stones.clear()
    for ms in data.main_stones:
        i.main_stones.append(models.MainStone(**ms.model_dump()))
    i.side_stones.clear()
    for ss in data.side_stones:
        i.side_stones.append(models.SideStone(**ss.model_dump(exclude={"weight_g"})))
    db.commit()
    return {"id": i.id}


class BStageIn(BaseModel):
    """用户B 加工后回填：工厂总费用+实际重量+出货价+金值+展示分项"""
    factory_fee: float | None = None
    total_weight: float | None = None
    gold_used_g: float | None = None
    gold_price: float | None = None
    main_stone_weight_g: float | None = None
    side_actuals: dict[str, float] = {}  # side_stone_id -> actual_weight_ct
    main_sales: dict[str, float] = {}  # main_stone_id -> sale_price
    side_sales: dict[str, float] = {}
    fee_lines: list[dict] = []  # [{name, amount}]
    confirm_weight_diff: bool = False


@app.put("/api/items/{iid}/bstage")
def b_stage(iid: int, data: BStageIn, db: Session = Depends(get_db), u=Depends(get_user)):
    need_role(u, ["B", "C"])
    i = db.get(models.Item, iid)
    if not i or i.status == "已完结":
        raise HTTPException(400, "件不存在或已完结")
    i.factory_fee = data.factory_fee
    i.total_weight = data.total_weight
    i.gold_used_g = data.gold_used_g
    i.gold_price = data.gold_price
    i.main_stone_weight_g = data.main_stone_weight_g
    for ss in i.side_stones:
        if str(ss.id) in data.side_actuals:
            ss.actual_weight_ct = data.side_actuals[str(ss.id)]
        if str(ss.id) in data.side_sales:
            ss.sale_price = data.side_sales[str(ss.id)]
    for ms in i.main_stones:
        if str(ms.id) in data.main_sales:
            ms.sale_price = data.main_sales[str(ms.id)]
    if not i.fee_lines:
        i.fee_lines = models.FeeLine(item_id=i.id)
    i.fee_lines.lines = json.dumps(data.fee_lines, ensure_ascii=False)
    # 重量差值提醒（不阻断，但需人工确认过才允许后续出单）
    warn = calc.weight_check(i)
    if warn and not data.confirm_weight_diff:
        raise HTTPException(400, {"code": "WEIGHT_DIFF", "detail": warn})
    db.commit()
    return calc.item_view(i)


@app.post("/api/items/{iid}/image")
def upload_image(iid: int, file: UploadFile = File(...), db: Session = Depends(get_db), u=Depends(get_user)):
    i = db.get(models.Item, iid)
    if not i:
        raise HTTPException(404, "件不存在")
    if len(i.images) >= MAX_IMAGES_PER_ITEM:
        raise HTTPException(400, f"每件最多 {MAX_IMAGES_PER_ITEM} 张图片（可配置扩展）")
    ext = os.path.splitext(file.filename or "")[1].lower() or ".png"
    if ext not in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
        raise HTTPException(400, "仅支持 png/jpg/webp/gif")
    fname = f"item{iid}_{uuid.uuid4().hex[:8]}{ext}"
    with open(os.path.join(UPLOAD_DIR, fname), "wb") as f:
        f.write(file.file.read())
    db.add(models.ItemImage(item_id=iid, path=f"/api/images/{fname}", uploaded_by=u.id))
    db.commit()
    return {"ok": True}


@app.get("/api/images/{fname}")
def get_image(fname: str):
    path = os.path.join(UPLOAD_DIR, os.path.basename(fname))
    if not os.path.exists(path):
        raise HTTPException(404, "图片不存在")
    return FileResponse(path)


# ---------- 出货单 ----------
class BillIn(BaseModel):
    customer_id: int
    item_ids: list[int]


@app.post("/api/bills")
def create_bill(data: BillIn, db: Session = Depends(get_db), u=Depends(get_user)):
    need_role(u, ["B", "C"])
    if not data.item_ids:
        raise HTTPException(400, "请勾选至少一件")
    cust = db.get(models.Customer, data.customer_id)
    items = [db.get(models.Item, iid) for iid in data.item_ids]
    if any(not i or i.customer_id != data.customer_id for i in items):
        raise HTTPException(400, "件不存在或客户不一致")
    if any(i.status != "在单" for i in items):
        raise HTTPException(400, "只能对\"在单\"状态的件出单")
    receivable = calc.r4(sum(calc.item_receivable(i) for i in items))
    balance = calc.customer_prepay_balance(db, data.customer_id)
    deducted = calc.r4(min(balance, receivable))
    today = datetime.now()
    seq = db.scalar(select(func.count(models.Bill.id)).where(
        func.date(models.Bill.created_at) == today.date())) or 0
    global_code = f"{today:%Y%m%d}-{seq + 1:04d}"
    existing = db.scalar(select(func.count(models.Bill.id)).where(
        models.Bill.customer_id == data.customer_id,
        func.date(models.Bill.created_at) == today.date())) or 0
    bill_name = f"{today:%m-%d}-{cust.name}-{existing + 1:02d}"
    b = models.Bill(global_code=global_code, bill_name=bill_name, customer_id=data.customer_id,
                    bill_type="unpaid" if deducted >= receivable and receivable > 0 else "payable",
                    total_amount=receivable, prepaid_deducted=deducted, created_by=u.id)
    for i in items:
        b.links.append(models.BillItem(item_id=i.id))
        i.status = "已出货"
    db.add(b)
    if deducted > 0:
        db.add(models.PrepayLedger(customer_id=data.customer_id, delta_amount=-deducted,
                                   note=f"出货单 {bill_name} 抵扣", bill_id=b.id, created_by=u.id))
    db.commit()
    return {"id": b.id, "bill_name": bill_name, "bill_type": b.bill_type,
            "total": receivable, "prepaid_deducted": deducted}


@app.get("/api/bills")
def list_bills(customer_id: int | None = None, db: Session = Depends(get_db), u=Depends(get_user)):
    stmt = select(models.Bill).order_by(models.Bill.id.desc())
    if customer_id:
        stmt = stmt.where(models.Bill.customer_id == customer_id)
    out = []
    for b in db.scalars(stmt):
        paid = calc.r4(sum(float(p.amount) for p in b.payments))
        out.append({"id": b.id, "bill_name": b.bill_name, "global_code": b.global_code,
                    "customer": b.customer.name, "bill_type": b.bill_type, "status": b.status,
                    "total": calc.r4(b.total_amount), "prepaid_deducted": calc.r4(b.prepaid_deducted),
                    "paid": paid, "balance": calc.r4(float(b.total_amount) - float(b.prepaid_deducted) - paid),
                    "items": [{"id": l.item.id, "name": l.item.name, "status": l.item.status,
                               "receivable": calc.item_receivable(l.item)} for l in b.links]})
    return out


class PayIn(BaseModel):
    amount: float
    method: str = "现金"
    note: str | None = None


@app.post("/api/bills/{bid}/pay")
def pay_bill(bid: int, data: PayIn, db: Session = Depends(get_db), u=Depends(get_user)):
    b = db.get(models.Bill, bid)
    if not b:
        raise HTTPException(404, "出货单不存在")
    balance = calc.r4(float(b.total_amount) - float(b.prepaid_deducted)
                      - sum(float(p.amount) for p in b.payments))
    if data.amount <= 0 or data.amount > balance + 0.0001:
        raise HTTPException(400, f"收款金额超出未收余额 {balance}")
    db.add(models.Payment(bill_id=bid, amount=data.amount, method=data.method,
                          note=data.note, created_by=u.id))
    if balance - data.amount <= 0.0001:
        b.status = "paid"
    db.commit()
    return {"ok": True, "remaining": calc.r4(balance - data.amount)}


@app.post("/api/bills/{bid}/complete")
def complete_bill(bid: int, db: Session = Depends(get_db), u=Depends(get_user)):
    need_role(u, ["B", "C"])
    b = db.get(models.Bill, bid)
    if not b:
        raise HTTPException(404, "出货单不存在")
    balance = calc.r4(float(b.total_amount) - float(b.prepaid_deducted)
                      - sum(float(p.amount) for p in b.payments))
    if b.bill_type == "payable" and balance > 0.0001:
        raise HTTPException(400, f"还有未收余额 {balance}，不能完结")
    for l in b.links:
        i = l.item
        i.status = "已完结"
        i.settled_by = u.id
        i.settled_at = datetime.now()
        i.snapshot = json.dumps({"cost": calc.item_cost(i), "receivable": calc.item_receivable(i),
                                 "profit": calc.item_profit(i)}, ensure_ascii=False)
    b.status = "paid"
    db.commit()
    return {"ok": True}


# ---------- 导出 ----------
@app.get("/api/export/monthly.xlsx")
def export_monthly(month: str, db: Session = Depends(get_db), u=Depends(get_user)):
    from openpyxl import Workbook
    wb = Workbook()
    r4 = calc.r4
    items = [i for i in db.scalars(select(models.Item)) if i.created_at.strftime("%Y-%m") == month]

    ws = wb.active
    ws.title = "月度总览"
    ws.append([f"{month} 月度总览"])
    ws.append(["协作方", "出货件数", "出货总额", "成本合计", "利润"])
    by_col = {}
    for i in items:
        v = by_col.setdefault(i.collaborator.name, [0, 0, 0, 0])
        v[0] += 1
        v[1] += calc.item_receivable(i)
        v[2] += calc.item_cost(i)
        v[3] += calc.item_profit(i)
    gross = 0.0
    for name, v in sorted(by_col.items()):
        col = db.get(models.Collaborator, items[0].collaborator_id) if False else None
        ws.append([name, v[0], r4(v[1]), r4(v[2]), r4(v[3])])
        gross += v[3]
    expenses = list(db.scalars(select(models.Expense).where(models.Expense.month == month)))
    exp_total = r4(sum(float(e.amount) for e in expenses))
    ws.append([])
    ws.append(["支出类型", "金额", "备注"])
    for e in expenses:
        ws.append([e.type, r4(e.amount), e.note])
    ws.append(["支出合计", exp_total])
    ws.append(["毛利合计", r4(gross)])
    ws.append(["实际利润", r4(gross - exp_total)])

    ws2 = wb.create_sheet("件级明细")
    ws2.append(["ID", "单号", "品名", "序号", "类型", "客户", "协作方", "金值",
                "石值出货", "展示工费", "应收", "成本", "利润", "状态"])
    for i in sorted(items, key=lambda x: calc.item_profit(x)):
        stone_sale = sum(calc.main_stone_sale(m) for m in i.main_stones) + \
                     sum(calc.side_stone_sale(s) for s in i.side_stones)
        ws2.append([i.id, "", i.name, i.serial_no or "维修", i.collaborator.name,
                    i.customer.name, i.collaborator.name, calc.gold_value(i), r4(stone_sale),
                    calc.fees_total(i), calc.item_receivable(i), calc.item_cost(i),
                    calc.item_profit(i), i.status])

    ws3 = wb.create_sheet("客户维度")
    ws3.append(["客户", "预存余额", "金料余额g", "出货总额", "已抵扣预存", "已收款"])
    cust_ids = {i.customer_id for i in items}
    for cid in cust_ids:
        c = db.get(models.Customer, cid)
        bills = [b for b in db.scalars(select(models.Bill).where(models.Bill.customer_id == cid))]
        ws3.append([c.name, calc.customer_prepay_balance(db, cid),
                    calc.customer_gold_balance(db, cid),
                    r4(sum(float(b.total_amount) for b in bills)),
                    r4(sum(float(b.prepaid_deducted) for b in bills)),
                    r4(sum(float(p.amount) for b in bills for p in b.payments))])

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f"attachment; filename=monthly_{month}.xlsx"})


@app.get("/api/export/bill.xlsx")
def export_bill(bid: int, db: Session = Depends(get_db), u=Depends(get_user)):
    """客户出货单：带图片，无任何成本字段"""
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as XLImage
    from PIL import Image as PILImage
    b = db.get(models.Bill, bid)
    if not b:
        raise HTTPException(404, "出货单不存在")
    wb = Workbook()
    ws = wb.active
    ws.title = "出货单"
    ws.append([f"客户出货单  {b.bill_name}"])
    ws.append([f"客户：{b.customer.name}    日期：{b.created_at:%Y-%m-%d}    "
               f"类型：{'未收单(预存抵扣)' if b.bill_type == 'unpaid' else '应付单'}"])
    ws.append(["品名", "图片", "金值", "石明细(出货价)", "加工费用明细", "件合计"])
    row = 4
    total = 0.0
    for l in b.links:
        i = l.item
        v = calc.item_view(i)
        gold_disp = f"金值 {v['gold_value']}" if v["gold_value"] else ""
        stones = []
        for ms in v["main_stones"]:
            if ms["show_on_bill"] and ms["sale"]:
                stones.append(f'{ms["type_name"]} {ms["weight_g"]}g ×{ms["count"]}：{ms["sale"]}')
        for ss in v["side_stones"]:
            if ss["show_on_bill"] and ss["sale"]:
                stones.append(f'{ss["type_name"]} {ss["eff_weight_ct"]}ct：{ss["sale"]}')
        fees = "；".join(f'{fl["name"]} {fl["amount"]}' for fl in v["fee_lines"])
        ws.cell(row=row, column=1, value=f'{i.name}{"(维修)" if v["is_repair"] else ""}')
        ws.cell(row=row, column=3, value=gold_disp)
        ws.cell(row=row, column=4, value="\n".join(stones))
        ws.cell(row=row, column=5, value=fees)
        ws.cell(row=row, column=6, value=v["receivable"])
        total += v["receivable"]
        # 嵌入图片（最多3张，取第一张）
        if i.images:
            path = os.path.join(UPLOAD_DIR, os.path.basename(i.images[0]))
            try:
                with PILImage.open(path) as im:
                    im.thumbnail((120, 120))
                    tmp = path + "_thumb.png"
                    im.save(tmp)
                img = XLImage(tmp)
                img.width, img.height = 100, 100
                ws.add_image(img, f"B{row}")
            except Exception:
                pass
        ws.row_dimensions[row].height = 90
        row += 2
    ws.cell(row=row, column=1, value="合计")
    ws.cell(row=row, column=6, value=calc.r4(total))
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f"attachment; filename=bill_{bid}.xlsx; filename*=UTF-8''{quote(str(b.bill_name))}.xlsx"})


@app.get("/api/health")
def health():
    return {"status": "ok"}

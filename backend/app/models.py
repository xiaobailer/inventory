"""数据模型：珠宝镶嵌厂出货对账系统 v1"""
from datetime import datetime
from sqlalchemy import (String, ForeignKey, Numeric, DateTime, Boolean, Text,
                        func, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .database import Base

CT_IN_G = 0.2  # 1 ct = 0.2 g


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True)
    password: Mapped[str] = mapped_column(String(128))  # sha256
    display_name: Mapped[str] = mapped_column(String(50))
    role: Mapped[str] = mapped_column(String(2))  # A=跟单人 B=生产结算 C=管理员


class Customer(Base):
    __tablename__ = "customers"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    note: Mapped[str | None] = mapped_column(Text)


class Collaborator(Base):
    """协作方：工厂或跟单人(班组)，对应原 Excel 每张 sheet"""
    __tablename__ = "collaborators"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    type: Mapped[str] = mapped_column(String(10))  # factory / follower
    exclude_profit: Mapped[bool] = mapped_column(Boolean, default=False)  # 如小何师傅
    note: Mapped[str | None] = mapped_column(Text)


class StoneType(Base):
    """石类字典：主类可挂父级(两级)，细分可自由文本"""
    __tablename__ = "stone_types"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("stone_types.id"))


class FeeItem(Base):
    """展示工费杂项字典（预置+自定义）"""
    __tablename__ = "fee_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)


class Item(Base):
    """单件货。status: 在单/已出货/已完结"""
    __tablename__ = "items"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), index=True)
    serial_no: Mapped[str | None] = mapped_column(String(50))  # 无=维修件
    status: Mapped[str] = mapped_column(String(10), default="在单", index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    collaborator_id: Mapped[int] = mapped_column(ForeignKey("collaborators.id"), index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    # 下单阶段(A)
    net_weight: Mapped[float | None] = mapped_column(Numeric(14, 4))  # 净重 g
    loss_factor: Mapped[float | None] = mapped_column(Numeric(10, 4))  # 损耗系数
    loss_warned: Mapped[bool] = mapped_column(Boolean, default=False)  # 越界已人工确认
    gold_source: Mapped[str | None] = mapped_column(String(10))  # customer / ours
    # 加工后(B) — 结算值以此为准
    factory_fee: Mapped[float | None] = mapped_column(Numeric(14, 4))  # 工厂总费用(成本)
    total_weight: Mapped[float | None] = mapped_column(Numeric(14, 4))  # 件总重 g
    gold_used_g: Mapped[float | None] = mapped_column(Numeric(14, 4))  # 实际用金 g
    gold_price: Mapped[float | None] = mapped_column(Numeric(14, 4))  # 金价 元/g(B填)
    main_stone_weight_g: Mapped[float | None] = mapped_column(Numeric(14, 4))
    settled_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    settled_at: Mapped[datetime | None] = mapped_column(DateTime)
    snapshot: Mapped[str | None] = mapped_column(Text)  # 完结时金额快照 JSON
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    customer = relationship("Customer")
    collaborator = relationship("Collaborator")
    main_stones: Mapped[list["MainStone"]] = relationship(back_populates="item",
                                                         cascade="all,delete-orphan")
    side_stones: Mapped[list["SideStone"]] = relationship(back_populates="item",
                                                         cascade="all,delete-orphan")
    fee_lines: Mapped["FeeLine"] = relationship(back_populates="item", cascade="all,delete-orphan",
                                                uselist=False)
    images: Mapped[list["ItemImage"]] = relationship(back_populates="item",
                                                     cascade="all,delete-orphan")


class MainStone(Base):
    __tablename__ = "main_stones"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    type_name: Mapped[str] = mapped_column(String(100))  # 石类(可来自字典或自由文本)
    weight_g: Mapped[float] = mapped_column(Numeric(14, 4))
    count: Mapped[int] = mapped_column(default=1)
    source: Mapped[str] = mapped_column(String(10))  # customer(0价) / purchased
    purchase_price: Mapped[float | None] = mapped_column(Numeric(14, 4))  # 采购单价
    purchase_unit: Mapped[str | None] = mapped_column(String(10))  # ct/g/件
    sale_price: Mapped[float | None] = mapped_column(Numeric(14, 4))  # 出货单价(B填)
    sale_unit: Mapped[str | None] = mapped_column(String(10))
    show_on_bill: Mapped[bool] = mapped_column(Boolean, default=True)
    note: Mapped[str | None] = mapped_column(Text)
    item = relationship("Item", back_populates="main_stones")


class SideStone(Base):
    """副石。A录 ct 计划重量+采购单价；B 可录 actual_weight_ct 覆盖"""
    __tablename__ = "side_stones"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    main_stone_id: Mapped[int | None] = mapped_column(ForeignKey("main_stones.id"))
    type_name: Mapped[str] = mapped_column(String(100))
    weight_ct: Mapped[float] = mapped_column(Numeric(14, 4))  # A 计划重量 ct
    actual_weight_ct: Mapped[float | None] = mapped_column(Numeric(14, 4))  # B 实际重量 ct
    count: Mapped[int] = mapped_column(default=1)
    source: Mapped[str] = mapped_column(String(10))  # customer / purchased
    purchase_price: Mapped[float | None] = mapped_column(Numeric(14, 4))  # 采购单价
    purchase_unit: Mapped[str | None] = mapped_column(String(10), default="ct")
    sale_price: Mapped[float | None] = mapped_column(Numeric(14, 4))  # 出货单价(B填)
    sale_unit: Mapped[str | None] = mapped_column(String(10), default="ct")
    show_on_bill: Mapped[bool] = mapped_column(Boolean, default=True)  # 明细展示开关
    note: Mapped[str | None] = mapped_column(Text)
    item = relationship("Item", back_populates="side_stones")


class FeeLine(Base):
    """展示工费分项(件级，B填)：给客户看的报价明细，不进成本"""
    __tablename__ = "fee_lines"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), unique=True)
    lines: Mapped[str] = mapped_column(Text, default="[]")  # JSON [{name, amount}]
    item = relationship("Item", back_populates="fee_lines")


class ItemImage(Base):
    __tablename__ = "item_images"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    path: Mapped[str] = mapped_column(String(500))
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    item = relationship("Item", back_populates="images")


class GoldLedger(Base):
    """客户预存金料台账（只记克重，不折钱），delta 可负(用料/退料)"""
    __tablename__ = "gold_ledger"
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    delta_g: Mapped[float] = mapped_column(Numeric(14, 4))
    note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class PrepayLedger(Base):
    """客户预存钱台账 delta 可负(抵扣)"""
    __tablename__ = "prepay_ledger"
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    delta_amount: Mapped[float] = mapped_column(Numeric(14, 4))
    note: Mapped[str | None] = mapped_column(Text)
    bill_id: Mapped[int | None] = mapped_column(ForeignKey("bills.id"))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Bill(Base):
    """出货单：一单一客户多件。type: unpaid(未收单)/payable(应付单)"""
    __tablename__ = "bills"
    id: Mapped[int] = mapped_column(primary_key=True)
    global_code: Mapped[str] = mapped_column(String(30), unique=True)
    bill_name: Mapped[str] = mapped_column(String(120))  # 日期-客户-批次
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    bill_type: Mapped[str] = mapped_column(String(10))  # unpaid / payable
    status: Mapped[str] = mapped_column(String(10), default="open")  # open / paid
    total_amount: Mapped[float] = mapped_column(Numeric(14, 4), default=0)
    prepaid_deducted: Mapped[float] = mapped_column(Numeric(14, 4), default=0)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    customer = relationship("Customer")
    links: Mapped[list["BillItem"]] = relationship(back_populates="bill", cascade="all,delete-orphan")
    payments: Mapped[list["Payment"]] = relationship(back_populates="bill", cascade="all,delete-orphan")


class BillItem(Base):
    __tablename__ = "bill_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    bill_id: Mapped[int] = mapped_column(ForeignKey("bills.id"), index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    bill = relationship("Bill", back_populates="links")
    item = relationship("Item")


class Payment(Base):
    __tablename__ = "payments"
    id: Mapped[int] = mapped_column(primary_key=True)
    bill_id: Mapped[int] = mapped_column(ForeignKey("bills.id"), index=True)
    amount: Mapped[float] = mapped_column(Numeric(14, 4))
    method: Mapped[str] = mapped_column(String(30), default="现金")
    note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    bill = relationship("Bill", back_populates="payments")


class Expense(Base):
    """月度支出：工资/店面/工费支出(如小新版费)/其他，不建人员档案"""
    __tablename__ = "expenses"
    id: Mapped[int] = mapped_column(primary_key=True)
    month: Mapped[str] = mapped_column(String(7), index=True)  # 2026-11
    type: Mapped[str] = mapped_column(String(20))  # 工资 / 店面 / 工费支出 / 其他
    amount: Mapped[float] = mapped_column(Numeric(14, 4))  # 正数=支出
    note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

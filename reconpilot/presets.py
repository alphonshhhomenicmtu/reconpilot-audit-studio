"""Three realistic bilingual e-commerce and enterprise finance reconciliation presets."""

from __future__ import annotations

from typing import Dict

from .engine import ReconciliationConfig

PRESETS: Dict[str, Dict[str, object]] = {
    "cross_border": {
        "id": "cross_border",
        "title_zh": "跨境电商平台结算对账（USD 订单 vs 支付通道 vs 退款物流）",
        "title_en": "Cross-Border E-Commerce Settlement Audit (USD Orders vs Gateway vs Refunds)",
        "config": ReconciliationConfig(currency_symbol="$", currency_code="USD", report_tz_offset_hours=8),
        "orders_csv": "\n".join(
            [
                "order_id,order_time,gross_amount,expected_fee_bps,status,customer_contact,note",
                "ORD-CB-1001,2026-12-01T10:15:00+08:00,120.00,290,paid,alice.wu@shopper.example,Standard FBA order",
                "ORD-CB-1002,2026-12-01T11:20:00+08:00,250.00,290,paid,mark.lin@buyer.example,Contract tier 2.9% fee",
                "ORD-CB-1003,2026-12-01T14:05:00+08:00,89.95,290,paid,+1-415-555-0192,FX penny rounding check",
                "ORD-CB-1004,2026-12-01T16:40:00+08:00,150.00,290,paid,sara.lee@mail.example,Webhook retry suspected",
                "ORD-CB-1005,2026-12-02T09:10:00+08:00,310.00,290,paid,13912345678,Missing payout batch",
                "ORD-CB-1006,2026-11-30T23:48:00+08:00,100.00,290,paid,david.chen@buyer.example,Month-end cutoff test",
                "ORD-CB-1007,2026-12-02T15:30:00+08:00,200.00,290,paid,lin.mei@client.example,Partial return reconciled",
                "ORD-CB-1008,2026-12-03T08:00:00+08:00,75.00,290,paid,tom.zhou@buyer.example,=HYPERLINK(\"https://phish.example\",\"Click invoice\")",
            ]
        ),
        "settlements_csv": "\n".join(
            [
                "settlement_id,order_id,settle_time,settled_gross,gateway_fee,net_payout,note",
                "SET-8001,ORD-CB-1001,2026-12-01T11:00:00+08:00,120.00,3.48,116.52,Clean settlement",
                "SET-8002,ORD-CB-1002,2026-12-01T12:10:00+08:00,250.00,9.75,240.25,Billed at wrong 3.9% tier",
                "SET-8003,ORD-CB-1003,2026-12-01T15:00:00+08:00,89.95,2.61,87.31,Gateway dropped 3 cents",
                "SET-8004A,ORD-CB-1004,2026-12-01T17:00:00+08:00,150.00,4.35,145.65,First payout",
                "SET-8004B,ORD-CB-1004,2026-12-01T17:02:00+08:00,150.00,4.35,145.65,Duplicate retry payout",
                "SET-8006,ORD-CB-1006,2026-12-01T00:08:00+08:00,100.00,2.90,97.10,Crossed Dec-01 00:00 UTC+8",
                "SET-8007,ORD-CB-1007,2026-12-02T17:45:00+08:00,200.00,5.80,164.20,Net after $25 refund + $5 return shipping",
                "SET-8008,ORD-CB-1008,2026-12-03T09:15:00+08:00,75.00,2.18,72.82,Matched payout",
                "SET-9999,ORD-CB-9999,2026-12-03T10:00:00+08:00,48.00,1.39,46.61,Unknown store order",
            ]
        ),
        "refunds_csv": "\n".join(
            [
                "order_id,refund_amount,logistics_fee,note",
                "ORD-CB-1007,25.00,5.00,Partial item return + return label",
            ]
        ),
    },
    "domestic_pos": {
        "id": "domestic_pos",
        "title_zh": "国内电商 / 门店日报与支付宝微信流水对账（RMB ¥）",
        "title_en": "Domestic Retail / E-Commerce Daily POS vs Alipay & WeChat Pay (RMB)",
        "config": ReconciliationConfig(currency_symbol="¥", currency_code="CNY", report_tz_offset_hours=8),
        "orders_csv": "\n".join(
            [
                "order_id,order_time,gross_amount,expected_fee_bps,status,customer_contact,note",
                "POS-261201-01,2026-12-01T09:30:00+08:00,580.00,60,paid,13811223344,门店扫码正常单",
                "POS-261201-02,2026-12-01T10:45:00+08:00,1200.00,60,paid,11010119900307123X,签约0.6%商户费率",
                "POS-261201-03,2026-12-01T13:20:00+08:00,333.33,60,paid,zhangsan@store.cn,微信支付分币校验",
                "POS-261201-04,2026-12-01T15:10:00+08:00,450.00,60,paid,13700998877,疑似回调重复入账",
                "POS-261201-05,2026-12-01T18:05:00+08:00,890.00,60,paid,13655667788,POS已收款但通道漏结算",
                "POS-261201-06,2026-12-01T23:55:00+08:00,260.00,60,paid,13522334455,午夜跨日结算单",
                "POS-261201-07,2026-12-01T20:15:00+08:00,640.00,60,paid,13988776655,售后部分退款+运费险",
                "POS-261201-08,2026-12-01T21:00:00+08:00,199.00,60,paid,buyer_08@shop.cn,+cmd|' /C calc'!A0",
            ]
        ),
        "settlements_csv": "\n".join(
            [
                "settlement_id,order_id,settle_time,settled_gross,gateway_fee,net_payout,note",
                "WX-101,POS-261201-01,2026-12-01T09:31:00+08:00,580.00,3.48,576.52,微信正常入账",
                "ALI-102,POS-261201-02,2026-12-01T10:46:00+08:00,1200.00,12.00,1188.00,误按1.0%扣手续费",
                "WX-103,POS-261201-03,2026-12-01T13:22:00+08:00,333.33,2.00,331.31,通道舍入少付2分",
                "WX-104A,POS-261201-04,2026-12-01T15:11:00+08:00,450.00,2.70,447.30,首次结算",
                "WX-104B,POS-261201-04,2026-12-01T15:12:00+08:00,450.00,2.70,447.30,重复入账流水",
                "ALI-106,POS-261201-06,2026-12-02T00:04:00+08:00,260.00,1.56,258.44,跨日零点后入账",
                "WX-107,POS-261201-07,2026-12-01T21:30:00+08:00,640.00,3.84,524.16,扣除退款100元与退货物流12元",
                "ALI-108,POS-261201-08,2026-12-01T21:05:00+08:00,199.00,1.19,197.81,正常结算",
            ]
        ),
        "refunds_csv": "\n".join(
            [
                "order_id,refund_amount,logistics_fee,note",
                "POS-261201-07,100.00,12.00,部分退货退款与逆向快递费",
            ]
        ),
    },
    "enterprise_invoice": {
        "id": "enterprise_invoice",
        "title_zh": "企业月度发票与银行回单勾稽核对（RMB ¥ 对公）",
        "title_en": "Enterprise Monthly Invoice vs Bank Wire Receipt Audit (RMB B2B)",
        "config": ReconciliationConfig(currency_symbol="¥", currency_code="CNY", report_tz_offset_hours=8),
        "orders_csv": "\n".join(
            [
                "invoice_id,invoice_date,gross_amount,expected_fee_bps,status,customer_contact,note",
                "INV-202611-001,2026-11-20T14:00:00+08:00,28500.00,0,paid,ap@vendor-a.cn,华东仓储月结",
                "INV-202611-002,2026-11-25T16:00:00+08:00,15000.00,10,paid,finance@vendor-b.cn,对公跨行费率上限0.1%",
                "INV-202611-003,2026-11-28T11:30:00+08:00,9800.55,0,paid,6222021001123456789,含税尾差校验",
                "INV-202611-004,2026-11-29T10:00:00+08:00,12000.00,0,paid,13900112233,出纳疑似重复打款",
                "INV-202611-005,2026-11-30T17:30:00+08:00,42000.00,0,paid,cfo@client-c.cn,银行回单缺失未到账",
                "INV-202611-006,2026-11-30T23:30:00+08:00,8600.00,0,paid,billing@client-d.cn,月末跨期回单",
                "INV-202611-007,2026-11-27T09:00:00+08:00,6500.00,0,paid,ops@client-e.cn,@SUM(1+1)*cmd|' /C calc'!A0",
            ]
        ),
        "settlements_csv": "\n".join(
            [
                "settlement_id,invoice_id,payout_date,settled_gross,gateway_fee,net_payout,note",
                "BNK-901,INV-202611-001,2026-11-20T16:10:00+08:00,28500.00,0.00,28500.00,足额到账",
                "BNK-902,INV-202611-002,2026-11-25T17:00:00+08:00,15000.00,45.00,14955.00,银行扣划超额手续费",
                "BNK-903,INV-202611-003,2026-11-28T14:20:00+08:00,9800.55,0.00,9800.52,税额舍入少收3分",
                "BNK-904A,INV-202611-004,2026-11-29T11:00:00+08:00,12000.00,0.00,12000.00,首笔对公回单",
                "BNK-904B,INV-202611-004,2026-11-29T11:05:00+08:00,12000.00,0.00,12000.00,重复汇款回单",
                "BNK-906,INV-202611-006,2026-12-01T09:05:00+08:00,8600.00,0.00,8600.00,次月1日入账",
                "BNK-907,INV-202611-007,2026-11-27T15:00:00+08:00,6500.00,0.00,6000.00,扣除红字折让500元",
            ]
        ),
        "refunds_csv": "\n".join(
            [
                "invoice_id,refund_amount,logistics_fee,note",
                "INV-202611-007,500.00,0.00,质量红字折让单",
            ]
        ),
    },
}


def get_preset(preset_id: str) -> Dict[str, object]:
    if preset_id not in PRESETS:
        raise KeyError(f"Unknown preset {preset_id!r}; available: {sorted(PRESETS.keys())}")
    return PRESETS[preset_id]

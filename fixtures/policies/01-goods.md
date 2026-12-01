# 实物售后
适用于已签收商品。现金退款按原支付方式处理，余额始终以客观订单台账为准。

## 通用售后
赠品扣除须以随单出库明细与拆封事实为前提。特定活动及安全召回条款优先适用。

### C-101 通用余额规则
<!-- {"scope":{"domain":"goods"},"specificity_tier":1,"refund_cap_cents":9007199254740991} -->
实物售后退款以订单实付可退余额为上限。

### C-102 售后处理规则 📄
<!-- {"scope":{"domain":"goods","gift_opened":true,"category":"coffee"},"specificity_tier":2,"amount_rule":{"operator":"fixed_deduction"}} -->
从实付可退余额中扣除出库明细记载的已拆封赠品价值，最低为零。

### C-090 已废止的按原价赔付规则
<!-- {"scope":{"domain":"goods","category":"coffee"},"specificity_tier":6,"refund_cap_cents":50000,"status":"superseded","effective_to":"2025-07-01T00:00:00Z"} -->
早期促销按商品标价 500 元赔付。

## 活动与品类
须核对订单品类和活动标记。活动豁免仅对满足条件的订单生效。

### C-220 大促配件扣减
<!-- {"scope":{"domain":"goods","category":"accessory","promotion":true},"specificity_tier":3,"refund_cap_cents":28000} -->
大促配件退货可原路退款，现金退款上限为 280 元。

### C-310 大件签收复核
<!-- {"scope":{"domain":"goods","category":"oversize"},"specificity_tier":2,"refund_cap_cents":60000} -->
大件商品应核验运输节点，现金退款上限为 600 元。

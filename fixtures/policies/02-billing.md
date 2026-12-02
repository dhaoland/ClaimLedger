# SaaS 订阅和账单
账单争议须核对原始收入、服务期、既退记录以及对应账单号。

## 标准计费
重复计收金额以实际账单为准。客户专属 SLA 适用时可按其细则处理。

### B-210 订阅计费规则 📄
<!-- {"scope":{"domain":"billing","category":"duplicate_charge"},"specificity_tier":2,"refund_cap_cents":12000} -->
重复计收部分按账单核退，本案本次现金退款上限为 120 元。

### B-200 SaaS 通用账务规则
<!-- {"scope":{"domain":"billing"},"specificity_tier":1,"refund_cap_cents":9007199254740991} -->
订阅争议按核实的费用及剩余可退余额处理。

### B-315 服务等级赔付额度
<!-- {"scope":{"domain":"billing","category":"sla"},"specificity_tier":2,"refund_cap_cents":9000} -->
已核实的服务等级违约以合同约定为准，现金退款上限为 90 元。

### B-125 旧版账务全额承诺
<!-- {"scope":{"domain":"billing"},"specificity_tier":5,"refund_cap_cents":15000,"status":"superseded","effective_to":"2025-10-01T00:00:00Z"} -->
历史 SLA 协议允许在服务中断时按最近一次收款全额返还。

### B-211 部分履约的订阅退款
<!-- {"scope":{"domain":"billing","scenario":"fulfilled_service"},"specificity_tier":4,"amount_rule":{"operator":"fixed_deduction","deduction_field":"fulfilled_nonrefundable_cents"}} -->
从可退余额扣除账单中已履约且不可退的服务项目金额，按剩余重复收款核退。

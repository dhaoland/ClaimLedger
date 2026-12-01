# Amazon US

### AMZ-501 FBM 退件仓检
<!-- {"scope":{"domain":"goods","channel":"amazon","scenario":"damaged_return"},"specificity_tier":4,"amount_rule":{"operator":"percentage_deduction","fee_bps":5000}} -->
买家造成实质损坏且有清晰照片或仓检记录时，本示例选用最高 50% 档。以商品价为基数，运费与税费另列。卖家过错、运输损坏或原状窗内退回免扣费。
来源 https://sellercentral.amazon.com/help/hub/reference/external/G201725780

### AMZ-502 A-to-z 索赔
<!-- {"scope":{"domain":"goods","channel":"amazon","scenario":"a_to_z"},"specificity_tier":4} -->
买家联系后 48 小时响应，开案后 7 天回应，扣账后 30 天申诉，平台追问后 72 小时补件。Buy Shipping 未收到货保护要求按时交运并核对首扫。
来源 https://sellercentral.amazon.com/help/hub/reference/external/G202041210

### AMZ-503 SAFE-T 历史窗口演练
<!-- {"scope":{"domain":"goods","channel":"amazon","scenario":"safe_t"},"specificity_tier":4,"refund_cap_cents":0} -->
历史情景按退款扣账日起 60 天追偿，保留退件面单、开箱照片和发货 SN。卖家主动退款原则上排除。平台赔偿申请与买家退款分开。
来源 https://sellercentral.amazon.com/help/hub/reference/external/G202175000

### AMZ-504 FBA 未退回与仓损
<!-- {"scope":{"domain":"goods","channel":"amazon","scenario":"fba"},"specificity_tier":4,"refund_cap_cents":0} -->
未退回且未自动赔付时按退款后第 45 至 105 天申请。2025 年 3 月起售前仓损按制造成本核算。
来源 https://sellercentral.amazon.com/help/hub/reference/external/G200213130

### AMZ-505 跨境自履约退货
<!-- {"scope":{"domain":"goods","channel":"amazon","scenario":"international_return"},"specificity_tier":4} -->
无美国退件地址时，合资格且价值不超过 25 美元的退货自动免退退款，超过门槛的请求在 2 天内提供方案。
来源 https://sellercentral.amazon.com/help/hub/reference/external/201468550

### AMZ-506 超窗后接受退货
<!-- {"scope":{"domain":"goods","channel":"amazon","scenario":"verified_late_return"},"specificity_tier":4,"amount_rule":{"operator":"percentage_deduction","fee_bps":2000}} -->
核对签收日与申请日。超过 30 天、买家改变主意且卖家同意接收的退货最高扣 20%；本示例选择最高档，按商品价核算。
来源 https://sellercentral.amazon.com/help/hub/reference/external/G201725780

### AMZ-507 仓检确认错件或空包
<!-- {"scope":{"domain":"goods","channel":"amazon","scenario":"verified_wrong_item"},"specificity_tier":4,"amount_rule":{"operator":"percentage_deduction","fee_bps":10000}} -->
完全不同的商品或空包裹最高可扣 100%。选择该档须由专员复核退件面单、重量、开箱照片与出库记录。
来源 https://sellercentral.amazon.com/help/hub/reference/external/G201725780

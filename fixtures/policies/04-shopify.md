# Shopify Payments 与退货

### SHOP-201 拒付与问询
<!-- {"scope":{"domain":"goods","channel":"shopify","scenario":"chargeback"},"specificity_tier":4,"refund_cap_cents":0} -->
美国正式拒付冻结争议额并扣 15 美元费用，通常有 7 至 21 天举证，以银行通知为准。Inquiry 阶段不立即扣款。Shopify Protect 仅限符合受保护条件的 Shop Pay 欺诈或无法识别交易。
来源 https://help.shopify.com/en/manual/payments/chargebacks
https://help.shopify.com/en/manual/payments/shopify-payments/shopify-protect

### SHOP-202 商家退货规则
<!-- {"scope":{"domain":"goods","channel":"shopify","scenario":"return_rules"},"specificity_tier":4} -->
已履约订单按配置核对退货期限、运费、重上架费与最终销售例外。后台展示的重上架费需要在退款时显式扣除。
来源 https://help.shopify.com/en/manual/orders/refund-returns/return-rules

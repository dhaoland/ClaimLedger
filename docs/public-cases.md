# 原型出处与官方实拍图

交易订单台账为基于公开事件脱敏构建的演练账本，商品实物图与规则出处取自公开官方资料。金额、仓检、退款及平台操作均为演练。

以下文件直接提取自英国 Office for Product Safety and Standards 公告 PDF 的第一页，保留发布版本的 JPEG 字节。原始 PDF 和本地照片的 SHA-256 收录在[案卷清单](../fixtures/public-cases/catalog.json)。

Contains public sector information licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/). Source: Office for Product Safety and Standards, GOV.UK. Third-party rights, including trademarks, remain with their respective owners. 项目代码采用 MIT 许可，外部材料按来源条款使用。[GOV.UK 内容使用条款](https://www.gov.uk/help/terms-conditions#using-govuk-content)

| 案卷 | 公开图片 | PDF 出处 |
|---|---|---|
| OPSS-2303-0055 | [OPSS 公告展示的炸炉、零售外箱与识别标签](../fixtures/public-cases/tristar.jpg) | [原公告附图，第 1 页](https://assets.publishing.service.gov.uk/media/64da456860d123000d32c4c0/2303-0055-product-recall-air-fryer.pdf) |
| CPSC-24-069 | [OPSS 公告展示的 BlendJet 2 整机、拆分部件、包装及配件](../fixtures/public-cases/blendjet.jpg) | [原公告附图，第 1 页](https://assets.publishing.service.gov.uk/media/658ed34380a3bb000e9d05f7/2312-0143-product-recall-blendjet-portable-blender.pdf) |
| OPSS-2511-0055 | [OPSS 公告展示的热水袋及随附电源配件](../fixtures/public-cases/hot-bottle.jpg) | [原公告附图，第 1 页](https://assets.publishing.service.gov.uk/media/696537715534c732221e0db7/2511-0055-product-recall-electric-rechargeable-hot-water-bottle.pdf) |

热水袋退件样例由公告图经高斯模糊与过曝处理生成。

## 事件与交易原型

- OPSS-2303-0055 · [OPSS 召回公告](https://www.gov.uk/product-safety-alerts-reports-recalls/product-recall-tristar-multi-crispy-fryer-oven-2303-0055)
- CPSC-24-069 · [美国 CPSC 最新补救说明](https://www.cpsc.gov/Recalls/2024/BlendJet-Recalls-4-8-Million-BlendJet-2-Portable-Blenders-Due-to-Fire-and-Laceration-Hazards) · [Shopify 商户案例](https://www.shopify.com/case-studies/blendjet) · [OPSS 召回公告](https://www.gov.uk/product-safety-alerts-reports-recalls/product-recall-blendjet-2-portable-blender-2312-0143)
- AMZ-SAFE-T-TRANSIT · [Amazon Seller Forums · 卖家及版主回复](https://sellercentral.amazon.com/seller-forums/discussions/t/864c37d7-fd14-426f-8d68-0bbc2962187f)
- OPSS-2511-0055 · [OPSS 召回公告](https://www.gov.uk/product-safety-alerts-reports-recalls/product-recall-southern-arbor-electric-rechargeable-hot-water-bottle-sold-via-tiktok-shop-2511-0055)

BlendJet 的历史补救为更换底座，CPSC 在 2025-05-13 公布该补救已终止。模拟退款属于演练商家的历史处置。Tristar 买家致损来自演练仓检，公告照片用于核对型号与批次。Southern Arbor 清晰照用于核对袋体和电源配件，QM-01 与商品标识 54513127286 来自公告。

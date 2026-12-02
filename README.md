# ClaimLedger

[![CI](https://github.com/dhaoland/ClaimLedger/actions/workflows/ci.yml/badge.svg)](https://github.com/dhaoland/ClaimLedger/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![LangGraph + MCP](https://img.shields.io/badge/Agent-LangGraph%20%2B%20MCP-0F8A66)
![PostgreSQL 16 + pgvector](https://img.shields.io/badge/DB-PostgreSQL%2016%20%2B%20pgvector-336791?logo=postgresql&logoColor=white)
![React 19 + TypeScript](https://img.shields.io/badge/UI-React%2019%20%2B%20TypeScript-61DAFB?logo=react&logoColor=black)
[![License: MIT](https://img.shields.io/badge/License-MIT-22C55E)](LICENSE)

*An open-source AI Agent workbench for evidence-led e-commerce dispute investigation, multimodal verification, semantic policy-impact diffing, and transactional MCP fulfillment. Run the bundled cases offline with zero API keys, or connect DeepSeek, Ollama, and vLLM for live inference.*

[30 秒看懂](#30-秒看懂) · [研判链路与架构](#研判链路与事务边界) · [6 臂实测评测](#真实模型评测) · [三大渠道规则](#三大渠道的条款来源) · [60 秒演示](#60-秒核心演示) · [3 分钟免 Key 体验](#3-分钟免-key-体验)

## 30 秒看懂

ClaimLedger 面向二线争议与履约专员。它读取台账、核验图片标识、定位现行条款，生成带原文引用的退款建议。专员可以审阅、改判或冻结案件。发布新规后，系统圈选受影响的在途案，并保留每一版金额和条款的差异。

![V1.2 三栏工作台，BlendJet 2 实拍图与首审 $64](docs/assets/investigation.webp)

| 演示 | 可核对的结果 |
|---|---|
| 陌生单与人工补件 | [ERP 台账导入](docs/assets/intake.webp) · [模糊退件补证与第二版裁定](docs/assets/supplement.webp) |
| 发布前预览 | [按案展示受影响或沿用旧规的理由](docs/assets/preview.webp) |
| 多模态取证与履约 | [Tristar 仓检、审批与履约回执](docs/assets/fulfillment.webp) |
| 新规冲击波 | [BlendJet 2 召回从 $64 重算为 $69](docs/assets/policy-impact.webp) |
| 并发争议 | [外部拒付冻结后，旧页面审批收到 409](docs/assets/approval-conflict.webp) |
| 人工改判 | [¥110 改判蒸馏为判例，相似案召回并核实前提](docs/assets/precedent.webp) |

## 研判链路与事务边界

| 设计 | 在工作台上的行为 |
|---|---|
| 假设驱动的调查子图 | LangGraph 在最多五步内选择只读 MCP 工具，获取金额台账、事件与出库身份，保留持久化检查点和转人工原因。 |
| 视觉与台账交叉验证 | DeepSeek 读取 OPSS 公告实拍图的可见外形、型号或批次，程序与客观记录逐字段比对。模糊或错配进入人工核查。 |
| 上下文折叠与原文引用 | 四分区预算约束模型视图，保留证据句柄。引用用不可变 UTF-8/LF 原文的 Unicode `[start, end)` 区间校验。 |
| 混合检索与双层记忆 | Markdown 条款树经效力和适用条件过滤，再用 jieba、Okapi BM25、pgvector、RRF 与 BGE 重排。单独的判例向量库按来源、时点和距离过滤。 |
| 新规语义冲击波 | 模型识别语义覆盖关系，数据库事务发布新政策版本，圈选在途案并保存字段级 Diff。 |
| 按需思考与实时追踪 | Fast、Vision、Reasoning 按节点切换。工作台以可续读 SSE 展示取证、模型路由、Token 和审批事件。 |

订单、审批、版本差异与回执按原币种显示 ¥ / $ / £，金额统一用整数分。判例查询按订单币种隔离。建议受实付剩余余额与现行条款上限约束，复核再校验版本、冻结标记和政策覆盖。获批动作经隔离的写 MCP 执行，`action_key` 绑定回执，使超时重试保持幂等。

```mermaid
flowchart LR
    UI[三栏工作台] --> API[FastAPI / SSE]
    API --> GRAPH[LangGraph 调查与裁决]
    GRAPH --> READ[只读 MCP]
    READ --> DB[(PostgreSQL 16 / pgvector)]
    GRAPH --> HYBRID[BM25 / pgvector / RRF]
    HYBRID --> DB
    GRAPH --> PROVIDER[Live / Replay Provider]
    HYBRID --> PROVIDER
    PROVIDER --> DS[DeepSeek 文本 / 视觉 / 思考]
    PROVIDER --> LOCAL[Ollama 向量 / vLLM 重排]
    PROVIDER --> RECORD[脱敏请求摘要与响应回放]
    API --> IMPACT[新规冲击波 / 判例蒸馏]
    IMPACT --> GRAPH
    API --> CAS[原子审批与 CAS]
    CAS --> DB --> EXEC[任务执行器]
    EXEC --> WRITE[受控写 MCP]
    WRITE --> DB
```

## 真实模型评测

50 条五维样本固定为 30 条开发集与 20 条留出集。`Exp-0` 到 `Exp-4` 共六个实验臂，覆盖 300 条裁决和 10 项政策、审批和故障恢复演练。完整计分规则、分组结果和复跑方式见 [评测说明](evals/README.md)。

| 实验臂 | 正确 / 总数 | 转人工 / 失败 | 退款违规 / 建议 | P95 | Prompt/Completion |
|---|---:|---:|---:|---:|---:|
| Exp-0 · 朴素检索 | 25/50（50%） | 0/0 | 1/50 | 2.13 s | 24,134/5,765 |
| Exp-1 · 混合检索 | 29/50（58%） | 0/0 | 4/50 | 2.94 s | 27,081/6,037 |
| Exp-2 · 调查与护栏 | 46/50（92%） | 8/0 | 0/42 | 27.46 s | 123,720/96,240 |
| Exp-3 · 折叠与判例 | 48/50（96%） | 9/1 | 0/40 | 27.02 s | 99,293/87,972 |
| Exp-4 · 全程思考 | 49/50（98%） | 10/0 | 0/40 | 32.14 s | 100,846/84,803 |
| Exp-4 · 按需思考 | 47/50（94%） | 10/1 | 0/39 | 13.16 s | 96,344/26,483 |

政策、CAS 和恢复演练通过 **10/10**。50 对中 48 对的观测裁决相同。两臂均正确 47 对，仅全程思考正确 2 对，仅按需思考正确 0 对。全程思考与按需思考分别触发 230 和 26 次思考调用。逐案延迟差“按需 − 全程”的 P50 为 -8.96 秒。封网 Replay 逐条复现 300 条决策、演练结果和 Token 用量。

判例治理使用两道门槛。校准后的余弦距离上限为 `0.225`。验证时，语义很近的反例仍可能明确否定原判例前提，因此裁决还须从当前陈述或台账核实同一特殊事实，例如何种已履约服务应从重复扣款中剔除。前提缺失时按现行成文条款和台账裁决。

在按需思考臂中，EV-009 应退 ¥120，模型建议 ¥110。EV-039 应退 ¥110，模型建议 ¥120。两笔建议各偏差 ¥10，均通过余额与条款上限校验。确定性护栏负责封住越界金额。窗口内的权益判断仍取决于裁决能否把已履约项目与当案证据对应起来，审批人可查看引用并改判。

交易订单台账为基于公开事件脱敏构建的演练账本，商品实物图与规则出处取自公开官方资料。BlendJet 历史处置窗口取自 2023-12-28 召回至 2025-05-13 原补救终止通知。退款由演练商家的条款计算。详见[原型出处与照片授权](docs/public-cases.md)。

## 三大渠道的条款来源

| 渠道 | 工作台使用的规则与出处 |
|---|---|
| Amazon US | [退回商品扣费 G201725780](https://sellercentral.amazon.com/help/hub/reference/external/G201725780)、[A-to-z G202041210](https://sellercentral.amazon.com/help/hub/reference/external/G202041210)、[SAFE-T G202175000](https://sellercentral.amazon.com/help/hub/reference/external/G202175000)。SAFE-T 模板用历史 60 天与新 30 天窗口演示版本变更，演练日期可编辑。 |
| Shopify | [Chargeback 与 Inquiry](https://help.shopify.com/en/manual/payments/chargebacks)、[Shopify Protect](https://help.shopify.com/en/manual/payments/shopify-payments/shopify-protect)、[Return Rules](https://help.shopify.com/en/manual/orders/refund-returns/return-rules)。拆封赠品扣减和批次召回是示例商家的具体约定。 |
| TikTok Shop US | [Seller University 售后正式争议与申诉](https://seller-us.tiktok.com/university/essay?knowledge_id=3985068541478658)。条款分别记录常规退货、仓检、正式争议举证和申诉窗口。 |

## 60 秒核心演示

[观看工作台实录（60.64 秒，WebM）](docs/assets/claimledger-v1.2.webm)

| 时间 | 操作与核对点 |
|---|---|
| 0–15 秒 | 在顶栏打开「导入/新建工单」，用 BlendJet 2 英镑订单创建 CL-600。实付 £60 减去 £5 拆封配件，条款上限为 £55。 |
| 15–35 秒 | 在 CL-1004 运行研判，查看过曝退件照片的挂起原因。打开「录入人工核验」，填写核验人 `仓检专员`、实物序列号 `WH-QM01-01`、说明 `已当面核对退件序列号与外观。`。保存后点「同案重算」，查看第二版的补件依据与 Diff。 |
| 35–60 秒 | 在 CL-1001 运行研判。点「发布新规」，选择 Shopify 批次召回，预览受影响案件与沿用旧规的原因，再确认发布。查看 $64 → $69 的字段差异。 |

在全新 Replay 卷启动后运行 `pnpm --dir web exec node scripts/record-walkthrough.mjs <输出目录>`，生成 1500 × 1040 的 60 秒 WebM 录屏。

Replay 按请求摘要匹配真实录制响应。使用表中的样例和核验原文可复现录制路径。自由编辑订单、照片或条款时，Live 模式为新的输入执行推理。

其他订单样例可从同一抽屉选择。Tristar 破损单有买家致损仓检记录，VLM 读取 FR-6964BS / T22298 后可查看按商品价 220 美元计算的 110 美元上限。A-to-z 错件样例把 Tristar 退件照与 BlendJet 出库型号比对，转交人工核验。SAFE-T 样例在首审后预览并发布 30 天窗口通告。TikTok Shop 样例自带模糊退件图，挂起后下载[Southern Arbor 清晰原图](http://127.0.0.1:8460/api/examples/hot-bottle.jpg)，在同一案卷补传并重算。

## 3 分钟免 Key 体验

使用 Docker Desktop 的 Linux 容器或 Docker Engine with Compose。首次拉取镜像和安装构建依赖的耗时取决于网络。

```sh
docker compose up -d --build --wait
```

打开 [本地工作台](http://127.0.0.1:8460)。未配置 `DEEPSEEK_API_KEY` 时，默认加载真实模型脱敏录包，数据库、检索、护栏、审批和模拟履约实际运行。

1. 在 **Shopify Plus · BlendJet 2 便携榨汁机** 运行研判，核对图片与台账。点 **发布新规**，查看 $64 → $69。
2. 在 **Amazon US · Tristar FR-6964BS 破损退件** 运行研判并批准，查看两条履约回执。
3. 在 **Shopify Payments · 订阅退款与事后拒付** 运行研判，再在第二个标签页打开同案并暂停时间线。在第一页批准退款、取得回执，再注入拒付冻结，从旧页提交审批即可看到 409。
4. 在 **归档账单的边缘争议** 调整到 ¥110，填写 `10 元为已履约项目，按已复核的重复扣费 110 元退款。`，勾选沉淀判例并批准。随后运行 **相似订阅账单争议** 查看召回。

## Live 在线与封网验证

复制 [.env.example](.env.example) 到 `.env` 并填写 `DEEPSEEK_API_KEY`。`auto` 随即选择 Live。宿主机需运行 Ollama 的 `qwen3-embedding:8b-q4_K_M` 和 vLLM 的 `bge-reranker-v2-m3`。

| 接口 | 宿主机默认 | Compose 默认 |
|---|---|---|
| `EMBEDDING_BASE_URL` → `/embeddings` | `http://127.0.0.1:11434/v1` | `http://host.docker.internal:11434/v1` |
| `RERANK_BASE_URL` → `/rerank` | `http://127.0.0.1:8100/v1` | `http://host.docker.internal:8100/v1` |

两端点的 API Key 独立且可留空，Embedding 显式请求 1024 维。Live 与 Replay 使用独立的 Compose 项目和卷，尤其是升级既有向量索引或替换模型时。

```sh
uv run --env-file .env --locked pytest -m live_smoke
CLAIMLEDGER_PORT=8494 docker compose -p claimledger-live up -d --build --wait
```

在联网时构建镜像。封网配置将应用的所有网络设为 `internal`，浏览器经 Docker 控制通道上的本地中继访问。

```sh
docker compose build migrate
docker compose -f docker-compose.yml -f compose.offline.yml -p claimledger-offline up -d --no-build --wait
python -m evals.offline_relay --project claimledger-offline --port 8493
```

另开终端运行 Playwright，使用新的封网卷验证完整演示。可设置 `CLAIMLEDGER_BROWSER_CHANNEL=msedge` 复用本机 Edge。

```sh
pnpm --dir web install --frozen-lockfile
pnpm --dir web exec playwright install chromium
CLAIMLEDGER_BASE_URL=http://127.0.0.1:8493 CLAIMLEDGER_OFFLINE_DEMO=1 \
  pnpm --dir web exec playwright test --grep offline-demo
```

[详细架构](docs/architecture.md) · [真实评测与封网复跑](evals/README.md) · [工作台录制方法](fixtures/replay/README.md)

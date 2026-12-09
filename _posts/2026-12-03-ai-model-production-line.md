---
layout: article
title: "AI 模型生产线：端到端要建哪些能力，业界做到哪一步了"
date: 2026-04-14 00:12:00 +0800
tags: [AI 生产线, 模型卡, 数据治理]
categories: [软件供应链安全]
aside:
  toc: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：AI 供应链安全的方法论建立在一个前提上：**同一个制品永远对应同一份哈希**。AI 产线把这个前提拿掉了——同一份代码、同一份数据，跑两次出来的权重不是同一个文件。
>
> 这篇讲的是一条 AI 产线**端到端到底要建哪些能力，业界每层做到哪一步了，还差什么**。结论先给：业界**不是没有实践**，而是实践散在六个互不通信的体系里——制品存储、数据版本与血缘、流水线与实验、模型登记、来源证明、风险与漏洞管理。它们各自都有成熟工具，但**没有任何一个工具能原子地记录「训练代码 + 数据内容 + 训练配置 + 权重」并给出不可变标识**。清单（AI-BOM）是其中一层，而且只是「记录」层，不是「证明」层。
>
> 另一个反直觉的结论：**最难防的不是数据投毒，是藏在基座权重里的后门**——它能扛过安全训练，对抗训练反而会让它更隐蔽。

<!--more-->

## 一、先把差异说准：哈希语义在训练环节失效

软件产线的每一步产物都有一个稳定的内容标识符：一次提交有 commit hash，一个构建有产物哈希，一个容器镜像有 digest。于是「供应链安全」有了一个清晰的定义——**从最终交付物出发，沿着标识符反向走，把每一层依赖还原出来。**

AI 产线在**训练**这一环断掉了：训练不是确定函数。

- 随机种子相同，分布式训练的梯度归约顺序、GPU 的非确定性算子，仍会让两次训练出的权重文件不同；
- 数据集是「目录」而不是「文件」，目录里多一条样本、一个标注被改，产物就变了，而目录本身没有哈希；
- 训练框架、CUDA 版本、驱动版本、混合精度策略都会改变数值结果。

这不是可以绕过的工程细节，它决定了后面所有事：

- 「同一个模型」在 AI 产线里是**需要证据的结论**，不是默认成立的前提；
- 「可复现」是需要额外工程投入才能获得的属性（固定种子、锁定数据版本、锁定依赖、固定硬件），不是默认属性；
- 清单的哈希语义在这里失效，所以 AI-BOM 不可能只是「SBOM 加几个字段」。

这里有个容易被忽略的细节值得单独说。PyTorch 官方文档在介绍确定性开关时写了三句话，其中两句直接否掉了常见的简化理解：**确定性不等于可复现**（原文：这一项设置本身并不总能保证应用可复现）；**确定性算子有性能代价**（确定性实现通常比非确定性实现慢）；**没有确定性实现的算子直接抛错**（例如 `avg_pool3d_backward_cuda does not have a deterministic implementation`）。也就是说，连「把种子固定住」这件事本身，在工程上都是不完备的。

## 二、端到端能力地图：六层各自做到哪一步

把一条 AI 产线要建的能力拆开，大致是六层。每层都有成熟工具，问题在于**层与层之间不共享键**。

```mermaid
graph LR;
    A["L1 制品存储与分发<br/>模型仓 / 数据仓 / 对象存储"] --> B["L2 数据版本与血缘<br/>数据集有稳定身份"]
    B --> C["L3 流水线与实验血缘<br/>代码+参数+产物"]
    C --> D["L4 模型登记与放行<br/>谁批准上线"]
    C --> E["L5 来源证明与签名<br/>谁在什么环境对哪些字节签了名"]
    D --> F["L6 风险识别与漏洞管理<br/>制品级缺陷怎么管"]
    E --> F
```

### 2.1 制品存储与分发：模型和数据集存放在哪

这一层要回答的是：**东西放在哪，以及「拿到的是不是同一份」。**

| 制品形态 | 典型实现 | 不可变身份靠什么 | 它**不**记什么 |
| --- | --- | --- | --- |
| 模型仓 | 模型仓库即 Git 仓库；大文件以指针文件留在 Git 里、字节存对象存储，指针文件里带 `SHA256`；新后端还做分块去重；版本取分支、标签或**提交哈希** | 内容哈希 + 提交哈希 | **没有针对权重本身的发布者签名或 provenance 证明**；也不校验模型卡里 `datasets` 字段指向的数据集是否真实存在 |
| 推理契约 | Triton 的模型仓库目录约定：`<模型名>/[config.pbtxt]/<版本>/<模型文件>`，数字版本目录，版本策略决定哪些版本可用 | 不是身份机制——它管「怎么加载」 | 不证明字节没被改 |
| 服务编排 | KServe 用 `storageUri` / `storageUris` 指定制品位置，由 init container 下载后加载 | 无 | **自己不持有模型元数据权威** |
| 私有制品库 | Harbor 等按 OCI artifact 组织，artifact 以 sha256 digest 标识，可挂签名与 SBOM 作为附件，支持自定义 OCI artifact | digest + 附件 | 不做版本晋升审批，不记训练血缘 |
| 数据表格式 | Delta Lake 的事务日志、Iceberg 的快照父子链、Hudi 的时间线与提交元数据 | 快照 / 版本 / instant | 不提供列级血缘 |

模型仓库里有一处分工值得说清楚，因为它决定了签名该签什么：**配置文件与权重是两个东西**。配置文件描述架构蓝图（层数、词表大小、注意力头数等），权重是参数本体，大模型还分片并带一张分片映射表。所以「给模型签名」如果只签权重文件，**换掉配置文件一样能骗过验证**——这正是 OMS 把整个目录列进签名清单要解决的问题。

还有一个容易被误判的点：**模型仓库提供的三层防护都不等于来源证明。** 内容哈希能证明「文件没变」，提交签名能证明「持有私钥的账号做了这次提交」，恶意软件与 pickle 扫描能拦住一部分加载期风险——但三者都回答不了「这份权重是不是发布者以所声称的方式产出的、且未被第三方替换」。

### 2.2 数据版本与血缘：让数据集有稳定身份

这一层要回答的是：**同一批数据，在三个月后还能不能被精确地指认？**

| 工具 | 它记的是什么 | 它**不**记什么 | 粒度 |
| --- | --- | --- | --- |
| DVC | `dvc.yaml` 定义 stage DAG；`dvc.lock` 记每个依赖的 `path` + `md5`、**参数的每个键值**、每个输出的 `path` + `md5` + `size` | 不记代码内容（代码归 Git 管）；不记种子；`.dvc` 文件里的 `repo` / `db` 依赖项是它唯一能记外部数据来源的地方 | 文件级 |
| lakeFS | commit ID = **该次提交全部内容的摘要**；commit 元数据含提交者、时间、消息与自定义键值；物理路径由对象内部 ID 派生（对象不按逻辑名存放） | 不记训练配置、种子、代码；纯数据版本层，不是实验层 | 对象 / 文件级 |
| Delta Lake | `_delta_log` 事务日志是真相源；`VERSION AS OF` / `TIMESTAMP AS OF` 时间旅行；`DESCRIBE HISTORY` 给出 `operationParameters`、`operationMetrics`、`readVersion`、`job`、`clusterId` 等列 | 不提供列级血缘；不记上游作业的代码与参数 | 表级（可回溯到上游文件与源表版本） |
| Apache Iceberg | `snapshots.parent_id` 构成快照父子链；`summary` 记录增删记录数与文件数（还带写入作业的标识）；`refs` 管分支与标签；`expire_snapshots` 做保留期 | 不提供列级血缘；分支与标签默认永不过期，需要自己配保留策略 | 表级 |
| ML Metadata | `Artifact` / `Execution` / `Event` / `Context` 四类实体；`Event` 的 `path` 能下探到产物内的具体字段；类型系统里 `ArtifactType` 内置 `DATASET` 与 `MODEL`，`ExecutionType` 内置 `TRAIN` | **不自动记任何内容哈希**（要自己定义类型并写进属性）；不记代码 commit | 产物级 + 执行级 + 事件级 |
| OpenLineage | 事件模型：`RunEvent`（运行时）、`JobEvent` / `DatasetEvent`（设计期，不关联到具体运行）；facet 是可扩展的元数据单元，`sourceCodeLocation` facet 明确包含 git SHA，`sourceCode` facet 可含完整源码 | 没有 ML 专用 facet——模型只能被表达成「一种 Job」；自定义 facet 要按规范加项目前缀 | 作业 / 数据集级 |
| DataHub | 列级血缘，三种添加方式：模糊匹配、严格匹配、自定义映射；还能用 SQL 解析自动推断 | 不记内容哈希；血缘是声明出来的边，不是从内容派生出来的 | **列级**（三者中最成熟） |

这一层最值得单独一提的是 **Delta Lake 的时间旅行**，它的官方动机写得非常直白：由于表会自动更新，同一个查询在不同时间返回的结果可能不同，**用时间旅行可以把跨多次调用返回的数据固定下来**。这就是「可复现读」在数据层的答案——不是记住查询结果，而是记住**版本**。

而这一层整体的一个共同短板是：**它们给的是表级或文件级的身份，不是记录级的语义。** 想回答「这一列的值是从哪来的」，要靠 OpenLineage / DataHub 那一族；而它们又不记内容哈希。

### 2.3 流水线与实验血缘：把「这次训练是怎么来的」记下来

| 工具 | 它记的是什么 | 它**不**记什么 | 粒度 |
| --- | --- | --- | --- |
| Argo Workflows | 工作流是模板组成的 DAG；产物由 artifact repository（配置项 + 键）定位；区分「硬连线产物」与「仅键产物」 | 不记数据内容哈希；不记代码版本（镜像标签是用户自己写的字符串）；不提供模型注册 | 任务级（产物只是指针） |
| Kubeflow Pipelines v2 | 编译后的中间表示就是 `PipelineSpec` 协议缓冲；段落含 `components`、`deployment_spec`、`root`、`pipeline_info`、`sdk_version`、`schema_version`、`default_pipeline_root`；**「pipeline context」把同一模板的多次运行归组**，后端用它关联产物与执行 | 不记数据内容哈希（数据集等大输入按**路径**传递）；**不记 pipeline 代码的 git SHA** | 组件级 + 产物文件级（仅路径） |
| MLflow Tracking | 一次运行记参数、指标、标签与产物；系统标签含 `mlflow.source.name`、`mlflow.source.type`、`mlflow.source.git.commit`、`mlflow.source.git.branch`（**仅 Projects 场景**）、`mlflow.parentRunId`、`mlflow.docker.image.name`；`mlflow.data` 的数据集对象带**自动计算**的摘要 | **不记权重文件的哈希**——模型元数据文件的字段清单里没有校验和项；数据集摘要按类型不同，评测集用的是**抽样行**哈希；不记种子；数据集与运行的关联要靠显式调用 | 产物级 + 数据集摘要级 |
| Flyte / Metaflow / Airflow | 用协议缓冲定义工作流与节点、执行期元数据由服务端数据库管理；Metaflow 另有命名空间隔离与产物元数据；Airflow 的开源血缘扩展把 DAG 与任务翻译成标准血缘事件 | 都不记数据内容哈希；Airflow 这一族不自己建血缘模型，只做翻译 | 作业 / 任务级 |

这一层有两个「不记」特别值得单独拎出来，因为它们正好卡在关键位置：

**Kubeflow Pipelines 不记 pipeline 代码的 git SHA。** 它记的是编译产物的协议缓冲版本和 SDK 版本，但「这份流水线定义代码是哪个提交」这件事它不管。而这恰恰是训练血缘里最该被固定的一项。

**MLflow 不记权重哈希。** 它的模型元数据文件里有运行 ID、模型签名、示例输入、框架信息，但**没有校验和字段**——权重是作为普通产物上传的，不为它算内容哈希并写进模型元数据。后果很直接：**你没法只凭 MLflow 的存储回答「这组权重比特是否确由某个数据集产生」**，只能回答「某次运行同时记录了这两样东西」。这是**指针式关联**，不是**内容式证明**。

另外，`mlflow.data` 的摘要机制还有一个细节值得记住：**不同类型的数据集，摘要算法不同**。标准数据集按内容与结构算，**只含元数据的类型根本不对数据做哈希**，而**评测集用的是抽样行哈希**（官方称为大数据集的优化）。所以「MLflow 记了数据集摘要」这句话，不能直接等同于「MLflow 记了数据集内容的完整哈希」。

### 2.4 模型登记与放行：模型集怎么管

| 系统 | 它管什么 | 它**不**管什么 |
| --- | --- | --- |
| 模型注册表 | 版本化 + 别名（如 `@champion`）+ 标签（如任务类型、`validation_status:approved`）+ 注解与描述；模型版本记录 `source` 与 `run_id`，可回溯到产出它的实验与运行 | **开源版里数据集不是一等实体**——没有摘要、没有表版本、没有快照标识；跨 workspace 追踪用了哪些数据集是商业版额外提供的能力；**人工写进模型卡的 `datasets` 不被校验，也不参与依赖计算** |
| 私有制品库 | 制品登记、项目与仓库权限、附件（签名 / 清单） | 不做版本晋升审批，不记训练血缘 |
| 推理侧目录 | 部署契约与加载约定 | **不持有模型元数据权威** |

这一层有一个必须分清的概念：**「登记」和「放行」不是一件事。**

登记是编目——把这个模型登记进来，记上它是什么、来自哪次运行。放行是准入判定——凭什么允许它上线。传统软件里两者常被混在一起，结果是**需要追溯时找不到真正该找的那条记录**（你登记了 50 个模型，其中 3 个上过线，但你不知道是哪 3 个、依据什么批的）。

而模型注册表这一层还有个更微妙的坑：**它记的「数据集」和真正的数据集之间没有绑定关系。** 开源版 MLflow 里，数据集只是运行里的一项参数或一个路径，没有稳定身份；模型卡里手写的 `datasets` 字段是自由文本，没有任何机制保证它指向真实存在、且已被冻结的数据快照。

所以这一层能可靠回答的是「**哪个模型来自哪次运行、用的是什么参数**」，不能可靠回答「**用的是哪一版确定的数据**」。

### 2.5 来源证明与签名：唯一能给制品「盖章」的一层

这一层是六层里**唯一能产生保证**的，而且它内部的分工很清楚。

**通用骨架是 in-toto Attestation Framework**（当前规范 v1.2.0）。它定义了三层结构：DSSE 信封（负责认证与序列化）→ Statement（把声明绑定到 subject，并标明谓词类型）→ Predicate（类型特定的元数据体）。Statement 的形状是固定的：

```json
{
  "_type": "https://in-toto.io/Statement/v1",
  "subject": [{ "name": "<NAME>", "digest": { "<ALGORITHM>": "<HEX_VALUE>" } }],
  "predicateType": "<URI>",
  "predicate": { }
}
```

规范原文有一句关键的话：**subject 只按摘要匹配，不区分内容类型**。所以从格式上，subject 完全可以指向一个模型权重文件——把权重的 sha256 放进 `digest` 就行。但 in-toto 官方维护的谓词清单里**没有任何 AI/ML 类型**（没有 model、dataset、training）。通用骨架不替 AI 制品定义语义，这是留给上层的活。

**SLSA**（当前规范 v1.2，采用 track 制）把「构建过程」的来源证明做成了可分级的东西：Build L1 是「有 provenance」，L2 加签名与托管构建平台，L3 再加固构建平台以防构建中篡改。provenance 的内容是 `buildDefinition`（`buildType` / `externalParameters` / `internalParameters` / `resolvedDependencies`）加 `runDetails`（`builder.id` / `metadata` / `byproducts`）加 `subject`。

**但 SLSA 没有训练这一层。** 它的术语表把 artifact 定义得很宽（「一份不可变的数据块，主要指软件，但可用于任何制品」），所以**形式上**你可以用一个自定义 `buildType` 把训练脚本当构建类型、把训练数据集当 `resolvedDependencies`；但规范不定义训练语义，也没有对应的等级保证。这叫借用框架，不叫规范支持。

**Sigstore / cosign** 解决的是「谁签的」和「签的哪些字节」的分离。cosign 官方文档明确写着可以给**标准文件和 blob** 签名（`cosign sign-blob`），不限于容器镜像；keyless 模式用 OIDC 身份换短期证书，签名进 Rekor 透明日志。这一层能对一个权重文件做 keyless 签名，**但不解决模型是「一整个目录」的问题**——一个模型通常是权重分片 + tokenizer + config + 模型卡的集合。

**OpenSSF Model Signing（OMS）就是为这个缺口来的**，而且是这一层目前**唯一一份面向模型与数据集的规范化签名格式**。它的做法是薄层叠加，不另起炉灶：

| 关注点 | OMS 复用哪个规范 |
| --- | --- |
| 签名信封 | DSSE（Dead Simple Signing Envelope） |
| 声明载体 | in-toto Attestation Framework v1 |
| 打包容器 | Sigstore Bundle 格式 |

OMS 自己只定义上游留给应用的部分：谓词类型与谓词体结构、**模型文件的枚举/哈希/排序的规范化规则**、**subject 的计算方式（模型的 root digest）**、以及「磁盘上的目录 ↔ 已签名清单」的验证流程。谓词类型是固定的 URI：

```
https://model_signing/signature/v1.0
```

规范要求实现必须原样设置这个值（早期参考实现用过的 `https://model_signing/Digests/v0.1` 已被标记为废弃）。谓词体只有两个必需键：`resources`（模型目录里每个文件的清单，按 in-toto Resource Descriptor 描述）和 `serialization`（序列化元数据，含 `method`、`hash_type`，分片序列化时还有 `shard_size`，以及 `ignore_paths`、`allow_symlinks` 这两个排除规则）。组装出来的 Statement 长这样：

```json
{
  "_type": "https://in-toto.io/Statement/v1",
  "subject": [ { "name": "<模型目录名>", "digest": { "sha256": "<root digest>" } } ],
  "predicateType": "https://model_signing/signature/v1.0",
  "predicate": { "resources": [], "serialization": {} }
}
```

**它解决的正是「攻击者替换了 tokenizer 或 config 而权重不变」这个洞**——因为签名覆盖的是整个目录的清单，不只是某一个文件。

**它不解决什么，要说清楚**：OMS 里**没有任何训练血缘字段**。数据集来源、训练代码、超参、框架版本，一个都没有。OpenSSF 的官方发布稿把这一点写得很明白——这是「迈向安全 ML 供应链的第一步」，接下来的计划是「扩展到数据集签名」，再往后才是纳入其他 ML 相关制品与元数据。

**还有一个「打包」层的规范常被和上面混为一谈**：`BagIt` 是 RFC 8493（美国国会图书馆与 Stanford Libraries 共同提出，2018 年 10 月，Informational）。它的结构是 `bagit.txt` + `data/` 载荷目录 + `manifest-<algorithm>.txt`（每个载荷文件恰好出现一次）+ 可选的 `tagmanifest-*.txt`、`bag-info.txt`、`fetch.txt`。但它的完整性保证有一句官方限定语非常关键：**「这能高度防住数据损坏，但它不是为抵御主动攻击而设计的。」** 换句话说，BagIt 解决的是打包与抗损坏，不是来源证明。

### 2.6 风险识别与漏洞管理：AI 制品的「漏洞」长什么样

这一层要先把「缺陷」分型，因为 AI 产线里的缺陷**不是一种东西**：

| 缺陷类型 | 例子 | 走哪套流程 |
| --- | --- | --- |
| 库、加载器、周边依赖 | 权重反序列化远程代码执行、推理框架漏洞、插件缺陷 | 传统 CVE / OSV / VEX + 依赖升级，成熟 |
| **模型内容本身** | 基座权重里的隐藏触发器、训练残留的投毒行为 | **没有对应的漏洞流程**——只能走准入：来源证明 + 基座可信度评估 + 必要时的行为评估 |
| 描述与元数据失真 | 模型卡里的评估结论与实际不符、数据集描述与内容不符 | 审计与对账，没有工具能自动发现 |

第二行是整层建设的核心难题，下面 6.2 节展开。

## 三、把六层叠起来看：三个真正的洞察

### 3.1 六层之间唯一的共同键是内容哈希，而哈希只回答「变没变」

把上面所有工具摊开看，它们记录东西的方式高度一致：**内容摘要**。

- 模型仓里，一个权重文件按它的 sha256 标识；
- 数据集描述规范里，文件清单配一个 `sha256` 字段；
- BagIt 用 `manifest-<algorithm>.txt`；
- 模型签名规范把每个文件的哈希写进 `predicate.resources`，再把这些哈希合成一个 root digest 当 subject。

这就是业界给「制品身份」的统一答案：**内容寻址**。但它有一个共同的天花板：**哈希能证明「内容没变」，不能证明「是谁在什么时候换的」，也不能证明「这份内容是按声明的方式产生的」。**

所以要回答「这个模型是谁训的」，哈希不够；要回答「这份权重是不是被人替换过」，哈希也不够——**签名**才能把「某个身份签了这些字节」和「字节本身」分开。

**但还有比这更硬的一道墙：各层的命名空间互不相通。**

| 层 | 标识一个模型或数据集的方式 |
| --- | --- |
| 模型仓 | `仓库名 + 提交哈希` |
| 模型注册表 | `模型名 + 版本号`（外加别名） |
| 数据表格式（Delta） | `表路径 + 版本号` |
| 数据表格式（Iceberg） | `表 UUID + 快照 ID` |
| 容器 / 制品库 | `名字 + 摘要` |

**这五套标识符之间没有映射关系。** 所以「跨模型仓库和数据集仓库做血缘」在没有额外映射表的情况下**无法自动完成**——这也是为什么在 AI-BOM 这类格式里，「这个模型用哪些数据集训的」这条关系目前只能靠**人工填写**，而不是自动推导。

### 3.2 训练过程不是制品，只能作为「声明」存在

这是理解整件事的关键分野。

传统供应链里，**制品是离散的、可寻址的**：一个 jar、一个镜像。而 AI 产线里最关键的那个东西——**一次训练**——不是一件可以取哈希的产物。它是一段**过程**：代码 + 数据 + 配置 + 硬件 + 随机性。同一份数据和代码，跑两次不保证训出同一份权重。

过程不能被哈希，但可以被**声明**。这就是为什么这一层的规范全都是 attestation 形态（谁签的、关于谁、声称什么），而不是清单形态（有什么、关系是什么）。**清单描述存在物，attestation 描述行为。**

而这一层目前的实际覆盖是：

| 环节 | 有没有被广泛采用的规范 | 依据 |
| --- | --- | --- |
| 权重身份与完整性 | **有** | OMS v1.0 |
| 权重的构建血缘 | **没有** | SLSA 只有 Build 与 Source 两个 track，无训练 track |
| 训练配置 / 超参 | **没有** | SPDX 有 `hyperparameter` 自由键值与 `informationAboutTraining` 自由文本；CycloneDX 有结构化 `modelParameters`，但那是清单字段，不是证明 |
| 训练代码 | **没有** | RO-Crate 记录脚本与工作流，但那是打包记录，不是签名证明 |
| 数据集来源 | **部分** | ML Croissant 1.1 用 PROV-O 表达血缘，但**不签名**；BagIt 明确不防主动攻击 |
| 数据集签名 | **未完成** | OpenSSF 发布稿写明这是下一步 |

所以**没有任何一个规范把「数据集 + 训练代码 + 训练配置 + 权重」串起来并提供端到端验证**。最接近的组合是「OMS（权重与身份）+ ML Croissant 1.1（数据血缘，但无签名）+ 把训练当构建处理交给 SLSA（需要自己定义 `buildType`）」——**这是我推断出的可行拼法，不是任何规范规定的做法。**

### 3.3 数据血缘与模型血缘是两套粒度，没有任何工具把它们合成一次原子记录

这是最容易被忽略、但工程上最要命的一条。

**数据血缘**关心的是「这个字段/这张表的值从哪来」，成熟形态是**列级**：一个作业产出哪些数据集、数据集有哪些字段、字段之间怎么派生。OpenLineage 的事件模型、DataHub、Marquez 这一族做的是这件事，粒度可以到列。

**模型血缘**关心的是「这个权重是用哪批数据、哪份代码训出来的」，粒度是**制品级**：一次运行、若干数据集引用、一个权重文件。

两者的方向是**相反**的——数据血缘自下而上（数据 → 作业 → 表 → 列），模型血缘自上而下（代码 + 数据 → 运行 → 权重）。**它们之间的中间地带是「一次训练运行」，而那正是原子性最难保证的地方。**

这就是「AI-BOM 难产」的真正原因，比「没有一个地方能原子地拿到全部信息」更精确一层：**不是没有地方记，而是记的东西之间没有共同键。** DVC 记的是数据集文件哈希，MLflow 记的是 run 的参数与代码版本，模型仓记的是权重哈希，实验跟踪记的甚至不记数据集内容哈希——把它们拼成一份清单，就必然是**跨系统拼接**，而拼接就意味着可能拼错、可能漏、可能过时。

**能不能用一套统一的图模型把两者合起来？可以，但代价很明确。**

有一类系统试图用同一套图模型同时容纳数据与模型：产物的类型系统里内置「数据集」与「模型」两类，运行类型里内置「训练」，关系用「产物 ↔ 运行」的事件连接，并且事件可以下探到产物内的具体字段。这是目前**唯一在同一套模式内同时装下模型与数据**的做法。

但它仍然**不记任何内容哈希**——产物只有 URI 和一组自定义属性，哈希要自己定义类型并写进去。而且它和事实层的数据血缘规范之间**没有官方集成关系**：两者可以语义映射（运行对应作业、产物对应数据集、事件对应输入输出），但那是映射，不是集成。

所以准确的说法是：**模型血缘与数据血缘在存储层确实是两套；但在关系层可以被统一成一张图。统一的代价是——统一后的那张图里，模型权重是没有哈希的。**

### 3.4 「目录 / 血缘 / 注册表」三种角色在 AI 场景里被打破了

传统 IT 基础设施里有三个角色，边界清楚：

| 角色 | 回答的问题 | 性质 | 典型实现 |
| --- | --- | --- | --- |
| **目录**（catalog） | 有哪些资产？谁拥有？状态如何？ | **派生层**，可以重建 | 企业数据目录类系统 |
| **血缘**（lineage） | 这东西从哪来？流向了谁？ | **事实层**，由运行时产生 | 作业级血缘规范及其实现 |
| **注册表**（registry） | 登记、审批、版本晋升、对外分发的闸门在哪？ | **决策层**，状态由人设定 | 模型注册表、私有制品库 |

这三者分得开，是因为**目录里的东西都有单一权威源**。

**在 AI 场景里，同一份「模型」同时出现在三处，而且互不同步**：模型仓是字节的权威（权重 + 模型卡），实验跟踪 / 注册表是运行血缘的权威（哪次运行产出它），数据目录是组织编目的权威（谁在用、哪个环境）。**没有任何一个系统会强制这三者一致。**

所以「建一个企业级 AI 资产目录」这件事的真实工作量，不在建表，而在**持续对账**。而且现在**没有**任何一个开源系统能把「全组织的模型与数据集」自动汇成一份完整的机读清单——能拼出来的最接近方案是四件套：

1. **生成**：从模型仓抽取元数据产出 CycloneDX 格式清单的开源工具（下面 7.3 节细说）；
2. **存储**：JSON 文件随制品走、作为制品库附件挂上，或存进实验跟踪服务与数据目录；
3. **聚合查询**：把各类清单与证明汇进图数据库的聚合层，或用现有的软件成分平台承接；
4. **血缘补链**：靠作业级血缘那一族把数据集和运行的边补出来。

拼起来之后还有三处硬缺口：**生成侧的覆盖面**（主流生成器以公开模型仓的单个模型为输入，不是「发现全组织模型」）、**字段侧**（下面 7.3 节会讲，最关键的那个字段在官方实现上其实是空的）、**消费侧**（现有的成分管理平台对机器学习模型组件类型的支持，官方文档都没有说明）。

## 四、断链最常发生的三处

### 4.1 数据集：来源、许可与去标识

数据是这条链的起点，也是最容易出事的一环。三个问题各自对应一个真实风险：

**来源** —— 这批数据从哪来的？公开数据集、爬来的、用户上传的、还是采购的？来源不明意味着你无法评估它是否被投毒，也无法评估它是否包含未经授权的内容。

**许可与同意** —— 数据能不能用、能不能再分发、里面有没有个人信息、用户是否同意被用于训练。这一组问题在传统软件供应链里**没有对应物**：传统供应链最底层的原料是代码，而代码有作者、有许可证、有分发协议。

**去标识** —— 「我们把 PII 去掉了吗」不是布尔问题。「删了姓名但保留了邮编 + 生日」在很多场景下仍然可以重标识。所以去标识方法与「数据是否含敏感个人信息」是两个独立字段，不是一回事。

这一环还有一个结构性困难：**数据集会变，但它的版本不像代码那样自动带出来。** 清单里的数据集版本号只是一个字符串，而数据湖里一个目录的内容随时在被改。

### 4.2 权重：来源可信度与「加载格式即执行路径」

模型权重有两个独立的风险。

**第一个是来源。** 从模型仓拉下来的权重，它的哈希能告诉你「文件没被改过」，但告诉不了你「这个权重是不是在有问题的数据上训出来的」。**签名解决的是完整性，不是来源可信度**——一个被投毒的模型可以被完整地签上名。OMS 也没能改变这一点，它签的是这组字节，不是这组字节的来历。

**第二个更技术、也更容易被忽略：权重的加载格式本身就是一条执行路径。**

Python 生态里模型权重常用 pickle 一类格式保存。**反序列化 pickle 在设计上就可以执行任意代码**——这本来是它的功能（能存任意 Python 对象），但用在一个「从外部下载的制品」上，就等于把下载模型变成了下载可执行文件。

`safetensors` 的思路相反：**只存张量，不存代码**，加载时没有对象重建这一步，这条执行路径被收窄了。它还限制了 header 大小、要求地址区间不重叠，以避免畸形文件造成拒绝服务。

**注意 safetensors 解决的是「加载期安全」，不是完整性机制**——它不做签名、不做内容寻址、不阻止「换一个同样合法但内容不同的权重文件」。这一层仍然是 OMS 或 cosign 的活。

静态分析这边也有工具：`fickling` 是一个 pickle 反编译器与静态分析器，做符号执行但不真实执行，能识别 PyTorch 各版本的格式。

这一条和 SBOM 时代没有对应物。在 SBOM 里，最坏的制品是「有漏洞的库」；在 AI 供应链里，最坏的制品可以是「加载即执行」。

### 4.3 微调模型：血缘天然不完整，而且基座本身可能就是攻击面

产线上产出的模型，大量不是从零训的，而是在某个基座模型上微调而来。模型的构成是三块：**基座权重 + 自己的数据 + 自己的超参**。

前两块的组合产出一个新模型，但——**基座模型的原始训练信息，你多半不知道。** 一个开源基座模型通常只公开了模型卡和技术报告，不公开完整的数据集清单、训练配方和随机种子。所以 AI 供应链里的血缘断裂**不是流程疏漏，是结构性的**。

这一环还有一件更严重的事：**基座权重本身就可能是被投毒的**。

有研究专门演示了「下载一个不可信的预训练权重，再在上面微调」本身就是一条完整的攻击路径：攻击者在预训练权重里植入触发器，下游微调之后触发器照样生效；并且这个攻击**即使攻击者对数据集和微调流程了解有限也能成立**。另有研究表明触发器可以藏在预训练权重里，使得**下游做数据清洗完全无效**——触发器在权重里，不在数据里。

所以这里有一条很实际的推论：**信任边界必须前移到权重获取环节，无法靠下游审计消除。** 一份再完整的 AI-BOM 也描述不了一个来源有问题的基座。

## 五、「来源清洁」的三条技术路线

「数据与模型来源是干净的」这个目标，业界目前分三条路线在做，成熟度差别很大。

### 5.1 数据侧：清洗与人工审核为什么不够

**干净标签投毒（clean-label poisoning）**是这条路线的分水岭。有一组经典研究演示了：攻击者**不需要控制标注函数**——只要把带触发器的样本留在公开网络上等爬虫抓取，爬来的数据集在训练之后就会带上后门。在迁移学习场景下，**一个毒样本**就足以控制分类器行为。

还有一类攻击专门构造**既高效又标签一致**的后门：毒样本在人工审查下看起来标注正确、语义也说得通。这直接打穿了「人工复核训练集」这条主流防线。

**所以「清洗 + 人工审核」不是完整答案**，原因是结构性的：审核面对的是**已经伪装好的**样本；而且审核发生在**下游**，而触发器可能在上游就已经在了。学界给出的更硬的方向是**认证型防御**——例如有工作用扩散模型去噪作为干净标签投毒的认证防御，把多种攻击的成功率压到很低且精度损失可忽略。但这类方法的自陈边界也要看：认证型防御伴随效用损失，启发式防御依赖「防御者已知目标测试输入」这类不现实假设，对自适应攻击的通用性有限。

### 5.2 模型侧：后门为什么难清

模型侧的结论比数据侧更硬，而且反直觉。

**第一步**：后门**跨任务存活**。经典的路牌分类器后门演示证明，换任务重训一遍并不能清掉它——触发时目标模型的平均精度会明显下降。换句话说，「重训一遍」不是清理手段。

**第二步，更狠**：有研究系统性演示了**后门行为不会被 SFT、RL、对抗训练移除**，模型越大越持久，经思维链蒸馏后仍然存在。而其中最反直觉的一条是：**对抗训练反而让模型更善于识别并隐藏触发器**——也就是说，防御过程本身制造了「已经安全」的假象。

**这一步的工程含义**：安全训练不是后门检测手段。指望「跑一遍安全对齐流程，后门就洗掉了」是错的；反过来，一次「通过了对抗训练」的评估结果，不能作为「这个模型干净」的证据。

### 5.3 证明侧：可验证训练与远程证明

第三条路线是**不做检测，而是做证明**。目前有两条成熟度不同但方向一致的技术线。

**可信执行环境（TEE）+ 远程证明**：以 GPU 加速器的机密计算（confidential computing）与远程证明（remote attestation）实现为代表，提供硬件信任根与远程证明能力，可以对「在什么硬件、什么加密状态下执行了哪段代码」给出可验证声明，并配套有证明 SDK。信任假设落在 TEE 厂商与硬件实现上。

**零知识可验证训练（verifiable training）**：这条路线的目标更强——**在不泄露权重的前提下**，证明「这份权重确实是用这份数据、这份代码算出来的」。零知识的性质保证了「不泄露」这个前提本身。学术上已经把这块分成了 verifiable training / testing / inference 三类，成熟度依次下降；也已经有工作给出了规模证据：五万样本的差分隐私线性回归训练，可以在单机几分钟内生成证明、亚秒级完成验证。

**但两条路线的边界都必须说清楚**：

- ZK 证明只对**能被电路表达的计算**成立。大规模神经网络训练的表达力与证明成本仍是公开难点。现有规模证据集中在多项式/线性训练器这一类模型上。
- TEE 证明的是**执行环境与代码身份**，不证明数据的语义合法性——数据有毒、有偏、被投毒，它一概不管。
- 两者合起来能回答「权重是不是按声明的方式、用声明的数据算出来的」，但**回答不了「这批数据本身合不合法、是不是被投毒过」**。

**所以「来源可证明」和「来源干净」是两个不同的问题**，前者有技术手段在推进，后者目前只能靠上游流程与人工审核。

## 六、AI 制品怎么进漏洞管理

### 6.1 能进的：加载器与依赖

现有的 CVE / OSV / VEX 体系**能**覆盖 AI 产线里的相当一部分。典型形态可以看 PyTorch 那个反序列化远程代码执行漏洞（`torch.load` 在 `weights_only=True` 下的反序列化问题，编号 CVE-2025-32434，CWE-502，CVSS v4 评分 9.3，影响 2.6.0 之前的版本，修复于 2.6.0）。

注意这条记录的形态：**受影响对象是库与加载路径，不是权重内容本身**。可登记的信息天然是「版本区间 + 补丁版本」。

推理框架、加载器、插件、周边依赖，都在这一类的射程内。

### 6.2 进不了的：模型内容本身没有版本语义

而模型内容上的「缺陷」在 CVE 体系里**没有对应物**。原因有三层：

1. **后门不是「缺陷版本」，是被有意训练出来的行为。** 它无法用补丁撤销——只能重新训练，或者重新获取一份可信的权重。传统流程里「升级到 X 就修好了」这句话在这里没有意义。
2. **数据投毒没有「受影响数据集版本号」这种东西。** 你没法说「这个数据集的 1.2 版本有漏洞，1.3 修好了」。
3. **「同一版本 = 同一制品」这个基本假设不成立。** 前面提过，PyTorch 官方文档自己就写了「确定性设置本身并不总能保证应用可复现」。

这三条合起来解释了为什么 **MITRE 自己也承认这条线还不成熟**：CWE-1426（生成式 AI 输出校验不当）由 CWE 人工智能工作组创建并随 CWE 4.15 发布，条目页上带着一条**研究空白说明**，明说 AI/ML 相关弱点尚未被充分理解、术语与弱点模式仍在演进，该条目的漏洞映射还被标为 **DISCOURAGED（不建议使用）**。

### 6.3 风险分类体系的现状

| 体系 | 覆盖什么 | 不覆盖什么 |
| --- | --- | --- |
| MITRE ATLAS | 攻击者对 ML 系统做什么。官方口径是 16 个战术、221 个技术、44 个缓解措施、77 个案例研究 | 模型制品本身的版本缺陷与 CVE 语义 |
| OWASP Machine Learning Security Top 10（2023 版，草案） | 输入操纵、数据投毒、模型反演、成员推断、模型窃取、AI 供应链攻击、迁移学习攻击、模型偏移、输出完整性攻击、模型投毒 | 是 lab 项目且官方自述「当前版本是草案且被频繁修改」 |
| OWASP Top 10 for LLM Applications 2025 | 应用侧十项风险，其中 LLM03 供应链、LLM04 数据与模型投毒与本文主线直接相关 | 模型文件本身的版本缺陷 |
| CWE（CWE-1426 等） | 弱点分类 | 条目自带研究空白说明，漏洞映射被标为不建议使用 |

注意 ATLAS 和 OWASP ML Top 10 回答的是**同一个问题的不同粒度**：ATLAS 面向「怎么打」，OWASP ML Top 10 面向「有哪些类别的风险」，而 CVE/CWE 面向「怎么登记和跟踪」。**这三套之间目前没有映射表**，这本身就是缺口的一部分。

### 6.4 检测工具的边界

| 工具 | 做什么 | 边界 |
| --- | --- | --- |
| `fickling` | pickle 静态分析，符号执行但不真实执行，识别 PyTorch 各版本格式 | 只管加载期，不看权重内容 |
| `garak` | 大模型安全探测框架（红队） | 测的是**行为**，不是来源；后门不在行为表面 |
| OWASP GenAI AIBOM Generator | 从模型仓抽取元数据，输出 CycloneDX 1.6 JSON，带完整性评分与改进建议 | 它生成的是**事实的结构化记录**，不判断事实为真 |
| k8s-aibom | 为每个工作负载产出一份 CycloneDX 格式的 ML-BOM | 同上 |

这张表值得单独强调，因为它点出了整件事的关键：**这些工具解决的是「把事实结构化记下来」，解决不了「事实为真」。** 清单里的字段——是否用过这份数据、是否被投毒、是否含后门——**本质上无法从制品静态推导出来**。

**清单是证据的目录，不是证据。**

## 七、描述与清单格式：AI-BOM 只是其中一格

### 7.1 四套元数据格式，三种范式

现在可以把「格式」这一层摊开看了。按治理方和范式分，至少有四套独立的「数据集/模型元数据格式」，加上三层证明与签名机制。它们的定位并不重叠。

| 格式 | 治理方 | 版本 / 日期 | 范式 | 密码学保证 | 粒度 | 训练血缘 |
| --- | --- | --- | --- | --- | --- | --- |
| SPDX 3 Dataset / AI profile | SPDX / Linux Foundation | 3.0.1（2024-12-17） | 清单 / 图谱 | 无，靠外部签名机制 | 包（Element） | 仅自由文本 `informationAboutTraining` |
| CycloneDX ML-BOM | CycloneDX / OWASP | 1.6 / 1.7 | 清单 | 可带 JSF 签名 | 组件（component） | 结构化 `modelParameters` 与 `modelCard.datasets` |
| OWASP AIBOM | OWASP GenAI | 项目与工具，规范尚未发布 | 清单 | 未定 | 组件 | 声称覆盖，细节未定 |
| ML Croissant | MLCommons | 1.0（2024-03-01）、1.1（2026-01-29） | 数据集自描述 | 仅 `sha256` 字段 | **数据集 / 资源 / 记录 / 字段** | 有，1.1 起基于 PROV-O |
| Data Package | Frictionless / Open Knowledge | v1（v2 在研） | 数据集描述 | 无 | 资源 + 结构 | 无 |
| RO-Crate | ResearchObject | 1.3（2026-06-22） | 科研对象打包 | 无 | 数据实体 + 上下文实体 + 动作 | 有，基于 PROV-O |
| BagIt | Library of Congress | RFC 8493（2018-10） | 打包 + 校验 | 仅哈希，**明确不防主动攻击** | 文件 | 无 |
| 模型卡 / 数据卡 | 学术提出，平台落地 | 论文 2018 / 2019 | 叙述性文档 | 无 | 自由 | 叙述 |

### 7.2 三条值得记下来的观察

三条值得记下来的观察：

**第一，它们是分层互补，不是竞争。** 清单类（SPDX、CycloneDX、AIBOM）回答「系统里有哪些组件、彼此什么关系」；数据集自描述类（Croissant、Data Package、RO-Crate）回答「这个数据集内部长什么样、怎么被 ML 框架加载」；证明类（SLSA、in-toto、OMS）回答「谁在什么环境下对哪些字节做了什么声明」。**AI-BOM 属于第一层，而且它的上一层能力（证明）在它自己里面是没有的。**

**第二，在「数据集描述」这一个动作上，确有重叠。** SPDX 的 `DatasetPackage`、CycloneDX 的 `componentData`、ML Croissant 都能描述「一个数据集是什么」。分歧在三处：**粒度**上只有 Croissant 到了记录与字段级；**血缘**上只有 Croissant（1.1）与 RO-Crate 用 PROV-O 表达派生关系；**目的**上前两者为合规审计与漏洞管理，Croissant 为可编程加载与发现。

**第三，模型卡与数据卡不是清单的竞争对手，而是同一份事实的两种表达。** 模型卡面向人、需要作者做判断；AI-BOM 面向机器、可自动校验。规范原话把这件事讲得比我们更清楚：ML Croissant 明确把 Data Cards 列为它要机器化承载的既有实践。现实是两者各自演化、字段没有对齐，团队常常二选一或者两份都手写。

### 7.3 AI-BOM 的元数据从哪来：生成工具链，和一处必须说清的空洞

先说清楚一件事：**模型卡不是独立系统，它就是模型仓库里的 `README.md`**，顶部一段 YAML front matter 承载机读元数据（任务标签、库名、语言、许可证、`datasets`、`base_model`、评估结果等）。数据卡沿用同一机制。所以「模型卡」这个概念在工程上落地的位置非常朴素——**它就是制品旁边的一个文件**。

AI-BOM 的生成工具链，眼下主流的开源实现有两个：

| 工具 | 输入 | 输出 | 关键能力与限制 |
| --- | --- | --- | --- |
| OWASP GenAI AIBOM Generator | 公开模型仓的**单个模型 ID** | CycloneDX 1.6 JSON | 基于通用 CycloneDX 库构建与校验，处理 SPDX 许可证标识；给出完整性评分与改进建议；有命令行与 Web 两种入口，已进入 CycloneDX 工具中心 |
| 通用清单生成器的 AI 子命令 | 模型仓的包标识 / 仓库地址 / 模型文件 / 量化格式 | CycloneDX JSON | 模型仓 → `machine-learning-model` 类型，数据集仓 → `data` 类型；模型卡里写的 `datasets` 会被复用成数据组件并建立依赖边；基座模型字段归一化成血统关系；**从序列化格式的头部摘要提取信息**；遇到基于 pickle 的权重会打上「不安全反序列化」标记 |

第二个工具的映射规则很能说明问题——**它是从模型卡里长出清单的**：模型卡写了哪些数据集，工具就把那些数据集变成清单里的数据组件；模型卡写了基于哪个基座，工具就把它变成血统关系。**这意味着 AI-BOM 的自动化程度，取决于模型卡填得多完整。** 模型卡没写的东西，清单里就没有——自动化只是把手写的内容结构化，没有凭空产生事实。

而这里有一处**必须说清楚的空洞**：通用 CycloneDX 官方 Python 实现里，模型卡对象的「数据集」字段**尚未实现**——构造时传入非空的数据集会抛 `NotImplementedError`，反序列化读到的会被忽略，再序列化时丢失。

**也就是说，「这个模型用了哪些数据集」这条最核心的关系，在官方 Python 实现上目前还落不了地。** 要填这条关系，现阶段可用的是 SPDX 侧的 `trainedOn` 关系；OWASP 那份字段映射规范也是把「训练数据集」映射到 `modelCard.datasets` 与 `trainedOn`、「测试数据集」映射到 `modelCard.datasets`（formulation）与 `testedOn`。

消费侧同样有缺口：现有的软件成分管理平台对 CycloneDX 的机器学习模型组件类型**如何处理，官方文档没有说明**，其组件类型清单里也不含这一类。

**把这几条串起来，AI-BOM 今天的真实状态是：格式有了、生成器有了、字段映射表有了，但最关键的那条关系在官方实现上还填不进去，消费端的支持也没落地。** 这不是「AI-BOM 没用」，而是「**AI-BOM 处在格式可用、链路未通的阶段**」。

### 7.4 一条容易被忽略的差异：模型仓与数据集仓不是一回事

| | 模型仓 | 数据集仓 |
| --- | --- | --- |
| 基本单元 | 一个制品（文件集合），一次发布即冻结 | 一个集合在某一时点的状态 |
| 身份 | 制品摘要 + 版本号 / 提交 | 快照标识 / 版本 / 表标识 |
| 核心能力 | 制品不可变、版本别名、**运行时契约** | schema 演进与强制、原子提交与快照、增量读取、时间旅行与回滚 |
| 变更语义 | 改一个字节就是新版本，旧版本不可变 | 同一张逻辑表在时间上有多个合法状态，用快照固定 |
| 生命周期 | 发布 → 审批 → 晋升 → 下线 | 提交 → 快照 → 合并 / 回滚 → 过期 |

**一句话：模型仓用摘要固定「一份东西」，数据集仓用快照固定「一个时点」。** 前者关心「我拿到的是不是同一份」，后者关心「我读到的是不是同一批」。两者不能互相替代，也不能共用一套版本号语义。

而**训练数据恰好落在两者之间**：它既要像数据集那样有版本与血缘，又要像制品那样有摘要以便被管线消费。**而两边都没有原生的「训练数据登记」概念**——这就是 AI-BOM 想填的空位，也是它难产的原因。

## 八、监管给的时间表

监管不是这条产线的推动者，但它给「可追溯」定了时间表。

**欧盟《人工智能法案》（Regulation (EU) 2024/1689）** 的关键在于把**技术文档变成了法定义务**。Article 11 要求高风险 AI 系统建立技术文档，附件 IV 规定其内容——其中就包含训练、验证和测试所用数据的说明。也就是说，**「这个模型用哪些数据训的」从工程偏好变成了必须回答的问题**。

| 时间 | 适用范围 |
| --- | --- |
| 2024-08-01 | 法案生效 |
| 2025-02-02 | 第一章、第二章适用（禁止性做法、AI 素养义务） |
| 2025-08-02 | 治理规则与通用人工智能模型义务适用 |
| 2026-08-02 | 法案总体适用 |
| 2028-08-02 | 属于 Article 6(1) 与附件 I 范围的高风险系统适用 |

**美国这边是自愿性框架。** NIST 的《AI 风险管理框架 1.0》（AI RMF 1.0，2023 年 1 月发布）给的是 Govern / Map / Measure / Manage 四个功能的方法论——它教你怎么组织风险管理，但**不规定填什么字段，也不规定格式**。同期还有面向生成式 AI 的 GenAI Profile（NIST-AI-600-1）。

**ISO/IEC 42001** 管的是**组织级过程能力**（AI 管理体系），不是单制品的漏洞处置。

把这三件事放在一起，得到的判断和上一版不同：**监管要求的是「说得出来」，而业界的现实是「说得出来但证明不了」。** 中间缺的正是「来源证明」那一层——这层目前只有权重侧有了规范（OMS），数据集侧还在进行中。

## 九、落地：按能力层给建议

如果要开始做，别从「先产一份 AI-BOM」开始。**按层建，每层的目标、工具和验收标准都不一样。**

### 9.1 先建制品身份（L1 + L5）

给每个模型和每个数据集一个**内容寻址**的身份：权重用哈希，数据集目录用清单文件（BagIt 那一层就够，它明确说自己管的是抗损坏不是防攻击）。

然后给权重加签名——优先看 OMS，因为它解决的是「模型是一个目录」这个真问题；只用 cosign 签单个 blob 的话，分片模型和 tokenizer 都不在签名覆盖范围内。

**这一层的验收标准是机器可判定的**：拉下来的东西能不能验过。

### 9.2 再建数据版本（L2）

数据集的版本必须**由内容决定**，不能靠人起名字。这是整条链的地基——后面所有关于「用了哪批数据」的问题，都靠这一层的哈希来回答。

选工具时看它能不能给你两样东西：**时间旅行**（能回到某个历史快照）和**上游血缘**（能回答「这张表的这一列是从哪来的」）。前者是数据湖表格式的强项，后者要靠专门的元数据系统。

### 9.3 然后建运行与实验血缘（L3）

训练代码版本、超参、数据集引用、产出权重，这四样必须在**同一次运行记录**里。

这里有个实践上的关键点：**记录必须在训练流程里自动产生**，不能事后补。事后补的元数据，本质上是又一份人工文档，回到「靠填写者诚实」的老问题上。

### 9.4 模型登记与放行（L4）

登记环节要能回答的不是「这个模型叫什么名字」，而是「**这个模型凭什么可以上线**」——谁批准的、基于哪次运行、通过了哪些评估。

**要区分「登记」和「放行」**。登记是编目，放行是准入判定。把两件事混在一起，就会在需要追溯时找不到真正该找的那条记录。

### 9.5 漏洞管理（L6）

按前面第 6 节的结论，AI 产线的漏洞管理应该**拆成两套**：

- **依赖侧**（加载器、推理框架、插件、周边库）走成熟的 CVE / OSV / VEX 流程，别自己造轮子；
- **制品侧**（这个模型本身可不可信）走的是**准入**流程而不是**漏洞**流程——手段是来源证明 + 基座可信度评估 + 必要时的行为评估。

把这两件事塞进同一个「漏洞列表」里，是常见的一个错误。

### 9.6 关于「做不到的部分」

有几件事现在确实做不到，明说比含糊过去好：

- **基座模型的训练信息不知道** → 就写「未知」。AI-BOM 这类格式里有一堆「未知」不是缺陷；相反，一份把所有字段都填满的 AI-BOM 值得怀疑。
- **数据集没有版本管理** → 先造版本号，但这只是权宜之计，不是答案。
- **想证明「这份数据没被投毒」** → 目前没有通用技术手段。可行的替代是：缩小信任范围（只用自建或已审核的数据集）+ 加证明（权重签名 + 准入），并把「数据来源」作为准入条件而不是清单字段来管理。
- **想让清单字段自动填满** → 别做。**一份字段齐全但内容不实的清单，比一份诚实的清单危险得多**——它会让审计和准入策略都建立在错误的前提上。

## 小结

把这条线完整走一遍，会发现一件一开始不明显的事：**AI 产线的工程难点不在「记不记得住」，而在「能不能证明」。**

六个能力层——制品存储、数据版本与血缘、流水线与实验、模型登记、来源证明、风险与漏洞管理——每一层都有成熟工具。它们唯一的共同键是内容哈希，而**哈希只能回答「变没变」，回答不了「谁换的」和「是不是按声明的方式产生的」**。

比这更硬的一道墙是**命名空间互不相通**：模型仓用「仓库 + 提交」，注册表用「模型名 + 版本」，数据表格式用「表 + 快照」，制品库用「名字 + 摘要」。**五套标识符之间没有映射关系**，所以「模型用了哪批数据」这条关系，在今天只能靠人工填写或者跨系统拼接。

这一层就是为什么证明类机制（in-toto、SLSA、OMS）存在，也为什么它们的形态是 attestation 而不是清单：**清单描述存在物，attestation 描述行为。** 而训练恰恰是行为，不是存在物——所以「训练血缘」永远比「依赖血缘」难。

现状是清楚的：**权重侧已经有了规范**（OMS 是唯一一份面向模型与数据集的规范化签名格式，且它解决的正是「模型是一整个目录」这个真问题）；**数据集侧有血缘表达但还没有签名**（ML Croissant 1.1 用 PROV-O 表达，签名是 OpenSSF 明说的下一步）；**训练过程这一段，SLSA 的规范里根本没有对应的 track**。

而在安全侧，最需要警惕的也不是数据投毒——**是藏在基座权重里、能扛过安全训练、并且会因为对抗训练而变得更隐蔽的后门**。这意味着「跑一遍安全对齐流程」「人工审一遍训练集」「扫一遍文件格式」这三件事，**没有一件能证明模型是干净的**。

最后回到清单。**AI-BOM 在整个格局里是「记录层」的一员，它和模型卡、数据卡、BagIt、Data Package、RO-Crate、ML Croissant 处在不同的格子里，各自回答不同的问题。** 它的价值在于把「模型和数据集」纳入可审计的清单体系；它的局限在于**清单是证据的目录，不是证据**——它能告诉你「这个模型是用哪些数据训的」，但挡不住「数据被投毒」，也不会告诉你「这个权重是谁签的、签的时候是什么状态」。

而它今天的成熟度也要说清楚：**格式有了、生成器有了、字段映射表有了，但最关键的那条关系（训练数据集）在官方实现上还填不进去，消费端的支持也还没落地。**

**这三件事必须分开算。**

## 本文引用的来源

| 结论 | 出处 |
| --- | --- |
| 确定性开关的官方界定：确定性不等于可复现、有性能代价、无确定性实现的算子直接抛错 | [PyTorch · torch.use_deterministic_algorithms](https://docs.pytorch.org/docs/stable/generated/torch.use_deterministic_algorithms.html) |
| DVC 的 stage DAG 与 `dvc.lock` 内容（依赖摘要、参数键值、输出摘要与大小）、哈希算法按存储类型区分、代码与 `dvc.yaml` 由 Git 版本化 | [DVC · dvc.yaml files](https://doc.dvc.org/user-guide/project-structure/dvcyaml-files) ｜ [.dvc 文件](https://doc.dvc.org/user-guide/project-structure/dvc-files) |
| lakeFS 的 commit 即全部内容的摘要、物理路径由对象内部 ID 派生、commit 元数据的构成 | [lakeFS · Internals](https://docs.lakefs.io/concepts/internals/) |
| Delta Lake 的事务日志、时间旅行语法与「把跨次调用的数据固定下来」的官方动机、`DESCRIBE HISTORY` 的输出列 | [Delta Lake · Batch](https://docs.delta.io/latest/delta-batch.html) ｜ [Delta Lake · Delta Utility](https://docs.delta.io/latest/delta-utility/) |
| Iceberg 的快照父子链（`parent_id`）、快照摘要内容、分支与标签的保留策略、快照过期过程 | [Iceberg · Spark Queries](https://iceberg.apache.org/docs/latest/spark-queries/) ｜ [Branching](https://iceberg.apache.org/docs/latest/branching/) |
| 机器学习元数据四类实体与三类边、产物类型内置数据集与模型、事件可下探到具体字段；该系统不自动记任何内容哈希 | [ML Metadata 仓库的元数据存储协议定义](https://github.com/google/ml-metadata/blob/master/ml_metadata/proto/metadata_store.proto) ｜ [项目仓库](https://github.com/google/ml-metadata) |
| 血缘事件模型、作业可为模型、facet 机制与自定义 facet 命名规范、列级血缘 facet 的结构 | [OpenLineage · Object Model](https://openlineage.io/docs/spec/object-model) ｜ [Facets](https://openlineage.io/docs/spec/facets/) ｜ [Column Lineage Facet](https://openlineage.io/docs/spec/facets/dataset-facets/column_lineage_facet/) |
| 列级血缘的三种添加方式与 SQL 自动推断、默认只取一跳、转换文本不产生列级血缘 | [DataHub · Lineage](https://docs.datahub.com/docs/api/tutorials/lineage) |
| 一次运行记录什么、系统标签含代码提交与分支、模型注册表的血缘能力与「数据集不是一等实体」的边界 | [MLflow · Tracking](https://mlflow.org/docs/latest/ml/tracking/) ｜ [System Tags](https://mlflow.org/docs/latest/ml/tracking/tracking-api/) ｜ [Model Registry](https://mlflow.org/docs/latest/ml/model-registry/) |
| 模型元数据文件的字段清单（不含权重校验和）、数据集摘要按类型不同的计算方式 | [MLflow · Model](https://mlflow.org/docs/latest/ml/model/) ｜ [MLflow · Dataset](https://mlflow.org/docs/latest/ml/dataset/) |
| 流水线中间表示的段落构成、pipeline context 关联产物与执行、组件输入输出按路径传递 | [Kubeflow Pipelines · IR YAML](https://kubeflow.org/docs/components/pipelines/concepts/ir-yaml/) ｜ [Pipeline 概念](https://kubeflow.org/docs/components/pipelines/concepts/pipeline) |
| 产物仓库与硬连线 / 仅键产物的区分 | [Argo Workflows · Artifact Repository](https://argo-workflows.readthedocs.io/en/latest/artifact-repository-ref/) |
| 模型仓即 Git 仓库、指针文件带内容摘要、版本取提交哈希；模型配置文件与权重是分开的两个东西；权重文件本身没有发布者签名与来源证明机制 | [Hugging Face · Storage Backends](https://huggingface.co/docs/hub/en/storage-backends) ｜ [Transformers 概览](https://huggingface.co/docs/transformers/index) |
| 模型卡即仓库 README 的 YAML front matter 及其字段；授权状态也写在模型卡元数据里 | [Hugging Face · Model Cards](https://huggingface.co/docs/hub/model-cards) ｜ [Gated Models](https://huggingface.co/docs/hub/en/models-gated) |
| 推理侧模型仓库的目录契约、版本策略与框架默认文件名 | [Triton Inference Server · Model Repository](https://docs.nvidia.com/deeplearning/triton-inference-server/user-guide/docs/user_guide/model_repository.html) |
| 服务编排只负责拉取与部署、不持有模型元数据权威 | [KServe · Model Storage](https://kserve.github.io/website/docs/model-serving/storage/overview) |
| 私有制品库按 OCI artifact 组织、以摘要标识、可挂签名与 SBOM 作为附件 | [Harbor · Repositories](https://goharbor.io/docs/2.16.0/working-with-projects/working-with-images/repositories) |
| attestation 三层结构、Statement 字段结构、subject 只按摘要匹配不区分内容类型、官方谓词清单里没有 AI/ML 类型 | [in-toto Attestation Framework](https://github.com/in-toto/attestation)（规范 v1.2.0） |
| SLSA v1.2 的 Build 与 Source 两个 track、L0~L3 各级要求、build provenance 字段结构、artifact 可为任意 blob 但规范只定义构建与源码两类来源证明 | [SLSA v1.2 规范](https://slsa.dev/spec/v1.2/) ｜ [Build provenance](https://slsa.dev/spec/v1.2/build-provenance) |
| cosign 可对标准文件与 blob 做签名、keyless 与透明日志机制 | [Sigstore cosign · signing with blobs](https://docs.sigstore.dev/cosign/signing/signing_with_blobs/) |
| OMS 是薄层，组合 DSSE + in-toto Statement v1 + Sigstore Bundle；谓词类型固定为 `https://model_signing/signature/v1.0`；模型文件的枚举/哈希/排序规范化规则与 root digest 作为 subject；数据集签名与训练元数据是后续计划 | [OpenSSF Model Signing 规范 v1.0](https://github.com/ossf/model-signing-spec/blob/main/spec/v1.0.md) ｜ [OpenSSF 发布稿（2025-04-04）](https://openssf.org/blog/2025/04/04/launch-of-model-signing-v1-0) |
| BagIt 的打包结构、必选与可选元素、以及「不设计为抵御主动攻击」的官方限定 | [RFC 8493 · The BagIt File Packaging Format](https://www.rfc-editor.org/rfc/rfc8493) |
| TEE 远程证明的产品形态、信任假设与 SDK | [机密计算官方文档](https://docs.nvidia.com/confidential-computing/) ｜ [远程证明官方文档](https://docs.nvidia.com/attestation/) |
| 零知识可验证训练的三类划分、电路表达力与证明成本的公开难点 | [A Survey of Zero-Knowledge Proof Based Verifiable Machine Learning](https://arxiv.org/abs/2502.18535) |
| 可验证训练的规模证据（五万样本 DP 线性回归训练，证明生成与验证耗时）与其仅覆盖多项式训练器的边界 | [Computational Attestations of Polynomial Integrity Towards Verifiable Machine-Learning](https://arxiv.org/abs/2506.11458) |
| 干净标签投毒不需要控制标注函数、迁移学习下单样本即可生效 | [Poison Frogs! Targeted Clean-Label Poisoning Attacks on Neural Networks](https://arxiv.org/abs/1804.00792) |
| 认证型防御对干净标签投毒的效果与效用损失、对自适应攻击的通用性边界 | [Diffusion Denoising as a Certified Defense against Clean-label Poisoning](https://arxiv.org/abs/2403.11981) |
| 构造出人工审核看不出的标签一致后门 | [Label-Consistent Backdoor Attacks](https://arxiv.org/abs/1912.02771) |
| 后门跨任务重训仍存续 | [BadNets: Identifying Vulnerabilities in the Machine Learning Model Supply Chain](https://arxiv.org/abs/1708.06733) |
| 下载不可信预训练权重再微调本身构成攻击路径，且在攻击者了解有限时仍成立 | [Weight Poisoning Attacks on Pre-trained Models](https://arxiv.org/abs/2004.06660) |
| 触发器藏在预训练权重里时，下游数据清洗无效 | [Hidden Trigger Backdoor Attacks](https://arxiv.org/abs/1910.00033) |
| 后门不被 SFT / RL / 对抗训练移除，对抗训练反而加剧隐蔽性 | [Sleeper Agents: Training Deceptive LLMs that Persist Through Safety Training](https://arxiv.org/abs/2401.05566) |
| 联邦学习中的 model-replacement 投毒及其规避异常检测的方式 | [How To Backdoor Federated Learning](https://arxiv.org/abs/1807.00459) |
| 仅靠查询接口即可蒸馏出功能等价模型，输出裁剪与限流只提高成本 | [Knockoff Nets: Stealing Functionality of Black-Box Models](https://arxiv.org/abs/1812.02766) |
| 成员推断的成因是过度记忆，以及正则化等手段只是概率性缓解 | [Membership Inference Attacks against Machine Learning Models](https://arxiv.org/abs/1610.05820) |
| 模型水印的通用框架与抵抗压缩、微调的能力边界 | [DeepSigns: A Generic Watermarking Framework for IP Protection of Deep Learning Models](https://arxiv.org/abs/1804.00750) |
| 大模型水印的做法与其在强改写下仍可检出的长度边界 | [A Watermark for Large Language Models](https://arxiv.org/abs/2301.10226) ｜ [On the Reliability of Watermarks for Large Language Models](https://arxiv.org/abs/2306.04634) |
| 模型卡与数据卡的提出、面向人的问卷式结构，以及它们不产生密码学保证 | [Model Cards for Model Reporting](https://arxiv.org/abs/1810.03993) ｜ [Datasheets for Datasets](https://arxiv.org/abs/1803.09010) |
| safetensors 的设计目标（只存张量、不执行代码）；它不是完整性机制 | [safetensors 仓库](https://github.com/huggingface/safetensors) |
| pickle 静态分析的能力与「符号执行但不真实执行」的边界 | [fickling](https://github.com/trailofbits/fickling) |
| 大模型安全探测框架的定位 | [garak 仓库](https://github.com/NVIDIA/garak) ｜ [garak 论文](https://arxiv.org/abs/2406.11036) |
| 从模型仓抽取元数据生成 CycloneDX 1.6 格式 AI BOM 的开源工具 | [OWASP GenAI AIBOM Generator](https://github.com/GenAI-Security-Project/aibom-generator) ｜ [k8s-aibom](https://github.com/GoogleCloudPlatform/k8s-aibom) |
| 通用清单生成器的 AI 子命令：模型仓到机器学习模型组件类型的映射、从模型卡复用数据集与基座关系、序列化格式头摘要提取、不安全反序列化标记 | [cdxgen 仓库的 AI BOM 文档](https://github.com/CycloneDX/cdxgen/blob/master/docs/AI_BOM.md) |
| AI BOM 的字段级映射：语言无关字段表、典型来源、到 CycloneDX 与 SPDX 的映射与部分支持标注、训练与测试数据集的关系映射 | [OWASP AIBOM Field Mapping](https://github.com/GenAI-Security-Project/aibom-generator/blob/main/docs/aibom-field-mapping/README.md) |
| 通用 CycloneDX Python 实现中模型卡的数据集字段尚未实现（传入非空抛错、反序列化丢失） | [cyclonedx-python-library · Model Card](https://cyclonedx-python-library.readthedocs.io/en/v11.13.0/autoapi/cyclonedx/model/model_card/index.html) ｜ [对应 issue](https://github.com/CycloneDX/cyclonedx-python-lib/issues/913) |
| 模型签名的参考实现 | [sigstore/model-transparency](https://github.com/sigstore/model-transparency) |
| SPDX 3.0.1 的 AI 与 Dataset profile、AI 属性以自由文本为主、训练与测试数据的关系谓词 | [SPDX 3.0.1 规范](https://spdx.github.io/spdx-spec/v3.0.1/model/AI/AI/) ｜ [SPDX AI 与 Dataset profile](https://spdxai.github.io/profiles) |
| CycloneDX 的 `machine-learning-model` 组件类型、`modelCard` 与 `componentData` 结构、ML-BOM 的能力定位 | [CycloneDX 1.6 schema](https://github.com/CycloneDX/specification/blob/master/schema/bom-1.6.schema.json) ｜ [ML-BOM 能力页](https://cyclonedx.org/capabilities/mlbom) |
| ML Croissant 的版本、字段（`recordSet` / `field` / `split`）、schema.org 词汇扩展，以及 1.1 起基于 PROV-O 的血缘表达 | [mlcommons/croissant 规范](https://github.com/mlcommons/croissant) |
| Data Package 的 `datapackage.json` 字段结构与「licenses 不具法律约束力」的说明 | [Frictionless Data Package 规范](https://specs.frictionlessdata.io/data-package/) |
| RO-Crate 1.3 的版本、状态与基于 PROV-O 的来源建模 | [RO-Crate 1.3 规范](https://www.researchobject.org/ro-crate/specification/1.3/) |
| 通用来源模型的实体/活动/代理三要素与六组件结构 | [W3C PROV-DM](https://www.w3.org/TR/prov-dm/) |
| OWASP AIBOM 项目的定位（清单 + 来源、权利、完整性、评估证据）与规范尚未发布的状态 | [OWASP GenAI · AIBOM](https://genai.owasp.org/owasp-aibom/) ｜ [项目仓库](https://github.com/OWASP/www-project-aibom) |
| 传统漏洞登记落在加载器与库上：PyTorch `torch.load` 反序列化 RCE 的编号、CWE、评分与修复版本 | [CVE-2025-32434](https://cveawg.mitre.org/api/cve/CVE-2025-32434) |
| CWE-1426 的创建者与工作组、条目自带的研究空白说明、漏洞映射被标为不建议使用 | [CWE-1426](https://cwe.mitre.org/data/definitions/1426.html) |
| MITRE ATLAS 的官方口径（战术、技术、缓解措施与案例研究的数量） | [MITRE ATLAS](https://atlas.mitre.org/) |
| OWASP Machine Learning Security Top 10 的十条内容与其「当前版本为草案」的官方说明 | [项目页](https://owasp.org/www-project-machine-learning-security-top-10/) |
| OWASP 大模型应用风险清单 2025 的十项，其中供应链与数据/模型投毒的定位 | [Top 10 for LLM Applications](https://owasp.org/www-project-top-10-for-large-language-model-applications/) ｜ [LLM03 供应链](https://genai.owasp.org/llmrisk/llm032025-supply-chain/) ｜ [LLM04 数据与模型投毒](https://genai.owasp.org/llmrisk/llm042025-data-and-model-poisoning/) |
| AI 风险管理的四功能方法论、GenAI Profile 的编号与发布日期 | [NIST AI RMF 1.0](https://www.nist.gov/itl/ai-risk-management-framework) ｜ [NIST-AI-600-1](https://doi.org/10.6028/NIST.AI.100-1) |
| AI 管理体系的定位（组织级过程能力） | [ISO/IEC 42001](https://www.iso.org/standard/42001) |
| 欧盟《人工智能法案》的编号、Article 11 技术文档义务，以及生效与分阶段适用的日期 | [Regulation (EU) 2024/1689（EUR-Lex）](https://eur-lex.europa.eu/eli/reg/2024/1689/oj)、[Article 113 原文（AI Act Service Desk）](https://ai-act-service-desk.ec.europa.eu/en/ai-act/article-113)、[欧盟委员会监管框架说明](https://digital-strategy.ec.europa.eu/en/policies/regulatory-framework-ai) |

---
layout: article
title: 大象流与老鼠流：Web 服务视角下的 HTTP 请求分类
date: 2026-12-25 17:30:00 +0800
tags: [流量分析, Grafana, Web 服务]
categories: [网络流量分析]
aside:
  toc: true
mathjax: true
mermaid: true
show_edit_on_github: true
---

> **摘要**：同一个 Web 服务上，一次 `GET /orders/{id}` 和一次「导出全月报表」不是同一种流量。前者响应小、耗时短、请求数极大，后者响应大、耗时长、请求数极小——这正是网络领域里「老鼠流」与「大象流」这对术语在 Web 场景下的落法。本文只做 Web 服务这一个场景：先把「流」落到一次 HTTP 请求上，再讲两类请求各自的特征与对比、它们各自会把 Web 服务拖垮在哪（危害只瞄准 Web 服务），最后把识别与定位落成 **Grafana 看板**上的具体面板、PromQL 与告警规则。

<!--more-->

## 一、先把「流」落到一次 HTTP 请求上

「大象流 / 老鼠流」是网络领域对**大小流**的一对俗称，英文标准写法是 *elephant flow* 与 *mice flow*。华为在交换机文档里叫「大小流区分调度」，把「小流」称作老鼠流、「大流」称作大象流；思科在 ACI 文档里用同一组比喻区分「长生命周期、带宽密集」与「短生命周期、时延敏感」两类流。

那套术语本来是给**网络设备**用的：判据是报文个数、报文速率、流量时长。到了 Web 服务这一层，判据要换掉——**在 Web 服务里，一条流就是一次请求**。一次请求带走的响应体有多大、耗了多久、占着多少连接，才是 Web 服务真正关心的量。

有三个前提必须先钉住，否则后面的看板全会算错：

1. **按请求统计，不按连接统计**。HTTP/1.1 的 keep-alive 让一条 TCP 连接承载多次请求，HTTP/2 的多路复用让连接数彻底不再等于请求数——一条连接上可以同时跑几十个请求。用连接数当流量口径，得到的结论必然是错的。
2. **看的是响应侧，不是请求侧**。客户端发出去的请求体多半都很小（一个 GET 只有几行），真正占带宽、占时间的是服务端**吐出来的字节**。判据要落在响应字节数与请求耗时上。
3. **按路由（route）分组，而不是按服务分组**。同一个服务里既有几毫秒的健康检查，也有几十兆的报表导出；混在一个服务维度上看，永远是一团糊。

于是本文给出的口径是：

- **老鼠流请求**：响应小（KB 量级）、耗时短（几十到几百毫秒）、请求数极大——典型的 REST 查询、增删改、配置读取、静态资源；
- **大象流请求**：响应大（MB 量级及以上）或耗时很长（秒级及以上）、请求数极小——报表导出、文件下载、批量接口、聚合查询、大 JSON 返回；
- **灰区**：慢速的大响应、周期性的心跳大包——任何固定阈值都会让它们在某一侧跳。

## 二、Web 场景下的特征

### 2.1 老鼠流请求

- **响应体小**：几 KB 到几十 KB，通常能塞进一两个 TCP 段；
- **耗时短**：绝大多数在 100 毫秒以内，尾延迟也压得住；
- **请求数巨大**：占全部请求数的绝大多数，单条路由的 QPS 很高；
- **字节占比小**：把响应加起来，这类请求占全站出网字节的比例很低；
- **对时延极敏感、对丢包极敏感**：慢 50 毫秒用户就点第二下，断一次重传就直接变成超时；
- **典型路由**：`GET /api/orders/{id}`、`POST /api/cart/items`、`GET /api/config`、`/healthz`。

### 2.2 大象流请求

- **响应体大**：几 MB 到几百 MB，单个响应就能吃掉一个连接的全部带宽窗口；
- **耗时长**：秒级起步，还经常是「后端算半天、前端一直等」；
- **请求数小**：可能几分钟才一次，但每一次都要占住一整条连接、一个 worker；
- **字节占比大**：全站出网带宽的绝大部分由它们贡献；
- **对丢包宽容、对时延不敏感**：慢一点通常不影响正确性，用户也等得住；
- **典型路由**：`GET /api/report/monthly`（导出）、`GET /files/{id}`（下载）、`POST /api/batch/import`（批量）、搜索/聚合类的大结果集查询。

### 2.3 最关键的一个指标

**请求数占比与字节占比的背离**。把同一个时间窗内的请求按「条数」和「响应字节数」分别统计：

- 条数占比 ≫ 字节占比 ⇒ 这个窗口是**老鼠流主导**；
- 字节占比 ≫ 条数占比 ⇒ 这个窗口是**大象流主导**；
- 两者接近 ⇒ 混流，此时要靠逐路由拆分才能看清。

这三个读数对应到 Web 服务上，是三句不同的话：**「服务被请求数压住了」「服务被字节量压住了」「服务被两者一起压住了」**——处置动作完全不同（见第四节）。

## 三、对比

| 维度 | 大象流请求 | 老鼠流请求 |
| --- | --- | --- |
| 响应体大小 | MB 量级及以上 | KB 量级 |
| 请求耗时 | 秒级 | 毫秒级 |
| 请求数占比 | 极小 | 绝大多数 |
| 响应字节占比 | 绝大部分 | 很小 |
| 占用的服务资源 | 一条连接 + 一个 worker + 一段带宽，持续占用 | 一次短暂的服务端计算 |
| 首要健康指标 | 字节速率、连接占用时长 | QPS、P99 时延 |
| 对丢包的容忍度 | 宽容 | 极低 |
| 对时延的容忍度 | 宽容 | 极低 |
| 典型故障表现 | 带宽贴着顶，但 QPS 反而在往下掉 | 带宽曲线平，时延曲线尖，错误率抬头 |
| 该动什么 | 单流限速、单独排队、响应体大小上限、异步化 | 扩 worker / 连接池、限流、缓存、索引 |

**一个容易踩的坑**：分类依据是「响应大小 + 耗时」，**不是业务重要性**。把「小响应」当成「不重要的请求」去降级，会误伤那些短小却关键的下单接口。识别大小流是为调度和限流服务的，不是为丢弃服务的。

## 四、危害：全部瞄准 Web 服务

### 4.1 大象流请求怎么把 Web 服务拖垮

- **占住连接与 worker**：Nginx 的 worker 数量有限（`worker_processes`），一个正在吐 50MB 的下载请求，会一直占着这个 worker 和这条连接，直到传完或超时。十个并发导出就能吃掉一个小集群的全部 worker。
- **带宽被吃光，正常的 API 被挤掉**：出口带宽是共享的。大象流把带宽占满之后，浏览器还在正常发起的 API 请求拿不到带宽——表现是**带宽曲线贴着顶，而 QPS 反而在往下掉**，因为新请求的响应发不出去，用户看到的是超时。
- **代理缓冲占内存或落盘**：`proxy_buffering` 把上游响应缓存在内存里，超出就落临时磁盘。一个大响应可能把一个 worker 的内存缓冲吃满，多个并发就是 OOM 的引信。
- **把后端数据库一起拖慢**：报表导出往往是一条重查询。它占住数据库连接，还可能触发全表扫描，把同库上的普通 API 查询一起拖慢——**故障从「一个接口」扩散成「整个服务」**。
- **超时配置放大伤害**：`proxy_read_timeout` 默认值对导出类接口往往偏短，于是大象流请求超时后被重试，**一次导出变成 N 次导出**，带宽被进一步榨干。

### 4.2 老鼠流请求怎么把 Web 服务拖垮

- **并发数压垮资源池**：应用侧线程池、事件循环、数据库连接池、Redis 连接池，都是有限的。请求数一多，最先见底的就是它们——**带宽几乎没涨，错误率却先涨**。
- **排队时延变成超时**：资源见底后请求排在队列里，队列排满就出现 504。这时看总 QPS 可能还不算高，但**P99 已经爆了**。
- **缓存穿透打到数据库**：高 QPS 打到未命中的 key 上，缓存挡不住，数据库直接被打穿——同样是「带宽平、QPS 高、DB 慢」。
- **连接表膨胀**：keep-alive 与 HTTP/2 让连接数增长慢于请求数，但每个连接仍占内存；大量短命请求打满连接池后，新连接建立失败。

### 4.3 两类混在一起时的额外麻烦

- **队头阻塞**：HTTP/1.1 在一条连接上是严格按序处理请求的——同一个客户端（尤其是浏览器复用连接、或者网关做连接池复用）如果先发了一个导出请求，后面的小请求只能排队等着，哪怕它只要 5 毫秒。
- **共享同一个资源池**：两类请求抢的是同一批 worker 和连接。**大象流按「时长」占资源，老鼠流按「次数」占资源**，用 QPS 做容量规划的人，会被大象流的平均响应大小骗过去。
- **共享同一份配额**：网关限流、WAF 规则、熔断阈值通常是按 QPS 设的，而大象流消耗的是**字节**和**连接时长**。按 QPS 设的阈值挡不住大象流，按字节设的阈值又会把老鼠流误伤。

### 4.4 和攻击的关系（仍然是 Web 服务）

资源耗尽型攻击在 Web 服务上同样只有两种形状：

| 攻击形态 | 在 Web 服务上的样子 | 真正被耗尽的资源 | 只看一个指标的后果 |
| --- | --- | --- | --- |
| 带宽型 | 大量大响应 / 大包请求把出口打满 | 带宽、链路 | 能看见 |
| 连接耗尽型 | 大量建连不完成、半连接堆积 | 连接表、半连接队列 | **带宽可能完全正常** |
| 应用层慢速耗尽 | 海量小请求、连接一直不结束 | worker、线程池、连接池 | **带宽正常、QPS 甚至不高** |

慢速耗尽这一类在 Web 服务上最像「老鼠流」：**连接数不多、带宽不高，但每个连接一直不结束**。于是有两条必须记住的判断规则：

1. **限速和请求数阈值对它基本无效**——每个客户端只发几个请求，任何 QPS 阈值都拦不住；
2. **未完成的请求通常不会写进访问日志**——慢速攻击期间访问日志会异常安静，**日志安静不等于没有流量**。

## 五、识别与定位：结合 Grafana 看板

这一节只讲一件事：**怎么在 Grafana 上把这两类请求认出来，并定位到具体是哪条路由、哪个客户端**。

### 5.1 需要哪几个量

| 量 | 用途 | 从哪来 |
| --- | --- | --- |
| 请求数速率 | 算请求数占比 | 应用侧 counter / nginx exporter |
| 响应字节数 | 算字节占比 | nginx 日志 `$bytes_sent` 或应用侧 histogram |
| 请求耗时 | 判长短 | nginx `$request_time` 或应用侧 histogram |
| in-flight 请求数 | 看排队与饱和 | 应用侧 gauge（`http_requests_in_flight`） |
| 活跃连接数 | 看连接占用 | nginx `stub_status` 的 Active/Waiting/Reading/Writing |
| 状态码分布 | 分诊 5xx / 504 / 499 | 日志或 metrics label |

### 5.2 数据从哪来

**nginx 侧**：官方 exporter（`nginx-prometheus-exporter`）抓 `stub_status` 页面导出连接类指标，并且**自带一份官方 Grafana 面板**可以直接用。请求级的尺寸与耗时，官方博客给的 APM 用法是把一组时间变量写进 `log_format`：

```nginx
log_format apm 'rt=$request_time urt=$upstream_response_time '
              'uct=$upstream_connect_time uht=$upstream_header_time '
              'req_len=$request_length sent=$bytes_sent '
              'status=$status uri="$request"';
```

`$request_time` 是「从读到客户端第一个字节到发出响应体最后一个字节」的总耗时；`$upstream_response_time` 只算后端那一段。**两者差距大 ⇒ 时间花在上游或客户端，不在应用代码**——这是定位时第一个要看的比值。

**应用侧**：暴露一个 Histogram 类型的耗时指标（如 `http_request_duration_seconds`）和一个响应字节 Histogram，Grafana 的分位数面板才有东西可算。Histogram 的桶要按自己的 SLO 设（目标 P99 是 500 毫秒，就围绕 0.5 秒布桶），桶设少了尾部没精度，桶设多了白费基数。

### 5.3 看板怎么搭：三块面板

一块看板解决三问：**谁是大象流、谁在挤占服务、有没有已经出事**。

**面板一 · 形态（谁是大象流）**

按路由列出「P95 耗时」「平均响应字节」「请求数」，按平均响应字节排序，大象流路由自然排在最上面：

```promql
# 每条路由的 P95 耗时（le 必须保留，丢掉它 histogram_quantile 直接失效）
histogram_quantile(0.95,
  sum(rate(http_request_duration_seconds_bucket[$__rate_interval])) by (le, route)
)

# 每条路由的平均响应字节
sum(rate(http_response_size_bytes_sum[$__rate_interval])) by (route)
  / sum(rate(http_response_size_bytes_count[$__rate_interval])) by (route)

# 每条路由的请求数
sum(rate(http_requests_total[$__rate_interval])) by (route)
```

> 指标名按你自己的埋点替换；上面三个名字是示意。三条 PromQL 的顺序有讲究：**先 `rate` 再 `sum`**（直接累加原始 counter 会在 Pod 重启时出现假跌落），**`by (le, ...)` 里 `le` 不能省**。

**面板二 · 饱和度（谁在挤占服务）**

活跃连接数、in-flight 请求数、worker 占用、upstream 超时率。这一块回答的是「现在的排队有多深」，而不是「流量有多大」。

**面板三 · 分诊（有没有已经出事）**

5xx 与 504 的比例、超时率、QPS 以及与上周同期的对比。**只看总 QPS 没有意义**：大象流发作时 QPS 反而下降，带宽却贴着顶——**带宽曲线贴着顶、QPS 反而在往下掉**，这个组合就是大象流在压你的服务。

### 5.4 判据怎么变成看板里的规则

分类不要靠眼睛盯着面板看，要固化成可查询、可告警的规则。先用 recording rule 把「每条路由的平均响应字节」算成一条时间序列：

```yaml
groups:
  - name: web-flow-classification
    rules:
      - record: route:web:avg_response_bytes
        expr: |
          sum(rate(http_response_size_bytes_sum[5m])) by (route)
          / sum(rate(http_response_size_bytes_count[5m])) by (route)
      - record: route:web:req_rate
        expr: sum(rate(http_requests_total[5m])) by (route)
```

然后用阈值把它分成两类，配上一条告警：

```promql
# 大象流路由：平均响应体超过 1MB
route:web:avg_response_bytes > 1048576
```

阈值必须来自你自己的基线（先采一周正常流量，看每条路由的平均响应字节分布），而不是抄别人的数。**灰区**（慢速的大响应）单独看时长的分位数，两条判据都命中的路由在看板上标成「双高」，人工看一眼再定性。

### 5.5 定位顺序：从「站点变慢」到「哪个客户端在拖」

面板给出的是「哪条路由」，日志给出的是「哪个客户端」：

1. **面板一**：平均响应字节最大的那条路由，或耗时分位数突然抬高的那条；
2. **面板二**：确认它占的是连接还是 worker——Active/Waiting 涨说明连接被占，in-flight 涨说明应用侧排队；
3. **日志聚合**：同一时间窗按 `uri` 聚合 nginx access log 的 `$request_time` 与 `$bytes_sent`，确认是持续的大流量还是偶发尖峰；
4. **Grafana 里下钻**：用面板的 route 变量把范围收到单条路由，再用 `client` / `tenant` 标签或日志里的 `$remote_addr` 聚合，定位到具体调用方；
5. **对账**：把这条路由的请求数与业务侧应有量对一下——「比正常多 3 倍」往往比任何阈值都更能定性。

### 5.6 告警怎么配（别自己制造误报）

| 要盯的 | 判据 | 为什么这样配 |
| --- | --- | --- |
| 大象流异常 | 单路由平均响应字节或请求数**相对基线**突增 | 用相对变化而不是固定阈值，否则正常的大导出天天误报 |
| 老鼠流压服务 | in-flight 请求数 / 活跃连接数超阈值 **且** 错误率抬头 | 单看连接数会和大象流混淆，加上错误率才分得清 |
| 已出事 | 5xx / 504 比例 | 这是结果指标，直接告警；用 `for` 时长至少覆盖两倍抓取间隔 |

**别把「带宽高」单独做成告警**：正常业务的高峰和大象流压站，在带宽这一个维度上长得一样。告警要带路由维度，并把「字节」和「请求数」两条线放在一起看。

### 5.7 处置动作对照表

识别出形态之后，动作是固定的：

| 形态 | 该动什么 |
| --- | --- |
| 老鼠流请求多 | 扩 worker / 线程池 / 连接池；按路由限流；补缓存；加索引 |
| 大象流请求多 | 给大导出单独排队或单独 worker 组；限并发；限响应体大小；限单请求带宽；能异步就异步 |
| 混流 | 按路由把两类请求分流到不同的上游或队列；限流规则按「字节 + 请求数」双维度设，而不是只按 QPS |

## 六、小结

在 Web 服务里，大象流与老鼠流的区别就是**一次请求的响应有多大、耗了多久**：前者按「时长与字节」占用服务资源，后者按「次数」占用服务资源。危害也各有落点——大象流让 Web 服务**带宽贴着顶而 QPS 往下掉**，老鼠流让 Web 服务**带宽平着而错误率先抬头**，混流则额外制造队头阻塞与配额错配。

识别这两类请求不是为了分类本身好看，而是为了回答三个具体问题：**该扩的是 worker 还是连接池、该限的是并发还是字节、该把哪条路由单独排出去**。落到 Grafana 上就是三块面板加两条 recording rule：**分类不是标签，是动作**。

## 本文引用的来源

| 结论 | 出处 |
| --- | --- |
| 「小流也被称为老鼠流……报文个数较少、报文速率较低」；「大流也被称为大象流……报文个数较多、报文速率较高」；五元组与「大小流区分调度」的定义 | 华为《大小流区分调度简介》（[链接](https://support.huawei.cn/enterprise/zh/doc/EDOC1100463786/d071c95)） |
| Cisco ACI 的措辞：短生命周期、时延敏感的流称 mouse flow，长生命周期、带宽密集的流称 elephant flow | Cisco ACI 设计指南（经[《网络中的 mouse flow, elephant flow 都是啥?》](https://www.cnblogs.com/JacobJacob/p/23260523)转述与整理） |
| `$request_time` 是「从客户端第一个字节到响应体最后一个字节」的总耗时；`$upstream_response_time` 只算后端响应那段；`$upstream_connect_time` / `$upstream_header_time` 的含义；`$bytes_sent` / `$request_length`；官方给出的 `log_format apm` 示例 | NGINX 官方博客《Using NGINX Logging for Application Performance Monitoring》（[链接](https://blog.nginx.org/?p=21537/)） |
| nginx exporter 抓 `stub_status` 页面导出 NGINX/NGINX Plus 指标、默认端口 9113、**自带官方 Grafana 面板** | nginx/nginx-prometheus-exporter（[链接](https://github.com/nginx/nginx-prometheus-exporter)） |
| `stub_status` 的 Active / Reading / Writing / Waiting 四类连接状态含义 | NGINX 文档（经[《How to Configure Nginx Logging and Monitoring》](https://oneuptime.com/blog/post/2026-02-20-nginx-logging-monitoring/view)转述） |
| `histogram_quantile` 的分位数写法与按路由拆分（`by (le, route)`）；热力图面板用 `sum(increase(..._bucket[$__rate_interval])) by (le)`；`$__rate_interval` | 《如何基于 Prometheus 查询在 Grafana 中创建延迟分布图表》（[链接](https://www.volcengine.com/article/3031613)） |
| 必须保留 `le`（丢掉它 `histogram_quantile` 会返回空面板）；**先 `rate` 再 `sum`**（直接累加 counter 会在 Pod 重启时出现假跌落）；`sum by (route)` 的逐路由拆分 | 《PromQL Essentials for Grafana》（[链接](https://dev.to/prashantsingh/promql-essentials-for-grafana-rate-sum-by-and-p95-latency-khg)） |
| 四黄金信号（延迟 / 流量 / 错误 / 饱和度）作为看板的组织方式；告警的 `for` 时长应覆盖两倍抓取间隔；直方图桶按 SLO 设置 | 《Real-Time Kubernetes Dashboards That Actually Matter》（[链接](https://devopskit.in/blog/grafana-golden-signals-dashboard)） |
| Grafana 变量（服务 / 路由）做面板复用而不是每服务一块看板 | Grafana 仪表盘实践（经《Grafana Dashboards》转述，[链接](https://demo.grantjs.org/docs/advanced-topics/grafana-dashboards.html)） |
| 低慢速攻击在 Web 服务上的形态；检测应看并发连接数与 worker 占用而非带宽与 QPS；限速对慢速攻击无效；**未完成的请求不会写进访问日志** | Itnetic《Low and slow DDoS attacks》（[链接](https://www.itnetic.com/learn/low-and-slow-ddos-attacks)） |
| 带宽型 / 协议状态耗尽型 / 应用层耗尽型三分法及各自指标与处置手段 | Segersian《DoS Attack Comparison》（[链接](https://kb.segersian.com/cybersecurity/dos-attack-comparison)） |

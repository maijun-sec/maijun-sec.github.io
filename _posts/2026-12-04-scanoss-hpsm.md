---
layout: article
title: "SCANOSS 的高精度片段匹配：HPSM 这条第二条指纹路线"
date: 2026-12-04 21:25:00 +0800
tags: [HPSM, 指纹算法, 片段匹配]
categories: [软件供应链安全]
aside:
  toc: true
  mathjax: true
  mermaid: true
  show_edit_on_github: true
---

> **摘要**：前面几篇讲的 Winnowing 有一条绕不开的软肋：**它给出的位置是近似的**。指纹带的是起始行号，覆盖的是 30 字节的 gram 和 64 个哈希的窗口，所以报告里只能给区间；而区间还要经过两轮合并、最后压到不超过 10 段——**这一步是有损的**。
>
> HPSM（High Precision Snippet Matching）就是为这件事存在的**第二条指纹路线**：它不再用「窗口里取最小」这种集合语义，而是**给每一行算一个 CRC-8**，把整个文件变成一串「每行一个字节」的序列。位置因此是**精确到行**的。
>
> 本文讲这一条路线怎么算：归一化规则、CRC-8 的参数、空行的特殊编码、以及它怎么随 WFP 一起上传。还会讲两件源码里才看得见的事：**C 实现和 Python 实现有几处不等价**，以及**引擎侧的匹配算法并不在开源仓库里**——`libhpsm.so` 要另外装。

<!--more-->

## 一、为什么需要第二条指纹路线

先把痛点说准。

### 1.1 Winnowing 的位置精度有上限

[摘要算法篇](/2026/12/04/scanoss-fingerprint-summary/)讲过：Winnowing 把文件归一化、切成长度 30 字节的 gram、对每个 gram 算 CRC32C，然后在长度为 64 的窗口里取最小值。

这套东西的两个固有性质决定了它的位置精度：

- **指纹带的是起始行号**，不是覆盖范围。一个指纹覆盖 30 字节，但记录里只有「从这个 gram 的开头算起在第几行」这一个位置信息。
- **窗口选中的是最小值**，位置被窗口整体挪动了。一个窗口里 64 个 gram，最后只留一个 hash——这个 hash 指向的只是**那一个被选中的 gram**，其余 63 个被丢掉了。

所以指纹能告诉你「这附近有匹配」，**不能告诉你「匹配的确切行」**。

### 1.2 区间是有损的，而且有损得明确

[快速比对篇](/2026/12/04/scanoss-fast-matching/)第八节把这一步拆得很细：引擎先按容差间隙把邻近指纹聚成区间，再放宽间隙合并一遍，最后压到不超过 10 段。

原文里那段调试输出很直白——14 段变 6 段，每段覆盖更大的区域：

```
144509 Range tolerance: 8
144512 join range 2 with 1
144513 join range 4 with 2
144518 join range 5 with 2
144519 join range 6 with 2
144521 join range 7 with 2
144523 join range 11 with 5
144526 join range 12 with 5
144528 join range 13 with 5
144530 Final ranges:
144533 0 = 62 to 66 - OSS from: 171
144534 1 = 87 to 98 - OSS from: 199
144537 2 = 108 to 156 - OSS from: 131
144539 3 = 206 to 209 - OSS from: 171
144540 4 = 233 to 240 - OSS from: 199
144541 5 = 283 to 330 - OSS from: 125
```

**合并到 10 段之后，区间内部的细节就没了。** 你看到「108 到 156 行命中」，看不到「其中 120 到 122 行其实是无关的」。

### 1.3 这个损失在某些场景下是致命的

工程上什么时候必须知道确切行？

- **归属证据**。法务要能指着某一行说「这一行来自 `pkg:npm/lodash@4.17.21`」。一个 48 行的区间显然不够。
- **代码审计**。你在审一个 diff，想知道「我改的这几行，是不是抄了某个上游版本」。区间太粗就定位不了。
- **误报复核**。区间覆盖到无关的行，复核的人得自己再缩一遍。

**HPSM 就是为这些场景准备的第二条路线。** 它的思路可以概括成一句话：**放弃「集合语义」，换成「位置语义」。**

### 1.4 两条路线的分工

```mermaid
graph TD;
    A["同一个文件"] --> B["Winnowing<br/>gram=30 / window=64<br/>CRC32C / 取窗口最小值"]
    A --> C["HPSM<br/>逐行归一化<br/>CRC-8 Maxim-Dow"]
    B --> D["回答：<br/>哪几段和上游共享？"]
    C --> E["回答：<br/>第几行和上游对应？"]
    D --> F["片段匹配 + 区间报告"]
    E --> G["精确到行的定位"]
```

**Winnowing 负责「找到共享」，HPSM 负责「对齐位置」。** 两者不是替代关系。

## 二、HPSM 是什么

### 2.1 一句话定义

**HPSM 给文件的每一行算一个 8 位校验和，把整个文件变成一串「每行一个字节」的序列。**

就这么简单。也正因为简单，它才有资格做「第二条路线」——它不依赖窗口、不依赖取最小值、不依赖 gram 边界。

### 2.2 输出长什么样

一行一个字节，序列化成十六进制字符串，**每行占两个十六进制字符**。

比如一个 5 行的文件，HPSM 串就是 10 个十六进制字符：

```
hpsm=27ffc5ffff9b
```

对照源码里的自测用例（`_hpsm.c` 的 `main` 里那段）：

```c
    char *content = "line1\n\nline2\n\n\nline3\n";
    uint8_t expected[] = {0x27, 0xff, 0xc5, 0xff, 0xff, 0x9b};
```

**六行内容对应六个字节**：`line1` → `0x27`，空行 → `0xff`，`line2` → `0xc5`，两个连续空行 → `0xff`、`0xff`，`line3` → `0x9b`。

### 2.3 和 Winnowing 的逐项对比

| | Winnowing | HPSM |
|---|---|---|
| **哈希单位** | gram（30 字节） | **行** |
| **哈希位宽** | 32 位（CRC32C） | **8 位（CRC-8）** |
| **选择方式** | 窗口内取最小（+ 二次哈希） | **无选择，每行都算** |
| **位置语义** | gram 的起始行号 | **行号本身就是位置** |
| **输出体积** | 与 gram 数相关（远小于行数） | **与行数严格相等**（每行 1 字节） |
| **能回答的问题** | 哪几段共享 | 第几行对应 |
| **对「改了一行」的反应** | 局部失效，窗口可能选出别的最小值 | **那一行的字节变了，整串后面仍然对齐** |

最后一行是 HPSM 最反直觉、也最重要的地方，下面单独讲。

## 三、算法：三步

### 3.1 第一步：逐行归一化

HPSM 的归一化规则和 Winnowing **完全一致**——只保留数字和小写字母，大写折小写，其余全丢。区别是**作用范围**：Winnowing 对整个文件做一次，HPSM **对每一行各做一次**。

`_hpsm.c` 里的 `normalize` 函数：

```c
static char * normalize(const char *line) 
{
    size_t len = strlen(line);
    char *out = malloc(len + 1);
    size_t outIndex = 0;

    for (size_t i = 0; i < len; i++) {
        char c = line[i];
        if ((c >= '0' && c <= '9') || (c >= 'a' && c <= 'z')) {
            out[outIndex++] = c;
        } else if (c >= 'A' && c <= 'Z') {
            out[outIndex++] = c - 'A' + 'a';
        }
    }

    out[outIndex] = '\0';
    return out;
}
```

几个推论，都是这一行的直接结果：

- **下划线被丢掉了**。`_` 落在 `'0'`–`'z'` 之间，但不是字母也不是数字。
- **注释里的英文单词保留**（字母数字留下），但**非 ASCII 全丢**——中文字符的 UTF-8 字节都大于 `'z'`，一律进不了归一化结果。
- **换行不计入**，每行独立处理。
- **行内的空格、缩进、标点全部消失**。`    return 0;` 和 `return 0;` 归一化后一样。

**这意味着：一行代码改了空格或改了变量名的大小写，HPSM 那一行不变；改了一个字母，HPSM 那一行变。** 这是个很合理的强度分界。

### 3.2 第二步：CRC-8

哈希函数是标准的 CRC-8，参数写在 `winnowing.py` 的模块常量里：

```python
CRC8_MAXIM_DOW_TABLE_SIZE = 0x100
CRC8_MAXIM_DOW_POLYNOMIAL = 0x8C  # 0x31 reflected
CRC8_MAXIM_DOW_INITIAL = 0x00  # 0x00 reflected
CRC8_MAXIM_DOW_FINAL = 0x00  # 0x00 reflected
```

**Maxim-Dow 多项式，0x8C 是 0x31 的反射形式**，初值和终值异或都是 0。

表驱动版本在 Python 侧：

```python
    def crc8_generate_table(self):
        """
        Generate the CRC8 maxim dow table

        :return: nothing
        """
        if not self.crc8_maxim_dow_table or len(self.crc8_maxim_dow_table) == 0:
            for i in range(CRC8_MAXIM_DOW_TABLE_SIZE):
                self.crc8_maxim_dow_table.append(self.crc8_byte_checksum(0, i))
```

逐字节的版本在 C 侧：

```c
uint8_t crc8_update(uint8_t crc, uint8_t data) {
	uint8_t i;

	crc = crc ^ data;

	for (i = 0; i < 8; ++i) {
		if (crc & 0x01) {
			crc = (crc >> 1) ^ 0x8c;
		} else {
			crc >>= 1;
		}
	}

	return crc;
}
```

**8 位意味着每个字节只有 256 种取值。** 单看一行，它几乎没有区分能力——这是必须先承认的事实。它的区分能力来自**整串序列**，而不是单个字节。

### 3.3 第三步：空行和「归一化后为空」的行

这是 HPSM 里最需要小心的一个细节，因为**空行不是「哈希一个空串」，而是一个特殊常量**。

C 实现的处理很直白：

```c
    while (*line != '\0') {
        size_t lineLen = strcspn(line, "\n");
        uint8_t checksum = 0;
         if (lineLen == 0) 
        {
            checksum = 0xff;
        }
        else
        {
            char cpy[MAX_LONG_LINE_CHARS] = "\0";
            strncpy(cpy, line, lineLen >= MAX_LONG_LINE_CHARS ? MAX_LONG_LINE_CHARS : lineLen);
            char *normalizedLine = normalize(cpy);
            checksum = get_line_crc8(normalizedLine);
            free(normalizedLine);
        }
```

**空行（`lineLen == 0`）直接给 `0xff`。**

那「有内容但归一化后变空」的行呢？比如一行只有 `}`、一行只有 `   `、一行只有 `/* */`。它走 `else` 分支，归一化后是空串，`get_line_crc8("")` 算出来是 **0x00**（因为 CRC 初值是 0，一个字节都没喂进去）。

**所以三种情况，三个不同的值：**

| 行的形态 | HPSM 字节 |
|---|---|
| 归一化后有内容 | CRC-8 的计算结果 |
| **真正的空行** | `0xff` |
| **有内容但归一化后为空**（只剩标点/空白） | `0x00` |

**为什么要把空行单独编码成 `0xff`？** 因为空行是全文最常见的行，如果按「哈希一个空串」处理，所有文件的空行都会算成 `0x00`——而 `0x00` 同时也是「归一化后为空」的值。两种语义混在一个字节里，就没法区分「这一行真的是空的」和「这一行被归一化吃光了」。**给空行一个专属值，等于给「行边界」加了个标记。**

Python 实现用了一个更绕但语义等价的写法：

```python
        for i, byte in enumerate(content):
            c = byte
            if c == ASCII_LF:   # When there is a new line
                if len(list_normalized):
                    crc_lines.append(self.crc8_buffer(list_normalized))
                    list_normalized = []
                elif last_line+1 == i:
                    crc_lines.append(0xFF)
                elif i-last_line > 1:
                    crc_lines.append(0x00)
                last_line = i
```

`last_line + 1 == i` 判的是「这个换行紧挨着上一个换行」——也就是**空行**；`i - last_line > 1` 判的是「这行有内容但都被归一化掉了」——给 `0x00`。

## 四、HPSM 怎么进 WFP

### 4.1 多出来的一行

HPSM 数据不是独立上传的，而是**挂在 WFP 文件里**，跟在 `file=` 那行后面：

```python
        # Add HPSM
        if self.hpsm:
        # Run the C implementation of the HPSM algorithm
            if self.c_accelerated:
                import _hpsm
                self.print_trace('Using HPSM C code...')
                hpsm_result = _hpsm.compute_hpsm(contents)
                hpsm = str.lstrip(b''.join(hpsm_result).decode('ascii'))
            else:
                hpsm = self.calc_hpsm(contents)
            hpsm = self.__strip_hpsm(file, hpsm)
            wfp += 'hpsm={0}\n'.format(hpsm)
```

所以一个开了 HPSM 的 WFP 文件长这样：

```
file=cae3ae667a54d731ca934e2867b32aaa,948,test/test-file1.c
hpsm=27ffc5ffff9b...
4=579be9fb
5=9d9eefda,58533be6,6bb11697
```

**注意 `hpsm=` 这一行和 Winnowing 的指纹行是并列的**：前者是「每行一个字节」，后者是「每行几个 32 位哈希」。两者描述的是同一个文件，只是粒度和用途不同。

**顺带一提：Python 侧有一个 C 加速开关**（`c_accelerated`），默认走 C 实现；C 版本算完直接返回字节数组，Python 侧拼接后 `decode('ascii')`。

### 4.2 掩码：把「不要拿这类行当锚点」编码进数据

HPSM 有一个很特别的后处理步骤：**可以指定一批 HPSM ID，把它们从串里抹掉**。

```python
    def __strip_hpsm(self, file: str, hpsm: str) -> str:
        """
        Strip off request HPSM IDs if requested

        :param file: name of the fingerprinted file
        :param hpsm: HPSM string
        :return: modified HPSM (if necessary)
        """
        hpsm_len = len(hpsm)
        if self.strip_hpsm_ids and hpsm_len > 1:
            # Check for HPSM ID strings to remove. The size of the sequence must be conserved.
            for hpsm_id in self.strip_hpsm_ids:
                hpsm_id_index = hpsm.find(hpsm_id)
                hpsm_id_len = len(hpsm_id)
                # If the position is odd, we need to overwrite one byte before.
                if hpsm_id_index % 2 == 1:
                    hpsm_id_index = hpsm_id_index - 1
                    # If the size of the sequence is even, we need to overwrite one byte after.
                    if hpsm_id_len % 2 == 0:
                        hpsm_id_len = hpsm_id_len + 1
                    hpsm_id_len = hpsm_id_len + 1
                # If the position is even and the size is odd, we need to overwrite one byte after.
                elif hpsm_id_len % 2 == 1:
                    hpsm_id_len = hpsm_id_len + 1

                to_remove = hpsm[hpsm_id_index:hpsm_id_index + hpsm_id_len]
                self.print_debug(f'HPSM ID {to_remove} to replace')
                # Calculate the XOR of each byte to produce the correct ignore sequence.
                replacement = ''.join(
                    [format(int(to_remove[i:i + 2], 16) ^ 0xFF, '02x') for i in range(0, len(to_remove), 2)])

                self.print_debug(f'HPSM ID replacement {replacement}')
                # Overwrite HPSM bytes to be removed.
                hpsm = hpsm.replace(to_remove, replacement)
            if hpsm_len != len(hpsm):
                self.print_stderr(f'wrong HPSM values from {file}')
        return hpsm
```

三个要点：

**第一，替换方式是按位取反（XOR 0xFF）**，不是填零、不是填空格。源码注释写得很直白：「Calculate the XOR of each byte to produce the correct ignore sequence.」

**第二，长度必须守恒。** 源码第一句注释就是「The size of the sequence must be conserved.」而且末尾专门检查 `hpsm_len != len(hpsm)`，不一致就往 stderr 报错。

**为什么要守恒长度？** 因为 HPSM 串的**位置就是行号**。抹掉几个字节会让后面所有行的位置全部前移，整个对齐就废了。**所以只能原地改写，不能删除。**

**第三，对齐处理。** 每个 HPSM 值占 2 个十六进制字符，所以如果待抹掉的 ID 出现在**奇数位置**上，它就横跨了两个值的边界——这时要往前多覆盖一个字节；长度是偶数时还要往后多覆盖一个字节。这些细节说明作者把「ID 是按值（而不是按位置）指定的」这件事考虑得很清楚。

**这个设计的巧妙之处**：它把「这一类行不要当锚点」的策略**编码进了数据本身**，而不是加进比对器。比对器不需要知道你屏蔽了什么，它看到的只是一串普通的字节。

### 4.3 一个反直觉的性质：改一行不会让后面全部错位

这一点值得单独讲，因为它是 HPSM 相对 Winnowing 最大的优势。

HPSM 串的第 $i$ 个字节**只取决于第 $i$ 行的内容**。所以：

- 你在第 50 行改了一个字母 → **只有第 50 个字节变了**，第 51 个及以后全部原样保留。
- 序列因此**保持对齐**，后面所有行的对应关系立刻就恢复了。

对比 Winnowing：窗口内取最小值意味着**一个 gram 变了，那个窗口选出的最小值可能变成另一个 gram**——但窗口还是那个窗口，位置不会整体平移，坏得也没这么彻底。

**不过要说清楚边界**：这个「改一行不影响后面」的性质，前提是**插入或删除整行**不会发生。**加一行或者删一行，后面所有行号都会平移**，HPSM 串的对齐就断了。

所以 HPSM 擅长的是「**原地修改**」，不擅长「**增删行**」。而 Winnowing 因为窗口的位置是相对的，对增删行更宽容一些。**这两条路线刚好互补。**

## 五、两个实现不等价

源码里有两套 HPSM 实现：C 版 `_hpsm.c`（通过 Python C 扩展暴露 `compute_hpsm`）和纯 Python 版 `calc_hpsm`。它们**大体一致，但有几处不等价**。

这是读源码才看得见的东西，而且很重要——**两套实现必须逐位一致，否则同一份文件用不同路径生成的 HPSM 会对不上**。

### 5.1 差异一：文件首行为空时

- **C 版**：`get_content_hashes` 的循环从第一个字符开始，`strcspn(line, "\n")` 得到 0 → 空行 → 产出 `0xff`。
- **Python 版**：`last_line` 初值是 `0`，遇到首位的 LF 时 `i == 0`，`last_line + 1 == i` 为假（`1 == 0` 不成立），`i - last_line > 1` 也为假（`0 > 1` 不成立）——**两个分支都不进，这一行不产出任何字节**。

**结果：文件以空行开头时，两套实现给出的 HPSM 串长度差一个字节。**

### 5.2 差异二：超长行

C 版有 `MAX_LONG_LINE_CHARS 1000` 的截断：

```c
            char cpy[MAX_LONG_LINE_CHARS] = "\0";
            strncpy(cpy, line, lineLen >= MAX_LONG_LINE_CHARS ? MAX_LONG_LINE_CHARS : lineLen);
```

**超过 1000 字符的行会被截到 1000 字符再哈希。** Python 版 `calc_hpsm` 没有这个截断——它把整行归一化后的内容全部喂给 CRC。

**结果：超过 1000 字符的行，两套实现算出的 CRC 不同。**

### 5.3 这意味着什么

这些差异不影响「同一份文件、同一套代码」的自洽性，但影响**跨版本 / 跨实现的互操作**。如果你的工具链里有两处分别用 C 版和 Python 版生成 HPSM（比如一个在扫描端、一个在造库端），**遇到首行为空或超长行的文件就会对不上**。

这类问题极难在常规测试里被发现——**只有恰好碰到「首行为空」或「超长行」的文件才会显形**。

## 六、引擎这一侧：两个开关，一个不在开源仓库里的库

### 6.1 引擎的参数

引擎 README 里对 `-H` 的描述是：

```
* `-H, --hpsm` - Enable High Precision Snippet Match mode (requires 'libhpsm.so' in the system)
```

官方文档的参数表也是同一句话：「Enable High Precision Snippet Matching mode (requires `libhpsm.so` installed on the system）」。

另外位掩码里还有一位：

| Flag | Setting |
| 16 | Disable snippet matching (default: enabled) |
| 16384 | **Enable increased matching precision (reduced scan speed; default: disabled)** |

**这两处都指向「提高匹配精度」这件事**，但官方文档没有明说位掩码的 16384 与 `-H` 是同一个开关。**要确认这一点得读引擎源码**，本文不下这个结论。

### 6.2 一个必须说清楚的事实：匹配算法不在开源仓库里

`libhpsm.so` 需要**另外安装**。这意味着：

- **开源仓库里能确证的**：HPSM 指纹**怎么生成**（`scanoss-winnowing.py` 的 `_hpsm.c` 与 `winnowing.py`）、**怎么随 WFP 上传**（`hpsm=` 行）、**引擎的开关怎么开**（`-H`、`-F 16384`）。
- **开源仓库里没有的**：引擎拿到 HPSM 串之后**怎么比对**——是逐字节比？最长公共子序列？带容差的对齐？锚点怎么选？这些都在那个 `.so` 里。

**本文能确证的是生成侧，比对侧要拿到 `libhpsm.so` 才能研究。** 这是一个诚实的边界，写在这里比含糊过去要好。

### 6.3 为什么 HPSM 值得单独部署一个库

从上面的对比能推出一个结论：**HPSM 的比对算法必然比 Winnowing 复杂得多**。

Winnowing 的比对是「集合运算 + 计数」——指纹是 32 位的无结构整数，取最小值有天然的去重和局部性保证。而 HPSM 的比对是**序列对齐**问题：两个「每行一个字节」的串，要判断它们是不是同一份代码的不同版本，还要在不完全相同的情况下找出对应关系。

**8 位值的碰撞率高，所以比对不能靠「字节相等」单点判断，必须依赖整串的对应关系。** 这本质上是个序列比对问题，比集合计数难一个量级。

把它做成一个独立的 `.so`，也说明它有独立的版本演进节奏——**HPSM 串的格式和比对逻辑是可以单独升级的**，只要 WFP 的承载方式不变。

## 七、代价与边界

| 代价 | 说明 |
|---|---|
| **单字节几乎没有区分能力** | 8 位 = 256 种取值。区分力全部来自整串序列，**不能把单个 HPSM 值当成「这一行的指纹」来用** |
| **体积与行数成正比** | 每行 1 字节，1000 行的文件就是 2000 个十六进制字符。Winnowing 是 gram 数决定的，通常小得多 |
| **增删行会整体错位** | 加一行或删一行，后面所有行号平移，对齐全断。**HPSM 擅长原地修改，不擅长增删行** |
| **依赖 `libhpsm.so`** | 引擎要另外装这个库；匹配算法本身不在开源仓库里 |
| **掩码是按值指定的** | `strip_hpsm_ids` 抹掉的是**特定取值**，不是特定行号。同一个取值出现在别处也会被一起抹掉 |
| **两套实现不等价** | 首行为空、超长行两种情况下 C 版与 Python 版结果不同 |
| **空行有专属编码** | `0xff` 是空行、`0x00` 是「归一化后为空」，不能混用；自己实现哈希时必须照抄这个约定 |
| **和 Winnowing 是一对，不是替代** | 一个管「找到共享」，一个管「对齐位置」 |

## 小结

HPSM 是一条和 Winnowing 完全不同思路的指纹路线：

**它不用窗口、不用取最小值、不用 gram 边界——它给每一行算一个 CRC-8。** 于是「每行一个字节」这个格式，同时给出了两样东西：**内容摘要**和**行号位置**。位置因此是精确的，不再需要区间合并那一步有损的压缩。

**归一化规则和 Winnowing 一致，但作用范围是逐行的。** 代价是改一行只影响那一个字节——这是好事；限制是增删行会整体错位。这两条性质正好和 Winnowing 互补。

**空行有专属编码 `0xff`**，和「归一化后为空」的 `0x00` 区分开。这是自己实现时最容易踩空的一处。

**掩码机制值得学**：因为位置就是行号，抹掉字节会让后面全错位，所以只能**原地按位取反改写、长度守恒**。把「不要拿这类行当锚点」的策略编码进数据，而不是加进比对器——这是个很干净的工程决策。

**最后必须说清楚边界**：开源仓库里能读到的是**生成侧**；引擎侧的匹配算法在 `libhpsm.so` 里，不在公开源码中。而且 C 版和 Python 版在「首行为空」和「超长行」两种情况下结果不等价——**这两处是读源码才看得见的**。

下一篇讲[目录级匹配](/2026/12/04/scanoss-hfh-matching/)：换一条完全不同的路，靠文件夹指纹认出整个项目。

## 本文引用的来源

| 结论 | 出处 |
| --- | --- |
| `-H, --hpsm` 的语义与「requires `libhpsm.so` in the system」、位掩码 16384「Enable increased matching precision (reduced scan speed)」 | [scanoss/engine README](https://github.com/scanoss/engine) 与 [SCANOSS 文档 · Command parameters and flags](https://docs.scanoss.com/en/latest/core/engine/command-parameters-flags) |
| HPSM 的逐行归一化规则、空行编码 `0xff`、`MAX_LONG_LINE_CHARS 1000` 的行截断、C 实现的 `crc8_update` / `normalize` / `get_content_hashes` / `compute_hpsm` 与自测用例 | [scanoss/scanoss-winnowing.py](https://github.com/scanoss/scanoss-winnowing.py) 的 `src/scanoss_winnowing/_hpsm.c` |
| CRC-8 Maxim-Dow 的多项式 `0x8C`（`0x31` 反射）、初值/终值异或 `0x00`、表大小 `0x100`、`crc8_generate_table` / `crc8_byte_checksum` / `crc8_buffer` | [scanoss/scanoss-winnowing.py](https://github.com/scanoss/scanoss-winnowing.py) 的 `src/scanoss_winnowing/winnowing.py` |
| Python 版 `calc_hpsm` 的空行 / 归一化后为空的区分逻辑、`wfp_for_contents` 里写入 `hpsm=` 行的位置、`__strip_hpsm` 的按位取反替换与长度守恒检查 | [scanoss/scanoss-winnowing.py](https://github.com/scanoss/scanoss-winnowing.py) 的 `src/scanoss_winnowing/winnowing.py` |
| Winnowing 的 gram=30 / window=64 / CRC32C / 取最小值与二次哈希 | 本系列[摘要算法篇](/2026/12/04/scanoss-fingerprint-summary/) 与 [SCANOSS 文档 · Fast Winnowing & Fingerprinting](https://docs.scanoss.com/en/latest/advanced/fast-winnowing-fingerprint-algorithms) |
| 行范围的两轮合并、压到不超过 10 段的调试输出、区间是有损的 | 本系列[快速比对篇](/2026/12/04/scanoss-fast-matching/) 与 [SCANOSS 文档 · Scanning a file or directory](https://docs.scanoss.com/en/latest/core/engine/scanning-file-or-directory) |

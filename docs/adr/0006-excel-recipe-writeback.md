---
status: superseded
---

# Vrefbuf Excel / Recipe 回写闭环（历史）

2026-11-16：名称专用回导实现已撤下，当前通用支持边界见 [调试回导指南](../debug-roundtrip-guide.md)。下文保留当时决策及验收背景，不代表现有自动回写能力。

用户2026-10-29确认：JSON增量输入不等于Excel/Recipe回写，要求先实现Vrefbuf回写副本、移除对应覆盖，再从新母本正常生成。

## 第一轮范围

原生Chroma/FBIST的Vrefbuf参数函数：按CP、item和trim/verify类型唯一定位FLOW行，不猜固定行号。Verify上下限回写R/T对应列；Recipe回写F对应列。Dac_Loop和Trim共享源行，设置必须一致；有多个子项匹配、百分比限值转换、原值冲突或无法表达的操作时保留为未解决项，不静默回写。

Recipe使用以下明确语义：

- `ENTER(PRE_V=0.0V,PRE_RANGE=32MA,PRE_WAIT=2MS)`：上电/继电器之后、进入FBIST协议之前的PPMU预处理。管脚来自FLOW测量管脚，电压、范围和稳定时间来自显式参数，不能按测试项名称硬编码。
- `ENTER(...,WAIT=30MS)`：当前ENTER模式Pattern之后的等待。
- `TRIM(SWAIT=20MS)`：每次搜索DAC写入后及最终DAC写入后等待。两处不同则本轮拒绝合并成一个参数。

语法、typed preparation/operation、原生Chroma生成全部贯通。S100预处理及Trim时间参数明确拒绝，避免不支持时静默漏出；S100 ENTER WAIT可按其原生WAIT语法输出。本轮没有扩展全部模块的通用任意步骤回写。

## 编辑和编译边界

`prepare_writeback`只产生准确单元格旧值/新值及已消费操作清单。GUI先显示，再经独立确认另存；复用项目现有`WorkbookEditor.apply`的受保护OOXML编辑器，避免改写其他专用表及Pattern XML。不是用第三方通用导出器重建整本Excel。

`build_writeback`在内存中创建副本，只读取/编译新版本一次；随后纯母本生成并逐函数比较待消费项。如果母本不能独立生成对应改动，整个保存动作停止。成功后，删除已消费操作，使用新基线重建剩余Profile。所有生成都使用已编译结果，不逐单元格反复编译。

源母本不覆盖，复杂测试项、公共函数、FLOW及PAT/DEC等本轮未回写内容仍留在剩余配置。剩余配置记录已写入单元格的作用域约束，配错旧母本或相关单元格变化时要求重新审核；修改无关单元格不锁死整个项目。

## GUI交付

调试回导第5步：预览回写单元格 → 审核并确认 → 另存副本和剩余配置。保存不自动载入副本，也不自动启用剩余配置；用户载入副本后选择剩余配置正常生成。回写API受既有本机会话/Origin校验保护，计划绑定原母本SHA和活动Profile指纹。

## 真实样本结果

V0.4和最新CP1样本：20个单元格（5个Trim Recipe、5个Verify Recipe、10个Verify限值），消费15个函数覆盖。仅新母本即可生成这15个函数，与调试样本内容相同（初始编号/排版除外）。剩余68个操作中不再含Vrefbuf函数覆盖。

GUI HTTP链路回写、载入副本、启用剩余配置、正常检查/生成通过：163函数主体、FLOW/全局与最新样本一致（编号除外），所有PAT/DEC字节相同。原XLSX只改变FLOW的`xl/worksheets/sheet2.xml`，其他压缩包部件保持原字节。不是厂商编译或硬件通过证明。

## 完整样本交付扩展（2026-10-29）

继续将可唯一定位的普通电压Verify上下限及Vcc回写FLOW，将VCC_MAX直接数值回写VERSION。参数映射按CP/item/type及调用位置、测量管脚、单位和母本旧值核对。复杂函数也可以只投影明确字段，继电器或专用逻辑继续保留单项快照。新母本必须生成与预计投影一致的主体/声明，才允许重建剩余差异；3V与3.0V按数值相等处理，字符串、参数顺序、调用顺序和其他逻辑不能忽略。

最新CP1样本实际回写24格：原Vrefbuf20格，Vddk Verify下限1格，Ldo33 Verify下限/Vcc两格，VERSION vcc max一格。消除17个完整覆盖，原83个操作剩66个；Ldo33 Verify属于部分投影，其UR_LDO逻辑继续保留。Ldo33 Trim和Dac_Loop共享母本行但调试值不同，不能把Dac_Loop的值回写共用行，否则会改变未修改的Trim函数。

剩余项均明确归类：单项主体及共享函数、全局调试开关、FLOW启停/排序、PAT/DEC资源。它们由正常生成器消费，整体PLN不作为输出快照。24格的guard覆盖FLOW和VERSION，已有guard在连续回写时保留。原母本仍保留。

VPOSP_TAR仅改全局声明时不回写VERSION.vposp：该格同时参与Verify默认限值计算。实测直接回写会把原1.35/1.45改成1.36/1.46，与调试程序不一致，因此保留独立全局操作。

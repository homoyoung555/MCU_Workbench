# V0.4 / 最新CP1样本完整回导交付

## 结果与输入归属

交付目录：`D:\Codex\MCU\TEMP\PY32F430_CP1_NEW\最终回导交付_20261029`。完整交付包包含程序ZIP、回写母本、66项配套配置、HTML/JSON报告及使用说明。GUI需要母本和配置配套，单独母本不含复杂手工逻辑。

- 24格真实回写：Vrefbuf20格、Vddk Verify下限、Ldo33 Verify下限/Vcc、VERSION.vcc max。
- 完整消除17个操作：15个Vrefbuf函数、Vddk Verify、VCC_MAX声明。Ldo33 Verify只投影两个字段，UR_LDO专用逻辑仍保留，回执分别列出完整消费与部分投影。
- 剩66操作全部由正常生成器消费：22函数（含共享函数）、2全局、8 FLOW条目、6排序、28资源。JSON包含原始生成证据作三方比较，输出不接管完整PLN。
- VPOSP_TAR不回写VERSION.vposp：后者同时推导Verify默认限值，直接回写会将1.35/1.45改为1.36/1.46。保持独立全局声明差异才能忠实保留输入。
- Ldo33 Trim/Dac_Loop共用母本行而调试值不同，不能把Loop配置强行写入共用行；Loop保留单项差异。

## 可观察证据

正常GUI HTTP流程：载入V0.4、启用83项输入、准确预览/确认回写、拒绝旧母本启用剩余配置、载入副本、启用66项、检查并生成整包。新母本只读取/编译一次；检查后的生成复用编译结果。源码和EXE内嵌后端均通过相同流程。没有完整WebView逐按钮操作证明。

最终与最新输入比较：163函数主体一致（初始编号、注释、排版除外），FLOW顺序/启停/Bin及全局一致，155 PAT + 1 DEC字节一致。原DEBUG_BREAK、Wakeup item<2、停用项目均保留，没有擅自更改测试行为。XLSX仅VERSION/FLOW两个XML部件变化，其他部件原字节保留。

定向集：114 passed、44 subtests passed；没有厂商编译、硬件运行或全量回归。之前外部PCD009样本Recipe为“/”及编译阻断的问题未改动，也不计入本次通过结论。

证据目录：`build-v05-adc-20261021/test-tmp/writeback-final-http-v2/verification.json`、`writeback-final-packaged/verification.json`；最终回执版安装程序另核验`writeback-final-packaged-receipt/verification.json`。运行时不依赖`.Codex/tmp`验收脚本。

## 版本与回滚

核心实现e497c72；回执明确区分部分投影/完整消费修正418e39c。源码均本地Git提交，未推送GitHub。两套安装目录均更新，用户母本和工作区不覆盖。旧安装保留于`checkpoints/before-final-roundtrip-20261029`，最终回执更新前版本另存`checkpoints/before-final-roundtrip-receipt-20261029`。

本轮主代理独立实现，无新增代理，无文件所有权重叠；无精确token计量。最初完整对比发现VPOSP限值联动后已修正并重新对比通过；没有把失败对比计为通过。
